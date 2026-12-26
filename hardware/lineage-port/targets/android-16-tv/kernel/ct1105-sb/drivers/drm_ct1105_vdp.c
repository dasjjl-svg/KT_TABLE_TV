// SPDX-License-Identifier: GPL-2.0
/*
 * Native HiSilicon Hi3798CV200 VDP Atomic KMS/DRM driver for Kaonmedia CT1105-SB
 *
 * Replaces single-buffer CPU-memcpy simpledrm (~500 MB/s memcpy_toio @ 1080p60)
 * with native multi-buffer zero-copy CMA DMA scanout + hardware VBlank + hardware
 * V0 YUV420 (NV12/NV21) video underlay & ZME scaler + CBM hardware alpha mixer:
 *
 *   Plane 0 (PRIMARY, zpos=1): VDP G0 (0xf8cc7000) -> GP0 (0xf8cc8000)
 *     - Native zero-copy scanout of ABGR8888 (0xef), XBGR8888 (0xef),
 *       ARGB8888 (0x68), XRGB8888 (0x68), and RGB565 (0x42).
 *     - Per-pixel premultiplied alpha blending over V0 when V0 is active;
 *       100% opaque scanout when V0 is disabled.
 *
 *   Plane 1 (OVERLAY, zpos=0): VDP V0 (0xf8cc0800) -> VP0 (0xf8cc6000)
 *     - Native zero-copy scanout of semi-planar YUV420 DRM_FORMAT_NV12
 *       (uv_order=1) and DRM_FORMAT_NV21 (uv_order=0).
 *     - Hardware V0 ZME scaling (internal linear interpolator, fir_en=0, zero
 *       external DDR filter tables required) + native 10-bit YUV444 CBM mixing
 *       beneath GP0 (V0 HIPP CSC kept disabled so YUV mixes without double CSC).
 *
 *   CRTC 0: VDP DHD0 (0xf8ccc000) -> internal HDMI TX -> Realtek RTD2313E -> 15.6" FHD LCD
 *     - Hardware VSync interrupt (GIC SPI 90 / VDP_INTSTA bit 4) with automatic
 *       60 Hz hrtimer fallback so VBlank / OUT_FENCE_PTR never stalls.
 *
 * All register offsets & bitfields verified against mmcblk0p18.analysis.elf and
 * HiSTBLinuxV100R005C00SPC041B020 hi_reg_vdp.h.
 */

#include <linux/dma-mapping.h>
#include <linux/hrtimer.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/ioport.h>
#include <linux/kernel.h>
#include <linux/ktime.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/of_address.h>
#include <linux/of_reserved_mem.h>
#include <linux/platform_device.h>
#include <linux/spinlock.h>
#include <linux/types.h>

#include <drm/drm_atomic.h>
#include <drm/drm_atomic_helper.h>
#include <drm/drm_blend.h>
#include <drm/drm_connector.h>
#include <drm/drm_crtc.h>
#include <drm/drm_damage_helper.h>
#include <drm/drm_drv.h>
#include <drm/drm_edid.h>
#include <drm/drm_encoder.h>
#include <drm/drm_fb_dma_helper.h>
#include <drm/drm_fourcc.h>
#include <drm/drm_framebuffer.h>
#include <drm/drm_gem_atomic_helper.h>
#include <drm/drm_gem_dma_helper.h>
#include <drm/drm_gem_framebuffer_helper.h>
#include <drm/drm_managed.h>
#include <drm/drm_modeset_helper_vtables.h>
#include <drm/drm_of.h>
#include <drm/drm_plane.h>
#include <drm/drm_probe_helper.h>
#include <drm/drm_vblank.h>

#define DRIVER_NAME			"hisi-vdp"
#define DRIVER_DESC			"HiSilicon Hi3798CV200 VDP Atomic KMS"
#define DRIVER_MAJOR			1
#define DRIVER_MINOR			0

/* Global VDP interrupt registers */
#define VDP_INTSTA			0x0004
#define VDP_INTCLR			0x0008
#define VDP_INTMSK			0x000c
#define VDP_INT_DHD0_VTTHD1		BIT(4)
#define VDP_INT_DHD0_VTTHD2		BIT(6)
#define VDP_INT_DHD0_MASK		(VDP_INT_DHD0_VTTHD1 | VDP_INT_DHD0_VTTHD2)

/* VDP V0 video layer registers (0xf8cc0800) */
#define VDP_V0_CTRL			0x0800
#define VDP_V0_UPD			0x0804
#define VDP_V0_IRESO			0x0828
#define VDP_V0_ORESO			0x082c
#define VDP_V0_PARAUP			0x0840
#define VDP_V0_CROP			0x0844
#define VDP_V0_DRAW_MODE		0x0848
#define VDP_V0_HLCOEFAD			0x0850
#define VDP_V0_HCCOEFAD			0x0854
#define VDP_V0_VLCOEFAD			0x0858
#define VDP_V0_VCCOEFAD			0x085c
#define VDP_V0_DFPOS			0x0860
#define VDP_V0_DLPOS			0x0864
#define VDP_V0_VFPOS			0x0868
#define VDP_V0_VLPOS			0x086c
#define VDP_V0_BK			0x0870
#define VDP_V0_BK_ALPHA			0x0874
#define VDP_V0_HIPP_CSC_CTRL		0x0880
#define VDP_V0_ZME_HSP			0x08c0
#define VDP_V0_ZME_HLOFFSET		0x08c4
#define VDP_V0_ZME_HCOFFSET		0x08c8
#define VDP_V0_ZME_VSP			0x08d8
#define VDP_V0_ZME_VSR			0x08dc
#define VDP_V0_ZME_VLOFFSET		0x08e0
#define VDP_V0_ZME_VCOFFSET		0x08e4
#define VDP_V0_SMMU_BYPASS		0x09a0
#define VDP_V0_P0LADDR			0x0a04
#define VDP_V0_P0CADDR			0x0a08
#define VDP_V0_P0STRIDE			0x0a0c
#define VDP_V0_DCMP_CTRL		0x0a10
#define VDP_V0_ZME2_HSP			0xbac0
#define VDP_V0_ZME2_HLOFFSET		0xbac4
#define VDP_V0_ZME2_HCOFFSET		0xbac8
#define VDP_V0_ZME2_VSP			0xbad8
#define VDP_V0_ZME2_VSR			0xbadc
#define VDP_V0_ZME2_VLOFFSET		0xbae0
#define VDP_V0_ZME2_VCOFFSET		0xbae4

#define V0_PARAUP_ZME_ALL		0x0000000fU
#define V0_DRAW_MODE_MASK		GENMASK(3, 0)

#define V0_CTRL_IFMT_MASK		0x0000000fU
#define V0_CTRL_IFMT_SP420		0x00000003U
#define V0_CTRL_TILE_EN			BIT(8)
#define V0_CTRL_NOSEC_FLAG		BIT(10)
#define V0_CTRL_UVORDER_NV12		BIT(11)
#define V0_CTRL_READ_MODE_MASK		GENMASK(15, 12)
#define V0_CTRL_FLIP_EN			BIT(13)
#define V0_CTRL_IFIR_MODE_MASK		GENMASK(19, 18)
#define V0_CTRL_IFIR_MODE_SHIFT		18
#define V0_CTRL_IFIR_MODE_6TAPFIR	(0x3U << 18)
#define V0_CTRL_MUTE_EN			BIT(27)
#define V0_CTRL_DATA_WIDTH_MASK		GENMASK(29, 28)
#define V0_CTRL_SURFACE_EN		BIT(31)
#define V0_HIPP_CSC_EN			BIT(22)

#define V0_ZME_HSP_HRATIO_MASK		GENMASK(23, 0)
#define V0_ZME_HSP_HFIR_ORDER		BIT(24)
#define V0_ZME_HSP_HCFIR_EN		BIT(25)
#define V0_ZME_HSP_HLFIR_EN		BIT(26)
#define V0_ZME_HSP_HCHMSC_EN		BIT(30)
#define V0_ZME_HSP_HLMSC_EN		BIT(31)

#define V0_ZME_VSP_IN_FMT_SP420		(0x1U << 19)
#define V0_ZME_VSP_OUT_FMT_SP422	(0x0U << 21)
#define V0_ZME_VSP_FMT_MASK		GENMASK(22, 19)
#define V0_ZME_VSP_VCFIR_EN		BIT(23)
#define V0_ZME_VSP_VLFIR_EN		BIT(24)
#define V0_ZME_VSP_VTAP_REDUCE		BIT(27)
#define V0_ZME_VSP_VCHMSC_EN		BIT(30)
#define V0_ZME_VSP_VLMSC_EN		BIT(31)

/* VDP VP0 video processor registers (0xf8cc6000) */
#define VDP_VP0_CTRL			0x6000
#define VDP_VP0_UPD			0x6004
#define VDP_VP0_IRESO			0x6008
#define VDP_VP0_GALPHA			0x6020
#define VDP_VP0_DFPOS			0x6040
#define VDP_VP0_DLPOS			0x6044
#define VDP_VP0_VFPOS			0x6048
#define VDP_VP0_VLPOS			0x604c
#define VDP_VP0_PARAGALPHA		0x6054
#define VP0_CTRL_MUTE_EN		BIT(8)

/*
 * Hi3798CV200 VDP HDR / VDM / VCVM SDR video color-management registers
 * (0xf8cc3400..0xf8cc3f84, verified against mmcblk0p18.analysis.elf
 * VDP_DRV_HiSiHdrClean + VDP_DRV_SetVidLayer + VDP_DRV_SetVidCsc).
 *
 * Stock Fastboot enables CVM_CTRL.cvm_en (0x3900 bit 0) and GCvm RGB->YUV
 * (0x3e00 bit 0) so G0 RGB converts to 10-bit YCbCr in CBM, which routes V0
 * through VDM (0x3400..0x3628) -> VCVM (0x3900..0x3a3c). Fastboot leaves
 * VDM/VCVM uninitialized (including VDM_LMS2IPT_MAX=0 at 0x3a30), causing
 * wrong V0 colors unless VDM + VCVM + VDP_HDR_REGUP (0x3f84) are programmed.
 */
#define VDP_VDM_CTRL			0x3400
#define VDM_CTRL_EN			BIT(0)
#define VDM_CTRL_NORM_EN		BIT(1)
#define VDM_CTRL_DEGAMMA_EN		BIT(2)
#define VDM_CTRL_GAMMA_EN		BIT(3)
#define VDM_CTRL_IN_BITS_MASK		GENMASK(5, 4)
#define VDM_CTRL_IN_BITS_10B		(0x1U << 4)
#define VDM_CTRL_IN_COLOR_YUV		BIT(6)
#define VDM_CTRL_IN_EOTF		BIT(7)
#define VDM_CTRL_SDR_MASK		GENMASK(7, 0)
#define VDM_CTRL_SDR_V0_YUV10		(VDM_CTRL_IN_COLOR_YUV | VDM_CTRL_IN_BITS_10B | VDM_CTRL_EN)

#define VDP_VDM_YUV2RGB_CTRL		0x3500
#define VDM_YUV2RGB_EN			BIT(0)
#define VDM_YUV2RGB_V0_EN		BIT(1)
#define VDM_YUV2RGB_V1_EN		BIT(2)
#define VDM_GAMMA_V0_EN			BIT(8)
#define VDM_GAMMA_V1_EN			BIT(9)
#define VDM_YUV2RGB_CTRL_MASK		(VDM_YUV2RGB_EN | VDM_YUV2RGB_V0_EN | VDM_YUV2RGB_V1_EN | \
					 VDM_GAMMA_V0_EN | VDM_GAMMA_V1_EN)
#define VDP_VDM_IMAP0_YUV2RGB(i)	(0x3504U + (u32)(i) * 4U)
#define VDP_VDM_YUV2RGB_SCALE2P		0x354c
#define VDP_VDM_YUV2RGB_IN_DC0(i)	(0x3550U + (u32)(i) * 4U)
#define VDP_VDM_YUV2RGB_OUT_DC0(i)	(0x355cU + (u32)(i) * 4U)

#define VDP_VDM_RGB2LMS_CTRL		0x3600
#define VDM_RGB2LMS_EN			BIT(0)
#define VDP_VDM_IMAP_RGB2LMS(i)		(0x3604U + (u32)(i) * 4U)
#define VDP_VDM_RGB2LMS_SCALE2P		0x3628

#define VDP_CVM_CTRL			0x3900
#define CVM_CTRL_EN			BIT(0)
#define CVM_CTRL_SEL_MASK		BIT(1)
#define CVM_CTRL_VCVM_EN		BIT(2)
#define CVM_CTRL_VCVM_DENORM_EN		BIT(5)

#define VDP_VCVM_LMS2IPT_CTRL		0x3a00
#define VCVM_LMS2IPT_EN			BIT(0)
#define VDP_VCVM_IMAP_LMS2IPT(i)	(0x3a04U + (u32)(i) * 4U)
#define VDP_VCVM_LMS2IPT_SCALE2P	0x3a28
#define VDP_VDM_LMS2IPT_MIN		0x3a2c
#define VDP_VDM_LMS2IPT_MAX		0x3a30
#define VDP_VCVM_LMS2IPT_OUT_DC(i)	(0x3a34U + (u32)(i) * 4U)

#define VDP_GCVM_CTRL			0x3e00
#define VDP_GCVM_OMAP_RGB2YUV0		0x3e04

#define VDP_DM_HDR_MD_CTRL		0x3f08
#define DM_HDR_MD_EN			BIT(0)
#define VDP_HDR_CTRL			0x3f80
#define VDP_HDR_CTRL_EN			BIT(31)
#define VDP_HDR_REGUP			0x3f84

/* VDP G0 graphics plane registers (0xf8cc7000) */
#define VDP_G0_CTRL			0x7000
#define VDP_G0_UPD			0x7004
#define VDP_G0_ADDR			0x7010
#define VDP_G0_NADDR			0x7018
#define VDP_G0_STRIDE			0x701c
#define VDP_G0_IRESO			0x7020
#define VDP_G0_SFPOS			0x7024
#define VDP_G0_SMMU_BYPASS0		0x7028
#define VDP_G0_CBMPARA			0x7030
#define VDP_G0_CKEYMAX			0x7034
#define VDP_G0_CMASK_PALPHA		0x7038
#define VDP_G0_DFPOS			0x7080
#define VDP_G0_DLPOS			0x7084
#define VDP_G0_VFPOS			0x7088
#define VDP_G0_VLPOS			0x708c

#define G0_CTRL_IFMT_MASK		0x000000ffU
#define G0_CTRL_IFMT_RGB565		0x00000042U
#define G0_CTRL_IFMT_ARGB8888		0x00000068U
#define G0_CTRL_IFMT_ABGR8888		0x000000efU
#define G0_CTRL_CMP_MODE		BIT(21)
#define G0_CTRL_LOSSLESS_A		BIT(22)
#define G0_CTRL_LOSSLESS		BIT(23)
#define G0_CTRL_DCMP_EN			BIT(25)
#define G0_CTRL_MUTE_EN			BIT(28)
#define G0_CTRL_NOSEC_FLAG		BIT(30)
#define G0_CTRL_SURFACE_EN		BIT(31)

#define G0_SMMU_BYPASS_2D_3D		0x00000003U
#define G0_CBMPARA_OPAQUE_RGB		0x000001ffU
/* galpha=0xff [7:0], palpha_range=1 [8], palpha_en=1 [12], premult_en=1 [13] */
#define G0_CBMPARA_PREMULT_ALPHA	0x000031ffU

/* VDP GP0 graphics composer registers (0xf8cc8000) */
#define VDP_GP0_CTRL			0x8000
#define VDP_GP0_UPD			0x8004
#define VDP_GP0_ORESO			0x8008
#define VDP_GP0_IRESO			0x800c
#define VDP_GP0_GALPHA			0x8020
#define VDP_GP0_DFPOS			0x8100
#define VDP_GP0_DLPOS			0x8104
#define VDP_GP0_VFPOS			0x8108
#define VDP_GP0_VLPOS			0x810c
#define VDP_GP0_ZME_HSP			0x8140
#define VDP_GP0_ZME_VSP			0x814c
#define VDP_GP0_HCOEFAD			0x8010
#define VDP_GP0_VCOEFAD			0x8014
#define VDP_GP0_PARAUP			0x8018
#define VDP_GP0_ZME_HLOFFSET		0x8144
#define VDP_GP0_ZME_HCOFFSET		0x8148
#define VDP_GP0_ZME_VSR			0x8150
#define VDP_GP0_ZME_VOFFSET		0x8154
#define VDP_GP0_ZME_LTI			0x8160
#define VDP_GP0_ZME_CTI			0x8180
#define GP0_CTRL_MUTE_EN		BIT(30)
#define GP0_ZME_ENABLE_BIT		BIT(31)

/* VDP CBM mixer registers (MIXV0=0xb000, MIXG0=0xb200, CBM_MIX1=0xb400) */
#define VDP_CBM_BKG1			0xb400
#define VDP_CBM_MIX1			0xb408
#define VDP_MIXV0_BKG			0xb000
#define VDP_MIXV0_PRIO			0xb008
#define MIXV0_PRIO_NONE			0x00000000U
#define MIXV0_PRIO_V0_ONLY		0x00000001U

#define VDP_MIXG0_BKG			0xb200
#define VDP_MIXG0_BKG_ALPHA		0xb204
#define VDP_MIXG0_PRIO			0xb208

/* CBM_MIX1 layer IDs: 0=none, 1=VP0 (video), 2=GP0 (graphics) */
#define CBM_MIX1_VP0_ONLY		0x00000001U
#define CBM_MIX1_GP0_ONLY		0x00000002U
#define CBM_MIX1_VP0_UNDER_GP0		0x00000021U
/* 10-bit YUV444 studio black: Y=64 (0x040), Cb=512 (0x200), Cr=512 (0x200) */
#define CBM_BKG_YUV_BLACK		((0x040U << 20) | (0x200U << 10) | 0x200U)

/* Hi3798CV200 PERI_CRG211 VDP sub-layer / HDR / VDM / CVM clock & reset gate */
#define HISI_PERI_CRG_BASE		0xf8a22000UL
#define HISI_PERI_CRG_SIZE		0x1000UL
#define PERI_CRG211_OFFSET		0x034cU
#define PERI_CRG211_VDP_CLKS_EN		0x00727fffU
#define PERI_CRG211_VDP_HDR_SRST	0x00800000U

/* VDP DHD0 display timing generator (0xf8ccc000) */
#define VDP_DHD0_CTRL			0xc000
#define DHD0_CTRL_INTF_EN		BIT(31)

/* VDP SMMU global control (0xf8ccf000) */
#define VDP_SMMU_SCR			0xf000
#define SMMU_SCR_GLB_BYPASS		BIT(0)

#define VDP_STRIDE_ALIGN		16U
#define VDP_MAX_DDR_END			0x7bf00000ULL
#define VDP_VBLANK_NS			16666667LL	/* 60.00 Hz */
#define VDP_MIN_IRQ_GAP_NS		8000000LL	/* Deduplicate field/threshold pairs */
#define VDP_IRQ_TIMEOUT_NS		22000000LL

struct ct1105_vblank_clock {
	u64 last_irq_ns;
	u64 last_report_ns;
	bool last_report_from_timer;
};

/* Called under reg_lock. Only a physical IRQ can postpone the watchdog. */
static bool ct1105_vdp_vblank_tick(struct ct1105_vblank_clock *clock, u64 now,
				   bool from_irq)
{
	u64 min_gap = VDP_MIN_IRQ_GAP_NS;

	if (from_irq) {
		clock->last_irq_ns = now;
		/* A returning IRQ may be for the frame just reported by the timer. */
		if (clock->last_report_from_timer)
			min_gap = VDP_VBLANK_NS;
	} else if (clock->last_irq_ns && now - clock->last_irq_ns < VDP_IRQ_TIMEOUT_NS) {
		return false;
	}

	if (clock->last_report_ns && now - clock->last_report_ns < min_gap)
		return false;

	clock->last_report_ns = now;
	clock->last_report_from_timer = !from_irq;
	return true;
}

struct ct1105_vdp_device {
	struct drm_device drm;
	struct device *dev;
	void __iomem *regs;
	int irq;

	struct drm_plane primary;	/* G0 */
	struct drm_plane video;		/* V0 */
	struct drm_crtc crtc;		/* DHD0 */
	struct drm_encoder encoder;
	struct drm_connector connector;

	spinlock_t reg_lock;
	bool dhd0_hw_active;
	bool vblank_enabled;
	struct ct1105_vblank_clock vblank_clock;
	struct hrtimer vblank_timer;

	/* Staged per-commit state latched atomically in crtc_atomic_flush */
	bool g0_enabled;
	bool g0_has_alpha;
	bool g0_dirty;
	bool gp0_scaled;
	bool gp0_filter_ready;
	dma_addr_t gp0_filter_dma;
	u32 gp0_saved[9];
	bool v0_enabled;
	bool v0_dirty;
	bool v0_filter_ready;
	bool v0_coef_loaded;
	dma_addr_t v0_filter_dma;
};

/*
 * CV200 primary scaler. The horizontal bank is two 8x8 s16 arrays
 * followed by 48 bytes of DTI. Each of the 16 vertical phases has four
 * chroma and four luma taps, followed after the last phase by 96 bytes
 * of DTI. Both bank addresses must be aligned to 16 bytes.
 */
#define GP0_HORIZONTAL_BYTES		304U
#define GP0_VERTICAL_BYTES		352U
#define GP0_FILTER_BYTES		(GP0_HORIZONTAL_BYTES + GP0_VERTICAL_BYTES)
#define GP0_INPUT_WIDTH			1280U
#define GP0_INPUT_HEIGHT		720U
#define GP0_OUTPUT_WIDTH		1920U
#define GP0_OUTPUT_HEIGHT		1080U

static bool gp0_720p;
module_param(gp0_720p, bool, 0444);
MODULE_PARM_DESC(gp0_720p, "Allow a full 720p primary on the fixed 1080p output");

static struct page *gp0_filter_page;

/* A signed 10-bit Q9 coefficient can hold at most 511. Keep every
 * phase's DC gain exactly 512 by giving the adjacent tap the remainder.
 * The DTI banks remain zero and their enhancement stages are bypassed.
 */
static void ct1105_gp0_linear_filter(void *buffer)
{
	__le16 *h = buffer;
	__le16 *v = (void *)((u8 *)buffer + GP0_HORIZONTAL_BYTES);
	unsigned int phase, channel;

	memset(buffer, 0, GP0_FILTER_BYTES);
	for (phase = 0; phase < 8; phase++) {
		unsigned int right = max(1U, phase * 64U);

		for (channel = 0; channel < 2; channel++) {
			unsigned int tap = channel * 64 + phase * 8 + 3;

			h[tap] = cpu_to_le16(512U - right);
			h[tap + 1] = cpu_to_le16(right);
		}
	}
	for (phase = 0; phase < 16; phase++) {
		unsigned int right = max(1U, phase * 32U);

		for (channel = 0; channel < 2; channel++) {
			unsigned int tap = phase * 8 + channel * 4 + 1;

			v[tap] = cpu_to_le16(512U - right);
			v[tap + 1] = cpu_to_le16(right);
		}
	}
}

static inline struct ct1105_vdp_device *to_ct1105_vdp(struct drm_device *drm)
{
	return container_of(drm, struct ct1105_vdp_device, drm);
}

static inline u32 vdp_pack_reso(u32 w, u32 h)
{
	return (((h - 1U) & 0xfffU) << 12) | ((w - 1U) & 0xfffU);
}

static inline u32 vdp_pack_pos(u32 x, u32 y)
{
	return ((y & 0xfffU) << 12) | (x & 0xfffU);
}

static int ct1105_vdp_g0_ifmt(u32 fourcc, bool *has_alpha)
{
	switch (fourcc) {
	case DRM_FORMAT_ABGR8888:
		if (has_alpha)
			*has_alpha = true;
		return G0_CTRL_IFMT_ABGR8888;
	case DRM_FORMAT_XBGR8888:
		if (has_alpha)
			*has_alpha = false;
		return G0_CTRL_IFMT_ABGR8888;
	case DRM_FORMAT_ARGB8888:
		if (has_alpha)
			*has_alpha = true;
		return G0_CTRL_IFMT_ARGB8888;
	case DRM_FORMAT_XRGB8888:
		if (has_alpha)
			*has_alpha = false;
		return G0_CTRL_IFMT_ARGB8888;
	case DRM_FORMAT_RGB565:
		if (has_alpha)
			*has_alpha = false;
		return G0_CTRL_IFMT_RGB565;
	default:
		return -EINVAL;
	}
}

/* Only fields changed by the scaler are restored on return to bypass. */
struct ct1105_gp0_field {
	u16 reg;
	u32 mask;
	u32 scaled;
};

static const struct ct1105_gp0_field gp0_fields[] = {
	/* Standalone channel A: scaler before CSC. Keep unrelated muxes/FFC. */
	{ VDP_GP0_CTRL, 0x3333, 0x1203 },
	/* V-before-H, FIR including alpha, and the documented upscale mid filters. */
	{ VDP_GP0_ZME_HSP, GENMASK(31, 28) | GENMASK(26, 0),
	  GENMASK(31, 28) | GENMASK(26, 24) | (GP0_INPUT_WIDTH * (1U << 20) / GP0_OUTPUT_WIDTH) },
	{ VDP_GP0_ZME_VSP, GENMASK(31, 28) | GENMASK(26, 23),
	  GENMASK(31, 28) | GENMASK(24, 23) },
	{ VDP_GP0_ZME_VSR, GENMASK(15, 0), GP0_INPUT_HEIGHT * (1U << 12) / GP0_OUTPUT_HEIGHT },
	{ VDP_GP0_ZME_HLOFFSET, GENMASK(23, 0), 0 },
	{ VDP_GP0_ZME_HCOFFSET, GENMASK(23, 0), 0 },
	{ VDP_GP0_ZME_VOFFSET, U32_MAX, 0 },
	{ VDP_GP0_ZME_LTI, BIT(31), 0 },
	{ VDP_GP0_ZME_CTI, BIT(31), 0 },
};

static void ct1105_gp0_set_scaling(struct ct1105_vdp_device *vdp, bool scaled)
{
	unsigned int i;
	u32 value;

	if (scaled == vdp->gp0_scaled)
		return;

	/* Leave these addresses on our immutable page even on disable. A
	 * pending coefficient load must never see an inherited firmware address.
	 */
	if (scaled) {
		writel(lower_32_bits(vdp->gp0_filter_dma), vdp->regs + VDP_GP0_HCOEFAD);
		writel(lower_32_bits(vdp->gp0_filter_dma + GP0_HORIZONTAL_BYTES),
		       vdp->regs + VDP_GP0_VCOEFAD);
	}
	BUILD_BUG_ON(ARRAY_SIZE(gp0_fields) != ARRAY_SIZE(vdp->gp0_saved));
	for (i = 0; i < ARRAY_SIZE(gp0_fields); i++) {
		const struct ct1105_gp0_field *f = &gp0_fields[i];
		u32 current_value = readl(vdp->regs + f->reg);

		if (scaled) {
			vdp->gp0_saved[i] = current_value & f->mask;
			value = f->scaled;
		} else {
			value = vdp->gp0_saved[i];
			if (f->reg == VDP_GP0_ZME_HSP || f->reg == VDP_GP0_ZME_VSP)
				value &= ~GP0_ZME_ENABLE_BIT;
		}
		writel((current_value & ~f->mask) | value, vdp->regs + f->reg);
	}

	if (scaled) {
		/* Stock has separate H and V requests before the common GP0 regup. */
		dma_wmb();
		writel(readl(vdp->regs + VDP_GP0_PARAUP) | BIT(0), vdp->regs + VDP_GP0_PARAUP);
		writel(readl(vdp->regs + VDP_GP0_PARAUP) | BIT(1), vdp->regs + VDP_GP0_PARAUP);
	}
	vdp->gp0_scaled = scaled;
}

/* Match userspace coordinates before DRM clips or rounds a fractional crop. */
static bool ct1105_gp0_fixed_mode(const struct drm_plane_state *p,
				  const struct drm_display_mode *mode)
{
	return p->fb && p->fb->width == GP0_INPUT_WIDTH && p->fb->height == GP0_INPUT_HEIGHT &&
	       p->fb->modifier == DRM_FORMAT_MOD_LINEAR && !(p->fb->flags & DRM_MODE_FB_INTERLACED) &&
	       p->rotation == DRM_MODE_ROTATE_0 && !p->src_x && !p->src_y &&
	       p->src_w == (GP0_INPUT_WIDTH << 16) && p->src_h == (GP0_INPUT_HEIGHT << 16) &&
	       !p->crtc_x && !p->crtc_y && p->crtc_w == GP0_OUTPUT_WIDTH &&
	       p->crtc_h == GP0_OUTPUT_HEIGHT && mode->hdisplay == GP0_OUTPUT_WIDTH &&
	       mode->vdisplay == GP0_OUTPUT_HEIGHT &&
	       !(mode->flags & (DRM_MODE_FLAG_INTERLACE | DRM_MODE_FLAG_DBLSCAN));
}

static bool ct1105_gp0_buffer_fits(u64 base, u64 size, u32 offset, u32 pitch, u32 cpp)
{
	u64 row_bytes = (u64)GP0_INPUT_WIDTH * cpp;
	u64 bytes = (u64)(GP0_INPUT_HEIGHT - 1) * pitch + row_bytes;

	return cpp && pitch >= row_bytes && pitch <= 0xffffU * VDP_STRIDE_ALIGN &&
	       IS_ALIGNED(offset, VDP_STRIDE_ALIGN) && IS_ALIGNED(pitch, VDP_STRIDE_ALIGN) &&
	       base < VDP_MAX_DDR_END && size <= VDP_MAX_DDR_END - base &&
	       offset <= size && bytes <= size - offset;
}

/* ---------- Primary Plane (G0) ---------- */

static const u32 ct1105_vdp_g0_formats[] = {
	DRM_FORMAT_ABGR8888,
	DRM_FORMAT_XBGR8888,
	DRM_FORMAT_ARGB8888,
	DRM_FORMAT_XRGB8888,
	DRM_FORMAT_RGB565,
};

static int ct1105_vdp_g0_atomic_check(struct drm_plane *plane,
				      struct drm_atomic_state *state)
{
	struct drm_plane_state *new_state = drm_atomic_get_new_plane_state(state, plane);
	struct drm_crtc_state *crtc_state;
	struct drm_framebuffer *fb = new_state->fb;
	struct drm_gem_dma_object *dma_obj;
	u32 src_w, src_h;
	bool scaled;
	int ret;

	if (!new_state->crtc || !fb)
		return 0;

	if (ct1105_vdp_g0_ifmt(fb->format->format, NULL) < 0)
		return -EINVAL;

	if ((fb->pitches[0] % VDP_STRIDE_ALIGN) != 0)
		return -EINVAL;

	crtc_state = drm_atomic_get_new_crtc_state(state, new_state->crtc);
	if (!crtc_state)
		return -EINVAL;

	scaled = ct1105_gp0_fixed_mode(new_state, &crtc_state->adjusted_mode);
	if (scaled && !to_ct1105_vdp(plane->dev)->gp0_filter_ready)
		return -EINVAL;

	ret = drm_atomic_helper_check_plane_state(new_state, crtc_state,
						  scaled ? DRM_PLANE_NO_SCALING / 2 : DRM_PLANE_NO_SCALING,
						  DRM_PLANE_NO_SCALING,
						  false, true);
	if (ret)
		return ret;

	if (!new_state->visible)
		return 0;

	src_w = drm_rect_width(&new_state->src) >> 16;
	src_h = drm_rect_height(&new_state->src) >> 16;
	if (src_w < 64 || src_h < 64)
		return -EINVAL;

	dma_obj = drm_fb_dma_get_gem_obj(fb, 0);
	if (!dma_obj || (dma_obj->dma_addr & 0xfULL) ||
	    (u64)dma_obj->dma_addr + dma_obj->base.size > VDP_MAX_DDR_END)
		return -EINVAL;

	if (scaled && !ct1105_gp0_buffer_fits(dma_obj->dma_addr, dma_obj->base.size,
					      fb->offsets[0], fb->pitches[0], fb->format->cpp[0]))
		return -EINVAL;

	return 0;
}

static void ct1105_vdp_g0_atomic_update(struct drm_plane *plane,
					struct drm_atomic_state *state)
{
	struct ct1105_vdp_device *vdp = to_ct1105_vdp(plane->dev);
	struct drm_plane_state *new_state = drm_atomic_get_new_plane_state(state, plane);
	struct drm_framebuffer *fb = new_state->fb;
	dma_addr_t paddr;
	bool has_alpha = false, scaled;
	int ifmt;
	u32 src_w, src_h, dst_x, dst_y, dst_w, dst_h, crtc_w, crtc_h;
	u32 g0_ctrl, g0_stride, gp0_ctrl, target_reso;
	unsigned long flags;

	if (!fb || !new_state->visible || !new_state->crtc)
		return;

	ifmt = ct1105_vdp_g0_ifmt(fb->format->format, &has_alpha);
	if (ifmt < 0)
		return;

	paddr = drm_fb_dma_get_gem_addr(fb, new_state, 0);
	paddr = ALIGN_DOWN(paddr, VDP_STRIDE_ALIGN);

	src_w = drm_rect_width(&new_state->src) >> 16;
	src_h = drm_rect_height(&new_state->src) >> 16;
	dst_x = max(0, new_state->dst.x1);
	dst_y = max(0, new_state->dst.y1);
	dst_w = drm_rect_width(&new_state->dst);
	dst_h = drm_rect_height(&new_state->dst);
	crtc_w = new_state->crtc->state->adjusted_mode.hdisplay;
	crtc_h = new_state->crtc->state->adjusted_mode.vdisplay;
	target_reso = vdp_pack_reso(crtc_w, crtc_h);
	scaled = ct1105_gp0_fixed_mode(new_state, &new_state->crtc->state->adjusted_mode);
	if (scaled) {
		/* G0 is positioned in GP0 input space. Only GP0 expands to DHD0. */
		dst_w = src_w;
		dst_h = src_h;
	}

	spin_lock_irqsave(&vdp->reg_lock, flags);
	vdp->g0_enabled = true;
	vdp->g0_has_alpha = has_alpha;
	vdp->g0_dirty = true;

	if (vdp->dhd0_hw_active) {
		writel(readl(vdp->regs + VDP_G0_SMMU_BYPASS0) | G0_SMMU_BYPASS_2D_3D,
		       vdp->regs + VDP_G0_SMMU_BYPASS0);
		writel((u32)paddr, vdp->regs + VDP_G0_ADDR);
		writel((u32)paddr, vdp->regs + VDP_G0_NADDR);

		g0_stride = readl(vdp->regs + VDP_G0_STRIDE);
		writel((g0_stride & ~0xffffU) | (fb->pitches[0] / VDP_STRIDE_ALIGN),
		       vdp->regs + VDP_G0_STRIDE);

		writel(0, vdp->regs + VDP_G0_SFPOS);
		writel(vdp_pack_reso(src_w, src_h), vdp->regs + VDP_G0_IRESO);
		writel(vdp_pack_pos(dst_x, dst_y), vdp->regs + VDP_G0_DFPOS);
		writel(vdp_pack_pos(dst_x + dst_w - 1U, dst_y + dst_h - 1U),
		       vdp->regs + VDP_G0_DLPOS);
		writel(vdp_pack_pos(dst_x, dst_y), vdp->regs + VDP_G0_VFPOS);
		writel(vdp_pack_pos(dst_x + dst_w - 1U, dst_y + dst_h - 1U),
		       vdp->regs + VDP_G0_VLPOS);

		g0_ctrl = readl(vdp->regs + VDP_G0_CTRL);
		g0_ctrl &= ~(G0_CTRL_IFMT_MASK | G0_CTRL_CMP_MODE | G0_CTRL_LOSSLESS_A |
			     G0_CTRL_LOSSLESS | G0_CTRL_DCMP_EN | G0_CTRL_MUTE_EN);
		g0_ctrl |= (u32)ifmt | G0_CTRL_NOSEC_FLAG | G0_CTRL_SURFACE_EN;
		writel(g0_ctrl, vdp->regs + VDP_G0_CTRL);

		writel(scaled ? vdp_pack_reso(src_w, src_h) : target_reso,
		       vdp->regs + VDP_GP0_IRESO);
		writel(target_reso, vdp->regs + VDP_GP0_ORESO);
		writel(0, vdp->regs + VDP_GP0_DFPOS);
		writel(target_reso, vdp->regs + VDP_GP0_DLPOS);
		writel(0, vdp->regs + VDP_GP0_VFPOS);
		writel(target_reso, vdp->regs + VDP_GP0_VLPOS);
		ct1105_gp0_set_scaling(vdp, scaled);
		if (!scaled) {
			writel(readl(vdp->regs + VDP_GP0_ZME_HSP) & ~GP0_ZME_ENABLE_BIT,
			       vdp->regs + VDP_GP0_ZME_HSP);
			writel(readl(vdp->regs + VDP_GP0_ZME_VSP) & ~GP0_ZME_ENABLE_BIT,
			       vdp->regs + VDP_GP0_ZME_VSP);
		}
		writel(0xffU, vdp->regs + VDP_GP0_GALPHA);
		gp0_ctrl = readl(vdp->regs + VDP_GP0_CTRL) & ~GP0_CTRL_MUTE_EN;
		writel(gp0_ctrl, vdp->regs + VDP_GP0_CTRL);
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);
}

static void ct1105_vdp_g0_atomic_disable(struct drm_plane *plane,
					 struct drm_atomic_state *state)
{
	struct ct1105_vdp_device *vdp = to_ct1105_vdp(plane->dev);
	unsigned long flags;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	vdp->g0_enabled = false;
	vdp->g0_has_alpha = false;
	vdp->g0_dirty = true;
	if (vdp->dhd0_hw_active) {
		u32 g0_ctrl = readl(vdp->regs + VDP_G0_CTRL) & ~G0_CTRL_SURFACE_EN;

		writel(g0_ctrl, vdp->regs + VDP_G0_CTRL);
		if (vdp->gp0_scaled) {
			ct1105_gp0_set_scaling(vdp, false);
			writel(vdp_pack_reso(GP0_OUTPUT_WIDTH, GP0_OUTPUT_HEIGHT),
			       vdp->regs + VDP_GP0_IRESO);
		}
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);
}

static const struct drm_plane_helper_funcs ct1105_vdp_g0_helper_funcs = {
	.atomic_check	= ct1105_vdp_g0_atomic_check,
	.atomic_update	= ct1105_vdp_g0_atomic_update,
	.atomic_disable	= ct1105_vdp_g0_atomic_disable,
};

/* ---------- Hardware Video Underlay Plane (V0 -> VP0) ---------- */

static int v0_csc_mode = 1;
static int v0_ifir_mode = 3;
static bool v0_uv_invert;

/*
 * Stock HiSilicon PQ_MNG_GetCSCModeCoef Q10 (scale2p=10, 1024=1.0) matrices
 * verified at 0xa056c244..0xa056c428 in mmcblk0p18.analysis.elf:
 *   - Mode 6: YCbCr Limited -> YCbCr Limited identity (709->709 or 601->601)
 *   - Mode 5: YCbCr 601 Limited -> YCbCr 709 Limited (SD video on 709 CBM)
 *   - Mode 4: YCbCr 709 Limited -> YCbCr 601 Limited (HD video on 601 CBM)
 *   - Mode 1: YCbCr 709 Limited -> RGB Full
 */
static const s16 ct1105_vdm_csc_identity[9] = {
	1024,    0,    0,
	   0, 1024,    0,
	   0,    0, 1024,
};

static const s16 ct1105_vdm_csc_601_to_709[9] = {
	1024, -118, -213,
	   0, 1043,  117,
	   0,   77, 1050,
};

static const s16 ct1105_vdm_csc_709_to_601[9] = {
	1024,  102,  196,
	   0, 1014, -113,
	   0,  -74, 1007,
};

static const s16 ct1105_vdm_csc_709_to_rgb[9] = {
	1192,    0, 1836,
	1192, -218, -547,
	1192, 2166,    0,
};

static inline void vdp_write_low16(void __iomem *addr, u16 val)
{
	writel((readl(addr) & 0xffff0000U) | val, addr);
}

static void ct1105_vdp_v0_program_hdr_pipe(struct ct1105_vdp_device *vdp, u32 src_h)
{
	static const u32 in_dc_14b[3] = {
		(u32)(-64 * 16) & 0x3fffU,
		(u32)(-512 * 16) & 0x3fffU,
		(u32)(-512 * 16) & 0x3fffU,
	};
	static const u32 out_dc_yuv[3] = {
		(u32)(-(64 * 16384)),
		(u32)(-(512 * 16384)),
		(u32)(-(512 * 16384)),
	};
	static const u32 out_dc_zero[3] = { 0, 0, 0 };
	const s16 *csc = ct1105_vdm_csc_identity;
	const u32 *out_dc = out_dc_yuv;
	unsigned int i;

	/* Ensure HDR10/Dolby metadata & top-level HDR tone-mapper stay off in SDR */
	writel(readl(vdp->regs + VDP_HDR_CTRL) & ~VDP_HDR_CTRL_EN,
	       vdp->regs + VDP_HDR_CTRL);
	writel(readl(vdp->regs + VDP_DM_HDR_MD_CTRL) & ~DM_HDR_MD_EN,
	       vdp->regs + VDP_DM_HDR_MD_CTRL);

	if (v0_csc_mode <= 0) {
		writel(readl(vdp->regs + VDP_VDM_CTRL) & ~VDM_CTRL_SDR_MASK,
		       vdp->regs + VDP_VDM_CTRL);
		writel(readl(vdp->regs + VDP_VDM_YUV2RGB_CTRL) & ~VDM_YUV2RGB_CTRL_MASK,
		       vdp->regs + VDP_VDM_YUV2RGB_CTRL);
		writel(readl(vdp->regs + VDP_CVM_CTRL) &
		       ~(CVM_CTRL_SEL_MASK | CVM_CTRL_VCVM_EN | CVM_CTRL_VCVM_DENORM_EN),
		       vdp->regs + VDP_CVM_CTRL);
		return;
	}

	if (v0_csc_mode == 1) {
		/*
		 * Auto-match CBM YCbCr space configured by Fastboot on GCvm:
		 * GCvm c00 == 264/306 means BT.601 CBM; 188/218 (default) means BT.709 CBM.
		 */
		s16 gcvm_c00 = (s16)(readl(vdp->regs + VDP_GCVM_OMAP_RGB2YUV0) & 0xffffU);
		bool cbm_is_601 = (gcvm_c00 >= 250 && gcvm_c00 <= 320);

		if (cbm_is_601)
			csc = (src_h >= 720U) ? ct1105_vdm_csc_709_to_601 : ct1105_vdm_csc_identity;
		else
			csc = (src_h < 720U) ? ct1105_vdm_csc_601_to_709 : ct1105_vdm_csc_identity;
	} else if (v0_csc_mode == 3) {
		csc = ct1105_vdm_csc_709_to_601;
	} else if (v0_csc_mode == 4) {
		csc = ct1105_vdm_csc_709_to_rgb;
		out_dc = out_dc_zero;
	} else if (v0_csc_mode == 5) {
		csc = ct1105_vdm_csc_601_to_709;
	}

	/* 1. VDM input stage: 10-bit YUV input, linear degamma/gamma/norm bypassed */
	writel((readl(vdp->regs + VDP_VDM_CTRL) & ~VDM_CTRL_SDR_MASK) | VDM_CTRL_SDR_V0_YUV10,
	       vdp->regs + VDP_VDM_CTRL);
	writel((readl(vdp->regs + VDP_VDM_YUV2RGB_CTRL) & ~VDM_YUV2RGB_CTRL_MASK) |
	       VDM_YUV2RGB_EN | VDM_YUV2RGB_V0_EN,
	       vdp->regs + VDP_VDM_YUV2RGB_CTRL);
	for (i = 0; i < 9; i++)
		vdp_write_low16(vdp->regs + VDP_VDM_IMAP0_YUV2RGB(i), (u16)csc[i]);
	writel((readl(vdp->regs + VDP_VDM_YUV2RGB_SCALE2P) & ~0x1fU) | 10U,
	       vdp->regs + VDP_VDM_YUV2RGB_SCALE2P);
	for (i = 0; i < 3; i++) {
		writel((readl(vdp->regs + VDP_VDM_YUV2RGB_IN_DC0(i)) & ~0x3fffU) | in_dc_14b[i],
		       vdp->regs + VDP_VDM_YUV2RGB_IN_DC0(i));
		writel(out_dc[i], vdp->regs + VDP_VDM_YUV2RGB_OUT_DC0(i));
	}

	/* 2. VDM RGB2LMS stage: 3x3 identity, scale2p=0 (matches VDP_DRV_SetVidLayer) */
	for (i = 0; i < 9; i++)
		vdp_write_low16(vdp->regs + VDP_VDM_IMAP_RGB2LMS(i),
				(i == 0 || i == 4 || i == 8) ? 1U : 0U);
	writel(readl(vdp->regs + VDP_VDM_RGB2LMS_SCALE2P) & ~0x1fU,
	       vdp->regs + VDP_VDM_RGB2LMS_SCALE2P);
	writel(readl(vdp->regs + VDP_VDM_RGB2LMS_CTRL) | VDM_RGB2LMS_EN,
	       vdp->regs + VDP_VDM_RGB2LMS_CTRL);

	/* 3. CVM & VCVM LMS2IPT output stage: diagonal 16384, scale2p=47, clamp [0, 0x7fff] */
	writel(readl(vdp->regs + VDP_CVM_CTRL) &
	       ~(CVM_CTRL_SEL_MASK | CVM_CTRL_VCVM_EN | CVM_CTRL_VCVM_DENORM_EN),
	       vdp->regs + VDP_CVM_CTRL);
	writel(readl(vdp->regs + VDP_VCVM_LMS2IPT_CTRL) | VCVM_LMS2IPT_EN,
	       vdp->regs + VDP_VCVM_LMS2IPT_CTRL);
	for (i = 0; i < 9; i++)
		vdp_write_low16(vdp->regs + VDP_VCVM_IMAP_LMS2IPT(i),
				(i == 0 || i == 4 || i == 8) ? 16384U : 0U);
	writel((readl(vdp->regs + VDP_VCVM_LMS2IPT_SCALE2P) & ~0x3fU) | 47U,
	       vdp->regs + VDP_VCVM_LMS2IPT_SCALE2P);
	vdp_write_low16(vdp->regs + VDP_VDM_LMS2IPT_MIN, 0x0000U);
	vdp_write_low16(vdp->regs + VDP_VDM_LMS2IPT_MAX, 0x7fffU);
	for (i = 0; i < 3; i++)
		writel(0, vdp->regs + VDP_VCVM_LMS2IPT_OUT_DC(i));
}

#define V0_HL_OFFSET			0x000U
#define V0_HC_OFFSET			0x100U
#define V0_VL_OFFSET			0x200U
#define V0_VC_OFFSET			0x300U
#define V0_FILTER_BYTES			0x400U
#define V0_ZME_PHASES			18U

static struct page *v0_filter_page;

/*
 * Pack multiples of 12 signed 10-bit Q9 filter taps into 128-bit DDR bursts
 * (120 packed bits [119:0], upper 8 bits [127:120] zeroed), matching stock
 * DRV_VDP_TranlateZoomCoef @ 0xa05cfb18.
 */
static void ct1105_v0_pack_10bit_bursts(void *dst, const s16 *src,
					unsigned int count)
{
	u8 *out = dst;
	unsigned int i, j;

	for (i = 0; i < count; i += 12U, out += 16U) {
		u64 lo = 0, hi = 0, w0, w1;

		for (j = 0; j < 6U; j++)
			lo |= (u64)((u16)src[i + j] & 0x3ffU) << (j * 10U);
		for (j = 0; j < 6U; j++)
			hi |= (u64)((u16)src[i + 6U + j] & 0x3ffU) << (j * 10U);

		w0 = lo | (hi << 60U);
		w1 = hi >> 4U;
		for (j = 0; j < 8U; j++) {
			out[j] = (u8)(w0 >> (j * 8U));
			out[8U + j] = (u8)(w1 >> (j * 8U));
		}
	}
}

static void ct1105_v0_build_linear_taps(s16 *taps, unsigned int ntaps)
{
	unsigned int center = (ntaps / 2U) - 1U;
	unsigned int phase;

	memset(taps, 0, ntaps * V0_ZME_PHASES * sizeof(*taps));
	for (phase = 0; phase < V0_ZME_PHASES; phase++) {
		unsigned int p = (phase < 16U) ? phase : 0U;
		unsigned int right = max(1U, p * 32U);
		s16 *row = taps + phase * ntaps;

		row[center] = (s16)(512U - right);
		row[center + 1U] = (s16)right;
	}
}

/*
 * Populate all four V0 ZME polyphase FIR banks (HL: 8x18, HC: 4x18, VL: 6x18,
 * VC: 4x18) with DC-exact (sum=512) 2-tap linear interpolation coefficients.
 */
static void ct1105_v0_linear_filter(void *buffer)
{
	s16 raw[8 * V0_ZME_PHASES];

	memset(buffer, 0, V0_FILTER_BYTES);

	ct1105_v0_build_linear_taps(raw, 8U);
	ct1105_v0_pack_10bit_bursts((u8 *)buffer + V0_HL_OFFSET, raw, 8U * V0_ZME_PHASES);

	ct1105_v0_build_linear_taps(raw, 4U);
	ct1105_v0_pack_10bit_bursts((u8 *)buffer + V0_HC_OFFSET, raw, 4U * V0_ZME_PHASES);
	ct1105_v0_pack_10bit_bursts((u8 *)buffer + V0_VC_OFFSET, raw, 4U * V0_ZME_PHASES);

	ct1105_v0_build_linear_taps(raw, 6U);
	ct1105_v0_pack_10bit_bursts((u8 *)buffer + V0_VL_OFFSET, raw, 6U * V0_ZME_PHASES);
}

static const u32 ct1105_vdp_v0_formats[] = {
	DRM_FORMAT_NV12,
	DRM_FORMAT_NV21,
};

static int ct1105_vdp_v0_atomic_check(struct drm_plane *plane,
				      struct drm_atomic_state *state)
{
	struct drm_plane_state *new_state = drm_atomic_get_new_plane_state(state, plane);
	struct drm_crtc_state *crtc_state;
	struct drm_framebuffer *fb = new_state->fb;
	struct drm_gem_dma_object *y_obj, *uv_obj;
	u32 src_w, src_h, dst_w, dst_h;
	int ret;

	if (!new_state->crtc || !fb)
		return 0;

	if (fb->format->format != DRM_FORMAT_NV12 &&
	    fb->format->format != DRM_FORMAT_NV21)
		return -EINVAL;

	if ((fb->pitches[0] & 0xfU) || (fb->pitches[1] & 0xfU) ||
	    fb->pitches[0] > 0xffffU || fb->pitches[1] > 0xffffU)
		return -EINVAL;

	crtc_state = drm_atomic_get_new_crtc_state(state, new_state->crtc);
	if (!crtc_state)
		return -EINVAL;

	/* Allow 1/8x downscale up to 16x upscale via VDP V0 hardware ZME */
	ret = drm_atomic_helper_check_plane_state(new_state, crtc_state,
						  DRM_PLANE_NO_SCALING / 16,
						  DRM_PLANE_NO_SCALING * 8,
						  true, true);
	if (ret)
		return ret;

	if (!new_state->visible)
		return 0;

	src_w = (drm_rect_width(&new_state->src) >> 16) & ~1U;
	src_h = (drm_rect_height(&new_state->src) >> 16) & ~1U;
	dst_w = drm_rect_width(&new_state->dst) & ~1U;
	dst_h = drm_rect_height(&new_state->dst) & ~1U;
	if (src_w < 64 || src_h < 64 || dst_w < 64 || dst_h < 64)
		return -EINVAL;

	y_obj = drm_fb_dma_get_gem_obj(fb, 0);
	uv_obj = drm_fb_dma_get_gem_obj(fb, 1);
	if (!y_obj || !uv_obj)
		return -EINVAL;

	if ((y_obj->dma_addr & 0xfULL) || (uv_obj->dma_addr & 0xfULL) ||
	    (u64)y_obj->dma_addr + y_obj->base.size > VDP_MAX_DDR_END ||
	    (u64)uv_obj->dma_addr + uv_obj->base.size > VDP_MAX_DDR_END)
		return -EINVAL;

	return 0;
}

static void ct1105_vdp_v0_atomic_update(struct drm_plane *plane,
					struct drm_atomic_state *state)
{
	struct ct1105_vdp_device *vdp = to_ct1105_vdp(plane->dev);
	struct drm_plane_state *new_state = drm_atomic_get_new_plane_state(state, plane);
	struct drm_framebuffer *fb = new_state->fb;
	dma_addr_t y_addr, uv_addr;
	u32 src_x, src_y, src_w, src_h, crop_x, ver_draw, zme_in_h;
	u32 dst_x, dst_y, dst_w, dst_h, crtc_w, crtc_h;
	u32 hratio, vratio, zme_hsp, zme_vsp, v0_ctrl, vp0_ctrl, crtc_reso;
	u32 dst_first, dst_last;
	unsigned long flags;

	if (!fb || !new_state->visible || !new_state->crtc)
		return;

	src_x = (new_state->src.x1 >> 16) & ~1U;
	src_y = (new_state->src.y1 >> 16) & ~1U;
	src_w = (drm_rect_width(&new_state->src) >> 16) & ~1U;
	src_h = (drm_rect_height(&new_state->src) >> 16) & ~1U;

	dst_x = max(0, new_state->dst.x1) & ~1U;
	dst_y = max(0, new_state->dst.y1) & ~1U;
	dst_w = drm_rect_width(&new_state->dst) & ~1U;
	dst_h = drm_rect_height(&new_state->dst) & ~1U;
	crtc_w = new_state->crtc->state->adjusted_mode.hdisplay;
	crtc_h = new_state->crtc->state->adjusted_mode.vdisplay;
	if (dst_x + dst_w > crtc_w)
		dst_w = (crtc_w - dst_x) & ~1U;
	if (dst_y + dst_h > crtc_h)
		dst_h = (crtc_h - dst_y) & ~1U;
	if (src_w < 64 || src_h < 64 || dst_w < 64 || dst_h < 64)
		return;

	/*
	 * Hi3798CV200 V0 runs V-ZME before H-ZME (HFIR_ORDER=1) at full source
	 * width, so single-stage vertical ZME is bounded to <= 3x downscale.
	 * Match PQ_HAL_GetVdpZmeStrategy + VDP_DRV_SetVidCrop by pre-decimating
	 * vertical DMA reads (1/2, 1/4, 1/8) via VDP_V0_DRAW_MODE (0x0848).
	 */
	if (src_h > dst_h * 12U)
		ver_draw = 3U;
	else if (src_h > dst_h * 6U)
		ver_draw = 2U;
	else if (src_h > dst_h * 3U)
		ver_draw = 1U;
	else
		ver_draw = 0U;

	src_h = (u32)ALIGN_DOWN(src_h, 2U << ver_draw);
	zme_in_h = src_h >> ver_draw;
	if (zme_in_h < 32U)
		return;

	/* Obtain physical addresses adjusted for 16-byte DMA alignment + sub-16px crop_x */
	y_addr = drm_fb_dma_get_gem_obj(fb, 0)->dma_addr + fb->offsets[0] +
		 (size_t)src_y * fb->pitches[0] + src_x;
	uv_addr = drm_fb_dma_get_gem_obj(fb, 1)->dma_addr + fb->offsets[1] +
		  (size_t)(src_y / 2U) * fb->pitches[1] + src_x;
	crop_x = (u32)(y_addr & (VDP_STRIDE_ALIGN - 1U)) & ~1U;
	y_addr = ALIGN_DOWN(y_addr, VDP_STRIDE_ALIGN);
	uv_addr = ALIGN_DOWN(uv_addr, VDP_STRIDE_ALIGN);

	hratio = (u32)div_u64((u64)src_w << 20, dst_w) & V0_ZME_HSP_HRATIO_MASK;
	vratio = ((zme_in_h << 12) / dst_h) & 0xffffU;
	crtc_reso = vdp_pack_reso(crtc_w, crtc_h);
	dst_first = vdp_pack_pos(dst_x, dst_y);
	dst_last = vdp_pack_pos(dst_x + dst_w - 1U, dst_y + dst_h - 1U);

	/*
	 * Configure V0 ZME (V-before-H, hfir_order=1) matching VDP_DRV_SetVidZme:
	 * unconditionally enable luma+chroma ZME stages so SP420->SP422 chroma
	 * conversion always runs, and load DC-unity DDR FIR banks when scaling.
	 */
	zme_hsp = V0_ZME_HSP_HFIR_ORDER | V0_ZME_HSP_HLMSC_EN |
		  V0_ZME_HSP_HCHMSC_EN | hratio;
	if (src_w != dst_w && vdp->v0_filter_ready)
		zme_hsp |= V0_ZME_HSP_HLFIR_EN | V0_ZME_HSP_HCFIR_EN;

	zme_vsp = V0_ZME_VSP_IN_FMT_SP420 | V0_ZME_VSP_OUT_FMT_SP422 |
		  V0_ZME_VSP_VLMSC_EN | V0_ZME_VSP_VCHMSC_EN;
	if (vdp->v0_filter_ready)
		zme_vsp |= V0_ZME_VSP_VCFIR_EN;
	if (zme_in_h != dst_h && vdp->v0_filter_ready)
		zme_vsp |= V0_ZME_VSP_VLFIR_EN;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	vdp->v0_enabled = true;
	vdp->v0_dirty = true;

	if (vdp->dhd0_hw_active) {
		/* Bypass all 16 luma + 16 chroma SMMU regions on V0 */
		writel(0xffffffffU, vdp->regs + VDP_V0_SMMU_BYPASS);
		writel(0, vdp->regs + VDP_V0_DCMP_CTRL);

		/* Keep V0 HIPP CSC disabled: CBM mixes natively in 10-bit YUV444 */
		writel(readl(vdp->regs + VDP_V0_HIPP_CSC_CTRL) & ~V0_HIPP_CSC_EN,
		       vdp->regs + VDP_V0_HIPP_CSC_CTRL);

		/* Bypass secondary ZME2 stage on V0 (matches VDP_DRV_SetVidZme2(0, false)) */
		writel(0x00100000U, vdp->regs + VDP_V0_ZME2_HSP);
		writel(0, vdp->regs + VDP_V0_ZME2_HLOFFSET);
		writel(0, vdp->regs + VDP_V0_ZME2_HCOFFSET);
		writel(0, vdp->regs + VDP_V0_ZME2_VSP);
		writel(0x00001000U, vdp->regs + VDP_V0_ZME2_VSR);
		writel(0, vdp->regs + VDP_V0_ZME2_VLOFFSET);
		writel(0, vdp->regs + VDP_V0_ZME2_VCOFFSET);

		if (vdp->v0_filter_ready && !vdp->v0_coef_loaded) {
			u32 base = lower_32_bits(vdp->v0_filter_dma);

			writel(base + V0_HL_OFFSET, vdp->regs + VDP_V0_HLCOEFAD);
			writel(base + V0_HC_OFFSET, vdp->regs + VDP_V0_HCCOEFAD);
			writel(base + V0_VL_OFFSET, vdp->regs + VDP_V0_VLCOEFAD);
			writel(base + V0_VC_OFFSET, vdp->regs + VDP_V0_VCCOEFAD);
			dma_wmb();
			writel(readl(vdp->regs + VDP_V0_PARAUP) | V0_PARAUP_ZME_ALL,
			       vdp->regs + VDP_V0_PARAUP);
			vdp->v0_coef_loaded = true;
		}

		/* Plane physical addresses & byte strides (verified in VDP_VID_SetLayerAddr) */
		writel((u32)y_addr, vdp->regs + VDP_V0_P0LADDR);
		writel((u32)uv_addr, vdp->regs + VDP_V0_P0CADDR);
		writel(((fb->pitches[1] & 0xffffU) << 16) | (fb->pitches[0] & 0xffffU),
		       vdp->regs + VDP_V0_P0STRIDE);

		/* Source draw-mode, crop ([11:0]=x, [23:12]=x+w-1), output reso, display pos, YUV black bkg */
		writel((readl(vdp->regs + VDP_V0_DRAW_MODE) & ~V0_DRAW_MODE_MASK) |
		       (ver_draw << 2) | ver_draw,
		       vdp->regs + VDP_V0_DRAW_MODE);
		writel(vdp_pack_reso(crop_x + src_w, zme_in_h), vdp->regs + VDP_V0_IRESO);
		writel((((crop_x + src_w - 1U) & 0xfffU) << 12) | (crop_x & 0xfffU),
		       vdp->regs + VDP_V0_CROP);
		writel(vdp_pack_reso(dst_w, dst_h), vdp->regs + VDP_V0_ORESO);
		writel(dst_first, vdp->regs + VDP_V0_DFPOS);
		writel(dst_last, vdp->regs + VDP_V0_DLPOS);
		writel(dst_first, vdp->regs + VDP_V0_VFPOS);
		writel(dst_last, vdp->regs + VDP_V0_VLPOS);
		writel(CBM_BKG_YUV_BLACK, vdp->regs + VDP_V0_BK);
		writel((readl(vdp->regs + VDP_V0_BK_ALPHA) & ~0xffU) | 0xffU,
		       vdp->regs + VDP_V0_BK_ALPHA);

		/* Hardware ZME ratios & phase=0 */
		writel(0, vdp->regs + VDP_V0_ZME_HLOFFSET);
		writel(0, vdp->regs + VDP_V0_ZME_HCOFFSET);
		writel(0, vdp->regs + VDP_V0_ZME_VLOFFSET);
		writel(0, vdp->regs + VDP_V0_ZME_VCOFFSET);
		writel(zme_hsp, vdp->regs + VDP_V0_ZME_HSP);
		writel((readl(vdp->regs + VDP_V0_ZME_VSP) &
			~(V0_ZME_VSP_FMT_MASK | V0_ZME_VSP_VCFIR_EN |
			  V0_ZME_VSP_VLFIR_EN | V0_ZME_VSP_VTAP_REDUCE |
			  V0_ZME_VSP_VCHMSC_EN | V0_ZME_VSP_VLMSC_EN)) | zme_vsp,
		       vdp->regs + VDP_V0_ZME_VSP);
		writel((readl(vdp->regs + VDP_V0_ZME_VSR) & ~0xffffU) | vratio,
		       vdp->regs + VDP_V0_ZME_VSR);

		/* Enable V0 surface: 8-bit linear progressive SP420, IFIR 422->444, non-secure DDR */
		v0_ctrl = readl(vdp->regs + VDP_V0_CTRL);
		v0_ctrl &= ~(V0_CTRL_IFMT_MASK | V0_CTRL_TILE_EN | V0_CTRL_UVORDER_NV12 |
			     V0_CTRL_READ_MODE_MASK | V0_CTRL_IFIR_MODE_MASK |
			     V0_CTRL_MUTE_EN | V0_CTRL_DATA_WIDTH_MASK);
		v0_ctrl |= V0_CTRL_IFMT_SP420 | V0_CTRL_NOSEC_FLAG | V0_CTRL_SURFACE_EN |
			   (((u32)v0_ifir_mode & 0x3U) << V0_CTRL_IFIR_MODE_SHIFT);
		if ((fb->format->format == DRM_FORMAT_NV12) ^ v0_uv_invert)
			v0_ctrl |= V0_CTRL_UVORDER_NV12;
		writel(v0_ctrl, vdp->regs + VDP_V0_CTRL);

		/* Program VDM -> VCVM SDR video color pipe matching Fastboot's active CVM/GCvm */
		ct1105_vdp_v0_program_hdr_pipe(vdp, src_h);

		/* Configure VP0 full-frame pass-through to CBM */
		writel(crtc_reso, vdp->regs + VDP_VP0_IRESO);
		writel(0, vdp->regs + VDP_VP0_DFPOS);
		writel(crtc_reso, vdp->regs + VDP_VP0_DLPOS);
		writel(0, vdp->regs + VDP_VP0_VFPOS);
		writel(crtc_reso, vdp->regs + VDP_VP0_VLPOS);
		writel((readl(vdp->regs + VDP_VP0_GALPHA) & ~0xffU) | 0xffU,
		       vdp->regs + VDP_VP0_GALPHA);
		writel((readl(vdp->regs + VDP_VP0_PARAGALPHA) & ~0xffU) | 0xffU,
		       vdp->regs + VDP_VP0_PARAGALPHA);
		vp0_ctrl = readl(vdp->regs + VDP_VP0_CTRL) & ~VP0_CTRL_MUTE_EN;
		writel(vp0_ctrl, vdp->regs + VDP_VP0_CTRL);
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);
}

static void ct1105_vdp_v0_atomic_disable(struct drm_plane *plane,
					 struct drm_atomic_state *state)
{
	struct ct1105_vdp_device *vdp = to_ct1105_vdp(plane->dev);
	unsigned long flags;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	if (vdp->v0_enabled) {
		vdp->v0_enabled = false;
		vdp->v0_dirty = true;
		if (vdp->dhd0_hw_active) {
			u32 v0_ctrl = readl(vdp->regs + VDP_V0_CTRL) & ~V0_CTRL_SURFACE_EN;

			writel(v0_ctrl, vdp->regs + VDP_V0_CTRL);
		}
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);
}

static const struct drm_plane_helper_funcs ct1105_vdp_v0_helper_funcs = {
	.atomic_check	= ct1105_vdp_v0_atomic_check,
	.atomic_update	= ct1105_vdp_v0_atomic_update,
	.atomic_disable	= ct1105_vdp_v0_atomic_disable,
};

module_param(v0_csc_mode, int, 0644);
MODULE_PARM_DESC(v0_csc_mode, "V0 VDM/VCVM CSC mode (1=auto 709/601, 2=709 id, 3=709->601, 4=709->RGB, 5=601->709, 0=off)");
module_param(v0_ifir_mode, int, 0644);
MODULE_PARM_DESC(v0_ifir_mode, "V0 horizontal 422->444 IFIR mode (3=6TAPFIR stock, 2=DOUBLE, 1=COPY, 0=DISEN)");
module_param(v0_uv_invert, bool, 0644);
MODULE_PARM_DESC(v0_uv_invert, "Invert V0_CTRL bit 11 UV byte order for diagnostics");

static const struct drm_plane_funcs ct1105_vdp_plane_funcs = {
	.update_plane		= drm_atomic_helper_update_plane,
	.disable_plane		= drm_atomic_helper_disable_plane,
	.destroy		= drm_plane_cleanup,
	.reset			= drm_atomic_helper_plane_reset,
	.atomic_duplicate_state	= drm_atomic_helper_plane_duplicate_state,
	.atomic_destroy_state	= drm_atomic_helper_plane_destroy_state,
};

/* ---------- CRTC (DHD0 + CBM + Hardware VBlank / hrtimer Fallback) ---------- */

static enum hrtimer_restart ct1105_vdp_vblank_timer_fn(struct hrtimer *timer)
{
	struct ct1105_vdp_device *vdp =
		container_of(timer, struct ct1105_vdp_device, vblank_timer);
	unsigned long flags;
	u64 now, last_irq_ns;
	bool fire;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	if (!vdp->vblank_enabled) {
		spin_unlock_irqrestore(&vdp->reg_lock, flags);
		return HRTIMER_NORESTART;
	}
	now = ktime_get_ns();
	fire = ct1105_vdp_vblank_tick(&vdp->vblank_clock, now, false);
	last_irq_ns = vdp->vblank_clock.last_irq_ns;
	spin_unlock_irqrestore(&vdp->reg_lock, flags);

	if (fire)
		drm_crtc_handle_vblank(&vdp->crtc);

	if (last_irq_ns && now - last_irq_ns < VDP_IRQ_TIMEOUT_NS)
		hrtimer_set_expires(timer, ns_to_ktime(last_irq_ns + VDP_IRQ_TIMEOUT_NS));
	else
		hrtimer_forward_now(timer, ns_to_ktime(VDP_VBLANK_NS));
	return HRTIMER_RESTART;
}

static irqreturn_t ct1105_vdp_irq_handler(int irq, void *data)
{
	struct ct1105_vdp_device *vdp = data;
	unsigned long flags;
	u32 sta;
	bool handle = false;

	if (!vdp->dhd0_hw_active)
		return IRQ_NONE;

	sta = readl(vdp->regs + VDP_INTSTA);
	if (!(sta & VDP_INT_DHD0_MASK))
		return IRQ_NONE;

	writel(sta & VDP_INT_DHD0_MASK, vdp->regs + VDP_INTCLR);

	spin_lock_irqsave(&vdp->reg_lock, flags);
	if (vdp->vblank_enabled)
		handle = ct1105_vdp_vblank_tick(&vdp->vblank_clock, ktime_get_ns(), true);
	spin_unlock_irqrestore(&vdp->reg_lock, flags);

	if (handle)
		drm_crtc_handle_vblank(&vdp->crtc);

	return IRQ_HANDLED;
}

static int ct1105_vdp_enable_vblank(struct drm_crtc *crtc)
{
	struct ct1105_vdp_device *vdp = to_ct1105_vdp(crtc->dev);
	unsigned long flags;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	vdp->vblank_clock.last_irq_ns = 0;
	vdp->vblank_enabled = true;
	if (vdp->dhd0_hw_active && vdp->irq > 0) {
		writel(VDP_INT_DHD0_MASK, vdp->regs + VDP_INTCLR);
		writel(readl(vdp->regs + VDP_INTMSK) | VDP_INT_DHD0_VTTHD1,
		       vdp->regs + VDP_INTMSK);
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);

	hrtimer_start(&vdp->vblank_timer,
		      ns_to_ktime((vdp->dhd0_hw_active && vdp->irq > 0) ?
				  VDP_IRQ_TIMEOUT_NS : VDP_VBLANK_NS),
		      HRTIMER_MODE_REL);
	return 0;
}

static void ct1105_vdp_disable_vblank(struct drm_crtc *crtc)
{
	struct ct1105_vdp_device *vdp = to_ct1105_vdp(crtc->dev);
	unsigned long flags;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	vdp->vblank_enabled = false;
	if (vdp->dhd0_hw_active && vdp->irq > 0) {
		writel(readl(vdp->regs + VDP_INTMSK) & ~VDP_INT_DHD0_MASK,
		       vdp->regs + VDP_INTMSK);
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);

	/*
	 * DRM core holds dev->vbl_lock + dev->vblank_time_lock with IRQs off;
	 * use non-blocking hrtimer_try_to_cancel() to prevent SMP deadlock.
	 */
	hrtimer_try_to_cancel(&vdp->vblank_timer);
}

static void ct1105_vdp_crtc_atomic_flush(struct drm_crtc *crtc,
					 struct drm_atomic_state *state)
{
	struct ct1105_vdp_device *vdp = to_ct1105_vdp(crtc->dev);
	struct drm_pending_vblank_event *event = crtc->state->event;
	unsigned long flags;
	int vblank_ret = -EINVAL;

	/* Arm hardware VBlank IRQ before latching G0_UPD/V0_UPD so an imminent VSync cannot race */
	if (event) {
		crtc->state->event = NULL;
		vblank_ret = drm_crtc_vblank_get(crtc);
	}

	/* Ensure all CMA scanout writes reach DDR before VDP DMA latches new addresses */
	dsb(sy);

	spin_lock_irqsave(&vdp->reg_lock, flags);
	if (vdp->dhd0_hw_active && (vdp->g0_dirty || vdp->v0_dirty)) {
		if (vdp->v0_enabled && vdp->g0_enabled) {
			writel(CBM_BKG_YUV_BLACK, vdp->regs + VDP_MIXV0_BKG);
			writel((readl(vdp->regs + VDP_MIXV0_PRIO) & ~0xffU) |
			       MIXV0_PRIO_V0_ONLY, vdp->regs + VDP_MIXV0_PRIO);
			writel(CBM_BKG_YUV_BLACK, vdp->regs + VDP_CBM_BKG1);
			writel((readl(vdp->regs + VDP_CBM_MIX1) & ~0xffU) |
			       CBM_MIX1_VP0_UNDER_GP0, vdp->regs + VDP_CBM_MIX1);
			if (vdp->g0_has_alpha) {
				writel(readl(vdp->regs + VDP_MIXG0_BKG_ALPHA) & ~0xffU,
				       vdp->regs + VDP_MIXG0_BKG_ALPHA);
				writel(G0_CBMPARA_PREMULT_ALPHA, vdp->regs + VDP_G0_CBMPARA);
				writel((readl(vdp->regs + VDP_G0_CMASK_PALPHA) & 0x0000ffffU) |
				       0xff000000U, vdp->regs + VDP_G0_CMASK_PALPHA);
			} else {
				writel(G0_CBMPARA_OPAQUE_RGB, vdp->regs + VDP_G0_CBMPARA);
			}
		} else if (vdp->v0_enabled) {
			writel(CBM_BKG_YUV_BLACK, vdp->regs + VDP_MIXV0_BKG);
			writel((readl(vdp->regs + VDP_MIXV0_PRIO) & ~0xffU) |
			       MIXV0_PRIO_V0_ONLY, vdp->regs + VDP_MIXV0_PRIO);
			writel(CBM_BKG_YUV_BLACK, vdp->regs + VDP_CBM_BKG1);
			writel((readl(vdp->regs + VDP_CBM_MIX1) & ~0xffU) |
			       CBM_MIX1_VP0_ONLY, vdp->regs + VDP_CBM_MIX1);
		} else {
			writel(readl(vdp->regs + VDP_MIXV0_PRIO) & ~0xffU,
			       vdp->regs + VDP_MIXV0_PRIO);
			writel((readl(vdp->regs + VDP_CBM_MIX1) & ~0xffU) |
			       CBM_MIX1_GP0_ONLY, vdp->regs + VDP_CBM_MIX1);
			writel(G0_CBMPARA_OPAQUE_RGB, vdp->regs + VDP_G0_CBMPARA);
		}

		/* Latch HDR/VDM/VCVM, V0, VP0, GP0, and G0 shadow registers atomically at next VSync */
		if (vdp->v0_dirty) {
			writel(0x1U, vdp->regs + VDP_HDR_REGUP);
			writel(0x1U, vdp->regs + VDP_VP0_UPD);
			writel(0x1U, vdp->regs + VDP_V0_UPD);
			vdp->v0_dirty = false;
		}
		writel(0x1U, vdp->regs + VDP_GP0_UPD);
		writel(0x1U, vdp->regs + VDP_G0_UPD);
		vdp->g0_dirty = false;
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);

	if (event) {
		spin_lock_irq(&crtc->dev->event_lock);
		if (vblank_ret == 0)
			drm_crtc_arm_vblank_event(crtc, event);
		else
			drm_crtc_send_vblank_event(crtc, event);
		spin_unlock_irq(&crtc->dev->event_lock);
	}
}

static void ct1105_vdp_crtc_atomic_enable(struct drm_crtc *crtc,
					  struct drm_atomic_state *state)
{
	drm_crtc_vblank_on(crtc);
}

static void ct1105_vdp_crtc_atomic_disable(struct drm_crtc *crtc,
					   struct drm_atomic_state *state)
{
	struct ct1105_vdp_device *vdp = to_ct1105_vdp(crtc->dev);
	struct drm_pending_vblank_event *event = crtc->state->event;

	drm_crtc_vblank_off(crtc);
	hrtimer_cancel(&vdp->vblank_timer);

	if (event) {
		crtc->state->event = NULL;
		spin_lock_irq(&crtc->dev->event_lock);
		drm_crtc_send_vblank_event(crtc, event);
		spin_unlock_irq(&crtc->dev->event_lock);
	}
}

static const struct drm_crtc_helper_funcs ct1105_vdp_crtc_helper_funcs = {
	.atomic_flush	= ct1105_vdp_crtc_atomic_flush,
	.atomic_enable	= ct1105_vdp_crtc_atomic_enable,
	.atomic_disable	= ct1105_vdp_crtc_atomic_disable,
};

static const struct drm_crtc_funcs ct1105_vdp_crtc_funcs = {
	.destroy		= drm_crtc_cleanup,
	.set_config		= drm_atomic_helper_set_config,
	.page_flip		= drm_atomic_helper_page_flip,
	.reset			= drm_atomic_helper_crtc_reset,
	.atomic_duplicate_state	= drm_atomic_helper_crtc_duplicate_state,
	.atomic_destroy_state	= drm_atomic_helper_crtc_destroy_state,
	.enable_vblank		= ct1105_vdp_enable_vblank,
	.disable_vblank		= ct1105_vdp_disable_vblank,
};

/* ---------- Connector (1920x1080p60 built-in 11.6" FHD LCD via RTD2313E) ---------- */

static int ct1105_vdp_connector_get_modes(struct drm_connector *connector)
{
	static const struct drm_display_mode mode_1080p60 = {
		DRM_MODE("1920x1080", DRM_MODE_TYPE_DRIVER | DRM_MODE_TYPE_PREFERRED,
			 148500,
			 1920, 2008, 2052, 2200, 0,
			 1080, 1084, 1089, 1125, 0,
			 DRM_MODE_FLAG_PHSYNC | DRM_MODE_FLAG_PVSYNC),
	};
	struct drm_display_mode *mode;

	mode = drm_mode_duplicate(connector->dev, &mode_1080p60);
	if (!mode)
		return 0;

	connector->display_info.width_mm = 344;
	connector->display_info.height_mm = 194;
	drm_mode_probed_add(connector, mode);
	return 1;
}

static const struct drm_connector_helper_funcs ct1105_vdp_connector_helper_funcs = {
	.get_modes = ct1105_vdp_connector_get_modes,
};

static enum drm_connector_status
ct1105_vdp_connector_detect(struct drm_connector *connector, bool force)
{
	return connector_status_connected;
}

static const struct drm_connector_funcs ct1105_vdp_connector_funcs = {
	.detect			= ct1105_vdp_connector_detect,
	.fill_modes		= drm_helper_probe_single_connector_modes,
	.destroy		= drm_connector_cleanup,
	.reset			= drm_atomic_helper_connector_reset,
	.atomic_duplicate_state	= drm_atomic_helper_connector_duplicate_state,
	.atomic_destroy_state	= drm_atomic_helper_connector_destroy_state,
};

static const struct drm_encoder_funcs ct1105_vdp_encoder_funcs = {
	.destroy = drm_encoder_cleanup,
};

/* ---------- DRM Driver & 16-Byte Aligned CMA Dumb Allocator ---------- */

static int ct1105_vdp_dumb_create(struct drm_file *file_priv,
				  struct drm_device *drm,
				  struct drm_mode_create_dumb *args)
{
	args->pitch = ALIGN(DIV_ROUND_UP(args->width * args->bpp, 8U),
			    VDP_STRIDE_ALIGN);
	args->size = PAGE_ALIGN((size_t)args->pitch * args->height);
	return drm_gem_dma_dumb_create_internal(file_priv, drm, args);
}

DEFINE_DRM_GEM_DMA_FOPS(ct1105_vdp_fops);

static const struct drm_driver ct1105_vdp_drm_driver = {
	.driver_features	= DRIVER_GEM | DRIVER_MODESET | DRIVER_ATOMIC,
	.fops			= &ct1105_vdp_fops,
	DRM_GEM_DMA_DRIVER_OPS_WITH_DUMB_CREATE(ct1105_vdp_dumb_create),
	.name			= DRIVER_NAME,
	.desc			= DRIVER_DESC,
	.major			= DRIVER_MAJOR,
	.minor			= DRIVER_MINOR,
};

static const struct drm_mode_config_funcs ct1105_vdp_mode_config_funcs = {
	.fb_create	= drm_gem_fb_create,
	.atomic_check	= drm_atomic_helper_check,
	.atomic_commit	= drm_atomic_helper_commit,
};

/*
 * Preserve Fastboot splash seamlessly at 0x3e000000 until Android HWC3/drm_prime_crtc
 * performs the first atomic KMS commit, matching hisi_ct1105_vdp_handoff behavior.
 */
static void ct1105_vdp_preserve_early_scanout(struct ct1105_vdp_device *vdp)
{
	struct device_node *np;
	struct resource res;
	void __iomem *fb_va;
	u32 g0_ctrl, g0_addr, g0_stride, g0_ireso, gp0_oreso, gp0_ireso, target_reso;
	const u32 width = 1920, height = 1080, stride = 7680;
	const size_t bytes = (size_t)stride * height;
	bool preserved = false;

	if (!vdp->dhd0_hw_active)
		return;

	/* Enable global SMMU bypass + G0/V0 SMMU bypass for contiguous physical DDR */
	writel(readl(vdp->regs + VDP_SMMU_SCR) | SMMU_SCR_GLB_BYPASS,
	       vdp->regs + VDP_SMMU_SCR);
	writel(readl(vdp->regs + VDP_G0_SMMU_BYPASS0) | G0_SMMU_BYPASS_2D_3D,
	       vdp->regs + VDP_G0_SMMU_BYPASS0);
	writel(0xffffffffU, vdp->regs + VDP_V0_SMMU_BYPASS);

	np = of_find_node_by_path("/reserved-memory/framebuffer@3e000000");
	if (!np)
		return;
	if (of_address_to_resource(np, 0, &res) || res.start >= 0x40000000ULL ||
	    resource_size(&res) < bytes) {
		of_node_put(np);
		return;
	}
	of_node_put(np);

	fb_va = ioremap_wc(res.start, bytes);
	if (!fb_va)
		return;

	g0_ctrl = readl(vdp->regs + VDP_G0_CTRL);
	g0_addr = readl(vdp->regs + VDP_G0_ADDR);
	g0_stride = readl(vdp->regs + VDP_G0_STRIDE);
	g0_ireso = readl(vdp->regs + VDP_G0_IRESO);
	gp0_oreso = readl(vdp->regs + VDP_GP0_ORESO);
	gp0_ireso = readl(vdp->regs + VDP_GP0_IRESO);

	if ((g0_ctrl & G0_CTRL_SURFACE_EN) && !(g0_ctrl & G0_CTRL_DCMP_EN) &&
	    (g0_ctrl & G0_CTRL_IFMT_MASK) == G0_CTRL_IFMT_ARGB8888 &&
	    ((g0_ireso & 0xfffU) + 1U) == width &&
	    (((g0_ireso >> 12) & 0xfffU) + 1U) == height &&
	    (g0_stride & 0xffffU) * VDP_STRIDE_ALIGN == stride &&
	    g0_addr >= 0x00100000U && !(g0_addr & 0xfU) &&
	    (u64)g0_addr + bytes <= VDP_MAX_DDR_END) {
		if (g0_addr == (u32)res.start) {
			preserved = true;
		} else if (pfn_is_map_memory(PHYS_PFN(g0_addr))) {
			void *src = memremap(g0_addr, bytes, MEMREMAP_WB);

			if (src) {
				memcpy_toio(fb_va, src, bytes);
				memunmap(src);
				preserved = true;
			}
		}
	}

	if (!preserved) {
		u32 y, x, pitch_px = stride / 4U;

		for (y = 0; y < height; y++) {
			u32 color = (y < 4) ? 0xff2882f0U : 0xff101622U;
			u32 __iomem *row = (u32 __iomem *)fb_va + (size_t)y * pitch_px;

			for (x = 0; x < width; x++)
				writel_relaxed(color, row + x);
		}
	}
	dsb(sy);
	iounmap(fb_va);

	target_reso = vdp_pack_reso(width, height);
	writel((u32)res.start, vdp->regs + VDP_G0_ADDR);
	writel((u32)res.start, vdp->regs + VDP_G0_NADDR);
	writel((g0_stride & ~0xffffU) | (stride / VDP_STRIDE_ALIGN),
	       vdp->regs + VDP_G0_STRIDE);
	writel(0, vdp->regs + VDP_G0_SFPOS);
	writel(target_reso, vdp->regs + VDP_G0_IRESO);
	writel(0, vdp->regs + VDP_G0_DFPOS);
	writel(target_reso, vdp->regs + VDP_G0_DLPOS);
	writel(0, vdp->regs + VDP_G0_VFPOS);
	writel(target_reso, vdp->regs + VDP_G0_VLPOS);
	writel(G0_CBMPARA_OPAQUE_RGB, vdp->regs + VDP_G0_CBMPARA);

	g0_ctrl &= ~(G0_CTRL_IFMT_MASK | G0_CTRL_CMP_MODE | G0_CTRL_LOSSLESS_A |
		     G0_CTRL_LOSSLESS | G0_CTRL_DCMP_EN | G0_CTRL_MUTE_EN);
	g0_ctrl |= G0_CTRL_IFMT_ARGB8888 | G0_CTRL_NOSEC_FLAG | G0_CTRL_SURFACE_EN;
	writel(g0_ctrl, vdp->regs + VDP_G0_CTRL);

	/* Ensure V0 starts disabled until explicitly committed by KMS */
	writel(readl(vdp->regs + VDP_V0_CTRL) & ~V0_CTRL_SURFACE_EN,
	       vdp->regs + VDP_V0_CTRL);
	writel(CBM_BKG_YUV_BLACK, vdp->regs + VDP_MIXV0_BKG);
	writel(readl(vdp->regs + VDP_MIXV0_PRIO) & ~0xffU,
	       vdp->regs + VDP_MIXV0_PRIO);
	writel(CBM_BKG_YUV_BLACK, vdp->regs + VDP_CBM_BKG1);
	writel((readl(vdp->regs + VDP_CBM_MIX1) & ~0xffU) | CBM_MIX1_GP0_ONLY,
	       vdp->regs + VDP_CBM_MIX1);

	if (gp0_oreso == target_reso && gp0_ireso != target_reso) {
		writel(target_reso, vdp->regs + VDP_GP0_IRESO);
		writel(0, vdp->regs + VDP_GP0_DFPOS);
		writel(target_reso, vdp->regs + VDP_GP0_DLPOS);
		writel(0, vdp->regs + VDP_GP0_VFPOS);
		writel(target_reso, vdp->regs + VDP_GP0_VLPOS);
		writel(readl(vdp->regs + VDP_GP0_ZME_HSP) & ~GP0_ZME_ENABLE_BIT,
		       vdp->regs + VDP_GP0_ZME_HSP);
		writel(readl(vdp->regs + VDP_GP0_ZME_VSP) & ~GP0_ZME_ENABLE_BIT,
		       vdp->regs + VDP_GP0_ZME_VSP);
	}
	writel(0xffU, vdp->regs + VDP_GP0_GALPHA);
	writel(readl(vdp->regs + VDP_GP0_CTRL) & ~GP0_CTRL_MUTE_EN,
	       vdp->regs + VDP_GP0_CTRL);
	writel(0x1U, vdp->regs + VDP_V0_UPD);
	writel(0x1U, vdp->regs + VDP_GP0_UPD);
	writel(0x1U, vdp->regs + VDP_G0_UPD);

	dev_info(vdp->dev, "initial VDP G0 scanout ready at %pa (splash_preserved=%d)\n",
		 &res.start, preserved ? 1 : 0);
}

static void ct1105_gp0_unmap_filter(void *data)
{
	struct ct1105_vdp_device *vdp = data;

	dma_unmap_page(vdp->dev, vdp->gp0_filter_dma, PAGE_SIZE, DMA_TO_DEVICE);
}

static void ct1105_gp0_map_filter(struct ct1105_vdp_device *vdp)
{
	dma_addr_t addr;

	if (!gp0_filter_page || device_iommu_mapped(vdp->dev))
		return;

	addr = dma_map_page(vdp->dev, gp0_filter_page, 0, PAGE_SIZE, DMA_TO_DEVICE);
	if (dma_mapping_error(vdp->dev, addr))
		return;

	/* Only the direct identity DMA path is supported. A pending coefficient
	 * fetch remains backed even across unbind: no IOVA or bounce slot is used.
	 */
	if (!addr || addr != page_to_phys(gp0_filter_page) ||
	    addr > VDP_MAX_DDR_END - PAGE_SIZE || !IS_ALIGNED(addr, 16)) {
		dma_unmap_page(vdp->dev, addr, PAGE_SIZE, DMA_TO_DEVICE);
		return;
	}
	vdp->gp0_filter_dma = addr;
	if (!devm_add_action_or_reset(vdp->dev, ct1105_gp0_unmap_filter, vdp))
		vdp->gp0_filter_ready = true;
}

static void ct1105_v0_unmap_filter(void *data)
{
	struct ct1105_vdp_device *vdp = data;

	dma_unmap_page(vdp->dev, vdp->v0_filter_dma, PAGE_SIZE, DMA_TO_DEVICE);
}

static void ct1105_v0_map_filter(struct ct1105_vdp_device *vdp)
{
	dma_addr_t addr;

	if (!v0_filter_page || device_iommu_mapped(vdp->dev))
		return;

	addr = dma_map_page(vdp->dev, v0_filter_page, 0, PAGE_SIZE, DMA_TO_DEVICE);
	if (dma_mapping_error(vdp->dev, addr))
		return;

	if (!addr || addr != page_to_phys(v0_filter_page) ||
	    addr > VDP_MAX_DDR_END - PAGE_SIZE || !IS_ALIGNED(addr, 16)) {
		dma_unmap_page(vdp->dev, addr, PAGE_SIZE, DMA_TO_DEVICE);
		return;
	}
	vdp->v0_filter_dma = addr;
	if (!devm_add_action_or_reset(vdp->dev, ct1105_v0_unmap_filter, vdp))
		vdp->v0_filter_ready = true;
}

static int ct1105_vdp_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct ct1105_vdp_device *vdp;
	struct drm_device *drm;
	u32 dhd0_ctrl;
	int ret;

	ret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
	if (ret)
		dev_warn(dev, "32-bit DMA mask setup returned %d\n", ret);

	ret = of_reserved_mem_device_init(dev);
	if (ret && ret != -ENODEV)
		dev_warn(dev, "reserved CMA pool attach returned %d (using default CMA)\n", ret);

	vdp = devm_drm_dev_alloc(dev, &ct1105_vdp_drm_driver,
				 struct ct1105_vdp_device, drm);
	if (IS_ERR(vdp))
		return PTR_ERR(vdp);

	drm = &vdp->drm;
	vdp->dev = dev;
	spin_lock_init(&vdp->reg_lock);
	hrtimer_init(&vdp->vblank_timer, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
	vdp->vblank_timer.function = ct1105_vdp_vblank_timer_fn;
	platform_set_drvdata(pdev, vdp);

	vdp->regs = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(vdp->regs))
		return PTR_ERR(vdp->regs);

	/*
	 * Ensure all VDP sub-layer / HDR / VDM / CVM clocks in PERI_CRG211
	 * (0xf8a2234c) are ungated and HDR soft-reset bit 23 is deasserted
	 * (matching stock DISP_ResetCRG @ 0xa0610c0c) before touching 0x3400+.
	 */
	{
		void __iomem *crg = ioremap(HISI_PERI_CRG_BASE, HISI_PERI_CRG_SIZE);

		if (crg) {
			u32 crg211 = readl(crg + PERI_CRG211_OFFSET);
			u32 want = (crg211 & ~PERI_CRG211_VDP_HDR_SRST) |
				   PERI_CRG211_VDP_CLKS_EN;

			if (crg211 != want) {
				writel(want, crg + PERI_CRG211_OFFSET);
				dsb(sy);
			}
			dev_info(dev, "VDP PERI_CRG211: 0x%08x -> 0x%08x\n",
				 crg211, readl(crg + PERI_CRG211_OFFSET));
			iounmap(crg);
		}
	}

	dhd0_ctrl = readl(vdp->regs + VDP_DHD0_CTRL);
	vdp->dhd0_hw_active = !!(dhd0_ctrl & DHD0_CTRL_INTF_EN);
	ct1105_vdp_preserve_early_scanout(vdp);
	if (vdp->dhd0_hw_active) {
		ct1105_gp0_map_filter(vdp);
		ct1105_v0_map_filter(vdp);
	}

	vdp->irq = platform_get_irq_optional(pdev, 0);
	if (vdp->irq > 0) {
		if (vdp->dhd0_hw_active) {
			writel(readl(vdp->regs + VDP_INTMSK) & ~VDP_INT_DHD0_MASK,
			       vdp->regs + VDP_INTMSK);
			writel(VDP_INT_DHD0_MASK, vdp->regs + VDP_INTCLR);
		}
		ret = devm_request_irq(dev, vdp->irq, ct1105_vdp_irq_handler,
				       IRQF_SHARED, DRIVER_NAME, vdp);
		if (ret) {
			dev_warn(dev, "VDP IRQ %d request failed (%d); using 60Hz hrtimer VBlank\n",
				 vdp->irq, ret);
			vdp->irq = -1;
		}
	}

	ret = drmm_mode_config_init(drm);
	if (ret)
		return ret;

	drm->mode_config.min_width = 64;
	drm->mode_config.min_height = 64;
	drm->mode_config.max_width = 3840;
	drm->mode_config.max_height = 2160;
	drm->mode_config.funcs = &ct1105_vdp_mode_config_funcs;

	/*
	 * Register Primary Plane (G0, zpos=1) BEFORE Video Plane (V0, zpos=0)
	 * so legacy/first-plane enumerators always select G0 for RGBA UI.
	 */
	ret = drm_universal_plane_init(drm, &vdp->primary, BIT(0),
				       &ct1105_vdp_plane_funcs,
				       ct1105_vdp_g0_formats,
				       ARRAY_SIZE(ct1105_vdp_g0_formats),
				       NULL, DRM_PLANE_TYPE_PRIMARY, "vdp-g0");
	if (ret)
		return ret;
	drm_plane_helper_add(&vdp->primary, &ct1105_vdp_g0_helper_funcs);
	drm_plane_create_zpos_immutable_property(&vdp->primary, 1);

	ret = drm_crtc_init_with_planes(drm, &vdp->crtc, &vdp->primary, NULL,
					&ct1105_vdp_crtc_funcs, "vdp-dhd0");
	if (ret)
		return ret;
	drm_crtc_helper_add(&vdp->crtc, &ct1105_vdp_crtc_helper_funcs);

	/* Hardware YUV420 (NV12/NV21) Video Underlay Plane (V0, zpos=0) */
	ret = drm_universal_plane_init(drm, &vdp->video, drm_crtc_mask(&vdp->crtc),
				       &ct1105_vdp_plane_funcs,
				       ct1105_vdp_v0_formats,
				       ARRAY_SIZE(ct1105_vdp_v0_formats),
				       NULL, DRM_PLANE_TYPE_OVERLAY, "vdp-v0");
	if (ret)
		return ret;
	drm_plane_helper_add(&vdp->video, &ct1105_vdp_v0_helper_funcs);
	drm_plane_create_zpos_immutable_property(&vdp->video, 0);

	vdp->encoder.possible_crtcs = drm_crtc_mask(&vdp->crtc);
	ret = drm_encoder_init(drm, &vdp->encoder, &ct1105_vdp_encoder_funcs,
			       DRM_MODE_ENCODER_TMDS, "vdp-hdmi-tx");
	if (ret)
		return ret;

	ret = drm_connector_init(drm, &vdp->connector,
				 &ct1105_vdp_connector_funcs,
				 DRM_MODE_CONNECTOR_HDMIA);
	if (ret)
		return ret;
	drm_connector_helper_add(&vdp->connector, &ct1105_vdp_connector_helper_funcs);
	ret = drm_connector_attach_encoder(&vdp->connector, &vdp->encoder);
	if (ret)
		return ret;

	ret = drm_vblank_init(drm, 1);
	if (ret)
		return ret;

	drm_mode_config_reset(drm);

	ret = drm_dev_register(drm, 0);
	if (ret)
		return ret;

	dev_info(dev,
		 "registered %s on DHD0 (CTRL=0x%08x, MIX1=0x%08x, MIXG0=0x%08x, CVM=0x%08x, GCVM=0x%08x/0x%04x, irq=%d)\n",
		 DRIVER_NAME, dhd0_ctrl,
		 vdp->dhd0_hw_active ? readl(vdp->regs + VDP_CBM_MIX1) : 0U,
		 vdp->dhd0_hw_active ? readl(vdp->regs + VDP_MIXG0_PRIO) : 0U,
		 vdp->dhd0_hw_active ? readl(vdp->regs + VDP_CVM_CTRL) : 0U,
		 vdp->dhd0_hw_active ? readl(vdp->regs + VDP_GCVM_CTRL) : 0U,
		 vdp->dhd0_hw_active ? (readl(vdp->regs + VDP_GCVM_OMAP_RGB2YUV0) & 0xffffU) : 0U,
		 vdp->irq);
	return 0;
}

static void ct1105_vdp_remove(struct platform_device *pdev)
{
	struct ct1105_vdp_device *vdp = platform_get_drvdata(pdev);

	drm_dev_unregister(&vdp->drm);
	drm_atomic_helper_shutdown(&vdp->drm);
	hrtimer_cancel(&vdp->vblank_timer);
	of_reserved_mem_device_release(&pdev->dev);
}

static const struct of_device_id ct1105_vdp_of_match[] = {
	{ .compatible = "hisilicon,hi3798cv200-vdp" },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, ct1105_vdp_of_match);

static struct platform_driver ct1105_vdp_platform_driver = {
	.probe		= ct1105_vdp_probe,
	.remove		= ct1105_vdp_remove,
	.driver		= {
		.name		= DRIVER_NAME,
		.of_match_table	= ct1105_vdp_of_match,
	},
};
/*
 * Register after drm_core_init() (device_initcall, level 6). Because
 * drivers/soc/ links before drivers/gpu/ in drivers/Makefile, using
 * late_initcall (level 7) guarantees DRM core, CMA, and clocks are ready.
 */
static int __init ct1105_vdp_driver_init(void)
{
	int ret;

	/* v7 has a built-in display engine and no documented coefficient-DMA
	 * drain on removal. Keep one immutable, dedicated page for this boot.
	 * No allocation or mapping in the default 1:1 configuration.
	 */
	if (IS_BUILTIN(CONFIG_DRM_CT1105_VDP)) {
		v0_filter_page = alloc_page(GFP_KERNEL | GFP_DMA32 | __GFP_ZERO);
		if (v0_filter_page)
			ct1105_v0_linear_filter(page_address(v0_filter_page));
	}
	if (gp0_720p && IS_BUILTIN(CONFIG_DRM_CT1105_VDP)) {
		gp0_filter_page = alloc_page(GFP_KERNEL | GFP_DMA32 | __GFP_ZERO);
		if (gp0_filter_page)
			ct1105_gp0_linear_filter(page_address(gp0_filter_page));
	}
	ret = platform_driver_register(&ct1105_vdp_platform_driver);
	if (ret) {
		if (gp0_filter_page)
			__free_page(gp0_filter_page);
		if (v0_filter_page)
			__free_page(v0_filter_page);
	}
	return ret;
}
late_initcall(ct1105_vdp_driver_init);

static void __exit ct1105_vdp_driver_exit(void)
{
	platform_driver_unregister(&ct1105_vdp_platform_driver);
}
module_exit(ct1105_vdp_driver_exit);

MODULE_DESCRIPTION("HiSilicon Hi3798CV200 VDP Atomic KMS/DRM driver for CT1105-SB");
MODULE_LICENSE("GPL");
