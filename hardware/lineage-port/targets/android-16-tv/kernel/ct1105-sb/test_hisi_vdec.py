#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile-and-execute unit tests for Hi3798CV200 HiVDHV400R003 kernel driver (hisi_ct1105_vdec.c)."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
DRIVER = HERE / "drivers/hisi_ct1105_vdec.c"


class HisiVdecDriverTests(unittest.TestCase):
    def test_detiler_crg_reset_and_msg_patching_in_c(self) -> None:
        src = DRIVER.read_text(encoding="utf-8")
        marker_start = "#define DRIVER_NAME"
        marker_end = "static int ct1105_vdec_pin_dmabuf("
        self.assertIn(marker_start, src)
        self.assertIn(marker_end, src)
        msg_start = "static void ct1105_vdec_patch_msgs("
        msg_end = "static int ct1105_vdec_alloc_ctx("
        self.assertIn(msg_start, src)
        self.assertIn(msg_end, src)

        core_slice = src[src.index(marker_start):src.index(marker_end)]
        patch_slice = src[src.index(msg_start):src.index(msg_end)]

        harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int32_t __s32;
typedef uint32_t __u32;
typedef uint64_t __u64;
typedef uint64_t dma_addr_t;
typedef int irqreturn_t;

#define __iomem
#define IRQ_NONE 0
#define IRQ_HANDLED 1
#define EINVAL 22
#define EIO 5
#define ETIMEDOUT 110
#define BIT(n) (1U << (n))
#define GENMASK(h, l) (((~0U) << (l)) & (~0U >> (31 - (h))))
#define ALIGN(x, a) (((x) + ((a) - 1U)) & ~((a) - 1U))
#define IS_ALIGNED(x, a) (((x) & ((uintptr_t)(a) - 1U)) == 0)
#define min(a, b) ((a) < (b) ? (a) : (b))
#define _IO(t, n) (n)
#define _IOR(t, n, s) (n)
#define _IOW(t, n, s) (n)
#define _IOWR(t, n, s) (n)

struct device { int dummy; };
struct mutex { int dummy; };
struct completion { int done; };
struct miscdevice { int dummy; };
struct dma_buf;
struct dma_buf_attachment;
struct sg_table;

static u32 crg_Writes[32];
static int crg_Write_Count;

static inline u32 readl(const volatile void *addr) {
    return *(const volatile u32 *)addr;
}
static inline void writel(u32 val, volatile void *addr) {
    *(volatile u32 *)addr = val;
    if (crg_Write_Count < 32) crg_Writes[crg_Write_Count++] = val;
}
#define readl_relaxed readl
#define writel_relaxed writel
static inline void udelay(unsigned int us) { (void)us; }
static inline void complete(struct completion *c) { c->done++; }
''' + core_slice + "\n" + patch_slice + r'''

static void swizzle_nv21_tile(const u8 *lin_y, const u8 *lin_u, const u8 *lin_v,
                              u32 width, u32 height,
                              u8 *tile_y_buf, u8 *tile_uv_buf, u32 tile_stride) {
    u32 strip = tile_stride * 16U;
    for (u32 y = 0; y < height; y++) {
        for (u32 x = 0; x < width; x++) {
            u32 ty = (y / 16U) & 1U;
            u32 tx = (x / 64U) & 3U;
            u32 mapped = ct1105_row_map_y(ty, tx, y & 15U);
            size_t off = (size_t)strip * (y / 16U) + (size_t)(x / 64U) * 1024U +
                         (size_t)mapped * 64U + (x & 63U);
            tile_y_buf[off] = lin_y[(size_t)y * width + x];
        }
    }
    for (u32 cy = 0; cy < height / 2U; cy++) {
        for (u32 cx = 0; cx < width / 2U; cx++) {
            u32 bx = cx * 2U;
            u32 ty = (cy / 8U) & 1U;
            u32 tx = (bx / 64U) & 3U;
            u32 mapped = ct1105_row_map_uv(ty, tx, cy & 7U);
            size_t off = (size_t)(strip / 2U) * (cy / 8U) + (size_t)(bx / 64U) * 512U +
                         (size_t)mapped * 64U + (bx & 63U);
            /* NV21 stores V then U */
            tile_uv_buf[off] = lin_v[(size_t)cy * (width / 2U) + cx];
            tile_uv_buf[off + 1U] = lin_u[(size_t)cy * (width / 2U) + cx];
        }
    }
}

int main(void) {
    /* 1. Verify exact 64x16 NV21_TILE -> Linear NV12 detiler & UV swap on 300x130 (unaligned) & 1280x720 */
    const u32 dims[2][2] = { { 300U, 130U }, { 1280U, 720U } };
    for (int d = 0; d < 2; d++) {
        u32 w = dims[d][0], h = dims[d][1];
        u32 tstride = ALIGN(w, 256U);
        u32 ah = ALIGN(h, 64U);
        u32 dstride = ALIGN(w, 64U);
        u8 *lin_y = calloc(w * h, 1);
        u8 *lin_u = calloc((w / 2U) * (h / 2U), 1);
        u8 *lin_v = calloc((w / 2U) * (h / 2U), 1);
        u8 *tile_y = calloc((size_t)tstride * ah, 1);
        u8 *tile_uv = calloc((size_t)tstride * (ah / 2U), 1);
        u8 *out_y = calloc((size_t)dstride * h, 1);
        u8 *out_uv = calloc((size_t)dstride * (h / 2U), 1);

        for (size_t i = 0; i < (size_t)w * h; i++) lin_y[i] = (u8)((i * 37U + 11U) & 0xffU);
        for (size_t i = 0; i < (size_t)(w / 2U) * (h / 2U); i++) {
            lin_u[i] = (u8)((i * 53U + 3U) & 0xffU);
            lin_v[i] = (u8)((i * 97U + 19U) & 0xffU);
        }
        swizzle_nv21_tile(lin_y, lin_u, lin_v, w, h, tile_y, tile_uv, tstride);
        assert(ct1105_vdec_detile_nv21_to_nv12(tile_y, tile_uv, tstride, out_y, out_uv, dstride, w, h) == 0);

        for (u32 y = 0; y < h; y++)
            assert(memcmp(out_y + (size_t)y * dstride, lin_y + (size_t)y * w, w) == 0);
        for (u32 cy = 0; cy < h / 2U; cy++) {
            for (u32 cx = 0; cx < w / 2U; cx++) {
                /* Linear NV12 must have U at 2*cx and V at 2*cx+1 */
                assert(out_uv[(size_t)cy * dstride + cx * 2U] == lin_u[(size_t)cy * (w / 2U) + cx]);
                assert(out_uv[(size_t)cy * dstride + cx * 2U + 1U] == lin_v[(size_t)cy * (w / 2U) + cx]);
            }
        }
        free(lin_y); free(lin_u); free(lin_v);
        free(tile_y); free(tile_uv); free(out_y); free(out_uv);
    }

    /* 2. Verify PERI_CRG30/93 power-on, glitchless reset, SMMU bypass, ISR, and power-off clock gating */
    u8 *mmio = calloc(0x10000, 1);
    u8 *crg = calloc(0x1000, 1);
    *(u32 *)(crg + PERI_CRG93) = CRG93_VDH_ALL_RST_OK;
    struct ct1105_vdec_dev vdec = { .base = mmio, .crg = crg };

    crg_Write_Count = 0;
    assert(ct1105_vdec_power_on_locked(&vdec) == 0);
    assert(vdec.active_contexts == 1U);
    assert((*(u32 *)(crg + PERI_CRG30) & CRG30_VDH_CKEN) == CRG30_VDH_CKEN);
    assert((*(u32 *)(crg + PERI_CRG30) & CRG30_VDH_ALL_SRST_REQ) == 0U);
    assert(*(u32 *)(mmio + VDH_SMMU_SCR) == SMMU_SCR_GLB_BYPASS);
    assert(*(u32 *)(mmio + SCD_REG_EMAR_ID) == SCD_EMAR_ID_INIT_VAL);

    *(u32 *)(mmio + SCD_REG_AVS_FLAG) = 1;
    ct1105_vdec_select_picture(&vdec, CT1105_VDEC_STD_HEVC);
    assert(*(u32 *)(mmio + SCD_REG_AVS_FLAG) == 0);
    assert(*(u32 *)(mmio + SCD_REG_VDH_SELRST) == 1);
    ct1105_vdec_select_picture(&vdec, CT1105_VDEC_STD_H264);
    assert(*(u32 *)(mmio + SCD_REG_VDH_SELRST) == 0);
    ct1105_vdec_select_picture(&vdec, CT1105_VDEC_STD_HEVC);
    ct1105_vdec_select_picture(&vdec, CT1105_VDEC_STD_VP9);
    assert(*(u32 *)(mmio + SCD_REG_VDH_SELRST) == 0);
    *(u32 *)(mmio + VDH_INT_STATE) = 0x1U;
    *(u32 *)(mmio + VDH_STATE) = VDH_STATE_DEC_OVER | 4U;
    assert(ct1105_vdec_isr(127, &vdec) == IRQ_HANDLED);
    assert(vdec.irq_done.done == 1);
    assert(vdec.last_vdh_state == (VDH_STATE_DEC_OVER | 4U));

    ct1105_vdec_power_off_locked(&vdec);
    assert(vdec.active_contexts == 0U);
    assert((*(u32 *)(crg + PERI_CRG30) & CRG30_VDH_CKEN) == 0U);

    /* 3. Verify kernel-enforced MsgSlot address patching overwrites forged user addresses */
    struct ct1105_vdec_ctx ctx = { .vdec = &vdec, .halmem_phys = 0x2a000000ULL };
    struct ct1105_vdec_frame_req req = { .video_standard = CT1105_VDEC_STD_H264, .num_slices = 2U };
    u32 refs[16];
    for (int i = 0; i < 16; i++) refs[i] = 0x2b000000U + (u32)i * 0x100000U;
    u32 slices[2 * 320];
    memset(slices, 0xff, sizeof(slices));
    memset(req.pic_msg_words, 0xde, sizeof(req.pic_msg_words));
    ct1105_vdec_patch_msgs(&ctx, &req, 0x2c000000U, 0x2c800000U, 0x2c900000U,
                           refs, req.pic_msg_words, slices);
    assert(req.pic_msg_words[1] == 0x2c000000U);
    assert(req.pic_msg_words[5] == 0x2a000000U + HALMEM_OFF_SED_TOP);
    assert(req.pic_msg_words[9] == 0x2a000000U + HALMEM_OFF_SLICEMSG);
    assert(req.pic_msg_words[26] == 0x2a000000U + HALMEM_OFF_H264_MN);
    assert(slices[8] == 0x2c900000U);
    assert(slices[63] == 0x2a000000U + HALMEM_OFF_SLICEMSG + VDEC_MSG_SLOT_BYTES);
    assert(slices[320 + 63] == 0U);

    req.video_standard = CT1105_VDEC_STD_VP9;
    ct1105_vdec_patch_msgs(&ctx, &req, 0x2c000000U, 0x2c800000U, 0U,
                           refs, req.pic_msg_words, slices);
    assert(req.pic_msg_words[32] == 0x2c000000U);
    assert(req.pic_msg_words[39] == 0x2a000000U + HALMEM_OFF_VP9_PROB_TAB);
    assert(req.pic_msg_words[41] == 0x2a000000U + HALMEM_OFF_VP9_PROB_CNT);
    assert(req.pic_msg_words[63] == 0x2a000000U + HALMEM_OFF_SLICEMSG);

    free(mmio);
    free(crg);
    puts("ALL_HISI_VDEC_UNIT_TESTS_PASSED");
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            c_path = Path(tmp) / "test_vdec.c"
            bin_path = Path(tmp) / "test_vdec"
            c_path.write_text(harness, encoding="utf-8")
            subprocess.run(["cc", "-O2", "-Wall", "-Wextra", "-Werror", str(c_path), "-o", str(bin_path)],
                           check=True)
            out = subprocess.run([str(bin_path)], capture_output=True, text=True, check=True).stdout
            self.assertIn("ALL_HISI_VDEC_UNIT_TESTS_PASSED", out)


if __name__ == "__main__":
    unittest.main()
