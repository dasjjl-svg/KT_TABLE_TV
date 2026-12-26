// From this directory, C2 points to frameworks/av/media/codec2/core/include.
// c++ -std=c++17 -O2 -isystem "$C2" -I. -I../../kernel/ct1105-sb/tools test_vdec_yuv.cpp -o test
#include "ct1105_vdec_yuv.h"

#include <cassert>
#include <cstring>
#include <random>
#include <vector>

using Bytes = std::vector<uint8_t>;
constexpr int W = 1920, H = 1080, Guard = 65;

static C2PlanarLayout makeLayout(int sy, int su, int sv, int step) {
    C2PlanarLayout layout{};
    layout.type = C2PlanarLayout::TYPE_YUV;
    layout.numPlanes = 3;
    auto set = [&](int index, C2PlaneInfo::channel_t channel, int stride) {
        auto& p = layout.planes[index];
        p.channel = channel;
        p.rowInc = stride;
        p.colInc = index ? step : 1;
        p.rowSampling = p.colSampling = index ? 2 : 1;
        p.allocatedDepth = p.bitDepth = 8;
    };
    set(0, C2PlaneInfo::CHANNEL_Y, sy);
    set(1, C2PlaneInfo::CHANNEL_CB, su);
    set(2, C2PlaneInfo::CHANNEL_CR, sv);
    return layout;
}

static void check(Bytes& src, const Bytes& ref, int sy, int su, int sv, int step, bool vu) {
    auto layout = makeLayout(sy, su, sv, step);
    const int first = Guard + sy * 1088;
    const int second = first + (step == 2 ? 1 : (vu ? sv : su) * 544);
    const int u = vu ? second : first, v = vu ? first : second;
    Bytes dst(first + (step == 2 ? su : su + sv) * 544 + Guard, 0xa5);
    Bytes expected = dst;
    auto* yPtr = dst.data() + Guard;
    auto* uPtr = dst.data() + u;
    auto* vPtr = dst.data() + v;
    auto copy = [&](const C2PlanarLayout& l, uint8_t* y, uint8_t* cb, uint8_t* cr, int h) {
        return ct1105::copyVdec420(src.data(), l, y, cb, cr, W, h);
    };
    assert(!copy(layout, nullptr, uPtr, vPtr, H));
    assert(!copy(layout, yPtr, uPtr, vPtr, H + 8));
    assert(!copy(layout, yPtr, uPtr, uPtr, H));
    assert(!copy(layout, src.data(), uPtr, vPtr, H));
    assert(!copy(layout, uPtr, uPtr, vPtr, H));
    assert(!copy(makeLayout(W - 1, su, sv, step), yPtr, uPtr, vPtr, H));
    assert(!copy(makeLayout(INT_MAX, su, sv, step), yPtr, uPtr, vPtr, H));
    assert(!copy(makeLayout(sy, -su, sv, step), yPtr, uPtr, vPtr, H));
    assert(!copy(makeLayout(sy, su, W * step / 2 - 1, step), yPtr, uPtr, vPtr, H));
    if (step == 2) {
        assert(!copy(makeLayout(sy, su, sv + 1, step), yPtr, uPtr, vPtr, H));
        assert(!copy(layout, yPtr, uPtr, uPtr + 2, H));
    }
    auto bad = layout;
    bad.planes[1].bitDepth = 10;
    assert(!copy(bad, yPtr, uPtr, vPtr, H));
    assert(dst == expected);
    for (int r = 0; r < H; ++r)
        std::memcpy(expected.data() + Guard + r * sy, ref.data() + r * W, W);
    for (int r = 0; r < H / 2; ++r) {
        for (int x = 0; x < W / 2; ++x) {
            expected[u + r * su + x * step] = ref[(H + r) * W + 2 * x];
            expected[v + r * sv + x * step] = ref[(H + r) * W + 2 * x + 1];
        }
    }
    assert(copy(layout, yPtr, uPtr, vPtr, H));
    assert(dst == expected);
}

int main() {
    Bytes src(2048 * 1088 * 3 / 2), ref(W * H * 3 / 2);
    std::mt19937 rng(1105);
    for (auto& b : src) b = static_cast<uint8_t>(rng());
    // test_detile.py verifies this reference against the kernel's row maps.
    detile_nv12(src.data(), ref.data(), W, H);
    for (bool vu : {false, true}) {
        check(src, ref, W, W, W, 2, vu);
        check(src, ref, 2048, 2048, 2048, 2, vu);
        check(src, ref, 1931, 1961, 1961, 2, vu);
        check(src, ref, W, W / 2, W / 2, 1, vu);
        check(src, ref, 2048, 1024, 993, 1, vu);
    }
}
