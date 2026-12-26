import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent

# Supply the public C2 plane fields used by the production helper. Conversion and
# copy operations link to the host's real libyuv.
C2_LAYOUT = """
struct C2PlaneInfo {
    enum Channel { CHANNEL_Y, CHANNEL_CB, CHANNEL_CR } channel;
    int colInc, rowInc;
    unsigned colSampling, rowSampling, allocatedDepth, bitDepth, rightShift;
};
struct C2PlanarLayout {
    enum { TYPE_YUV, TYPE_RGB, PLANE_Y = 0, PLANE_U = 1, PLANE_V = 2 };
    int type, numPlanes;
    C2PlaneInfo planes[3];
};
"""

FIXTURE = r'''
#include "ct1105_yuv420.h"
#include <array>
#include <cassert>
#include <vector>

using ct1105::Sampling;
using Bytes = std::vector<uint8_t>;
constexpr uint8_t guard = 0xa5;

enum class Order { Planar, NV12, NV21 };

void check(int w, int h, Sampling input, Order order) {
    const int cw = (w + 1) / 2, ch = (h + 1) / 2;
    const bool planar = order == Order::Planar;
    const int step = planar ? 1 : 2;
    const int dy = w + 5, du = step * cw + 3, dv = planar ? cw + 7 : du;
    const int sy = w + 3, su = w + 5, sv = w + 9;
    C2PlanarLayout layout = {C2PlanarLayout::TYPE_YUV, 3, {
        {C2PlaneInfo::CHANNEL_Y, 1, dy, 1, 1, 8, 8, 0},
        {C2PlaneInfo::CHANNEL_CB, step, du, 2, 2, 8, 8, 0},
        {C2PlaneInfo::CHANNEL_CR, step, dv, 2, 2, 8, 8, 0}}};
    Bytes sourceY(sy * h, guard), sourceU(su * h, guard), sourceV(sv * h, guard);
    for (int r = 0; r < h; ++r) {
        for (int c = 0; c < w; ++c) {
            sourceY[r * sy + c] = 1 + r * w + c;
            sourceU[r * su + c] = 30 + (input == Sampling::Yuv420 ? r * cw + c : 0);
            sourceV[r * sv + c] = 90 + (input == Sampling::Yuv420 ? r * cw + c : 0);
        }
    }
    std::array<Bytes, 3> out = {Bytes(dy * h + 2, guard), Bytes(du * ch + 2, guard),
                                Bytes(dv * ch + 2, guard)};
    auto original = out;
    auto expected = out;
    auto u = [&](auto& planes) { return planes[1].data() + 1 + (order == Order::NV21); };
    auto v = [&](auto& planes) {
        return planes[planar ? 2 : 1].data() + 1 + (order == Order::NV12);
    };
    for (int r = 0; r < h; ++r)
        for (int c = 0; c < w; ++c)
            expected[0][1 + r * dy + c] = sourceY[r * sy + c];
    for (int r = 0; r < ch; ++r)
        for (int c = 0; c < cw; ++c) {
            u(expected)[r * du + c * step] = input == Sampling::Mono ? 128 : sourceU[r * su + c];
            v(expected)[r * dv + c * step] = input == Sampling::Mono ? 128 : sourceV[r * sv + c];
        }
    auto copy = [&](const C2PlanarLayout& l, uint8_t* dstV, size_t yStride) {
        return ct1105::copyYuv8To420(input, sourceY.data(), yStride,
            input == Sampling::Mono ? nullptr : sourceU.data(), su,
            input == Sampling::Mono ? nullptr : sourceV.data(), sv,
            l, out[0].data() + 1, u(out), dstV, w, h);
    };
    assert(copy(layout, v(out), sy));
    assert(out == expected); // compares every active byte and every padding/guard byte
    out = original;
    assert(!copy(layout, u(out), sy));  // ambiguous/overlapping chroma
    assert(!copy(layout, v(out), 0));
    auto invalid = layout;
    invalid.planes[1].bitDepth = 10;
    assert(!copy(invalid, v(out), sy));
    invalid = layout;
    invalid.planes[1].rowInc = cw * step - 1;
    assert(!copy(invalid, v(out), sy));
    invalid = layout;
    invalid.planes[2].colInc = 3;
    assert(!copy(invalid, v(out), sy));
    assert(out == original);

    if (input == Sampling::Yuv420 && h >= 4) {
        const int mid = (h / 2) & ~1;
        if (mid > 0 && mid < h) {
            out = original;
            assert(ct1105::copyYuv420SliceTo420(sourceY.data(), sy, sourceU.data(), su,
                sourceV.data(), sv, layout, out[0].data() + 1, u(out), v(out), w, h, 0, mid));
            assert(ct1105::copyYuv420SliceTo420(sourceY.data(), sy, sourceU.data(), su,
                sourceV.data(), sv, layout, out[0].data() + 1, u(out), v(out), w, h, mid, h));
            assert(out == expected);
            assert(!ct1105::copyYuv420SliceTo420(sourceY.data(), sy, sourceU.data(), su,
                sourceV.data(), sv, layout, out[0].data() + 1, u(out), v(out), w, h, 1, h));
        }
    }
}

void checkBottomPad() {
    const int w = 16, h = 5, allocH = 8;
    const int cw = 8, allocCh = 4;
    C2PlanarLayout nv12 = {C2PlanarLayout::TYPE_YUV, 3, {
        {C2PlaneInfo::CHANNEL_Y, 1, w, 1, 1, 8, 8, 0},
        {C2PlaneInfo::CHANNEL_CB, 2, cw * 2, 2, 2, 8, 8, 0},
        {C2PlaneInfo::CHANNEL_CR, 2, cw * 2, 2, 2, 8, 8, 0}}};
    Bytes dstY(w * allocH, 0x11);
    Bytes dstUV(cw * 2 * allocCh, 0x22);
    for (int c = 0; c < w; ++c) dstY[(h - 1) * w + c] = static_cast<uint8_t>(0x80 + c);
    for (int c = 0; c < cw * 2; ++c) dstUV[2 * cw * 2 + c] = static_cast<uint8_t>(0x40 + c);
    ct1105::padBottomRows420(nv12, dstY.data(), dstUV.data(), dstUV.data() + 1, w, h, allocH);
    for (int r = h; r < allocH; ++r)
        for (int c = 0; c < w; ++c)
            assert(dstY[r * w + c] == static_cast<uint8_t>(0x80 + c));
    for (int c = 0; c < cw * 2; ++c)
        assert(dstUV[3 * cw * 2 + c] == static_cast<uint8_t>(0x40 + c));
}

int main() {
    for (auto input : {Sampling::Mono, Sampling::Yuv420, Sampling::Yuv422, Sampling::Yuv444})
        for (auto output : {Order::NV12, Order::NV21, Order::Planar}) {
            check(1, 1, input, output);
            check(5, 3, input, output);
            check(18, 4, input, output);
            check(18, 6, input, output);
        }
    checkBottomPad();
}
'''


class CodecYuvLayout(unittest.TestCase):
    def test_copy_into_padded_c2_planes(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "C2Buffer.h").write_text(C2_LAYOUT)
            (work / "fixture.cpp").write_text(FIXTURE)
            subprocess.run([
                *shlex.split(os.environ.get("CXX", "c++")), "-std=c++17", "-Wall", "-Wextra",
                "-Werror", *shlex.split(os.environ.get("CPPFLAGS", "")), "-I", str(work),
                "-I", str(ROOT / "tools"), str(work / "fixture.cpp"),
                *shlex.split(os.environ.get("LDFLAGS", "")), "-lyuv", "-o", str(work / "fixture"),
            ], check=True)
            subprocess.run([str(work / "fixture")], check=True)
