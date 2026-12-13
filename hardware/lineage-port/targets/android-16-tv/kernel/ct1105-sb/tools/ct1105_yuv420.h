#pragma once

#include <C2Buffer.h>
#include <libyuv.h>

#include <climits>
#include <cstddef>
#include <cstdint>
#include <utility>

namespace ct1105 {

enum class Sampling { Mono, Yuv420, Yuv422, Yuv444 };

// libyuv's public dimensions and strides are signed ints.
inline bool planeFits(int bytes, int rows, size_t stride) {
    return stride >= static_cast<size_t>(bytes) && stride <= static_cast<size_t>(INT_MAX / rows);
}

inline bool overlaps(const uint8_t* a, size_t aBytes, const uint8_t* b, size_t bBytes) {
    const auto first = reinterpret_cast<uintptr_t>(a);
    const auto second = reinterpret_cast<uintptr_t>(b);
    return first <= second ? second - first < aBytes : first - second < bBytes;
}

inline bool copyYuv8To420(Sampling sampling, const uint8_t* srcY, size_t sy,
                          const uint8_t* srcU, size_t su, const uint8_t* srcV, size_t sv,
                          const C2PlanarLayout& layout, uint8_t* dstY, uint8_t* dstU,
                          uint8_t* dstV, int width, int height) {
    if (width <= 0 || width >= INT_MAX || height <= 0 || height >= INT_MAX ||
        !srcY || !dstY || !dstU || !dstV || layout.type != C2PlanarLayout::TYPE_YUV ||
        layout.numPlanes != 3 || !planeFits(width, height, sy)) return false;

    const int cw = (width + 1) / 2;
    const int ch = (height + 1) / 2;
    const auto& y = layout.planes[C2PlanarLayout::PLANE_Y];
    const auto& u = layout.planes[C2PlanarLayout::PLANE_U];
    const auto& v = layout.planes[C2PlanarLayout::PLANE_V];
    auto is8Bit = [](const C2PlaneInfo& p, unsigned subsampling) {
        return p.allocatedDepth == 8 && p.bitDepth == 8 && p.rightShift == 0 &&
               p.rowSampling == subsampling && p.colSampling == subsampling;
    };
    if (y.channel != C2PlaneInfo::CHANNEL_Y || u.channel != C2PlaneInfo::CHANNEL_CB ||
        v.channel != C2PlaneInfo::CHANNEL_CR || !is8Bit(y, 1) || !is8Bit(u, 2) ||
        !is8Bit(v, 2) || y.colInc != 1 || !planeFits(width, height, y.rowInc) ||
        u.colInc != v.colInc || (u.colInc != 1 && u.colInc != 2)) return false;

    const bool planar = u.colInc == 1;
    const int rowBytes = cw * u.colInc;
    if (!planeFits(rowBytes, ch, u.rowInc) || !planeFits(rowBytes, ch, v.rowInc)) return false;
    const size_t yBytes = (height - 1) * y.rowInc + width;
    const size_t uBytes = (ch - 1) * u.rowInc + rowBytes;
    const size_t vBytes = (ch - 1) * v.rowInc + rowBytes;
    uint8_t* packed = nullptr;
    if (planar) {
        if (overlaps(dstU, uBytes, dstV, vBytes) || overlaps(dstY, yBytes, dstU, uBytes) ||
            overlaps(dstY, yBytes, dstV, vBytes)) return false;
    } else {
        if (u.rowInc != v.rowInc) return false;
        if (dstV == dstU + 1) packed = dstU;
        else if (dstU == dstV + 1) packed = dstV;
        else return false;
        if (overlaps(dstY, yBytes, packed, uBytes)) return false;
    }

    if (sampling == Sampling::Mono) {
        libyuv::CopyPlane(srcY, sy, dstY, y.rowInc, width, height);
        if (packed) {
            libyuv::SetPlane(packed, u.rowInc, rowBytes, ch, 128);
        } else {
            libyuv::SetPlane(dstU, u.rowInc, cw, ch, 128);
            libyuv::SetPlane(dstV, v.rowInc, cw, ch, 128);
        }
        return true;
    }
    const int srcWidth = sampling == Sampling::Yuv444 ? width : cw;
    const int srcRows = sampling == Sampling::Yuv420 ? ch : height;
    if (!srcU || !srcV || !planeFits(srcWidth, srcRows, su) ||
        !planeFits(srcWidth, srcRows, sv)) return false;
    if (planar) {
        auto convert = libyuv::I420Copy;
        if (sampling == Sampling::Yuv422) convert = libyuv::I422ToI420;
        if (sampling == Sampling::Yuv444) convert = libyuv::I444ToI420;
        return convert(srcY, sy, srcU, su, srcV, sv, dstY, y.rowInc, dstU, u.rowInc,
                       dstV, v.rowInc, width, height) == 0;
    }
    auto convert = libyuv::I420ToNV12;
    if (sampling == Sampling::Yuv422) convert = libyuv::I422ToNV21;
    if (sampling == Sampling::Yuv444) convert = libyuv::I444ToNV12;
    // I422ToNV21 writes V first. The other converters write U first.
    if ((sampling == Sampling::Yuv422) != (packed == dstV)) {
        std::swap(srcU, srcV);
        std::swap(su, sv);
    }
    return convert(srcY, sy, srcU, su, srcV, sv, dstY, y.rowInc, packed, u.rowInc,
                   width, height) == 0;
}

}  // namespace ct1105
