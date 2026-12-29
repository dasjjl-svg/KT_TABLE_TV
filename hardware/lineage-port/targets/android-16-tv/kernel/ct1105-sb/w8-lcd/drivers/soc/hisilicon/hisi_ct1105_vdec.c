// SPDX-License-Identifier: GPL-2.0
/*
 * Native HiSilicon Hi3798CV200 Stateless Hardware Video Decoder (HiVDHV400R003)
 * Kernel Foundation Driver for Kaonmedia CT1105-SB (ACK 6.12)
 *
 * Verified against stock mmcblk0p18.analysis.elf (VFMW v5.0 / HiVDHV400R003):
 *   - MMIO: 0xf8c30000..0xf8c3ffff (MFDE +0x0000, SCD +0xc000, SMMU +0xf000)
 *   - IRQ:  GIC SPI 95 (Linux NS VDH frame-completion interrupt)
 *   - CRG:  PERI_CRG30 (0xf8a22078) clock/reset + PERI_CRG93 (0xf8a22174) rst_ok
 *   - Mode: Non-Secure EL1 direct access (is_tvp=0, sec_mode_en=0), zero DSP
 *           firmware required for H.264 / HEVC / VP9 / VP8 frame decoding, SMMU
 *           global bypass (SMMU_SCR=1) over < 1 GiB contiguous CMA DMA-BUFs.
 *   - Tile: Hardware outputs uncompressed 64x16 swizzled NV21_TILE when
 *           BASIC_CFG1[30] compress_en=0; includes exact Hi3798CV200 row-swizzle
 *           detiler + UV byte-swap to linear DRM_FORMAT_NV12.
 *
 * Idle safety:
 *   - probe() performs zero unclocked VDH MMIO accesses and allocates 0 bytes
 *     of CMA; PERI_CRG30 clock enable and CMA context allocation occur only
 *     while /dev/ct1105-vdec has an active initialized context.
 */

#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/dma-buf.h>
#include <linux/dma-mapping.h>
#include <linux/fs.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/ioctl.h>
#include <linux/iosys-map.h>
#include <linux/kernel.h>
#include <linux/miscdevice.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/of_reserved_mem.h>
#include <linux/platform_device.h>
#include <linux/scatterlist.h>
#include <linux/slab.h>
#include <linux/types.h>
#include <linux/uaccess.h>

#define DRIVER_NAME			"hisi-ct1105-vdec"
#define VDEC_DEV_NAME			"ct1105-vdec"
#define VDEC_HW_VERSION			0x04000003U /* HiVDHV400R003 */
#define VDEC_MAX_CMA_PHYS		0x40000000ULL /* < 1 GiB NS bypass */
#define VDEC_TIMEOUT_MS			500U

/* Hi3798CV200 PERI_CRG registers (phys 0xf8a22000) */
#define PERI_CRG_PHYS_BASE		0xf8a22000UL
#define PERI_CRG_MAP_SIZE		0x00001000UL
#define PERI_CRG30			0x0078U
#define CRG30_VDH_CKEN			BIT(0)
#define CRG30_VDHDSP_CKEN		BIT(1)
#define CRG30_VDH_ALL_SRST_REQ		BIT(4)
#define CRG30_VDH_SCD_SRST_REQ		BIT(5)
#define CRG30_VDH_MFD_SRST_REQ		BIT(6)
#define CRG30_VDH_CLK_SEL_MASK		GENMASK(9, 8)
#define CRG30_VDH_CLK_SEL_SAFE		(0x2U << 8)
#define CRG30_VDH_SKIP_MASK		GENMASK(17, 12)
#define CRG30_OPEN_CLEAR_MASK		0x0003f350U
#define PERI_CRG93			0x0174U
#define CRG93_VDH_ALL_RST_OK		BIT(0)

/* MFDE / VDH0 registers (offset from 0xf8c30000) */
#define VDH_START			0x0000U
#define VDH_BASIC_CFG0			0x0008U
#define BASIC_CFG0_MBAMT_MASK		GENMASK(19, 0)
#define BASIC_CFG0_MEM_CLK_GATE		BIT(20)
#define BASIC_CFG0_ERR_DETECT_MASK	GENMASK(25, 22)
#define BASIC_CFG0_LOAD_QMATRIX		BIT(30)
#define BASIC_CFG0_SEC_MODE_EN		BIT(31)

#define VDH_BASIC_CFG1			0x000cU
#define BASIC_CFG1_STD_MASK		GENMASK(3, 0)
#define BASIC_CFG1_FST_SLC_GRP		BIT(14)
#define BASIC_CFG1_MV_OUTPUT_EN		BIT(15)
#define BASIC_CFG1_MAX_SLCGRP_SHIFT	16
#define BASIC_CFG1_DBLK_1D_EN		BIT(29)
#define BASIC_CFG1_COMPRESS_EN		BIT(30)
#define BASIC_CFG1_PPFD_EN		BIT(31)

#define VDH_AVM_ADDR			0x0010U
#define VDH_VAM_ADDR			0x0014U
#define VDH_STREAM_BASE_ADDR		0x0018U
#define VDH_STATE			0x001cU
#define VDH_STATE_SLICE_CNT_MASK	GENMASK(16, 0)
#define VDH_STATE_DEC_OVER		BIT(17)
#define VDH_STATE_DEC_ERR		BIT(18)
#define VDH_INT_STATE			0x0020U
#define VDH_INT_MASK			0x0024U
#define VDH_SED_TO			0x003cU
#define VDH_ITRANS_TO			0x0040U
#define VDH_PMV_TO			0x0044U
#define VDH_PRC_TO			0x0048U
#define VDH_RCN_TO			0x004cU
#define VDH_DBLK_TO			0x0050U
#define VDH_PPFD_TO			0x0054U
#define VDH_DEFAULT_TIMEOUT_VAL		0x00300c03U

#define VDH_YSTADDR_1D			0x0060U
#define VDH_YSTRIDE_1D			0x0064U
#define VDH_UVOFFSET_1D			0x0068U
#define VDH_HEAD_INF_OFFSET		0x006cU
#define VDH_YSTRIDE_2BIT		0x0074U
#define VDH_YOFFSET_2BIT		0x0078U
#define VDH_UVOFFSET_2BIT		0x007cU
#define VDH_PPFD_BUF_ADDR		0x0080U
#define VDH_PPFD_BUF_LEN		0x0084U
#define VDH_REF_PIC_TYPE		0x0094U
#define VDH_FF_APT_EN			0x0098U
#define VDH_AXI_CFG			0x009cU
#define VDH_AXI_DEFAULT_VAL		0xaaaaaaaaU

/* SCD global wrapper registers (offset +0xc000) */
#define SCD_REG_AVS_FLAG		0xc000U
#define SCD_REG_VDH_SELRST		0xc008U
#define SCD_REG_EMAR_ID			0xc004U
#define SCD_EMAR_ID_INIT_VAL		0x0001a1f7U
#define SCD_REG_VDH_CK_GT		0xc00cU

/* VDH SMMU sub-block registers (offset +0xf000) */
#define VDH_SMMU_SCR			0xf000U
#define SMMU_SCR_GLB_BYPASS		BIT(0)
#define VDH_SMMU_INTMASK_NS		0xf020U
#define VDH_SMMU_INTCLR_NS		0xf02cU

/* Hardware video standard codes in BASIC_CFG1[3:0] */
#define CT1105_VDEC_STD_H264		0x0U
#define CT1105_VDEC_STD_MPEG4		0x2U
#define CT1105_VDEC_STD_MPEG2		0x3U
#define CT1105_VDEC_STD_VP8		0xcU
#define CT1105_VDEC_STD_HEVC		0xdU
#define CT1105_VDEC_STD_VP9		0xeU

/* Scratch HALMem layout (4 MiB per context, 256-byte aligned regions) */
#define VDEC_MSG_SLOT_BYTES		1280U /* 320 words max (HEVC Pic/Slice) */
#define VDEC_VP9_TILE_BYTES		256U /* packed hardware chain, ABI remains 320 words */
#define VDEC_MAX_SLICE_SLOTS		136U
#define VDEC_TOTAL_MSG_SLOTS		(5U + VDEC_MAX_SLICE_SLOTS)

#define HALMEM_OFF_UPMSG		0x000000U /* 4 KiB: VAM_ADDR */
#define HALMEM_OFF_PICMSG		0x001000U /* 4 KiB: AVM_ADDR */
#define HALMEM_OFF_SLICEMSG		0x002000U /* 136 * 1280 = 174,080 B */
#define HALMEM_OFF_H264_MN		0x02d000U /* 4 KiB CABAC table */
#define HALMEM_OFF_HEVC_MN		0x02e000U /* 4 KiB CABAC table */
#define HALMEM_OFF_HEVC_TILE		0x02f000U /* 4 KiB tile segment info */
#define HALMEM_OFF_VP9_PROB_TAB		0x030000U /* 8 KiB VP9 prob burst */
#define HALMEM_OFF_VP9_PROB_CNT		0x032000U /* 16 KiB VP9 prob counts */
#define HALMEM_OFF_PPFD			0x036000U /* 64 KiB PPFD */
#define HALMEM_OFF_VPSS_INFO		0x046000U /* 16 KiB VPSS sideband */
#define HALMEM_OFF_SED_TOP		0x050000U /* 256 KiB neighbor top */
#define HALMEM_OFF_PMV_TOP		0x090000U /* 256 KiB neighbor top */
#define HALMEM_OFF_PMV_LEFT		0x0d0000U /* 64 KiB neighbor left */
#define HALMEM_OFF_RCN_TOP		0x0e0000U /* 256 KiB recon top */
#define HALMEM_OFF_DBLK_TOP		0x120000U /* 256 KiB deblock top */
#define HALMEM_OFF_DBLK_LEFT		0x160000U /* 64 KiB deblock left */
#define HALMEM_OFF_SAO_TOP		0x170000U /* 256 KiB SAO top */
#define HALMEM_OFF_SAO_LEFT		0x1b0000U /* 64 KiB SAO left */
#define HALMEM_OFF_SEG_ID		0x1c0000U /* 256 KiB VP9 seg id */
#define HALMEM_TOTAL_BYTES		0x200000U /* 2 MiB contiguous CMA */

/* Userspace ioctl ABI */
#define CT1105_VDEC_IOC_MAGIC		'V'

#define CT1105_VDEC_AUX_H264_MN		1U
#define CT1105_VDEC_AUX_HEVC_MN		2U
#define CT1105_VDEC_AUX_HEVC_TILE	3U
#define CT1105_VDEC_AUX_VP9_PROB_TAB	4U
#define CT1105_VDEC_AUX_VP9_PROB_CNT	5U
#define CT1105_VDEC_AUX_UPMSG		6U

#define CT1105_VDEC_FEATURE_VP8_LIVE 8U
#define CT1105_VDEC_FEATURE_MULTIRES 16U
#define CT1105_VDEC_FEATURE_C03_STREAMS 32U
#define CT1105_VDEC_VP8_MAX_PACKET  (2U * 1024U * 1024U)
#define CT1105_VDEC_VP8_FRAME_BYTES (4U * 1024U * 1024U)
struct ct1105_vdec_vp8_req {
    __u64 packet_ptr; /* compressed VP8 frame, no leading 16-byte guard here */
    __u32 bytes;
    __s32 dst_fd;
    __s32 ref_fds[3]; /* LAST, GOLDEN, ALT. All -1 for a key frame. */
    __u32 pic[25];    /* one control partition. Bit offsets include guard. */
    __u32 tokens[2];  /* one token partition. Trim both partition endpoints. */
    __u8 probs[2752];
    __u32 out_vdh_state;
    __u32 out_decoded_slices;
    __u32 up[4];
};
#define CT1105_VDEC_IOC_SUBMIT_VP8 _IOWR('V', 0x08, struct ct1105_vdec_vp8_req)
struct ct1105_vdec_vp8_v2_req {
	__u64 packet_ptr;
	__u32 bytes;
	__s32 dst_fd;
	__s32 ref_fds[3];
	__u32 pic[25];
	__u32 tokens[32]; /* up to 8 token partitions * 4 words stride (pic[64..95]) */
	__u8 probs[2752];
	__u32 out_vdh_state;
	__u32 out_decoded_slices;
	__u32 up[4];
};
#define CT1105_VDEC_IOC_SUBMIT_VP8_V2 _IOWR('V', 0x09, struct ct1105_vdec_vp8_v2_req)

struct ct1105_vdec_caps {
	__u32 hw_version;
	__u32 supported_stds_mask;
	__u32 tile_width_align;
	__u32 tile_height_align;
	__u32 halmem_bytes;
	__u32 max_slices;
};

struct ct1105_vdec_aux_io {
	__u32 aux_id;
	__u32 byte_len;
	__u64 user_ptr;
};

struct ct1105_vdec_detile_req {
	__s32 src_tile_fd;
	__s32 dst_nv12_fd;
	__u32 width;
	__u32 height;
	__u32 src_y_offset;
	__u32 src_uv_offset;
	__u32 src_tile_stride;
	__u32 dst_y_offset;
	__u32 dst_uv_offset;
	__u32 dst_stride;
};

struct ct1105_vdec_frame_req {
	__u32 video_standard;	/* CT1105_VDEC_STD_{H264,HEVC,VP9} */
	__u32 width;
	__u32 height;
	__u32 mb_or_ctb_minus1;
	__u32 load_qmatrix;
	__u32 max_slcgrp_num;
	__u32 ref_pic_type;
	__u32 ff_apt_en;
	__s32 stream_fd;
	__u32 stream_offset;
	__s32 dst_fd;
	__u32 dst_y_offset;
	__s32 curr_pmv_fd;
	__u32 curr_pmv_offset;
	__s32 col_pmv_fd;
	__u32 col_pmv_offset;
	__s32 ref_fds[16];
	__u32 ref_y_offsets[16];
	__u32 num_slices;
	__u32 pic_msg_words[320];
	__u64 slice_msgs_ptr;	/* array of num_slices * 320 __u32 words */
	/* Output fields populated on completion */
	__u32 out_vdh_state;
	__u32 out_decoded_slices;
};

#define CT1105_VDEC_IOC_GET_CAPS	_IOR(CT1105_VDEC_IOC_MAGIC, 0x01, struct ct1105_vdec_caps)
#define CT1105_VDEC_IOC_ALLOC_CTX	_IO(CT1105_VDEC_IOC_MAGIC, 0x02)
#define CT1105_VDEC_IOC_WRITE_AUX	_IOW(CT1105_VDEC_IOC_MAGIC, 0x03, struct ct1105_vdec_aux_io)
#define CT1105_VDEC_IOC_READ_AUX	_IOWR(CT1105_VDEC_IOC_MAGIC, 0x04, struct ct1105_vdec_aux_io)
#define CT1105_VDEC_IOC_DETILE_NV21	_IOW(CT1105_VDEC_IOC_MAGIC, 0x05, struct ct1105_vdec_detile_req)
/* Separate ioctl keeps the existing 24-byte GET_CAPS ABI intact. */
#define CT1105_VDEC_FEATURE_HEVC_CONTINUOUS 1U
#define CT1105_VDEC_FEATURE_AVC_CONTINUOUS 2U
#define CT1105_VDEC_FEATURE_VP9_PROFILE0 4U
#define CT1105_VDEC_IOC_GET_FEATURES _IOR(CT1105_VDEC_IOC_MAGIC, 0x07, __u32)
#define CT1105_VDEC_IOC_SUBMIT_FRAME	_IOWR(CT1105_VDEC_IOC_MAGIC, 0x06, struct ct1105_vdec_frame_req)

/*
 * Exact Hi3798CV200 64x16 tile row-swizzle tables from stock
 * HiSTBLinuxV100R005C00SPC041B020 omxvdec_v2.0/row_map_table.h.
 */
static const u8 ct1105_row_map_y[2][4][16] = {
	{
		{  0,  8,  1,  9,  2, 10,  3, 11,  4, 12,  5, 13,  6, 14,  7, 15 },
		{ 12,  0, 13,  1, 14,  2, 15,  3,  8,  4,  9,  5, 10,  6, 11,  7 },
		{  4, 12,  5, 13,  6, 14,  7, 15,  0,  8,  1,  9,  2, 10,  3, 11 },
		{  8,  4,  9,  5, 10,  6, 11,  7, 12,  0, 13,  1, 14,  2, 15,  3 },
	},
	{
		{  8,  0,  9,  1, 10,  2, 11,  3, 12,  4, 13,  5, 14,  6, 15,  7 },
		{  0, 12,  1, 13,  2, 14,  3, 15,  4,  8,  5,  9,  6, 10,  7, 11 },
		{ 12,  4, 13,  5, 14,  6, 15,  7,  8,  0,  9,  1, 10,  2, 11,  3 },
		{  4,  8,  5,  9,  6, 10,  7, 11,  0, 12,  1, 13,  2, 14,  3, 15 },
	},
};

static const u8 ct1105_row_map_uv[2][4][8] = {
	{
		{ 0, 4, 1, 5, 2, 6, 3, 7 },
		{ 4, 0, 5, 1, 6, 2, 7, 3 },
		{ 4, 0, 5, 1, 6, 2, 7, 3 },
		{ 0, 4, 1, 5, 2, 6, 3, 7 },
	},
	{
		{ 4, 0, 5, 1, 6, 2, 7, 3 },
		{ 0, 4, 1, 5, 2, 6, 3, 7 },
		{ 0, 4, 1, 5, 2, 6, 3, 7 },
		{ 4, 0, 5, 1, 6, 2, 7, 3 },
	},
};

#define VP8_GUARD 4096U
#define VP8_INLINE (HALMEM_OFF_SAO_LEFT - HALMEM_OFF_SAO_TOP)
#define VP8_LARGE (CT1105_VDEC_VP8_MAX_PACKET + VP8_GUARD)

struct ct1105_pinned_dmabuf {
	struct dma_buf *dmabuf;
	struct dma_buf_attachment *attach;
	struct sg_table *sgt;
	dma_addr_t phys;
	size_t size;
	bool borrowed;
};

/* One hardware slot: 12 owned cache entries + 16 references + 4 frame pins.
 * A VP8 job instead uses at most four pins. No allocation on timeout.
 */
struct ct1105_vdec_stall {
	struct ct1105_pinned_dmabuf pins[32];
	enum dma_data_direction dir[32];
	unsigned int count;
	void *halmem, *large;
	dma_addr_t halphys, large_phys;
};

struct ct1105_vdec_dev {
	struct device *dev;
	void __iomem *base;
	void __iomem *crg;
	int irq;
	struct mutex hw_lock;
	struct completion irq_done;
	u32 last_int_state;
	u32 last_vdh_state;
	unsigned int active_contexts;
	bool needs_reset;
	struct ct1105_vdec_stall stall;
	struct miscdevice misc;
};

struct ct1105_vdec_ctx {
	struct ct1105_vdec_dev *vdec;
	struct mutex ctx_lock;
	void *halmem_virt;
	dma_addr_t halmem_phys;
	bool hw_acquired;
	bool non_vp8, vp8_active, vp8_valid;
	u32 vp8_w, vp8_h;
	void *vp8_large;
	dma_addr_t vp8_phys;

	/* Fixed-size fixture pool only. Keep ownership until release. No
	 * userspace-supplied physical addresses or DMA-BUF fd keys. */
	struct ct1105_pinned_dmabuf surfaces[12];
	unsigned int surface_count;
};

/*
 * Detile uncompressed Hi3798CV200 64x16 NV21_TILE into standard linear NV12
 * (swapping interleaved V,U pairs to U,V in registers).
 */
static int ct1105_vdec_detile_nv21_to_nv12(const u8 *src_y, const u8 *src_uv,
					   u32 tile_stride,
					   u8 *dst_y, u8 *dst_uv,
					   u32 dst_stride,
					   u32 width, u32 height)
{
	u32 strip_stride, chroma_h, y, x, k;

	if (!width || !height || (width & 1U) || (height & 1U))
		return -EINVAL;
	if (tile_stride < ALIGN(width, 256U) || dst_stride < width)
		return -EINVAL;

	strip_stride = tile_stride * 16U;
	for (y = 0; y < height; y++) {
		u32 tile_y = (y / 16U) & 1U;
		u32 src_idx = y & 15U;
		const u8 *strip = src_y + (size_t)strip_stride * (y / 16U);
		u8 *out_row = dst_y + (size_t)dst_stride * y;

		for (x = 0; x < width; x += 64U) {
			u32 tile_x = (x / 64U) & 3U;
			u32 mapped = ct1105_row_map_y[tile_y][tile_x][src_idx];
			const u8 *tile_row = strip + (size_t)(x / 64U) * 1024U +
					     (size_t)mapped * 64U;
			u32 copy_len = min(64U, width - x);

			memcpy(out_row + x, tile_row, copy_len);
		}
	}

	chroma_h = height / 2U;
	for (y = 0; y < chroma_h; y++) {
		u32 tile_y = (y / 8U) & 1U;
		u32 src_idx = y & 7U;
		const u8 *strip = src_uv + (size_t)(strip_stride / 2U) * (y / 8U);
		u8 *out_row = dst_uv + (size_t)dst_stride * y;

		for (x = 0; x < width; x += 64U) {
			u32 tile_x = (x / 64U) & 3U;
			u32 mapped = ct1105_row_map_uv[tile_y][tile_x][src_idx];
			const u8 *tile_row = strip + (size_t)(x / 64U) * 512U +
					     (size_t)mapped * 64U;
			u32 copy_len = min(64U, width - x);

			if (copy_len == 64U && IS_ALIGNED((uintptr_t)(out_row + x), 8)) {
				const u64 *s64 = (const u64 *)tile_row;
				u64 *d64 = (u64 *)(out_row + x);

				for (k = 0; k < 8U; k++) {
					u64 v = s64[k];

					d64[k] = ((v & 0x00ff00ff00ff00ffULL) << 8) |
						 ((v >> 8) & 0x00ff00ff00ff00ffULL);
				}
			} else {
				for (k = 0; k + 1U < copy_len; k += 2U) {
					out_row[x + k] = tile_row[k + 1U];
					out_row[x + k + 1U] = tile_row[k];
				}
			}
		}
	}

	return 0;
}

/*
 * Exact stock VDMHAL_V400R003_GlbResetX(0) glitchless bus-idle handshake:
 *   1. Switch vdh_clk_sel to safe low-speed clock (0x2)
 *   2. Assert vdh_all_srst_req (BIT(4))
 *   3. Poll PERI_CRG93 vdh_all_rst_ok (BIT(0)) up to 1000 * 30 us
 *   4. Deassert vdh_all_srst_req and restore high-speed vdh_clk_sel (0x0)
 */
static int ct1105_vdec_glb_reset_locked(struct ct1105_vdec_dev *vdec)
{
	u32 crg30 = readl(vdec->crg + PERI_CRG30);
	unsigned int i;

	if (!(crg30 & CRG30_VDH_CKEN))
		return -EIO;

	crg30 = (crg30 & ~CRG30_VDH_CLK_SEL_MASK) | CRG30_VDH_CLK_SEL_SAFE;
	writel(crg30, vdec->crg + PERI_CRG30);

	crg30 |= CRG30_VDH_ALL_SRST_REQ;
	writel(crg30, vdec->crg + PERI_CRG30);

	for (i = 0; i < 1000U; i++) {
		if (readl(vdec->crg + PERI_CRG93) & CRG93_VDH_ALL_RST_OK)
			break;
		udelay(30);
	}

	/* The caller gates the engine on failure. Keep reset asserted and
	 * do not program the decoder until the controller acknowledges. */
	if (i == 1000U)
		return -ETIMEDOUT;

	crg30 &= ~CRG30_VDH_ALL_SRST_REQ;
	writel(crg30, vdec->crg + PERI_CRG30);

	crg30 &= ~CRG30_VDH_CLK_SEL_MASK;
	writel(crg30, vdec->crg + PERI_CRG30);

	/* Mask interrupts and enforce Non-Secure physical CMA bypass */
	writel(0xffffffffU, vdec->base + VDH_INT_MASK);
	writel(0xffffffffU, vdec->base + VDH_INT_STATE);
	writel(SMMU_SCR_GLB_BYPASS, vdec->base + VDH_SMMU_SCR);
	writel(0xffffffffU, vdec->base + VDH_SMMU_INTMASK_NS);
	writel(0xffffffffU, vdec->base + VDH_SMMU_INTCLR_NS);
	writel(SCD_EMAR_ID_INIT_VAL, vdec->base + SCD_REG_EMAR_ID);

	return 0;
}

/*
 * The decoder has a single command slot, shared across all contexts.
 * hw_lock serializes this state. The dedicated IRQ is disabled and drained
 * except while awaiting a submitted frame. Never issue VDH accesses off-clock.
 */
static void ct1105_vdec_unpin_dmabuf(struct ct1105_pinned_dmabuf *pin,
				     enum dma_data_direction dir);

static void ct1105_vdec_hold_pin(struct ct1105_vdec_stall *stall,
				struct ct1105_pinned_dmabuf *pin,
				enum dma_data_direction dir)
{
	if (!pin->dmabuf || pin->borrowed)
		return;
	stall->dir[stall->count] = dir;
	stall->pins[stall->count++] = *pin;
	memset(pin, 0, sizeof(*pin));
}

static void ct1105_vdec_hold_ctx(struct ct1105_vdec_ctx *ctx)
{
	struct ct1105_vdec_stall *stall = &ctx->vdec->stall;

	/* Borrowed mappings are owned by the context's surface cache. */
	while (ctx->surface_count)
		ct1105_vdec_hold_pin(stall, &ctx->surfaces[--ctx->surface_count],
				     DMA_BIDIRECTIONAL);
	stall->halmem = ctx->halmem_virt;
	stall->halphys = ctx->halmem_phys;
	stall->large = ctx->vp8_large;
	stall->large_phys = ctx->vp8_phys;
	/* Retain hw_acquired for release() but require a new decoder context. */
	ctx->halmem_virt = NULL;
	ctx->vp8_large = NULL;
	ctx->vp8_valid = false;
}

static void ct1105_vdec_reclaim_locked(struct ct1105_vdec_dev *vdec)
{
	struct ct1105_vdec_stall *stall = &vdec->stall;

	if (!stall->halmem)
		return;
	while (stall->count) {
		unsigned int i = --stall->count;

		ct1105_vdec_unpin_dmabuf(&stall->pins[i], stall->dir[i]);
	}
	if (stall->large)
		dma_free_coherent(vdec->dev, VP8_LARGE, stall->large, stall->large_phys);
	dma_free_coherent(vdec->dev, HALMEM_TOTAL_BYTES, stall->halmem, stall->halphys);
	memset(stall, 0, sizeof(*stall));
}

static void ct1105_vdec_gate_locked(struct ct1105_vdec_dev *vdec)
{
	u32 crg30 = readl(vdec->crg + PERI_CRG30);
	u32 resets = CRG30_VDH_ALL_SRST_REQ | CRG30_VDH_SCD_SRST_REQ |
		     CRG30_VDH_MFD_SRST_REQ;
	u32 clocks = CRG30_VDH_CKEN | CRG30_VDHDSP_CKEN;

	vdec->needs_reset = true;
	writel((crg30 & ~clocks) | resets, vdec->crg + PERI_CRG30);
	udelay(30);
	if ((readl(vdec->crg + PERI_CRG30) & (clocks | resets)) != resets)
		dev_err_ratelimited(vdec->dev, "VDH clock gate unconfirmed\n");
}

static int ct1105_vdec_start_locked(struct ct1105_vdec_dev *vdec)
{
	u32 crg30;
	int ret;

	if (vdec->active_contexts && !vdec->needs_reset)
		return 0;

	crg30 = readl(vdec->crg + PERI_CRG30);
	crg30 = (crg30 & ~CRG30_OPEN_CLEAR_MASK) | CRG30_VDH_CKEN;
	writel(crg30, vdec->crg + PERI_CRG30);
	udelay(30);
	ret = ct1105_vdec_glb_reset_locked(vdec);
	if (ret) {
		ct1105_vdec_gate_locked(vdec);
		dev_err_ratelimited(vdec->dev, "VDH cold reset failed: %d\n", ret);
		return ret;
	}
	/* No new command or DMA release until ALL_RST_OK has been observed. */
	ct1105_vdec_reclaim_locked(vdec);
	vdec->needs_reset = false;
	return 0;
}

static int ct1105_vdec_power_on_locked(struct ct1105_vdec_dev *vdec)
{
	int ret = ct1105_vdec_start_locked(vdec);

	if (!ret)
		vdec->active_contexts++;
	return ret;
}

static void ct1105_vdec_power_off_locked(struct ct1105_vdec_dev *vdec)
{
	int ret;

	if (!vdec->active_contexts || --vdec->active_contexts)
		return;

	/* If the last session leaves a stalled frame, try once to release it.
	 * A persistent fault retains at most one frame until a healthy open. */
	if (vdec->needs_reset) {
		if (!vdec->stall.halmem || ct1105_vdec_start_locked(vdec))
			return;
	} else {
		ret = ct1105_vdec_glb_reset_locked(vdec);
		if (ret)
			dev_warn_ratelimited(vdec->dev, "VDH shutdown reset failed: %d\n", ret);
	}
	ct1105_vdec_gate_locked(vdec);
}

/* Called after disable_irq() has drained any in-flight handler. */
static int ct1105_vdec_timeout_locked(struct ct1105_vdec_ctx *ctx)
{
	struct ct1105_vdec_dev *vdec = ctx->vdec;
	int ret = ct1105_vdec_glb_reset_locked(vdec);

	if (!ret)
		return -ETIMEDOUT;
	dev_err_ratelimited(vdec->dev, "VDH frame timed out, reset failed: %d\n", ret);
	ct1105_vdec_gate_locked(vdec);
	if (!ct1105_vdec_start_locked(vdec))
		return -ETIMEDOUT;
	/* Both reset attempts failed. The caller transfers all transient pins
	 * before dropping hw_lock. No allocation is needed in the error path. */
	ct1105_vdec_hold_ctx(ctx);
	return -EIO;
}

static unsigned long ct1105_vdec_wait_locked(struct ct1105_vdec_dev *vdec)
{
	unsigned long rem;

	enable_irq(vdec->irq);
	rem = wait_for_completion_timeout(&vdec->irq_done,
					  msecs_to_jiffies(VDEC_TIMEOUT_MS));
	/* The handler takes no mutex. Wait for it to finish before resetting,
	 * gating clocks, or reinitializing the completion for another frame. */
	disable_irq(vdec->irq);
	return rem;
}

static irqreturn_t ct1105_vdec_isr(int irq, void *data)
{
	struct ct1105_vdec_dev *vdec = data;
	u32 int_sta = readl_relaxed(vdec->base + VDH_INT_STATE);

	(void)irq;
	if (!int_sta)
		return IRQ_NONE;

	/* Only the unmasked frame-done source can satisfy a wait. */
	if (!(int_sta & BIT(0))) {
		writel(int_sta, vdec->base + VDH_INT_STATE);
		return IRQ_HANDLED;
	}
	vdec->last_int_state = int_sta;
	vdec->last_vdh_state = readl_relaxed(vdec->base + VDH_STATE);
	writel_relaxed(0xffffffffU, vdec->base + VDH_INT_MASK);
	writel_relaxed(int_sta, vdec->base + VDH_INT_STATE);
	complete(&vdec->irq_done);
	return IRQ_HANDLED;
}

/* V400R003 PrepareDec selects per-picture hardware reset for HEVC.
 * With SELRST clear even repeated identical IDRs alternate between two
 * reconstructions despite reporting DEC_OVER. Keep the context powered,
 * preserve reference DMA-BUFs and program this before VDH_START.
 */
static inline void ct1105_vdec_select_picture(struct ct1105_vdec_dev *vdec, u32 std)
{
	bool per_picture = std == CT1105_VDEC_STD_H264 || std == CT1105_VDEC_STD_HEVC || std == CT1105_VDEC_STD_VP9;

	if (per_picture)
		writel(0U, vdec->base + SCD_REG_AVS_FLAG);
	writel(per_picture ? 1U : 0U,
	       vdec->base + SCD_REG_VDH_SELRST);
}

static int ct1105_vdec_pin_dmabuf(struct ct1105_vdec_dev *vdec,
				  struct ct1105_vdec_ctx *cache, int fd,
				  enum dma_data_direction dir,
				  struct ct1105_pinned_dmabuf *out)
{
	struct dma_buf *dmabuf;
	struct dma_buf_attachment *attach;
	struct sg_table *sgt;
	dma_addr_t phys;
	size_t len;
	unsigned int i;
	bool retain = false;
	int ret;

	memset(out, 0, sizeof(*out));
	dmabuf = dma_buf_get(fd);
	if (IS_ERR(dmabuf))
		return PTR_ERR(dmabuf);

	/* Serialised by ctx_lock. The pinned mapping is bidirectional:
	 * a previous destination can become a reference and vice versa.
	 * CPU reads of tiled buffers must be bracketed by DMA_BUF_IOCTL_SYNC.
	 * The bitstream input always takes the original per-command path. */
	if (cache && (dmabuf->size == 3407872U || dmabuf->size == 2097152U)) {
		for (i = 0; i < cache->surface_count; ++i) {
			if (cache->surfaces[i].dmabuf == dmabuf) {
				*out = cache->surfaces[i];
				out->borrowed = true;
				dma_buf_put(dmabuf);
				return 0;
			}
		}
		if (cache->surface_count < ARRAY_SIZE(cache->surfaces)) {
			retain = true;
			dir = DMA_BIDIRECTIONAL;
		}
	}

	attach = dma_buf_attach(dmabuf, vdec->dev);
	if (IS_ERR(attach)) {
		ret = PTR_ERR(attach);
		goto err_put;
	}

	sgt = dma_buf_map_attachment_unlocked(attach, dir);
	if (IS_ERR(sgt)) {
		ret = PTR_ERR(sgt);
		goto err_detach;
	}

	if (sgt->nents != 1 || !sgt->sgl) {
		ret = -EINVAL;
		goto err_unmap;
	}

	phys = sg_dma_address(sgt->sgl);
	len = sg_dma_len(sgt->sgl);
	if (!len || (u64)phys + len > VDEC_MAX_CMA_PHYS) {
		ret = -ERANGE;
		goto err_unmap;
	}

	out->dmabuf = dmabuf;
	out->attach = attach;
	out->sgt = sgt;
	out->phys = phys;
	out->size = len;
	if (retain) {
		cache->surfaces[cache->surface_count++] = *out;
		out->borrowed = true;
	}
	return 0;

err_unmap:
	dma_buf_unmap_attachment_unlocked(attach, sgt, dir);
err_detach:
	dma_buf_detach(dmabuf, attach);
err_put:
	dma_buf_put(dmabuf);
	return ret;
}

static void ct1105_vdec_unpin_dmabuf(struct ct1105_pinned_dmabuf *pin,
				     enum dma_data_direction dir)
{
	if (!pin->dmabuf || pin->borrowed)
		return;
	dma_buf_unmap_attachment_unlocked(pin->attach, pin->sgt, dir);
	dma_buf_detach(pin->dmabuf, pin->attach);
	dma_buf_put(pin->dmabuf);
	memset(pin, 0, sizeof(*pin));
}

static int ct1105_vdec_aux_region(u32 aux_id, u32 *off_out, u32 *max_out, bool *writable)
{
	switch (aux_id) {
	case CT1105_VDEC_AUX_H264_MN:
		*off_out = HALMEM_OFF_H264_MN;
		*max_out = 0x1000U;
		*writable = true;
		return 0;
	case CT1105_VDEC_AUX_HEVC_MN:
		*off_out = HALMEM_OFF_HEVC_MN;
		*max_out = 0x1000U;
		*writable = true;
		return 0;
	case CT1105_VDEC_AUX_HEVC_TILE:
		*off_out = HALMEM_OFF_HEVC_TILE;
		*max_out = 0x1000U;
		*writable = true;
		return 0;
	case CT1105_VDEC_AUX_VP9_PROB_TAB:
		*off_out = HALMEM_OFF_VP9_PROB_TAB;
		*max_out = 0x2000U;
		*writable = true;
		return 0;
	case CT1105_VDEC_AUX_VP9_PROB_CNT:
		*off_out = HALMEM_OFF_VP9_PROB_CNT;
		*max_out = 0x4000U;
		*writable = false;
		return 0;
	case CT1105_VDEC_AUX_UPMSG:
		*off_out = HALMEM_OFF_UPMSG;
		*max_out = 0x1000U;
		*writable = false;
		return 0;
	default:
		return -EINVAL;
	}
}

/*
 * Patch all physical DMA addresses inside PicMsg and SliceMsg/TileMsg chains
 * in kernel space so userspace never supplies raw physical pointers.
 */
static void ct1105_vdec_patch_msgs(const struct ct1105_vdec_ctx *ctx,
				   const struct ct1105_vdec_frame_req *req,
				   u32 dst_phys, u32 curr_pmv_phys, u32 col_pmv_phys,
				   const u32 ref_phys[16],
				   u32 *pic_msg, u32 *slice_msgs)
{
	u32 hal = (u32)ctx->halmem_phys;
	u32 first_slice = hal + HALMEM_OFF_SLICEMSG;
	unsigned int i;

	switch (req->video_standard) {
	case CT1105_VDEC_STD_H264:
		pic_msg[1] = dst_phys & ~0xfU;
		pic_msg[5] = hal + HALMEM_OFF_SED_TOP;
		pic_msg[6] = hal + HALMEM_OFF_PMV_TOP;
		pic_msg[7] = curr_pmv_phys;
		pic_msg[8] = hal + HALMEM_OFF_RCN_TOP;
		pic_msg[9] = first_slice;
		for (i = 0; i < 16U; i++)
			pic_msg[10U + i] = ref_phys[i] & ~0xfU;
		pic_msg[26] = hal + HALMEM_OFF_H264_MN;
		pic_msg[59] = hal + HALMEM_OFF_DBLK_TOP;
		pic_msg[60] = hal + HALMEM_OFF_VPSS_INFO;
		for (i = 0; i < req->num_slices; i++) {
			u32 *slc = slice_msgs + i * 320U;

			if (col_pmv_phys)
				slc[8] = col_pmv_phys;
			slc[63] = (i + 1U < req->num_slices) ?
				  (first_slice + (i + 1U) * VDEC_MSG_SLOT_BYTES) : 0U;
		}
		break;

	case CT1105_VDEC_STD_HEVC:
		pic_msg[4] = hal + HALMEM_OFF_SED_TOP;
		pic_msg[5] = hal + HALMEM_OFF_PMV_TOP;
		pic_msg[6] = curr_pmv_phys;
		pic_msg[7] = hal + HALMEM_OFF_RCN_TOP;
		for (i = 0; i < 16U; i++)
			pic_msg[8U + i] = ref_phys[i] & ~0xfU;
		pic_msg[25] = hal + HALMEM_OFF_HEVC_MN;
		pic_msg[43] = hal + HALMEM_OFF_PMV_LEFT;
		pic_msg[52] = hal + HALMEM_OFF_VPSS_INFO;
		pic_msg[55] = hal + HALMEM_OFF_HEVC_TILE;
		pic_msg[56] = hal + HALMEM_OFF_SAO_LEFT;
		pic_msg[57] = hal + HALMEM_OFF_DBLK_LEFT;
		pic_msg[58] = hal + HALMEM_OFF_SAO_TOP;
		pic_msg[59] = hal + HALMEM_OFF_DBLK_TOP;
		pic_msg[63] = first_slice;
		for (i = 0; i < req->num_slices; i++) {
			u32 *slc = slice_msgs + i * 320U;

			if (col_pmv_phys)
				slc[23] = col_pmv_phys;
			slc[63] = (i + 1U < req->num_slices) ?
				  (first_slice + (i + 1U) * VDEC_MSG_SLOT_BYTES) : 0U;
		}
		break;

	case CT1105_VDEC_STD_VP9: {
		u32 tstride = ALIGN(req->width, 256U);
		u32 ah = ALIGN(req->height, 64U);
		u32 sb_rows = DIV_ROUND_UP(req->height, 64U);
		u32 head_inf = ALIGN(tstride, 512U) * sb_rows;

		/* VP9 uses a dedicated 8 MiB current motion + workspace DMA-BUF.
		 * Reserve 2 MiB motion, four 1 MiB top edges, 256 KiB left,
		 * 64 KiB line storage, 512 KiB segmentation, 256 KiB sideband.
		 */
		pic_msg[29] = curr_pmv_phys + 0x650000;
		pic_msg[30] = 2048U;
		pic_msg[31] = curr_pmv_phys + 0x6d0000;
		pic_msg[32] = dst_phys & ~0xfU;
		pic_msg[33] = ref_phys[2] & ~0xfU; /* altref */
		pic_msg[34] = ref_phys[1] & ~0xfU; /* golden */
		pic_msg[35] = ref_phys[0] & ~0xfU; /* last */
		pic_msg[36] = curr_pmv_phys + 0x200000;
		pic_msg[37] = curr_pmv_phys + 0x300000;
		pic_msg[38] = curr_pmv_phys + 0x400000;
		pic_msg[39] = hal + HALMEM_OFF_VP9_PROB_TAB;
		pic_msg[40] = curr_pmv_phys + 0x500000;
		pic_msg[41] = hal + HALMEM_OFF_VP9_PROB_CNT;
		pic_msg[42] = curr_pmv_phys;
		pic_msg[43] = curr_pmv_phys + 0x600000;
		/* Reference geometry derives from the same dimensions as dst. */
		for (i = 0; i < 3; i++) {
			pic_msg[50 + i] = req->width | (req->height << 16);
			pic_msg[54 + 3 * i] = tstride * 16U;
			pic_msg[55 + 3 * i] = tstride * ah;
			pic_msg[56 + 3 * i] = head_inf;
		}
		pic_msg[63] = first_slice;
		for (i = 0; i < req->num_slices; i++) {
			u32 *tile = slice_msgs + i * 320U;

			tile[63] = (i + 1U < req->num_slices) ?
				   (first_slice + (i + 1U) * VDEC_VP9_TILE_BYTES) : 0U;
		}
		break;
	}
	}
}

static int ct1105_vdec_alloc_ctx(struct ct1105_vdec_ctx *ctx)
{
	struct ct1105_vdec_dev *vdec = ctx->vdec;
	dma_addr_t phys = 0;
	void *virt;
	int ret;

	if (ctx->halmem_virt)
		return 0;
	if (ctx->hw_acquired)
		return -EIO; /* abandoned context, reopen after reset */

	/* Reclaim a previously stalled frame before requesting more CMA.
	 * Otherwise a full pool can prevent even a healthy reset on reopen. */
	mutex_lock(&vdec->hw_lock);
	ret = ct1105_vdec_power_on_locked(vdec);
	mutex_unlock(&vdec->hw_lock);
	if (ret)
		return ret;

	virt = dma_alloc_coherent(vdec->dev, HALMEM_TOTAL_BYTES, &phys, GFP_KERNEL);
	if (!virt) {
		ret = -ENOMEM;
		goto out_power;
	}
	if ((u64)phys + HALMEM_TOTAL_BYTES > VDEC_MAX_CMA_PHYS) {
		dma_free_coherent(vdec->dev, HALMEM_TOTAL_BYTES, virt, phys);
		ret = -ERANGE;
		goto out_power;
	}

	ctx->halmem_virt = virt;
	ctx->halmem_phys = phys;
	ctx->hw_acquired = true;
	return 0;

out_power:
	mutex_lock(&vdec->hw_lock);
	ct1105_vdec_power_off_locked(vdec);
	mutex_unlock(&vdec->hw_lock);
	return ret;
}

static int ct1105_vdec_detile_ioctl(struct ct1105_vdec_dev *vdec,
				    const struct ct1105_vdec_detile_req *req)
{
	struct dma_buf *src_db, *dst_db;
	struct iosys_map src_map, dst_map;
	size_t strip_stride, src_y_need, src_uv_need, dst_y_need, dst_uv_need;
	int ret;

	if (!req->width || !req->height || req->width > 4096U || req->height > 2304U ||
	    (req->width & 1U) || (req->height & 1U))
		return -EINVAL;
	if (req->src_tile_stride < ALIGN(req->width, 256U) || req->dst_stride < req->width)
		return -EINVAL;

	strip_stride = (size_t)req->src_tile_stride * 16U;
	src_y_need = (size_t)(ALIGN(req->height, 16U) / 16U) * strip_stride;
	src_uv_need = (size_t)(ALIGN(req->height / 2U, 8U) / 8U) * (strip_stride / 2U);
	dst_y_need = (size_t)req->dst_stride * req->height;
	dst_uv_need = (size_t)req->dst_stride * (req->height / 2U);

	src_db = dma_buf_get(req->src_tile_fd);
	if (IS_ERR(src_db))
		return PTR_ERR(src_db);

	dst_db = dma_buf_get(req->dst_nv12_fd);
	if (IS_ERR(dst_db)) {
		ret = PTR_ERR(dst_db);
		goto err_put_src;
	}

	if ((size_t)req->src_y_offset + src_y_need > src_db->size ||
	    (size_t)req->src_uv_offset + src_uv_need > src_db->size ||
	    (size_t)req->dst_y_offset + dst_y_need > dst_db->size ||
	    (size_t)req->dst_uv_offset + dst_uv_need > dst_db->size) {
		ret = -ERANGE;
		goto err_put_dst;
	}

	ret = dma_buf_begin_cpu_access(src_db, DMA_FROM_DEVICE);
	if (ret)
		goto err_put_dst;
	ret = dma_buf_begin_cpu_access(dst_db, DMA_TO_DEVICE);
	if (ret)
		goto err_end_src;

	ret = dma_buf_vmap_unlocked(src_db, &src_map);
	if (ret)
		goto err_end_dst;
	ret = dma_buf_vmap_unlocked(dst_db, &dst_map);
	if (ret)
		goto err_vunmap_src;

	if (src_map.is_iomem || dst_map.is_iomem) {
		ret = -EINVAL;
		goto err_vunmap_dst;
	}

	ret = ct1105_vdec_detile_nv21_to_nv12((const u8 *)src_map.vaddr + req->src_y_offset,
					      (const u8 *)src_map.vaddr + req->src_uv_offset,
					      req->src_tile_stride,
					      (u8 *)dst_map.vaddr + req->dst_y_offset,
					      (u8 *)dst_map.vaddr + req->dst_uv_offset,
					      req->dst_stride,
					      req->width, req->height);

err_vunmap_dst:
	dma_buf_vunmap_unlocked(dst_db, &dst_map);
err_vunmap_src:
	dma_buf_vunmap_unlocked(src_db, &src_map);
err_end_dst:
	dma_buf_end_cpu_access(dst_db, DMA_TO_DEVICE);
err_end_src:
	dma_buf_end_cpu_access(src_db, DMA_FROM_DEVICE);
err_put_dst:
	dma_buf_put(dst_db);
err_put_src:
	dma_buf_put(src_db);
	return ret;
}

/* VP9 profile 0, even dimensions 64x64..1920x1080, one tile row, 1/2/4 columns.
 * Restrict bitstream offsets, including 128 lookahead bits, to the mapped
 * DMA-BUF. No second data range, reference scaling, or 10-bit side planes.
 */
static bool ct1105_vp9_layout(const struct ct1105_vdec_frame_req *r,
			      const u32 *tiles, size_t bytes)
{
	const u32 *p = r->pic_msg_words;
	u32 mi_cols, mi_rows, sb_cols, sb_rows;
	u32 i, next = 0;

	if (r->width < 64U || r->width > 1920U || (r->width & 1U) ||
	    r->height < 64U || r->height > 1080U || (r->height & 1U))
		return false;
	mi_cols = DIV_ROUND_UP(r->width, 8U);
	mi_rows = DIV_ROUND_UP(r->height, 8U);
	sb_cols = DIV_ROUND_UP(r->width, 64U);
	sb_rows = DIV_ROUND_UP(r->height, 64U);
	if (r->mb_or_ctb_minus1 != sb_cols * sb_rows - 1U ||
	    r->load_qmatrix || r->max_slcgrp_num != 3 || r->ref_pic_type ||
	    r->ff_apt_en != 2 || r->curr_pmv_fd < 0 || r->curr_pmv_offset ||
	    r->stream_offset || r->dst_y_offset ||
	    r->col_pmv_fd >= 0 ||
	    p[2] != (((mi_rows - 1U) << 16) | (mi_cols - 1U)) ||
	    (p[21] & ~0xfU) ||
	    (p[23] & 0xf8000000U) || (p[24] & 0xf8000000U) ||
	    (p[25] & 0xfffc0000U) || (p[28] & 0xff000000U) ||
	    (p[0] & ~0x7fffU) || (p[0] & 0x60U) != 0x60U ||
	    (r->num_slices != 1 && r->num_slices != 2 && r->num_slices != 4) ||
	    r->num_slices > sb_cols)
		return false;
	for (i = 0; i < r->num_slices; i++) {
		const u32 *t = tiles + 320 * i;
		u32 lo = sb_cols * i / r->num_slices;
		u32 hi = sb_cols * (i + 1) / r->num_slices;
		u64 start = (u64)t[0] + t[1] / 8;
		/* VP9 TILE_INFO.bit_len_0 is in bits. Charge the last partial
		 * byte in full against both DMA size and tile separation. */
		u64 end = start + DIV_ROUND_UP_ULL((u64)t[2], 8);

		if (hi <= lo || (t[0] & 15) || t[1] >= 128 || (t[1] & 7) ||
		    !t[2] || t[3] || t[4] || t[5] ||
		    (start & 255) || start < next || end + 1024 > bytes ||
		    t[6] != sb_rows - 1U ||
		    t[7] != ((lo << 16) | (hi - 1U)) ||
		    t[8] != (sb_rows - 1U) * sb_cols + hi - 1U ||
		    t[9] != hi * sb_rows - 1U || t[10] != lo ||
		    t[11] != lo * sb_rows)
			return false;
		next = end + 256;
	}
	return true;
}

/* The bitstream is a kernel-owned snapshot with 16 zero bytes before it.
 * Only a single control and token partition, both explicitly bounded, can
 * reach the hardware. Hardware does not parse untrusted offsets itself. */
static bool vp8_endpoint(u32 descriptor, u32 base, u32 first, u32 end,
			 const u8 *packet, bool exact)
{
	u32 nbits = descriptor & 0x1ffffffU;
	u32 start, limit, unused;

	if (!nbits || (base & 15U) || base > 16 + end)
		return false;
	start = base * 8 + (descriptor >> 25);
	limit = (16 + end) * 8;
	if (start < (16 + first) * 8 || (exact && start != (16 + first) * 8) ||
	    start >= limit || nbits >= limit - start)
		return false;
	unused = limit - start - nbits;
	return unused <= 8 && !(packet[end - 1] & ((1U << unused) - 1U));
}

static bool vp8_valid_syntax_ext(const struct ct1105_vdec_vp8_v2_req *r, const u8 *d,
				 u32 *w_io, u32 *h_io, bool v2)
{
	const u32 *p = r->pic;
	u32 inter, first, split, i, k, start, extra, prefix = 0;
	u32 w, h, mb_cols, mb_rows, num_part, tbl_bytes, cursor;

	if (!w_io || !h_io || r->bytes < 5 || r->bytes > CT1105_VDEC_VP8_MAX_PACKET)
		return false;
	inter = d[0] & 1U;
	first = inter ? 3U : 10U;
	if ((d[0] & 0x1e) != 0x10 || first + 2 > r->bytes || r->dst_fd < 0)
		return false;
	if (!inter) {
		if (d[3] != 0x9d || d[4] != 1 || d[5] != 0x2a ||
		    (d[7] & 0xc0U) || (d[9] & 0xc0U))
			return false;
		w = (u32)d[6] | (((u32)d[7] & 0x3fU) << 8);
		h = (u32)d[8] | (((u32)d[9] & 0x3fU) << 8);
	} else {
		w = *w_io;
		h = *h_io;
	}
	if (w < 64U || w > 1920U || (w & 1U) ||
	    h < 64U || h > 1080U || (h & 1U))
		return false;
	mb_cols = DIV_ROUND_UP(w, 16U);
	mb_rows = DIV_ROUND_UP(h, 16U);
	for (i = 0; i < 3; ++i) {
		if (inter ? (r->ref_fds[i] < 0 || r->ref_fds[i] == r->dst_fd) :
			    r->ref_fds[i] != -1)
			return false;
	}
	if ((p[0] & ~7U) || (p[0] & 1U) != inter ||
	    p[1] != 1 || p[2] != (((mb_rows - 1U) << 16) | (mb_cols - 1U)) ||
	    (p[3] & 255U) != r->probs[0] ||
	    p[7] > 127 || p[8] > 0xffffff || (p[9] & ~0x000f00ffU) ||
	    !(p[9] & 128U) || (p[8] >> 16) >= (p[9] & 255U))
		return false;
	if (!v2) {
		if ((p[3] & ~0x1ffU) || p[4] != 8 || (p[5] & ~0x1ffU) ||
		    p[6] || p[20] || p[21] || p[24])
			return false;
		num_part = 1U;
	} else {
		if ((p[3] & ~0x7ffU) || (p[4] & ~0xfU) ||
		    (!(p[4] & 1U) && (p[4] & 2U)) ||
		    (p[5] & ~0x7fffU) || (p[6] & ~0x01ffffffU) ||
		    (p[24] & ~0x01010101U))
			return false;
		num_part = 1U << ((p[3] >> 9) & 3U);
		if (num_part > mb_rows)
			return false;
		for (i = 0; i < 4; ++i) {
			u32 qd = (p[20] >> (8 * i)) & 255U;
			u32 lfd = (p[21] >> (8 * i)) & 255U;

			if (qd == 128U || (lfd > 63U && lfd < 193U))
				return false;
		}
	}
	for (i = 10; i <= 15; ++i)
		if (p[i])
			return false;
	if (p[18] || p[19])
		return false;
	for (i = 0; i < 8; ++i) {
		u32 delta = (p[22 + i / 4] >> (8 * (i % 4))) & 255U;

		if (delta > 63 && delta < 193)
			return false;
	}
	split = first + ((d[0] | (u32)d[1] << 8 | (u32)d[2] << 16) >> 5);
	tbl_bytes = 3U * (num_part - 1U);
	if (split <= first || split + tbl_bytes >= r->bytes ||
	    !vp8_endpoint(p[16], p[17], first, split, d, false))
		return false;
	cursor = split + tbl_bytes;
	for (k = 0; k < num_part; ++k) {
		u32 part_end;

		if (k + 1U < num_part) {
			const u8 *t = d + split + 3U * k;
			u32 sz = (u32)t[0] | ((u32)t[1] << 8) | ((u32)t[2] << 16);

			if (!sz || sz >= r->bytes - cursor)
				return false;
			part_end = cursor + sz;
		} else {
			part_end = r->bytes;
		}
		if (!vp8_endpoint(r->tokens[4U * k], r->tokens[4U * k + 1U],
				  cursor, part_end, d, true) ||
		    r->tokens[4U * k + 2U] || r->tokens[4U * k + 3U])
			return false;
		cursor = part_end;
	}
	for (k = 4U * num_part; k < ARRAY_SIZE(r->tokens); ++k)
		if (r->tokens[k])
			return false;
	start = p[17] * 8 + (p[16] >> 25) - 128;
	extra = ((inter ? 0U : 8U) - start) & 15U;
	if ((p[9] >> 16) != extra || start + extra > split * 8)
		return false;
	for (i = start; i < start + extra; ++i)
		prefix = (prefix << 1) | ((d[i / 8] >> (7 - (i & 7))) & 1);
	if ((p[8] & 0xffffU) != (prefix << (16 - extra)))
		return false;
	for (i = 0; i < sizeof(r->probs); ++i) {
		if (i == 0 || (v2 && i <= 3U) ||
		    (i >= 4 && i < 7) || (i >= 16 && i < 23) ||
		    (i >= 704 && i < 768 && ((i % 32) < 9 ||
					     ((i % 32) >= 16 && (i % 32) < 27))) ||
		    (i >= 768 && i < 2304 && (i % 16) < 11))
			continue;
		if (r->probs[i])
			return false;
	}
	if (r->probs[704] != r->probs[720] || r->probs[736] != r->probs[752])
		return false;
	*w_io = w;
	*h_io = h;
	return true;
}

/* Fast path reuses the otherwise idle VP8 SAO region. Bigger packets get
 * one private coherent stream per context, allocated on first use only. */
static int vp8_snapshot(struct ct1105_vdec_ctx *ctx, const struct ct1105_vdec_vp8_v2_req *r,
			bool v2, u32 *stream_phys, bool *inter, u32 *w_out, u32 *h_out)
{
	u8 *stream;
	u32 w = ctx->vp8_w, h = ctx->vp8_h;

	if (!r->packet_ptr || r->bytes < 5 || r->bytes > CT1105_VDEC_VP8_MAX_PACKET)
		return -EINVAL;
	if (r->bytes + VP8_GUARD <= VP8_INLINE) {
		stream = (u8 *)ctx->halmem_virt + HALMEM_OFF_SAO_TOP;
		*stream_phys = ctx->halmem_phys + HALMEM_OFF_SAO_TOP;
	} else {
		if (!ctx->vp8_large) {
			dma_addr_t phys;
			void *buf = dma_alloc_coherent(ctx->vdec->dev, VP8_LARGE, &phys, GFP_KERNEL);

			if (!buf)
				return -ENOMEM;
			if (!IS_ALIGNED(phys, 256U) || (u64)phys + VP8_LARGE > VDEC_MAX_CMA_PHYS) {
				dma_free_coherent(ctx->vdec->dev, VP8_LARGE, buf, phys);
				return -ERANGE;
			}
			ctx->vp8_large = buf;
			ctx->vp8_phys = phys;
		}
		stream = ctx->vp8_large;
		*stream_phys = ctx->vp8_phys;
	}
	memset(stream, 0, 16);
	if (copy_from_user(stream + 16, u64_to_user_ptr(r->packet_ptr), r->bytes))
		return -EFAULT;
	memset(stream + 16 + r->bytes, 0, VP8_GUARD - 16U);
	*inter = stream[16] & 1U;
	if (*inter && !ctx->vp8_valid)
		return -EINVAL;
	if (!vp8_valid_syntax_ext(r, stream + 16, &w, &h, v2))
		return -EINVAL;
	*w_out = w;
	*h_out = h;
	return 0;
}

static bool vp8_overlap(u64 a, u64 n, u64 b, u64 m)
{
	return a < b + m && b < a + n;
}

/* DMA buffers stay pinned until IRQ or reset. Ref aliases are permitted,
 * while dst, stream, and HALMem must be disjoint from every other buffer. */
static int ct1105_vdec_submit_vp8_ext(struct ct1105_vdec_ctx *ctx,
				      struct ct1105_vdec_vp8_v2_req *req, bool v2)
{
	struct ct1105_vdec_dev *vdec = ctx->vdec;
	struct ct1105_pinned_dmabuf pin[4] = {};
	u8 *base = ctx->halmem_virt;
	u32 hal = (u32)ctx->halmem_phys;
	u32 *pic, dst_phys, stream_phys, refs[3];
	u32 w = 0, h = 0, mb_cols, mb_rows, last_mb, tstride, ah;
	u32 ystride_1d, uvoffset_1d, cfg0;
	size_t min_dst_bytes;
	const u32 cfg1 = 0xc00c;
	bool inter;
	unsigned long rem;
	unsigned int i, j;
	int ret;

	BUILD_BUG_ON(sizeof(struct ct1105_vdec_vp8_req) != 2912);
	BUILD_BUG_ON(sizeof(*req) != 3032);
	BUILD_BUG_ON(HALMEM_OFF_SEG_ID + 256 * 1024 > HALMEM_TOTAL_BYTES);
	BUILD_BUG_ON(HALMEM_OFF_VP9_PROB_TAB + sizeof(req->probs) > HALMEM_OFF_VP9_PROB_CNT);
	if (!base || !ctx->hw_acquired)
		return -ENXIO;
	if (ctx->non_vp8 || !IS_ALIGNED(hal, 256U))
		return -EINVAL;
	ret = vp8_snapshot(ctx, req, v2, &stream_phys, &inter, &w, &h);
	if (ret)
		return ret;
	mb_cols = DIV_ROUND_UP(w, 16U);
	mb_rows = DIV_ROUND_UP(h, 16U);
	last_mb = mb_cols * mb_rows - 1U;
	tstride = ALIGN(w, 256U);
	ah = ALIGN(h, 64U);
	ystride_1d = tstride * 16U;
	uvoffset_1d = tstride * ah;
	min_dst_bytes = (size_t)uvoffset_1d + ((size_t)uvoffset_1d / 2U);
	cfg0 = last_mb;
	for (i = 0; i < (inter ? 4U : 1U); ++i) {
		int fd = i ? req->ref_fds[i - 1] : req->dst_fd;
		u64 phys, len;

		ret = ct1105_vdec_pin_dmabuf(vdec, NULL, fd, DMA_BIDIRECTIONAL, &pin[i]);
		if (ret)
			goto out_unpin;
		ret = -ERANGE;
		phys = pin[i].phys;
		len = pin[i].size;
		if (len < min_dst_bytes || len > CT1105_VDEC_VP8_FRAME_BYTES ||
		    pin[i].dmabuf->size != len ||
		    !IS_ALIGNED(phys, 256U) || phys < 0x20000000ULL ||
		    phys + len > VDEC_MAX_CMA_PHYS ||
		    vp8_overlap(phys, len, hal, HALMEM_TOTAL_BYTES) ||
		    (ctx->vp8_large && vp8_overlap(phys, len, ctx->vp8_phys, VP8_LARGE)))
			goto out_unpin;
		for (j = 0; j < i; ++j) {
			if (pin[j].dmabuf == pin[i].dmabuf) {
				if (!j || pin[j].phys != phys)
					goto out_unpin;
			} else if (vp8_overlap(phys, len, pin[j].phys, pin[j].size)) {
				goto out_unpin;
			}
		}
	}
	dst_phys = pin[0].phys;
	for (i = 0; i < 3; ++i)
		refs[i] = inter ? pin[i+1].phys : dst_phys;
	memset(base + HALMEM_OFF_UPMSG, 0, 4096);
	memset(base + HALMEM_OFF_PICMSG, 0, 4096);
	if (!inter)
		memset(base + HALMEM_OFF_SEG_ID, 0, 256 * 1024);
	memcpy(base + HALMEM_OFF_VP9_PROB_TAB, req->probs, sizeof(req->probs));
	pic = (u32 *)(base + HALMEM_OFF_PICMSG);
	memcpy(pic, req->pic, sizeof(req->pic));
	pic[25] = hal + HALMEM_OFF_SEG_ID;
	pic[32] = dst_phys;
	/* Userspace order LAST/GOLDEN/ALT. VDH consumes ALT/GOLDEN/LAST. */
	pic[33] = refs[2];
	pic[34] = refs[1];
	pic[35] = refs[0];
	pic[36] = hal + HALMEM_OFF_SED_TOP;
	pic[37] = hal + HALMEM_OFF_PMV_TOP;
	pic[38] = hal + HALMEM_OFF_RCN_TOP;
	pic[39] = hal + HALMEM_OFF_VP9_PROB_TAB;
	pic[40] = hal + HALMEM_OFF_DBLK_TOP;
	pic[63] = hal + HALMEM_OFF_PICMSG + 256;
	memcpy(pic + 64, req->tokens, sizeof(req->tokens));
	wmb();

	mutex_lock(&vdec->hw_lock);
	if (vdec->active_contexts != 1U) {
		ret = -EBUSY;
		goto out_unlock;
	}
	ret = ct1105_vdec_start_locked(vdec);
	if (ret)
		goto out_unlock;
	ctx->vp8_valid = false;
	/* Per-picture global reset is necessary for correct VP8 inter prediction. */
	if (ctx->vp8_active) {
		ret = ct1105_vdec_glb_reset_locked(vdec);
		if (ret) {
			ct1105_vdec_gate_locked(vdec);
			goto out_unlock;
		}
	}
	ctx->vp8_active = true;
	reinit_completion(&vdec->irq_done);
	vdec->last_int_state = 0;
	vdec->last_vdh_state = 0;
	writel(SMMU_SCR_GLB_BYPASS, vdec->base + VDH_SMMU_SCR);
	ct1105_vdec_select_picture(vdec, CT1105_VDEC_STD_VP8);
	writel(readl(vdec->base + SCD_REG_EMAR_ID) | SCD_EMAR_ID_INIT_VAL,
	       vdec->base + SCD_REG_EMAR_ID);
	writel(3U, vdec->base + SCD_REG_VDH_CK_GT);
	writel(cfg0, vdec->base + VDH_BASIC_CFG0);
	writel(cfg1, vdec->base + VDH_BASIC_CFG1);
	writel(hal + HALMEM_OFF_PICMSG, vdec->base + VDH_AVM_ADDR);
	writel(hal + HALMEM_OFF_UPMSG, vdec->base + VDH_VAM_ADDR);
	writel(stream_phys & ~0xfU, vdec->base + VDH_STREAM_BASE_ADDR);

	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_SED_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_ITRANS_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_PMV_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_PRC_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_RCN_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_DBLK_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_PPFD_TO);

	writel(dst_phys & ~0xfU, vdec->base + VDH_YSTADDR_1D);
	writel(ystride_1d, vdec->base + VDH_YSTRIDE_1D);
	writel(uvoffset_1d, vdec->base + VDH_UVOFFSET_1D);
	writel(0U, vdec->base + VDH_HEAD_INF_OFFSET);
	writel(0U, vdec->base + VDH_YSTRIDE_2BIT);
	writel(0U, vdec->base + VDH_YOFFSET_2BIT);
	writel(0U, vdec->base + VDH_UVOFFSET_2BIT);
	writel(hal + HALMEM_OFF_PPFD, vdec->base + VDH_PPFD_BUF_ADDR);
	writel(0U, vdec->base + VDH_PPFD_BUF_LEN);
	writel(0U, vdec->base + VDH_REF_PIC_TYPE);
	writel(0U, vdec->base + VDH_FF_APT_EN);
	writel(VDH_AXI_DEFAULT_VAL, vdec->base + VDH_AXI_CFG);

	writel(0xffffffffU, vdec->base + VDH_INT_STATE);
	writel(0xfffffffeU, vdec->base + VDH_INT_MASK);
	wmb();

	/* Kick VDH_START (0 -> 1 -> 0 pulse as in VDMHAL_V400R003_StartHwDecode) */
	writel(0U, vdec->base + VDH_START);
	writel(1U, vdec->base + VDH_START);
	writel(0U, vdec->base + VDH_START);

	rem = ct1105_vdec_wait_locked(vdec);
	if (!rem) {
		req->out_vdh_state = readl(vdec->base + VDH_STATE);
		ret = ct1105_vdec_timeout_locked(ctx);
		if (ret == -EIO) {
			BUILD_BUG_ON(ARRAY_SIZE(pin) + ARRAY_SIZE(ctx->surfaces) >
				     ARRAY_SIZE(vdec->stall.pins));
			for (i = 0; i < ARRAY_SIZE(pin); i++)
				ct1105_vdec_hold_pin(&vdec->stall, &pin[i],
						      DMA_BIDIRECTIONAL);
		}
		goto out_unlock;
	}
	req->out_vdh_state = vdec->last_vdh_state;
	req->out_decoded_slices = vdec->last_vdh_state & VDH_STATE_SLICE_CNT_MASK;
	rmb();
	memcpy(req->up, base + HALMEM_OFF_UPMSG, sizeof(req->up));
	ctx->vp8_valid = req->out_vdh_state == 0x20001 && req->out_decoded_slices == 1 &&
			 req->up[0] == 0x20000 && !req->up[1] &&
			 req->up[2] == last_mb && req->up[3] == last_mb;
	if (ctx->vp8_valid) {
		ctx->vp8_w = w;
		ctx->vp8_h = h;
	}
	ret = ctx->vp8_valid ? 0 : -EIO;
out_unlock:
	mutex_unlock(&vdec->hw_lock);
out_unpin:
	for (i = 0; i < ARRAY_SIZE(pin); ++i)
		ct1105_vdec_unpin_dmabuf(&pin[i], DMA_BIDIRECTIONAL);
	return ret;
}

static int ct1105_vdec_submit_frame(struct ct1105_vdec_ctx *ctx,
				    struct ct1105_vdec_frame_req *req)
{
	struct ct1105_vdec_dev *vdec = ctx->vdec;
	struct ct1105_vdec_ctx *cache =
		req->video_standard == CT1105_VDEC_STD_H264 &&
		req->width >= 64U && req->width <= 1920U &&
		req->height >= 64U && req->height <= 1088U &&
		req->num_slices >= 1U && req->num_slices <= VDEC_MAX_SLICE_SLOTS ? ctx : NULL;
	struct ct1105_pinned_dmabuf stream_pin = {}, dst_pin = {};
	struct ct1105_pinned_dmabuf curr_pmv_pin = {}, col_pmv_pin = {};
	struct ct1105_pinned_dmabuf ref_pins[16] = {};
	u32 ref_phys[16] = {};
	u32 *slice_buf = NULL;
	u32 tile_stride, aligned_h, ystride_1d, uvoffset_1d;
	size_t min_dst_bytes;
	u32 dst_phys, stream_phys, curr_pmv_phys = 0, col_pmv_phys = 0;
	u32 cfg0, cfg1, hal;
	unsigned int i;
	unsigned long rem;
	int ret;

	if (!ctx->halmem_virt)
		return -ENXIO;
	if (req->video_standard != CT1105_VDEC_STD_H264 &&
	    req->video_standard != CT1105_VDEC_STD_HEVC &&
	    req->video_standard != CT1105_VDEC_STD_VP9)
		return -EINVAL;
	if (!req->width || !req->height || req->width > 4096U || req->height > 2304U)
		return -EINVAL;
	if (!req->num_slices || req->num_slices > VDEC_MAX_SLICE_SLOTS)
		return -EINVAL;

	tile_stride = ALIGN(req->width, 256U);
	aligned_h = ALIGN(req->height, 64U);
	ystride_1d = tile_stride * 16U;
	uvoffset_1d = tile_stride * aligned_h;
	min_dst_bytes = (size_t)uvoffset_1d + ((size_t)uvoffset_1d / 2U);

	slice_buf = kvmalloc_array(req->num_slices, VDEC_MSG_SLOT_BYTES, GFP_KERNEL);
	if (!slice_buf)
		return -ENOMEM;

	if (copy_from_user(slice_buf, u64_to_user_ptr(req->slice_msgs_ptr),
			   (size_t)req->num_slices * VDEC_MSG_SLOT_BYTES)) {
		kvfree(slice_buf);
		return -EFAULT;
	}

	ret = ct1105_vdec_pin_dmabuf(vdec, NULL, req->stream_fd, DMA_TO_DEVICE, &stream_pin);
	if (ret)
		goto out_free;
	if (req->stream_offset >= stream_pin.size || !IS_ALIGNED(req->stream_offset, 16U)) {
		ret = -EINVAL;
		goto out_unpin;
	}
	stream_phys = (u32)stream_pin.phys + req->stream_offset;
	if (req->video_standard == CT1105_VDEC_STD_VP9 &&
	    !ct1105_vp9_layout(req, slice_buf, stream_pin.size - req->stream_offset)) {
		ret = -EINVAL;
		goto out_unpin;
	}

	ret = ct1105_vdec_pin_dmabuf(vdec, cache, req->dst_fd, DMA_BIDIRECTIONAL, &dst_pin);
	if (ret)
		goto out_unpin;
	if ((size_t)req->dst_y_offset + min_dst_bytes > dst_pin.size ||
	    !IS_ALIGNED(req->dst_y_offset, 256U)) {
		ret = -ERANGE;
		goto out_unpin;
	}
	dst_phys = (u32)dst_pin.phys + req->dst_y_offset;

	if (req->curr_pmv_fd >= 0) {
		ret = ct1105_vdec_pin_dmabuf(vdec, cache, req->curr_pmv_fd, DMA_BIDIRECTIONAL,
					     &curr_pmv_pin);
		if (ret)
			goto out_unpin;
		if (req->curr_pmv_offset >= curr_pmv_pin.size) {
			ret = -ERANGE;
			goto out_unpin;
		}
		curr_pmv_phys = (u32)curr_pmv_pin.phys + req->curr_pmv_offset;
		if (req->video_standard == CT1105_VDEC_STD_VP9 &&
		    (curr_pmv_pin.size < 0x800000U || !IS_ALIGNED(curr_pmv_phys, 256U) ||
		     dst_pin.dmabuf == stream_pin.dmabuf ||
		     curr_pmv_pin.dmabuf == dst_pin.dmabuf ||
		     curr_pmv_pin.dmabuf == stream_pin.dmabuf)) {
			ret = -ERANGE;
			goto out_unpin;
		}
	}

	if (req->col_pmv_fd >= 0) {
		ret = ct1105_vdec_pin_dmabuf(vdec, cache, req->col_pmv_fd, DMA_TO_DEVICE,
					     &col_pmv_pin);
		if (ret)
			goto out_unpin;
		if (req->col_pmv_offset >= col_pmv_pin.size) {
			ret = -ERANGE;
			goto out_unpin;
		}
		col_pmv_phys = (u32)col_pmv_pin.phys + req->col_pmv_offset;
	}

	for (i = 0; i < 16U; i++) {
		if (req->ref_fds[i] < 0) {
			ref_phys[i] = dst_phys;
			continue;
		}
		ret = ct1105_vdec_pin_dmabuf(vdec, cache, req->ref_fds[i], DMA_TO_DEVICE,
					     &ref_pins[i]);
		if (ret)
			goto out_unpin;
		if (req->video_standard == CT1105_VDEC_STD_VP9 &&
		    (req->ref_y_offsets[i] || ref_pins[i].dmabuf == curr_pmv_pin.dmabuf ||
		     ref_pins[i].dmabuf == stream_pin.dmabuf ||
		     ref_pins[i].dmabuf == dst_pin.dmabuf)) {
			ret = -EINVAL;
			goto out_unpin;
		}
		if ((size_t)req->ref_y_offsets[i] + min_dst_bytes > ref_pins[i].size) {
			ret = -ERANGE;
			goto out_unpin;
		}
		ref_phys[i] = (u32)ref_pins[i].phys + req->ref_y_offsets[i];
	}

	ct1105_vdec_patch_msgs(ctx, req, dst_phys, curr_pmv_phys, col_pmv_phys,
			       ref_phys, req->pic_msg_words, slice_buf);

	memset((u8 *)ctx->halmem_virt + HALMEM_OFF_UPMSG, 0, 0x1000U);
	memcpy((u8 *)ctx->halmem_virt + HALMEM_OFF_PICMSG,
	       req->pic_msg_words, VDEC_MSG_SLOT_BYTES);
	for (i = 0; i < req->num_slices; i++) {
		/* VP9HAL_V400R003_CfgTileMsg (0xa0794454/4594). */
		size_t stride = req->video_standard == CT1105_VDEC_STD_VP9 ?
				VDEC_VP9_TILE_BYTES : VDEC_MSG_SLOT_BYTES;

		memcpy((u8 *)ctx->halmem_virt + HALMEM_OFF_SLICEMSG + i * stride,
		       slice_buf + (size_t)i * 320U, stride);
	}
	wmb();

	hal = (u32)ctx->halmem_phys;
	cfg0 = (req->mb_or_ctb_minus1 & BASIC_CFG0_MBAMT_MASK) |
	       BASIC_CFG0_MEM_CLK_GATE | BASIC_CFG0_ERR_DETECT_MASK;
	if (req->load_qmatrix)
		cfg0 |= BASIC_CFG0_LOAD_QMATRIX;
	/* Always Non-Secure mode (sec_mode_en = 0) */
	cfg0 &= ~BASIC_CFG0_SEC_MODE_EN;

	cfg1 = (req->video_standard & BASIC_CFG1_STD_MASK) |
	       BASIC_CFG1_FST_SLC_GRP |
	       ((clamp_val(req->max_slcgrp_num, 1U, 3U) & 0xfffU) << BASIC_CFG1_MAX_SLCGRP_SHIFT);
	if (curr_pmv_phys)
		cfg1 |= BASIC_CFG1_MV_OUTPUT_EN;
	/* Uncompressed 64x16 BigTile 1D output (compress_en = 0, dblk_1d_en = 0, ppfd_en = 0) */
	cfg1 &= ~(BASIC_CFG1_DBLK_1D_EN | BASIC_CFG1_COMPRESS_EN | BASIC_CFG1_PPFD_EN);

	mutex_lock(&vdec->hw_lock);
	ret = ct1105_vdec_start_locked(vdec);
	if (ret) {
		mutex_unlock(&vdec->hw_lock);
		goto out_unpin;
	}
	reinit_completion(&vdec->irq_done);
	vdec->last_int_state = 0;
	vdec->last_vdh_state = 0;

	writel(SMMU_SCR_GLB_BYPASS, vdec->base + VDH_SMMU_SCR);
	ct1105_vdec_select_picture(vdec, req->video_standard);
	if (req->video_standard == CT1105_VDEC_STD_VP9)
		/* SCD_ConfigReg(+4, 1) ORs bit 16; preserve EMAR arbitration. */
		writel(readl(vdec->base + SCD_REG_EMAR_ID) | SCD_EMAR_ID_INIT_VAL,
		       vdec->base + SCD_REG_EMAR_ID);
	else
		writel((req->width <= 4096U) ? 1U : 0U, vdec->base + SCD_REG_EMAR_ID);
	writel((req->video_standard == CT1105_VDEC_STD_HEVC) ? 0U : 3U,
	       vdec->base + SCD_REG_VDH_CK_GT);

	if (req->video_standard == CT1105_VDEC_STD_VP9) {
		cfg0 = req->mb_or_ctb_minus1;
		writel(aligned_h, vdec->base + 0x005c);
		writel(curr_pmv_phys + 0x640000, vdec->base + 0x0070);
	}
	if (req->video_standard == CT1105_VDEC_STD_H264)
		cfg0 = (cfg0 & BASIC_CFG0_MBAMT_MASK) | BIT(24) |
		       (cfg0 & BASIC_CFG0_LOAD_QMATRIX);
	writel(cfg0, vdec->base + VDH_BASIC_CFG0);
	writel(cfg1, vdec->base + VDH_BASIC_CFG1);
	writel(hal + HALMEM_OFF_PICMSG, vdec->base + VDH_AVM_ADDR);
	writel(hal + HALMEM_OFF_UPMSG, vdec->base + VDH_VAM_ADDR);
	writel(stream_phys & ~0xfU, vdec->base + VDH_STREAM_BASE_ADDR);

	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_SED_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_ITRANS_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_PMV_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_PRC_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_RCN_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_DBLK_TO);
	writel(VDH_DEFAULT_TIMEOUT_VAL, vdec->base + VDH_PPFD_TO);

	writel(dst_phys & ~0xfU, vdec->base + VDH_YSTADDR_1D);
	writel(ystride_1d, vdec->base + VDH_YSTRIDE_1D);
	writel(uvoffset_1d, vdec->base + VDH_UVOFFSET_1D);
	writel(0U, vdec->base + VDH_HEAD_INF_OFFSET);
	writel(0U, vdec->base + VDH_YSTRIDE_2BIT);
	writel(0U, vdec->base + VDH_YOFFSET_2BIT);
	writel(0U, vdec->base + VDH_UVOFFSET_2BIT);
	writel(hal + HALMEM_OFF_PPFD, vdec->base + VDH_PPFD_BUF_ADDR);
	writel(0U, vdec->base + VDH_PPFD_BUF_LEN);
	writel(req->ref_pic_type, vdec->base + VDH_REF_PIC_TYPE);
	writel(req->ff_apt_en, vdec->base + VDH_FF_APT_EN);
	writel(VDH_AXI_DEFAULT_VAL, vdec->base + VDH_AXI_CFG);

	writel(0xffffffffU, vdec->base + VDH_INT_STATE);
	writel(0xfffffffeU, vdec->base + VDH_INT_MASK);
	wmb();

	/* Kick VDH_START (0 -> 1 -> 0 pulse as in VDMHAL_V400R003_StartHwDecode) */
	writel(0U, vdec->base + VDH_START);
	writel(1U, vdec->base + VDH_START);
	writel(0U, vdec->base + VDH_START);

	rem = ct1105_vdec_wait_locked(vdec);
	if (!rem) {
		if (req->video_standard == CT1105_VDEC_STD_VP9) {
			req->out_vdh_state = readl(vdec->base + VDH_STATE);
			req->out_decoded_slices = req->out_vdh_state & VDH_STATE_SLICE_CNT_MASK;
			dev_warn_ratelimited(vdec->dev,
				"VP9 timeout state=%08x irq=%08x mask=%08x cfg=%08x/%08x scd=%08x/%08x/%08x/%08x\n",
				req->out_vdh_state,
				readl(vdec->base + VDH_INT_STATE),
				readl(vdec->base + VDH_INT_MASK),
				readl(vdec->base + VDH_BASIC_CFG0),
				readl(vdec->base + VDH_BASIC_CFG1),
				readl(vdec->base + SCD_REG_AVS_FLAG),
				readl(vdec->base + SCD_REG_EMAR_ID),
				readl(vdec->base + SCD_REG_VDH_SELRST),
				readl(vdec->base + SCD_REG_VDH_CK_GT));
		}
		ret = ct1105_vdec_timeout_locked(ctx);
		if (ret == -EIO) {
			struct ct1105_vdec_stall *stall = &vdec->stall;

			BUILD_BUG_ON(ARRAY_SIZE(ref_pins) + ARRAY_SIZE(ctx->surfaces) + 4 >
				     ARRAY_SIZE(stall->pins));
			ct1105_vdec_hold_pin(stall, &stream_pin, DMA_TO_DEVICE);
			ct1105_vdec_hold_pin(stall, &dst_pin, DMA_BIDIRECTIONAL);
			ct1105_vdec_hold_pin(stall, &curr_pmv_pin, DMA_BIDIRECTIONAL);
			ct1105_vdec_hold_pin(stall, &col_pmv_pin, DMA_TO_DEVICE);
			for (i = 0; i < ARRAY_SIZE(ref_pins); i++)
				ct1105_vdec_hold_pin(stall, &ref_pins[i], DMA_TO_DEVICE);
		}
		mutex_unlock(&vdec->hw_lock);
		goto out_unpin;
	}

	req->out_vdh_state = vdec->last_vdh_state;
	req->out_decoded_slices = vdec->last_vdh_state & VDH_STATE_SLICE_CNT_MASK;
	mutex_unlock(&vdec->hw_lock);

	ret = (req->out_vdh_state & VDH_STATE_DEC_ERR) ? -EIO : 0;

out_unpin:
	for (i = 0; i < 16U; i++)
		ct1105_vdec_unpin_dmabuf(&ref_pins[i], DMA_TO_DEVICE);
	ct1105_vdec_unpin_dmabuf(&col_pmv_pin, DMA_TO_DEVICE);
	ct1105_vdec_unpin_dmabuf(&curr_pmv_pin, DMA_BIDIRECTIONAL);
	ct1105_vdec_unpin_dmabuf(&dst_pin, DMA_BIDIRECTIONAL);
	ct1105_vdec_unpin_dmabuf(&stream_pin, DMA_TO_DEVICE);
out_free:
	kvfree(slice_buf);
	return ret;
}

static int ct1105_vdec_open(struct inode *inode, struct file *filp)
{
	struct miscdevice *misc = filp->private_data;
	struct ct1105_vdec_dev *vdec = container_of(misc, struct ct1105_vdec_dev, misc);
	struct ct1105_vdec_ctx *ctx;

	(void)inode;
	ctx = kzalloc(sizeof(*ctx), GFP_KERNEL);
	if (!ctx)
		return -ENOMEM;

	ctx->vdec = vdec;
	mutex_init(&ctx->ctx_lock);
	filp->private_data = ctx;
	return 0;
}

static int ct1105_vdec_release(struct inode *inode, struct file *filp)
{
	struct ct1105_vdec_ctx *ctx = filp->private_data;
	struct ct1105_vdec_dev *vdec = ctx->vdec;

	(void)inode;

	if (ctx->hw_acquired) {
		mutex_lock(&vdec->hw_lock);
		ct1105_vdec_power_off_locked(vdec);
		mutex_unlock(&vdec->hw_lock);
	}
	if (ctx->vp8_large)
		dma_free_coherent(vdec->dev, VP8_LARGE, ctx->vp8_large, ctx->vp8_phys);
	while (ctx->surface_count)
		ct1105_vdec_unpin_dmabuf(&ctx->surfaces[--ctx->surface_count],
					     DMA_BIDIRECTIONAL);
	if (ctx->halmem_virt) {
		dma_free_coherent(vdec->dev, HALMEM_TOTAL_BYTES,
				  ctx->halmem_virt, ctx->halmem_phys);
	}
	kfree(ctx);
	return 0;
}

static long ct1105_vdec_ioctl(struct file *filp, unsigned int cmd, unsigned long arg)
{
	struct ct1105_vdec_ctx *ctx = filp->private_data;
	struct ct1105_vdec_dev *vdec = ctx->vdec;
	void __user *uarg = (void __user *)arg;
	int ret;

	switch (cmd) {
	case CT1105_VDEC_IOC_GET_FEATURES:
		return put_user(CT1105_VDEC_FEATURE_HEVC_CONTINUOUS |
				CT1105_VDEC_FEATURE_AVC_CONTINUOUS |
				CT1105_VDEC_FEATURE_VP9_PROFILE0 |
				CT1105_VDEC_FEATURE_VP8_LIVE |
				CT1105_VDEC_FEATURE_MULTIRES |
				CT1105_VDEC_FEATURE_C03_STREAMS, (__u32 __user *)uarg);
	case CT1105_VDEC_IOC_GET_CAPS: {
		struct ct1105_vdec_caps caps = {
			.hw_version = VDEC_HW_VERSION,
			.supported_stds_mask = BIT(CT1105_VDEC_STD_H264) |
					       BIT(CT1105_VDEC_STD_HEVC) |
					       BIT(CT1105_VDEC_STD_VP9) |
					       BIT(CT1105_VDEC_STD_VP8),
			.tile_width_align = 256U,
			.tile_height_align = 64U,
			.halmem_bytes = HALMEM_TOTAL_BYTES,
			.max_slices = VDEC_MAX_SLICE_SLOTS,
		};

		if (copy_to_user(uarg, &caps, sizeof(caps)))
			return -EFAULT;
		return 0;
	}

	case CT1105_VDEC_IOC_ALLOC_CTX:
		mutex_lock(&ctx->ctx_lock);
		ret = ct1105_vdec_alloc_ctx(ctx);
		mutex_unlock(&ctx->ctx_lock);
		return ret;

	case CT1105_VDEC_IOC_WRITE_AUX:
	case CT1105_VDEC_IOC_READ_AUX: {
		struct ct1105_vdec_aux_io io;
		u32 off = 0, max_len = 0;
		bool writable = false;

		if (copy_from_user(&io, uarg, sizeof(io)))
			return -EFAULT;
		ret = ct1105_vdec_aux_region(io.aux_id, &off, &max_len, &writable);
		if (ret)
			return ret;
		if (!io.byte_len || io.byte_len > max_len)
			return -EINVAL;
		if (cmd == CT1105_VDEC_IOC_WRITE_AUX && !writable)
			return -EPERM;

		mutex_lock(&ctx->ctx_lock);
		if (!ctx->halmem_virt) {
			mutex_unlock(&ctx->ctx_lock);
			return -ENXIO;
		}
		if (cmd == CT1105_VDEC_IOC_WRITE_AUX && ctx->vp8_active) {
			mutex_unlock(&ctx->ctx_lock);
			return -EPERM;
		}
		if (cmd == CT1105_VDEC_IOC_WRITE_AUX) {
			ret = copy_from_user((u8 *)ctx->halmem_virt + off,
					     u64_to_user_ptr(io.user_ptr),
					     io.byte_len) ? -EFAULT : 0;
		} else {
			rmb();
			ret = copy_to_user(u64_to_user_ptr(io.user_ptr),
					   (const u8 *)ctx->halmem_virt + off,
					   io.byte_len) ? -EFAULT : 0;
		}
		mutex_unlock(&ctx->ctx_lock);
		return ret;
	}

	case CT1105_VDEC_IOC_DETILE_NV21: {
		struct ct1105_vdec_detile_req dreq;

		if (copy_from_user(&dreq, uarg, sizeof(dreq)))
			return -EFAULT;
		return ct1105_vdec_detile_ioctl(vdec, &dreq);
	}

	case CT1105_VDEC_IOC_SUBMIT_VP8: {
		struct ct1105_vdec_vp8_req *r1;
		struct ct1105_vdec_vp8_v2_req *r2;

		r1 = memdup_user(uarg, sizeof(*r1));
		if (IS_ERR(r1))
			return PTR_ERR(r1);
		r2 = kzalloc(sizeof(*r2), GFP_KERNEL);
		if (!r2) {
			kfree(r1);
			return -ENOMEM;
		}
		r2->packet_ptr = r1->packet_ptr;
		r2->bytes = r1->bytes;
		r2->dst_fd = r1->dst_fd;
		memcpy(r2->ref_fds, r1->ref_fds, sizeof(r1->ref_fds));
		memcpy(r2->pic, r1->pic, sizeof(r1->pic));
		memcpy(r2->tokens, r1->tokens, sizeof(r1->tokens));
		memcpy(r2->probs, r1->probs, sizeof(r1->probs));
		mutex_lock(&ctx->ctx_lock);
		ret = ct1105_vdec_submit_vp8_ext(ctx, r2, false);
		mutex_unlock(&ctx->ctx_lock);
		r1->out_vdh_state = r2->out_vdh_state;
		r1->out_decoded_slices = r2->out_decoded_slices;
		memcpy(r1->up, r2->up, sizeof(r1->up));
		if (copy_to_user(uarg, r1, sizeof(*r1)) && !ret)
			ret = -EFAULT;
		kfree(r2);
		kfree(r1);
		return ret;
	}

	case CT1105_VDEC_IOC_SUBMIT_VP8_V2: {
		struct ct1105_vdec_vp8_v2_req *r2;

		r2 = memdup_user(uarg, sizeof(*r2));
		if (IS_ERR(r2))
			return PTR_ERR(r2);
		r2->out_vdh_state = 0;
		r2->out_decoded_slices = 0;
		memset(r2->up, 0, sizeof(r2->up));
		mutex_lock(&ctx->ctx_lock);
		ret = ct1105_vdec_submit_vp8_ext(ctx, r2, true);
		mutex_unlock(&ctx->ctx_lock);
		if (copy_to_user(uarg, r2, sizeof(*r2)) && !ret)
			ret = -EFAULT;
		kfree(r2);
		return ret;
	}

	case CT1105_VDEC_IOC_SUBMIT_FRAME: {
		struct ct1105_vdec_frame_req *freq;

		freq = memdup_user(uarg, sizeof(*freq));
		if (IS_ERR(freq))
			return PTR_ERR(freq);

		mutex_lock(&ctx->ctx_lock);
		if (ctx->vp8_active) {
			ret = -EINVAL;
		} else {
			ctx->non_vp8 = true;
			ret = ct1105_vdec_submit_frame(ctx, freq);
		}
		mutex_unlock(&ctx->ctx_lock);

		if (copy_to_user(uarg, freq, sizeof(*freq)) && !ret)
			ret = -EFAULT;
		kfree(freq);
		return ret;
	}

	default:
		return -ENOTTY;
	}
}

static const struct file_operations ct1105_vdec_fops = {
	.owner = THIS_MODULE,
	.open = ct1105_vdec_open,
	.release = ct1105_vdec_release,
	.unlocked_ioctl = ct1105_vdec_ioctl,
	.compat_ioctl = compat_ptr_ioctl,
};

static int ct1105_vdec_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct ct1105_vdec_dev *vdec;
	int ret;

	vdec = devm_kzalloc(dev, sizeof(*vdec), GFP_KERNEL);
	if (!vdec)
		return -ENOMEM;

	vdec->dev = dev;
	mutex_init(&vdec->hw_lock);
	init_completion(&vdec->irq_done);

	vdec->base = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(vdec->base))
		return PTR_ERR(vdec->base);

	vdec->crg = devm_ioremap(dev, PERI_CRG_PHYS_BASE, PERI_CRG_MAP_SIZE);
	if (!vdec->crg)
		return -ENOMEM;

	vdec->irq = platform_get_irq(pdev, 0);
	if (vdec->irq < 0)
		return vdec->irq;

	ret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
	if (ret)
		return ret;
	dev->bus_dma_limit = VDEC_MAX_CMA_PHYS - 1ULL;

	ret = of_reserved_mem_device_init(dev);
	if (ret && ret != -ENODEV)
		dev_warn(dev, "reserved-memory attach returned %d\n", ret);

	ret = devm_request_irq(dev, vdec->irq, ct1105_vdec_isr, IRQF_NO_AUTOEN,
			       DRIVER_NAME, vdec);
	if (ret)
		return ret;

	vdec->misc.minor = MISC_DYNAMIC_MINOR;
	vdec->misc.name = VDEC_DEV_NAME;
	vdec->misc.fops = &ct1105_vdec_fops;
	vdec->misc.parent = dev;
	vdec->misc.mode = 0660;

	ret = misc_register(&vdec->misc);
	if (ret)
		return ret;

	platform_set_drvdata(pdev, vdec);
	dev_info(dev, "Hi3798CV200 HiVDHV400R003 stateless decoder ready (/dev/%s, irq=%d, idle clock gated)\n",
		 VDEC_DEV_NAME, vdec->irq);
	return 0;
}

static void ct1105_vdec_remove(struct platform_device *pdev)
{
	struct ct1105_vdec_dev *vdec = platform_get_drvdata(pdev);

	misc_deregister(&vdec->misc);
	of_reserved_mem_device_release(&pdev->dev);
}

static const struct of_device_id ct1105_vdec_of_match[] = {
	{ .compatible = "hisilicon,hi3798cv200-vdec" },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, ct1105_vdec_of_match);

static struct platform_driver ct1105_vdec_driver = {
	.probe = ct1105_vdec_probe,
	.remove = ct1105_vdec_remove,
	.driver = {
		.name = DRIVER_NAME,
		.of_match_table = ct1105_vdec_of_match,
	},
};
module_platform_driver(ct1105_vdec_driver);

MODULE_DESCRIPTION("Kaonmedia CT1105-SB Hi3798CV200 HiVDHV400R003 Stateless Video Decoder Driver");
MODULE_LICENSE("GPL");
MODULE_IMPORT_NS(DMA_BUF);
