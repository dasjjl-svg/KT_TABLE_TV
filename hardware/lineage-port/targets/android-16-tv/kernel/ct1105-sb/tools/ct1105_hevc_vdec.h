// SPDX-License-Identifier: Apache-2.0
#pragma once

#include "messages.h"
#include "cabac_mn.h"
#include <array>
#include <deque>
#include <limits>

// One hardware context per stream. No Codec2, Binder or FFmpeg callbacks are
// made while a DMA-BUF is mapped for CPU access.
namespace ct1105_vdh {
struct HardwareFrame {
    PicturePool::Slot* slot = nullptr;
    uint64_t index = 0;
    int64_t pts = 0;
    int32_t poc = 0;
    ct_hevc_color color{};
};

struct SavedPacket {
    uint64_t index;
    int64_t pts;
    std::vector<uint8_t> data;
};

class HevcSession {
    // Declare the decoder first, so a missing feature fails before CMA use.
    struct Context : Decoder {
        Context() {
#if CT1105_HAS_HEVC_MN
            static_assert(sizeof(cabac_mn) == 1024);
            init();
            uint16_t tile[1024]{};
            tile[0x402 / 2] = 29;
            tile[0x452 / 2] = 16;
            aux(true, CT1105_VDEC_AUX_HEVC_MN, const_cast<uint8_t*>(cabac_mn), sizeof(cabac_mn));
            aux(true, CT1105_VDEC_AUX_HEVC_TILE, tile, sizeof(tile));
#else
            fail("HEVC hardware input not configured");
#endif
        }
    } device;
    std::unique_ptr<ct_hevc_stream, decltype(&ct_hevc_stream_free)> parser{ct_hevc_stream_new(),
                                                                           ct_hevc_stream_free};
    Buffer stream{2 * 1024 * 1024 + 4096};
    PicturePool dpb;
    std::array<HardwareFrame, 3> queue{};
    int64_t nextPoc = 0;
    HardwareFrame incoming{};
    bool randomAccess = false;
    size_t historyBytes = 0;

    static int decode(void* opaque, const ct_hevc_frame* f, const uint8_t* rbsp,
                      size_t length) noexcept {
        auto& self = *static_cast<HevcSession*>(opaque);
        try {
            self.submit(*f, rbsp, length);
            return 0;
        } catch (const std::exception& e) {
            ALOGW("HEVC VDEC submission failed at input %u: %s", f->index, e.what());
            return -1;
        }
    }

    void submit(const ct_hevc_frame& f, const uint8_t* rbsp, size_t length) {
        const bool idr = f.nal_unit_type == 19 || f.nal_unit_type == 20;
        randomAccess = idr || f.nal_unit_type == 21;
        if (idr) {
            demand(!pending(), "IDR with incomplete reorder queue");
            nextPoc = 0;
        }
        demand(f.poc >= nextPoc && f.poc < std::numeric_limits<int32_t>::max(), "POC discontinuity");
        for (const auto& x : queue) demand(!x.slot || x.poc != f.poc, "duplicate POC");
        demand(length && length <= stream.n - 4096, "invalid HEVC payload");
        demand(!ct_hevc_stream_color(parser.get(), &incoming.color), "missing color info");
        ct1105_vdec_frame_req req{};
        uint32_t sl[320]{};
        auto& dst = dpb.prepare(f, req, sl);
        while (length && !rbsp[length - 1]) --length;
        demand(length, "empty CABAC payload");
        sl[2] = length * 8 - __builtin_ctz(unsigned(rbsp[length - 1]));
        stream.sync(DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
        memcpy(stream.data, rbsp, length);
        memset(stream.data + length, 0, 4096);
        stream.sync(DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
        req.stream_fd = stream.fd;
        if (ioctl(device.fd, CT1105_VDEC_IOC_SUBMIT_FRAME, &req)) fail("SUBMIT_FRAME");
        demand((req.out_vdh_state & 0x7ffffu) == 0x20001u && req.out_decoded_slices == 1,
               "invalid VDH completion");
        uint32_t up[4]{};
        device.aux(false, CT1105_VDEC_AUX_UPMSG, up, sizeof(up));
        demand(!(up[1] & 65535) && (up[2] & 65535) == 509, "incomplete CTB range");
        incoming.poc = f.poc;
        incoming.slot = &dst;
    }

   public:
    uint32_t submitted = 0;
    std::deque<SavedPacket> history;
    bool pending() const {
        for (const auto& q : queue)
            if (q.slot) return true;
        return false;
    }
    bool pendingIndex(uint64_t i) const {
        for (const auto& q : queue)
            if (q.slot && q.index == i) return true;
        return false;
    }

    bool push(const uint8_t* data, size_t size, uint64_t index, int64_t pts) {
        demand(parser && size && size <= 2 * 1024 * 1024, "invalid access unit");
        auto entry = std::find_if(queue.begin(), queue.end(), [](const auto& q) { return !q.slot; });
        demand(entry != queue.end(), "excessive reorder depth");
        incoming = {nullptr, index, pts, 0, {}};
        const int accepted = ct_hevc_stream_push(parser.get(), data, size, decode, this);
        // Only leading pictures of a random-access CRA can be skipped.
        if (!accepted && !incoming.slot) return false;
        demand(accepted == 1 && incoming.slot, "unsupported or damaged HEVC access unit");
        // Retain compressed packets for software recovery, never decoded pixels.
        // A CRA can be followed by RASL pictures that still require older refs.
        if (randomAccess && !pending()) {
            history.clear();
            historyBytes = 0;
        }
        demand(historyBytes + size <= 16 * 1024 * 1024 && history.size() < 600,
               "recovery window exceeded");
        history.push_back({index, pts, {data, data + size}});
        historyBytes += size;
        incoming.slot->pending = true;
        *entry = incoming;
        ++submitted;
        return true;
    }

    bool pop(HardwareFrame& frame, bool drain) {
        HardwareFrame* first = nullptr;
        for (auto& q : queue)
            if (q.slot && (!first || q.poc < first->poc)) first = &q;
        if (!first || (!drain && first->poc != nextPoc)) return false;
        frame = *first;
        nextPoc = int64_t(first->poc) + 1;
        first->slot->pending = false;
        first->slot = nullptr;
        return true;
    }
};
}  // namespace ct1105_vdh
