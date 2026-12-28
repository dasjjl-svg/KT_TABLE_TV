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
 *     - Hardware V0 ZME scaling with per-axis 32-phase FIR banks for
 *       enlargement and native 10-bit YUV444 CBM mixing
 *       beneath GP0 (V0 HIPP CSC kept disabled so YUV mixes without double CSC).
 *
 *   CRTC 0: VDP DHD0 (0xf8ccc000) -> internal HDMI TX -> Realtek RTD2313E -> 15.6" FHD LCD
 *     - Hardware VSync interrupt (GIC SPI 90 / VDP_INTSTA bit 0) with automatic
 *       60 Hz hrtimer fallback so VBlank / OUT_FENCE_PTR never stalls.
 *
 * All register offsets & bitfields verified against mmcblk0p18.analysis.elf and
 * HiSTBLinuxV100R005C00SPC041B020 hi_reg_vdp.h.
 */

#include <linux/compat.h>
#include <linux/device.h>
#include <linux/fs.h>
#include <linux/math64.h>
#include <linux/miscdevice.h>
#include <linux/mutex.h>
#include <linux/uaccess.h>
#include <linux/sysfs.h>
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

#include "ct1105_pq.h"
#ifdef CT1105_HDMI_INTEGRATED
#include <drm/drm_modeset_lock.h>
#include "ct1105_hdmi.h"
#endif

#define DRIVER_NAME			"hisi-vdp"
#define DRIVER_DESC			"HiSilicon Hi3798CV200 VDP Atomic KMS"
#define DRIVER_MAJOR			1
#define DRIVER_MINOR			0

/* Global VDP interrupt registers */
#define VDP_INTSTA			0x0004
#define VDP_INTCLR			0x0008
#define VDP_INTMSK			0x000c
/* hi3798cv200 hi_reg_vdp.h: use only VTTHD1 of the progressive
 * DHD0 channel. Bits 4 and 6 are SD DHD1 field thresholds. Keep
 * the boot-time disable of these legacy sources, never ack them in
 * the shared handler. No changes to the watchdog or threshold line.
 */
#define VDP_INT_DHD0_VTTHD1		BIT(0)
#define VDP_INT_DHD0_MASK		VDP_INT_DHD0_VTTHD1
#define VDP_INT_BOOT_MASK		(BIT(4) | BIT(6) | VDP_INT_DHD0_MASK)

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
#define VDP_V0_ZME_VOFFSET		0x08e0
#define VDP_V0_ZME_VBOFFSET		0x08e4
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
#define V0_ZME_VSP_1TAP_EN		BIT(25)
#define V0_ZME_VSP_VTAP_REDUCE		BIT(27)
#define V0_ZME_VSP_MID_EN		GENMASK(29, 28)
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

/* Hi3798CV200 VP0 hardware luma peaking & directional edge sharpen (0xf8cc6200) */
#define VDP_VP0_SPCTRL			0x6200
#define VP0_SPCTRL_DEBUG_EN		BIT(0)
#define VP0_SPCTRL_SHARPEN_EN		BIT(1)
#define VP0_SPCTRL_ENSCTRL		BIT(17)
#define VP0_SPCTRL_MASK			GENMASK(17, 0)
#define VDP_VP0_SPGAIN			0x621c
#define VP0_SPGAIN_DIR_SHIFT		20
#define VP0_SPGAIN_EDGE_SHIFT		10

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

#define VDP_GDM_CTRL			0x3700
#define GDM_CTRL_EN			BIT(0)
#define GDM_CTRL_DEGAMMA_EN		BIT(1)
#define VDP_GDM_RGB2LMS_CTRL		0x3800
#define GDM_RGB2LMS_EN			BIT(0)

#define VDP_GCVM_CTRL			0x3e00
#define GCVM_CTRL_EN			BIT(0)
#define VDP_GCVM_OMAP_RGB2YUV0		0x3e04
#define VDP_GCVM_OMAP_RGB2YUV(i)	(0x3e04U + (u32)(i) * 4U)
#define VDP_GCVM_SCALE2P		0x3e28
#define GCVM_SCALE2P_MASK		GENMASK(5, 0)
#define GCVM_SCALE2P_DEFAULT		0x2fU
#define VDP_GCVM_MIN			0x3e2c
#define VDP_GCVM_MAX			0x3e30
#define VDP_GCVM_OUT_DC(i)		(0x3e34U + (u32)(i) * 4U)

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
#ifdef CT1105_HDMI_INTEGRATED
	bool hd720;
	bool gp0_down;
	bool hdmi_registered;
#endif
	bool gp0_filter_ready;
	dma_addr_t gp0_filter_dma;
	u32 gp0_saved[9];
	bool v0_enabled;
	bool v0_dirty;
	bool v0_filter_ready;
	bool v0_coef_loaded;
	u8 v0_up_axes;
	u32 v0_saved_vsp;
	dma_addr_t v0_filter_dma;

	/* HiPQ picture-mode & Eye-Care hardware state (protected by reg_lock) */
	bool pq_initialized;
	bool pq_registered;
	bool gcvm_boot_saved;
	bool cbm_is_601;
	bool vp0_sharpen_inited;
	u32 v0_last_src_h;
	u32 gdm_boot_ctrl;
	u32 gdm_boot_rgb2lms;
	u32 cvm_boot_ctrl;
	u32 gcvm_boot_ctrl;
	u32 gcvm_boot_coef[9];
	u32 gcvm_boot_scale2p;
	u32 gcvm_boot_min;
	u32 gcvm_boot_max;
	u32 gcvm_boot_out_dc[3];
	struct ct_pq_state pq;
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

#ifdef CT1105_HDMI_INTEGRATED
	/* A simultaneous canvas and physical size change can reverse the
	 * scaler direction without an intervening bypass frame.
	 */
	if (scaled && vdp->gp0_scaled && vdp->gp0_down != vdp->hd720)
		ct1105_gp0_set_scaling(vdp, false);
	vdp->gp0_down = scaled && vdp->hd720;
#endif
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
#ifdef CT1105_HDMI_INTEGRATED
			/* 3:2 reduction. Reuse the driver's FIR tables for luma,
			 * chroma and alpha, without the upscaling mid filters.
			 */
			if (vdp->gp0_down) {
				if (f->reg == VDP_GP0_ZME_HSP)
					value = BIT(31) | GENMASK(26, 24) | (3U << 19);
				if (f->reg == VDP_GP0_ZME_VSP)
					value = BIT(31) | GENMASK(24, 23);
				if (f->reg == VDP_GP0_ZME_VSR)
					value = 3U << 11;
			}
#endif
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
#ifdef CT1105_HDMI_INTEGRATED
	/* The HDMI filter page alone must not opt HWC into 720p input. */
	if (scaled && !gp0_720p)
		return -EINVAL;
#endif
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
#ifdef CT1105_HDMI_INTEGRATED
	if (vdp->hd720) {
		/* Already-720p buffers bypass GP0. The regular 1080p primary
		 * remains a 1080p G0 source, including address and stride.
		 */
		target_reso = vdp_pack_reso(GP0_INPUT_WIDTH, GP0_INPUT_HEIGHT);
		scaled = !scaled;
	}
#endif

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

static const s16 ct1105_gcvm_srgb_to_709l[9] = {
	 188,  629,   63,
	-103, -347,  450,
	 450, -409,  -41,
};

static const s16 ct1105_gcvm_srgb_to_601l[9] = {
	 264,  516,  100,
	-152, -298,  450,
	 450, -377,  -73,
};

/* Stock HiSilicon PQ_GFX_SIN_TABLE / COS_TABLE (pq_mng_gfxcsc.c, Q1000) */
static const s16 ct1105_pq_sin_table[61] = {
	-500, -485, -469, -454, -438, -422, -407, -391,
	-374, -358, -342, -325, -309, -292, -276, -259,
	-242, -225, -208, -191, -174, -156, -139, -122,
	-104,  -87,  -70,  -52,  -35,  -17,    0,   17,
	  35,   52,   70,   87,  104,  122,  139,  156,
	 174,  191,  208,  225,  242,  259,  276,  292,
	 309,  325,  342,  358,  374,  391,  407,  422,
	 438,  454,  469,  485,  500,
};

static const u16 ct1105_pq_cos_table[61] = {
	 866,  875,  883,  891,  899,  906,  914,  921,
	 927,  934,  940,  946,  951,  956,  961,  966,
	 970,  974,  978,  982,  985,  988,  990,  993,
	 995,  996,  998,  999,  999, 1000, 1000, 1000,
	 999,  999,  998,  996,  995,  993,  990,  988,
	 985,  982,  978,  974,  970,  966,  961,  956,
	 951,  946,  940,  934,  927,  921,  914,  906,
	 899,  891,  883,  875,  866,
};

struct ct1105_pq_preset_cfg {
	u8 brightness;
	u8 contrast;
	u8 saturation;
	u8 hue;
	u8 sharpness;
};

static const struct ct1105_pq_preset_cfg ct1105_pq_presets[4] = {
	[CT_PQ_PRESET_STANDARD] = { 50, 50, 50, 50,  0 },
	[CT_PQ_PRESET_CLEAR]    = { 50, 53, 53, 50, 50 },
	[CT_PQ_PRESET_VIVID]    = { 49, 54, 58, 50, 75 },
	[CT_PQ_PRESET_CINEMA]   = { 50, 52, 48, 50, 20 },
};

struct ct1105_pq_rgb_gain {
	u8 r;
	u8 g;
	u8 b;
};

/*
 * Stock KT CT1105-SB DRV_PQ_SetEyeColorEnable @ 0xa0565cb4 + PQ_MNG_CalcCscMatrix
 * @ 0xa058d734 sets (R, G, B) = (100, 86, 68) across both GP0 GCvm and V0 VDM.
 */
static const struct ct1105_pq_rgb_gain ct1105_pq_eyecare_gains[CT_PQ_EYECARE_COUNT] = {
	[CT_PQ_EYECARE_OFF]   = { 100, 100, 100 },
	[CT_PQ_EYECARE_SOFT]  = { 100,  93,  84 },
	[CT_PQ_EYECARE_STOCK] = { 100,  86,  68 },
	[CT_PQ_EYECARE_NIGHT] = { 100,  78,  52 },
};

struct ct1105_reg_val {
	u16 reg;
	u32 val;
};

/*
 * Hi3798CV200 VP0 SHARPEN default register table (0x6204..0x6280), verified
 * against pq_hal_table_default.c and hi_reg_vdp.h (with SPCORINGZERO 0x623c
 * coringzero_d placed at [23:16] per U_SPCORINGZERO).
 */
static const struct ct1105_reg_val ct1105_vp0_sharpen_defaults[] = {
	{ 0x6204U, 0x0000001fU }, /* SPENABLE */
	{ 0x6208U, 0x00000092U }, /* SPWINSIZEHVD */
	{ 0x620cU, 0x004e3d1cU }, /* SPTMPH1 */
	{ 0x6210U, 0x008000c0U }, /* SPTMPH2 */
	{ 0x6214U, 0x004e3d1cU }, /* SPTMPV1 */
	{ 0x6218U, 0x008000c0U }, /* SPTMPV2 */
	{ 0x6220U, 0x00000014U }, /* SPCORING */
	{ 0x6224U, 0x00600f0fU }, /* SPPEAKSHOOTCTL */
	{ 0x6228U, 0x02010080U }, /* SPGAINPOS */
	{ 0x622cU, 0x02010080U }, /* SPGAINNEG */
	{ 0x6230U, 0x000f0f0fU }, /* SPOVERTHR */
	{ 0x6234U, 0x000f0f0fU }, /* SPUNDERTHR */
	{ 0x6238U, 0x00606060U }, /* SPMIXRATIO */
	{ 0x623cU, 0x00020303U }, /* SPCORINGZERO */
	{ 0x6240U, 0x00003defU }, /* SPCORINGRATIO */
	{ 0x6244U, 0x00070707U }, /* SPCORINGTHR */
	{ 0x6248U, 0x000001b6U }, /* SPLMTRATIO */
	{ 0x624cU, 0x00404040U }, /* SPLMTPOS0 */
	{ 0x6250U, 0x00808080U }, /* SPLMTPOS1 */
	{ 0x6254U, 0x00707070U }, /* SPBOUNDPOS */
	{ 0x6258U, 0x070381c0U }, /* SPLMTNEG0 */
	{ 0x625cU, 0x06030180U }, /* SPLMTNEG1 */
	{ 0x6260U, 0x06432190U }, /* SPBOUNDNEG */
	{ 0x6264U, 0x00800a0aU }, /* SPEDGESHOOTCTL */
	{ 0x6268U, 0x008000c0U }, /* SPEDGETMPH */
	{ 0x626cU, 0x008000c0U }, /* SPEDGETMPV */
	{ 0x6270U, 0x00046444U }, /* SPEDGEEI */
	{ 0x6274U, 0x0040a008U }, /* SPGRADMIN */
	{ 0x6278U, 0x00190010U }, /* SPGRADCTR */
	{ 0x627cU, 0x0fffc810U }, /* SPSHOOTRATIO */
	{ 0x6280U, 0x00004004U }, /* SPGRADCONTRAST */
};

static inline void vdp_write_low16(void __iomem *addr, u16 val)
{
	writel((readl(addr) & 0xffff0000U) | val, addr);
}

static inline bool ct1105_pq_color_is_neutral(const struct ct_pq_state *pq)
{
	return pq->eyecare == CT_PQ_EYECARE_OFF &&
	       pq->brightness == 50U && pq->contrast == 50U &&
	       pq->saturation == 50U && pq->hue == 50U;
}

static int ct1105_pq_resolve_state(const struct ct_pq_state *in,
				   struct ct_pq_state *out)
{
	if (in->preset >= CT_PQ_PRESET_COUNT || in->eyecare >= CT_PQ_EYECARE_COUNT)
		return -EINVAL;

	memset(out, 0, sizeof(*out));
	out->preset = in->preset;
	out->eyecare = in->eyecare;

	if (in->preset == CT_PQ_PRESET_CUSTOM) {
		if (in->brightness > 100U || in->contrast > 100U ||
		    in->saturation > 100U || in->hue > 100U ||
		    in->sharpness > 100U)
			return -EINVAL;
		out->brightness = in->brightness;
		out->contrast = in->contrast;
		out->saturation = in->saturation;
		out->hue = in->hue;
		out->sharpness = in->sharpness;
	} else {
		const struct ct1105_pq_preset_cfg *cfg = &ct1105_pq_presets[in->preset];

		out->brightness = cfg->brightness;
		out->contrast = cfg->contrast;
		out->saturation = cfg->saturation;
		out->hue = cfg->hue;
		out->sharpness = cfg->sharpness;
	}
	return 0;
}

/* Must be called under vdp->reg_lock when vdp->dhd0_hw_active is true. */
static void ct1105_vdp_ensure_pq_init(struct ct1105_vdp_device *vdp)
{
	unsigned int i;

	if (!vdp->pq_initialized) {
		vdp->pq = (struct ct_pq_state){
			.preset = CT_PQ_PRESET_STANDARD,
			.eyecare = CT_PQ_EYECARE_OFF,
			.brightness = 50U,
			.contrast = 50U,
			.saturation = 50U,
			.hue = 50U,
			.sharpness = 0U,
		};
		if (!vdp->v0_last_src_h)
			vdp->v0_last_src_h = 1080U;
		vdp->pq_initialized = true;
	}

	if (!vdp->gcvm_boot_saved && vdp->dhd0_hw_active) {
		s16 gcvm_c00;

		vdp->gdm_boot_ctrl = readl(vdp->regs + VDP_GDM_CTRL);
		vdp->gdm_boot_rgb2lms = readl(vdp->regs + VDP_GDM_RGB2LMS_CTRL);
		vdp->cvm_boot_ctrl = readl(vdp->regs + VDP_CVM_CTRL);
		vdp->gcvm_boot_ctrl = readl(vdp->regs + VDP_GCVM_CTRL);
		for (i = 0; i < 9; i++)
			vdp->gcvm_boot_coef[i] = readl(vdp->regs + VDP_GCVM_OMAP_RGB2YUV(i));
		vdp->gcvm_boot_scale2p = readl(vdp->regs + VDP_GCVM_SCALE2P);
		vdp->gcvm_boot_min = readl(vdp->regs + VDP_GCVM_MIN);
		vdp->gcvm_boot_max = readl(vdp->regs + VDP_GCVM_MAX);
		for (i = 0; i < 3; i++)
			vdp->gcvm_boot_out_dc[i] = readl(vdp->regs + VDP_GCVM_OUT_DC(i));

		gcvm_c00 = (s16)(vdp->gcvm_boot_coef[0] & 0xffffU);
		vdp->cbm_is_601 = (gcvm_c00 >= 250 && gcvm_c00 <= 320) ||
				  (gcvm_c00 >= 4000 && gcvm_c00 <= 5200);
		vdp->gcvm_boot_saved = true;
	}
}

/* 64-bit overflow-free PQ_MNG_CalcCscCoef_RGBtoYCbCr (Q10 output) */
static void ct1105_pq_calc_rgb_to_ycbcr_q10(const struct ct_pq_state *pq,
					    bool is_601, s16 out[9])
{
	const s16 *ori = is_601 ? ct1105_gcvm_srgb_to_601l : ct1105_gcvm_srgb_to_709l;
	const struct ct1105_pq_rgb_gain *g = &ct1105_pq_eyecare_gains[pq->eyecare];
	s64 contrast = 2LL * ((s64)pq->contrast - 50LL) + 100LL;
	s64 sat = 2LL * ((s64)pq->saturation - 50LL) + 100LL;
	u32 hue = min_t(u32, (pq->hue * 60U) / 100U, 60U);
	s64 sin_v = ct1105_pq_sin_table[hue];
	s64 cos_v = ct1105_pq_cos_table[hue];
	s64 gains[3] = { g->r, g->g, g->b };
	unsigned int col;

	for (col = 0; col < 3; col++) {
		s64 y = div_s64((s64)ori[col] * contrast * gains[col], 10000);
		s64 cb_rot = div_s64((s64)ori[3 + col] * cos_v, 1000) +
			     div_s64((s64)ori[6 + col] * sin_v, 1000);
		s64 cr_rot = div_s64((s64)ori[6 + col] * cos_v, 1000) -
			     div_s64((s64)ori[3 + col] * sin_v, 1000);
		s64 cb = div_s64(cb_rot * contrast * sat * gains[col], 1000000);
		s64 cr = div_s64(cr_rot * contrast * sat * gains[col], 1000000);

		out[col]     = (s16)clamp_t(s64, y,  -2048, 2047);
		out[3 + col] = (s16)clamp_t(s64, cb, -2048, 2047);
		out[6 + col] = (s16)clamp_t(s64, cr, -2048, 2047);
	}
}

/* 64-bit PQ_MNG_CalcCscCoef_YCbCrtoYCbCr + PQ_MNG_CalCTemperatureMat (Q10) */
static void ct1105_pq_calc_ycbcr_to_ycbcr_q10(const struct ct_pq_state *pq,
					      const s16 ori[9], s16 out[9])
{
	const struct ct1105_pq_rgb_gain *g = &ct1105_pq_eyecare_gains[pq->eyecare];
	s64 contrast = 2LL * ((s64)pq->contrast - 50LL) + 100LL;
	s64 sat = 2LL * ((s64)pq->saturation - 50LL) + 100LL;
	u32 hue = min_t(u32, (pq->hue * 60U) / 100U, 60U);
	s64 sin_v = ct1105_pq_sin_table[hue];
	s64 cos_v = ct1105_pq_cos_table[hue];
	s64 rg = g->r, gg = g->g, bg = g->b;
	s64 mid[9], ct[9];
	unsigned int r, c;

	for (c = 0; c < 3; c++) {
		s64 cb_rot = div_s64((s64)ori[3 + c] * cos_v, 1000) +
			     div_s64((s64)ori[6 + c] * sin_v, 1000);
		s64 cr_rot = div_s64((s64)ori[6 + c] * cos_v, 1000) -
			     div_s64((s64)ori[3 + c] * sin_v, 1000);

		mid[c]     = div_s64((s64)ori[c] * contrast, 100);
		mid[3 + c] = div_s64(cb_rot * contrast * sat, 10000);
		mid[6 + c] = div_s64(cr_rot * contrast * sat, 10000);
	}

	ct[0] = div_s64(114LL * bg + 587LL * gg + 299LL * rg, 100);
	ct[1] = div_s64(232LL * bg - 232LL * gg, 100);
	ct[2] = -div_s64(341LL * gg - 341LL * rg, 100);
	ct[3] = -div_s64(289LL * gg - 436LL * bg + 147LL * rg, 100);
	ct[4] = div_s64(886LL * bg + 114LL * gg, 100);
	ct[5] = div_s64(168LL * gg - 168LL * rg, 100);
	ct[6] = -div_s64(100LL * bg + 515LL * gg - 615LL * rg, 100);
	ct[7] = -div_s64(203LL * bg - 203LL * gg, 100);
	ct[8] = div_s64(299LL * gg + 701LL * rg, 100);

	for (r = 0; r < 3; r++) {
		for (c = 0; c < 3; c++) {
			s64 acc = mid[r * 3 + 0] * ct[0 * 3 + c] +
				  mid[r * 3 + 1] * ct[1 * 3 + c] +
				  mid[r * 3 + 2] * ct[2 * 3 + c];
			out[r * 3 + c] = (s16)clamp_t(s64, div_s64(acc, 1000),
						      -16384, 16383);
		}
	}
}

/* 64-bit PQ_MNG_CalcCscCoef_YCbCrtoRGB for diagnostic v0_csc_mode == 4 */
static void ct1105_pq_calc_ycbcr_to_rgb_q10(const struct ct_pq_state *pq,
					    const s16 ori[9], s16 out[9])
{
	const struct ct1105_pq_rgb_gain *g = &ct1105_pq_eyecare_gains[pq->eyecare];
	s64 contrast = 2LL * ((s64)pq->contrast - 50LL) + 100LL;
	s64 sat = 2LL * ((s64)pq->saturation - 50LL) + 100LL;
	u32 hue = min_t(u32, (pq->hue * 60U) / 100U, 60U);
	s64 sin_v = ct1105_pq_sin_table[hue];
	s64 cos_v = ct1105_pq_cos_table[hue];
	s64 gains[3] = { g->r, g->g, g->b };
	unsigned int r;

	for (r = 0; r < 3; r++) {
		s64 c0 = div_s64((s64)ori[r * 3 + 0] * contrast * gains[r], 10000);
		s64 rot1 = div_s64((s64)ori[r * 3 + 1] * cos_v, 1000) -
			   div_s64((s64)ori[r * 3 + 2] * sin_v, 1000);
		s64 rot2 = div_s64((s64)ori[r * 3 + 1] * sin_v, 1000) +
			   div_s64((s64)ori[r * 3 + 2] * cos_v, 1000);
		s64 c1 = div_s64(rot1 * contrast * sat * gains[r], 1000000);
		s64 c2 = div_s64(rot2 * contrast * sat * gains[r], 1000000);

		out[r * 3 + 0] = (s16)clamp_t(s64, c0, -16384, 16383);
		out[r * 3 + 1] = (s16)clamp_t(s64, c1, -16384, 16383);
		out[r * 3 + 2] = (s16)clamp_t(s64, c2, -16384, 16383);
	}
}

/* Program GP0 -> GCvm (0x3e00..0x3e3c) matching PQ_HAL_SetGfxCvmCscCoef. */
static void ct1105_vdp_program_gcvm(struct ct1105_vdp_device *vdp)
{
	unsigned int i;

	if (!vdp->dhd0_hw_active)
		return;

	ct1105_vdp_ensure_pq_init(vdp);

	if (ct1105_pq_color_is_neutral(&vdp->pq)) {
		if (vdp->gcvm_boot_saved) {
			u32 cvm_mask = CVM_CTRL_EN | CVM_CTRL_SEL_MASK;

			writel(vdp->gdm_boot_ctrl, vdp->regs + VDP_GDM_CTRL);
			writel(vdp->gdm_boot_rgb2lms, vdp->regs + VDP_GDM_RGB2LMS_CTRL);
			writel((readl(vdp->regs + VDP_CVM_CTRL) & ~cvm_mask) |
			       (vdp->cvm_boot_ctrl & cvm_mask),
			       vdp->regs + VDP_CVM_CTRL);
			writel(vdp->gcvm_boot_ctrl, vdp->regs + VDP_GCVM_CTRL);
			for (i = 0; i < 9; i++)
				writel(vdp->gcvm_boot_coef[i],
				       vdp->regs + VDP_GCVM_OMAP_RGB2YUV(i));
			writel(vdp->gcvm_boot_scale2p, vdp->regs + VDP_GCVM_SCALE2P);
			writel(vdp->gcvm_boot_min, vdp->regs + VDP_GCVM_MIN);
			writel(vdp->gcvm_boot_max, vdp->regs + VDP_GCVM_MAX);
			for (i = 0; i < 3; i++)
				writel(vdp->gcvm_boot_out_dc[i],
				       vdp->regs + VDP_GCVM_OUT_DC(i));
		}
		return;
	}

	{
		s16 q10[9];
		s32 dc0 = ((s32)vdp->pq.brightness - 50 + 16) * 128;

		ct1105_pq_calc_rgb_to_ycbcr_q10(&vdp->pq, vdp->cbm_is_601, q10);

		/* Close GDM 2020 stage so GP0 feeds GCvm linearly */
		writel(readl(vdp->regs + VDP_GDM_CTRL) &
		       ~(GDM_CTRL_EN | GDM_CTRL_DEGAMMA_EN),
		       vdp->regs + VDP_GDM_CTRL);
		writel(readl(vdp->regs + VDP_GDM_RGB2LMS_CTRL) & ~GDM_RGB2LMS_EN,
		       vdp->regs + VDP_GDM_RGB2LMS_CTRL);

		writel((readl(vdp->regs + VDP_CVM_CTRL) & ~CVM_CTRL_SEL_MASK) | CVM_CTRL_EN,
		       vdp->regs + VDP_CVM_CTRL);
		writel(readl(vdp->regs + VDP_GCVM_CTRL) | GCVM_CTRL_EN,
		       vdp->regs + VDP_GCVM_CTRL);
		writel((readl(vdp->regs + VDP_GCVM_SCALE2P) & ~GCVM_SCALE2P_MASK) |
		       GCVM_SCALE2P_DEFAULT,
		       vdp->regs + VDP_GCVM_SCALE2P);
		for (i = 0; i < 9; i++) {
			s32 scaled = clamp_t(s32, (s32)q10[i] * 16, -32768, 32767);

			vdp_write_low16(vdp->regs + VDP_GCVM_OMAP_RGB2YUV(i), (u16)scaled);
		}
		vdp_write_low16(vdp->regs + VDP_GCVM_MIN, 0x0000U);
		vdp_write_low16(vdp->regs + VDP_GCVM_MAX, 0x7fffU);
		writel((u32)dc0, vdp->regs + VDP_GCVM_OUT_DC(0));
		writel(16384U, vdp->regs + VDP_GCVM_OUT_DC(1));
		writel(16384U, vdp->regs + VDP_GCVM_OUT_DC(2));
	}
}

/* Program VP0 hardware luma peaking & directional edge sharpen (0x6200..0x6280). */
static void ct1105_vdp_vp0_program_sharpen(struct ct1105_vdp_device *vdp, u32 src_h)
{
	u32 base_peak, base_edge, str_num, peak, edge, spctrl;
	unsigned int i;

	if (!vdp->dhd0_hw_active)
		return;

	ct1105_vdp_ensure_pq_init(vdp);
	if (vdp->pq.sharpness == 0U && !vdp->vp0_sharpen_inited)
		return;

	if (!vdp->vp0_sharpen_inited) {
		for (i = 0; i < ARRAY_SIZE(ct1105_vp0_sharpen_defaults); i++)
			writel(ct1105_vp0_sharpen_defaults[i].val,
			       vdp->regs + ct1105_vp0_sharpen_defaults[i].reg);
		vdp->vp0_sharpen_inited = true;
	}

	base_peak = (src_h < 720U) ? 256U : 80U;
	base_edge = (src_h < 720U) ? 128U : 40U;
	str_num = (vdp->pq.sharpness * 255U + 50U) / 100U;
	peak = min(1023U, (base_peak * str_num + 64U) / 128U);
	edge = min(1023U, (base_edge * str_num + 64U) / 128U);
	writel((8U << VP0_SPGAIN_DIR_SHIFT) | (edge << VP0_SPGAIN_EDGE_SHIFT) | peak,
	       vdp->regs + VDP_VP0_SPGAIN);

	spctrl = (readl(vdp->regs + VDP_VP0_SPCTRL) & ~VP0_SPCTRL_MASK) |
		 VP0_SPCTRL_ENSCTRL;
	if (vdp->pq.sharpness > 0U)
		spctrl |= VP0_SPCTRL_SHARPEN_EN;
	writel(spctrl, vdp->regs + VDP_VP0_SPCTRL);
}

static void ct1105_vdp_v0_program_hdr_pipe(struct ct1105_vdp_device *vdp, u32 src_h)
{
	u32 in_dc_14b[3] = {
		(u32)(-64 * 16) & 0x3fffU,
		(u32)(-512 * 16) & 0x3fffU,
		(u32)(-512 * 16) & 0x3fffU,
	};
	u32 out_dc_yuv[3] = {
		(u32)(-(64 * 16384)),
		(u32)(-(512 * 16384)),
		(u32)(-(512 * 16384)),
	};
	static const u32 out_dc_zero[3] = { 0, 0, 0 };
	const s16 *csc = ct1105_vdm_csc_identity;
	s16 tuned_csc[9];
	const u32 *out_dc = out_dc_yuv;
	unsigned int i;

	ct1105_vdp_ensure_pq_init(vdp);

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
		 * Match CBM YCbCr space cached from Fastboot's boot GCvm state
		 * before HiPQ alters VDP_GCVM_OMAP_RGB2YUV0.
		 */
		if (vdp->cbm_is_601)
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

	if (!ct1105_pq_color_is_neutral(&vdp->pq)) {
		s32 bright_delta = (s32)vdp->pq.brightness - 50;

		if (v0_csc_mode == 4) {
			ct1105_pq_calc_ycbcr_to_rgb_q10(&vdp->pq, csc, tuned_csc);
			in_dc_14b[0] = (u32)((-64 + bright_delta * 4) * 16) & 0x3fffU;
		} else {
			ct1105_pq_calc_ycbcr_to_ycbcr_q10(&vdp->pq, csc, tuned_csc);
			out_dc_yuv[0] = (u32)(-((64 + bright_delta * 4) * 16384));
		}
		csc = tuned_csc;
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

static u32 ct1105_vdp_pq_status_flags(const struct ct1105_vdp_device *vdp)
{
	u32 st = 0;

	if (vdp->v0_enabled)
		st |= CT_PQ_FLAG_V0_ACTIVE;
	if (!ct1105_pq_color_is_neutral(&vdp->pq))
		st |= CT_PQ_FLAG_GCVM_ACTIVE;
	if (vdp->pq.sharpness > 0U &&
	    (readl(vdp->regs + VDP_VP0_SPCTRL) & VP0_SPCTRL_SHARPEN_EN))
		st |= CT_PQ_FLAG_SHARPEN_ACTIVE;
	return st;
}

static void ct1105_vdp_read_pq(struct ct1105_vdp_device *vdp,
			       struct ct_pq_state *out)
{
	unsigned long flags;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	ct1105_vdp_ensure_pq_init(vdp);
	*out = vdp->pq;
	if (vdp->dhd0_hw_active)
		out->flags = ct1105_vdp_pq_status_flags(vdp);
	spin_unlock_irqrestore(&vdp->reg_lock, flags);
}

static void ct1105_vdp_apply_pq(struct ct1105_vdp_device *vdp,
				const struct ct_pq_state *resolved,
				struct ct_pq_state *out)
{
	unsigned long flags;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	ct1105_vdp_ensure_pq_init(vdp);
	vdp->pq = *resolved;
	if (vdp->dhd0_hw_active) {
		u32 src_h = vdp->v0_last_src_h ? vdp->v0_last_src_h : 1080U;

		ct1105_vdp_program_gcvm(vdp);
		ct1105_vdp_vp0_program_sharpen(vdp, src_h);
		if (vdp->v0_enabled)
			ct1105_vdp_v0_program_hdr_pipe(vdp, src_h);
		writel(0x1U, vdp->regs + VDP_HDR_REGUP);
		writel(0x1U, vdp->regs + VDP_VP0_UPD);
	}
	if (out) {
		*out = vdp->pq;
		if (vdp->dhd0_hw_active)
			out->flags = ct1105_vdp_pq_status_flags(vdp);
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);
}

static DEFINE_MUTEX(ct1105_pq_lock);
static struct ct1105_vdp_device *ct1105_pq_vdp;

static long ct1105_pq_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	void __user *uarg = (void __user *)arg;
	struct ct1105_vdp_device *vdp;
	struct ct_pq_state req, resolved;
	int ret = 0;

	if (cmd != CT_PQ_GET && cmd != CT_PQ_SET)
		return -ENOTTY;

	if (cmd == CT_PQ_SET) {
		if (copy_from_user(&req, uarg, sizeof(req)))
			return -EFAULT;
		ret = ct1105_pq_resolve_state(&req, &resolved);
		if (ret)
			return ret;
	}

	mutex_lock(&ct1105_pq_lock);
	vdp = ct1105_pq_vdp;
	if (!vdp || !vdp->dhd0_hw_active) {
		mutex_unlock(&ct1105_pq_lock);
		return -ENODEV;
	}
	if (cmd == CT_PQ_SET)
		ct1105_vdp_apply_pq(vdp, &resolved, &req);
	else
		ct1105_vdp_read_pq(vdp, &req);
	mutex_unlock(&ct1105_pq_lock);

	if (copy_to_user(uarg, &req, sizeof(req)))
		return -EFAULT;
	return 0;
}

static const struct file_operations ct1105_pq_fops = {
	.owner		= THIS_MODULE,
	.unlocked_ioctl	= ct1105_pq_ioctl,
	.compat_ioctl	= compat_ptr_ioctl,
};

static struct miscdevice ct1105_pq_miscdev = {
	.minor	= MISC_DYNAMIC_MINOR,
	.name	= "ct1105-pq",
	.mode	= 0600,
	.fops	= &ct1105_pq_fops,
};

#define V0_HL_OFFSET			0x000U
#define V0_HC_OFFSET			0x100U
#define V0_VL_OFFSET			0x200U
#define V0_VC_OFFSET			0x300U
#define V0_FILTER_BYTES			0x400U
#define V0_UP_OFFSET			V0_FILTER_BYTES
#define V0_TABLE_BYTES			(2U * V0_FILTER_BYTES)
#define V0_UP_H				BIT(0)
#define V0_UP_V				BIT(1)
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

/* Keep the cold4 1:1 and reduction bank byte-for-byte unchanged. */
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

/*
 * CV200 VDP 8T32P/6T32P/4T32P order. The hardware mirrors the second
 * half of the kernel. Store p/32 for p=0..16, then a zero padding row.
 * Each signed Q9 row sums to 512 and its first moment is 16*p. In
 * particular row 16 is centred at 1/2, not a repeat of row zero.
 * Generated by tools/gen_v0_filters.py; no FP or filtering on the CPU.
 */
static const s16 v0_up_hl[8 * V0_ZME_PHASES] = {
	   6,  -18,   30,  476,   30,  -18,    6,    0,
	   5,  -15,   20,  473,   44,  -22,    7,    0,
	   4,  -12,   10,  471,   56,  -25,    8,    0,
	   3,   -9,    1,  465,   72,  -28,    8,    0,
	   3,   -6,   -7,  454,   91,  -32,    9,    0,
	   2,   -3,  -14,  446,  106,  -35,   10,    0,
	   1,   -1,  -21,  441,  119,  -38,   11,    0,
	   1,    2,  -28,  429,  137,  -41,   12,    0,
	   1,    4,  -33,  414,  158,  -44,   12,    0,
	   0,    6,  -38,  406,  171,  -46,   13,    0,
	   0,    8,  -42,  392,  188,  -48,   14,    0,
	   0,    9,  -46,  379,  206,  -50,   14,    0,
	  -1,   11,  -49,  365,  224,  -52,   14,    0,
	  -1,   12,  -51,  349,  242,  -53,   14,    0,
	  -1,   13,  -53,  333,  260,  -54,   14,    0,
	  -1,   13,  -54,  318,  277,  -55,   14,    0,
	  -1,   14,  -55,  298,  298,  -55,   14,   -1,
};

static const s16 v0_up_vl[6 * V0_ZME_PHASES] = {
	 -24,   58,  444,   58,  -24,    0,
	 -22,   49,  438,   73,  -26,    0,
	 -20,   40,  434,   85,  -28,    1,
	 -18,   32,  427,   99,  -29,    1,
	 -16,   24,  421,  112,  -31,    2,
	 -14,   16,  414,  126,  -32,    2,
	 -12,    9,  404,  143,  -34,    2,
	 -10,    3,  393,  159,  -35,    2,
	  -9,   -3,  387,  170,  -36,    3,
	  -7,   -8,  374,  187,  -37,    3,
	  -6,  -13,  365,  200,  -37,    3,
	  -4,  -18,  353,  215,  -37,    3,
	  -3,  -22,  342,  229,  -37,    3,
	  -2,  -25,  328,  245,  -36,    2,
	  -1,  -28,  316,  258,  -35,    2,
	   0,  -30,  300,  275,  -34,    1,
	   1,  -33,  288,  288,  -33,    1,
};

static const s16 v0_up_chroma[4 * V0_ZME_PHASES] = {
	  80,  352,   80,    0,
	  71,  353,   89,   -1,
	  62,  354,   98,   -2,
	  54,  352,  110,   -4,
	  47,  349,  121,   -5,
	  39,  348,  131,   -6,
	  33,  343,  143,   -7,
	  27,  338,  155,   -8,
	  21,  333,  167,   -9,
	  16,  327,  178,   -9,
	  11,  320,  191,  -10,
	   7,  312,  203,  -10,
	   3,  304,  215,  -10,
	   0,  294,  228,  -10,
	  -3,  285,  239,   -9,
	  -5,  274,  251,   -8,
	  -7,  263,  263,   -7,
};

static void ct1105_v0_init_filters(u8 *page)
{
	u8 *up = page + V0_UP_OFFSET;

	ct1105_v0_linear_filter(page);
	memset(up, 0, V0_FILTER_BYTES);
	ct1105_v0_pack_10bit_bursts(up + V0_HL_OFFSET, v0_up_hl, ARRAY_SIZE(v0_up_hl));
	ct1105_v0_pack_10bit_bursts(up + V0_VL_OFFSET, v0_up_vl, ARRAY_SIZE(v0_up_vl));
	ct1105_v0_pack_10bit_bursts(up + V0_HC_OFFSET, v0_up_chroma, ARRAY_SIZE(v0_up_chroma));
	ct1105_v0_pack_10bit_bursts(up + V0_VC_OFFSET, v0_up_chroma, ARRAY_SIZE(v0_up_chroma));
}

/* Both profiles are immutable after DMA mapping. Only switch addresses
 * under reg_lock, before the V0 shadow registers are latched together.
 */
static void ct1105_v0_select_filters(struct ct1105_vdp_device *vdp, u8 axes)
{
	u32 base = lower_32_bits(vdp->v0_filter_dma);
	u32 h = base + ((axes & V0_UP_H) ? V0_UP_OFFSET : 0);
	u32 v = base + ((axes & V0_UP_V) ? V0_UP_OFFSET : 0);

	if (!vdp->v0_filter_ready || (vdp->v0_coef_loaded && axes == vdp->v0_up_axes))
		return;

	writel(h + V0_HL_OFFSET, vdp->regs + VDP_V0_HLCOEFAD);
	writel(h + V0_HC_OFFSET, vdp->regs + VDP_V0_HCCOEFAD);
	writel(v + V0_VL_OFFSET, vdp->regs + VDP_V0_VLCOEFAD);
	writel(v + V0_VC_OFFSET, vdp->regs + VDP_V0_VCCOEFAD);
	dma_wmb();
	writel(readl(vdp->regs + VDP_V0_PARAUP) | V0_PARAUP_ZME_ALL,
	       vdp->regs + VDP_V0_PARAUP);
	vdp->v0_up_axes = axes;
	vdp->v0_coef_loaded = true;
}

static const u32 ct1105_vdp_v0_formats[] = {
	DRM_FORMAT_NV12,
	DRM_FORMAT_NV21,
};

#ifdef CT1105_HDMI_INTEGRATED
/* Round both edges independently to even pixels so adjacent video windows
 * share an edge after 2/3 scaling. Input was clipped by the DRM helper.
 */
static void ct1105_v0_reduce(u32 *origin, u32 *length)
{
	u32 end = (*origin + *length + 1U) / 3U * 2U;

	*origin = (*origin + 1U) / 3U * 2U;
	*length = end - *origin;
}
#endif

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
#ifdef CT1105_HDMI_INTEGRATED
	if (to_ct1105_vdp(plane->dev)->hd720) {
		u32 x = max(0, new_state->dst.x1) & ~1U;
		u32 y = max(0, new_state->dst.y1) & ~1U;

		ct1105_v0_reduce(&x, &dst_w);
		ct1105_v0_reduce(&y, &dst_h);
		if (src_w > 8U * dst_w || src_h > 8U * dst_h)
			return -ERANGE;
	}
#endif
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
	u32 voffset = 0;
	u8 up_axes = 0;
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
#ifdef CT1105_HDMI_INTEGRATED
	if (vdp->hd720) {
		ct1105_v0_reduce(&dst_x, &dst_w);
		ct1105_v0_reduce(&dst_y, &dst_h);
		crtc_w = 1280;
		crtc_h = 720;
	}
#endif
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

	/* Compare final geometry, after HDMI sizing, clipping and decimation. */
	if (vdp->v0_filter_ready) {
		if (dst_w > src_w)
			up_axes |= V0_UP_H;
		if (dst_h > zme_in_h) {
			up_axes |= V0_UP_V;
			/* Progressive 420 -> 422: signed Q12 C offset in the
			 * low half of both field registers, Y offset stays zero.
			 */
			voffset = (u16)-512;
		}
	}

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

		/* Preserve firmware's 1-tap/mid settings outside vertical enlargement. */
		if (!(vdp->v0_up_axes & V0_UP_V))
			vdp->v0_saved_vsp = readl(vdp->regs + VDP_V0_ZME_VSP) &
				(V0_ZME_VSP_1TAP_EN | V0_ZME_VSP_MID_EN);
		if (!(up_axes & V0_UP_V))
			zme_vsp |= vdp->v0_saved_vsp;
		ct1105_v0_select_filters(vdp, up_axes);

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

		/* Hardware ZME ratios and progressive phase offsets. */
		writel(0, vdp->regs + VDP_V0_ZME_HLOFFSET);
		writel(0, vdp->regs + VDP_V0_ZME_HCOFFSET);
		writel(voffset, vdp->regs + VDP_V0_ZME_VOFFSET);
		writel(voffset, vdp->regs + VDP_V0_ZME_VBOFFSET);
		writel(zme_hsp, vdp->regs + VDP_V0_ZME_HSP);
		writel((readl(vdp->regs + VDP_V0_ZME_VSP) &
			~(V0_ZME_VSP_FMT_MASK | V0_ZME_VSP_VCFIR_EN |
			  V0_ZME_VSP_VLFIR_EN | V0_ZME_VSP_VTAP_REDUCE |
			  V0_ZME_VSP_1TAP_EN | V0_ZME_VSP_MID_EN |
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

		vdp->v0_last_src_h = src_h;
		/* Program VDM -> VCVM SDR video color pipe + VP0 HiPQ sharpen */
		ct1105_vdp_v0_program_hdr_pipe(vdp, src_h);
		ct1105_vdp_vp0_program_sharpen(vdp, src_h);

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
		vdp->v0_coef_loaded = false;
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

#ifdef CT1105_HDMI_INTEGRATED
/* HWC keeps its 1080p canvas. Revalidate and replay the current primary and
 * video planes as one blocking DRM commit, even when Android is idle. The
 * modeset locks serialize this with userspace state swaps. Drain an already
 * queued nonblocking commit before changing the geometry it will read.
 */
static int ct1105_vdp_recompose(struct ct1105_vdp_device *vdp, bool hd720,
				struct drm_modeset_acquire_ctx *ctx)
{
	struct drm_crtc *crtc = &vdp->crtc;
	struct drm_crtc_state *cs;
	struct drm_atomic_state *state;
	int ret;

	if (vdp->hd720 == hd720)
		return 0;
	ret = drm_crtc_commit_wait(crtc->state->commit);
	if (ret)
		return ret;
	if (!crtc->state->active) {
		if (hd720)
			return -EAGAIN;
		vdp->hd720 = false;
		return 0;
	}
	state = drm_atomic_state_alloc(&vdp->drm);
	if (!state)
		return -ENOMEM;
	state->acquire_ctx = ctx;
	cs = drm_atomic_get_crtc_state(state, crtc);
	if (IS_ERR(cs)) {
		ret = PTR_ERR(cs);
		goto put;
	}
	ret = drm_atomic_add_affected_planes(state, crtc);
	if (ret)
		goto put;
	vdp->hd720 = hd720;
	ret = drm_atomic_commit(state);
	if (ret)
		vdp->hd720 = !hd720;
put:
	drm_atomic_state_put(state);
	return ret;
}

static int ct1105_vdp_resize(void *data, bool hd720)
{
	struct ct1105_vdp_device *vdp = data;
	struct drm_device *drm = &vdp->drm;
	struct drm_modeset_acquire_ctx ctx;
	int ret;

	DRM_MODESET_LOCK_ALL_BEGIN(drm, ctx, 0, ret);
	ret = ct1105_vdp_recompose(vdp, hd720, &ctx);
	DRM_MODESET_LOCK_ALL_END(drm, ctx, ret);
	return ret;
}
#endif

/* On-demand V0 metadata only. Never expose framebuffer contents or DMA addresses. */
static ssize_t v0_zme_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct ct1105_vdp_device *vdp = dev_get_drvdata(dev);
	unsigned long flags;
	u32 ctrl, in, out, crop, draw, first, last, hsp, vsp, vsr, off, boff;
	u32 ready, loaded, axes, bank = 0, sw, dirty, mix, prio, canvas, mute, dhd;
	u64 irq_ns, vblanks;

	if (!vdp || !vdp->dhd0_hw_active)
		return -ENODEV;

	vblanks = drm_crtc_vblank_count(&vdp->crtc);
	spin_lock_irqsave(&vdp->reg_lock, flags);
	irq_ns = vdp->vblank_clock.last_irq_ns;
	sw = vdp->v0_enabled;
	dirty = vdp->v0_dirty;
	ready = vdp->v0_filter_ready;
	loaded = vdp->v0_coef_loaded;
	axes = vdp->v0_up_axes;
	dhd = !!(readl(vdp->regs + VDP_DHD0_CTRL) & DHD0_CTRL_INTF_EN);
	ctrl = readl(vdp->regs + VDP_V0_CTRL);
	in = readl(vdp->regs + VDP_V0_IRESO);
	out = readl(vdp->regs + VDP_V0_ORESO);
	crop = readl(vdp->regs + VDP_V0_CROP);
	draw = readl(vdp->regs + VDP_V0_DRAW_MODE) & V0_DRAW_MODE_MASK;
	first = readl(vdp->regs + VDP_V0_DFPOS);
	last = readl(vdp->regs + VDP_V0_DLPOS);
	hsp = readl(vdp->regs + VDP_V0_ZME_HSP);
	vsp = readl(vdp->regs + VDP_V0_ZME_VSP);
	vsr = readl(vdp->regs + VDP_V0_ZME_VSR) & 0xffff;
	off = readl(vdp->regs + VDP_V0_ZME_VOFFSET);
	boff = readl(vdp->regs + VDP_V0_ZME_VBOFFSET);
	canvas = readl(vdp->regs + VDP_VP0_IRESO);
	mix = readl(vdp->regs + VDP_CBM_MIX1) & 0xff;
	prio = readl(vdp->regs + VDP_MIXV0_PRIO) & 0xff;
	mute = !!(readl(vdp->regs + VDP_VP0_CTRL) & VP0_CTRL_MUTE_EN);
	if (ready && loaded) {
		u32 up = lower_32_bits(vdp->v0_filter_dma) + V0_UP_OFFSET;

		if (readl(vdp->regs + VDP_V0_HLCOEFAD) == up + V0_HL_OFFSET)
			bank |= BIT(0);
		if (readl(vdp->regs + VDP_V0_HCCOEFAD) == up + V0_HC_OFFSET)
			bank |= BIT(1);
		if (readl(vdp->regs + VDP_V0_VLCOEFAD) == up + V0_VL_OFFSET)
			bank |= BIT(2);
		if (readl(vdp->regs + VDP_V0_VCCOEFAD) == up + V0_VC_OFFSET)
			bank |= BIT(3);
	}
	spin_unlock_irqrestore(&vdp->reg_lock, flags);

	return sysfs_emit(buf,
		"dhd=%u sw=%u hw=%u dirty=%u ready=%u loaded=%u axes=%u bank=%u "
		"ctrl=0x%08x in=0x%08x out=0x%08x crop=0x%08x draw=%u "
		"first=0x%08x last=0x%08x hsp=0x%08x vsp=0x%08x vsr=0x%04x "
		"off=0x%08x boff=0x%08x canvas=0x%08x mix=%u prio=%u mute=%u "
		"vblanks=%llu irq_ns=%llu\n",
		dhd, sw, !!(ctrl & V0_CTRL_SURFACE_EN), dirty, ready, loaded, axes, bank,
		ctrl, in, out, crop, draw, first, last, hsp, vsp, vsr, off, boff,
		canvas, mix, prio, mute, (unsigned long long)vblanks,
		(unsigned long long)irq_ns);
}
static DEVICE_ATTR(v0_zme, 0400, v0_zme_show, NULL);

static ssize_t hipq_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct ct1105_vdp_device *vdp = dev_get_drvdata(dev);
	struct ct_pq_state pq;
	struct ct1105_pq_rgb_gain gain;
	unsigned long flags;
	u32 cbm601, v0, gcvm_ctrl, spctrl, spgain;
	s32 gcvm_c00, gcvm_dc0, vdm_c00;

	if (!vdp || !vdp->dhd0_hw_active)
		return -ENODEV;

	spin_lock_irqsave(&vdp->reg_lock, flags);
	ct1105_vdp_ensure_pq_init(vdp);
	pq = vdp->pq;
	pq.flags = ct1105_vdp_pq_status_flags(vdp);
	gain = ct1105_pq_eyecare_gains[pq.eyecare];
	cbm601 = vdp->cbm_is_601;
	v0 = vdp->v0_enabled;
	gcvm_ctrl = readl(vdp->regs + VDP_GCVM_CTRL);
	gcvm_c00 = (s16)(readl(vdp->regs + VDP_GCVM_OMAP_RGB2YUV0) & 0xffffU);
	gcvm_dc0 = (s32)readl(vdp->regs + VDP_GCVM_OUT_DC(0));
	vdm_c00 = (s16)(readl(vdp->regs + VDP_VDM_IMAP0_YUV2RGB(0)) & 0xffffU);
	spctrl = readl(vdp->regs + VDP_VP0_SPCTRL);
	spgain = readl(vdp->regs + VDP_VP0_SPGAIN);
	spin_unlock_irqrestore(&vdp->reg_lock, flags);

	return sysfs_emit(buf,
		"preset=%u eyecare=%u bright=%u contrast=%u sat=%u hue=%u sharp=%u "
		"rgain=%u ggain=%u bgain=%u flags=0x%x cbm601=%u v0=%u "
		"gcvm_ctrl=0x%08x gcvm_c00=%d gcvm_dc0=%d vdm_c00=%d "
		"spctrl=0x%08x spgain=0x%08x\n",
		pq.preset, pq.eyecare, pq.brightness, pq.contrast, pq.saturation,
		pq.hue, pq.sharpness, gain.r, gain.g, gain.b, pq.flags, cbm601, v0,
		gcvm_ctrl, gcvm_c00, gcvm_dc0, vdm_c00, spctrl, spgain);
}
static DEVICE_ATTR(hipq, 0400, hipq_show, NULL);

static struct attribute *ct1105_zme_attrs[] = {
	&dev_attr_v0_zme.attr,
	&dev_attr_hipq.attr,
	NULL,
};

static const struct attribute_group ct1105_zme_group = {
	.attrs = ct1105_zme_attrs,
};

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
	if (vdp->dhd0_hw_active) {
		unsigned long pq_flags;

		spin_lock_irqsave(&vdp->reg_lock, pq_flags);
		ct1105_vdp_ensure_pq_init(vdp);
		spin_unlock_irqrestore(&vdp->reg_lock, pq_flags);
	}
	ct1105_vdp_preserve_early_scanout(vdp);
	if (vdp->dhd0_hw_active) {
		ct1105_gp0_map_filter(vdp);
		ct1105_v0_map_filter(vdp);
	}

	vdp->irq = platform_get_irq_optional(pdev, 0);
	if (vdp->irq > 0) {
		if (vdp->dhd0_hw_active) {
			writel(readl(vdp->regs + VDP_INTMSK) & ~VDP_INT_BOOT_MASK,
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

	if (devm_device_add_group(dev, &ct1105_zme_group))
		dev_warn(dev, "V0 status unavailable\n");

	if (vdp->dhd0_hw_active) {
		ct1105_pq_miscdev.parent = dev;
		ret = misc_register(&ct1105_pq_miscdev);
		if (ret) {
			dev_warn(dev, "HiPQ control device unavailable (%d)\n", ret);
		} else {
			mutex_lock(&ct1105_pq_lock);
			ct1105_pq_vdp = vdp;
			mutex_unlock(&ct1105_pq_lock);
			vdp->pq_registered = true;
		}
	}

#ifdef CT1105_HDMI_INTEGRATED
	if (vdp->dhd0_hw_active) {
		ret = ct_hdmi_register(dev, vdp, vdp->gp0_filter_ready && vdp->v0_filter_ready ?
				       ct1105_vdp_resize : NULL);
		if (ret)
			dev_warn(dev, "external HDMI unavailable (%d), keeping LCD\n", ret);
		else
			vdp->hdmi_registered = true;
	}
#endif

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

	if (vdp->pq_registered) {
		mutex_lock(&ct1105_pq_lock);
		if (ct1105_pq_vdp == vdp)
			ct1105_pq_vdp = NULL;
		mutex_unlock(&ct1105_pq_lock);
		misc_deregister(&ct1105_pq_miscdev);
		vdp->pq_registered = false;
	}
#ifdef CT1105_HDMI_INTEGRATED
	if (vdp->hdmi_registered)
		ct_hdmi_unregister(&pdev->dev);
#endif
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
	bool need_gp0_filter = gp0_720p;
	int ret;

#ifdef CT1105_HDMI_INTEGRATED
	need_gp0_filter = true;
#endif
	/* v7 has a built-in display engine and no documented coefficient-DMA
	 * drain on removal. Keep one immutable, dedicated page for this boot.
	 * The optional HDMI path needs GP0 even for a full-size primary.
	 */
	if (IS_BUILTIN(CONFIG_DRM_CT1105_VDP)) {
		BUILD_BUG_ON(V0_TABLE_BYTES > PAGE_SIZE);
		v0_filter_page = alloc_page(GFP_KERNEL | GFP_DMA32 | __GFP_ZERO);
		if (v0_filter_page)
			ct1105_v0_init_filters(page_address(v0_filter_page));
	}
	if (need_gp0_filter && IS_BUILTIN(CONFIG_DRM_CT1105_VDP)) {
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
