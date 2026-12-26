#pragma once

#include <C2Buffer.h>
#include <climits>
#include <cstdint>

#include "detile.h"

namespace ct1105 {
namespace vdec_yuv {

constexpr unsigned kWidth = 1920;
constexpr unsigned kHeight = 1080;
constexpr unsigned kPitch = 2048;
constexpr unsigned kTiledYBytes = kPitch * 1088;

enum class Plane { Y, UV, VU, Planar };

// The source is NV21. Deinterleave one cache line directly into Cb and Cr.
inline void splitVU(const uint8_t* src, uint8_t* u, uint8_t* v) {
#if defined(__ARM_NEON)
    const uint8x16x2_t a = vld2q_u8(src);
    const uint8x16x2_t b = vld2q_u8(src + 32);
    vst1q_u8(v, a.val[0]);
    vst1q_u8(v + 16, b.val[0]);
    vst1q_u8(u, a.val[1]);
    vst1q_u8(u + 16, b.val[1]);
#else
    for (unsigned i = 0; i < 32; ++i) {
        v[i] = src[2 * i];
        u[i] = src[2 * i + 1];
    }
#endif
}

// Visit successive cache lines in tile order. A group spans four alternate
// rows of one 16-row luma or 8-row chroma strip. Clip the final strip only.
template<Plane mode, bool tail>
inline void copyStrip(const uint8_t* src, unsigned strip, uint8_t* dst, unsigned stride,
                      uint8_t* v, unsigned vStride) {
    constexpr unsigned chroma = mode != Plane::Y;
    constexpr unsigned rows = 16 >> chroma;
    constexpr unsigned visible = tail ? (kHeight >> chroma) % rows : rows;
    const unsigned first = strip * rows;
    src += first * kPitch;
    for (unsigned x = 0; x < kWidth; x += 64) {
        for (unsigned g = 0; g < rows / 4; ++g, src += 256) {
            const unsigned r = ct1105_row0(strip, x >> 6, g, chroma);
            for (unsigned i = 0; i < 4; ++i) {
                if (tail && r + 2 * i >= visible) break;
                const unsigned y = first + r + 2 * i;
                if constexpr (mode == Plane::Planar) {
                    splitVU(src + i * 64, dst + y * stride + x / 2, v + y * vStride + x / 2);
                } else {
                    ct1105_line64(src + i * 64, dst + y * stride + x, mode == Plane::UV);
                }
            }
        }
    }
}

template<Plane mode>
inline void copyPlane(const uint8_t* src, uint8_t* dst, unsigned stride,
                      uint8_t* v = nullptr, unsigned vStride = 0) {
    constexpr unsigned strips = kHeight / 16;
    for (unsigned s = 0; s < strips; ++s)
        copyStrip<mode, false>(src, s, dst, stride, v, vStride);
    copyStrip<mode, true>(src, strips, dst, stride, v, vStride);
}

inline bool validPlane(const C2PlaneInfo& p, C2PlaneInfo::channel_t channel,
                       unsigned sampling, int step) {
    return p.channel == channel && p.allocatedDepth == 8 && p.bitDepth == 8 &&
           p.rightShift == 0 && p.colSampling == sampling && p.rowSampling == sampling &&
           p.colInc == step && p.rowInc >= static_cast<int>(kWidth / sampling) * step &&
           p.rowInc <= INT_MAX / static_cast<int>(kHeight / sampling);
}

struct Span {
    const uint8_t* data;
    size_t bytes;

    bool intersects(Span other) const {
        const auto a = reinterpret_cast<uintptr_t>(data);
        const auto b = reinterpret_cast<uintptr_t>(other.data);
        return a <= b ? b - a < bytes : a - b < other.bytes;
    }
};

}  // namespace vdec_yuv

// The caller maps and synchronizes the full 2048x1088 tiled NV21 allocation
// and supplies the three mapped C2 component pointers. Leave padding untouched.
inline bool copyVdec420(const uint8_t* tiled, const C2PlanarLayout& layout,
                        uint8_t* dstY, uint8_t* dstU, uint8_t* dstV, int width, int height) {
    using namespace vdec_yuv;
    if (!tiled || !dstY || !dstU || !dstV || width != 1920 || height != 1080 ||
        layout.type != C2PlanarLayout::TYPE_YUV || layout.numPlanes != 3) return false;

    const auto& y = layout.planes[C2PlanarLayout::PLANE_Y];
    const auto& u = layout.planes[C2PlanarLayout::PLANE_U];
    const auto& v = layout.planes[C2PlanarLayout::PLANE_V];
    if ((u.colInc != 1 && u.colInc != 2) ||
        !validPlane(y, C2PlaneInfo::CHANNEL_Y, 1, 1) ||
        !validPlane(u, C2PlaneInfo::CHANNEL_CB, 2, u.colInc) ||
        !validPlane(v, C2PlaneInfo::CHANNEL_CR, 2, u.colInc)) return false;

    const Span src{tiled, kTiledYBytes * 3 / 2};
    const Span luma{dstY, (kHeight - 1) * y.rowInc + kWidth};
    if (src.intersects(luma)) return false;
    const bool planar = u.colInc == 1;
    if (!planar && (u.rowInc != v.rowInc || (dstU + 1 != dstV && dstV + 1 != dstU)))
        return false;
    const bool vu = !planar && dstV + 1 == dstU;
    const Span cb{vu ? dstV : dstU, (kHeight / 2 - 1) * u.rowInc + (kWidth / 2) * u.colInc};
    if (src.intersects(cb) || luma.intersects(cb)) return false;
    if (planar) {
        const Span cr{dstV, (kHeight / 2 - 1) * v.rowInc + kWidth / 2};
        if (src.intersects(cr) || luma.intersects(cr) || cb.intersects(cr)) return false;
    }

    copyPlane<Plane::Y>(tiled, dstY, y.rowInc);
    const uint8_t* chroma = tiled + kTiledYBytes;
    if (planar) copyPlane<Plane::Planar>(chroma, dstU, u.rowInc, dstV, v.rowInc);
    else if (vu) copyPlane<Plane::VU>(chroma, dstV, v.rowInc);
    else copyPlane<Plane::UV>(chroma, dstU, u.rowInc);
    return true;
}

}  // namespace ct1105
