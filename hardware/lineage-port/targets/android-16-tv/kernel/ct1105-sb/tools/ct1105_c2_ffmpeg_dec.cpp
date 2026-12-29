// SPDX-License-Identifier: Apache-2.0
/*
 * CT1105-SB (HiSilicon Hi3798CV200) 4-Core Frame-Parallel FFmpeg NEON Codec2 Decoder
 *
 * Automatic VDEC selection for unprotected single-picture 1080p inputs.
 * Codec2 names and standard graphic layout remain unchanged. A HAL-wide
 * reservation bounds CMA pressure when another app opens a second codec.
 * Software implementations:
 *   - c2.ct1105.avc.decoder  (AV_CODEC_ID_H264, 4-thread FF_THREAD_FRAME | FF_THREAD_SLICE)
 *   - c2.ct1105.hevc.decoder (continuous VDEC for supported Main streams, FFmpeg fallback)
 *   - c2.ct1105.vp8.decoder  (live VDEC or AV_CODEC_ID_VP8, 4-thread FF_THREAD_FRAME)
 *   - c2.ct1105.vp9.decoder  (AV_CODEC_ID_VP9,  4-thread FF_THREAD_FRAME | FF_THREAD_SLICE)
 *
 * Optimizations for 4x Cortex-A53 @ 1.596 GHz + Hi3798CV200 VDP V0 NV12 CMA underlay:
 *   1. 4-core frame-level multithreading (FF_THREAD_FRAME) across AVC, HEVC, and VP9
 *      (including automatic vp9_superframe_split for YouTube 1080p60 VOD & Live).
 *   2. Resolution + framerate adaptive in-loop deblocking (skip_loop_filter):
 *        - < 720p / 720p30:   AVDISCARD_DEFAULT (full loop filter)
 *        - 1080p24/30 & 720p60: AVDISCARD_NONREF (zero reference drift, pristine VOD/anime)
 *        - >= 1080p50/60:     AVDISCARD_NONKEY (cuts decode CPU ~36%, sustains 75-85 fps)
 *   3. Zero-drop EAGAIN drain-and-retry in submitInputPacket + 512 KiB AVBufferPool reuse.
 *   4. Dual-thread parallel I420->NV12 write-combined CMA conversion + bottom-row edge padding.
 */

#define LOG_TAG "Ct1105C2FfmpegDec"

#include <algorithm>
#include <arm_neon.h>
#include <atomic>
#include <cinttypes>
#include <condition_variable>
#include <cstdint>
#include <cstring>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <sys/resource.h>
#include <thread>
#include <unistd.h>
#include <vector>

#include <android-base/properties.h>
#include <log/log.h>
#include <media/stagefright/foundation/ColorUtils.h>
#include <media/stagefright/foundation/MediaDefs.h>

#include <C2AllocatorGralloc.h>
#include <C2Debug.h>
#include <C2PlatformSupport.h>
#include <Codec2Mapper.h>
#include <SimpleC2Component.h>
#include <SimpleC2Interface.h>
#include <util/C2InterfaceHelper.h>

extern "C" {
#include <libavcodec/avcodec.h>
#include <libavutil/buffer.h>
#include <libavutil/error.h>
#include <libavutil/frame.h>
#include <libavutil/mem.h>
#include <libavutil/pixdesc.h>
#include <libavutil/pixfmt.h>
}

#include "ct1105_yuv420.h"
#include "ct1105_hevc_vdec.h"
#include "avc/session.h"
#include "submit_worker.h"
#include <type_traits>
#include "vp8/session.h"
#include "vp9/async/session.h"
#include "ct1105_vdec_yuv.h"

extern "C" ::C2ComponentFactory* CreateCt1105IttiamAvcFactory(
    const std::shared_ptr<C2ReflectorHelper>& helper);
extern "C" ::C2ComponentFactory* CreateCt1105IttiamHevcFactory(
    const std::shared_ptr<C2ReflectorHelper>& helper);
extern "C" ::C2ComponentFactory* CreateCt1105LibvpxVp9Factory(
    const std::shared_ptr<C2ReflectorHelper>& helper);

namespace android {
namespace {

enum class CodecKind : uint8_t {
    Avc,
    Hevc,
    Vp8,
    Vp9,
};

constexpr size_t kMinInputBufferSize = 2 * 1024 * 1024;
constexpr size_t kPacketPoolBlockSize = 512 * 1024;
constexpr uint32_t kDefaultInputDelay = 4;
constexpr uint32_t kMaxInputDelay = 16;
constexpr uint32_t kDefaultPipelineDelay = 6;
constexpr uint32_t kMaxPipelineDelay = 16;
constexpr uint32_t kDefaultOutputDelay = 12;
constexpr uint32_t kMaxOutputDelayAvc = 34;
constexpr uint32_t kMaxOutputDelayHevc = 24;
constexpr uint32_t kMaxOutputDelayVp8 = 12;
constexpr uint32_t kMaxOutputDelayVp9 = 18;
constexpr int kTargetWorkerThreads = 4;

inline constexpr uint32_t alignUp(uint32_t v, uint32_t a) {
    return (v + a - 1u) & ~(a - 1u);
}

const char* codecKindMime(CodecKind kind) {
    switch (kind) {
        case CodecKind::Avc:
            return MEDIA_MIMETYPE_VIDEO_AVC;
        case CodecKind::Hevc:
            return MEDIA_MIMETYPE_VIDEO_HEVC;
        case CodecKind::Vp8:
            return MEDIA_MIMETYPE_VIDEO_VP8;
        case CodecKind::Vp9:
            return MEDIA_MIMETYPE_VIDEO_VP9;
    }
    return MEDIA_MIMETYPE_VIDEO_AVC;
}

const char* codecKindLabel(CodecKind kind) {
    switch (kind) {
        case CodecKind::Avc:
            return "AVC";
        case CodecKind::Hevc:
            return "HEVC";
        case CodecKind::Vp8:
            return "VP8";
        case CodecKind::Vp9:
            return "VP9";
    }
    return "AVC";
}

AVCodecID codecKindAvId(CodecKind kind) {
    switch (kind) {
        case CodecKind::Avc:
            return AV_CODEC_ID_H264;
        case CodecKind::Hevc:
            return AV_CODEC_ID_HEVC;
        case CodecKind::Vp8:
            return AV_CODEC_ID_VP8;
        case CodecKind::Vp9:
            return AV_CODEC_ID_VP9;
    }
    return AV_CODEC_ID_H264;
}

uint32_t codecKindMaxOutputDelay(CodecKind kind) {
    switch (kind) {
        case CodecKind::Avc:
            return kMaxOutputDelayAvc;
        case CodecKind::Hevc:
            return kMaxOutputDelayHevc;
        case CodecKind::Vp8:
            return kMaxOutputDelayVp8;
        case CodecKind::Vp9:
            return kMaxOutputDelayVp9;
    }
    return kMaxOutputDelayAvc;
}

bool hasAnnexBStartCode(const uint8_t* data, size_t size) {
    if (!data || size < 4) return false;
    if (data[0] == 0x00 && data[1] == 0x00 && data[2] == 0x01) return true;
    if (data[0] == 0x00 && data[1] == 0x00 && data[2] == 0x00 && data[3] == 0x01) return true;
    return false;
}

void fillEmptyWork(const std::unique_ptr<C2Work>& work) {
    uint32_t flags = 0;
    if (work->input.flags & C2FrameData::FLAG_END_OF_STREAM) {
        flags |= C2FrameData::FLAG_END_OF_STREAM;
    }
    work->worklets.front()->output.flags = static_cast<C2FrameData::flags_t>(flags);
    work->worklets.front()->output.buffers.clear();
    work->worklets.front()->output.ordinal = work->input.ordinal;
    work->workletsProcessed = 1u;
    work->result = C2_OK;
}

// Fast ARM NEON downshift + UV interleave for 9/10/12-bit YUV420P -> 8-bit NV12/YV12
bool copyHighBitYuv420To8Bit(const AVFrame* frame, int shift,
                             const C2PlanarLayout& layout,
                             uint8_t* dstY, uint8_t* dstU, uint8_t* dstV,
                             int width, int height) {
    if (shift <= 0 || shift > 8 || !frame->data[0] || !frame->data[1] || !frame->data[2]) {
        return false;
    }
    const auto& yPlane = layout.planes[C2PlanarLayout::PLANE_Y];
    const auto& uPlane = layout.planes[C2PlanarLayout::PLANE_U];
    const auto& vPlane = layout.planes[C2PlanarLayout::PLANE_V];
    if (layout.type != C2PlanarLayout::TYPE_YUV || layout.numPlanes != 3 ||
        yPlane.colInc != 1 || (uPlane.colInc != 1 && uPlane.colInc != 2) ||
        uPlane.colInc != vPlane.colInc) {
        return false;
    }

    const int srcYStride16 = frame->linesize[0] / 2;
    const int srcUStride16 = frame->linesize[1] / 2;
    const int srcVStride16 = frame->linesize[2] / 2;
    const uint16_t* srcY = reinterpret_cast<const uint16_t*>(frame->data[0]);
    const uint16_t* srcU = reinterpret_cast<const uint16_t*>(frame->data[1]);
    const uint16_t* srcV = reinterpret_cast<const uint16_t*>(frame->data[2]);

    for (int r = 0; r < height; ++r) {
        const uint16_t* sy = srcY + r * srcYStride16;
        uint8_t* dy = dstY + r * yPlane.rowInc;
        int c = 0;
        if (shift == 2) {
            for (; c + 16 <= width; c += 16) {
                uint16x8_t y0 = vld1q_u16(sy + c);
                uint16x8_t y1 = vld1q_u16(sy + c + 8);
                uint8x8_t n0 = vshrn_n_u16(y0, 2);
                uint8x8_t n1 = vshrn_n_u16(y1, 2);
                vst1q_u8(dy + c, vcombine_u8(n0, n1));
            }
        }
        for (; c < width; ++c) {
            dy[c] = static_cast<uint8_t>(sy[c] >> shift);
        }
    }

    const int cw = (width + 1) / 2;
    const int ch = (height + 1) / 2;
    const bool planar = (uPlane.colInc == 1);
    uint8_t* packed = nullptr;
    bool uvOrder = true;
    if (!planar) {
        if (dstV == dstU + 1) {
            packed = dstU;
            uvOrder = true;
        } else if (dstU == dstV + 1) {
            packed = dstV;
            uvOrder = false;
        } else {
            return false;
        }
    }

    for (int r = 0; r < ch; ++r) {
        const uint16_t* su = srcU + r * srcUStride16;
        const uint16_t* sv = srcV + r * srcVStride16;
        if (planar) {
            uint8_t* du = dstU + r * uPlane.rowInc;
            uint8_t* dv = dstV + r * vPlane.rowInc;
            for (int c = 0; c < cw; ++c) {
                du[c] = static_cast<uint8_t>(su[c] >> shift);
                dv[c] = static_cast<uint8_t>(sv[c] >> shift);
            }
        } else {
            uint8_t* duv = packed + r * uPlane.rowInc;
            int c = 0;
            if (shift == 2) {
                for (; c + 8 <= cw; c += 8) {
                    uint8x8_t u8 = vshrn_n_u16(vld1q_u16(su + c), 2);
                    uint8x8_t v8 = vshrn_n_u16(vld1q_u16(sv + c), 2);
                    uint8x8x2_t pair = uvOrder ? uint8x8x2_t{{u8, v8}} : uint8x8x2_t{{v8, u8}};
                    vst2_u8(duv + c * 2, pair);
                }
            }
            for (; c < cw; ++c) {
                const uint8_t uVal = static_cast<uint8_t>(su[c] >> shift);
                const uint8_t vVal = static_cast<uint8_t>(sv[c] >> shift);
                duv[c * 2] = uvOrder ? uVal : vVal;
                duv[c * 2 + 1] = uvOrder ? vVal : uVal;
            }
        }
    }
    return true;
}

// Persistent 2nd-thread helper for splitting 1080p60 I420->NV12 CMA writes across 2 cores
class YuvSliceWorker {
public:
    YuvSliceWorker() = default;
    ~YuvSliceWorker() { stop(); }

    void start() {
        std::lock_guard<std::mutex> lock(mMutex);
        if (mRunning) return;
        mStop = false;
        mRunning = true;
        mThread = std::thread(&YuvSliceWorker::threadLoop, this);
    }

    void stop() {
        std::thread toJoin;
        {
            std::lock_guard<std::mutex> lock(mMutex);
            if (!mRunning) return;
            mStop = true;
            mRunning = false;
            toJoin = std::move(mThread);
        }
        mCvWork.notify_all();
        if (toJoin.joinable()) {
            toJoin.join();
        }
    }

    // Use the same worker already running for FFmpeg. Only the caller
    // starts/ends DMA read access, after both disjoint strip ranges finish.
    bool runTileCopy(const uint8_t* tiled, const C2PlanarLayout& layout,
                      uint8_t* dstY, uint8_t* dstU, uint8_t* dstV, int width, int height,
                      unsigned codedW = 0, unsigned codedH = 0) {
        if (height < 64) return false;
        const unsigned totalStrips = (static_cast<unsigned>(height) + 15u) / 16u;
        const unsigned midStrip = totalStrips / 2u;
        if (midStrip == 0u)
            return ct1105::copyVdec420(tiled, layout, dstY, dstU, dstV, width, height,
                                       0u, totalStrips, codedW, codedH);
        uint64_t ticket;
        {
            std::lock_guard<std::mutex> lock(mMutex);
            if (!mRunning)
                return ct1105::copyVdec420(tiled, layout, dstY, dstU, dstV, width, height,
                                           0u, totalStrips, codedW, codedH);
            mJob = Job{.srcY=tiled, .layout=&layout, .dstY=dstY, .dstU=dstU, .dstV=dstV,
                       .width=width, .height=height, .rowStart=static_cast<int>(midStrip),
                       .rowEnd=static_cast<int>(totalStrips), .codedW=codedW, .codedH=codedH,
                       .fromTile=true};
            ticket = ++mSubmittedTicket;
        }
        mCvWork.notify_one();
        bool upper = ct1105::copyVdec420(tiled, layout, dstY, dstU, dstV, width, height,
                                         0u, midStrip, codedW, codedH);
        std::unique_lock<std::mutex> lock(mMutex);
        mCvDone.wait(lock, [&]() { return mCompletedTicket >= ticket; });
        return upper && mLastResult;
    }

    bool runParallelYuv420(const uint8_t* srcY, size_t sy,
                           const uint8_t* srcU, size_t su,
                           const uint8_t* srcV, size_t sv,
                           const C2PlanarLayout& layout,
                           uint8_t* dstY, uint8_t* dstU, uint8_t* dstV,
                           int width, int height) {
        const int midRow = (height / 2) & ~1;
        if (midRow <= 0 || midRow >= height) {
            return ct1105::copyYuv8To420(
                ct1105::Sampling::Yuv420, srcY, sy, srcU, su, srcV, sv,
                layout, dstY, dstU, dstV, width, height);
        }

        uint64_t ticket = 0;
        {
            std::lock_guard<std::mutex> lock(mMutex);
            if (!mRunning) {
                return ct1105::copyYuv8To420(
                    ct1105::Sampling::Yuv420, srcY, sy, srcU, su, srcV, sv,
                    layout, dstY, dstU, dstV, width, height);
            }
            mJob = Job{
                .srcY = srcY,
                .sy = sy,
                .srcU = srcU,
                .su = su,
                .srcV = srcV,
                .sv = sv,
                .layout = &layout,
                .dstY = dstY,
                .dstU = dstU,
                .dstV = dstV,
                .width = width,
                .height = height,
                .rowStart = midRow,
                .rowEnd = height,
            };
            ticket = ++mSubmittedTicket;
        }
        mCvWork.notify_one();

        const bool topOk = ct1105::copyYuv420SliceTo420(
            srcY, sy, srcU, su, srcV, sv,
            layout, dstY, dstU, dstV, width, height, 0, midRow);

        bool bottomOk = false;
        {
            std::unique_lock<std::mutex> lock(mMutex);
            mCvDone.wait(lock, [&]() { return mCompletedTicket >= ticket || mStop; });
            bottomOk = mLastResult;
        }
        return topOk && bottomOk;
    }

private:
    struct Job {
        const uint8_t* srcY = nullptr;
        size_t sy = 0;
        const uint8_t* srcU = nullptr;
        size_t su = 0;
        const uint8_t* srcV = nullptr;
        size_t sv = 0;
        const C2PlanarLayout* layout = nullptr;
        uint8_t* dstY = nullptr;
        uint8_t* dstU = nullptr;
        uint8_t* dstV = nullptr;
        int width = 0;
        int height = 0;
        int rowStart = 0;
        int rowEnd = 0;
        unsigned codedW = 0;
        unsigned codedH = 0;
        bool fromTile = false;
    };

    void threadLoop() {
        (void)setpriority(PRIO_PROCESS, 0, -10);
        uint64_t seenTicket = 0;
        while (true) {
            Job job;
            uint64_t ticket = 0;
            {
                std::unique_lock<std::mutex> lock(mMutex);
                mCvWork.wait(lock, [&]() { return mStop || mSubmittedTicket > seenTicket; });
                if (mStop && mSubmittedTicket == seenTicket) return;
                job = mJob;
                ticket = mSubmittedTicket;
            }
            const bool ok = job.fromTile
                ? ct1105::copyVdec420(job.srcY, *job.layout, job.dstY, job.dstU, job.dstV,
                                     job.width, job.height,
                                     static_cast<unsigned>(job.rowStart),
                                     static_cast<unsigned>(job.rowEnd),
                                     job.codedW, job.codedH)
                : ct1105::copyYuv420SliceTo420(
                job.srcY, job.sy, job.srcU, job.su, job.srcV, job.sv,
                *job.layout, job.dstY, job.dstU, job.dstV,
                job.width, job.height, job.rowStart, job.rowEnd);
            {
                std::lock_guard<std::mutex> lock(mMutex);
                mLastResult = ok;
                seenTicket = ticket;
                mCompletedTicket = ticket;
            }
            mCvDone.notify_one();
        }
    }

    std::mutex mMutex;
    std::condition_variable mCvWork;
    std::condition_variable mCvDone;
    std::thread mThread;
    Job mJob;
    uint64_t mSubmittedTicket = 0;
    uint64_t mCompletedTicket = 0;
    bool mLastResult = false;
    bool mRunning = false;
    bool mStop = false;
};

struct DroppedWorkQueue {
    std::mutex mutex;
    uint64_t generation = 1;
    std::vector<uint64_t> indices;
};

struct FrameOpaqueTag {
    std::shared_ptr<DroppedWorkQueue> queue;
    uint64_t frameIndex = 0;
    uint64_t generation = 0;
    std::atomic<bool> delivered{false};
};

void onFrameOpaqueFree(void* /*opaque*/, uint8_t* data) {
    auto* tag = reinterpret_cast<FrameOpaqueTag*>(data);
    if (!tag) return;
    if (!tag->delivered.load(std::memory_order_relaxed) && tag->queue) {
        std::lock_guard<std::mutex> lock(tag->queue->mutex);
        if (tag->generation == tag->queue->generation) {
            tag->queue->indices.push_back(tag->frameIndex);
        }
    }
    delete tag;
}

class Ct1105FfmpegIntfImpl : public SimpleInterface<void>::BaseParams {
public:
    Ct1105FfmpegIntfImpl(const std::shared_ptr<C2ReflectorHelper>& helper,
                         const char* componentName,
                         CodecKind kind)
        : SimpleInterface<void>::BaseParams(
              helper,
              componentName,
              C2Component::KIND_DECODER,
              C2Component::DOMAIN_VIDEO,
              codecKindMime(kind)),
          mKind(kind) {
        noPrivateBuffers();
        noInputReferences();
        noOutputReferences();
        noTimeStretch();

        addParameter(
            DefineParam(mActualInputDelay, C2_PARAMKEY_INPUT_DELAY)
                .withDefault(new C2PortActualDelayTuning::input(kDefaultInputDelay))
                .withFields({C2F(mActualInputDelay, value).inRange(0, kMaxInputDelay)})
                .withSetter(Setter<decltype(*mActualInputDelay)>::StrictValueWithNoDeps)
                .build());

        addParameter(
            DefineParam(mActualPipelineDelay, C2_PARAMKEY_PIPELINE_DELAY)
                .withDefault(new C2ActualPipelineDelayTuning(kDefaultPipelineDelay))
                .withFields({C2F(mActualPipelineDelay, value).inRange(0, kMaxPipelineDelay)})
                .withSetter(Setter<decltype(*mActualPipelineDelay)>::StrictValueWithNoDeps)
                .build());

        const uint32_t maxDelay = codecKindMaxOutputDelay(kind);
        addParameter(
            DefineParam(mActualOutputDelay, C2_PARAMKEY_OUTPUT_DELAY)
                .withDefault(new C2PortActualDelayTuning::output(kDefaultOutputDelay))
                .withFields({C2F(mActualOutputDelay, value).inRange(0, maxDelay)})
                .withSetter(Setter<decltype(*mActualOutputDelay)>::StrictValueWithNoDeps)
                .build());

        addParameter(
            DefineParam(mAttrib, C2_PARAMKEY_COMPONENT_ATTRIBUTES)
                .withConstValue(new C2ComponentAttributesSetting(C2Component::ATTRIB_IS_TEMPORAL))
                .build());

        addParameter(
            DefineParam(mSize, C2_PARAMKEY_PICTURE_SIZE)
                .withDefault(new C2StreamPictureSizeInfo::output(0u, 320, 240))
                .withFields({
                    C2F(mSize, width).inRange(2, 4096, 2),
                    C2F(mSize, height).inRange(2, 4096, 2),
                })
                .withSetter(SizeSetter)
                .build());

        addParameter(
            DefineParam(mMaxSize, C2_PARAMKEY_MAX_PICTURE_SIZE)
                .withDefault(new C2StreamMaxPictureSizeTuning::output(0u, 320, 240))
                .withFields({
                    C2F(mSize, width).inRange(2, 4096, 2),
                    C2F(mSize, height).inRange(2, 4096, 2),
                })
                .withSetter(MaxPictureSizeSetter, mSize)
                .build());

        if (kind == CodecKind::Hevc) {
            addParameter(
                DefineParam(mProfileLevel, C2_PARAMKEY_PROFILE_LEVEL)
                    .withDefault(new C2StreamProfileLevelInfo::input(
                        0u, C2Config::PROFILE_HEVC_MAIN, C2Config::LEVEL_HEVC_MAIN_5_1))
                    .withFields({
                        C2F(mProfileLevel, profile).oneOf({
                            C2Config::PROFILE_HEVC_MAIN,
                            C2Config::PROFILE_HEVC_MAIN_STILL,
                            C2Config::PROFILE_HEVC_MAIN_10,
                        }),
                        C2F(mProfileLevel, level).oneOf({
                            C2Config::LEVEL_HEVC_MAIN_1,
                            C2Config::LEVEL_HEVC_MAIN_2, C2Config::LEVEL_HEVC_MAIN_2_1,
                            C2Config::LEVEL_HEVC_MAIN_3, C2Config::LEVEL_HEVC_MAIN_3_1,
                            C2Config::LEVEL_HEVC_MAIN_4, C2Config::LEVEL_HEVC_MAIN_4_1,
                            C2Config::LEVEL_HEVC_MAIN_5, C2Config::LEVEL_HEVC_MAIN_5_1,
                            C2Config::LEVEL_HEVC_MAIN_5_2, C2Config::LEVEL_HEVC_HIGH_4,
                            C2Config::LEVEL_HEVC_HIGH_4_1, C2Config::LEVEL_HEVC_HIGH_5,
                            C2Config::LEVEL_HEVC_HIGH_5_1, C2Config::LEVEL_HEVC_HIGH_5_2,
                        }),
                    })
                    .withSetter(ProfileLevelSetter, mSize)
                    .build());
        } else if (kind == CodecKind::Vp8) {
            addParameter(
                DefineParam(mProfileLevel, C2_PARAMKEY_PROFILE_LEVEL)
                    .withDefault(new C2StreamProfileLevelInfo::input(
                        0u, C2Config::PROFILE_VP8_0, C2Config::LEVEL_UNUSED))
                    .withFields({
                        C2F(mProfileLevel, profile).equalTo(C2Config::PROFILE_VP8_0),
                        C2F(mProfileLevel, level).equalTo(C2Config::LEVEL_UNUSED),
                    })
                    .withSetter(ProfileLevelSetter, mSize)
                    .build());
        } else if (kind == CodecKind::Vp9) {
            addParameter(
                DefineParam(mProfileLevel, C2_PARAMKEY_PROFILE_LEVEL)
                    .withDefault(new C2StreamProfileLevelInfo::input(
                        0u, C2Config::PROFILE_VP9_0, C2Config::LEVEL_VP9_5))
                    .withFields({
                        C2F(mProfileLevel, profile).oneOf({
                            C2Config::PROFILE_VP9_0,
                            C2Config::PROFILE_VP9_2,
                        }),
                        C2F(mProfileLevel, level).oneOf({
                            C2Config::LEVEL_VP9_1,
                            C2Config::LEVEL_VP9_1_1,
                            C2Config::LEVEL_VP9_2,
                            C2Config::LEVEL_VP9_2_1,
                            C2Config::LEVEL_VP9_3,
                            C2Config::LEVEL_VP9_3_1,
                            C2Config::LEVEL_VP9_4,
                            C2Config::LEVEL_VP9_4_1,
                            C2Config::LEVEL_VP9_5,
                        }),
                    })
                    .withSetter(ProfileLevelSetter, mSize)
                    .build());
        } else {
            addParameter(
                DefineParam(mProfileLevel, C2_PARAMKEY_PROFILE_LEVEL)
                    .withDefault(new C2StreamProfileLevelInfo::input(
                        0u, C2Config::PROFILE_AVC_CONSTRAINED_BASELINE, C2Config::LEVEL_AVC_5_2))
                    .withFields({
                        C2F(mProfileLevel, profile).oneOf({
                            C2Config::PROFILE_AVC_CONSTRAINED_BASELINE,
                            C2Config::PROFILE_AVC_BASELINE,
                            C2Config::PROFILE_AVC_MAIN,
                            C2Config::PROFILE_AVC_CONSTRAINED_HIGH,
                            C2Config::PROFILE_AVC_PROGRESSIVE_HIGH,
                            C2Config::PROFILE_AVC_HIGH,
                            C2Config::PROFILE_AVC_HIGH_10,
                        }),
                        C2F(mProfileLevel, level).oneOf({
                            C2Config::LEVEL_AVC_1, C2Config::LEVEL_AVC_1B, C2Config::LEVEL_AVC_1_1,
                            C2Config::LEVEL_AVC_1_2, C2Config::LEVEL_AVC_1_3,
                            C2Config::LEVEL_AVC_2, C2Config::LEVEL_AVC_2_1, C2Config::LEVEL_AVC_2_2,
                            C2Config::LEVEL_AVC_3, C2Config::LEVEL_AVC_3_1, C2Config::LEVEL_AVC_3_2,
                            C2Config::LEVEL_AVC_4, C2Config::LEVEL_AVC_4_1, C2Config::LEVEL_AVC_4_2,
                            C2Config::LEVEL_AVC_5, C2Config::LEVEL_AVC_5_1, C2Config::LEVEL_AVC_5_2,
                        }),
                    })
                    .withSetter(ProfileLevelSetter, mSize)
                    .build());
        }

        addParameter(
            DefineParam(mMaxInputSize, C2_PARAMKEY_INPUT_MAX_BUFFER_SIZE)
                .withDefault(new C2StreamMaxBufferSizeInfo::input(0u, kMinInputBufferSize))
                .withFields({C2F(mMaxInputSize, value).any()})
                .calculatedAs(MaxInputSizeSetter, mMaxSize)
                .build());

        std::shared_ptr<C2StreamColorInfo::output> defaultColorInfo =
            C2StreamColorInfo::output::AllocShared(
                {C2ChromaOffsetStruct::ITU_YUV_420_0()}, 0u, 8u, C2Color::YUV_420);
        helper->addStructDescriptors<C2ChromaOffsetStruct>();

        addParameter(
            DefineParam(mColorInfo, C2_PARAMKEY_CODED_COLOR_INFO)
                .withConstValue(defaultColorInfo)
                .build());

        addParameter(
            DefineParam(mDefaultColorAspects, C2_PARAMKEY_DEFAULT_COLOR_ASPECTS)
                .withDefault(new C2StreamColorAspectsTuning::output(
                    0u, C2Color::RANGE_UNSPECIFIED, C2Color::PRIMARIES_UNSPECIFIED,
                    C2Color::TRANSFER_UNSPECIFIED, C2Color::MATRIX_UNSPECIFIED))
                .withFields({
                    C2F(mDefaultColorAspects, range).inRange(
                        C2Color::RANGE_UNSPECIFIED, C2Color::RANGE_OTHER),
                    C2F(mDefaultColorAspects, primaries).inRange(
                        C2Color::PRIMARIES_UNSPECIFIED, C2Color::PRIMARIES_OTHER),
                    C2F(mDefaultColorAspects, transfer).inRange(
                        C2Color::TRANSFER_UNSPECIFIED, C2Color::TRANSFER_OTHER),
                    C2F(mDefaultColorAspects, matrix).inRange(
                        C2Color::MATRIX_UNSPECIFIED, C2Color::MATRIX_OTHER),
                })
                .withSetter(DefaultColorAspectsSetter)
                .build());

        addParameter(
            DefineParam(mCodedColorAspects, C2_PARAMKEY_VUI_COLOR_ASPECTS)
                .withDefault(new C2StreamColorAspectsInfo::input(
                    0u, C2Color::RANGE_LIMITED, C2Color::PRIMARIES_UNSPECIFIED,
                    C2Color::TRANSFER_UNSPECIFIED, C2Color::MATRIX_UNSPECIFIED))
                .withFields({
                    C2F(mCodedColorAspects, range).inRange(
                        C2Color::RANGE_UNSPECIFIED, C2Color::RANGE_OTHER),
                    C2F(mCodedColorAspects, primaries).inRange(
                        C2Color::PRIMARIES_UNSPECIFIED, C2Color::PRIMARIES_OTHER),
                    C2F(mCodedColorAspects, transfer).inRange(
                        C2Color::TRANSFER_UNSPECIFIED, C2Color::TRANSFER_OTHER),
                    C2F(mCodedColorAspects, matrix).inRange(
                        C2Color::MATRIX_UNSPECIFIED, C2Color::MATRIX_OTHER),
                })
                .withSetter(CodedColorAspectsSetter)
                .build());

        addParameter(
            DefineParam(mColorAspects, C2_PARAMKEY_COLOR_ASPECTS)
                .withDefault(new C2StreamColorAspectsInfo::output(
                    0u, C2Color::RANGE_UNSPECIFIED, C2Color::PRIMARIES_UNSPECIFIED,
                    C2Color::TRANSFER_UNSPECIFIED, C2Color::MATRIX_UNSPECIFIED))
                .withFields({
                    C2F(mColorAspects, range).inRange(
                        C2Color::RANGE_UNSPECIFIED, C2Color::RANGE_OTHER),
                    C2F(mColorAspects, primaries).inRange(
                        C2Color::PRIMARIES_UNSPECIFIED, C2Color::PRIMARIES_OTHER),
                    C2F(mColorAspects, transfer).inRange(
                        C2Color::TRANSFER_UNSPECIFIED, C2Color::TRANSFER_OTHER),
                    C2F(mColorAspects, matrix).inRange(
                        C2Color::MATRIX_UNSPECIFIED, C2Color::MATRIX_OTHER),
                })
                .withSetter(ColorAspectsSetter, mDefaultColorAspects, mCodedColorAspects)
                .build());

        addParameter(
            DefineParam(mPixelFormat, C2_PARAMKEY_PIXEL_FORMAT)
                .withConstValue(new C2StreamPixelFormatInfo::output(
                    0u, HAL_PIXEL_FORMAT_YCBCR_420_888))
                .build());
    }

    static C2R SizeSetter(bool /*mayBlock*/,
                          const C2P<C2StreamPictureSizeInfo::output>& oldMe,
                          C2P<C2StreamPictureSizeInfo::output>& me) {
        C2R res = C2R::Ok();
        if (!me.F(me.v.width).supportsAtAll(me.v.width)) {
            res = res.plus(C2SettingResultBuilder::BadValue(me.F(me.v.width)));
            me.set().width = oldMe.v.width;
        }
        if (!me.F(me.v.height).supportsAtAll(me.v.height)) {
            res = res.plus(C2SettingResultBuilder::BadValue(me.F(me.v.height)));
            me.set().height = oldMe.v.height;
        }
        return res;
    }

    static C2R MaxPictureSizeSetter(bool /*mayBlock*/,
                                    C2P<C2StreamMaxPictureSizeTuning::output>& me,
                                    const C2P<C2StreamPictureSizeInfo::output>& size) {
        me.set().width = c2_min(c2_max(me.v.width, size.v.width), 4096u);
        me.set().height = c2_min(c2_max(me.v.height, size.v.height), 4096u);
        return C2R::Ok();
    }

    static C2R MaxInputSizeSetter(bool /*mayBlock*/,
                                  C2P<C2StreamMaxBufferSizeInfo::input>& me,
                                  const C2P<C2StreamMaxPictureSizeTuning::output>& maxSize) {
        me.set().value = c2_max(
            (((maxSize.v.width + 15) / 16) * ((maxSize.v.height + 15) / 16) * 192),
            kMinInputBufferSize);
        return C2R::Ok();
    }

    static C2R ProfileLevelSetter(bool /*mayBlock*/,
                                  C2P<C2StreamProfileLevelInfo::input>& /*me*/,
                                  const C2P<C2StreamPictureSizeInfo::output>& /*size*/) {
        return C2R::Ok();
    }

    static C2R DefaultColorAspectsSetter(bool /*mayBlock*/,
                                         C2P<C2StreamColorAspectsTuning::output>& me) {
        if (me.v.range > C2Color::RANGE_OTHER) me.set().range = C2Color::RANGE_OTHER;
        if (me.v.primaries > C2Color::PRIMARIES_OTHER) me.set().primaries = C2Color::PRIMARIES_OTHER;
        if (me.v.transfer > C2Color::TRANSFER_OTHER) me.set().transfer = C2Color::TRANSFER_OTHER;
        if (me.v.matrix > C2Color::MATRIX_OTHER) me.set().matrix = C2Color::MATRIX_OTHER;
        return C2R::Ok();
    }

    static C2R CodedColorAspectsSetter(bool /*mayBlock*/,
                                       C2P<C2StreamColorAspectsInfo::input>& me) {
        if (me.v.range > C2Color::RANGE_OTHER) me.set().range = C2Color::RANGE_OTHER;
        if (me.v.primaries > C2Color::PRIMARIES_OTHER) me.set().primaries = C2Color::PRIMARIES_OTHER;
        if (me.v.transfer > C2Color::TRANSFER_OTHER) me.set().transfer = C2Color::TRANSFER_OTHER;
        if (me.v.matrix > C2Color::MATRIX_OTHER) me.set().matrix = C2Color::MATRIX_OTHER;
        return C2R::Ok();
    }

    static C2R ColorAspectsSetter(bool /*mayBlock*/,
                                  C2P<C2StreamColorAspectsInfo::output>& me,
                                  const C2P<C2StreamColorAspectsTuning::output>& def,
                                  const C2P<C2StreamColorAspectsInfo::input>& coded) {
        me.set().range = coded.v.range == RANGE_UNSPECIFIED ? def.v.range : coded.v.range;
        me.set().primaries = coded.v.primaries == PRIMARIES_UNSPECIFIED
                                 ? def.v.primaries
                                 : coded.v.primaries;
        me.set().transfer = coded.v.transfer == TRANSFER_UNSPECIFIED
                                ? def.v.transfer
                                : coded.v.transfer;
        me.set().matrix = coded.v.matrix == MATRIX_UNSPECIFIED ? def.v.matrix : coded.v.matrix;
        return C2R::Ok();
    }

    std::shared_ptr<C2StreamColorAspectsInfo::output> getColorAspects_l() {
        return mColorAspects;
    }

    uint32_t getConfiguredWidth_l() const { return mSize ? mSize->width : 320u; }
    uint32_t getConfiguredHeight_l() const { return mSize ? mSize->height : 240u; }

    CodecKind kind() const { return mKind; }

private:
    CodecKind mKind;
    std::shared_ptr<C2StreamProfileLevelInfo::input> mProfileLevel;
    std::shared_ptr<C2StreamPictureSizeInfo::output> mSize;
    std::shared_ptr<C2StreamMaxPictureSizeTuning::output> mMaxSize;
    std::shared_ptr<C2StreamMaxBufferSizeInfo::input> mMaxInputSize;
    std::shared_ptr<C2StreamColorInfo::output> mColorInfo;
    std::shared_ptr<C2StreamColorAspectsInfo::input> mCodedColorAspects;
    std::shared_ptr<C2StreamColorAspectsTuning::output> mDefaultColorAspects;
    std::shared_ptr<C2StreamColorAspectsInfo::output> mColorAspects;
    std::shared_ptr<C2StreamPixelFormatInfo::output> mPixelFormat;
};

// One contiguous decoding workspace per process. Do not hold a mutex
// across Codec2 calls (process/flush/release may run on different threads).
class VdecReservation {
    inline static std::atomic_flag busy = ATOMIC_FLAG_INIT;
    bool held = false;
public:
    VdecReservation() = default;
    VdecReservation(const VdecReservation&) = delete;
    VdecReservation& operator=(const VdecReservation&) = delete;
    bool acquire() {
        if (!held) held = !busy.test_and_set(std::memory_order_acquire);
        return held;
    }
    void release() {
        if (held) {
            busy.clear(std::memory_order_release);
            held = false;
        }
    }
    ~VdecReservation() { release(); }
};

class Ct1105FfmpegDec : public SimpleC2Component {
public:
    Ct1105FfmpegDec(const char* name,
                    c2_node_id_t id,
                    const std::shared_ptr<Ct1105FfmpegIntfImpl>& intfImpl)
        : SimpleC2Component(
              std::make_shared<SimpleInterface<Ct1105FfmpegIntfImpl>>(name, id, intfImpl)),
          mIntf(intfImpl),
          mKind(intfImpl->kind()),
          mCodecId(codecKindAvId(intfImpl->kind())),
          mMaxOutputDelay(codecKindMaxOutputDelay(intfImpl->kind())),
          mDroppedQueue(std::make_shared<DroppedWorkQueue>()) {
        av_log_set_level(AV_LOG_QUIET);
    }

    ~Ct1105FfmpegDec() override {
        onRelease();
    }

    c2_status_t onInit() override {
        mSignalledError = false;
        mSignalledOutputEos = false;
        mOutputDelay = kDefaultOutputDelay;
        mFast1080p60 = mKind != CodecKind::Vp8 &&
                ::android::base::GetBoolProperty("persist.ct1105.c2.fast1080p60", true);
        resetFpsTracker();
        mCodec = avcodec_find_decoder(mCodecId);
        if (!mCodec) {
            ALOGE("FFmpeg decoder missing for codecId=%d", static_cast<int>(mCodecId));
            return C2_CORRUPTED;
        }
        mPacket = av_packet_alloc();
        mFrame = av_frame_alloc();
        if (!mPacket || !mFrame) {
            ALOGE("Failed to allocate AVPacket/AVFrame");
            return C2_NO_MEMORY;
        }
        if (!mPktPool) {
            mPktPool = av_buffer_pool_init(kPacketPoolBlockSize, nullptr);
        }
        mYuvWorker.start();
        ALOGI("Initialized CT1105 %s decoder (fast1080p60=%d)",
              codecKindLabel(mKind), mFast1080p60 ? 1 : 0);
        return C2_OK;
    }

    c2_status_t onStop() override {
        bumpFlushGeneration();
        closeContext();
        mPendingCsd.clear();
        resetFpsTracker();
        mSignalledError = false;
        mSignalledOutputEos = false;
        return C2_OK;
    }

    void onReset() override {
        (void)onStop();
    }

    void onRelease() override {
        bumpFlushGeneration();
        mYuvWorker.stop();
        closeContext();
        mPendingCsd.clear();
        if (mFrame) {
            av_frame_free(&mFrame);
        }
        if (mPacket) {
            av_packet_free(&mPacket);
        }
        if (mPktPool) {
            av_buffer_pool_uninit(&mPktPool);
        }
    }

    c2_status_t onFlush_sm() override {
        resetVdec();
        bumpFlushGeneration();
        if (mCtx && avcodec_is_open(mCtx)) {
            avcodec_flush_buffers(mCtx);
        }
        mPrevOutPts = INT64_MIN;
        mSignalledError = false;
        mSignalledOutputEos = false;
        return C2_OK;
    }

    void process(const std::unique_ptr<C2Work>& work,
                 const std::shared_ptr<C2BlockPool>& pool) override {
        work->result = C2_OK;
        work->workletsProcessed = 0u;
        work->worklets.front()->output.configUpdate.clear();
        work->worklets.front()->output.flags = work->input.flags;

        if (mSignalledError || mSignalledOutputEos) {
            fillEmptyWork(work);
            work->result = C2_BAD_VALUE;
            return;
        }

        size_t inSize = 0u;
        const uint8_t* inData = nullptr;
        std::optional<C2ReadView> rViewOpt;
        if (!work->input.buffers.empty()) {
            rViewOpt.emplace(work->input.buffers[0]->data().linearBlocks().front().map().get());
            inSize = rViewOpt->capacity();
            if (inSize && rViewOpt->error()) {
                ALOGE("Input linear block map failed: %d", rViewOpt->error());
                work->result = rViewOpt->error();
                work->workletsProcessed = 1u;
                return;
            }
            inData = rViewOpt->data();
        }

        const bool isCodecConfig = (work->input.flags & C2FrameData::FLAG_CODEC_CONFIG) != 0;
        const bool isEos = (work->input.flags & C2FrameData::FLAG_END_OF_STREAM) != 0;
        const uint64_t currentIndex = work->input.ordinal.frameIndex.peeku();

        if (isCodecConfig) {
            // VP8/VP9 CodecPrivate is not an Annex B initialization packet.
            if (mKind != CodecKind::Vp8 && mKind != CodecKind::Vp9 && inSize > 0 && inData != nullptr) {
                mPendingCsd.insert(mPendingCsd.end(), inData, inData + inSize);
            }
            rViewOpt.reset();
            work->input.buffers.clear();
            if (isEos) {
                if (mCtx && avcodec_is_open(mCtx)) {
                    (void)drainInternal(DRAIN_COMPONENT_WITH_EOS, pool, work);
                } else {
                    fillEmptyWork(work);
                }
                mSignalledOutputEos = true;
                return;
            }
            fillEmptyWork(work);
            return;
        }

        bool submittedPacket = false;
        if (inSize > 0 && inData != nullptr) {
            if (!ensureContextOpen()) {
                rViewOpt.reset();
                work->input.buffers.clear();
                mSignalledError = true;
                work->result = C2_CORRUPTED;
                work->workletsProcessed = 1u;
                return;
            }

            const int64_t timestampUs =
                static_cast<int64_t>(work->input.ordinal.timestamp.peekull());
            observeInputTimestamp(timestampUs);
            if (!mVdec && !mAvcVdec && !mVp9Vdec && !mVp8Vdec) updateSkipLoopFilterPolicy();

            const bool hw = tryVdec(inData, inSize, currentIndex, timestampUs, pool, work, isEos);
            const bool ok = hw || submitInputPacket(
                inData, inSize, currentIndex, timestampUs, pool, work, isEos);
            // Release input C2Buffer immediately so InputBufferManager returns slot to client
            rViewOpt.reset();
            work->input.buffers.clear();

            if (!ok) {
                // Non-fatal bitstream corruption: complete this work empty so live stream continues
                reapDroppedWorks(work, isEos);
                if (isEos) {
                    (void)drainInternal(DRAIN_COMPONENT_WITH_EOS, pool, work);
                    mSignalledOutputEos = true;
                } else if (work->workletsProcessed == 0u) {
                    fillEmptyWork(work);
                }
                return;
            }
            submittedPacket = true;
            if (!hw) receiveAvailableFrames(pool, work, isEos);
        } else {
            rViewOpt.reset();
            work->input.buffers.clear();
        }

        reapDroppedWorks(work, isEos);

        if (isEos) {
            if (mCtx && avcodec_is_open(mCtx)) {
                (void)drainInternal(DRAIN_COMPONENT_WITH_EOS, pool, work);
            } else if (work->workletsProcessed == 0u) {
                fillEmptyWork(work);
            }
            mSignalledOutputEos = true;
        } else if (!submittedPacket && work->workletsProcessed == 0u) {
            fillEmptyWork(work);
        }
    }

    c2_status_t drain(uint32_t drainMode,
                      const std::shared_ptr<C2BlockPool>& pool) override {
        return drainInternal(drainMode, pool, nullptr);
    }

private:
    struct VuiColorAspects {
        uint8_t primaries = 2;
        uint8_t transfer = 2;
        uint8_t coeffs = 2;
        uint8_t fullRange = 0;
        bool operator==(const VuiColorAspects& o) const {
            return primaries == o.primaries && transfer == o.transfer &&
                   coeffs == o.coeffs && fullRange == o.fullRange;
        }
    };

    void resetFpsTracker() {
        mPrevOutPts = INT64_MIN;
        mInWindowCount = 0;
        mInWindowMinPts = INT64_MAX;
        mInWindowMaxPts = INT64_MIN;
        mHighFpsStreak = 0;
        mLowFpsStreak = 0;
        mIsHighFps = false;
        mLoggedLoopFilter = AVDISCARD_DEFAULT;
        mLoggedHighFps = false;
    }

    // Reorder-invariant 8-packet sliding span detector so B-frame 1080p60 engages before frame 8
    void observeInputTimestamp(int64_t ptsUs) {
        if (ptsUs < 0) return;
        mInWindowMinPts = std::min(mInWindowMinPts, ptsUs);
        mInWindowMaxPts = std::max(mInWindowMaxPts, ptsUs);
        if (++mInWindowCount >= 8) {
            const int64_t span = mInWindowMaxPts - mInWindowMinPts;
            const int64_t avgDt = span / 7;
            if (avgDt >= 4000 && avgDt <= 23500) {
                mIsHighFps = true;
            }
            mInWindowCount = 1;
            mInWindowMinPts = ptsUs;
            mInWindowMaxPts = ptsUs;
        }
    }

    void observeOutputTimestamp(int64_t ptsUs) {
        if (ptsUs != AV_NOPTS_VALUE && mPrevOutPts != INT64_MIN) {
            const int64_t dt = ptsUs - mPrevOutPts;
            if (dt >= 4000 && dt <= 23500) {
                mHighFpsStreak = std::min(mHighFpsStreak + 1, 12);
                mLowFpsStreak = 0;
                if (mHighFpsStreak >= 3) {
                    mIsHighFps = true;
                }
            } else if (dt >= 26000 && dt <= 100000) {
                mLowFpsStreak = std::min(mLowFpsStreak + 1, 12);
                mHighFpsStreak = 0;
                if (mLowFpsStreak >= 4) {
                    mIsHighFps = false;
                }
            }
        }
        if (ptsUs != AV_NOPTS_VALUE) {
            mPrevOutPts = ptsUs;
        }
    }

    void updateSkipLoopFilterPolicy() {
        if (!mCtx) return;
        uint32_t effW = (mCtx->width > 0) ? static_cast<uint32_t>(mCtx->width) : mWidth;
        uint32_t effH = (mCtx->height > 0) ? static_cast<uint32_t>(mCtx->height) : mHeight;
        if (effW <= 320u && effH <= 240u) {
            Ct1105FfmpegIntfImpl::Lock lock = mIntf->lock();
            effW = std::max(effW, mIntf->getConfiguredWidth_l());
            effH = std::max(effH, mIntf->getConfiguredHeight_l());
        }
        const uint64_t pixels = static_cast<uint64_t>(effW) * static_cast<uint64_t>(effH);

        AVDiscard target = AVDISCARD_DEFAULT;
        if (mFast1080p60) {
            if (pixels >= 1440ULL * 800ULL) {
                target = mIsHighFps ? AVDISCARD_NONKEY : AVDISCARD_NONREF;
            } else if (pixels >= 1200ULL * 680ULL && mIsHighFps) {
                target = AVDISCARD_NONREF;
            }
        }
        mCtx->skip_loop_filter = target;
        if (target != mLoggedLoopFilter || mIsHighFps != mLoggedHighFps) {
            mLoggedLoopFilter = target;
            mLoggedHighFps = mIsHighFps;
            ALOGI("%s %ux%u highFps=%d -> skip_loop_filter=%d",
                  codecKindLabel(mKind), effW, effH, mIsHighFps ? 1 : 0, static_cast<int>(target));
        }
    }

    uint64_t currentGeneration() const {
        std::lock_guard<std::mutex> lock(mDroppedQueue->mutex);
        return mDroppedQueue->generation;
    }

    void bumpFlushGeneration() {
        std::lock_guard<std::mutex> lock(mDroppedQueue->mutex);
        ++mDroppedQueue->generation;
        mDroppedQueue->indices.clear();
    }

    void closeContext() {
        resetVdec();
        if (mCtx) {
            avcodec_free_context(&mCtx);
            mCtx = nullptr;
        }
    }

    bool ensureContextOpen() {
        if (mCtx && avcodec_is_open(mCtx)) {
            return true;
        }
        closeContext();
        mCtx = avcodec_alloc_context3(mCodec);
        if (!mCtx) {
            ALOGE("avcodec_alloc_context3 failed");
            return false;
        }

        long onlineCores = sysconf(_SC_NPROCESSORS_ONLN);
        const int numThreads =
            onlineCores > 0 ? std::clamp(static_cast<int>(onlineCores), 2, kTargetWorkerThreads)
                            : kTargetWorkerThreads;
        mCtx->thread_count = numThreads;
        // Frame parallelism works even for a single VP8 coefficient partition.
        mCtx->thread_type = mKind == CodecKind::Vp8 ? FF_THREAD_FRAME
                                                     : (FF_THREAD_FRAME | FF_THREAD_SLICE);
        mCtx->pkt_timebase = AVRational{1, 1000000};
        mCtx->flags |= AV_CODEC_FLAG_COPY_OPAQUE;
        if (mKind != CodecKind::Vp8) mCtx->flags2 |= AV_CODEC_FLAG2_FAST;
        mCtx->workaround_bugs = FF_BUG_AUTODETECT;
        mCtx->err_recognition = 0;

        {
            Ct1105FfmpegIntfImpl::Lock lock = mIntf->lock();
            mWidth = mIntf->getConfiguredWidth_l();
            mHeight = mIntf->getConfiguredHeight_l();
        }
        updateSkipLoopFilterPolicy();

        if (!mPendingCsd.empty()) {
            mCtx->extradata = static_cast<uint8_t*>(
                av_mallocz(mPendingCsd.size() + AV_INPUT_BUFFER_PADDING_SIZE));
            if (!mCtx->extradata) {
                closeContext();
                return false;
            }
            memcpy(mCtx->extradata, mPendingCsd.data(), mPendingCsd.size());
            mCtx->extradata_size = static_cast<int>(mPendingCsd.size());
            mPendingCsd.clear();
        }

        if (avcodec_open2(mCtx, mCodec, nullptr) < 0) {
            ALOGE("avcodec_open2 failed for codecId=%d", static_cast<int>(mCodecId));
            closeContext();
            return false;
        }
        return true;
    }

    bool allocPacketPayload(size_t payloadBytes) {
        const size_t padded = payloadBytes + AV_INPUT_BUFFER_PADDING_SIZE;
        if (mPktPool && padded <= kPacketPoolBlockSize) {
            AVBufferRef* buf = av_buffer_pool_get(mPktPool);
            if (buf) {
                memset(buf->data + payloadBytes, 0, AV_INPUT_BUFFER_PADDING_SIZE);
                mPacket->buf = buf;
                mPacket->data = buf->data;
                mPacket->size = static_cast<int>(payloadBytes);
                return true;
            }
        }
        return av_new_packet(mPacket, static_cast<int>(payloadBytes)) >= 0;
    }

    void resetVdec() {
        if (mOverlaps) ALOGI("%s overlapped submissions=%u", codecKindLabel(mKind), mOverlaps);
        mSubmit.reset();
        mOverlaps = 0;
        if (mVdec) ALOGI("HEVC VDEC closed, submitted=%u", mVdec->submitted);
        if (mAvcVdec) ALOGI("AVC VDEC closed, submitted=%u retries=%u gaps=%u",
                              mAvcVdec->submitted, mAvcVdec->retried, mAvcVdec->gaps);
        if (mVp8Vdec) ALOGI("VP8 VDEC closed, submitted=%u queued=%u", mVp8Vdec->completed, mVp8Vdec->submitted);
        if (mVp9Vdec) ALOGI("VP9 VDEC closed, submitted=%u queued=%u", mVp9Vdec->completed, mVp9Vdec->submitted);
        mAvcVdec.reset();
        mVdec.reset();
        mVp8Vdec.reset();
        mVp9Vdec.reset();
        mReservation.release();
        mVdecTried = false;
    }

    void displayVdec(const ct1105_vdh::HardwareFrame& out, const std::shared_ptr<C2BlockPool>& pool,
                     const std::unique_ptr<C2Work>& currentWork, bool isEos) {
        AVFrame frame{};
        frame.pts = out.pts;
        frame.width = static_cast<int>(out.width);
        frame.height = static_cast<int>(out.height);
        frame.format = AV_PIX_FMT_NONE;
        frame.color_range = out.color.fullRange ? AVCOL_RANGE_JPEG : AVCOL_RANGE_MPEG;
        frame.color_primaries = static_cast<AVColorPrimaries>(out.color.primaries);
        frame.color_trc = static_cast<AVColorTransferCharacteristic>(out.color.transfer);
        frame.colorspace = static_cast<AVColorSpace>(out.color.coeffs);
        deliverDecodedFrame(&frame, pool, currentWork, isEos, &out);
    }

    template<class Session>
    void outputVdec(std::unique_ptr<Session>& active, const std::shared_ptr<C2BlockPool>& pool,
                    const std::unique_ptr<C2Work>& currentWork, bool isEos, bool drain) {
        if constexpr (std::is_same_v<Session, ct1105_vdh::Vp9Session>) {
            uint64_t emptyIdx = 0;
            while (active && active->takeEmptyIndex(emptyIdx)) {
                completeEmptyByIndex(emptyIdx, currentWork, isEos);
            }
        }
        ct1105_vdh::HardwareFrame out;
        while (active && active->pop(out, drain)) {
            displayVdec(out, pool, currentWork, isEos);
        }
        if constexpr (std::is_same_v<Session, ct1105_vdh::Vp9Session>) {
            uint64_t emptyIdx = 0;
            while (active && active->takeEmptyIndex(emptyIdx)) {
                completeEmptyByIndex(emptyIdx, currentWork, isEos);
            }
        }
    }

    // Pop in presentation order. Keep the slots pinned across both readers
    // (display and VDEC reference access). A free non-reference slot proves
    // the next decode can have a distinct destination even for B pictures.
    template<class Session>
    bool pushVdec(Session& active, const uint8_t* data, size_t size, uint64_t index,
                  int64_t pts, const std::shared_ptr<C2BlockPool>& pool,
                  const std::unique_ptr<C2Work>& work, bool eos, bool pipeline) {
        auto push = [&] { return active.push(data, size, index, pts); };
        if constexpr (!std::is_same_v<Session, ct1105_vdh::Vp9Session> &&
                      !std::is_same_v<Session, ct1105_vdh::Vp8Session>) {
            if (pipeline) {
                struct Batch {
                    std::array<ct1105_vdh::HardwareFrame, 3> frames{};
                    size_t begin = 0, end = 0;
                    ~Batch() {
                        for (size_t i = begin; i < end; ++i) frames[i].slot->pending = false;
                    }
                } batch;
                while (batch.end < batch.frames.size() && active.pop(batch.frames[batch.end], false))
                    batch.frames[batch.end++].slot->pending = true;
                while (batch.begin < batch.end && !active.hasSpare()) {
                    auto& frame = batch.frames[batch.begin];
                    displayVdec(frame, pool, work, eos);
                    frame.slot->pending = false;
                    ++batch.begin;
                }
                if (batch.begin < batch.end) {
                    ++mOverlaps;
                    return mSubmit->overlap(push, [&] {
                        for (size_t i = batch.begin; i < batch.end; ++i)
                            displayVdec(batch.frames[i], pool, work, eos);
                    });
                }
            }
        }
        return push();
    }

    bool tryVdec(const uint8_t* data, size_t size, uint64_t index, int64_t pts,
                 const std::shared_ptr<C2BlockPool>& pool,
                 const std::unique_ptr<C2Work>& work, bool eos) {
        if (mKind == CodecKind::Vp8)
            return trySession(mVp8Vdec, data, size, index, pts, pool, work, eos);
        if (mKind == CodecKind::Vp9)
            return trySession(mVp9Vdec, data, size, index, pts, pool, work, eos);
        if (mKind == CodecKind::Avc)
            return trySession(mAvcVdec, data, size, index, pts, pool, work, eos);
        if (mKind == CodecKind::Hevc)
            return trySession(mVdec, data, size, index, pts, pool, work, eos);
        return false;
    }

    template<class Session>
    bool trySession(std::unique_ptr<Session>& active, const uint8_t* data, size_t size, uint64_t index, int64_t pts,
                 const std::shared_ptr<C2BlockPool>& pool,
                 const std::unique_ptr<C2Work>& work, bool eos) {
        if (mVdecTried && !active) return false;
        const bool avc = mKind == CodecKind::Avc;
        // SimpleC2Component finishes pending work immediately, but sends the
        // current work only after process() returns. Release a complete POC
        // batch on the following call so all its indices are pending.
        const bool nextIdr = active && ((avc && ct1105_vdh::AvcSession::beginsIdr(data, size)) ||
                                        (mKind == CodecKind::Hevc && ct1105_vdh::HevcSession::beginsIdr(data, size)));
        const bool pipeline = active && mSubmit && !eos && !nextIdr && mPendingCsd.empty();
        if (active && !pipeline) outputVdec(active, pool, work, eos, nextIdr);
        const bool first = !mVdecTried;
        mVdecTried = true;
        constexpr bool web = std::is_same_v<Session, ct1105_vdh::Vp9Session> ||
                             std::is_same_v<Session, ct1105_vdh::Vp8Session>;
        if (first) {
            const char* property = avc ? "persist.ct1105.c2.avc_vdec" :
                mKind == CodecKind::Vp9 ? "persist.ct1105.c2.vp9_vdec" :
                mKind == CodecKind::Vp8 ? "persist.ct1105.c2.vp8_vdec" : "persist.ct1105.c2.hevc_vdec";
            if (mWidth > 1920u || mHeight > 1080u ||
                ::android::base::GetBoolProperty("debug.ct1105.c2.force_sw", false) ||
                !::android::base::GetBoolProperty(property, true)) {
                ALOGI("%s software selected, %ux%u or hardware disabled",
                      codecKindLabel(mKind),mWidth,mHeight);
                return false;
            }
        }
        try {
            // The packet remains unchanged on fallback. In particular a VP8/9
            // access unit is raw frame data, never an Annex B byte stream.
            std::vector<uint8_t> au;
            if constexpr (web) {
                if (first && !Session::supports(data,size))
                    throw std::runtime_error("unsupported VP8/9 keyframe");
            } else {
                const bool prepend = first && mCtx->extradata_size > 0;
                const uint8_t* config = prepend ? mCtx->extradata : mPendingCsd.data();
                const size_t configSize = prepend ? mCtx->extradata_size : mPendingCsd.size();
                if (!hasAnnexBStartCode(data, size) || size > kMinInputBufferSize ||
                    configSize > kMinInputBufferSize - size ||
                    (configSize && !hasAnnexBStartCode(config, configSize)))
                    throw std::runtime_error("expected bounded Annex B video");
                if (configSize) {
                    au.reserve(size + configSize);
                    au.insert(au.end(), config, config + configSize);
                    au.insert(au.end(), data, data + size);
                    data = au.data();
                    size = au.size();
                }
            }
            if (first) {
                if (!mReservation.acquire()) throw std::runtime_error("VDEC in use");
                active = std::make_unique<Session>();
                if constexpr (!web) {
                    try { mSubmit = std::make_unique<ct1105_vdh::SubmitWorker>(); }
                    catch (const std::exception&) { ALOGW("Using serial VDEC submission"); }
                }
            }
            if (!pushVdec(*active, data, size, index, pts, pool, work, eos, pipeline)) {
                if (!eos) fillEmptyWork(work);
                return true;
            }
            mPendingCsd.clear();
        } catch (const std::exception& e) {
            recoverVdec(active, e, pool, work, eos);
            return false;
        }
        // A VP8/9 push decodes the previous packet, already pending in C2.
        // Complete it now, before parsing the next input can reuse its DPB slot.
        if constexpr (web) outputVdec(active, pool, work, eos, false);
        if (first) ALOGI("%s VDEC active, configured=%ux%u, C03 multires continuous context",
                         codecKindLabel(mKind), mWidth, mHeight);
        return true;
    }

    template<class Session>
    void recoverVdec(std::unique_ptr<Session>& active, const std::exception& e,
                     const std::shared_ptr<C2BlockPool>& pool,
                     const std::unique_ptr<C2Work>& work, bool eos) {
        mSubmit.reset();
        auto prior = std::move(active);
        ALOGW("%s VDEC -> FFmpeg after %u submissions: %s", codecKindLabel(mKind),
              prior ? prior->submitted : 0, e.what());
        updateSkipLoopFilterPolicy();
        if (prior && prior->submitted) {
            // Rebuild CPU references from the last random access point. Only emit
            // pictures still waiting for display. Completed work must never repeat.
            auto csd = std::move(mPendingCsd);
            mPendingCsd.clear();
            for (const auto& p : prior->history) {
                bool send = prior->pendingIndex(p.index);
                if (!submitInputPacket(p.data.data(), p.data.size(), p.index, p.pts,
                                       pool, work, eos, !send) && send)
                    completeEmptyByIndex(p.index, work, eos);
                receiveAvailableFrames(pool, work, eos);
            }
            mPendingCsd = std::move(csd);
        }
        prior.reset();
        mReservation.release();
    }

    bool submitInputPacket(const uint8_t* data, size_t size,
                           uint64_t frameIndex, int64_t timestampUs,
                           const std::shared_ptr<C2BlockPool>& pool,
                           const std::unique_ptr<C2Work>& currentWork,
                           bool currentIsEos, bool replay = false) {
        av_packet_unref(mPacket);

        const bool prependAnnexBCsd =
            mKind != CodecKind::Vp8 && mKind != CodecKind::Vp9 && !mPendingCsd.empty() &&
            hasAnnexBStartCode(mPendingCsd.data(), mPendingCsd.size()) &&
            hasAnnexBStartCode(data, size);
        const size_t payloadBytes = size + (prependAnnexBCsd ? mPendingCsd.size() : 0u);

        if (!allocPacketPayload(payloadBytes)) {
            ALOGE("allocPacketPayload(%zu) failed", payloadBytes);
            return false;
        }
        if (prependAnnexBCsd) {
            memcpy(mPacket->data, mPendingCsd.data(), mPendingCsd.size());
            memcpy(mPacket->data + mPendingCsd.size(), data, size);
            mPendingCsd.clear();
        } else {
            memcpy(mPacket->data, data, size);
            if (mKind != CodecKind::Vp8 && mKind != CodecKind::Vp9 && !mPendingCsd.empty()) {
                uint8_t* side = av_packet_new_side_data(
                    mPacket, AV_PKT_DATA_NEW_EXTRADATA, mPendingCsd.size());
                if (side) {
                    memcpy(side, mPendingCsd.data(), mPendingCsd.size());
                }
                mPendingCsd.clear();
            }
        }

        mPacket->pts = timestampUs;
        mPacket->dts = AV_NOPTS_VALUE;

        auto* tag = new FrameOpaqueTag();
        tag->queue = mDroppedQueue;
        tag->frameIndex = frameIndex;
        tag->generation = currentGeneration();
        tag->delivered.store(replay, std::memory_order_relaxed);
        AVBufferRef* opaqueRef = av_buffer_create(
            reinterpret_cast<uint8_t*>(tag), sizeof(*tag), &onFrameOpaqueFree, nullptr, 0);
        if (!opaqueRef) {
            delete tag;
            av_packet_unref(mPacket);
            return false;
        }
        mPacket->opaque_ref = opaqueRef;

        int ret = avcodec_send_packet(mCtx, mPacket);
        if (ret == AVERROR(EAGAIN)) {
            receiveAvailableFrames(pool, currentWork, currentIsEos);
            ret = avcodec_send_packet(mCtx, mPacket);
        }
        av_packet_unref(mPacket);
        if (ret < 0) {
            ALOGW("avcodec_send_packet ignored non-fatal packet (ret=%d, size=%zu)", ret, size);
            return false;
        }
        return true;
    }

    void updateVuiColorAspects(const AVFrame* frame) {
        VuiColorAspects vui;
        vui.primaries = static_cast<uint8_t>(frame->color_primaries);
        vui.transfer = static_cast<uint8_t>(frame->color_trc);
        vui.coeffs = static_cast<uint8_t>(frame->colorspace);
        vui.fullRange = (frame->color_range == AVCOL_RANGE_JPEG) ? 1u : 0u;

        if (!(vui == mBitstreamColorAspects)) {
            mBitstreamColorAspects = vui;
            ColorAspects sfAspects;
            C2StreamColorAspectsInfo::input codedAspects = {0u};
            ColorUtils::convertIsoColorAspectsToCodecAspects(
                vui.primaries, vui.transfer, vui.coeffs, vui.fullRange, sfAspects);
            if (!C2Mapper::map(sfAspects.mPrimaries, &codedAspects.primaries)) {
                codedAspects.primaries = C2Color::PRIMARIES_UNSPECIFIED;
            }
            if (!C2Mapper::map(sfAspects.mRange, &codedAspects.range)) {
                codedAspects.range = C2Color::RANGE_UNSPECIFIED;
            }
            if (!C2Mapper::map(sfAspects.mMatrixCoeffs, &codedAspects.matrix)) {
                codedAspects.matrix = C2Color::MATRIX_UNSPECIFIED;
            }
            if (!C2Mapper::map(sfAspects.mTransfer, &codedAspects.transfer)) {
                codedAspects.transfer = C2Color::TRANSFER_UNSPECIFIED;
            }
            std::vector<std::unique_ptr<C2SettingResult>> failures;
            (void)mIntf->config({&codedAspects}, C2_MAY_BLOCK, &failures);
        }
    }

    void receiveAvailableFrames(const std::shared_ptr<C2BlockPool>& pool,
                                const std::unique_ptr<C2Work>& currentWork,
                                bool currentIsEos) {
        if (!mCtx || !pool) return;

        while (true) {
            av_frame_unref(mFrame);
            const int ret = avcodec_receive_frame(mCtx, mFrame);
            if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF) {
                break;
            }
            if (ret < 0) {
                ALOGW("avcodec_receive_frame skipped bad frame (ret=%d)", ret);
                continue;
            }
            deliverDecodedFrame(mFrame, pool, currentWork, currentIsEos);
        }
    }

    void deliverDecodedFrame(AVFrame* frame,
                             const std::shared_ptr<C2BlockPool>& pool,
                             const std::unique_ptr<C2Work>& currentWork,
                             bool currentIsEos,
                             const ct1105_vdh::HardwareFrame* hw = nullptr) {
        uint64_t matchedIndex = currentWork ? currentWork->input.ordinal.frameIndex.peeku() : 0u;
        if (hw) matchedIndex = hw->index;
        if (frame->opaque_ref && frame->opaque_ref->data) {
            auto* tag = reinterpret_cast<FrameOpaqueTag*>(frame->opaque_ref->data);
            const bool alreadyDelivered =
                tag->delivered.exchange(true, std::memory_order_relaxed);
            matchedIndex = tag->frameIndex;
            if (alreadyDelivered) {
                return;
            }
        }

        if (frame->width <= 0 || frame->height <= 0) {
            completeEmptyByIndex(matchedIndex, currentWork, currentIsEos);
            return;
        }

        observeOutputTimestamp(frame->pts);

        std::vector<std::unique_ptr<C2Param>> updates;
        const uint32_t neededDelay = std::min<uint32_t>(
            mMaxOutputDelay,
            static_cast<uint32_t>(mCtx->thread_count) +
                static_cast<uint32_t>(std::max(0, mCtx->has_b_frames)) + 2u);
        if (neededDelay > mOutputDelay) {
            mOutputDelay = neededDelay;
            C2PortActualDelayTuning::output outputDelay(mOutputDelay);
            std::vector<std::unique_ptr<C2SettingResult>> failures;
            if (mIntf->config({&outputDelay}, C2_MAY_BLOCK, &failures) == C2_OK) {
                updates.push_back(C2Param::Copy(outputDelay));
            }
        }

        const uint32_t picW = static_cast<uint32_t>(frame->width);
        const uint32_t picH = static_cast<uint32_t>(frame->height);
        if (picW != mWidth || picH != mHeight) {
            mWidth = picW;
            mHeight = picH;
            C2StreamPictureSizeInfo::output size(0u, mWidth, mHeight);
            std::vector<std::unique_ptr<C2SettingResult>> failures;
            if (mIntf->config({&size}, C2_MAY_BLOCK, &failures) == C2_OK) {
                updates.push_back(C2Param::Copy(size));
            }
            updateSkipLoopFilterPolicy();
        }

        updateVuiColorAspects(frame);

        std::shared_ptr<C2GraphicBlock> block;
        constexpr uint32_t kFormat = HAL_PIXEL_FORMAT_YCBCR_420_888;
        C2MemoryUsage hwUsage = {
            C2MemoryUsage::CPU_READ | C2AndroidMemoryUsage::HW_COMPOSER_READ |
                C2AndroidMemoryUsage::HW_TEXTURE_READ,
            C2MemoryUsage::CPU_WRITE,
        };
        const uint32_t allocW = alignUp(mWidth, 16u);
        const uint32_t allocH = alignUp(mHeight, 2u);
        c2_status_t err = pool->fetchGraphicBlock(allocW, allocH, kFormat, hwUsage, &block);
        if (err != C2_OK) {
            C2MemoryUsage swUsage = {C2MemoryUsage::CPU_READ, C2MemoryUsage::CPU_WRITE};
            err = pool->fetchGraphicBlock(allocW, allocH, kFormat, swUsage, &block);
        }
        if (err != C2_OK || !block) {
            ALOGE("fetchGraphicBlock(%ux%u) failed: %d", mWidth, mHeight, err);
            completeEmptyByIndex(matchedIndex, currentWork, currentIsEos);
            return;
        }

        {
            C2GraphicView wView = block->map().get();
            if (wView.error() != C2_OK) {
                ALOGE("GraphicBlock map failed: %d", wView.error());
                completeEmptyByIndex(matchedIndex, currentWork, currentIsEos);
                return;
            }

            uint8_t* dstY = wView.data()[C2PlanarLayout::PLANE_Y];
            uint8_t* dstU = wView.data()[C2PlanarLayout::PLANE_U];
            uint8_t* dstV = wView.data()[C2PlanarLayout::PLANE_V];
            const C2PlanarLayout layout = wView.layout();

            bool copied = false;
            switch (static_cast<AVPixelFormat>(frame->format)) {
                case AV_PIX_FMT_NONE:
                    if (hw) {
                        auto& tile = hw->slot->tile;
                        try {
                            tile.sync(DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
                            copied = mYuvWorker.runTileCopy(tile.data, layout, dstY, dstU, dstV,
                                                             mWidth, mHeight,
                                                             hw->codedWidth, hw->codedHeight);
                            tile.sync(DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
                        } catch (const std::exception& e) {
                            ALOGE("%s VDEC output sync failed: %s", codecKindLabel(mKind), e.what());
                            copied = false;
                        }
                        if (!copied) ALOGE("%s VDEC graphic output copy failed", codecKindLabel(mKind));
                    }
                    break;
                case AV_PIX_FMT_YUV420P:
                case AV_PIX_FMT_YUVJ420P:
                    if (static_cast<uint64_t>(mWidth) * static_cast<uint64_t>(mHeight) >=
                            1280ULL * 720ULL &&
                        mHeight >= 16u) {
                        copied = mYuvWorker.runParallelYuv420(
                            frame->data[0], static_cast<size_t>(frame->linesize[0]),
                            frame->data[1], static_cast<size_t>(frame->linesize[1]),
                            frame->data[2], static_cast<size_t>(frame->linesize[2]),
                            layout, dstY, dstU, dstV,
                            static_cast<int>(mWidth), static_cast<int>(mHeight));
                    } else {
                        copied = ct1105::copyYuv8To420(
                            ct1105::Sampling::Yuv420,
                            frame->data[0], static_cast<size_t>(frame->linesize[0]),
                            frame->data[1], static_cast<size_t>(frame->linesize[1]),
                            frame->data[2], static_cast<size_t>(frame->linesize[2]),
                            layout, dstY, dstU, dstV,
                            static_cast<int>(mWidth), static_cast<int>(mHeight));
                    }
                    break;
                case AV_PIX_FMT_YUV422P:
                case AV_PIX_FMT_YUVJ422P:
                    copied = ct1105::copyYuv8To420(
                        ct1105::Sampling::Yuv422,
                        frame->data[0], static_cast<size_t>(frame->linesize[0]),
                        frame->data[1], static_cast<size_t>(frame->linesize[1]),
                        frame->data[2], static_cast<size_t>(frame->linesize[2]),
                        layout, dstY, dstU, dstV,
                        static_cast<int>(mWidth), static_cast<int>(mHeight));
                    break;
                case AV_PIX_FMT_YUV444P:
                case AV_PIX_FMT_YUVJ444P:
                    copied = ct1105::copyYuv8To420(
                        ct1105::Sampling::Yuv444,
                        frame->data[0], static_cast<size_t>(frame->linesize[0]),
                        frame->data[1], static_cast<size_t>(frame->linesize[1]),
                        frame->data[2], static_cast<size_t>(frame->linesize[2]),
                        layout, dstY, dstU, dstV,
                        static_cast<int>(mWidth), static_cast<int>(mHeight));
                    break;
                case AV_PIX_FMT_GRAY8:
                    copied = ct1105::copyYuv8To420(
                        ct1105::Sampling::Mono,
                        frame->data[0], static_cast<size_t>(frame->linesize[0]),
                        nullptr, 0, nullptr, 0,
                        layout, dstY, dstU, dstV,
                        static_cast<int>(mWidth), static_cast<int>(mHeight));
                    break;
                case AV_PIX_FMT_YUV420P9LE:
                    copied = copyHighBitYuv420To8Bit(
                        frame, 1, layout, dstY, dstU, dstV,
                        static_cast<int>(mWidth), static_cast<int>(mHeight));
                    break;
                case AV_PIX_FMT_YUV420P10LE:
                    copied = copyHighBitYuv420To8Bit(
                        frame, 2, layout, dstY, dstU, dstV,
                        static_cast<int>(mWidth), static_cast<int>(mHeight));
                    break;
                case AV_PIX_FMT_YUV420P12LE:
                    copied = copyHighBitYuv420To8Bit(
                        frame, 4, layout, dstY, dstU, dstV,
                        static_cast<int>(mWidth), static_cast<int>(mHeight));
                    break;
                default:
                    ALOGE("Unsupported decoded pixel format: %d", frame->format);
                    break;
            }
            if (!copied) {
                completeEmptyByIndex(matchedIndex, currentWork, currentIsEos);
                return;
            }
            if (wView.height() > mHeight) {
                ct1105::padBottomRows420(
                    layout, dstY, dstU, dstV,
                    static_cast<int>(mWidth), static_cast<int>(mHeight),
                    static_cast<int>(wView.height()));
            }
        }

        std::shared_ptr<C2Buffer> buffer =
            createGraphicBuffer(std::move(block), C2Rect(mWidth, mHeight));
        {
            Ct1105FfmpegIntfImpl::Lock lock = mIntf->lock();
            buffer->setInfo(mIntf->getColorAspects_l());
        }

        auto sharedUpdates =
            std::make_shared<std::vector<std::unique_ptr<C2Param>>>(std::move(updates));

        auto fillDecodedWork = [buffer, sharedUpdates](const std::unique_ptr<C2Work>& w) {
            w->worklets.front()->output.flags = static_cast<C2FrameData::flags_t>(0);
            w->worklets.front()->output.buffers.clear();
            w->worklets.front()->output.buffers.push_back(buffer);
            w->worklets.front()->output.ordinal = w->input.ordinal;
            for (auto& up : *sharedUpdates) {
                if (up) {
                    w->worklets.front()->output.configUpdate.push_back(C2Param::Copy(*up));
                }
            }
            sharedUpdates->clear();
            w->workletsProcessed = 1u;
            w->result = C2_OK;
        };

        if (currentWork && c2_cntr64_t(matchedIndex) == currentWork->input.ordinal.frameIndex) {
            if (currentIsEos) {
                const C2WorkOrdinalStruct outOrdinal = currentWork->input.ordinal;
                cloneAndSend(
                    matchedIndex, currentWork,
                    [buffer, outOrdinal, sharedUpdates](const std::unique_ptr<C2Work>& w) {
                        w->worklets.front()->output.flags = C2FrameData::FLAG_INCOMPLETE;
                        w->worklets.front()->output.buffers.clear();
                        w->worklets.front()->output.buffers.push_back(buffer);
                        w->worklets.front()->output.ordinal = outOrdinal;
                        for (auto& up : *sharedUpdates) {
                            if (up) {
                                w->worklets.front()->output.configUpdate.push_back(
                                    C2Param::Copy(*up));
                            }
                        }
                        sharedUpdates->clear();
                        w->workletsProcessed = 1u;
                        w->result = C2_OK;
                    });
            } else {
                fillDecodedWork(currentWork);
            }
        } else {
            finish(matchedIndex, fillDecodedWork);
        }
    }

    void completeEmptyByIndex(uint64_t index,
                              const std::unique_ptr<C2Work>& currentWork,
                              bool currentIsEos) {
        if (currentWork && c2_cntr64_t(index) == currentWork->input.ordinal.frameIndex) {
            if (!currentIsEos) {
                fillEmptyWork(currentWork);
            }
        } else {
            finish(index, [](const std::unique_ptr<C2Work>& w) { fillEmptyWork(w); });
        }
    }

    void reapDroppedWorks(const std::unique_ptr<C2Work>& currentWork, bool currentIsEos) {
        std::vector<uint64_t> dropped;
        {
            std::lock_guard<std::mutex> lock(mDroppedQueue->mutex);
            if (mDroppedQueue->indices.empty()) return;
            dropped.swap(mDroppedQueue->indices);
        }
        for (uint64_t idx : dropped) {
            completeEmptyByIndex(idx, currentWork, currentIsEos);
        }
    }

    c2_status_t drainInternal(uint32_t drainMode,
                              const std::shared_ptr<C2BlockPool>& pool,
                              const std::unique_ptr<C2Work>& currentWork) {
        if (drainMode == NO_DRAIN) {
            return C2_OK;
        }
        if (drainMode == DRAIN_CHAIN) {
            return C2_OMITTED;
        }

        // The final packet can fail in parser, entropy, submission or completion.
        // Recover it with its exact original timestamp and flush software below.
        if (mVp8Vdec) {
            try {
                mVp8Vdec->finish();
            } catch (const std::exception& e) {
                recoverVdec(mVp8Vdec, e, pool, currentWork, drainMode == DRAIN_COMPONENT_WITH_EOS);
            }
        }
        if (mVp9Vdec) {
            try {
                mVp9Vdec->finish();
            } catch (const std::exception& e) {
                recoverVdec(mVp9Vdec, e, pool, currentWork, drainMode == DRAIN_COMPONENT_WITH_EOS);
            }
        }
        if (mVdec || mAvcVdec || mVp9Vdec || mVp8Vdec) {
            const bool eos = drainMode == DRAIN_COMPONENT_WITH_EOS;
            if (mAvcVdec) outputVdec(mAvcVdec, pool, currentWork, eos, true);
            else if (mVp8Vdec) outputVdec(mVp8Vdec, pool, currentWork, eos, true);
            else if (mVp9Vdec) outputVdec(mVp9Vdec, pool, currentWork, eos, true);
            else outputVdec(mVdec, pool, currentWork, eos, true);
            resetVdec();
        } else if (mCtx && avcodec_is_open(mCtx)) {
            (void)avcodec_send_packet(mCtx, nullptr);
            const bool isEos = (drainMode == DRAIN_COMPONENT_WITH_EOS);
            receiveAvailableFrames(pool, currentWork, isEos);
            avcodec_flush_buffers(mCtx);
        }
        reapDroppedWorks(currentWork, drainMode == DRAIN_COMPONENT_WITH_EOS);

        if (currentWork && currentWork->workletsProcessed == 0u) {
            fillEmptyWork(currentWork);
        }
        return C2_OK;
    }

    std::shared_ptr<Ct1105FfmpegIntfImpl> mIntf;
    CodecKind mKind;
    AVCodecID mCodecId;
    uint32_t mMaxOutputDelay;
    const AVCodec* mCodec = nullptr;
    VdecReservation mReservation;
    std::unique_ptr<ct1105_vdh::Vp8Session> mVp8Vdec;
    std::unique_ptr<ct1105_vdh::Vp9Session> mVp9Vdec;
    std::unique_ptr<ct1105_vdh::HevcSession> mVdec;
    std::unique_ptr<ct1105_vdh::AvcSession> mAvcVdec;
    std::unique_ptr<ct1105_vdh::SubmitWorker> mSubmit;
    uint32_t mOverlaps = 0;
    bool mVdecTried = false;
    AVCodecContext* mCtx = nullptr;
    AVPacket* mPacket = nullptr;
    AVFrame* mFrame = nullptr;
    AVBufferPool* mPktPool = nullptr;
    std::vector<uint8_t> mPendingCsd;
    std::shared_ptr<DroppedWorkQueue> mDroppedQueue;
    YuvSliceWorker mYuvWorker;

    uint32_t mWidth = 320;
    uint32_t mHeight = 240;
    uint32_t mOutputDelay = kDefaultOutputDelay;
    int64_t mPrevOutPts = INT64_MIN;
    int64_t mInWindowMinPts = INT64_MAX;
    int64_t mInWindowMaxPts = INT64_MIN;
    int mInWindowCount = 0;
    int mHighFpsStreak = 0;
    int mLowFpsStreak = 0;
    bool mIsHighFps = false;
    bool mFast1080p60 = true;
    AVDiscard mLoggedLoopFilter = AVDISCARD_DEFAULT;
    bool mLoggedHighFps = false;
    bool mSignalledError = false;
    bool mSignalledOutputEos = false;
    VuiColorAspects mBitstreamColorAspects;
};

class Ct1105FfmpegDecFactory : public C2ComponentFactory {
public:
    Ct1105FfmpegDecFactory(std::shared_ptr<C2ReflectorHelper> helper,
                           const char* componentName,
                           CodecKind kind)
        : mHelper(std::move(helper)),
          mComponentName(componentName),
          mKind(kind) {}

    c2_status_t createComponent(
        c2_node_id_t id,
        std::shared_ptr<C2Component>* const component,
        std::function<void(C2Component*)> deleter) override {
        auto intf = std::make_shared<Ct1105FfmpegIntfImpl>(mHelper, mComponentName, mKind);
        *component = std::shared_ptr<C2Component>(
            new Ct1105FfmpegDec(mComponentName, id, intf), std::move(deleter));
        return C2_OK;
    }

    c2_status_t createInterface(
        c2_node_id_t id,
        std::shared_ptr<C2ComponentInterface>* const interface,
        std::function<void(C2ComponentInterface*)> deleter) override {
        auto intf = std::make_shared<Ct1105FfmpegIntfImpl>(mHelper, mComponentName, mKind);
        *interface = std::shared_ptr<C2ComponentInterface>(
            new SimpleInterface<Ct1105FfmpegIntfImpl>(mComponentName, id, intf),
            std::move(deleter));
        return C2_OK;
    }

    ~Ct1105FfmpegDecFactory() override = default;

private:
    std::shared_ptr<C2ReflectorHelper> mHelper;
    const char* mComponentName;
    CodecKind mKind;
};

}  // namespace
}  // namespace android

extern "C" ::C2ComponentFactory* CreateCt1105AvcFactory(
    const std::shared_ptr<C2ReflectorHelper>& helper) {
    if (!::android::base::GetBoolProperty("persist.ct1105.c2.ffmpeg", true)) {
        return CreateCt1105IttiamAvcFactory(helper);
    }
    return new ::android::Ct1105FfmpegDecFactory(
        helper, "c2.ct1105.avc.decoder", ::android::CodecKind::Avc);
}

extern "C" ::C2ComponentFactory* CreateCt1105HevcFactory(
    const std::shared_ptr<C2ReflectorHelper>& helper) {
    if (!::android::base::GetBoolProperty("persist.ct1105.c2.ffmpeg", true)) {
        return CreateCt1105IttiamHevcFactory(helper);
    }
    return new ::android::Ct1105FfmpegDecFactory(
        helper, "c2.ct1105.hevc.decoder", ::android::CodecKind::Hevc);
}

extern "C" ::C2ComponentFactory* CreateCt1105Vp8Factory(
    const std::shared_ptr<C2ReflectorHelper>& helper) {
    return new ::android::Ct1105FfmpegDecFactory(
        helper, "c2.ct1105.vp8.decoder", ::android::CodecKind::Vp8);
}

extern "C" ::C2ComponentFactory* CreateCt1105Vp9Factory(
    const std::shared_ptr<C2ReflectorHelper>& helper) {
    if (!::android::base::GetBoolProperty("persist.ct1105.c2.ffmpeg", true) ||
        !::android::base::GetBoolProperty("persist.ct1105.c2.ffmpeg_vp9", true) ||
        !::android::base::GetBoolProperty("persist.ct1105.c2.vp9_vdec", true)) {
        return CreateCt1105LibvpxVp9Factory(helper);
    }
    return new ::android::Ct1105FfmpegDecFactory(
        helper, "c2.ct1105.vp9.decoder", ::android::CodecKind::Vp9);
}
