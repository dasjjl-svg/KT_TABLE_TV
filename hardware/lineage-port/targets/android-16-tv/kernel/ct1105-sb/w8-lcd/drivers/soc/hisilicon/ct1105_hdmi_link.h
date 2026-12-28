/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * CT1105-SB single-transmitter HDMI switch and EDID reader.
 *
 * All calls run in process context under the caller's output mutex. No
 * register writes at probe. Keep the boot loader's mux, directions, power,
 * clocks and DDC speed. CEC must be stopped before routing back to the LCD.
 */
#ifndef CT1105_HDMI_LINK_H
#define CT1105_HDMI_LINK_H

#ifdef __KERNEL__
#include <linux/delay.h>
#include <linux/device.h>
#include <linux/gpio/driver.h>
#include <linux/io.h>
#include <linux/ioport.h>
#include <linux/jiffies.h>
#include <linux/of.h>
#include <linux/slab.h>
#include <linux/string.h>
#endif

#define CT_HDMI_EDID_MAX	1024
#define CT_LINK_EDID_BLOCK	128
#define CT_LINK_TX_BASE		0xf8ce0000
#define CT_LINK_GPIO_DATA	0x200 /* PL061 address mask for GPIO9_7 */
#define CT_LINK_GPIO_DIR	0x400

/* Hi3798CV200 imagev200, Silicon Image pages 0 and 6. Byte register
 * numbers have a four-byte MMIO stride, including FIFO accesses.
 */
enum ct_link_reg {
	CT_LINK_RI_STATUS = 0x056,
	CT_LINK_RI_CTRL = 0x057,
	CT_LINK_HPD_OVERRIDE = 0x0a7,
	CT_LINK_BUS_OWNER = 0x0cc,
	CT_LINK_MANUAL = 0x0ec,
	CT_LINK_ADDR = 0x0ed,
	CT_LINK_SEGMENT = 0x0ee,
	CT_LINK_OFFSET = 0x0ef,
	CT_LINK_LEN_LO = 0x0f0,
	CT_LINK_LEN_HI = 0x0f1,
	CT_LINK_STATUS = 0x0f2,
	CT_LINK_CMD = 0x0f3,
	CT_LINK_DATA = 0x0f4,
	CT_LINK_COUNT = 0x0f5,
	CT_LINK_HPD = 0x63b,
	CT_LINK_MASTER = 0x6f8,
};

#define CT_LINK_BUSY		BIT(4)
#define CT_LINK_NACK		BIT(5)
#define CT_LINK_BUS_LOW		BIT(6)
#define CT_LINK_READ		0x02
#define CT_LINK_READ_SEG	0x04
#define CT_LINK_CLEAR_FIFO	0x09
#define CT_LINK_ABORT		0x0f

struct ct_hdmi_link {
	void __iomem *tx, *gpio, *mux, *crg;
	bool have_lcd_edid;
	u8 lcd_edid[CT_LINK_EDID_BLOCK];
};

static u8 ct_link_read(struct ct_hdmi_link *link, unsigned int reg)
{
	return readl(link->tx + 4 * reg) & 0xff;
}

static void ct_link_write(struct ct_hdmi_link *link, unsigned int reg, u8 val)
{
	writel(val, link->tx + 4 * reg);
}

static bool ct_link_clocked(struct ct_hdmi_link *link)
{
	/* CRG67: bus and ID clock enabled, neither reset asserted. */
	return (readl(link->crg) & 0x305) == 0x005;
}

static bool ct_link_selector_ready(struct ct_hdmi_link *link)
{
	return (readl(link->mux + 63 * 4) & 7) == 4 &&
	       (readb(link->gpio + CT_LINK_GPIO_DIR) & BIT(7));
}

static bool ct_link_ready(struct ct_hdmi_link *link)
{
	return ct_link_selector_ready(link) && ct_link_clocked(link) &&
	       (readl(link->mux + 66 * 4) & 3) == 1 && /* HPD */
	       (readl(link->mux + 67 * 4) & 3) == 1 && /* SDA */
	       (readl(link->mux + 68 * 4) & 3) == 1 && /* SCL */
	       !(ct_link_read(link, CT_LINK_HPD_OVERRIDE) & BIT(0));
}

static bool ct_hdmi_external(struct ct_hdmi_link *link)
{
	return readb(link->gpio + CT_LINK_GPIO_DATA) & BIT(7);
}

static bool ct_link_hpd(struct ct_hdmi_link *link, bool external)
{
	/* The LCD scaler also asserts HPD. Require both the raw pin and
	 * the controller's qualified "connected" state on the requested path.
	 */
	return ct_link_ready(link) && ct_hdmi_external(link) == external &&
	       (ct_link_read(link, CT_LINK_HPD) & 7) == 5;
}

static bool ct_hdmi_connected(struct ct_hdmi_link *link)
{
	return ct_link_hpd(link, true);
}

/*
 * On kernel #35 GPIO9_7's gpio-ranges entry points at pad 71 (RGMII),
 * not pad 63. Requesting it through pinctrl would change an unrelated
 * pad. This fixed on-SoC PL061 line is configured by the boot loader.
 * Check for other consumers before using only its masked data alias.
 */
static int ct_link_check_owner(void)
{
	struct gpio_device *gdev = gpio_device_find_by_label("f8b29000.gpio");
	struct gpio_chip *chip;
	char *owner;
	int err = -ENODEV;

	if (!gdev)
		return err;
	chip = gpio_device_get_chip(gdev);
	if (chip && chip->ngpio == 8) {
		owner = gpiochip_dup_line_label(chip, 7);
		if (IS_ERR(owner))
			err = PTR_ERR(owner);
		else {
			err = owner ? -EBUSY : 0;
			kfree(owner);
		}
	}
	gpio_device_put(gdev);
	return err;
}

static int ct_hdmi_link_init(struct device *dev, struct ct_hdmi_link *link)
{
	if (!of_machine_is_compatible("kaonmedia,ct1105-sb"))
		return -ENODEV;
	/* Keep other clients out of the DDC command and enable registers.
	 * The CEC adapter independently owns the CPI range on page F.
	 */
	if (!devm_request_mem_region(dev, CT_LINK_TX_BASE + CT_LINK_ADDR * 4,
				     4 * (CT_LINK_COUNT - CT_LINK_ADDR + 1), dev_name(dev)) ||
	    !devm_request_mem_region(dev, CT_LINK_TX_BASE + CT_LINK_MASTER * 4,
				     4, dev_name(dev)))
		return -EBUSY;
	link->tx = devm_ioremap(dev, CT_LINK_TX_BASE, 0x4000);
	link->gpio = devm_ioremap(dev, 0xf8b29000, 0x1000);
	link->mux = devm_ioremap(dev, 0xf8a21000, 0x180);
	link->crg = devm_ioremap(dev, 0xf8a2210c, 4);
	if (!link->tx || !link->gpio || !link->mux || !link->crg)
		return -ENOMEM;
	link->have_lcd_edid = false;
	if (!ct_link_ready(link))
		return -ENODEV;
	return ct_link_check_owner();
}

static bool ct_link_ddc_busy(struct ct_hdmi_link *link)
{
	/* Don't preempt manual I2C, an existing transfer or another master. */
	return (ct_link_read(link, CT_LINK_MASTER) & BIT(7)) ||
	       (ct_link_read(link, CT_LINK_MANUAL) & BIT(7)) ||
	       (ct_link_read(link, CT_LINK_BUS_OWNER) & 7) ||
	       (ct_link_read(link, CT_LINK_RI_STATUS) & BIT(0)) ||
	       (ct_link_read(link, CT_LINK_RI_CTRL) & BIT(0)) ||
	       (ct_link_read(link, CT_LINK_STATUS) & CT_LINK_BUSY);
}

static int ct_link_read_block(struct ct_hdmi_link *link, bool external,
			      unsigned int block, u8 *dst)
{
	static const u8 header[] = { 0, 255, 255, 255, 255, 255, 255, 0 };
	unsigned int i, count, copied = 0;
	u8 saved[CT_LINK_LEN_HI - CT_LINK_ADDR + 1];
	u8 master, flags, status, checksum = 0;
	unsigned long deadline;
	int err = 0;

	if (!ct_link_hpd(link, external))
		return -ENOLINK;
	if (ct_link_ddc_busy(link))
		return -EBUSY;
	master = ct_link_read(link, CT_LINK_MASTER);
	for (i = 0; i < ARRAY_SIZE(saved); i++)
		saved[i] = ct_link_read(link, CT_LINK_ADDR + i);
	/* Writing CMD always starts a command. Never replay its old opcode. */
	flags = ct_link_read(link, CT_LINK_CMD) & 0x70;
	ct_link_write(link, CT_LINK_CMD, flags | CT_LINK_ABORT);
	ct_link_write(link, CT_LINK_MASTER, master | BIT(7));
	/* NACK and bus-low status are sticky and cleared by writing zero. */
	ct_link_write(link, CT_LINK_STATUS, 0);
	ct_link_write(link, CT_LINK_ADDR, 0xa0);
	ct_link_write(link, CT_LINK_SEGMENT, block >> 1);
	ct_link_write(link, CT_LINK_OFFSET, (block & 1) * CT_LINK_EDID_BLOCK);
	ct_link_write(link, CT_LINK_LEN_HI, 0);
	ct_link_write(link, CT_LINK_LEN_LO, CT_LINK_EDID_BLOCK);
	ct_link_write(link, CT_LINK_CMD, flags | CT_LINK_CLEAR_FIFO);
	ct_link_write(link, CT_LINK_CMD, flags |
		      (block < 2 ? CT_LINK_READ : CT_LINK_READ_SEG));

	deadline = jiffies + msecs_to_jiffies(120);
	for (;;) {
		if (!ct_link_hpd(link, external)) {
			err = -ENOLINK;
			break;
		}
		status = ct_link_read(link, CT_LINK_STATUS);
		if (status & (CT_LINK_BUS_LOW | CT_LINK_NACK)) {
			err = status & CT_LINK_BUS_LOW ? -EIO : -ENXIO;
			break;
		}
		count = ct_link_read(link, CT_LINK_COUNT) & 0x1f;
		if (count > 16 || count > CT_LINK_EDID_BLOCK - copied) {
			err = -EOVERFLOW;
			break;
		}
		if (copied == CT_LINK_EDID_BLOCK && !(status & CT_LINK_BUSY))
			break;
		if (time_after_eq(jiffies, deadline)) {
			err = -ETIMEDOUT;
			break;
		}
		if (!count)
			usleep_range(500, 1000);
		for (i = 0; i < count; i++) {
			dst[copied] = ct_link_read(link, CT_LINK_DATA);
			checksum += dst[copied++];
		}
	}

	if (!ct_link_clocked(link))
		return -ENOLINK;
	if (err) {
		ct_link_write(link, CT_LINK_CMD, flags | CT_LINK_ABORT);
		ct_link_write(link, CT_LINK_CMD, flags | CT_LINK_CLEAR_FIFO);
		ct_link_write(link, CT_LINK_STATUS, 0);
	}
	for (i = 0; i < ARRAY_SIZE(saved); i++)
		ct_link_write(link, CT_LINK_ADDR + i, saved[i]);
	ct_link_write(link, CT_LINK_MASTER, master);
	if (err)
		return err;
	if (checksum || (!block && memcmp(dst, header, sizeof(header))) ||
	    (block && !memchr_inv(dst, 0, CT_LINK_EDID_BLOCK)))
		return -EBADMSG;
	return 0;
}

static int ct_hdmi_read_edid(struct ct_hdmi_link *link, u8 *buf, size_t capacity)
{
	unsigned int block, nblocks = 1;
	int err;

	if (!buf || capacity < CT_LINK_EDID_BLOCK)
		return -EINVAL;
	err = ct_link_check_owner();
	if (err)
		return err;
	for (block = 0; block < nblocks; block++) {
		u8 *dst = buf + CT_LINK_EDID_BLOCK * block;

		err = ct_link_read_block(link, true, block, dst);
		if (err == -EBADMSG || err == -ETIMEDOUT || err == -ENXIO) {
			msleep(25);
			err = ct_link_read_block(link, true, block, dst);
		}
		if (err)
			return err;
		if (!block) {
			if (link->have_lcd_edid &&
			    !memcmp(buf, link->lcd_edid, CT_LINK_EDID_BLOCK))
				return -ENOLINK;
			nblocks += buf[126];
			if (nblocks > CT_HDMI_EDID_MAX / CT_LINK_EDID_BLOCK ||
			    nblocks > capacity / CT_LINK_EDID_BLOCK)
				return -E2BIG;
		}
	}
	return nblocks * CT_LINK_EDID_BLOCK;
}

static int ct_link_select(struct ct_hdmi_link *link, bool external)
{
	int err = ct_link_check_owner();

	if (err)
		return err;
	if (!ct_link_selector_ready(link))
		return -ENODEV;
	/* Stock hdmi_switch (0x12f4, 0x1330..0x1342) reads this alias
	 * and writes GPIO 79 = !lcd. GPIO7_7 is only the indicator.
	 */
	writeb(external ? BIT(7) : 0, link->gpio + CT_LINK_GPIO_DATA);
	return ct_hdmi_external(link) == external ? 0 : -EIO;
}

static int ct_hdmi_route(struct ct_hdmi_link *link, bool external)
{
	bool from_lcd = !ct_hdmi_external(link);
	unsigned int i, stable = 0;
	int err;

	/* LCD recovery must remain possible even if TX/HPD/DDC failed. */
	if (!ct_link_selector_ready(link))
		return -ENODEV;
	if (!external)
		return from_lcd ? 0 : ct_link_select(link, false);
	if (!ct_link_ready(link))
		return -ENODEV;
	err = ct_link_check_owner();
	if (err)
		return err;
	if (from_lcd) {
		if (ct_link_ddc_busy(link))
			return -EBUSY;
		/* Identical base blocks after switching suggest that DDC is
		 * still attached to the scaler. Its EDID is optional.
		 */
		if (!link->have_lcd_edid)
			link->have_lcd_edid =
				!ct_link_read_block(link, false, 0, link->lcd_edid);
		if (!ct_link_ready(link))
			return -ENODEV;
		if (ct_link_ddc_busy(link))
			return -EBUSY;
		err = ct_link_select(link, true);
		if (err)
			return err;
		msleep(100);
	}
	for (i = 0; i < 45; i++) {
		stable = ct_hdmi_connected(link) ? stable + 1 : 0;
		if (stable == 3)
			return 0;
		msleep(20);
	}
	if (from_lcd) {
		err = ct_link_select(link, false);
		if (err)
			return err;
	}
	return -ENOLINK;
}

#endif
