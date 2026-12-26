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
#include <linux/gpio/consumer.h>
#include <linux/gpio/machine.h>
#include <linux/init.h>
#include <linux/input.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/jiffies.h>
#include <linux/kernel.h>
#include <linux/mfd/syscon.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/of_address.h>
#include <linux/platform_device.h>
#include <linux/regmap.h>
#include <linux/types.h>
#include <linux/workqueue.h>

#include "ct1105_panel_bus.h"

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

/*
 * The front panel uses BOTH MSP430 INT# and three GPIO2 inputs. An ACK
 * from the former says nothing about the presence of the latter. Match
 * PL061 labels, not chip numbers (the older deployed DT has no key node).
 * GPIO descriptors also request the GPIO2 pinmux and serialize direction
 * updates with the rest of the PL061 driver.
 */
#define PANEL_NAME "ct1105-keys"
#define PANEL_POLL_MS 10
#define PANEL_DEBOUNCE_MS 20
#define PANEL_POWER_LIMIT_MS 1800
#define PANEL_VOLUME_LIMIT_MS 5000

static struct gpiod_lookup_table panel_lookup = {
	.dev_id = PANEL_NAME,
	.table = {
		GPIO_LOOKUP("f8b22000.gpio", 5, "video", GPIO_ACTIVE_LOW),
		GPIO_LOOKUP("f8b22000.gpio", 6, "mic", GPIO_ACTIVE_LOW),
		GPIO_LOOKUP("f8b22000.gpio", 7, "pair", GPIO_ACTIVE_LOW),
		GPIO_LOOKUP("f8004000.gpio", 2, "interrupt", GPIO_ACTIVE_LOW),
		GPIO_LOOKUP("f8004000.gpio", 0, "scl", GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP("f8004000.gpio", 1, "sda", GPIO_ACTIVE_HIGH),
		{}
	},
};

/* Start of host-tested input filter. */
struct panel_button {
	bool initialized, armed, raw, held;
	u32 changed;
};

struct panel_msp {
	struct panel_button irq;
	unsigned int code;
	int pending;
	u32 started;
	bool inhibited;
};

/* Suppress a button already down at boot, even across the debounce window. */
static int panel_edge(struct panel_button *b, int pressed, u32 now)
{
	if (pressed < 0) {
		bool held = b->held;

		*b = (struct panel_button){};
		return held ? -1 : 0;
	}
	if (!b->initialized || b->raw != !!pressed) {
		b->initialized = true;
		b->raw = !!pressed;
		b->changed = now;
		return 0;
	}
	if (now - b->changed < PANEL_DEBOUNCE_MS)
		return 0;
	if (!b->raw)
		b->armed = true;
	if (!b->armed || b->held == b->raw)
		return 0;
	b->held = b->raw;
	return b->held ? 1 : -1;
}

static unsigned int panel_msp_code(int id)
{
	switch (id) {
	case 1: return KEY_POWER;
	case 2: return KEY_VOLUMEDOWN;
	case 4: return KEY_VOLUMEUP;
	case 8: return KEY_VIDEO_NEXT;
	default: return KEY_RESERVED;
	}
}

/* Only volume can stay down. Never pass a held power event to Android. */
static void panel_step(struct panel_msp *m, struct input_dev *input,
		       int irq, int id, bool blocked, u32 now)
{
	int edge = panel_edge(&m->irq, irq, now);
	unsigned int code;
	u32 elapsed;

	/* Some controllers clear the ID after a read. Keep the first sample
	 * until INT# debounces; discard it on a glitch or overlapping key.
	 */
	if (irq <= 0 && !m->irq.held && !edge) {
		/* Some panels deassert INT# as soon as we read the key. A
		 * verified volume ID can produce one tap in that window. A
		 * short or invalid signal must never synthesize POWER.
		 */
		code = panel_msp_code(m->pending);
		if (!irq && !blocked && !m->inhibited && m->irq.armed &&
		    (code == KEY_VOLUMEUP || code == KEY_VOLUMEDOWN)) {
			input_report_key(input, code, 1);
			input_sync(input);
			input_report_key(input, code, 0);
			input_sync(input);
		}
		m->pending = 0;
		m->inhibited = false;
		return;
	}
	m->inhibited |= blocked || irq < 0;
	if (irq > 0 && m->irq.armed && !m->pending && id > 0)
		m->pending = id;
	if (!m->irq.held && !edge)
		return;
	if (edge > 0)
		m->started = now;
	elapsed = now - m->started;
	if (irq > 0 && !m->code && !m->inhibited && m->pending) {
		m->code = panel_msp_code(m->pending);
		if (!m->code)
			m->inhibited = true;
		if (m->code == KEY_VOLUMEUP || m->code == KEY_VOLUMEDOWN) {
			input_report_key(input, m->code, 1);
			input_sync(input);
		}
	}
	if (!edge && elapsed >= PANEL_VOLUME_LIMIT_MS)
		m->inhibited = true;
	if (edge >= 0 && !m->inhibited)
		return;
	code = m->code;
	m->code = KEY_RESERVED;
	if (code == KEY_VOLUMEUP || code == KEY_VOLUMEDOWN) {
		input_report_key(input, code, 0);
		input_sync(input);
	} else if (!m->inhibited && edge < 0 &&
		   (code == KEY_VIDEO_NEXT ||
		    (code == KEY_POWER && elapsed < PANEL_POWER_LIMIT_MS))) {
		input_report_key(input, code, 1);
		input_sync(input);
		input_report_key(input, code, 0);
		input_sync(input);
	}
	if (edge < 0) {
		m->pending = 0;
		m->inhibited = false;
	}
}
/* End of host-tested input filter. */

static const struct {
	const char *name;
	unsigned int code;
} direct_keys[] = {
	{ "video", KEY_VIDEO_NEXT },
	{ "mic", KEY_MICMUTE },
	{ "pair", KEY_BLUETOOTH },
};

struct ct1105_keys_state;
struct panel_irq {
	struct ct1105_keys_state *st;
	atomic_t edges;
};

struct ct1105_keys_state {
	struct gpio_desc *direct[ARRAY_SIZE(direct_keys)];
	struct panel_button buttons[ARRAY_SIZE(direct_keys)];
	struct gpio_desc *irq, *wires[2];
	struct panel_bus bus;
	struct panel_msp msp;
	struct panel_irq lines[ARRAY_SIZE(direct_keys) + 1];
	struct input_dev *input;
	struct delayed_work work;
	struct mutex lock;
	unsigned long next_probe, next_read;
	unsigned int checks, reads, errors, attempts;
	int raw[ARRAY_SIZE(direct_keys) + 1];
	int last_error;
	bool identified;
	u8 irq_mask;
};

static int panel_set(struct panel_bus *bus, enum panel_wire pin, enum panel_level state)
{
	struct ct1105_keys_state *st = container_of(bus, struct ct1105_keys_state, bus);

	if (state == PANEL_INPUT)
		return gpiod_direction_input(st->wires[pin]);
	return gpiod_direction_output(st->wires[pin], state == PANEL_HIGH);
}

static int panel_get(struct panel_bus *bus, enum panel_wire pin)
{
	struct ct1105_keys_state *st = container_of(bus, struct ct1105_keys_state, bus);

	return gpiod_get_value_cansleep(st->wires[pin]);
}

static void panel_delay_us(unsigned int usec)
{
	udelay(usec);
}

/* Pinmux for 5.0/5.1 is not in the GPIO2 pad range. Only observe the two
 * relevant bits in SYSCTRL. The register also controls IR, UART and reset.
 */
static ssize_t panel_status_show(struct device *dev, struct device_attribute *attr,
				 char *buf)
{
	struct ct1105_keys_state *st = dev_get_drvdata(dev);
	struct regmap *sc;
	struct device_node *np;
	void __iomem *pads;
	unsigned int sel, i;
	ssize_t n;

	mutex_lock(&st->lock);
	n = sysfs_emit(buf, "identified=%d checks=%u reads=%u errors=%u last_error=%d irq_mask=%#x\n",
		       st->identified, st->checks, st->reads, st->errors,
		       st->last_error, st->irq_mask);
	for (i = 0; i < ARRAY_SIZE(st->lines); i++)
		n += sysfs_emit_at(buf, n, "%s raw=%d edges=%u armed=%d\n",
				   i < ARRAY_SIZE(direct_keys) ? direct_keys[i].name : "interrupt",
				   st->raw[i], atomic_read(&st->lines[i].edges),
				   i < ARRAY_SIZE(direct_keys) ? st->buttons[i].armed :
				   st->msp.irq.armed);
	mutex_unlock(&st->lock);
	sc = syscon_regmap_lookup_by_compatible("hisilicon,hi3798cv200-sysctrl");
	if (!IS_ERR(sc) && !regmap_read(sc, 0x44, &sel))
		n += sysfs_emit_at(buf, n, "clock_select=%u data_select=%u\n",
				   (sel >> 2) & 1, (sel >> 3) & 1);
	np = of_find_node_by_path("/soc@f0000000/pinconf@8a21000");
	if (!np)
		return n;
	pads = of_iomap(np, 0);
	of_node_put(np);
	if (!pads)
		return n;
	for (i = 21; i <= 23; i++) {
		u32 pad = readl(pads + 4 * i);

		n += sysfs_emit_at(buf, n, "pad%u mux=%u pull_up=%u pull_down=%u\n",
				   i, pad & 7, (pad >> 12) & 1, (pad >> 13) & 1);
	}
	iounmap(pads);
	return n;
}
static DEVICE_ATTR(panel_status, 0400, panel_status_show, NULL);

static struct attribute *panel_attrs[] = {
	&dev_attr_panel_status.attr,
	NULL,
};
static const struct attribute_group panel_group = { .attrs = panel_attrs };

static irqreturn_t panel_changed(int irq, void *data)
{
	struct panel_irq *line = data;

	atomic_inc(&line->edges);
	mod_delayed_work(system_wq, &line->st->work, 0);
	return IRQ_HANDLED;
}

/* Version probe runs only after the bus has settled. Do not hammer an
 * absent or stuck controller. Direct keys work independently of I2C.
 */
static void panel_check_controller(struct ct1105_keys_state *st)
{
	int ret;

	if (st->identified || st->checks >= 3 || time_before(jiffies, st->next_probe))
		return;
	st->checks++;
	ret = panel_identify(&st->bus);
	st->last_error = ret;
	if (ret) {
		st->errors++;
		st->next_probe = jiffies + msecs_to_jiffies(1000);
		dev_warn(&st->input->dev, "panel identification %u failed (%d)\n",
			 st->checks, ret);
		return;
	}
	st->identified = true;
	dev_info(&st->input->dev, "panel version read verified\n");
}

static void ct1105_keys_poll_work(struct work_struct *work)
{
	struct ct1105_keys_state *st = container_of(to_delayed_work(work),
						    struct ct1105_keys_state, work);
	u32 now = jiffies_to_msecs(jiffies);
	bool blocked = false;
	int i, level, irq, id = -1;

	mutex_lock(&st->lock);
	for (i = 0; i < ARRAY_SIZE(direct_keys); i++) {
		struct panel_button *b = &st->buttons[i];

		level = gpiod_get_value_cansleep(st->direct[i]);
		st->raw[i] = level < 0 ? level : !level;
		if (panel_edge(b, level, now) > 0) {
			input_report_key(st->input, direct_keys[i].code, 1);
			input_sync(st->input);
			input_report_key(st->input, direct_keys[i].code, 0);
			input_sync(st->input);
		}
		blocked |= level < 0 || (b->armed && (b->raw || b->held));
	}
	irq = gpiod_get_value_cansleep(st->irq);
	st->raw[ARRAY_SIZE(direct_keys)] = irq < 0 ? irq : !irq;
	if (!irq) {
		st->attempts = 0;
		panel_check_controller(st);
	}
	if (irq > 0 && st->identified && st->msp.irq.armed && !st->msp.pending &&
	    !blocked && !st->msp.inhibited && st->attempts < 3 &&
	    (!st->attempts || time_after_eq(jiffies, st->next_read))) {
		st->attempts++;
		st->reads++;
		id = panel_key_id(&st->bus);
		st->next_read = jiffies + msecs_to_jiffies(20);
		if (id < 0)
			st->errors++;
		st->last_error = id < 0 ? id : 0;
	}
	panel_step(&st->msp, st->input, irq, id, blocked, now);
	mutex_unlock(&st->lock);

	/* Fallback if a bank has no usable IRQ. Also finish debounce and
	 * guarantee release of volume keys even when a falling edge is lost.
	 */
	schedule_delayed_work(&st->work, msecs_to_jiffies(PANEL_POLL_MS));
}

static void panel_cancel(void *data)
{
	struct ct1105_keys_state *st = data;

	cancel_delayed_work_sync(&st->work);
}

static int ct1105_keys_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct ct1105_keys_state *st;
	struct input_dev *input;
	int i, err;

	st = devm_kzalloc(dev, sizeof(*st), GFP_KERNEL);
	input = devm_input_allocate_device(dev);
	if (!st || !input)
		return -ENOMEM;
	for (i = 0; i < ARRAY_SIZE(direct_keys); i++) {
		const char *name = direct_keys[i].name;

		st->direct[i] = devm_gpiod_get(dev, name, GPIOD_IN);
		if (IS_ERR(st->direct[i]))
			return dev_err_probe(dev, PTR_ERR(st->direct[i]), "%s GPIO\n", name);
		input_set_capability(input, EV_KEY, direct_keys[i].code);
	}
	st->irq = devm_gpiod_get(dev, "interrupt", GPIOD_IN);
	if (IS_ERR(st->irq))
		return dev_err_probe(dev, PTR_ERR(st->irq), "interrupt GPIO\n");
	/* Check that both controller lines are idle as inputs before driving
	 * them. The panel shares these two wires with the front LED device.
	 */
	st->wires[PANEL_SCL] = devm_gpiod_get(dev, "scl", GPIOD_IN);
	if (IS_ERR(st->wires[PANEL_SCL]))
		return dev_err_probe(dev, PTR_ERR(st->wires[PANEL_SCL]), "SCL GPIO\n");
	st->wires[PANEL_SDA] = devm_gpiod_get(dev, "sda", GPIOD_IN);
	if (IS_ERR(st->wires[PANEL_SDA]))
		return dev_err_probe(dev, PTR_ERR(st->wires[PANEL_SDA]), "SDA GPIO\n");
	mutex_init(&st->lock);
	st->bus.set = panel_set;
	st->bus.get = panel_get;
	st->bus.delay_us = panel_delay_us;
	st->next_probe = jiffies + msecs_to_jiffies(500);
	platform_set_drvdata(pdev, st);

	input->name = PANEL_NAME;
	input->phys = "ct1105/input0";
	input->id.bustype = BUS_HOST;
	input->id.vendor = 0x0001;
	input->id.product = 0x1105;
	input->id.version = 0x0102;
	__set_bit(EV_REP, input->evbit);
	input_set_capability(input, EV_KEY, KEY_POWER);
	input_set_capability(input, EV_KEY, KEY_VOLUMEUP);
	input_set_capability(input, EV_KEY, KEY_VOLUMEDOWN);
	err = input_register_device(input);
	if (err)
		return err;
	input->rep[REP_DELAY] = 300;
	input->rep[REP_PERIOD] = 80;
	st->input = input;
	INIT_DELAYED_WORK(&st->work, ct1105_keys_poll_work);
	err = devm_add_action_or_reset(dev, panel_cancel, st);
	if (err)
		return err;
	/* Managed resources are released in reverse order: first detach IRQs,
	 * then cancel the work, then release the input device and the GPIOs.
	 */
	for (i = 0; i < ARRAY_SIZE(st->lines); i++) {
		struct gpio_desc *line = i < ARRAY_SIZE(direct_keys) ? st->direct[i] : st->irq;
		int irq = gpiod_to_irq(line);

		st->lines[i].st = st;
		if (irq < 0)
			continue;
		err = devm_request_irq(dev, irq, panel_changed,
				       IRQF_TRIGGER_RISING | IRQF_TRIGGER_FALLING,
				       PANEL_NAME, &st->lines[i]);
		if (!err)
			st->irq_mask |= BIT(i);
	}
	err = devm_device_add_group(dev, &panel_group);
	if (err)
		return err;
	dev_info(dev, "front panel GPIO2 and MSP430 inputs ready (irq_mask=%#x)\n",
		 st->irq_mask);
	schedule_delayed_work(&st->work, 0);
	return 0;
}

static struct platform_driver ct1105_keys_driver = {
	.probe = ct1105_keys_probe,
	.driver = { .name = PANEL_NAME },
};

static int __init ct1105_front_keys_init(void)
{
	struct platform_device *pdev;
	int err;

	if (!of_machine_is_compatible("kaonmedia,ct1105-sb"))
		return 0;
	err = platform_driver_register(&ct1105_keys_driver);
	if (err)
		return err;
	gpiod_add_lookup_table(&panel_lookup);
	pdev = platform_device_register_simple(PANEL_NAME, PLATFORM_DEVID_NONE, NULL, 0);
	if (IS_ERR(pdev)) {
		gpiod_remove_lookup_table(&panel_lookup);
		platform_driver_unregister(&ct1105_keys_driver);
		return PTR_ERR(pdev);
	}
	return 0;
}
late_initcall(ct1105_front_keys_init);
