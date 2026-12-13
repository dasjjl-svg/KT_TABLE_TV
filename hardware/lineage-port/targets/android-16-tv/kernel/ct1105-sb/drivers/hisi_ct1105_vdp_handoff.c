// SPDX-License-Identifier: GPL-2.0
/*
 * HiSilicon Hi3798CV200 VDP G0 -> simpledrm scanout handoff for Kaonmedia CT1105-SB
 *
 * CT1105-SB routes Hi3798CV200 VDP DHD0 (1920x1080p60) through internal HDMI TX
 * into the on-board Realtek RTD2313E scaler driving the built-in 15.6" FHD LCD.
 * Fastboot initializes VDP + DHD0 + HDMI TX + G0 for the boot splash, but its G0
 * buffer sits in unreserved boot memory (or uses HiSilicon graphic decompression).
 *
 * Running at subsys_initcall (before simpledrm probes at device_initcall), this
 * driver:
 *   1. Verifies the board is "kaonmedia,ct1105-sb" and locates /chosen/framebuffer.
 *   2. Initializes the reserved no-map scanout region (0x3e000000, 1920x1080x4),
 *      preserving any uncompressed 1080p bootloader splash if valid, else painting
 *      a clean dark diagnostic frame so LCD scanout is immediately visible.
 *   3. Checks VDP DHD0_CTRL.intf_en (0xf8ccc000 bit 31); if active, configures VDP
 *      G0 (0xf8cc7000) for uncompressed ARGB8888, physical DDR SMMU bypass, non-secure
 *      DDR aperture, 100% opaque global alpha (so both XRGB8888 and ARGB8888 planes
 *      render opaquely), 1:1 GP0 1920x1080 pass-through without 720p ZME blur, and
 *      latches shadow registers via G0_UPD/GP0_UPD.
 *   4. Releases its temporary mappings so simpledrm acquires 0x3e000000 cleanly.
 *
 * Register offsets verified against HiSTBLinuxV100R005C00SPC041B020 hi_reg_vdp.h.
 */

#define pr_fmt(fmt) "ct1105-vdp: " fmt

#include <linux/init.h>
#include <linux/io.h>
#include <linux/ioport.h>
#include <linux/kernel.h>
#include <linux/mm.h>
#include <linux/of.h>
#include <linux/of_address.h>
#include <linux/types.h>

#define HI3798CV200_VDP_PHYS_BASE	0xf8cc0000UL
#define HI3798CV200_VDP_MMIO_SIZE	0x00010000UL

/* VDP G0 graphics layer registers (offset from 0xf8cc0000) */
#define VDP_G0_CTRL			0x7000
#define VDP_G0_UPD			0x7004
#define VDP_G0_ADDR			0x7010
#define VDP_G0_NADDR			0x7018
#define VDP_G0_STRIDE			0x701c
#define VDP_G0_IRESO			0x7020
#define VDP_G0_SFPOS			0x7024
#define VDP_G0_SMMU_BYPASS0		0x7028
#define VDP_G0_CBMPARA			0x7030
#define VDP_G0_DFPOS			0x7080
#define VDP_G0_DLPOS			0x7084
#define VDP_G0_VFPOS			0x7088
#define VDP_G0_VLPOS			0x708c

/* G0_CTRL bitfields (U_G0_CTRL in hi_reg_vdp.h) */
#define G0_CTRL_IFMT_MASK		0x000000ffU
#define G0_CTRL_IFMT_ARGB8888		0x00000068U
#define G0_CTRL_CMP_MODE		BIT(21)
#define G0_CTRL_LOSSLESS_A		BIT(22)
#define G0_CTRL_LOSSLESS		BIT(23)
#define G0_CTRL_DCMP_EN			BIT(25)
#define G0_CTRL_MUTE_EN			BIT(28)
#define G0_CTRL_NOSEC_FLAG		BIT(30)
#define G0_CTRL_SURFACE_EN		BIT(31)

/* G0_SMMU_BYPASS0 bitfields: bypass_2d (bit 0) | r_bypass_3d (bit 1) */
#define G0_SMMU_BYPASS_2D_3D		0x00000003U

/* G0_CBMPARA: galpha=0xff [7:0], palpha_range=1 [8], palpha_en=0 [12], key_en=0 [14] */
#define G0_CBMPARA_OPAQUE_RGB		0x000001ffU

/* VDP GP0 graphics composer / ZME scaler registers */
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

#define GP0_CTRL_MUTE_EN		BIT(30)
#define GP0_ZME_ENABLE_BIT		BIT(31)

/* VDP DHD0 HD display timing engine */
#define VDP_DHD0_CTRL			0xc000
#define DHD0_CTRL_INTF_EN		BIT(31)

#define VDP_STRIDE_ALIGN		16U

static void __init ct1105_paint_initial_canvas(u32 __iomem *fb_va, u32 width,
					       u32 height, u32 stride_bytes)
{
	u32 pitch_px = stride_bytes / 4;
	u32 y, x;

	for (y = 0; y < height; y++) {
		u32 color = (y < 4) ? 0xff2882f0U : 0xff101622U;
		u32 __iomem *row = fb_va + (size_t)y * pitch_px;

		for (x = 0; x < width; x++)
			writel_relaxed(color, row + x);
	}
}

static bool __init ct1105_try_preserve_boot_splash(void __iomem *dst_fb,
						   u32 old_ctrl, u32 old_addr,
						   u32 old_stride_reg,
						   u32 old_ireso, u32 width,
						   u32 height, u32 stride_bytes,
						   resource_size_t dst_phys)
{
	u32 old_w = (old_ireso & 0xfffU) + 1U;
	u32 old_h = ((old_ireso >> 12) & 0xfffU) + 1U;
	u32 old_stride = (old_stride_reg & 0xffffU) * VDP_STRIDE_ALIGN;
	size_t bytes = (size_t)stride_bytes * height;
	void *src_ram;

	if (!(old_ctrl & G0_CTRL_SURFACE_EN))
		return false;
	if (old_ctrl & G0_CTRL_DCMP_EN)
		return false;
	if ((old_ctrl & G0_CTRL_IFMT_MASK) != G0_CTRL_IFMT_ARGB8888)
		return false;
	if (old_w != width || old_h != height || old_stride != stride_bytes)
		return false;
	if (old_addr < 0x00100000U || (old_addr & 0xfU))
		return false;
	if ((u64)old_addr + bytes > 0x7bf00000ULL)
		return false;
	if (old_addr == (u32)dst_phys)
		return true;

	if (pfn_is_map_memory(PHYS_PFN(old_addr))) {
		src_ram = memremap(old_addr, bytes, MEMREMAP_WB);
		if (!src_ram)
			return false;
		memcpy_toio(dst_fb, src_ram, bytes);
		memunmap(src_ram);
		return true;
	}

	return false;
}

static int __init hisi_ct1105_vdp_handoff_init(void)
{
	struct device_node *fb_np;
	struct resource fb_res;
	u32 width = 0, height = 0, stride = 0;
	resource_size_t fb_bytes;
	void __iomem *fb_va;
	void __iomem *vdp;
	u32 dhd0_ctrl, g0_ctrl, g0_addr, g0_stride, g0_ireso, g0_smmu;
	u32 gp0_ctrl, gp0_oreso, gp0_ireso, target_reso;
	bool preserved;
	int ret;

	if (!of_machine_is_compatible("kaonmedia,ct1105-sb"))
		return 0;

	if (!of_chosen)
		return 0;

	fb_np = of_get_compatible_child(of_chosen, "simple-framebuffer");
	if (!fb_np)
		return 0;

	ret = of_address_to_resource(fb_np, 0, &fb_res);
	of_property_read_u32(fb_np, "width", &width);
	of_property_read_u32(fb_np, "height", &height);
	of_property_read_u32(fb_np, "stride", &stride);
	of_node_put(fb_np);

	if (ret || !width || !height || !stride) {
		pr_err("invalid simple-framebuffer DT properties (ret=%d %ux%u stride=%u)\n",
		       ret, width, height, stride);
		return 0;
	}

	fb_bytes = (resource_size_t)stride * height;
	if (fb_res.start >= 0x40000000ULL || (fb_res.start & 0xfULL) ||
	    resource_size(&fb_res) < fb_bytes || (stride % VDP_STRIDE_ALIGN) != 0) {
		pr_err("framebuffer %pa size %pa outside VDP 32-bit aligned DMA window\n",
		       &fb_res.start, &fb_bytes);
		return 0;
	}

	fb_va = ioremap_wc(fb_res.start, fb_bytes);
	if (!fb_va) {
		pr_err("ioremap_wc(%pa, %pa) failed (check reserved-memory no-map)\n",
		       &fb_res.start, &fb_bytes);
		return 0;
	}

	vdp = ioremap(HI3798CV200_VDP_PHYS_BASE, HI3798CV200_VDP_MMIO_SIZE);
	if (!vdp) {
		pr_err("ioremap VDP 0x%lx failed\n", HI3798CV200_VDP_PHYS_BASE);
		iounmap(fb_va);
		return 0;
	}

	dhd0_ctrl = readl(vdp + VDP_DHD0_CTRL);
	g0_ctrl = readl(vdp + VDP_G0_CTRL);
	g0_addr = readl(vdp + VDP_G0_ADDR);
	g0_stride = readl(vdp + VDP_G0_STRIDE);
	g0_ireso = readl(vdp + VDP_G0_IRESO);
	gp0_ctrl = readl(vdp + VDP_GP0_CTRL);
	gp0_oreso = readl(vdp + VDP_GP0_ORESO);
	gp0_ireso = readl(vdp + VDP_GP0_IRESO);

	pr_info("boot state: DHD0_CTRL=0x%08x G0_CTRL=0x%08x G0_ADDR=0x%08x G0_STRIDE=0x%08x G0_IRESO=0x%08x GP0_IRESO=0x%08x GP0_ORESO=0x%08x\n",
		dhd0_ctrl, g0_ctrl, g0_addr, g0_stride, g0_ireso, gp0_ireso, gp0_oreso);

	preserved = ct1105_try_preserve_boot_splash(fb_va, g0_ctrl, g0_addr,
						    g0_stride, g0_ireso,
						    width, height, stride,
						    fb_res.start);
	if (!preserved)
		ct1105_paint_initial_canvas(fb_va, width, height, stride);

	/* Ensure all initial pixels reach physical DDR before VDP G0 DMA reads them. */
	dsb(sy);

	if (!(dhd0_ctrl & DHD0_CTRL_INTF_EN)) {
		pr_warn("DHD0_CTRL.intf_en is 0; prepared %ux%u RAM canvas at %pa without touching VDP registers\n",
			width, height, &fb_res.start);
		goto out_unmap;
	}

	target_reso = (((height - 1U) & 0xfffU) << 12) | ((width - 1U) & 0xfffU);

	/* 1. Bypass VDP G0 SMMU so G0_ADDR is physical non-secure DDR. */
	g0_smmu = readl(vdp + VDP_G0_SMMU_BYPASS0) | G0_SMMU_BYPASS_2D_3D;
	writel(g0_smmu, vdp + VDP_G0_SMMU_BYPASS0);

	/* 2. Point G0 surface & stride to 0x3e000000 (16-byte units). */
	writel((u32)fb_res.start, vdp + VDP_G0_ADDR);
	writel((u32)fb_res.start, vdp + VDP_G0_NADDR);
	writel((g0_stride & ~0xffffU) | (stride / VDP_STRIDE_ALIGN), vdp + VDP_G0_STRIDE);
	writel(0, vdp + VDP_G0_SFPOS);
	writel(target_reso, vdp + VDP_G0_IRESO);
	writel(0, vdp + VDP_G0_DFPOS);
	writel(target_reso, vdp + VDP_G0_DLPOS);
	writel(0, vdp + VDP_G0_VFPOS);
	writel(target_reso, vdp + VDP_G0_VLPOS);
	writel(G0_CBMPARA_OPAQUE_RGB, vdp + VDP_G0_CBMPARA);

	/* 3. Uncompressed linear ARGB8888, non-secure DDR, unmuted, enabled. */
	g0_ctrl &= ~(G0_CTRL_IFMT_MASK | G0_CTRL_CMP_MODE | G0_CTRL_LOSSLESS_A |
		     G0_CTRL_LOSSLESS | G0_CTRL_DCMP_EN | G0_CTRL_MUTE_EN);
	g0_ctrl |= G0_CTRL_IFMT_ARGB8888 | G0_CTRL_NOSEC_FLAG | G0_CTRL_SURFACE_EN;
	writel(g0_ctrl, vdp + VDP_G0_CTRL);

	/*
	 * 4. If Fastboot configured GP0 for 720p->1080p ZME upscaling while DHD0/GP0
	 * output is 1920x1080, switch GP0 input to 1:1 1920x1080 and disable ZME.
	 */
	if (gp0_oreso == target_reso && gp0_ireso != target_reso) {
		u32 hsp = readl(vdp + VDP_GP0_ZME_HSP) & ~GP0_ZME_ENABLE_BIT;
		u32 vsp = readl(vdp + VDP_GP0_ZME_VSP) & ~GP0_ZME_ENABLE_BIT;

		writel(target_reso, vdp + VDP_GP0_IRESO);
		writel(0, vdp + VDP_GP0_DFPOS);
		writel(target_reso, vdp + VDP_GP0_DLPOS);
		writel(0, vdp + VDP_GP0_VFPOS);
		writel(target_reso, vdp + VDP_GP0_VLPOS);
		writel(hsp, vdp + VDP_GP0_ZME_HSP);
		writel(vsp, vdp + VDP_GP0_ZME_VSP);
	}
	writel(0xffU, vdp + VDP_GP0_GALPHA);
	writel(gp0_ctrl & ~GP0_CTRL_MUTE_EN, vdp + VDP_GP0_CTRL);

	/* 5. Latch GP0 and G0 shadow registers at next VSync. */
	writel(0x1U, vdp + VDP_GP0_UPD);
	writel(0x1U, vdp + VDP_G0_UPD);

	pr_info("handed off VDP G0 -> %pa (%ux%u stride=%u ARGB8888, splash_preserved=%d)\n",
		&fb_res.start, width, height, stride, preserved ? 1 : 0);

out_unmap:
	iounmap(vdp);
	iounmap(fb_va);
	return 0;
}
subsys_initcall(hisi_ct1105_vdp_handoff_init);
