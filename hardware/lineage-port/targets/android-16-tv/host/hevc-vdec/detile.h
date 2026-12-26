#pragma once

#include <stddef.h>
#include <stdint.h>
#if defined(__ARM_NEON)
#include <arm_neon.h>
#else
#include <string.h>
#endif

// Each 64-byte run is one cache line. UV needs an adjacent-byte swap.
static inline __attribute__((always_inline))
void ct1105_line64(const uint8_t *src, uint8_t *dst, unsigned uv) {
#if defined(__ARM_NEON)
    uint8x16x4_t line = vld1q_u8_x4(src);
    if (uv) {
        line.val[0] = vrev16q_u8(line.val[0]);
        line.val[1] = vrev16q_u8(line.val[1]);
        line.val[2] = vrev16q_u8(line.val[2]);
        line.val[3] = vrev16q_u8(line.val[3]);
    }
    vst1q_u8_x4(dst, line);
#else
    if (!uv) {
        memcpy(dst, src, 64);
    } else {
        for (unsigned i = 0; i < 64; ++i) dst[i] = src[i ^ 1];
    }
#endif
}

// Inverse of the kernel's ct1105_row_map_y and ct1105_row_map_uv.
// Four consecutive source lines land on rows r, r+2, r+4, r+6.
static inline unsigned ct1105_row0(unsigned strip, unsigned tile,
                                    unsigned group, unsigned uv) {
    if (uv) return (strip ^ tile ^ (tile >> 1) ^ group) & 1u;
    unsigned bank = group >> 1;
    unsigned low = (strip ^ tile ^ bank) & 1u;
    unsigned high = (group ^ (tile >> 1) ^ (bank & tile)) & 1u;
    return low | (high << 3);
}

static inline __attribute__((always_inline))
void ct1105_detile_plane(const uint8_t *__restrict src, uint8_t *__restrict dst,
                         unsigned width, unsigned rows, unsigned pitch, unsigned uv) {
    const unsigned tile_h = 16u >> uv;
    const unsigned groups = tile_h / 4;
    const unsigned complete = rows / tile_h;
    // Walk whole tiles in storage order, reusing the destination strip.
    for (unsigned strip = 0; strip < complete; ++strip) {
        const uint8_t *s = src;
        for (unsigned x = 0; x < width; x += 64) {
            for (unsigned g = 0; g < groups; ++g, s += 256) {
                unsigned r = ct1105_row0(strip, x >> 6, g, uv);
                uint8_t *d = dst + x + r * width;
                ct1105_line64(s,       d,             uv);
                ct1105_line64(s + 64,  d + 2 * width, uv);
                ct1105_line64(s + 128, d + 4 * width, uv);
                ct1105_line64(s + 192, d + 6 * width, uv);
            }
        }
        src += tile_h * pitch;
        dst += tile_h * width;
    }
    // The final strip can be partial, e.g. 8 luma rows at 1080p.
    const unsigned tail = rows % tile_h;
    if (tail) {
        for (unsigned x = 0; x < width; x += 64) {
            for (unsigned g = 0; g < groups; ++g, src += 256) {
                unsigned r = ct1105_row0(complete, x >> 6, g, uv);
                for (unsigned k = 0; k < 4 && r < tail; ++k, r += 2)
                    ct1105_line64(src + 64 * k, dst + x + r * width, uv);
            }
        }
    }
}

// Hi3798CV200 NV21_TILE -> tightly packed NV12. Width is a multiple of 64,
// height is even. Buffers must be distinct and CPU-accessible. The caller
// brackets access to any DMA-BUF with DMA_BUF_IOCTL_SYNC.
static inline void detile_nv12(const uint8_t *tiled, uint8_t *nv12,
                               unsigned w, unsigned h) {
    const unsigned pitch = (w + 255u) & ~255u;
    const size_t y_bytes = (size_t)pitch * ((h + 63u) & ~63u);
    ct1105_detile_plane(tiled, nv12, w, h, pitch, 0);
    ct1105_detile_plane(tiled + y_bytes, nv12 + (size_t)w * h, w, h / 2, pitch, 1);
}
