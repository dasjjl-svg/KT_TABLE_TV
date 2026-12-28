// SPDX-License-Identifier: GPL-2.0-only
/*
 * CT1105-SB Hi3798CV200 DHD0 -> Silicon Image TX timing control.
 *
 * Caller serializes these operations with routing, DDC and CEC. No writes on
 * probe or for the native VIC. We qualify the live 1080p handoff before using
 * it. Keep the boot HPLL, color conversion and 10-bit YCbCr 4:4:4 packetizer.
 * Only the integrated DRM driver can recompose both planes at 1280x720.
 *
 * Field references: CV200 hi_reg_vdp.h, hi_reg_crg.h, vdp_hal_chn.c,
 * hal_specific_config.c (CLOCK_DIV_2/4), imagev200 si_drv_tx_regs.h,
 * hdmi_hal.c (STB TMDS zones), si_mod_tx_hdmi.c (PHY OE sequence).
 */
#ifndef CT1105_HDMI_MODES_H
#define CT1105_HDMI_MODES_H

#include <linux/delay.h>
#include <linux/device.h>
#include <linux/io.h>
#include <linux/kernel.h>

#define CTM_CRG54	0x0d8
#define CTM_CRG67	0x10c
#define CTM_DIV		GENMASK(19, 18)
#define CTM_DIV4	BIT(18)		/* DIV2 is encoded as 0 */
#define CTM_CTRL	0x00
#define CTM_VSYNC	0x04
#define CTM_HSYNC1	0x08
#define CTM_HSYNC2	0x0c
#define CTM_PULSE	0x14
#define CTM_VTTHD	0x1c
#define CTM_ZONE	0x222
#define CTM_AVI		0x60c		/* Direct AVI checksum + 13 payload bytes */
#define CTM_DP		0x7b2
#define CTM_TMDS	0x7f8
#define CTM_PERIOD	0xb88
#define CTM_WIDTH	0xb8c
#define CTM_HEIGHT	0xb8e
#define CTM_FRONT	0xb94

struct ct_hdmi_modes {
	void __iomem *crg, *dhd, *tx;
	int (*resize)(void *data, bool hd720);
	void *data;
	u32 thd;
	u8 avi[14], dp, tmds, vic;
	bool scaled;
};

struct ct_mode {
	u8 vic;
	u16 width, height, hback, hfront, hpulse, vback, vfront, hz;
};

/* Back porch includes the sync pulse. Vsync is five lines in all four. */
static const struct ct_mode ct_timings[] = {
	{ 16, 1920, 1080, 192,  88, 44, 41, 4, 60 },
	{ 31, 1920, 1080, 192, 528, 44, 41, 4, 50 },
	{  4, 1280,  720, 260, 110, 40, 25, 5, 60 },
	{ 19, 1280,  720, 260, 440, 40, 25, 5, 50 },
};

static u8 ctm_read(struct ct_hdmi_modes *m, unsigned int reg)
{
	return readl(m->tx + 4 * reg) & 0xff;
}

static void ctm_write(struct ct_hdmi_modes *m, unsigned int reg, u8 val)
{
	writel(val, m->tx + 4 * reg);
}

static u32 ctm_pair(struct ct_hdmi_modes *m, unsigned int reg)
{
	return ctm_read(m, reg) | (ctm_read(m, reg + 1) << 8);
}

static bool ctm_clocks(struct ct_hdmi_modes *m)
{
	/* No gating, resets, shared PLL reprogramming or alternate clock source. */
	return (readl(m->crg + CTM_CRG54) &
		(BIT(30) | BIT(29) | BIT(16) | 0x11)) == (BIT(16) | 0x11) &&
	       (readl(m->crg + CTM_CRG67) & 0x101) == 1;
}

static u32 ctm_vsync(const struct ct_mode *t)
{
	return (t->height - 1U) | ((t->vback - 1U) << 12) | ((t->vfront - 1U) << 22);
}

static u32 ctm_hsync(const struct ct_mode *t)
{
	return (t->width - 1U) | ((t->hback - 1U) << 16);
}

/* Both interrupts count from end of active scan. Preserve mode/reserved bits. */
static u32 ctm_threshold(struct ct_hdmi_modes *m, const struct ct_mode *t)
{
	u32 lo = m->thd & 0x1fff, hi = (m->thd >> 16) & 0x1fff;

	if (t->height == 1080)
		return m->thd;
	return (m->thd & 0xe000e000) | (lo * 2 / 3) | ((hi * 2 / 3) << 16);
}

/* FDET measures input to the transmitter, independently of VDP register
 * readback. Its 100 MHz period counter includes the board's 1000/1001 rate.
 */
static bool ctm_locked(struct ct_hdmi_modes *m, const struct ct_mode *t)
{
	u32 period, nominal = 100000000U / t->hz;
	bool small = t->height == 720;

	if (!(ctm_read(m, 0x031) & 1) ||
	    (readl(m->dhd + CTM_CTRL) & (BIT(31) | BIT(28) | BIT(10) | 0x1f)) !=
	    (BIT(31) | BIT(4)))
		return false;
	period = ctm_pair(m, CTM_PERIOD) | (ctm_pair(m, CTM_PERIOD + 2) << 16);
	return period >= nominal - nominal / 100 && period <= nominal + nominal / 100 &&
	       ctm_pair(m, CTM_WIDTH) == t->width && ctm_pair(m, CTM_HEIGHT) == t->height &&
	       ctm_pair(m, CTM_FRONT) == t->hfront &&
	       (readl(m->crg + CTM_CRG54) & CTM_DIV) == (small ? CTM_DIV4 : 0) &&
	       (ctm_read(m, CTM_ZONE) & 0xc3) == (small ? 0x82 : 0x41) &&
	       readl(m->dhd + CTM_HSYNC1) == ctm_hsync(t) &&
	       readl(m->dhd + CTM_HSYNC2) == t->hfront - 1U &&
	       readl(m->dhd + CTM_VSYNC) == ctm_vsync(t) &&
	       (readl(m->dhd + CTM_PULSE) & 0xffffff) == (4U << 16 | (t->hpulse - 1U)) &&
	       readl(m->dhd + CTM_VTTHD) == ctm_threshold(m, t);
}

static int ct_modes_init(struct device *dev, struct ct_hdmi_modes *m, void __iomem *tx)
{
	u8 sum = 0x82 + 2 + 13;
	unsigned int i;

	m->crg = devm_ioremap(dev, 0xf8a22000, 0x1000);
	m->dhd = devm_ioremap(dev, 0xf8ccc000, 0x100);
	m->tx = tx;
	if (!m->crg || !m->dhd || !tx)
		return -ENOMEM;
	if (!ctm_clocks(m))
		return -ENODEV;
	m->thd = readl(m->dhd + CTM_VTTHD);
	if (!ctm_locked(m, &ct_timings[0]) || !(ctm_read(m, 0x0f7) & 2) ||
	    (ctm_read(m, 0x7ba) & 0x30) != 0x30 ||
	    (ctm_read(m, 0x7b1) & 0x13) != 1 || (ctm_read(m, 0x066) & 0x83) != 0x81)
		return -ENODEV;
	m->dp = ctm_read(m, CTM_DP);
	m->tmds = ctm_read(m, CTM_TMDS);
	for (i = 0; i < ARRAY_SIZE(m->avi); i++) {
		m->avi[i] = ctm_read(m, CTM_AVI + i);
		sum += m->avi[i];
	}
	if ((m->dp & 0xa7) != 0xa7 || !(m->tmds & 0x10) || sum ||
	    (m->avi[1] & 0xec) != 0x40 || m->avi[4] != 16 || (m->avi[5] & 0xf))
		return -ENODEV;
	m->vic = 16;
	return 0;
}

static u32 ct_modes_supported(struct ct_hdmi_modes *m)
{
	return BIT(16) | BIT(31) | (m->resize ? BIT(4) | BIT(19) : 0);
}

static void ctm_output(struct ct_hdmi_modes *m, bool on)
{
	ctm_write(m, CTM_TMDS, on ? m->tmds : m->tmds & ~0x10);
	if (on)
		usleep_range(1000, 1500);
	ctm_write(m, CTM_DP, on ? m->dp : m->dp & ~0xa7);
}

static int ctm_update_avi(struct ct_hdmi_modes *m, u8 vic)
{
	u8 avi[ARRAY_SIZE(m->avi)];
	unsigned int i;

	memcpy(avi, m->avi, sizeof(avi));
	avi[0] += avi[4] - vic;
	avi[4] = vic;
	/* Writing checksum preloads the v2 header. Byte 13 commits the packet.
	 * Do not touch the shared indexed INFO_FSEL or any other packet slot.
	 */
	for (i = 0; i < ARRAY_SIZE(avi); i++)
		ctm_write(m, CTM_AVI + i, avi[i]);
	for (i = 0; i < ARRAY_SIZE(avi); i++)
		if (ctm_read(m, CTM_AVI + i) != avi[i])
			return -EIO;
	return 0;
}

/* PHY output is off throughout. Shrink planes before DHD0, expand them after
 * DHD0, so the source rectangle always fits. Leave HPLL and all resets alone.
 */
static int ctm_program(struct ct_hdmi_modes *m, const struct ct_mode *t)
{
	bool small = t->height == 720;
	u32 crg, pulse;
	int ret, i;

	if (small && !m->scaled) {
		ret = m->resize(m->data, true);
		if (ret)
			return ret;
		m->scaled = true;
	}
	crg = readl(m->crg + CTM_CRG54);
	if ((crg & CTM_DIV) != (small ? CTM_DIV4 : 0))
		writel((crg & ~CTM_DIV) | (small ? CTM_DIV4 : 0), m->crg + CTM_CRG54);
	/* 10-bit packer: TMDS transitions between 185.4 and 92.7 MHz.
	 * TX_ZONE_CTL2[7:6] is read-only status, [1:0] selects the PHY band.
	 */
	if ((ctm_read(m, CTM_ZONE) & 3) != (small ? 2 : 1))
		ctm_write(m, CTM_ZONE, small ? 2 : 1);

	pulse = readl(m->dhd + CTM_PULSE) & 0xffff0000;
	writel(ctm_hsync(t), m->dhd + CTM_HSYNC1);
	writel(t->hfront - 1U, m->dhd + CTM_HSYNC2);
	writel(ctm_vsync(t), m->dhd + CTM_VSYNC);
	writel(pulse | (t->hpulse - 1U), m->dhd + CTM_PULSE);
	writel(ctm_threshold(m, t), m->dhd + CTM_VTTHD);
	writel(readl(m->dhd + CTM_CTRL) | BIT(0), m->dhd + CTM_CTRL);

	/* Require the new active size, front porch, rate and PHY lock, not
	 * just a shadow register update. Allow several frames to settle.
	 */
	for (i = 0; i < 40; i++) {
		usleep_range(3000, 4000);
		if (ctm_locked(m, t))
			break;
	}
	if (i == 40)
		return -ETIMEDOUT;
	if (!small && m->scaled) {
		ret = m->resize(m->data, false);
		if (ret)
			return ret;
		m->scaled = false;
	}
	return ctm_update_avi(m, t->vic);
}

/* Restore works without HPD. Do not route the panel until it succeeds. */
static int ct_modes_restore(struct ct_hdmi_modes *m)
{
	int ret;

	if (m->vic == 16)
		return 0;
	if (!ctm_clocks(m))
		return -ENODEV;
	ctm_output(m, false);
	ret = ctm_program(m, &ct_timings[0]);
	ctm_output(m, true);
	m->vic = ret ? 0 : 16;
	return ret;
}

static int ct_modes_set(struct ct_hdmi_modes *m, unsigned int vic)
{
	const struct ct_mode *t = NULL, *old = NULL;
	unsigned int i;
	int ret;

	if (vic >= 32 || !(ct_modes_supported(m) & BIT(vic)))
		return -EINVAL;
	for (i = 0; i < ARRAY_SIZE(ct_timings); i++) {
		if (ct_timings[i].vic == vic)
			t = &ct_timings[i];
		if (ct_timings[i].vic == m->vic)
			old = &ct_timings[i];
	}
	if (!old || !t || !ctm_clocks(m) || !ctm_locked(m, old))
		return -EIO;
	if (vic == m->vic)
		return 0;
	ctm_output(m, false);
	m->vic = 0; /* A failed transaction must retry restoration on disconnect. */
	ret = ctm_program(m, t);
	ctm_output(m, true);
	if (ret) {
		if (ct_modes_restore(m))
			return -EIO;
		return ret;
	}
	m->vic = t->vic;
	return 0;
}

#endif
