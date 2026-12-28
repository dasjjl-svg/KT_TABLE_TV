// SPDX-License-Identifier: GPL-2.0-only
/*
 * CT1105-SB, Hi3798CV200 HDMI TX, Silicon Image CPI (page F).
 * The existing boot display supplies clocks, pinmux and HDMI video. Only
 * the CPI registers are writable here. Userspace supplies the HDMI VSDB
 * physical address after the rear port has been selected and EDID checked.
 *
 * No new interrupt handler on the shared HDMI TX interrupt. Drain the
 * 3-frame RX FIFO by polling only while a logical address is requested.
 */
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/ioport.h>
#include <linux/jiffies.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/workqueue.h>
#include <media/cec.h>

#define HDMI_BASE	0xf8ce0000
#define HDMI_RESET3	0x0048
#define HDMI_HPD_OVR	0x029c
#define HDMI_HPD_RSEN	0x18ec
#define HDMI_CPI_BASE	0x3c00
#define CRG67		0xf8a2210c
#define IOSHARE		0xf8a21000
#define GPIO9		0xf8b29000

/* The 8-bit register indices are on a 32-bit stride. */
#define CPI_ID		0x80
#define CPI_REVISION	0xa08014ccU
#define CPI_DEBUG	0x87
#define CPI_TX_SRC	0x88
#define CPI_TX_DST	0x89
#define CPI_CONFIG	0x8e
#define CPI_TX_OPCODE	0x8f
#define CPI_TX_START	0x9f
#define CPI_RETRIES	0xa0
#define CPI_ADDR_LO	0xa2
#define CPI_ADDR_HI	0xa3
#define CPI_IRQ_EN0	0xa4
#define CPI_IRQ_EN1	0xa5
#define CPI_STATUS0	0xa6
#define CPI_STATUS1	0xa7
#define CPI_RX_CTL	0xac
#define CPI_RX_COUNT	0xad
#define CPI_RX_HEADER	0xae
#define CPI_DISCOVER	0xe0

#define TX_FLUSH	BIT(7)	/* DEBUG */
#define TX_POLL		BIT(7)	/* TX_DST */
#define TX_SEND		BIT(4)	/* TX_START */
#define CPI_PASSTHRU	BIT(4)	/* CONFIG */
#define TX_FULL		BIT(6)	/* STATUS0 */
#define TX_DONE		BIT(5)
#define TX_EMPTY	BIT(2)
#define RX_EVENTS	(BIT(1) | BIT(0))
#define TX_NACK		BIT(1)	/* STATUS1, retry limit reached */
#define RX_ERRORS	(BIT(4) | BIT(3) | BIT(2) | BIT(0))
#define RX_CLEAR	BIT(1)	/* RX_CTL */
#define RX_POP		BIT(0)
#define RX_ERR		BIT(7)	/* RX_COUNT */
#define RX_FRAMES	GENMASK(5, 4)

struct ct_cpi {
	void __iomem *hdmi, *crg, *gpio, *pads;
	struct cec_adapter *adap;
	struct delayed_work work;
	struct mutex lock; /* held after adap->lock, never around core callbacks */
	unsigned long deadline;
	bool enabled, sending, stopping;
	u8 saved_config, saved_retries, saved_src;
};

static u8 cpi_read(struct ct_cpi *c, u8 index)
{
	return readl(c->hdmi + HDMI_CPI_BASE + 4 * index) & 0xff;
}

static void cpi_write(struct ct_cpi *c, u8 index, u8 value)
{
	writel(value, c->hdmi + HDMI_CPI_BASE + 4 * index);
}

static bool cpi_present(struct ct_cpi *c)
{
	u32 id = 0;
	int i;

	/* CRG67 bus and CEC clocks must be on, both resets deasserted. */
	if ((readl(c->crg) & 0x303) != 3 ||
	    (readl(c->hdmi + HDMI_RESET3) & BIT(7)))
		return false;
	for (i = 0; i < 4; ++i)
		id |= (u32)cpi_read(c, CPI_ID + i) << (8 * i);
	return id == CPI_REVISION;
}

static bool cpi_external(struct ct_cpi *c)
{
	/* The internal scaler asserts HPD too. Require GPIO9_7 high, driven
	 * as GPIO, correct HPD and CEC pin assignments, physical HPD and
	 * qualified HPD state. Do not require RSEN during TV standby.
	 */
	return cpi_present(c) &&
	       (readl(c->pads + 63 * 4) & 7) == 4 &&
	       (readl(c->pads + 66 * 4) & 3) == 1 &&
	       (readl(c->pads + 69 * 4) & 3) == 1 &&
	       (readb(c->gpio + 0x400) & BIT(7)) &&
	       (readb(c->gpio + 0x200) & BIT(7)) &&
	       !(readl(c->hdmi + HDMI_HPD_OVR) & BIT(0)) &&
	       (readl(c->hdmi + HDMI_HPD_RSEN) & 7) == 5;
}

static void cpi_flush(struct ct_cpi *c)
{
	/* Acknowledging the retry event first would re-send the frame. */
	cpi_write(c, CPI_DEBUG, cpi_read(c, CPI_DEBUG) | TX_FLUSH);
	cpi_write(c, CPI_STATUS1, TX_NACK);
	cpi_write(c, CPI_STATUS0, TX_EMPTY | TX_DONE);
}

static void cpi_disable_locked(struct ct_cpi *c)
{
	if (!c->enabled)
		return;
	c->enabled = false;
	cancel_delayed_work(&c->work);
	if (cpi_present(c)) {
		if (c->sending)
			cpi_flush(c);
		cpi_write(c, CPI_ADDR_LO, 0);
		cpi_write(c, CPI_ADDR_HI, 0);
		cpi_write(c, CPI_TX_SRC, c->saved_src);
		cpi_write(c, CPI_RETRIES, c->saved_retries);
		cpi_write(c, CPI_CONFIG, c->saved_config);
	}
	c->sending = false;
}

static int cpi_enable(struct cec_adapter *adap, bool enable)
{
	struct ct_cpi *c = cec_get_drvdata(adap);
	int ret = 0;

	mutex_lock(&c->lock);
	if (!enable) {
		cpi_disable_locked(c);
		goto out;
	}
	if (c->stopping || !adap->phys_addr ||
	    adap->phys_addr == CEC_PHYS_ADDR_INVALID || !cpi_external(c)) {
		ret = -ENOLINK;
		goto out;
	}
	/* Refuse to disturb a preconfigured or interrupt-driven client. */
	if (cpi_read(c, CPI_IRQ_EN0) || cpi_read(c, CPI_IRQ_EN1) ||
	    cpi_read(c, CPI_ADDR_LO) || cpi_read(c, CPI_ADDR_HI) ||
	    (cpi_read(c, CPI_DEBUG) & 7) ||
	    (cpi_read(c, CPI_DISCOVER) & BIT(0)) ||
	    (cpi_read(c, CPI_STATUS0) & TX_FULL) ||
	    (cpi_read(c, CPI_STATUS1) & TX_NACK)) {
		ret = -EBUSY;
		goto out;
	}
	c->saved_config = cpi_read(c, CPI_CONFIG);
	c->saved_retries = cpi_read(c, CPI_RETRIES);
	c->saved_src = cpi_read(c, CPI_TX_SRC);
	cpi_write(c, CPI_CONFIG, c->saved_config & ~CPI_PASSTHRU);
	/* One attempt per adap_transmit. CEC core owns retransmission. */
	cpi_write(c, CPI_RETRIES, c->saved_retries & ~7);
	cpi_write(c, CPI_RX_CTL, cpi_read(c, CPI_RX_CTL) | RX_CLEAR);
	cpi_write(c, CPI_STATUS0, TX_EMPTY | TX_DONE | RX_EVENTS);
	cpi_write(c, CPI_STATUS1, RX_ERRORS);
	c->enabled = true;
	schedule_delayed_work(&c->work, msecs_to_jiffies(20));
out:
	mutex_unlock(&c->lock);
	return ret;
}

static int cpi_address(struct cec_adapter *adap, u8 addr)
{
	struct ct_cpi *c = cec_get_drvdata(adap);
	u16 mask = addr < CEC_LOG_ADDR_UNREGISTERED ? BIT(addr) : 0;
	int ret = 0;

	mutex_lock(&c->lock);
	if (c->enabled && !c->stopping && cpi_external(c)) {
		cpi_write(c, CPI_ADDR_LO, mask & 0xff);
		cpi_write(c, CPI_ADDR_HI, mask >> 8);
		cpi_write(c, CPI_TX_SRC, addr & 15);
	} else if (addr != CEC_LOG_ADDR_INVALID) {
		ret = -ENOLINK;
	}
	mutex_unlock(&c->lock);
	return ret;
}

static int cpi_transmit(struct cec_adapter *adap, u8 attempts, u32 free_time,
			struct cec_msg *msg)
{
	struct ct_cpi *c = cec_get_drvdata(adap);
	unsigned int delay = CEC_FREE_TIME_TO_USEC(free_time);
	unsigned int i;
	int ret = 0;

	if (!attempts || !msg->len || msg->len > CEC_MAX_MSG_SIZE)
		return -EINVAL;
	if (!adap->phys_addr || adap->phys_addr == CEC_PHYS_ADDR_INVALID)
		return -ENOLINK;

	usleep_range(delay, delay + 1000);
	mutex_lock(&c->lock);
	if (!c->enabled || c->stopping || !cpi_external(c)) {
		ret = -ENOLINK;
		goto out;
	}
	if (c->sending || (cpi_read(c, CPI_STATUS0) & TX_FULL)) {
		ret = -EBUSY;
		goto out;
	}
	if (cpi_read(c, CPI_STATUS1) & TX_NACK)
		cpi_flush(c);
	cpi_write(c, CPI_STATUS0, TX_DONE | TX_EMPTY);
	cpi_write(c, CPI_TX_SRC, cec_msg_initiator(msg));
	if (msg->len == 1) {
		cpi_write(c, CPI_TX_DST, TX_POLL | cec_msg_destination(msg));
	} else {
		cpi_write(c, CPI_TX_DST, cec_msg_destination(msg));
		for (i = 1; i < msg->len; ++i)
			cpi_write(c, CPI_TX_OPCODE + i - 1, msg->msg[i]);
		if (!cpi_external(c)) {
			ret = -ENOLINK;
			goto out;
		}
		cpi_write(c, CPI_TX_START, TX_SEND | (msg->len - 2));
	}
	c->sending = true;
	/* Nominal wire time including start is 4.5 ms + 24 ms per byte. */
	c->deadline = jiffies + msecs_to_jiffies(180 + 27 * msg->len);
	mod_delayed_work(system_wq, &c->work, msecs_to_jiffies(5));
out:
	mutex_unlock(&c->lock);
	return ret;
}

static void cpi_receive(struct ct_cpi *c, struct cec_msg *msg)
{
	u8 count = cpi_read(c, CPI_RX_COUNT);
	unsigned int len = (count & 15) + 2;
	int i;

	if (!(count & RX_FRAMES))
		return;
	if (!(count & RX_ERR) && len <= CEC_MAX_MSG_SIZE) {
		msg->len = len;
		for (i = 0; i < len; ++i)
			msg->msg[i] = cpi_read(c, CPI_RX_HEADER + i);
	}
	/* Bad frames must leave the FIFO too. */
	cpi_write(c, CPI_RX_CTL, cpi_read(c, CPI_RX_CTL) | RX_POP);
	cpi_write(c, CPI_STATUS0, RX_EVENTS);
}

static void cpi_poll(struct work_struct *work)
{
	struct ct_cpi *c = container_of(to_delayed_work(work), struct ct_cpi, work);
	struct cec_msg msg = {};
	u8 result = 0, s0, s1;

	mutex_lock(&c->lock);
	if (!c->enabled || c->stopping) {
		mutex_unlock(&c->lock);
		return;
	}
	if (!cpi_external(c)) {
		cpi_disable_locked(c);
		mutex_unlock(&c->lock);
		cec_s_phys_addr(c->adap, CEC_PHYS_ADDR_INVALID, false);
		return;
	}
	s0 = cpi_read(c, CPI_STATUS0);
	s1 = cpi_read(c, CPI_STATUS1);
	if (c->sending) {
		if (s1 & TX_NACK) {
			cpi_flush(c);
			result = CEC_TX_STATUS_NACK;
		} else if (s0 & TX_DONE) {
			cpi_write(c, CPI_STATUS0, TX_EMPTY | TX_DONE);
			result = CEC_TX_STATUS_OK;
		} else if (time_after_eq(jiffies, c->deadline)) {
			cpi_flush(c);
			result = CEC_TX_STATUS_ERROR | CEC_TX_STATUS_MAX_RETRIES;
		}
		if (result)
			c->sending = false;
	}
	if (s1 & RX_ERRORS)
		cpi_write(c, CPI_STATUS1, s1 & RX_ERRORS);
	cpi_receive(c, &msg);
	schedule_delayed_work(&c->work, msecs_to_jiffies(c->sending ? 5 : 20));
	mutex_unlock(&c->lock);

	if (result)
		cec_transmit_attempt_done(c->adap, result);
	if (msg.len)
		cec_received_msg(c->adap, &msg);
}

static const struct cec_adap_ops cpi_ops = {
	.adap_enable = cpi_enable,
	.adap_log_addr = cpi_address,
	.adap_transmit = cpi_transmit,
};

static int __init cpi_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct ct_cpi *c;
	int ret;

	c = devm_kzalloc(dev, sizeof(*c), GFP_KERNEL);
	if (!c)
		return -ENOMEM;
	if (!devm_request_mem_region(dev, HDMI_BASE + HDMI_CPI_BASE + 0x200,
				     0x200, dev_name(dev)))
		return -EBUSY;
	c->hdmi = devm_ioremap(dev, HDMI_BASE, 0x4000);
	c->crg = devm_ioremap(dev, CRG67, 4);
	c->gpio = devm_ioremap(dev, GPIO9, 0x1000);
	c->pads = devm_ioremap(dev, IOSHARE, 0x180);
	if (!c->hdmi || !c->crg || !c->gpio || !c->pads)
		return -ENOMEM;
	if (!cpi_present(c))
		return -ENODEV;

	mutex_init(&c->lock);
	INIT_DELAYED_WORK(&c->work, cpi_poll);
	platform_set_drvdata(pdev, c);
	c->adap = cec_allocate_adapter(&cpi_ops, c, "ct1105-hdmi",
				       CEC_CAP_PHYS_ADDR | CEC_CAP_LOG_ADDRS |
				       CEC_CAP_TRANSMIT | CEC_CAP_NEEDS_HPD, 1);
	if (IS_ERR(c->adap))
		return PTR_ERR(c->adap);
	ret = cec_register_adapter(c->adap, dev);
	if (ret)
		cec_delete_adapter(c->adap);
	return ret;
}

static void cpi_remove(struct platform_device *pdev)
{
	struct ct_cpi *c = platform_get_drvdata(pdev);

	mutex_lock(&c->lock);
	c->stopping = true;
	cpi_disable_locked(c);
	mutex_unlock(&c->lock);
	cancel_delayed_work_sync(&c->work);
	cec_unregister_adapter(c->adap);
}

static struct platform_device *cpi_device;
static struct platform_driver cpi_driver = {
	.driver = {
		.name = "ct1105-cec",
		.suppress_bind_attrs = true,
	},
	.remove = cpi_remove,
};

static int __init cpi_init(void)
{
	if (!of_machine_is_compatible("kaonmedia,ct1105-sb"))
		return -ENODEV;
	cpi_device = platform_create_bundle(&cpi_driver, cpi_probe, NULL, 0, NULL, 0);
	return PTR_ERR_OR_ZERO(cpi_device);
}

static void __exit cpi_exit(void)
{
	platform_device_unregister(cpi_device);
	platform_driver_unregister(&cpi_driver);
}

module_init(cpi_init);
module_exit(cpi_exit);
MODULE_DESCRIPTION("CT1105-SB rear HDMI CEC adapter");
MODULE_LICENSE("GPL");
