/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
#ifndef _UAPI_CT1105_GFXDEC_H_
#define _UAPI_CT1105_GFXDEC_H_

#ifdef __KERNEL__
#include <linux/ioctl.h>
#include <linux/types.h>
#else
#include <stdint.h>
#include <sys/ioctl.h>
typedef uint8_t  __u8;
typedef uint16_t __u16;
typedef uint32_t __u32;
typedef uint64_t __u64;
typedef int32_t  __s32;
#endif

#define CT1105_GFXDEC_IOC_MAGIC		'G'
#define CT1105_GFXDEC_ABI_VERSION	0x00010001U

/* Maximum dimensions supported by Hi3798CV200 JPGD and PNGD silicon */
#define CT1105_JPGD_MIN_DIM		1U
#define CT1105_JPGD_MAX_DIM		8096U
#define CT1105_JPGD_MAX_STREAM_BYTES	(16U * 1024U * 1024U)
#define CT1105_JPGD_MAX_OUTPUT_BYTES	(36U * 1024U * 1024U)

#define CT1105_PNGD_MIN_DIM		1U
#define CT1105_PNGD_MAX_DIM		4095U
#define CT1105_PNGD_MAX_STREAM_BYTES	(16U * 1024U * 1024U)
#define CT1105_PNGD_MAX_OUTPUT_BYTES	(36U * 1024U * 1024U)

/* JPGD input JPEG chroma subsampling format (matches JPGD_REG_PICTYPE) */
enum ct1105_jpgd_src_fmt {
	CT1105_JPGD_SRC_YUV400    = 0,
	CT1105_JPGD_SRC_YUV420    = 3,
	CT1105_JPGD_SRC_YUV422_21 = 4, /* 2x1 horizontal 4:2:2 */
	CT1105_JPGD_SRC_YUV422_12 = 5, /* 1x2 vertical 4:2:2 */
	CT1105_JPGD_SRC_YUV444    = 6,
};

/* JPGD output pixel format */
enum ct1105_jpgd_out_fmt {
	CT1105_JPGD_OUT_RGBA8888  = 1, /* [R, G, B, A] in memory (Android ARGB_8888) */
	CT1105_JPGD_OUT_BGRA8888  = 2, /* [B, G, R, A] in memory */
	CT1105_JPGD_OUT_RGB565    = 3, /* 16-bit RGB565 little-endian */
	CT1105_JPGD_OUT_RGB888    = 4, /* [R, G, B] 24-bit */
	CT1105_JPGD_OUT_BGR888    = 5, /* [B, G, R] 24-bit */
	CT1105_JPGD_OUT_NV21      = 6, /* Y plane + interleaved V,U (YUV420SP, scale 0..2) */
	CT1105_JPGD_OUT_GRAY8     = 7, /* 8-bit luma Y plane (YUV400, scale 0..3) */
};

/* PNGD source color_type (matches PNG IHDR color_type) */
enum ct1105_pngd_color_fmt {
	CT1105_PNGD_COLOR_GRAY       = 0,
	CT1105_PNGD_COLOR_RGB        = 2,
	CT1105_PNGD_COLOR_CLUT       = 3,
	CT1105_PNGD_COLOR_GRAY_ALPHA = 4,
	CT1105_PNGD_COLOR_RGBA       = 6,
};

/* PNGD hardware transform bitmask (maps directly to PNG_TRANSFORM_U) */
#define CT1105_PNGD_TF_PIXEL_ORDER	(1U << 0)  /* 1/2/4bpp packswap */
#define CT1105_PNGD_TF_GRAY124_TO_8	(1U << 1)  /* expand 1/2/4-bit gray to 8-bit */
#define CT1105_PNGD_TF_GRAY_TO_RGB	(1U << 2)  /* expand gray to 3-channel RGB */
#define CT1105_PNGD_TF_ADD_ALPHA	(1U << 3)  /* add filler alpha or tRNS key */
#define CT1105_PNGD_TF_STRIP_ALPHA	(1U << 4)  /* strip alpha channel */
#define CT1105_PNGD_TF_SWAP_RB		(1U << 5)  /* swap R and B (RGB -> BGR) */
#define CT1105_PNGD_TF_SWAP_ALPHA	(1U << 6)  /* RGBA -> ARGB */
#define CT1105_PNGD_TF_STRIP_16_TO_8	(1U << 8)  /* strip 16bpc -> 8bpc */
#define CT1105_PNGD_TF_8_TO_4		(1U << 9)  /* pack 32bpp -> 16bpp (RGB565/etc) */
#define CT1105_PNGD_TF_124_ACCURATE	(1U << 16) /* replicate low bits on 1/2/4->8 */
#define CT1105_PNGD_TF_16_ROUND		(1U << 17) /* 0 = drop low byte (libpng strip_16) */
#define CT1105_PNGD_TF_TRNS_EN		(1U << 18) /* enable tRNS color key transparency */
#define CT1105_PNGD_TF_PREMULTI_ALPHA	(1U << 22) /* premultiply RGB by alpha */

struct ct1105_gfxdec_caps {
	__u32 abi_version;
	__u32 engine_mask;	/* bit 0 = JPGD, bit 1 = PNGD, bit 31 = hw_present */
	__u32 jpgd_max_width;
	__u32 jpgd_max_height;
	__u32 pngd_max_width;
	__u32 pngd_max_height;
	__u32 max_stream_bytes;
	__u32 max_output_bytes;
};

struct ct1105_gfxdec_stats {
	__u64 jpgd_calls;
	__u64 jpgd_ok;
	__u64 jpgd_err;
	__u64 jpgd_irqs;
	__u64 jpgd_hw_ns;
	__u64 pngd_calls;
	__u64 pngd_ok;
	__u64 pngd_err;
	__u64 pngd_irqs;
	__u64 pngd_hw_ns;
	__u64 jpgd_cma_bytes;
	__u64 pngd_cma_bytes;
};

/*
 * Stateless single-frame baseline JPEG hardware decode request.
 * Fixed 32/64-bit layout (1168 bytes).
 */
struct ct1105_jpgd_req {
	__u64 stream_ptr;	/* entropy-coded scan bytes right after SOS header */
	__u64 dst_y_ptr;	/* XRGB / GRAY8 / NV21 luma output pointer */
	__u64 dst_uv_ptr;	/* NV21 chroma output pointer (only when out_fmt == NV21) */
	__u32 stream_len;
	__u32 width;		/* full JPEG SOF0 width (1..8096) */
	__u32 height;		/* full JPEG SOF0 height (1..8096) */
	__u32 src_fmt;		/* enum ct1105_jpgd_src_fmt */
	__u32 out_fmt;		/* enum ct1105_jpgd_out_fmt */
	__u32 scale_shift;	/* 0 = 1:1, 1 = 1/2, 2 = 1/4, 3 = 1/8 */
	__u32 restart_interval;	/* DRI restart interval (0 if none) */
	__u32 sampling_factors;	/* (y_fac << 16) | (u_fac << 8) | v_fac, fac=(h<<4)|v */
	__u32 crop_x;		/* XRGB 1:1 crop start X (0 for full width) */
	__u32 crop_y;		/* XRGB 1:1 crop start Y (0 for full height) */
	__u32 crop_w;		/* XRGB 1:1 crop width (0 -> full scaled width) */
	__u32 crop_h;		/* XRGB 1:1 crop height (0 -> full scaled height) */
	__u32 dst_y_stride;	/* destination row stride in bytes */
	__u32 dst_uv_stride;	/* NV21 UV row stride in bytes (0 unless NV21) */
	__u8  alpha;		/* constant alpha byte for RGBA/BGRA (typically 0xff) */
	__u8  reserved0[3];
	__u32 out_hw_us;	/* hardware decode elapsed microseconds */
	__u32 out_int_status;	/* raw JPGD_REG_INT status */
	__u32 reserved1;
	/* Pre-packed hardware tables (validated by kernel before MMIO write): */
	__u32 quant_tab[64];	/* natural 8x8 order: QY | (QCb << 8) | (QCr << 16) */
	__u32 huff_dc_tab[12];	/* JPGD_REG_HDCTABLE (48 bytes) */
	__u32 huff_ac_min[8];	/* JPGD_REG_HACMINTABLE (32 bytes) */
	__u32 huff_ac_base[8];	/* JPGD_REG_HACBASETABLE (32 bytes) */
	__u32 huff_ac_sym[176];	/* JPGD_REG_HACSYMTABLE (0x2c0 = 704 bytes) */
};

/*
 * Stateless single-frame non-interlaced PNG hardware decode request.
 * stream_ptr points to the concatenated raw IDAT chunks:
 *   [4-byte BE len]["IDAT"][zlib data][4-byte BE CRC32] ...
 * Fixed 32/64-bit layout (64 bytes).
 */
struct ct1105_pngd_req {
	__u64 stream_ptr;
	__u64 dst_ptr;
	__u32 stream_len;
	__u32 width;		/* 1..4095 */
	__u32 height;		/* 1..4095 */
	__u8  bit_depth;	/* 1, 2, 4, 8, or 16 */
	__u8  color_fmt;	/* enum ct1105_pngd_color_fmt (0, 2, 3, 4, 6) */
	__u16 filler;		/* alpha filler value (e.g. 0xff or 0xffff) */
	__u16 trns_r;		/* tRNS red key */
	__u16 trns_g;		/* tRNS green key */
	__u16 trns_b;		/* tRNS blue or gray key */
	__u16 reserved0;
	__u32 transform;	/* CT1105_PNGD_TF_* bitmask */
	__u32 out_row_bytes;	/* exact bytes per decoded scanline to copy out */
	__u32 dst_stride;	/* destination row stride in bytes (>= out_row_bytes) */
	__u32 out_hw_us;	/* hardware decode elapsed microseconds */
	__u32 out_int_status;	/* raw PNG_INT_U status */
	__u32 reserved1;
};

#define CT1105_GFXDEC_IOC_GET_CAPS	_IOR(CT1105_GFXDEC_IOC_MAGIC, 0x01, struct ct1105_gfxdec_caps)
#define CT1105_GFXDEC_IOC_GET_STATS	_IOR(CT1105_GFXDEC_IOC_MAGIC, 0x02, struct ct1105_gfxdec_stats)
#define CT1105_JPGD_IOC_DECODE		_IOWR(CT1105_GFXDEC_IOC_MAGIC, 0x10, struct ct1105_jpgd_req)
#define CT1105_PNGD_IOC_DECODE		_IOWR(CT1105_GFXDEC_IOC_MAGIC, 0x20, struct ct1105_pngd_req)

#endif /* _UAPI_CT1105_GFXDEC_H_ */
