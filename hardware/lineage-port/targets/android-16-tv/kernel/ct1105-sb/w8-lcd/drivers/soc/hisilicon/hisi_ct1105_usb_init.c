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
#include <linux/io.h>
#include <linux/jiffies.h>
#include <linux/kernel.h>
#include <linux/of.h>
#include <linux/of_address.h>
#include <linux/usb.h>
#include <linux/platform_device.h>
#include <linux/types.h>
#include <linux/workqueue.h>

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

	/* Keep the existing WLAN timing. Preserve GPIO3_2 direction and data. */
	g3 = ioremap(HI3798CV200_GPIO3_PHYS, 0x1000UL);
	g6 = ioremap(HI3798CV200_GPIO6_PHYS, 0x1000UL);
	g7 = ioremap(HI3798CV200_GPIO7_PHYS, 0x1000UL);
	if (g3 && g6 && g7) {
		writel(readl(g3 + PL061_GPIO_DIR) | 0x11U, g3 + PL061_GPIO_DIR);
		writel(readl(g6 + PL061_GPIO_DIR) | 0x10U, g6 + PL061_GPIO_DIR);
		writel(readl(g7 + PL061_GPIO_DIR) | 0x09U, g7 + PL061_GPIO_DIR);

		writel(0x00U, g3 + (0x10U << 2)); /* PERST# only */
		writel(0x10U, g6 + (0x10U << 2)); /* GPIO6_4 = 1 */
		msleep(10);
		writel(0x08U, g7 + (0x08U << 2)); /* GPIO7_3 = 1 */
		msleep(10);
		writel(0x01U, g7 + (0x01U << 2)); /* GPIO7_0 = 1 */
		msleep(10);
		writel(0x01U, g3 + (0x01U << 2)); /* GPIO3_0 = 1 */
		msleep(70);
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
 * CT1105-SB, Android main-class request for the speaker_unmute pulse.
 * GPIO3_2 is a board hypothesis. No retry, pin re-routing or USB reset.
 * TableTV.reg selects U20 = 0x132. Check the pin and the DT before
 * requesting the line: the generic GPIO request also invokes pinctrl.
 */
#define BT2_NAME "ct1105-bt2"
#define BT2_PAD  0x068
#define BT2_GPIO 0x132

static struct gpiod_lookup_table bt2_lines = {
	.dev_id = BT2_NAME,
	.table = {
		GPIO_LOOKUP("f8b23000.gpio", 2, "pulse", GPIO_ACTIVE_HIGH),
		{}
	},
};

static atomic_t bt2_attempted = ATOMIC_INIT(0);

struct bt2_bus {
	bool root, attached;
};

static int bt2_inspect(struct usb_device *udev, void *data)
{
	struct bt2_bus *bus = data;

	if (le16_to_cpu(udev->descriptor.idVendor) == 0x0a5c &&
	    le16_to_cpu(udev->descriptor.idProduct) == 0x21ff)
		bus->attached = true;
	if (!udev->bus || !udev->bus->controller || !udev->bus->root_hub ||
	    strcmp(dev_name(udev->bus->controller), "f98a0000.usb") ||
	    udev->bus->root_hub->speed != USB_SPEED_HIGH)
		return 0;
	if (udev->parent)
		bus->attached = true;
	else
		bus->root = true;
	return 0;
}

/* Verify the effective mux lookup, including the original GPIO3 bank range. */
static bool bt2_mapping_ok(struct device_node *pads)
{
	struct device_node *bank;
	struct of_phandle_args spec;
	u32 ranges[4], mask;
	int i;
	bool ok;

	if (!pads || !of_device_is_available(pads) ||
	    !of_device_is_compatible(pads, "pinconf-single") ||
	    of_property_read_u32(pads, "pinctrl-single,function-mask", &mask) ||
	    mask != 7)
		return false;
	bank = of_find_node_by_path("/soc@f0000000/gpio@8b23000");
	if (!bank)
		return false;
	ok = of_device_is_available(bank) && of_device_is_compatible(bank, "arm,pl061") &&
	     !of_property_read_u32_array(bank, "gpio-ranges", ranges, 4) &&
	     ranges[0] == pads->phandle && !ranges[1] && ranges[2] == 24 && ranges[3] == 4;
	of_node_put(bank);
	if (!ok)
		return false;
	for (i = 0; !of_parse_phandle_with_args(pads, "pinctrl-single,gpio-range",
					     "#pinctrl-single,gpio-range-cells", i, &spec); i++) {
		of_node_put(spec.np);
		if (spec.args_count != 3)
			return false;
		if (spec.args[0] <= 26 && 26 - spec.args[0] < spec.args[1])
			return spec.args[2] == 2;
	}
	return false;
}

/* Once the low phase starts, always issue the high edge before reporting errors. */
static int bt2_pulse(struct device *dev, void __iomem *pads)
{
	struct gpio_desc *line;
	int ret, low, high;
	u32 pad = readl(pads + BT2_PAD);

	pr_info("bt2: main pad26=%#x\n", pad);
	if (pad != BT2_GPIO)
		return -EINVAL;
	line = devm_gpiod_get(dev, "pulse", GPIOD_ASIS);
	if (IS_ERR(line))
		return PTR_ERR(line);
	if (gpiod_is_active_low(line) || readl(pads + BT2_PAD) != BT2_GPIO) {
		devm_gpiod_put(dev, line);
		return -EIO;
	}
	ret = gpiod_direction_output(line, 0);
	if (ret) {
		devm_gpiod_put(dev, line);
		return ret;
	}
	/* Keep the line claimed at HIGH for the remaining lifetime of the board. */
	low = gpiod_get_raw_value_cansleep(line);
	usleep_range(100000, 101000);
	gpiod_set_raw_value_cansleep(line, 1);
	high = gpiod_get_raw_value_cansleep(line);
	pad = readl(pads + BT2_PAD);
	pr_info("bt2: gpio3_2 low=%d high=%d pad26=%#x\n", low, high, pad);
	return low == 0 && high == 1 && pad == BT2_GPIO ? 0 : -EIO;
}

static ssize_t pulse_store(struct device *dev, struct device_attribute *attr,
			   const char *buf, size_t count)
{
	struct bt2_bus bus = {};
	struct device_node *np;
	void __iomem *pads;
	int ret;

	if (!sysfs_streq(buf, "main"))
		return -EINVAL;
	if (atomic_cmpxchg(&bt2_attempted, 0, 1))
		return -EALREADY;
	ret = usb_for_each_dev(&bus, bt2_inspect);
	pr_info("bt2: xhci0_usb2=%u attached=%u scan=%d\n", bus.root, bus.attached, ret);
	if (ret || !bus.root || bus.attached)
		return -EBUSY;
	np = of_find_node_by_path("/soc@f0000000/pinconf@8a21000");
	if (!bt2_mapping_ok(np)) {
		of_node_put(np);
		pr_warn("bt2: incompatible DT, leaving GPIO3_2 untouched\n");
		return -EINVAL;
	}
	pads = of_iomap(np, 0);
	of_node_put(np);
	if (!pads)
		return -ENOMEM;
	ret = bt2_pulse(dev, pads);
	iounmap(pads);
	if (ret) {
		pr_warn("bt2: pulse status=%d\n", ret);
		return ret;
	}
	return count;
}
static DEVICE_ATTR_WO(pulse);

static int __init ct1105_bt2_init(void)
{
	struct platform_device *pdev;
	int ret;

	if (!of_machine_is_compatible("kaonmedia,ct1105-sb"))
		return 0;
	pdev = platform_device_register_simple(BT2_NAME, PLATFORM_DEVID_NONE, NULL, 0);
	if (IS_ERR(pdev))
		return PTR_ERR(pdev);
	gpiod_add_lookup_table(&bt2_lines);
	ret = device_create_file(&pdev->dev, &dev_attr_pulse);
	if (ret) {
		gpiod_remove_lookup_table(&bt2_lines);
		platform_device_unregister(pdev);
	}
	return ret;
}
late_initcall(ct1105_bt2_init);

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
		GPIO_LOOKUP("f8004000.gpio", 0, "scl", GPIO_OPEN_DRAIN),
		GPIO_LOOKUP("f8004000.gpio", 1, "sda", GPIO_OPEN_DRAIN),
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

struct ct1105_keys_state {
	struct gpio_desc *direct[ARRAY_SIZE(direct_keys)];
	struct panel_button buttons[ARRAY_SIZE(direct_keys)];
	struct gpio_desc *irq, *scl, *sda;
	struct panel_msp msp;
	struct input_dev *input;
	struct delayed_work work;
};

/* SCL and SDA are open drain. Change data while the clock is low. */
static void panel_line(struct gpio_desc *line, int high)
{
	gpiod_set_value_cansleep(line, high);
	udelay(6);
}

static int panel_read_byte(struct ct1105_keys_state *st, bool ack)
{
	int bit, value = 0, sample;

	panel_line(st->sda, 1);
	for (bit = 7; bit >= 0; bit--) {
		panel_line(st->scl, 1);
		sample = gpiod_get_value_cansleep(st->sda);
		panel_line(st->scl, 0);
		if (sample < 0)
			return sample;
		value |= sample << bit;
	}
	panel_line(st->sda, !ack);
	panel_line(st->scl, 1);
	panel_line(st->scl, 0);
	return value;
}

static int panel_read_id(struct ct1105_keys_state *st)
{
	int bit, id = -EIO;

	/* An idle-low bus must not be mistaken for an ACK. */
	if (gpiod_get_value_cansleep(st->sda) != 1 ||
	    gpiod_get_value_cansleep(st->scl) != 1)
		return -EBUSY;
	panel_line(st->sda, 0);
	panel_line(st->scl, 0);
	/* MSP430 at 7-bit address 0x0a, read two bytes: LED state, key. */
	for (bit = 7; bit >= 0; bit--) {
		panel_line(st->sda, !!(0x15 & BIT(bit)));
		panel_line(st->scl, 1);
		panel_line(st->scl, 0);
	}
	panel_line(st->sda, 1);
	panel_line(st->scl, 1);
	if (gpiod_get_value_cansleep(st->sda) == 0) {
		panel_line(st->scl, 0);
		if (panel_read_byte(st, true) >= 0)
			id = panel_read_byte(st, false);
	} else {
		panel_line(st->scl, 0);
	}
	panel_line(st->sda, 0);
	panel_line(st->scl, 1);
	panel_line(st->sda, 1);
	return id;
}

static void ct1105_keys_poll_work(struct work_struct *work)
{
	struct ct1105_keys_state *st = container_of(to_delayed_work(work),
						    struct ct1105_keys_state, work);
	u32 now = jiffies_to_msecs(jiffies);
	bool blocked = false;
	int i, level, irq, id = -1;

	for (i = 0; i < ARRAY_SIZE(direct_keys); i++) {
		struct panel_button *b = &st->buttons[i];

		level = gpiod_get_value_cansleep(st->direct[i]);
		if (panel_edge(b, level, now) > 0) {
			input_report_key(st->input, direct_keys[i].code, 1);
			input_sync(st->input);
			input_report_key(st->input, direct_keys[i].code, 0);
			input_sync(st->input);
		}
		blocked |= level < 0 || (b->armed && (b->raw || b->held));
	}
	irq = gpiod_get_value_cansleep(st->irq);
	if (irq > 0 && st->msp.irq.armed && !st->msp.pending && !blocked &&
	    !st->msp.inhibited)
		id = panel_read_id(st);
	panel_step(&st->msp, st->input, irq, id, blocked, now);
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
	st->scl = devm_gpiod_get(dev, "scl", GPIOD_OUT_HIGH_OPEN_DRAIN);
	if (IS_ERR(st->scl))
		return dev_err_probe(dev, PTR_ERR(st->scl), "SCL GPIO\n");
	st->sda = devm_gpiod_get(dev, "sda", GPIOD_OUT_HIGH_OPEN_DRAIN);
	if (IS_ERR(st->sda))
		return dev_err_probe(dev, PTR_ERR(st->sda), "SDA GPIO\n");

	input->name = PANEL_NAME;
	input->phys = "ct1105/input0";
	input->id.bustype = BUS_HOST;
	input->id.vendor = 0x0001;
	input->id.product = 0x1105;
	input->id.version = 0x0101;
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
	dev_info(dev, "front panel GPIO2 and MSP430 inputs ready\n");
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
