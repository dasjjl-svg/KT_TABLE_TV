// SPDX-License-Identifier: GPL-2.0
/*
 * HiSilicon Hi3798CV200 Platform Early Hardware Init for Kaonmedia CT1105-SB
 * (USB2 InnoPHY 480M + USB3 DWC3 Host + PCIe COMBPHY1/QCA6174A + I2C0..4 CRG + Mali-T720 CRG)
 *
 * Cross-verified instruction-for-instruction against stock CT1105-SB kernel
 * (mmcblk0p18.analysis.elf):
 *   - hiclk_enable_usb2       @ 0xa0539854..0xa0539bf0 (EHCI 0xf9890000 + OHCI 0xf9880000)
 *   - hiclk_enable_usb3_host0 @ 0xa0539d50..0xa053a0bc (xHCI0 0xf98a0000: USB2 PHY1 port0 + COMBPHY0)
 *   - hiclk_enable_usb3_host1 @ 0xa053a0d4..0xa053a5a8 (xHCI1 0xf98b0000: USB2 PHY2 port0, COMBPHY1=PCIe)
 *   - hiclk_enable_pcie       @ 0xa053ac80..0xa053b108 (COMBPHY1 100M REFCLK -> rails -> PERST# -> nano_phy)
 *   - I2C_EnableClock         @ 0xa06a71f0..0xa06a729c (CRG27 0xf8a2206c clk bits 0..16 + srst bits 1..17)
 *   - hiclk_enable_gpu        @ 0xa053a740..0xa053a820 (CRG53 0xf8a220d4 + CRG73 0xf8a22124 400 MHz mux)
 */

#define pr_fmt(fmt) "ct1105-init: " fmt

#include <linux/delay.h>
#include <linux/init.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/of.h>
#include <linux/types.h>

#define HI3798CV200_PERI_PHYS		0xf8a20000UL
#define HI3798CV200_PERI_SIZE		0x00001000UL
#define PERI_CTRL_STRAP			0x008
#define PERI_USB0_PHY1			0x120
#define PERI_USB1_PHY2			0x124
#define PERI_USB3_UTMI_MUX		0x12c
#define PERI_USB6_XHCI1_MODE		0x13c
#define PERI_COMBPHY1_CFG		0x858

#define HI3798CV200_CRG_PHYS		0xf8a22000UL
#define HI3798CV200_CRG_SIZE		0x00001000UL
#define CRG27_I2C			0x06c
#define CRG44_USB3			0x0b0
#define CRG46_USB2			0x0b8
#define CRG47_USB2_PHY			0x0bc
#define CRG53_GPU			0x0d4
#define CRG73_GPU_LP			0x124
#define CRG85_GPU_STAT			0x154
#define CRG98_COMBPHY			0x188
#define CRG99_PCIE			0x18c

#define HI3798CV200_XHCI0_PHYS		0xf98a0000UL
#define HI3798CV200_XHCI1_PHYS		0xf98b0000UL
#define HI3798CV200_XHCI_SIZE		0x00010000UL

#define HI3798CV200_GPIO3_PHYS		0xf8b23000UL
#define HI3798CV200_GPIO6_PHYS		0xf8b26000UL
#define HI3798CV200_GPIO7_PHYS		0xf8b27000UL
#define PL061_GPIO_DIR			0x400

#define DWC3_GTXTHRCFG			0xc108
#define DWC3_GRXTHRCFG			0xc10c
#define DWC3_GCTL			0xc110
#define DWC3_GUSB2PHYCFG0		0xc200
#define DWC3_GUSB3PIPECTL0		0xc2c0

static void inno_phy_write(void __iomem *peri, u32 reg_off, u32 port, u32 addr, u32 data)
{
	u32 base = (data & 0xffU) | ((addr & 0xffU) << 8) | ((port & 0x7U) << 16) | 0x00a00000U;

	writel(base, peri + reg_off);
	writel(base | 0x00400000U, peri + reg_off);
	writel(base, peri + reg_off);
}

static void combphy1_nano_write(void __iomem *peri, u32 addr, u32 data)
{
	u32 v = readl(peri + PERI_COMBPHY1_CFG);

	v &= ~0x00f1f000U;
	v |= ((data & 0xfU) << 20) | ((addr & 0x1fU) << 12);
	writel(v, peri + PERI_COMBPHY1_CFG);
	writel(v | 0x01000000U, peri + PERI_COMBPHY1_CFG);
	writel(v, peri + PERI_COMBPHY1_CFG);
}

static void ct1105_init_i2c_clocks(void __iomem *crg)
{
	u32 v;

	/*
	 * Stock I2C_EnableClock (@ 0xa06a71f0) & I2C_Reset (@ 0xa06a75b0):
	 *   CRG27 (0xf8a2206c) has 6 nibbles (QAMC_I2C at bit 0, STD_I2C0..4 at bits 4,8,12,16,20):
	 *   clear soft-reset bits 1,5,9,13,17,21 (~0x00222222) and enable clock gate bits
	 *   0,4,8,12,16,20 (0x00111111) matching upstream crg-hi3798cv200.c.
	 */
	v = (readl(crg + CRG27_I2C) & 0xffddddddU) | 0x00111111U;
	writel(v, crg + CRG27_I2C);
	udelay(20);
}

static void ct1105_init_pcie_and_wireless(void __iomem *crg, void __iomem *peri)
{
	void __iomem *g3, *g6, *g7;
	u32 v;

	/*
	 * Complete stock hiclk_enable_pcie (@ 0xa053ac80..0xa053b108):
	 * PCIe CEM spec requires 100 MHz REFCLK (COMBPHY1 CLKREF_OUT_OEN) to be
	 * stable BEFORE releasing PERST# (GPIO3_4) on QCA6174A.
	 */
	v = readl(peri + PERI_CTRL_STRAP);
	if ((v & 0x00001800U) != 0U) {
		v &= ~0x00001800U; /* Route COMBPHY1 to PCIe (mode 0) */
		writel(v, peri + PERI_CTRL_STRAP);
	}

	/* Clear COMBPHY1 codec bypass (bit 31) */
	v = readl(peri + PERI_COMBPHY1_CFG) & ~0x80000000U;
	writel(v, peri + PERI_COMBPHY1_CFG);

	/* Configure CRG98 COMBPHY1 100 MHz clock mux and deassert POR reset */
	v = readl(crg + CRG98_COMBPHY) & ~0x00002000U;
	writel(v, crg + CRG98_COMBPHY);
	v |= 0x00001000U;
	writel(v, crg + CRG98_COMBPHY);
	v &= ~0x00000100U;
	writel(v, crg + CRG98_COMBPHY);

	v = readl(crg + CRG99_PCIE) & ~0x00000080U;
	writel(v, crg + CRG99_PCIE);

	v = (readl(crg + CRG98_COMBPHY) & ~0x00000c00U) | 0x00000800U;
	writel(v, crg + CRG98_COMBPHY);
	v |= 0x00000100U;
	writel(v, crg + CRG98_COMBPHY);
	udelay(100);
	v &= ~0x00001000U;
	writel(v, crg + CRG98_COMBPHY);
	msleep(2);

	/* Enable 100 MHz EP reference clock output (COMBPHY_CLKREF_OUT_OEN = bit 0) */
	v = readl(peri + PERI_COMBPHY1_CFG) | 0x00000001U;
	writel(v, peri + PERI_COMBPHY1_CFG);
	msleep(10);

	/*
	 * Power on wireless/BT module rails and pulse PERST# while 100 MHz REFCLK is live.
	 * Stock speaker_unmute (@ 0xe08..0xe2e) also drives GPIO3_2 (HI_UNF_GPIO 0x1a = 26,
	 * BT_REG_ON / wireless BT enable): 0 -> 100 ms -> 1. Never touch GPIO7_4 (USB_PWREN).
	 */
	g3 = ioremap(HI3798CV200_GPIO3_PHYS, 0x1000UL);
	g6 = ioremap(HI3798CV200_GPIO6_PHYS, 0x1000UL);
	g7 = ioremap(HI3798CV200_GPIO7_PHYS, 0x1000UL);
	if (g3 && g6 && g7) {
		writel(readl(g3 + PL061_GPIO_DIR) | 0x15U, g3 + PL061_GPIO_DIR);
		writel(readl(g6 + PL061_GPIO_DIR) | 0x10U, g6 + PL061_GPIO_DIR);
		writel(readl(g7 + PL061_GPIO_DIR) | 0x09U, g7 + PL061_GPIO_DIR);

		writel(0x00U, g3 + (0x14U << 2)); /* Hold GPIO3_4 (PERST#) + GPIO3_2 (BT_REG_ON) low */
		writel(0x10U, g6 + (0x10U << 2)); /* GPIO6_4 = 1 */
		msleep(10);
		writel(0x08U, g7 + (0x08U << 2)); /* GPIO7_3 = 1 */
		msleep(10);
		writel(0x01U, g7 + (0x01U << 2)); /* GPIO7_0 = 1 */
		msleep(10);
		writel(0x01U, g3 + (0x01U << 2)); /* GPIO3_0 = 1 */
		msleep(70);
		writel(0x04U, g3 + (0x04U << 2)); /* GPIO3_2 = 1 (BT_REG_ON release after 100 ms low) */
		writel(0x10U, g3 + (0x10U << 2)); /* GPIO3_4 = 1 (PERST# release) */
		msleep(30);
	}
	if (g7)
		iounmap(g7);
	if (g6)
		iounmap(g6);
	if (g3)
		iounmap(g3);

	/* Apply vendor COMBPHY1 nano-PHY equalization settings */
	combphy1_nano_write(peri, 0x01U, 0x08U);
	combphy1_nano_write(peri, 0x0cU, 0x09U);
	combphy1_nano_write(peri, 0x1aU, 0x04U);

	/* Pre-enable CRG99 PCIe controller clocks and release resets */
	v = readl(crg + CRG99_PCIE) | 0x0000000fU;
	writel(v, crg + CRG99_PCIE);
	v |= 0x00000070U;
	writel(v, crg + CRG99_PCIE);
	udelay(50);
	v &= ~0x00000070U;
	writel(v, crg + CRG99_PCIE);
	udelay(100);
}

static void ct1105_init_usb2_ehci_ohci(void __iomem *crg, void __iomem *peri)
{
	u32 v;

	/* Assert USB2 controller/UTMI resets and PHY1 POR + port1 UTMI reset */
	v = readl(crg + CRG46_USB2) | 0x00033000U;
	writel(v, crg + CRG46_USB2);
	udelay(200);

	v = readl(crg + CRG47_USB2_PHY) | 0x00000210U;
	writel(v, crg + CRG47_USB2_PHY);
	udelay(200);

	/* Route USB2 OTG/Host mux to Host controller (PERI_USB3 @ 0xf8a2012c) */
	v = readl(peri + PERI_USB3_UTMI_MUX);
	v &= ~0x00000201U;
	v |= 0x00000008U;
	writel(v, peri + PERI_USB3_UTMI_MUX);
	udelay(100);

	/* Enable PHY1 24 MHz reference clock and deassert PHY1 POR reset */
	v = readl(crg + CRG47_USB2_PHY) | 0x00000001U;
	writel(v, crg + CRG47_USB2_PHY);
	udelay(300);

	v = readl(crg + CRG47_USB2_PHY) & ~0x00000010U;
	writel(v, crg + CRG47_USB2_PHY);
	msleep(2);

	/* Stock 28nm InnoPHY1 calibration for EHCI/OHCI High-Speed */
	inno_phy_write(peri, PERI_USB0_PHY1, 0, 0x06, 0x04);
	msleep(2);
	inno_phy_write(peri, PERI_USB0_PHY1, 1, 0x00, 0x1c);
	udelay(20);
	inno_phy_write(peri, PERI_USB0_PHY1, 0, 0x06, 0x07);
	udelay(20);
	inno_phy_write(peri, PERI_USB0_PHY1, 1, 0x07, 0x00);
	udelay(20);
	inno_phy_write(peri, PERI_USB0_PHY1, 0, 0x0a, 0xab);
	udelay(20);
	inno_phy_write(peri, PERI_USB0_PHY1, 1, 0x11, 0x40);
	udelay(20);
	inno_phy_write(peri, PERI_USB0_PHY1, 1, 0x10, 0x41);
	udelay(20);

	/* Deassert PHY1 port1 UTMI reset, enable all USB2 clocks, deassert USB2 resets */
	v = readl(crg + CRG47_USB2_PHY) & ~0x00000200U;
	writel(v, crg + CRG47_USB2_PHY);
	msleep(2);

	v = readl(crg + CRG46_USB2) | 0x0000003fU;
	writel(v, crg + CRG46_USB2);
	udelay(200);

	v = readl(crg + CRG46_USB2) & ~0x00033000U;
	writel(v, crg + CRG46_USB2);
	udelay(200);
}

static void ct1105_config_dwc3_host(void __iomem *xhci, bool usb3_pipe)
{
	u32 v;

	v = readl(xhci + DWC3_GUSB2PHYCFG0);
	v &= ~0x40000018U;
	writel(v, xhci + DWC3_GUSB2PHYCFG0);

	v = readl(xhci + DWC3_GCTL);
	v = (v & ~0x00003000U) | 0x00001000U;
	writel(v, xhci + DWC3_GCTL);

	if (usb3_pipe) {
		v = readl(xhci + DWC3_GUSB3PIPECTL0);
		v = (v & ~0x00020006U) | 0x00000012U;
		writel(v, xhci + DWC3_GUSB3PIPECTL0);
	}
}

static void ct1105_init_usb3_hosts(void __iomem *crg, void __iomem *peri)
{
	void __iomem *xhci0, *xhci1;
	u32 v, strap;

	/* xHCI0 (0xf98a0000): InnoPHY1 port0 + COMBPHY0 (USB3) */
	inno_phy_write(peri, PERI_USB0_PHY1, 0, 0x00, 0x1c);
	udelay(20);
	inno_phy_write(peri, PERI_USB0_PHY1, 0, 0x07, 0x00);
	udelay(20);
	inno_phy_write(peri, PERI_USB0_PHY1, 0, 0x11, 0x40);
	udelay(20);

	v = readl(crg + CRG47_USB2_PHY) & ~0x00000100U;
	writel(v, crg + CRG47_USB2_PHY);
	msleep(2);

	v = readl(crg + CRG98_COMBPHY) | 0x00000008U;
	writel(v, crg + CRG98_COMBPHY);
	udelay(100);
	v = readl(crg + CRG98_COMBPHY) | 0x00000001U;
	writel(v, crg + CRG98_COMBPHY);
	udelay(200);
	v = readl(crg + CRG98_COMBPHY) & ~0x00000010U;
	writel(v, crg + CRG98_COMBPHY);
	msleep(1);

	v = readl(crg + CRG44_USB3) | 0x00000061U;
	writel(v, crg + CRG44_USB3);
	udelay(100);
	v = readl(crg + CRG44_USB3) & ~0x00001000U;
	writel(v, crg + CRG44_USB3);
	udelay(200);

	xhci0 = ioremap(HI3798CV200_XHCI0_PHYS, HI3798CV200_XHCI_SIZE);
	if (xhci0) {
		ct1105_config_dwc3_host(xhci0, true);
		udelay(20);
		v = readl(crg + CRG44_USB3) | 0x0000001eU;
		writel(v, crg + CRG44_USB3);
		msleep(1);
		writel(0x23100000U, xhci0 + DWC3_GTXTHRCFG);
		writel(0x23180000U, xhci0 + DWC3_GRXTHRCFG);
		udelay(200);
		iounmap(xhci0);
	}

	/* xHCI1 (0xf98b0000): InnoPHY2 port0; COMBPHY1 is PCIe when strap != 0x800 */
	strap = readl(peri + PERI_CTRL_STRAP) & 0x00001800U;
	if (strap != 0x00000800U) {
		v = readl(peri + PERI_USB6_XHCI1_MODE) | 0x00000020U;
		writel(v, peri + PERI_USB6_XHCI1_MODE);
	}

	v = readl(crg + CRG47_USB2_PHY) | 0x00000004U;
	writel(v, crg + CRG47_USB2_PHY);
	udelay(300);
	v = readl(crg + CRG47_USB2_PHY) & ~0x00000040U;
	writel(v, crg + CRG47_USB2_PHY);
	udelay(200);

	inno_phy_write(peri, PERI_USB1_PHY2, 0, 0x06, 0x04);
	msleep(1);
	inno_phy_write(peri, PERI_USB1_PHY2, 0, 0x00, 0x1c);
	udelay(20);
	inno_phy_write(peri, PERI_USB1_PHY2, 0, 0x05, 0x92);
	inno_phy_write(peri, PERI_USB1_PHY2, 0, 0x06, 0x06);
	udelay(20);
	inno_phy_write(peri, PERI_USB1_PHY2, 0, 0x0a, 0xab);
	udelay(20);
	inno_phy_write(peri, PERI_USB1_PHY2, 0, 0x07, 0x00);
	udelay(20);
	inno_phy_write(peri, PERI_USB1_PHY2, 0, 0x11, 0x47);
	udelay(20);

	v = readl(crg + CRG47_USB2_PHY) & ~0x00000400U;
	writel(v, crg + CRG47_USB2_PHY);
	msleep(2);

	v = readl(crg + CRG44_USB3) | 0x00610000U;
	writel(v, crg + CRG44_USB3);
	udelay(100);
	v = readl(crg + CRG44_USB3) & ~0x10000000U;
	writel(v, crg + CRG44_USB3);
	udelay(200);

	xhci1 = ioremap(HI3798CV200_XHCI1_PHYS, HI3798CV200_XHCI_SIZE);
	if (xhci1) {
		ct1105_config_dwc3_host(xhci1, strap == 0x00000800U);
		udelay(20);
		v = readl(crg + CRG44_USB3) | 0x001e0000U;
		writel(v, crg + CRG44_USB3);
		msleep(1);
		writel(0x23100000U, xhci1 + DWC3_GTXTHRCFG);
		writel(0x23180000U, xhci1 + DWC3_GRXTHRCFG);
		udelay(200);
		iounmap(xhci1);
	}
}

static void ct1105_init_gpu_if_enabled(void __iomem *crg)
{
	struct device_node *np;
	u32 v;
	int i;

	np = of_find_compatible_node(NULL, NULL, "arm,mali-t720");
	if (!np)
		return;
	if (!of_device_is_available(np)) {
		of_node_put(np);
		return;
	}
	of_node_put(np);

	/*
	 * Stock hiclk_enable_gpu (@ 0xa053a740) + hiclk_set_rate_gpu(400 MHz, mux=1 @ 0xa053a5f8):
	 *   1. CRG53 (0x0d4): enable GPU clock (bit 0) + pulse soft reset (bit 4)
	 *   2. CRG73 (0x124): select 400 MHz mux=1, strobe bits 9 and 10, poll CRG85 (0x154) [7:5]
	 */
	v = readl(crg + CRG53_GPU);
	writel(v | 0x11U, crg + CRG53_GPU);
	udelay(20);
	writel((v & ~0x10U) | 0x01U, crg + CRG53_GPU);
	udelay(20);

	v = (readl(crg + CRG73_GPU_LP) & ~0x00000407U) | 0x00000001U;
	writel(v | 0x00000200U, crg + CRG73_GPU_LP);
	udelay(10);
	writel(v | 0x00000600U, crg + CRG73_GPU_LP);
	for (i = 0; i < 100; i++) {
		if (((readl(crg + CRG85_GPU_STAT) >> 5) & 0x7U) == 0x1U)
			break;
		udelay(5);
	}
	pr_info("initialized Mali-T720 GPU clock/reset at 400 MHz (CRG53=%#x CRG73=%#x CRG85=%#x)\n",
		readl(crg + CRG53_GPU), readl(crg + CRG73_GPU_LP), readl(crg + CRG85_GPU_STAT));
}

static int __init hisi_ct1105_usb_init(void)
{
	void __iomem *crg, *peri;

	if (!of_machine_is_compatible("kaonmedia,ct1105-sb"))
		return 0;

	crg = ioremap(HI3798CV200_CRG_PHYS, HI3798CV200_CRG_SIZE);
	peri = ioremap(HI3798CV200_PERI_PHYS, HI3798CV200_PERI_SIZE);
	if (!crg || !peri) {
		pr_err("failed to map CRG/PERI_CTRL registers\n");
		if (crg)
			iounmap(crg);
		if (peri)
			iounmap(peri);
		return -ENOMEM;
	}

	ct1105_init_i2c_clocks(crg);
	ct1105_init_pcie_and_wireless(crg, peri);
	ct1105_init_usb2_ehci_ohci(crg, peri);
	ct1105_init_usb3_hosts(crg, peri);
	ct1105_init_gpu_if_enabled(crg);

	pr_info("initialized I2C0..4 + PCIe/QCA6174A + USB2 480M + USB3 Host (CRG27=%#x CRG98=%#x CRG99=%#x COMBPHY1=%#x)\n",
		readl(crg + CRG27_I2C), readl(crg + CRG98_COMBPHY),
		readl(crg + CRG99_PCIE), readl(peri + PERI_COMBPHY1_CFG));

	iounmap(peri);
	iounmap(crg);
	return 0;
}
subsys_initcall(hisi_ct1105_usb_init);
