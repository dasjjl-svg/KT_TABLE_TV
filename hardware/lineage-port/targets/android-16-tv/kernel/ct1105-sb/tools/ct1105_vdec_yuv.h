#pragma once

#include <C2Buffer.h>
#include <climits>
#include <cstdint>
#include <cstring>

#include "detile.h"

namespace ct1105 {
namespace vdec_yuv {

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
// rows of one 16-row luma or 8-row chroma strip. Clip partial bottom rows and
// partial right-edge columns (e.g. 854x480 or 426x240) without overflowing rowInc.
template<Plane mode>
inline void copyStrip(const uint8_t* src, unsigned pitch, unsigned visW, unsigned visH,
                      unsigned strip, bool tail, uint8_t* dst, unsigned stride,
                      uint8_t* v, unsigned vStride) {
    constexpr unsigned chroma = mode != Plane::Y;
    constexpr unsigned rows = 16u >> chroma;
    const unsigned visible = tail ? ((visH >> chroma) % rows) : rows;
    if (tail && !visible) return;
    const unsigned first = strip * rows;
    src += static_cast<size_t>(first) * pitch;
    for (unsigned x = 0; x < visW; x += 64u) {
        const bool fullCol = (x + 64u <= visW);
        const unsigned rem = visW - x;
        for (unsigned g = 0; g < rows / 4u; ++g, src += 256) {
            const unsigned r = ct1105_row0(strip, x >> 6, g, chroma);
            for (unsigned i = 0; i < 4u; ++i) {
                if (tail && r + 2u * i >= visible) break;
                const unsigned y = first + r + 2u * i;
                const uint8_t* lineSrc = src + i * 64u;
                if constexpr (mode == Plane::Planar) {
                    if (fullCol) {
                        splitVU(lineSrc, dst + static_cast<size_t>(y) * stride + x / 2u,
                                v + static_cast<size_t>(y) * vStride + x / 2u);
                    } else {
                        uint8_t tmpU[32], tmpV[32];
                        splitVU(lineSrc, tmpU, tmpV);
                        std::memcpy(dst + static_cast<size_t>(y) * stride + x / 2u, tmpU, rem / 2u);
                        std::memcpy(v + static_cast<size_t>(y) * vStride + x / 2u, tmpV, rem / 2u);
                    }
                } else {
                    if (fullCol) {
                        ct1105_line64(lineSrc, dst + static_cast<size_t>(y) * stride + x,
                                      mode == Plane::UV);
                    } else if constexpr (mode == Plane::UV) {
                        uint8_t tmp[64];
                        ct1105_line64(lineSrc, tmp, 1u);
                        std::memcpy(dst + static_cast<size_t>(y) * stride + x, tmp, rem);
                    } else {
                        std::memcpy(dst + static_cast<size_t>(y) * stride + x, lineSrc, rem);
                    }
                }
            }
        }
    }
}

template<Plane mode>
inline void copyPlane(const uint8_t* src, unsigned pitch, unsigned visW, unsigned visH,
                      uint8_t* dst, unsigned stride, unsigned begin, unsigned end,
                      uint8_t* v = nullptr, unsigned vStride = 0) {
    const unsigned fullStrips = visH / 16u;
    for (unsigned s = begin; s < fullStrips && s < end; ++s)
        copyStrip<mode>(src, pitch, visW, visH, s, false, dst, stride, v, vStride);
    if (end > fullStrips && (visH % 16u) != 0u)
        copyStrip<mode>(src, pitch, visW, visH, fullStrips, true, dst, stride, v, vStride);
}

inline bool validPlane(const C2PlaneInfo& p, C2PlaneInfo::channel_t channel,
                       unsigned sampling, int step, unsigned visW, unsigned visH) {
    return p.channel == channel && p.allocatedDepth == 8 && p.bitDepth == 8 &&
           p.rightShift == 0 && p.colSampling == sampling && p.rowSampling == sampling &&
           p.colInc == step && p.rowInc >= static_cast<int>(visW / sampling) * step &&
           p.rowInc <= INT_MAX / static_cast<int>(visH / sampling);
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

// The caller maps and synchronizes the tiled NV21 DMA-BUF allocation
// and supplies the three mapped C2 component pointers. Leave padding untouched.
inline bool copyVdec420(const uint8_t* tiled, const C2PlanarLayout& layout,
                        uint8_t* dstY, uint8_t* dstU, uint8_t* dstV, int width, int height,
                        unsigned begin = 0, unsigned end = UINT_MAX,
                        unsigned codedWidth = 0, unsigned codedHeight = 0) {
    using namespace vdec_yuv;
    if (!tiled || !dstY || !dstU || !dstV ||
        width < 64 || width > 1920 || (width & 1) ||
        height < 64 || height > 1080 || (height & 1) ||
        layout.type != C2PlanarLayout::TYPE_YUV || layout.numPlanes != 3) {
        return false;
    }
    const unsigned visW = static_cast<unsigned>(width);
    const unsigned visH = static_cast<unsigned>(height);
    const unsigned cW = codedWidth ? codedWidth : visW;
    const unsigned cH = codedHeight ? codedHeight : visH;
    if (cW < visW || cW > 1920u || cH < visH || cH > 1088u) return false;

    const unsigned totalStrips = (visH + 15u) / 16u;
    if (end == UINT_MAX) end = totalStrips;
    if (begin >= end || end > totalStrips) return false;

    const unsigned pitch = (cW + 255u) & ~255u;
    const unsigned alignedH = (cH + 63u) & ~63u;
    const size_t tiledYBytes = static_cast<size_t>(pitch) * alignedH;

    const auto& y = layout.planes[C2PlanarLayout::PLANE_Y];
    const auto& u = layout.planes[C2PlanarLayout::PLANE_U];
    const auto& v = layout.planes[C2PlanarLayout::PLANE_V];
    if ((u.colInc != 1 && u.colInc != 2) ||
        !validPlane(y, C2PlaneInfo::CHANNEL_Y, 1, 1, visW, visH) ||
        !validPlane(u, C2PlaneInfo::CHANNEL_CB, 2, u.colInc, visW, visH) ||
        !validPlane(v, C2PlaneInfo::CHANNEL_CR, 2, u.colInc, visW, visH)) {
        return false;
    }

    const Span src{tiled, tiledYBytes * 3u / 2u};
    const Span luma{dstY, static_cast<size_t>(visH - 1u) * static_cast<size_t>(y.rowInc) + visW};
    if (src.intersects(luma)) return false;
    const bool planar = u.colInc == 1;
    if (!planar && (u.rowInc != v.rowInc || (dstU + 1 != dstV && dstV + 1 != dstU)))
        return false;
    const bool vu = !planar && dstV + 1 == dstU;
    const Span cb{vu ? dstV : dstU,
                  static_cast<size_t>(visH / 2u - 1u) * static_cast<size_t>(u.rowInc) +
                      static_cast<size_t>(visW / 2u) * static_cast<size_t>(u.colInc)};
    if (src.intersects(cb) || luma.intersects(cb)) return false;
    if (planar) {
        const Span cr{dstV,
                      static_cast<size_t>(visH / 2u - 1u) * static_cast<size_t>(v.rowInc) +
                          visW / 2u};
        if (src.intersects(cr) || luma.intersects(cr) || cb.intersects(cr)) return false;
    }

    copyPlane<Plane::Y>(tiled, pitch, visW, visH, dstY, static_cast<unsigned>(y.rowInc), begin, end);
    const uint8_t* chroma = tiled + tiledYBytes;
    if (planar) {
        copyPlane<Plane::Planar>(chroma, pitch, visW, visH, dstU, static_cast<unsigned>(u.rowInc),
                                 begin, end, dstV, static_cast<unsigned>(v.rowInc));
    } else if (vu) {
        copyPlane<Plane::VU>(chroma, pitch, visW, visH, dstV, static_cast<unsigned>(v.rowInc),
                             begin, end);
    } else {
        copyPlane<Plane::UV>(chroma, pitch, visW, visH, dstU, static_cast<unsigned>(u.rowInc),
                             begin, end);
    }
    return true;
}

}  // namespace ct1105
