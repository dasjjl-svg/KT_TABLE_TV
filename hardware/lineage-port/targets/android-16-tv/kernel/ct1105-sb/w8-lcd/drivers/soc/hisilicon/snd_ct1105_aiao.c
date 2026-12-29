// SPDX-License-Identifier: GPL-2.0
/*
 * Kaonmedia CT1105-SB (HiSilicon Hi3798CV200) ALSA Primary Audio Driver
 *   - Playback (pcmC0D0p): AIAO TX2 @ 0xf8cd2200 -> on-SoC TIANLAI ADAC DAC0 @ 48 kHz S16_LE Stereo
 *   - Capture  (pcmC0D0c): On-board Conexant CX20921 Far-Field Mic DSP (I2C2 @ 0x41, GPIO4_0 RST#)
 *                          -> AIAO I2S0 / RX0 @ 0xf8cd1000 (16 kHz S16_LE I2S Master, resampled on
 *                          demand to requested ALSA capture rate 8..48 kHz, mono/stereo)
 *
 * Implements the archived and verified CT1105-SB SoC register sequences:
 *   1. AIAO CRG (0xf8a22118) + AIAO global (0xf8cd000c..0x34) reset & MCLK bring-up
 *   2. AIAO TX2 (port 0x12, 0xf8cd2200 + 0x0150/0x0154/0x002c) 48 kHz 16-bit 2ch I2S
 *   3. AIAO RX0 (port 0x00, 0xf8cd1000 + 0x0100/0x0104 + 0x0140/0x0144 + 0x0028/0x002c)
 *      16 kHz 16-bit 2ch I2S Master (MCLK=4.096 MHz, BCLK=1.024 MHz, WS=16 kHz) from CX20921
 *   4. TIANLAI internal ADAC DAC0 (CRG 0xf8a22114 + PERI 0xf8a20110/0x114/0x160) 48 kHz
 *      28-step anti-pop sequence with digital volume/mute control
 *   5. Dedicated 30-bit (< 1 GiB) 128-byte-aligned coherent DMA TX2 & RX0 rings + hrtimer
 *      period feeders matching stock CT1105 SndPeroidCallback / AiPeroidCallback semantics
 *
 * Hardware safety invariants:
 *   - An explicit CT1105 board DT node opts into I2C3 @0x3e speaker control during
 *     confirmed TX2 DMA playback. Existing DTBs retain their original PCM-only behavior.
 *   - Registers ALSA card 0 ("CT1105AIAO", pcmC0D0p + pcmC0D0c + controlC0) for Android 16
 *     AIDL StreamPrimary / PrimaryMixer, falling back cleanly to hrtimer virtual pacing if
 *     hw_aiao_enable=0 or MMIO capability preflight fails.
 */

#include <linux/bitfield.h>
#include <linux/build_bug.h>
#include <linux/delay.h>
#include <linux/dma-mapping.h>
#include <linux/err.h>
#include <linux/fs.h>
#include <linux/hrtimer.h>
#include <linux/i2c.h>
#include <linux/gpio/consumer.h>
#include <linux/regmap.h>
#include <linux/workqueue.h>
#include <linux/init.h>
#include <linux/io.h>
#include <linux/ktime.h>
#include <linux/math64.h>
#include <linux/miscdevice.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/sysfs.h>
#include <linux/uaccess.h>
#include <sound/control.h>
#include <sound/core.h>
#include <sound/initval.h>
#include <sound/pcm.h>
#include <sound/pcm_params.h>

#include "ct1105_qbs.h"
#include "ct1105_qbs_dsp.h"

#define DRV_NAME		"snd_ct1105_aiao"

#define PERI_PHYS_BASE		0xF8A20000UL
#define PERI_PHYS_SIZE		0x00001000UL
#define CRG_PHYS_BASE		0xF8A22000UL
#define CRG_PHYS_SIZE		0x00001000UL
#define AIAO_PHYS_BASE		0xF8CD0000UL
#define AIAO_PHYS_SIZE		0x00004000UL
#define GPIO4_PHYS_BASE		0xF8B24000UL
#define GPIO4_PHYS_SIZE		0x00001000UL
#define PL061_GPIO_DIR		0x400U

#define AIAO_SWITCH_RX_BCLK	0x0028U
#define AIAO_SWITCH_TX_BCLK	0x002cU
#define AIAO_I2S_RX0_CRG0	0x0100U
#define AIAO_I2S_RX0_CRG1	0x0104U
#define AIAO_I2S_TX0_CRG0	0x0140U
#define AIAO_I2S_TX0_CRG1	0x0144U

/* AIAO RX0 (Built-in Conexant CX20921 Far-Field Mic I2S0 @ 16 kHz S16_LE) */
#define AIAO_RX0_BASE		0x1000U
#define RX_IF_ATTRI		(AIAO_RX0_BASE + 0x00U)
#define RX_DSP_CTRL		(AIAO_RX0_BASE + 0x04U)
#define RX_WS_CNT		(AIAO_RX0_BASE + 0x20U)
#define RX_BCLK_CNT		(AIAO_RX0_BASE + 0x24U)
#define RX_BUFF_SADDR		(AIAO_RX0_BASE + 0x80U)
#define RX_BUFF_SIZE		(AIAO_RX0_BASE + 0x84U)
#define RX_BUFF_WPTR		(AIAO_RX0_BASE + 0x88U)
#define RX_BUFF_RPTR		(AIAO_RX0_BASE + 0x8cU)
#define RX_BUFF_ALFULL_TH	(AIAO_RX0_BASE + 0x90U)
#define RX_TRANS_SIZE		(AIAO_RX0_BASE + 0x94U)
#define RX_INT_ENA		(AIAO_RX0_BASE + 0xa0U)
#define RX_INT_CLR		(AIAO_RX0_BASE + 0xacU)

#define RX_CTRL_MUTE_FADE_EN	BIT(1)
#define RX_CTRL_PAUSE_EN	BIT(2)
#define RX_CTRL_BYPASS		BIT(27)
#define RX_CTRL_ENABLE		BIT(28)
#define RX_CTRL_STOP_ACK	BIT(29)

/* Stock HAL_AIAO_P_SetRxI2SDfAttr: I2S 16-bit 2ch SD0 master, ch0..3=0..3 */
#define RX0_IF_ATTRI_16K_I2S	0xe4800014U
/* Active AIAO_PLL divider: 48 kHz = 0x001af286 -> 16 kHz (4.096 MHz MCLK) = 0x001af286 / 3 */
#define AIAO_MCLK_DIV_16K	0x0008fb82U

#define AIAO_TX2_BASE		0x2200U
#define TX_IF_ATTRI		(AIAO_TX2_BASE + 0x00U)
#define TX_DSP_CTRL		(AIAO_TX2_BASE + 0x04U)
#define TX_BUFF_SADDR		(AIAO_TX2_BASE + 0x80U)
#define TX_BUFF_SIZE		(AIAO_TX2_BASE + 0x84U)
#define TX_BUFF_WPTR		(AIAO_TX2_BASE + 0x88U)
#define TX_BUFF_RPTR		(AIAO_TX2_BASE + 0x8cU)
#define TX_BUFF_ALEMPTY_TH	(AIAO_TX2_BASE + 0x90U)
#define TX_TRANS_SIZE		(AIAO_TX2_BASE + 0x94U)
#define TX_INT_ENA		(AIAO_TX2_BASE + 0xa0U)
#define TX_INT_CLR		(AIAO_TX2_BASE + 0xacU)

#define TX_CTRL_MUTE_EN		BIT(0)
#define TX_CTRL_MUTE_FADE_EN	BIT(1)
#define TX_CTRL_VOLUME		GENMASK(14, 8)
#define TX_CTRL_FADE_IN_RATE	GENMASK(19, 16)
#define TX_CTRL_FADE_OUT_RATE	GENMASK(23, 20)
#define TX_CTRL_BYPASS		BIT(27)
#define TX_CTRL_ENABLE		BIT(28)
#define TX_CTRL_STOP_ACK	BIT(29)
#define AIAO_LOW24		0x00ffffffU

#define CT1105_RATE		48000U
#define CT1105_CAPTURE_HW_RATE	16000U
#define CT1105_CHANNELS		2U
#define CT1105_FRAME_BYTES	4U
#define CT1105_SPEAKER_IDLE_OFF_MS	1200U

/* Dedicated 128-byte-aligned <1 GiB hardware rings for AIAO TX2 and RX0 DMA */
#define HW_RING_BYTES		65536U
#define HW_RING_PERIOD_BYTES	2048U
#define HW_RX_TRANS_BYTES	128U
#define HW_RING_PRIME_BYTES	4096U
#define HW_RING_TARGET_AHEAD	6144U
#define HW_RING_GUARD_BYTES	256U

static int hw_aiao_enable = -1;
module_param(hw_aiao_enable, int, 0644);
MODULE_PARM_DESC(hw_aiao_enable,
		 "Enable Hi3798CV200 AIAO+ADAC+RX0 MMIO (-1=auto on ct1105-sb, 0=virtual hrtimer, 1=force)");

static int qbs_default_mode = CT_QBS_MODE_BYPASS;
module_param(qbs_default_mode, int, 0644);
MODULE_PARM_DESC(qbs_default_mode,
		 "Default QBS audio DSP mode (0=bypass, 1=stock TV, 2=stock GenieMusic, 3=voice, 4=bass, 5=night, 6=custom)");

enum ct1105_mmio_reg {
	MMIO_CRG = 0,
	MMIO_PERI = 1,
	MMIO_AIAO = 2,
};

struct ct1105_reg_step {
	u8 region;
	u8 is_delay;
	u8 delay_ms_unit;
	u32 offset;
	u32 clear_mask;
	u32 set_bits;
};

struct ct1105_amp {
	struct regmap *map;
	struct gpio_desc *input_select;
};

struct ct1105_aiao_chip {
	struct ct1105_amp *amp;
	struct work_struct speaker_work;
	struct delayed_work speaker_idle_work;
	u64 speaker_epoch, speaker_on_epoch;
	ktime_t speaker_progress;
	ktime_t last_audible_pcm_kt;
	bool has_audible_pcm;
	bool speaker_wanted, speaker_blocked, speaker_suspended, speaker_idle_off;
	bool speaker_gain_limited; /* One-way policy latch protected by lock. */
	bool speaker_off, speaker_warm; /* Worker-owned; read by PM after flush_work. */
	struct platform_device *pdev;
	struct snd_card *card;
	struct snd_pcm *pcm;
	struct snd_pcm_substream *substream;
	struct snd_pcm_substream *cap_substream;

	struct mutex domain_lock;
	spinlock_t lock;
	spinlock_t cap_lock;

	void __iomem *peri;
	void __iomem *crg;
	void __iomem *aiao;

	u8 *hw_ring_area;
	dma_addr_t hw_ring_phys;
	u8 *hw_rx_ring_area;
	dma_addr_t hw_rx_ring_phys;

	bool is_ct1105_board;
	bool domain_ready;
	bool domain_failed;
	bool hw_tx_active;
	bool hw_tx_started;
	bool running;

	int master_switch;
	int master_vol[2];
	int pcm_vol[2];
	int capture_switch;
	int capture_vol;

	struct hrtimer timer;
	ktime_t period_ns;
	ktime_t last_tick_kt;
	u64 frac_ns;

	snd_pcm_uframes_t alsa_hw_ptr;
	snd_pcm_uframes_t period_accum;
	snd_pcm_uframes_t alsa_feed_frame;
	u32 hw_wptr;
	u32 hw_last_rptr;

	/* Independent RX0 capture state */
	struct hrtimer cap_timer;
	ktime_t cap_period_ns;
	ktime_t cap_last_tick_kt;
	ktime_t cap_last_hw_progress_kt;
	u64 cap_frac_ns;
	bool cap_running;
	bool hw_rx_active;
	bool rx_logged_once;

	u32 cap_rate;
	u32 cap_channels;
	u32 cap_step_q16;
	u32 cap_phase_q16;
	s16 cap_prev_l;
	s16 cap_prev_r;
	s16 cap_curr_l;
	s16 cap_curr_r;
	bool cap_has_sample;
	u32 cap_l_peak;
	u32 cap_r_peak;

	snd_pcm_uframes_t cap_alsa_hw_ptr;
	snd_pcm_uframes_t cap_period_accum;
	u32 cap_alsa_write_frame_pos;
	u32 hw_rx_rptr;

	/* QBS multiband audio DSP engine state */
	struct ct1105_qbs_ctx *qbs;
	bool qbs_misc_registered;
	bool qbs_sysfs_registered;
};

static const struct snd_pcm_hardware ct1105_pcm_hw = {
	.info = SNDRV_PCM_INFO_INTERLEAVED |
		SNDRV_PCM_INFO_BLOCK_TRANSFER |
		SNDRV_PCM_INFO_MMAP |
		SNDRV_PCM_INFO_MMAP_VALID |
		SNDRV_PCM_INFO_NO_REWINDS |
		SNDRV_PCM_INFO_PAUSE,
	.formats = SNDRV_PCM_FMTBIT_S16_LE,
	.rates = SNDRV_PCM_RATE_48000,
	.rate_min = CT1105_RATE,
	.rate_max = CT1105_RATE,
	.channels_min = CT1105_CHANNELS,
	.channels_max = CT1105_CHANNELS,
	.buffer_bytes_max = 128 * 1024,
	.period_bytes_min = 256,
	.period_bytes_max = 32 * 1024,
	.periods_min = 2,
	.periods_max = 128,
	.fifo_size = 0,
};

/*
 * Matches Android 16 AIDL primaryInMix profile rates (8000..48000 Hz, MONO/STEREO, S16_LE).
 * At 16000 Hz (used by VoiceServiceTV / Whisper), samples are transferred 1:1 from AIAO RX0.
 */
static const struct snd_pcm_hardware ct1105_pcm_capture_hw = {
	.info = SNDRV_PCM_INFO_INTERLEAVED |
		SNDRV_PCM_INFO_BLOCK_TRANSFER |
		SNDRV_PCM_INFO_MMAP |
		SNDRV_PCM_INFO_MMAP_VALID |
		SNDRV_PCM_INFO_PAUSE,
	.formats = SNDRV_PCM_FMTBIT_S16_LE,
	.rates = SNDRV_PCM_RATE_8000 |
		 SNDRV_PCM_RATE_11025 |
		 SNDRV_PCM_RATE_16000 |
		 SNDRV_PCM_RATE_32000 |
		 SNDRV_PCM_RATE_44100 |
		 SNDRV_PCM_RATE_48000,
	.rate_min = 8000,
	.rate_max = 48000,
	.channels_min = 1,
	.channels_max = 2,
	.buffer_bytes_max = 128 * 1024,
	.period_bytes_min = 128,
	.period_bytes_max = 32 * 1024,
	.periods_min = 2,
	.periods_max = 128,
	.fifo_size = 0,
};

/* Exact 19-step AIAO TX2 48 kHz 16-bit stereo I2S -> internal ADAC sequence */
static const struct ct1105_reg_step aiao_clock_steps_48k[] = {
	{ MMIO_AIAO, 0, 0, 0x2200, 0x03000000U, 0x00000000U },
	{ MMIO_AIAO, 0, 0, 0x2200, 0x0c000000U, 0x04000000U },
	{ MMIO_AIAO, 0, 0, 0x2200, 0x30000000U, 0x20000000U },
	{ MMIO_AIAO, 0, 0, 0x2200, 0xc0000000U, 0xc0000000U },
	{ MMIO_AIAO, 0, 0, 0x2200, 0x00000030U, 0x00000010U },
	{ MMIO_AIAO, 0, 0, 0x2200, 0x0000000cU, 0x00000004U },
	{ MMIO_AIAO, 0, 0, 0x2200, 0x00f00000U, 0x00200000U },
	{ MMIO_AIAO, 0, 0, 0x2200, 0x00000003U, 0x00000000U },
	{ MMIO_AIAO, 0, 0, 0x0150, 0x07ffffffU, 0x001af286U },
	{ MMIO_AIAO, 0, 0, 0x0154, 0x0000000fU, 0x00000003U },
	{ MMIO_AIAO, 0, 0, 0x0154, 0x00000070U, 0x00000030U },
	{ MMIO_AIAO, 0, 0, 0x0154, 0x00000400U, 0x00000000U },
	{ MMIO_AIAO, 0, 0, 0x0154, 0x00000800U, 0x00000000U },
	{ MMIO_AIAO, 0, 0, 0x0154, 0x00002000U, 0x00002000U },
	{ MMIO_AIAO, 0, 0, 0x0154, 0x00002000U, 0x00000000U },
	{ MMIO_AIAO, 0, 0, 0x0154, 0x00000100U, 0x00000100U },
	{ MMIO_AIAO, 0, 0, 0x002c, 0x00000f00U, 0x00000a00U },
	{ MMIO_AIAO, 0, 0, 0x2200, 0x00000003U, 0x00000000U },
	{ MMIO_AIAO, 0, 0, 0x0154, 0x00000100U, 0x00000100U },
};

/* Exact 28-step TIANLAI internal ADAC DAC0 48 kHz anti-pop sequence */
#define DAC_REG(r, off, clr, set)	{ (r), 0, 0, (off), (clr), (set) }
#define DAC_DLY_US(us)			{ 0, 1, 0, 0, 0, (us) }
#define DAC_DLY_MS(ms)			{ 0, 1, 1, 0, 0, (ms) }

static const struct ct1105_reg_step adac_dac0_steps_48k[] = {
	DAC_REG(MMIO_CRG,  0x114, 0x00000000U, 0x00000001U),
	DAC_DLY_US(10),
	DAC_REG(MMIO_PERI, 0x160, 0x00000000U, 0x00002000U),
	DAC_REG(MMIO_PERI, 0x160, 0x00002000U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x160, 0x02000000U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x160, 0x00000000U, 0x01000000U),
	DAC_REG(MMIO_CRG,  0x114, 0x00000000U, 0x00000010U),
	DAC_REG(MMIO_CRG,  0x114, 0x00000010U, 0x00000000U),
	DAC_DLY_MS(1),
	DAC_REG(MMIO_PERI, 0x110, 0xc0000000U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x110, 0x30000000U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x110, 0x00000000U, 0x00007f7fU),
	DAC_REG(MMIO_PERI, 0x110, 0x00800000U, 0x00400000U),
	DAC_REG(MMIO_PERI, 0x160, 0x001f0000U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x114, 0x00000036U, 0x00000012U),
	DAC_REG(MMIO_PERI, 0x160, 0x00000000U, 0x00000060U),
	DAC_REG(MMIO_PERI, 0x160, 0x00000000U, 0x0000c000U),
	DAC_REG(MMIO_PERI, 0x114, 0x00000009U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x160, 0x00000098U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x160, 0x00200000U, 0x00c00000U),
	DAC_REG(MMIO_PERI, 0x160, 0x00000004U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x114, 0x00000000U, 0x00000009U),
	DAC_DLY_MS(500),
	DAC_REG(MMIO_PERI, 0x160, 0x00000060U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x160, 0x0000c000U, 0x00000000U),
	DAC_REG(MMIO_PERI, 0x114, 0x00000000U, 0x00c00000U),
	DAC_REG(MMIO_PERI, 0x114, 0x00380000U, 0x00100000U),
	DAC_REG(MMIO_PERI, 0x110, 0x00007f7fU, 0x00000606U),
};

static inline void __iomem *ct1105_region_base(struct ct1105_aiao_chip *chip, u8 region)
{
	switch (region) {
	case MMIO_CRG:
		return chip->crg;
	case MMIO_PERI:
		return chip->peri;
	default:
		return chip->aiao;
	}
}

static inline void ct1105_rmw(void __iomem *base, u32 off, u32 clear_mask, u32 set_bits)
{
	u32 v = readl(base + off);

	writel((v & ~clear_mask) | set_bits, base + off);
}

static bool ct1105_hw_wanted(struct ct1105_aiao_chip *chip)
{
	if (hw_aiao_enable == 0)
		return false;
	if (hw_aiao_enable > 0)
		return true;
	return chip->is_ct1105_board;
}

static u32 ct1105_vol_percent_to_adac_att(int pct)
{
	if (pct <= 0)
		return 0x7fU;
	if (pct >= 100)
		return 0x06U;
	/* Map 1..99% smoothly between 0x46 (-64 dB) and 0x06 (0 dB) */
	return 0x06U + (u32)(((100 - pct) * 0x40) / 100);
}

static void ct1105_apply_adac_volume_locked(struct ct1105_aiao_chip *chip)
{
	u32 l_att, r_att, reg;
	int eff_l, eff_r;

	if (!chip->domain_ready || !chip->peri)
		return;

	if (!chip->master_switch) {
		l_att = 0x7fU;
		r_att = 0x7fU;
	} else {
		eff_l = (chip->master_vol[0] * chip->pcm_vol[0]) / 100;
		eff_r = (chip->master_vol[1] * chip->pcm_vol[1]) / 100;
		l_att = ct1105_vol_percent_to_adac_att(eff_l);
		r_att = ct1105_vol_percent_to_adac_att(eff_r);
	}

	reg = readl(chip->peri + 0x110);
	reg = (reg & ~0x00007f7fU) | ((l_att & 0x7fU) << 8) | (r_att & 0x7fU);
	writel(reg, chip->peri + 0x110);
}

/*
 * Ensure on-board Conexant CX20921 far-field voice DSP (I2C2 @ 0x41) is out of reset
 * on GPIO4_0 (0xf8b24000 bit 0). If GPIO4_0 is already high, leave it undisturbed so
 * we do not interrupt an already-booted DSP; only pulse reset if held low.
 */
static void ct1105_cx20921_ensure_awake(void)
{
	void __iomem *g4;
	u32 dir, val;

	g4 = ioremap(GPIO4_PHYS_BASE, GPIO4_PHYS_SIZE);
	if (!g4)
		return;

	val = readl(g4 + (0x01U << 2)) & 0x01U;
	dir = readl(g4 + PL061_GPIO_DIR);
	writel(dir | 0x01U, g4 + PL061_GPIO_DIR);
	if (!val) {
		writel(0x00U, g4 + (0x01U << 2));
		msleep(200);
		writel(0x01U, g4 + (0x01U << 2));
		msleep(1000);
		pr_info(DRV_NAME ": released CX20921 far-field mic DSP reset on GPIO4_0\n");
	} else {
		writel(0x01U, g4 + (0x01U << 2));
	}
	iounmap(g4);
}

static int ct1105_tx2_ensure_stopped(struct ct1105_aiao_chip *chip)
{
	u32 ctrl;
	int i;

	writel(0, chip->aiao + TX_INT_ENA);
	writel(0xffU, chip->aiao + TX_INT_CLR);

	ctrl = readl(chip->aiao + TX_DSP_CTRL);
	if (!(ctrl & TX_CTRL_ENABLE) && (ctrl & TX_CTRL_STOP_ACK))
		return 0;

	ct1105_rmw(chip->aiao, TX_DSP_CTRL, TX_CTRL_ENABLE, 0);
	ct1105_rmw(chip->aiao, TX_TRANS_SIZE, AIAO_LOW24, 1);
	ct1105_rmw(chip->aiao, TX_BUFF_RPTR, AIAO_LOW24, 0);

	for (i = 0; i < 200; ++i) {
		udelay(10);
		ctrl = readl(chip->aiao + TX_DSP_CTRL);
		if (!(ctrl & TX_CTRL_ENABLE) && (ctrl & TX_CTRL_STOP_ACK))
			return 0;
	}
	return -ETIMEDOUT;
}

static int ct1105_rx0_ensure_stopped(struct ct1105_aiao_chip *chip)
{
	u32 ctrl;
	int i;

	writel(0, chip->aiao + RX_INT_ENA);
	writel(0xffU, chip->aiao + RX_INT_CLR);

	ctrl = readl(chip->aiao + RX_DSP_CTRL);
	if (!(ctrl & RX_CTRL_ENABLE) && (ctrl & RX_CTRL_STOP_ACK))
		return 0;

	ct1105_rmw(chip->aiao, RX_DSP_CTRL, RX_CTRL_ENABLE, 0);
	ct1105_rmw(chip->aiao, RX_TRANS_SIZE, AIAO_LOW24, 1);
	ct1105_rmw(chip->aiao, RX_BUFF_WPTR, AIAO_LOW24, 0);
	ct1105_rmw(chip->aiao, RX_BUFF_RPTR, AIAO_LOW24, 0);

	for (i = 0; i < 200; ++i) {
		udelay(10);
		ctrl = readl(chip->aiao + RX_DSP_CTRL);
		if (!(ctrl & RX_CTRL_ENABLE))
			return 0;
	}
	return -ETIMEDOUT;
}

static void ct1105_rx0_clock_init_16k(struct ct1105_aiao_chip *chip)
{
	ct1105_rx0_ensure_stopped(chip);

	/*
	 * Stock HAL_AIAO_BoardI2SOpen / HAL_AIAO_P_SetBoardI2SClk for I2S0 + RX0:
	 * External I2S0 pads derive MCLK=4.096 MHz, BCLK=1.024 MHz (/4), WS=16 kHz (/64)
	 * from AIAO_TX_CRG0 (0x0140/0x0144), while RX0 (0x1000) shares AIAO_TX_CRG0 (sel=0x8)
	 * in duplicate-clock master mode without disturbing TX2 (sel=0xa in bits[11:8] of 0x002c).
	 */
	ct1105_rmw(chip->aiao, AIAO_I2S_TX0_CRG1, 0x00000100U, 0);
	ct1105_rmw(chip->aiao, AIAO_I2S_TX0_CRG0, 0x07ffffffU, AIAO_MCLK_DIV_16K);
	ct1105_rmw(chip->aiao, AIAO_I2S_TX0_CRG1, 0x00003fffU, 0x00000033U);
	ct1105_rmw(chip->aiao, AIAO_I2S_TX0_CRG1, 0x00002000U, 0x00002000U);
	udelay(2);
	ct1105_rmw(chip->aiao, AIAO_I2S_TX0_CRG1, 0x00002000U, 0x00000000U);
	ct1105_rmw(chip->aiao, AIAO_I2S_TX0_CRG1, 0x00000100U, 0x00000100U);

	ct1105_rmw(chip->aiao, AIAO_I2S_RX0_CRG1, 0x00000100U, 0);
	ct1105_rmw(chip->aiao, AIAO_I2S_RX0_CRG0, 0x07ffffffU, AIAO_MCLK_DIV_16K);
	ct1105_rmw(chip->aiao, AIAO_I2S_RX0_CRG1, 0x00003fffU, 0x00000033U);
	ct1105_rmw(chip->aiao, AIAO_I2S_RX0_CRG1, 0x00002000U, 0x00002000U);
	udelay(2);
	ct1105_rmw(chip->aiao, AIAO_I2S_RX0_CRG1, 0x00002000U, 0x00000000U);
	ct1105_rmw(chip->aiao, AIAO_I2S_RX0_CRG1, 0x00000100U, 0x00000100U);

	ct1105_rmw(chip->aiao, AIAO_SWITCH_TX_BCLK, 0x0000000fU, 0x00000008U);
	ct1105_rmw(chip->aiao, AIAO_SWITCH_RX_BCLK, 0x0000000fU, 0x00000008U);

	writel(RX0_IF_ATTRI_16K_I2S, chip->aiao + RX_IF_ATTRI);
	ct1105_rmw(chip->aiao, RX_DSP_CTRL,
		   RX_CTRL_MUTE_FADE_EN | RX_CTRL_PAUSE_EN | RX_CTRL_BYPASS | RX_CTRL_ENABLE, 0);
}

static int ct1105_poll_aiao_reset_ready(struct ct1105_aiao_chip *chip, u32 expected)
{
	int i;

	for (i = 0; i < 50; ++i) {
		if ((readl(chip->aiao + 0x30) & 1U) == expected)
			return 0;
		udelay(2);
	}
	return -ETIMEDOUT;
}

static int ct1105_aiao_domain_init_48k(struct ct1105_aiao_chip *chip)
{
	unsigned int i;
	u32 cap;
	int rc;

	if (chip->domain_ready)
		return 0;
	if (chip->domain_failed || !ct1105_hw_wanted(chip))
		return -ENODEV;

	if (!chip->peri) {
		chip->peri = devm_ioremap(&chip->pdev->dev, PERI_PHYS_BASE, PERI_PHYS_SIZE);
		chip->crg = devm_ioremap(&chip->pdev->dev, CRG_PHYS_BASE, CRG_PHYS_SIZE);
		chip->aiao = devm_ioremap(&chip->pdev->dev, AIAO_PHYS_BASE, AIAO_PHYS_SIZE);
		if (!chip->peri || !chip->crg || !chip->aiao) {
			pr_warn(DRV_NAME ": MMIO ioremap failed; using hrtimer virtual PCM\n");
			chip->domain_failed = true;
			return -ENOMEM;
		}
	}

	/* 1. AIAO CRG + global power/reset sequence (power_core.c) */
	ct1105_rmw(chip->crg, 0x118, 0x10U, 0x10U);
	rc = ct1105_poll_aiao_reset_ready(chip, 0);
	if (rc)
		goto fail;
	mb();
	ct1105_rmw(chip->crg, 0x118, 0x00300000U, 0);
	ct1105_rmw(chip->crg, 0x118, 0x1U, 0x1U);
	udelay(2);
	ct1105_rmw(chip->crg, 0x118, 0x10U, 0);
	rc = ct1105_poll_aiao_reset_ready(chip, 1U);
	if (rc)
		goto fail;
	mb();

	ct1105_rmw(chip->crg, 0x118, 0x00400000U, 0x00400000U);
	ct1105_rmw(chip->crg, 0x118, 0x00020000U, 0);
	ct1105_rmw(chip->crg, 0x118, 0x0001f000U, 0);
	ct1105_rmw(chip->crg, 0x118, 0x00020000U, 0x00020000U);

	cap = readl(chip->aiao + 0x0c);
	if (!cap) {
		rc = -ENODEV;
		goto fail;
	}
	ct1105_rmw(chip->aiao, 0x34, 0x7U, 0x2U);

	/* 2. Stop TX2 & program 48 kHz S16LE stereo I2S -> ADAC routing (clock_core.c) */
	rc = ct1105_tx2_ensure_stopped(chip);
	if (rc)
		goto fail;

	ct1105_rmw(chip->aiao, 0x0154, 0x00000100U, 0);
	for (i = 0; i < ARRAY_SIZE(aiao_clock_steps_48k); ++i) {
		const struct ct1105_reg_step *s = &aiao_clock_steps_48k[i];

		ct1105_rmw(ct1105_region_base(chip, s->region),
			   s->offset, s->clear_mask, s->set_bits);
	}
	/* CT stock TX-I2S default table at 0xa1150ea0: fade in/out 4/3,
	 * unity 0x79, DSP enabled. Keep the SoC TX muted until data is queued. */
	ct1105_rmw(chip->aiao, TX_DSP_CTRL,
		   TX_CTRL_MUTE_EN | TX_CTRL_MUTE_FADE_EN | TX_CTRL_VOLUME |
		   TX_CTRL_FADE_IN_RATE | TX_CTRL_FADE_OUT_RATE | TX_CTRL_BYPASS,
		   TX_CTRL_MUTE_EN | TX_CTRL_MUTE_FADE_EN |
		   FIELD_PREP(TX_CTRL_VOLUME, 0x79) |
		   FIELD_PREP(TX_CTRL_FADE_IN_RATE, 4) |
		   FIELD_PREP(TX_CTRL_FADE_OUT_RATE, 3));

	/* 3. Program AIAO I2S0 + RX0 16 kHz master clocks for CX20921 built-in far-field mic */
	ct1105_rx0_clock_init_16k(chip);
	ct1105_cx20921_ensure_awake();

	/* 4. TIANLAI internal ADAC DAC0 48 kHz 28-step anti-pop bring-up (dac_core.c) */
	for (i = 0; i < ARRAY_SIZE(adac_dac0_steps_48k); ++i) {
		const struct ct1105_reg_step *s = &adac_dac0_steps_48k[i];

		if (s->is_delay) {
			if (s->delay_ms_unit) {
				if (s->set_bits >= 20)
					msleep(s->set_bits);
				else
					usleep_range(s->set_bits * 1000U,
						     s->set_bits * 1000U + 500U);
			} else {
				udelay(s->set_bits);
			}
		} else {
			ct1105_rmw(ct1105_region_base(chip, s->region),
				   s->offset, s->clear_mask, s->set_bits);
		}
	}

	chip->domain_ready = true;
	ct1105_apply_adac_volume_locked(chip);
	pr_info(DRV_NAME ": AIAO TX2 48k + RX0 I2S0 16k (CX20921) + internal ADAC ready (cap=0x%08x)\n",
		cap);
	return 0;

fail:
	pr_warn(DRV_NAME ": AIAO hardware init failed (rc=%d); falling back to hrtimer virtual PCM\n",
		rc);
	chip->domain_failed = true;
	return rc;
}

/* The ALSA producer publishes appl_ptr after committing interleaved S16 frames.
 * Track the copied position in the same ALSA boundary domain: a full buffer
 * and an empty buffer may have the same byte offset in runtime->dma_area. */
static void ct1105_feed_hw_ring_locked(struct ct1105_aiao_chip *chip,
				       struct snd_pcm_runtime *runtime,
				       u32 rptr, u32 target_ahead, ktime_t now)
{
	snd_pcm_uframes_t appl, committed, fed = chip->alsa_feed_frame;
	u32 queued, bytes, src, left;
	u32 alsa_bytes = frames_to_bytes(runtime, runtime->buffer_size);
	bool audible = false;

	if (!chip->hw_ring_area || !runtime->dma_area || !alsa_bytes)
		return;
	appl = smp_load_acquire(&runtime->control->appl_ptr);
	if (fed >= runtime->boundary || appl >= runtime->boundary)
		return;
	committed = appl >= fed ? appl - fed : runtime->boundary - fed + appl;
	if (!committed || committed > runtime->buffer_size)
		return;

	queued = (chip->hw_wptr - rptr) & (HW_RING_BYTES - 1U);
	target_ahead = min_t(u32, target_ahead, HW_RING_BYTES - HW_RING_GUARD_BYTES);
	if (queued >= target_ahead)
		return;
	bytes = min_t(u32, frames_to_bytes(runtime, committed), target_ahead - queued);
	src = frames_to_bytes(runtime, fed % runtime->buffer_size);
	for (left = bytes; left; ) {
		u32 chunk = min3(left, HW_RING_BYTES - chip->hw_wptr, alsa_bytes - src);
		const u8 *src_p = runtime->dma_area + src;
		u8 *dst = chip->hw_ring_area + chip->hw_wptr;
		u32 qbs_frames = chunk / CT1105_FRAME_BYTES;

		if (!audible) {
			u32 off;

			for (off = 0; off + CT1105_FRAME_BYTES <= chunk;
			     off += CT1105_FRAME_BYTES) {
				const s16 *s = (const s16 *)(src_p + off);

				if (s[0] > 2 || s[0] < -2 || s[1] > 2 || s[1] < -2) {
					audible = true;
					break;
				}
			}
		}
		/* Bypass also goes through the mixer until its fade is done. */
		if (chip->qbs && qbs_frames > 0) {
			u32 qbs_bytes = qbs_frames * CT1105_FRAME_BYTES;
			const s16 *next = NULL;

			if (unlikely(qbs_frames == 1 &&
				     frames_to_bytes(runtime, committed) > bytes - left + qbs_bytes)) {
				u32 off = src + qbs_bytes;

				next = (const s16 *)(runtime->dma_area + (off == alsa_bytes ? 0 : off));
			}
			ct1105_qbs_process_frames(chip->qbs, (const s16 *)src_p,
						   (s16 *)dst, (int)qbs_frames, next);
			if (unlikely(chunk > qbs_bytes))
				memcpy(dst + qbs_bytes, src_p + qbs_bytes, chunk - qbs_bytes);
		} else {
			memcpy(dst, src_p, chunk);
		}
		chip->hw_wptr = (chip->hw_wptr + chunk) & (HW_RING_BYTES - 1U);
		src += chunk;
		if (src == alsa_bytes)
			src = 0;
		left -= chunk;
	}
	if (audible) {
		chip->last_audible_pcm_kt = now;
		chip->has_audible_pcm = true;
	}
	/* One complete stereo frame is the minimum publishable unit. */
	dma_wmb();
	ct1105_rmw(chip->aiao, TX_BUFF_WPTR, AIAO_LOW24, chip->hw_wptr);
	fed += bytes / CT1105_FRAME_BYTES;
	chip->alsa_feed_frame = fed >= runtime->boundary ? fed - runtime->boundary : fed;
}

static void ct1105_start_primed_tx_locked(struct ct1105_aiao_chip *chip, u32 rptr)
{
	if (!chip->hw_tx_started && chip->hw_wptr != rptr) {
		ct1105_rmw(chip->aiao, TX_DSP_CTRL,
			   TX_CTRL_MUTE_EN | TX_CTRL_ENABLE,
			   TX_CTRL_ENABLE | (chip->amp ? TX_CTRL_MUTE_EN : 0));
		chip->hw_tx_started = true;
	}
}

/*
 * Apply +18 dB (8x) digital pre-gain at 100% Capture Volume for CX20921 raw
 * far-field I2S0 output so Android AudioRecord / VoiceServiceTV receives strong
 * conversational speech levels without clipping.
 */
static inline s16 ct1105_scale_cap_sample(const struct ct1105_aiao_chip *chip, s32 sample)
{
	s32 scaled;

	if (!chip->capture_switch || chip->capture_vol <= 0)
		return 0;
	scaled = (sample * chip->capture_vol * 8) / 100;
	return (s16)clamp_val(scaled, -32768, 32767);
}

static inline void ct1105_write_cap_frame(struct ct1105_aiao_chip *chip,
					  struct snd_pcm_runtime *runtime,
					  s16 out_l, s16 out_r)
{
	u32 pos = chip->cap_alsa_write_frame_pos;
	s16 *dst;

	if (!runtime->dma_area || !runtime->buffer_size)
		return;

	if (chip->cap_channels == 1) {
		dst = (s16 *)runtime->dma_area + pos;
		*dst = out_l;
	} else {
		dst = (s16 *)runtime->dma_area + (pos * 2U);
		dst[0] = out_l;
		dst[1] = out_r;
	}
	chip->cap_alsa_write_frame_pos = (pos + 1U) % (u32)runtime->buffer_size;
}

static snd_pcm_uframes_t ct1105_drain_hw_rx_ring_locked(struct ct1105_aiao_chip *chip,
							struct snd_pcm_runtime *runtime,
							u32 wptr)
{
	snd_pcm_uframes_t produced = 0;
	u32 avail_bytes, frames, i;

	if (!chip->hw_rx_ring_area || !runtime->dma_area || !runtime->buffer_size)
		return 0;

	wptr &= ~3U;
	avail_bytes = (wptr - chip->hw_rx_rptr) & (HW_RING_BYTES - 1U);
	if (!avail_bytes)
		return 0;

	dma_rmb();
	frames = avail_bytes / CT1105_FRAME_BYTES;

	for (i = 0; i < frames; ++i) {
		const u8 *src = chip->hw_rx_ring_area + chip->hw_rx_rptr;
		s16 raw_l = (s16)((u16)src[0] | ((u16)src[1] << 8));
		s16 raw_r = (s16)((u16)src[2] | ((u16)src[3] << 8));
		u32 abs_l = (u32)(raw_l < 0 ? -(s32)raw_l : (s32)raw_l);
		u32 abs_r = (u32)(raw_r < 0 ? -(s32)raw_r : (s32)raw_r);
		s16 eff_l, eff_r;

		chip->hw_rx_rptr = (chip->hw_rx_rptr + CT1105_FRAME_BYTES) & (HW_RING_BYTES - 1U);

		/* Track active slot energy so mono capture selects CX20921 speech slot cleanly */
		chip->cap_l_peak = (chip->cap_l_peak - (chip->cap_l_peak >> 8)) + abs_l;
		chip->cap_r_peak = (chip->cap_r_peak - (chip->cap_r_peak >> 8)) + abs_r;

		if (!chip->rx_logged_once && (abs_l > 0 || abs_r > 0)) {
			chip->rx_logged_once = true;
			pr_info(DRV_NAME ": RX0 first live CX20921 waveform (wptr=0x%x ws_cnt=0x%x bclk_cnt=0x%x L=%d R=%d)\n",
				wptr,
				readl(chip->aiao + RX_WS_CNT),
				readl(chip->aiao + RX_BCLK_CNT),
				raw_l, raw_r);
		}

		/*
		 * Mirror the active CX20921 far-field speech slot across both L/R when the
		 * companion I2S slot is idle (on CT1105-SB ZSN2 firmware, R carries speech
		 * and L is 0), preventing 6 dB stereo-downmix loss or silent-channel selection.
		 */
		if (chip->cap_r_peak > chip->cap_l_peak * 2U) {
			eff_l = ct1105_scale_cap_sample(chip, raw_r);
			eff_r = eff_l;
		} else if (chip->cap_l_peak > chip->cap_r_peak * 2U) {
			eff_l = ct1105_scale_cap_sample(chip, raw_l);
			eff_r = eff_l;
		} else {
			eff_l = ct1105_scale_cap_sample(chip, raw_l);
			eff_r = (chip->cap_channels == 1) ? eff_l : ct1105_scale_cap_sample(chip, raw_r);
		}

		if (chip->cap_rate == CT1105_CAPTURE_HW_RATE) {
			ct1105_write_cap_frame(chip, runtime, eff_l, eff_r);
			produced++;
		} else {
			if (!chip->cap_has_sample) {
				chip->cap_prev_l = eff_l;
				chip->cap_prev_r = eff_r;
				chip->cap_curr_l = eff_l;
				chip->cap_curr_r = eff_r;
				chip->cap_has_sample = true;
			} else {
				chip->cap_prev_l = chip->cap_curr_l;
				chip->cap_prev_r = chip->cap_curr_r;
				chip->cap_curr_l = eff_l;
				chip->cap_curr_r = eff_r;
			}
			while (chip->cap_phase_q16 < 65536U) {
				s32 frac = (s32)chip->cap_phase_q16;
				s16 il = (s16)(chip->cap_prev_l +
					       (((s32)chip->cap_curr_l - (s32)chip->cap_prev_l) * frac >> 16));
				s16 ir = (s16)(chip->cap_prev_r +
					       (((s32)chip->cap_curr_r - (s32)chip->cap_prev_r) * frac >> 16));

				ct1105_write_cap_frame(chip, runtime, il, ir);
				produced++;
				chip->cap_phase_q16 += chip->cap_step_q16;
			}
			chip->cap_phase_q16 -= 65536U;
		}
	}

	/* Release 128-byte AXI cacheline-aligned blocks back to AIAO RX0 DMA engine */
	ct1105_rmw(chip->aiao, RX_BUFF_RPTR, AIAO_LOW24, chip->hw_rx_rptr & ~127U);
	return produced;
}

static void ct1105_adac_set_idle_mute(struct ct1105_aiao_chip *chip, bool mute)
{
	u32 reg;

	if (!chip->domain_ready || !chip->peri)
		return;
	mutex_lock(&chip->domain_lock);
	if (mute) {
		reg = readl(chip->peri + 0x110);
		writel(reg | 0x00007f7fU, chip->peri + 0x110);
	} else {
		ct1105_apply_adac_volume_locked(chip);
	}
	mutex_unlock(&chip->domain_lock);
}

static inline bool ct1105_pcm_is_audible(const struct ct1105_aiao_chip *chip, ktime_t now)
{
	return chip->has_audible_pcm &&
	       ktime_ms_delta(now, chip->last_audible_pcm_kt) <= 1200;
}

static void ct1105_amp_settle_ms(unsigned int ms)
{
	msleep(ms);
}

/* Stock CT1105 libampctl input 0 table (17 register/value pairs) and power 0
 * sequence. This is the analog input; the CS8422 receiver belongs to input 1. */
static const struct reg_sequence ct1105_amp_analog[] = {
	{0x0e, 0x0f}, {0x00, 0x28}, {0x00, 0x29}, {0x91, 0x86},
	{0xaa, 0x45}, {0xa1, 0xd0}, {0xa8, 0x60}, {0xa7, 0x88},
	{0xa9, 0x2d}, {0xa3, 0x02}, {0x14, 0x5c}, {0xa3, 0x06},
	{0xa2, 0x58}, {0x0a, 0x26}, {0x0b, 0x26}, {0x10, 0x10}, {0x11, 0x00},
};

static const struct reg_sequence ct1105_amp_off[] = {
	{0x0e, 0xaf}, {0x10, 0x00}, {0x00, 0x00}, {0xa8, 0x00},
};

static int ct1105_amp_check(struct ct1105_amp *amp, unsigned int reg, unsigned int expected)
{
	unsigned int value;
	int rc = regmap_read(amp->map, reg, &value);

	return rc ? rc : (value == expected ? 0 : -EIO);
}

static int ct1105_amp_analog_route(struct ct1105_amp *amp)
{
	int value, rc = gpiod_direction_output(amp->input_select, 0);

	if (rc)
		return rc;
	value = gpiod_get_value_cansleep(amp->input_select);
	return value < 0 ? value : (value ? -EIO : 0);
}

static int ct1105_amp_verified_off(struct ct1105_amp *amp)
{
	int rc = ct1105_amp_check(amp, 0x0e, 0xaf);

	return rc ? rc : ct1105_amp_check(amp, 0x10, 0);
}

static int ct1105_amp_soft_mute(struct ct1105_amp *amp)
{
	int rc = regmap_write(amp->map, 0x0e, 0x0f);

	if (!rc)
		rc = ct1105_amp_check(amp, 0x0e, 0x0f);
	if (!rc)
		rc = ct1105_amp_check(amp, 0x10, 0x10);
	if (!rc)
		rc = ct1105_amp_analog_route(amp);
	return rc;
}

static int ct1105_amp_power_down(struct ct1105_amp *amp)
{
	unsigned int i;
	int attempt, rc = -EIO;

	for (attempt = 0; attempt < 2; attempt++) {
		int first = regmap_write(amp->map, 0x0e, 0x0f);

		if (!first)
			first = ct1105_amp_check(amp, 0x0e, 0x0f);
		if (!first)
			first = ct1105_amp_analog_route(amp);
		/* Still attempt every off write after a mute, route, or bus failure. */
		for (i = 0; i < ARRAY_SIZE(ct1105_amp_off); i++) {
			rc = regmap_write(amp->map, ct1105_amp_off[i].reg, ct1105_amp_off[i].def);
			if (!first && rc)
				first = rc;
		}
		rc = ct1105_amp_verified_off(amp);
		if (!first && !rc)
			return 0;
		if (first)
			rc = first;
	}
	return rc;
}

static void ct1105_schedule_speaker_idle_off(struct ct1105_aiao_chip *chip)
{
	if (chip->amp && !chip->speaker_suspended)
		mod_delayed_work(system_wq, &chip->speaker_idle_work,
				 msecs_to_jiffies(CT1105_SPEAKER_IDLE_OFF_MS));
}

static void ct1105_cancel_speaker_idle_off(struct ct1105_aiao_chip *chip)
{
	chip->speaker_idle_off = false;
	if (chip->amp)
		cancel_delayed_work(&chip->speaker_idle_work);
}

/* Called under the TX spinlock. An in-flight I2C transaction may complete
 * after STOP. Keep the upstream TX muted until the same stream is confirmed. */
static void ct1105_speaker_stop_locked(struct ct1105_aiao_chip *chip)
{
	if (!chip->amp || chip->speaker_suspended)
		return;
	if (chip->hw_tx_active && chip->aiao)
		ct1105_rmw(chip->aiao, TX_DSP_CTRL, TX_CTRL_MUTE_EN, TX_CTRL_MUTE_EN);
	chip->speaker_epoch++;
	chip->speaker_wanted = false;
	schedule_work(&chip->speaker_work);
	ct1105_schedule_speaker_idle_off(chip);
}

static bool ct1105_speaker_output_enabled(struct ct1105_aiao_chip *chip)
{
	return READ_ONCE(chip->master_switch) &&
	       ((READ_ONCE(chip->master_vol[0]) && READ_ONCE(chip->pcm_vol[0])) ||
		(READ_ONCE(chip->master_vol[1]) && READ_ONCE(chip->pcm_vol[1])));
}

static bool ct1105_speaker_tx_ready(struct ct1105_aiao_chip *chip)
{
	const u32 mask = TX_CTRL_ENABLE | TX_CTRL_VOLUME | TX_CTRL_BYPASS | TX_CTRL_MUTE_FADE_EN |
			 TX_CTRL_FADE_IN_RATE | TX_CTRL_FADE_OUT_RATE;
	const u32 expected = TX_CTRL_ENABLE | TX_CTRL_MUTE_FADE_EN |
			     FIELD_PREP(TX_CTRL_VOLUME, 0x79) | FIELD_PREP(TX_CTRL_FADE_IN_RATE, 4) |
			     FIELD_PREP(TX_CTRL_FADE_OUT_RATE, 3);

	return chip->hw_tx_started && (readl(chip->aiao + TX_DSP_CTRL) & mask) == expected;
}

static bool ct1105_speaker_ready_locked(struct ct1105_aiao_chip *chip, u64 epoch)
{
	u32 rptr, consumed, published;

	if (!chip->speaker_wanted || chip->speaker_epoch != epoch || chip->speaker_suspended ||
	    !chip->running || !chip->hw_tx_active || !chip->aiao || !ct1105_speaker_tx_ready(chip) ||
	    !ct1105_speaker_output_enabled(chip) || ktime_ms_delta(ktime_get(), chip->speaker_progress) > 200)
		return false;

	/* A short stream can finish while the I2C setup sleeps. Only open the
	 * path while valid, committed PCM remains ahead of the hardware. */
	rptr = readl(chip->aiao + TX_BUFF_RPTR) & AIAO_LOW24;
	consumed = (rptr - chip->hw_last_rptr) & (HW_RING_BYTES - 1);
	published = (chip->hw_wptr - chip->hw_last_rptr) & (HW_RING_BYTES - 1);
	return rptr < HW_RING_BYTES && !(rptr & 3) && consumed < published;
}

static bool ct1105_speaker_ready(struct ct1105_aiao_chip *chip, u64 epoch)
{
	unsigned long flags;
	bool ready;

	spin_lock_irqsave(&chip->lock, flags);
	ready = ct1105_speaker_ready_locked(chip, epoch);
	spin_unlock_irqrestore(&chip->lock, flags);
	return ready;
}

/* Stock libampctl uses 24 - index / 2 dB for the two SMA1502 channels.
 * Keep its analog table intact by default. A limited cold start substitutes
 * 0 dB in place, before enabling the bridge. A warm transition may only
 * attenuate the known +5 dB setting, never raise an unknown lower gain. */
#define SMA1502_GAIN_LEFT	0x0a
#define SMA1502_GAIN_RIGHT	0x0b
#define SMA1502_GAIN_STOCK	0x26
#define SMA1502_GAIN_UNITY	0x30

static int ct1105_speaker_unmute(struct ct1105_aiao_chip *chip, u64 epoch, bool limited)
{
	struct ct1105_amp *amp = chip->amp;
	int rc;

	if (limited) {
		rc = ct1105_amp_check(amp, SMA1502_GAIN_LEFT, SMA1502_GAIN_UNITY);
		if (!rc)
			rc = ct1105_amp_check(amp, SMA1502_GAIN_RIGHT, SMA1502_GAIN_UNITY);
		if (rc)
			return rc;
	}
	if (!ct1105_speaker_ready(chip, epoch))
		return -ECANCELED;
	rc = regmap_write(amp->map, 0x0e, 0x30);
	return rc ? rc : ct1105_amp_check(amp, 0x0e, 0x30);
}

static int ct1105_speaker_warm_unmute(struct ct1105_aiao_chip *chip, u64 epoch, bool limited)
{
	struct ct1105_amp *amp = chip->amp;
	unsigned int reg, gain;
	int rc = ct1105_amp_check(amp, 0x0e, 0x0f);

	if (!rc)
		rc = ct1105_amp_check(amp, 0x10, 0x10);
	if (!rc)
		rc = ct1105_amp_analog_route(amp);
	if (rc)
		return rc;
	if (limited) {
		for (reg = SMA1502_GAIN_LEFT; reg <= SMA1502_GAIN_RIGHT; reg++) {
			rc = regmap_read(amp->map, reg, &gain);
			if (rc)
				return rc;
			if (gain == SMA1502_GAIN_UNITY)
				continue;
			if (gain != SMA1502_GAIN_STOCK)
				return -EIO;
			if (!ct1105_speaker_ready(chip, epoch))
				return -ECANCELED;
			rc = regmap_write(amp->map, reg, SMA1502_GAIN_UNITY);
			if (rc)
				return rc;
		}
	}
	return ct1105_speaker_unmute(chip, epoch, limited);
}

static int ct1105_speaker_power_up(struct ct1105_aiao_chip *chip, u64 epoch, bool limited)
{
	struct ct1105_amp *amp = chip->amp;
	unsigned int i;
	int rc;

	/* Silence and verify the external input before changing its source. */
	rc = regmap_write(amp->map, 0x0e, 0x0f);
	if (!rc)
		rc = ct1105_amp_check(amp, 0x0e, 0x0f);
	if (!rc)
		rc = ct1105_amp_analog_route(amp);
	for (i = 0; !rc && i < ARRAY_SIZE(ct1105_amp_analog); i++) {
		unsigned int reg = ct1105_amp_analog[i].reg;
		unsigned int value = ct1105_amp_analog[i].def;

		if (!ct1105_speaker_ready(chip, epoch))
			return -ECANCELED;
		if (limited && (reg == SMA1502_GAIN_LEFT || reg == SMA1502_GAIN_RIGHT)) {
			rc = ct1105_amp_check(amp, 0x0e, 0x0f);
			if (rc)
				return rc;
			value = SMA1502_GAIN_UNITY;
		}
		rc = regmap_write(amp->map, reg, value);
	}
	if (!rc)
		rc = ct1105_amp_check(amp, 0x0e, 0x0f);
	if (!rc)
		rc = ct1105_amp_check(amp, 0x10, 0x10);
	if (rc)
		return rc;
	/*
	 * Stock CT1105-SB (init.bigfish.rc + adacmon) powers up SMA1502 (0x00=0x29,
	 * 0x10=0x10) while soft-muted (0x0e=0x0f) so the Class-D H-bridge and input
	 * AC-coupling capacitors settle to VMID before 0x0e=0x30 is ever written.
	 */
	ct1105_amp_settle_ms(250);
	rc = ct1105_amp_check(amp, 0x0e, 0x0f);
	if (!rc)
		rc = ct1105_amp_check(amp, 0x10, 0x10);
	if (rc)
		return rc;
	chip->speaker_warm = true;
	return ct1105_speaker_unmute(chip, epoch, limited);
}

static void ct1105_speaker_work(struct work_struct *work)
{
	struct ct1105_aiao_chip *chip = container_of(work, struct ct1105_aiao_chip, speaker_work);
	unsigned long flags;
	bool suspended, idle_off, want_now, quiet_ok, limited;
	u64 epoch;
	int rc = 0;

	spin_lock_irqsave(&chip->lock, flags);
	epoch = chip->speaker_epoch;
	limited = chip->speaker_gain_limited;
	suspended = chip->speaker_suspended;
	want_now = chip->speaker_wanted;
	idle_off = chip->speaker_idle_off && !want_now;
	if (!suspended && !idle_off && chip->speaker_on_epoch == epoch &&
	    ct1105_speaker_ready_locked(chip, epoch)) {
		spin_unlock_irqrestore(&chip->lock, flags);
		return;
	}
	if (chip->hw_tx_active && chip->aiao)
		ct1105_rmw(chip->aiao, TX_DSP_CTRL, TX_CTRL_MUTE_EN, TX_CTRL_MUTE_EN);
	spin_unlock_irqrestore(&chip->lock, flags);

	/*
	 * Sub-second STOP / MUTE / re-arm transitions soft-mute (0x0e=0x0f) so rapid
	 * UI sounds unmute without cold settle pops. Once idle >= 1.2 s (idle_off) or
	 * on suspend/shutdown/fault, execute full ct1105_amp_off (0x10=0x00, 0x0e=0xaf)
	 * + internal ADAC mute (0x7f7f) so idle standby has zero Class-D white noise.
	 */
	if (suspended || idle_off || (!chip->speaker_off && !chip->speaker_warm)) {
		if (!chip->speaker_off) {
			rc = ct1105_amp_power_down(chip->amp);
			chip->speaker_off = !rc;
			chip->speaker_warm = false;
			chip->speaker_on_epoch = 0;
		}
		if (chip->speaker_off) {
			spin_lock_irqsave(&chip->lock, flags);
			chip->speaker_idle_off = false;
			spin_unlock_irqrestore(&chip->lock, flags);
			ct1105_adac_set_idle_mute(chip, true);
		}
	} else if (chip->speaker_warm && !(want_now && chip->speaker_on_epoch == 0)) {
		rc = ct1105_amp_soft_mute(chip->amp);
		chip->speaker_on_epoch = 0;
		if (rc) {
			chip->speaker_warm = false;
			chip->speaker_off = !ct1105_amp_power_down(chip->amp);
		}
	}
	if (rc)
		goto done;

	spin_lock_irqsave(&chip->lock, flags);
	suspended = chip->speaker_suspended;
	idle_off = chip->speaker_idle_off && !chip->speaker_wanted;
	if (suspended || idle_off || !ct1105_speaker_ready_locked(chip, epoch)) {
		if (!suspended && chip->speaker_epoch == epoch && chip->speaker_wanted)
			ct1105_speaker_stop_locked(chip);
		spin_unlock_irqrestore(&chip->lock, flags);
		if ((suspended || idle_off) && !chip->speaker_off) {
			rc = ct1105_amp_power_down(chip->amp);
			chip->speaker_off = !rc;
			chip->speaker_warm = false;
			if (chip->speaker_off) {
				spin_lock_irqsave(&chip->lock, flags);
				chip->speaker_idle_off = false;
				spin_unlock_irqrestore(&chip->lock, flags);
				ct1105_adac_set_idle_mute(chip, true);
			}
		}
		goto done;
	}
	spin_unlock_irqrestore(&chip->lock, flags);

	ct1105_adac_set_idle_mute(chip, false);
	if (chip->speaker_warm) {
		rc = ct1105_speaker_warm_unmute(chip, epoch, limited);
	} else {
		rc = ct1105_amp_verified_off(chip->amp);
		chip->speaker_off = false;
		if (!rc)
			rc = ct1105_speaker_power_up(chip, epoch, limited);
	}
	spin_lock_irqsave(&chip->lock, flags);
	if (!rc && ct1105_speaker_ready_locked(chip, epoch)) {
		ct1105_rmw(chip->aiao, TX_DSP_CTRL, TX_CTRL_MUTE_EN, 0);
		chip->speaker_on_epoch = epoch;
		spin_unlock_irqrestore(&chip->lock, flags);
		return;
	}
	suspended = chip->speaker_suspended;
	if (chip->speaker_epoch == epoch) {
		if (rc && rc != -ECANCELED)
			chip->speaker_blocked = true;
		ct1105_speaker_stop_locked(chip);
	}
	spin_unlock_irqrestore(&chip->lock, flags);

	if (!suspended && (!rc || rc == -ECANCELED) && chip->speaker_warm) {
		int mute_rc = ct1105_amp_soft_mute(chip->amp);

		if (mute_rc) {
			rc = rc ? rc : mute_rc;
			chip->speaker_warm = false;
			chip->speaker_off = !ct1105_amp_power_down(chip->amp);
		}
	} else {
		chip->speaker_warm = false;
		chip->speaker_off = !ct1105_amp_power_down(chip->amp);
	}
	chip->speaker_on_epoch = 0;
done:
	if (rc && rc != -ECANCELED) {
		spin_lock_irqsave(&chip->lock, flags);
		if (chip->speaker_epoch == epoch) {
			chip->speaker_blocked = true;
			chip->speaker_wanted = false;
		}
		spin_unlock_irqrestore(&chip->lock, flags);
	}
	quiet_ok = READ_ONCE(chip->speaker_suspended) ?
		   chip->speaker_off : (chip->speaker_off || chip->speaker_warm);
	if (!quiet_ok || (rc && rc != -ECANCELED))
		dev_err_ratelimited(&chip->pdev->dev,
				    "speaker transition failed: rc=%d off=%d warm=%d\n",
				    rc, chip->speaker_off, chip->speaker_warm);
}

static void ct1105_speaker_tick_locked(struct ct1105_aiao_chip *chip, bool progress, ktime_t now)
{
	bool audible, clock_ok;

	if (!chip->amp || chip->speaker_suspended || chip->speaker_blocked)
		return;
	clock_ok = ct1105_speaker_tx_ready(chip);
	audible = ct1105_speaker_output_enabled(chip);
	if (progress)
		chip->speaker_progress = now;
	if (clock_ok && audible && progress) {
		ct1105_cancel_speaker_idle_off(chip);
		if (!chip->speaker_wanted) {
			chip->speaker_wanted = true;
			schedule_work(&chip->speaker_work);
		}
	} else if (chip->speaker_wanted && (!clock_ok || !audible ||
		   ktime_ms_delta(now, chip->speaker_progress) > 200)) {
		ct1105_speaker_stop_locked(chip);
	}
}

static void ct1105_speaker_idle_work_fn(struct work_struct *work)
{
	struct ct1105_aiao_chip *chip =
		container_of(to_delayed_work(work), struct ct1105_aiao_chip, speaker_idle_work);
	unsigned long flags;
	bool do_off = false;

	spin_lock_irqsave(&chip->lock, flags);
	if (chip->amp && !chip->speaker_wanted && !chip->speaker_suspended) {
		chip->speaker_idle_off = true;
		do_off = true;
	}
	spin_unlock_irqrestore(&chip->lock, flags);
	if (do_off)
		schedule_work(&chip->speaker_work);
}

static enum hrtimer_restart ct1105_aiao_timer_fn(struct hrtimer *timer)
{
	struct ct1105_aiao_chip *chip = container_of(timer, struct ct1105_aiao_chip, timer);
	struct snd_pcm_substream *substream;
	struct snd_pcm_runtime *runtime;
	snd_pcm_uframes_t delta_frames = 0;
	bool elapsed = false, xrun = false;
	unsigned long flags;
	ktime_t now;

	spin_lock_irqsave(&chip->lock, flags);
	substream = chip->substream;
	if (!chip->running || !substream || !substream->runtime) {
		spin_unlock_irqrestore(&chip->lock, flags);
		return HRTIMER_NORESTART;
	}
	runtime = substream->runtime;
	now = ktime_get();

	if (chip->hw_tx_active && chip->aiao) {
		u32 rptr = readl(chip->aiao + TX_BUFF_RPTR) & AIAO_LOW24;

		u32 delta_bytes = (rptr - chip->hw_last_rptr) & (HW_RING_BYTES - 1U);
		u32 published = (chip->hw_wptr - chip->hw_last_rptr) & (HW_RING_BYTES - 1U);

		if (rptr >= HW_RING_BYTES || (rptr & 3U) || delta_bytes > published) {
			xrun = true;
			ct1105_speaker_stop_locked(chip);
		} else {
			chip->hw_last_rptr = rptr;
			delta_frames = delta_bytes / CT1105_FRAME_BYTES;
			ct1105_feed_hw_ring_locked(chip, runtime, rptr, HW_RING_TARGET_AHEAD, now);
			ct1105_start_primed_tx_locked(chip, rptr);
			ct1105_speaker_tick_locked(chip, delta_bytes != 0 && ct1105_pcm_is_audible(chip, now), now);
		}
	}

	/* Virtual playback does not supply speaker progress. */
	if (!chip->hw_tx_active) {
		s64 delta_ns = ktime_to_ns(ktime_sub(now, chip->last_tick_kt));

		if (delta_ns > 0) {
			u64 total_ns = chip->frac_ns + (u64)delta_ns * CT1105_RATE;

			delta_frames = (snd_pcm_uframes_t)(total_ns / NSEC_PER_SEC);
			chip->frac_ns = total_ns % NSEC_PER_SEC;
		}
	}
	chip->last_tick_kt = now;

	if (delta_frames > 0 && runtime->buffer_size > 0) {
		chip->alsa_hw_ptr = (chip->alsa_hw_ptr + delta_frames) % runtime->buffer_size;
		chip->period_accum += delta_frames;
		if (chip->period_accum >= runtime->period_size) {
			chip->period_accum %= runtime->period_size;
			elapsed = true;
		}
	}

	hrtimer_forward(timer, now, chip->period_ns);
	spin_unlock_irqrestore(&chip->lock, flags);

	if (xrun) {
		snd_pcm_stop_xrun(substream);
		return HRTIMER_NORESTART;
	}
	if (elapsed)
		snd_pcm_period_elapsed(substream);

	return HRTIMER_RESTART;
}

static enum hrtimer_restart ct1105_aiao_cap_timer_fn(struct hrtimer *timer)
{
	struct ct1105_aiao_chip *chip = container_of(timer, struct ct1105_aiao_chip, cap_timer);
	struct snd_pcm_substream *substream;
	struct snd_pcm_runtime *runtime;
	snd_pcm_uframes_t delta_frames = 0;
	bool elapsed = false;
	unsigned long flags;
	ktime_t now;

	spin_lock_irqsave(&chip->cap_lock, flags);
	substream = chip->cap_substream;
	if (!chip->cap_running || !substream || !substream->runtime) {
		spin_unlock_irqrestore(&chip->cap_lock, flags);
		return HRTIMER_NORESTART;
	}
	runtime = substream->runtime;
	now = ktime_get();

	if (chip->hw_rx_active && chip->aiao) {
		u32 wptr = readl(chip->aiao + RX_BUFF_WPTR) & AIAO_LOW24;

		if (wptr < HW_RING_BYTES) {
			delta_frames = ct1105_drain_hw_rx_ring_locked(chip, runtime, wptr);
			if (delta_frames > 0)
				chip->cap_last_hw_progress_kt = now;
		}
		/* Safety guard: if RX0 DMA ever stalls > 150 ms, avoid blocking AudioFlinger */
		if (delta_frames == 0 &&
		    ktime_ms_delta(now, chip->cap_last_hw_progress_kt) > 150) {
			s64 delta_ns = ktime_to_ns(ktime_sub(now, chip->cap_last_tick_kt));

			if (delta_ns > 0) {
				u64 total_ns = chip->cap_frac_ns + (u64)delta_ns * chip->cap_rate;
				u32 rem = 0;
				u32 zf = (u32)div_u64_rem(total_ns, NSEC_PER_SEC, &rem);
				u32 k;

				chip->cap_frac_ns = rem;
				for (k = 0; k < zf; ++k)
					ct1105_write_cap_frame(chip, runtime, 0, 0);
				delta_frames = zf;
			}
		}
	} else {
		s64 delta_ns = ktime_to_ns(ktime_sub(now, chip->cap_last_tick_kt));

		if (delta_ns > 0) {
			u64 total_ns = chip->cap_frac_ns + (u64)delta_ns * chip->cap_rate;
			u32 rem = 0;
			u32 zf = (u32)div_u64_rem(total_ns, NSEC_PER_SEC, &rem);
			u32 k;

			chip->cap_frac_ns = rem;
			for (k = 0; k < zf; ++k)
				ct1105_write_cap_frame(chip, runtime, 0, 0);
			delta_frames = zf;
		}
	}
	chip->cap_last_tick_kt = now;

	if (delta_frames > 0 && runtime->buffer_size > 0) {
		chip->cap_alsa_hw_ptr = (chip->cap_alsa_hw_ptr + delta_frames) % runtime->buffer_size;
		chip->cap_period_accum += delta_frames;
		if (chip->cap_period_accum >= runtime->period_size) {
			chip->cap_period_accum %= runtime->period_size;
			elapsed = true;
		}
	}

	hrtimer_forward(timer, now, chip->cap_period_ns);
	spin_unlock_irqrestore(&chip->cap_lock, flags);

	if (elapsed)
		snd_pcm_period_elapsed(substream);

	return HRTIMER_RESTART;
}

static int ct1105_pcm_open(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	struct snd_pcm_runtime *runtime = substream->runtime;
	unsigned long flags;
	int rc;

	runtime->hw = ct1105_pcm_hw;
	rc = snd_pcm_hw_constraint_integer(runtime, SNDRV_PCM_HW_PARAM_PERIODS);
	if (rc < 0)
		return rc;

	/* Lazily initialize on-SoC AIAO + ADAC + RX0 in process context if not yet ready */
	mutex_lock(&chip->domain_lock);
	if (ct1105_hw_wanted(chip) && !chip->domain_ready && !chip->domain_failed)
		ct1105_aiao_domain_init_48k(chip);
	mutex_unlock(&chip->domain_lock);

	spin_lock_irqsave(&chip->lock, flags);
	chip->substream = substream;
	chip->running = false;
	chip->alsa_hw_ptr = 0;
	chip->period_accum = 0;
	spin_unlock_irqrestore(&chip->lock, flags);
	return 0;
}

static int ct1105_pcm_close(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	unsigned long flags;

	hrtimer_cancel(&chip->timer);
	spin_lock_irqsave(&chip->lock, flags);
	chip->running = false;
	ct1105_speaker_stop_locked(chip);
	chip->hw_tx_active = false;
	chip->substream = NULL;
	spin_unlock_irqrestore(&chip->lock, flags);
	return 0;
}

static int ct1105_pcm_prepare(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	struct snd_pcm_runtime *runtime = substream->runtime;
	unsigned long flags;
	bool hw_ready = false;
	u64 p_ns;

	hrtimer_cancel(&chip->timer);

	p_ns = div_u64((u64)runtime->period_size * NSEC_PER_SEC, CT1105_RATE);
	if (p_ns < 1000000ULL)
		p_ns = 1000000ULL;
	/* Poll twice per ALSA period (capped >= 1 ms) for smooth TX2 ring refill & RPTR tracking */
	if (chip->domain_ready && p_ns >= 2000000ULL)
		p_ns /= 2ULL;

	spin_lock_irqsave(&chip->lock, flags);
	chip->running = false;
	chip->hw_tx_started = false;
	chip->hw_tx_active = false;
	ct1105_speaker_stop_locked(chip);
	spin_unlock_irqrestore(&chip->lock, flags);

	if (chip->domain_ready && chip->aiao && chip->hw_ring_area) {
		if (ct1105_tx2_ensure_stopped(chip) == 0) {
			memset(chip->hw_ring_area, 0, HW_RING_BYTES);
			dma_wmb();
			hw_ready = true;
		}
	}

	spin_lock_irqsave(&chip->lock, flags);
	chip->running = false;
	chip->alsa_hw_ptr = 0;
	chip->period_accum = 0;
	chip->alsa_feed_frame = 0;
	chip->has_audible_pcm = false;
	chip->hw_tx_started = false;
	chip->hw_wptr = 0;
	chip->hw_last_rptr = 0;
	chip->frac_ns = 0;
	chip->period_ns = ns_to_ktime(p_ns);
	if (chip->qbs)
		ct1105_qbs_clear_instance(chip->qbs, 0);

	if (hw_ready) {
		writel((u32)chip->hw_ring_phys, chip->aiao + TX_BUFF_SADDR);
		ct1105_rmw(chip->aiao, TX_BUFF_SIZE, AIAO_LOW24, HW_RING_BYTES);
		ct1105_rmw(chip->aiao, TX_BUFF_WPTR, AIAO_LOW24, 0);
		ct1105_rmw(chip->aiao, TX_BUFF_RPTR, AIAO_LOW24, 0);
		ct1105_rmw(chip->aiao, TX_BUFF_ALEMPTY_TH, AIAO_LOW24, HW_RING_PERIOD_BYTES);
		ct1105_rmw(chip->aiao, TX_TRANS_SIZE, AIAO_LOW24, HW_RING_PERIOD_BYTES);
		chip->hw_tx_active = true;
	} else {
		chip->hw_tx_active = false;
	}
	spin_unlock_irqrestore(&chip->lock, flags);
	return 0;
}

static int ct1105_pcm_trigger(struct snd_pcm_substream *substream, int cmd)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	struct snd_pcm_runtime *runtime = substream->runtime;
	unsigned long flags;
	int rc = 0;

	spin_lock_irqsave(&chip->lock, flags);
	switch (cmd) {
	case SNDRV_PCM_TRIGGER_START:
	case SNDRV_PCM_TRIGGER_PAUSE_RELEASE:
		if (!chip->running) {
			if (chip->speaker_suspended) {
				rc = -EBUSY;
				break;
			}
			chip->speaker_epoch++;
			chip->speaker_blocked = false;
			chip->last_tick_kt = ktime_get();
			if (chip->hw_tx_active && chip->aiao) {
				u32 rptr = readl(chip->aiao + TX_BUFF_RPTR) & AIAO_LOW24;

				if (rptr >= HW_RING_BYTES || (rptr & 3U)) {
					rc = -EPIPE;
					break;
				}
				if (cmd == SNDRV_PCM_TRIGGER_START) {
					chip->alsa_feed_frame = READ_ONCE(runtime->status->hw_ptr);
					chip->hw_last_rptr = rptr;
				}
				ct1105_feed_hw_ring_locked(chip, runtime, rptr,
							   HW_RING_PRIME_BYTES,
							   chip->last_tick_kt);
				ct1105_start_primed_tx_locked(chip, rptr);
			}
			chip->running = true;
			hrtimer_start(&chip->timer, chip->period_ns, HRTIMER_MODE_REL);
		}
		break;
	case SNDRV_PCM_TRIGGER_STOP:
	case SNDRV_PCM_TRIGGER_PAUSE_PUSH:
	case SNDRV_PCM_TRIGGER_SUSPEND:
		ct1105_speaker_stop_locked(chip);
		chip->running = false;
		chip->hw_tx_started = false;
		if (chip->hw_tx_active && chip->aiao)
			ct1105_rmw(chip->aiao, TX_DSP_CTRL,
				   TX_CTRL_MUTE_EN | TX_CTRL_ENABLE, TX_CTRL_MUTE_EN);
		hrtimer_try_to_cancel(&chip->timer);
		break;
	default:
		rc = -EINVAL;
		break;
	}
	spin_unlock_irqrestore(&chip->lock, flags);
	return rc;
}

static int ct1105_pcm_sync_stop(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);

	hrtimer_cancel(&chip->timer);
	return 0;
}

static snd_pcm_uframes_t ct1105_pcm_pointer(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	snd_pcm_uframes_t pos;
	unsigned long flags;

	spin_lock_irqsave(&chip->lock, flags);
	pos = chip->alsa_hw_ptr;
	spin_unlock_irqrestore(&chip->lock, flags);
	return pos;
}

static const struct snd_pcm_ops ct1105_pcm_ops = {
	.open = ct1105_pcm_open,
	.close = ct1105_pcm_close,
	.hw_params = NULL,
	.prepare = ct1105_pcm_prepare,
	.trigger = ct1105_pcm_trigger,
	.sync_stop = ct1105_pcm_sync_stop,
	.pointer = ct1105_pcm_pointer,
};

/* Capture PCM operations (AIAO RX0 / CX20921 built-in far-field microphone) */
static int ct1105_pcm_cap_open(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	struct snd_pcm_runtime *runtime = substream->runtime;
	unsigned long flags;
	int rc;

	runtime->hw = ct1105_pcm_capture_hw;
	rc = snd_pcm_hw_constraint_integer(runtime, SNDRV_PCM_HW_PARAM_PERIODS);
	if (rc < 0)
		return rc;

	mutex_lock(&chip->domain_lock);
	if (ct1105_hw_wanted(chip) && !chip->domain_ready && !chip->domain_failed)
		ct1105_aiao_domain_init_48k(chip);
	mutex_unlock(&chip->domain_lock);

	spin_lock_irqsave(&chip->cap_lock, flags);
	chip->cap_substream = substream;
	chip->cap_running = false;
	chip->cap_alsa_hw_ptr = 0;
	chip->cap_period_accum = 0;
	spin_unlock_irqrestore(&chip->cap_lock, flags);
	return 0;
}

static int ct1105_pcm_cap_close(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	unsigned long flags;

	hrtimer_cancel(&chip->cap_timer);
	spin_lock_irqsave(&chip->cap_lock, flags);
	chip->cap_running = false;
	if (chip->hw_rx_active && chip->aiao)
		ct1105_rmw(chip->aiao, RX_DSP_CTRL, RX_CTRL_ENABLE, 0);
	chip->hw_rx_active = false;
	chip->cap_substream = NULL;
	spin_unlock_irqrestore(&chip->cap_lock, flags);
	return 0;
}

static int ct1105_pcm_cap_prepare(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	struct snd_pcm_runtime *runtime = substream->runtime;
	unsigned long flags;
	u32 rate = runtime->rate ? runtime->rate : CT1105_CAPTURE_HW_RATE;
	u32 channels = runtime->channels ? runtime->channels : 1U;
	bool hw_ready = false;
	u64 p_ns;

	hrtimer_cancel(&chip->cap_timer);

	p_ns = div_u64((u64)runtime->period_size * NSEC_PER_SEC, rate);
	if (p_ns < 1000000ULL)
		p_ns = 1000000ULL;
	/*
	 * Poll RX0 every 2 ms matching HW_RX_TRANS_BYTES (128 B = 32 frames @ 16 kHz)
	 * so AudioFlinger 85 ms (1360-frame) reads complete on time with zero silence padding.
	 */
	if (chip->domain_ready && p_ns > 2000000ULL)
		p_ns = 2000000ULL;
	else if (p_ns >= 4000000ULL)
		p_ns /= 2ULL;

	spin_lock_irqsave(&chip->cap_lock, flags);
	chip->cap_running = false;
	chip->hw_rx_active = false;
	spin_unlock_irqrestore(&chip->cap_lock, flags);

	if (chip->domain_ready && chip->aiao && chip->hw_rx_ring_area) {
		ct1105_rx0_clock_init_16k(chip);
		memset(chip->hw_rx_ring_area, 0, HW_RING_BYTES);
		dma_wmb();
		hw_ready = true;
	}

	spin_lock_irqsave(&chip->cap_lock, flags);
	chip->cap_running = false;
	chip->cap_rate = rate;
	chip->cap_channels = channels;
	chip->cap_step_q16 = (u32)div_u64((u64)CT1105_CAPTURE_HW_RATE << 16, rate);
	chip->cap_phase_q16 = 0;
	chip->cap_has_sample = false;
	chip->cap_prev_l = 0;
	chip->cap_prev_r = 0;
	chip->cap_curr_l = 0;
	chip->cap_curr_r = 0;
	chip->cap_l_peak = 0;
	chip->cap_r_peak = 0;
	chip->cap_alsa_hw_ptr = 0;
	chip->cap_period_accum = 0;
	chip->cap_alsa_write_frame_pos = 0;
	chip->hw_rx_rptr = 0;
	chip->cap_frac_ns = 0;
	chip->cap_period_ns = ns_to_ktime(p_ns);

	if (hw_ready) {
		writel((u32)chip->hw_rx_ring_phys, chip->aiao + RX_BUFF_SADDR);
		ct1105_rmw(chip->aiao, RX_BUFF_SIZE, AIAO_LOW24, HW_RING_BYTES);
		ct1105_rmw(chip->aiao, RX_BUFF_WPTR, AIAO_LOW24, 0);
		ct1105_rmw(chip->aiao, RX_BUFF_RPTR, AIAO_LOW24, 0);
		ct1105_rmw(chip->aiao, RX_BUFF_ALFULL_TH, AIAO_LOW24, HW_RX_TRANS_BYTES);
		ct1105_rmw(chip->aiao, RX_TRANS_SIZE, AIAO_LOW24, HW_RX_TRANS_BYTES);
		chip->hw_rx_active = true;
	} else {
		chip->hw_rx_active = false;
	}
	spin_unlock_irqrestore(&chip->cap_lock, flags);
	return 0;
}

static int ct1105_pcm_cap_trigger(struct snd_pcm_substream *substream, int cmd)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	unsigned long flags;
	int rc = 0;

	spin_lock_irqsave(&chip->cap_lock, flags);
	switch (cmd) {
	case SNDRV_PCM_TRIGGER_START:
	case SNDRV_PCM_TRIGGER_PAUSE_RELEASE:
		if (!chip->cap_running) {
			chip->cap_last_tick_kt = ktime_get();
			chip->cap_last_hw_progress_kt = chip->cap_last_tick_kt;
			if (chip->hw_rx_active && chip->aiao) {
				chip->hw_rx_rptr = (readl(chip->aiao + RX_BUFF_WPTR) & AIAO_LOW24) & ~3U;
				ct1105_rmw(chip->aiao, RX_DSP_CTRL,
					   RX_CTRL_ENABLE, RX_CTRL_ENABLE);
			}
			chip->cap_running = true;
			hrtimer_start(&chip->cap_timer, chip->cap_period_ns, HRTIMER_MODE_REL);
		}
		break;
	case SNDRV_PCM_TRIGGER_STOP:
	case SNDRV_PCM_TRIGGER_PAUSE_PUSH:
	case SNDRV_PCM_TRIGGER_SUSPEND:
		chip->cap_running = false;
		if (chip->hw_rx_active && chip->aiao)
			ct1105_rmw(chip->aiao, RX_DSP_CTRL, RX_CTRL_ENABLE, 0);
		hrtimer_try_to_cancel(&chip->cap_timer);
		break;
	default:
		rc = -EINVAL;
		break;
	}
	spin_unlock_irqrestore(&chip->cap_lock, flags);
	return rc;
}

static int ct1105_pcm_cap_sync_stop(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);

	hrtimer_cancel(&chip->cap_timer);
	return 0;
}

static snd_pcm_uframes_t ct1105_pcm_cap_pointer(struct snd_pcm_substream *substream)
{
	struct ct1105_aiao_chip *chip = snd_pcm_substream_chip(substream);
	snd_pcm_uframes_t pos;
	unsigned long flags;

	spin_lock_irqsave(&chip->cap_lock, flags);
	pos = chip->cap_alsa_hw_ptr;
	spin_unlock_irqrestore(&chip->cap_lock, flags);
	return pos;
}

static const struct snd_pcm_ops ct1105_pcm_capture_ops = {
	.open = ct1105_pcm_cap_open,
	.close = ct1105_pcm_cap_close,
	.hw_params = NULL,
	.prepare = ct1105_pcm_cap_prepare,
	.trigger = ct1105_pcm_cap_trigger,
	.sync_stop = ct1105_pcm_cap_sync_stop,
	.pointer = ct1105_pcm_cap_pointer,
};

/* ALSA Mixer Controls expected by Android 16 aidl::android::hardware::audio::core::alsa::Mixer */
static int ct1105_sw_info(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_info *uinfo)
{
	uinfo->type = SNDRV_CTL_ELEM_TYPE_BOOLEAN;
	uinfo->count = 1;
	uinfo->value.integer.min = 0;
	uinfo->value.integer.max = 1;
	return 0;
}

static int ct1105_sw_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);

	mutex_lock(&chip->domain_lock);
	ucontrol->value.integer.value[0] = chip->master_switch;
	mutex_unlock(&chip->domain_lock);
	return 0;
}

static int ct1105_sw_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	int val = !!ucontrol->value.integer.value[0];
	int changed = 0;

	mutex_lock(&chip->domain_lock);
	if (chip->master_switch != val) {
		chip->master_switch = val;
		ct1105_apply_adac_volume_locked(chip);
		changed = 1;
	}
	mutex_unlock(&chip->domain_lock);
	return changed;
}

static int ct1105_cap_sw_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);

	mutex_lock(&chip->domain_lock);
	ucontrol->value.integer.value[0] = chip->capture_switch;
	mutex_unlock(&chip->domain_lock);
	return 0;
}

static int ct1105_cap_sw_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	int val = !!ucontrol->value.integer.value[0];
	int changed = 0;

	mutex_lock(&chip->domain_lock);
	if (chip->capture_switch != val) {
		chip->capture_switch = val;
		changed = 1;
	}
	mutex_unlock(&chip->domain_lock);
	return changed;
}

static int ct1105_cap_vol_info(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_info *uinfo)
{
	uinfo->type = SNDRV_CTL_ELEM_TYPE_INTEGER;
	uinfo->count = 1;
	uinfo->value.integer.min = 0;
	uinfo->value.integer.max = 100;
	return 0;
}

static int ct1105_cap_vol_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);

	mutex_lock(&chip->domain_lock);
	ucontrol->value.integer.value[0] = chip->capture_vol;
	mutex_unlock(&chip->domain_lock);
	return 0;
}

static int ct1105_cap_vol_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	int val = clamp_val(ucontrol->value.integer.value[0], 0, 100);
	int changed = 0;

	mutex_lock(&chip->domain_lock);
	if (chip->capture_vol != val) {
		chip->capture_vol = val;
		changed = 1;
	}
	mutex_unlock(&chip->domain_lock);
	return changed;
}

static int ct1105_vol_info(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_info *uinfo)
{
	uinfo->type = SNDRV_CTL_ELEM_TYPE_INTEGER;
	uinfo->count = 2;
	uinfo->value.integer.min = 0;
	uinfo->value.integer.max = 100;
	return 0;
}

static int ct1105_vol_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	int *arr = kcontrol->private_value ? chip->pcm_vol : chip->master_vol;

	mutex_lock(&chip->domain_lock);
	ucontrol->value.integer.value[0] = arr[0];
	ucontrol->value.integer.value[1] = arr[1];
	mutex_unlock(&chip->domain_lock);
	return 0;
}

static int ct1105_vol_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	int *arr = kcontrol->private_value ? chip->pcm_vol : chip->master_vol;
	int l = clamp_val(ucontrol->value.integer.value[0], 0, 100);
	int r = clamp_val(ucontrol->value.integer.value[1], 0, 100);
	int changed = 0;

	mutex_lock(&chip->domain_lock);
	if (arr[0] != l || arr[1] != r) {
		arr[0] = l;
		arr[1] = r;
		ct1105_apply_adac_volume_locked(chip);
		changed = 1;
	}
	mutex_unlock(&chip->domain_lock);
	return changed;
}

/* This control reports the requested ceiling, including while the amp is
 * off. Never power up a quiet speaker just to apply the policy. Once set,
 * the ceiling lasts for the lifetime of this card, including suspend. */
static int ct1105_gain_limit_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	unsigned long flags;

	spin_lock_irqsave(&chip->lock, flags);
	ucontrol->value.integer.value[0] = chip->speaker_gain_limited;
	spin_unlock_irqrestore(&chip->lock, flags);
	return 0;
}

static int ct1105_gain_limit_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	long requested = ucontrol->value.integer.value[0];
	unsigned long flags;
	bool wait = false;
	int rc = 0;

	if (requested != 0 && requested != 1)
		return -EINVAL;
	spin_lock_irqsave(&chip->lock, flags);
	if (!chip->amp) {
		rc = -ENODEV;
	} else if (!requested) {
		rc = chip->speaker_gain_limited ? -EPERM : 0;
	} else if (chip->speaker_suspended) {
		rc = -EBUSY;
	} else if (!chip->speaker_gain_limited) {
		chip->speaker_gain_limited = true;
		rc = 1;
		if (chip->speaker_wanted) {
			/* Invalidate any in-flight unmute before it can release TX.
			 * Only the worker touches the amp, always with TX muted. */
			if (chip->hw_tx_active && chip->aiao)
				ct1105_rmw(chip->aiao, TX_DSP_CTRL, TX_CTRL_MUTE_EN, TX_CTRL_MUTE_EN);
			chip->speaker_epoch++;
			schedule_work(&chip->speaker_work);
			wait = true;
		}
	}
	spin_unlock_irqrestore(&chip->lock, flags);

	if (wait) {
		flush_work(&chip->speaker_work);
		spin_lock_irqsave(&chip->lock, flags);
		/* A failed verification must not roll back to the higher gain. */
		if (chip->speaker_blocked)
			rc = -EIO;
		spin_unlock_irqrestore(&chip->lock, flags);
	}
	return rc;
}

static const struct snd_kcontrol_new ct1105_gain_limit_ctl = {
	.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
	.name = "Speaker 0dB Limit",
	.info = ct1105_sw_info,
	.get = ct1105_gain_limit_get,
	.put = ct1105_gain_limit_put,
};

/* ---------- QBS Multiband DSP Control (/dev/ct1105-qbs + ALSA + sysfs) ---------- */

static const char * const ct1105_qbs_mode_names[CT_QBS_MODE_COUNT] = {
	"Bypass",
	"Stock TV",
	"Stock GenieMusic",
	"Clear Voice",
	"Dynamic Bass",
	"Night DRC",
	"Custom",
};

static int ct1105_qbs_validate_state(const struct ct_qbs_state *req)
{
	const u32 allowed_flags = CT_QBS_FLAG_USER_MASK |
				  CT_QBS_FLAG_DSP_ACTIVE |
				  CT_QBS_FLAG_TX2_RUNNING;

	if (req->mode >= CT_QBS_MODE_COUNT)
		return -EINVAL;
	if (req->bass_db_x2 < CT_QBS_TRIM_MIN || req->bass_db_x2 > CT_QBS_TRIM_MAX ||
	    req->treble_db_x2 < CT_QBS_TRIM_MIN || req->treble_db_x2 > CT_QBS_TRIM_MAX ||
	    req->vocal_db_x2 < CT_QBS_TRIM_MIN || req->vocal_db_x2 > CT_QBS_TRIM_MAX)
		return -EINVAL;
	if (req->drc_strength > CT_QBS_DRC_MAX || req->qbs_volume > CT_QBS_VOL_MAX)
		return -EINVAL;
	if (req->flags & ~allowed_flags)
		return -EINVAL;
	return 0;
}

static void ct1105_qbs_read_locked(const struct ct1105_aiao_chip *chip,
				   struct ct_qbs_state *out)
{
	*out = chip->qbs->cfg;
	out->flags &= CT_QBS_FLAG_USER_MASK;
	if (out->mode != CT_QBS_MODE_BYPASS)
		out->flags |= CT_QBS_FLAG_DSP_ACTIVE;
	if (chip->running && chip->hw_tx_active)
		out->flags |= CT_QBS_FLAG_TX2_RUNNING;
	out->version = CT_QBS_STOCK_VERSION;
}

static DEFINE_MUTEX(ct1105_qbs_lock);
static struct ct1105_aiao_chip *ct1105_qbs_chip;

static long ct1105_qbs_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	void __user *uarg = (void __user *)arg;
	struct ct1105_aiao_chip *chip;
	struct ct_qbs_state req, out;
	unsigned long flags;
	int ret;

	BUILD_BUG_ON(sizeof(struct ct_qbs_state) != 32);

	if (cmd != CT_QBS_GET && cmd != CT_QBS_SET)
		return -ENOTTY;

	if (cmd == CT_QBS_SET) {
		if (copy_from_user(&req, uarg, sizeof(req)))
			return -EFAULT;
		ret = ct1105_qbs_validate_state(&req);
		if (ret)
			return ret;
	}

	mutex_lock(&ct1105_qbs_lock);
	chip = ct1105_qbs_chip;
	if (!chip || !chip->qbs) {
		mutex_unlock(&ct1105_qbs_lock);
		return -ENODEV;
	}
	spin_lock_irqsave(&chip->lock, flags);
	if (cmd == CT_QBS_SET)
		ct1105_qbs_apply_state(chip->qbs, &req);
	ct1105_qbs_read_locked(chip, &out);
	spin_unlock_irqrestore(&chip->lock, flags);
	mutex_unlock(&ct1105_qbs_lock);

	if (copy_to_user(uarg, &out, sizeof(out)))
		return -EFAULT;
	return 0;
}

static const struct file_operations ct1105_qbs_fops = {
	.owner		= THIS_MODULE,
	.unlocked_ioctl	= ct1105_qbs_ioctl,
	.compat_ioctl	= compat_ptr_ioctl,
};

static struct miscdevice ct1105_qbs_miscdev = {
	.minor	= MISC_DYNAMIC_MINOR,
	.name	= "ct1105-qbs",
	.mode	= 0600,
	.fops	= &ct1105_qbs_fops,
};

static ssize_t qbs_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct ct1105_aiao_chip *chip = dev_get_drvdata(dev);
	struct ct_qbs_state st;
	unsigned long flags;

	if (!chip || !chip->qbs)
		return -ENODEV;
	spin_lock_irqsave(&chip->lock, flags);
	ct1105_qbs_read_locked(chip, &st);
	spin_unlock_irqrestore(&chip->lock, flags);

	return sysfs_emit(buf,
			  "mode=%u (%s) bass_db_x2=%d treble_db_x2=%d vocal_db_x2=%d drc=%u vol=%u flags=0x%x version=0x%08x\n",
			  st.mode,
			  st.mode < CT_QBS_MODE_COUNT ? ct1105_qbs_mode_names[st.mode] : "?",
			  st.bass_db_x2, st.treble_db_x2, st.vocal_db_x2,
			  st.drc_strength, st.qbs_volume, st.flags, st.version);
}
static DEVICE_ATTR_RO(qbs);

static int ct1105_qbs_mode_info(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_info *uinfo)
{
	return snd_ctl_enum_info(uinfo, 1, ARRAY_SIZE(ct1105_qbs_mode_names),
				 ct1105_qbs_mode_names);
}

static int ct1105_qbs_mode_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	unsigned long flags;

	spin_lock_irqsave(&chip->lock, flags);
	ucontrol->value.enumerated.item[0] = chip->qbs ? chip->qbs->cfg.mode : 0;
	spin_unlock_irqrestore(&chip->lock, flags);
	return 0;
}

static int ct1105_qbs_mode_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	unsigned int item = ucontrol->value.enumerated.item[0];
	struct ct_qbs_state req;
	unsigned long flags;
	int changed = 0;

	if (item >= CT_QBS_MODE_COUNT)
		return -EINVAL;
	if (!chip->qbs)
		return -ENODEV;

	spin_lock_irqsave(&chip->lock, flags);
	if (chip->qbs->cfg.mode != item) {
		req = chip->qbs->cfg;
		req.mode = item;
		ct1105_qbs_apply_state(chip->qbs, &req);
		changed = 1;
	}
	spin_unlock_irqrestore(&chip->lock, flags);
	return changed;
}

static int ct1105_qbs_trim_info(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_info *uinfo)
{
	uinfo->type = SNDRV_CTL_ELEM_TYPE_INTEGER;
	uinfo->count = 1;
	uinfo->value.integer.min = CT_QBS_TRIM_MIN;
	uinfo->value.integer.max = CT_QBS_TRIM_MAX;
	return 0;
}

static int ct1105_qbs_trim_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	unsigned long which = kcontrol->private_value;
	unsigned long flags;
	s32 val = 0;

	spin_lock_irqsave(&chip->lock, flags);
	if (chip->qbs) {
		if (which == 0)
			val = chip->qbs->cfg.bass_db_x2;
		else if (which == 1)
			val = chip->qbs->cfg.treble_db_x2;
		else
			val = chip->qbs->cfg.vocal_db_x2;
	}
	spin_unlock_irqrestore(&chip->lock, flags);
	ucontrol->value.integer.value[0] = val;
	return 0;
}

static int ct1105_qbs_trim_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	unsigned long which = kcontrol->private_value;
	long val = ucontrol->value.integer.value[0];
	struct ct_qbs_state req;
	unsigned long flags;
	s32 *field;
	int changed = 0;

	if (val < CT_QBS_TRIM_MIN || val > CT_QBS_TRIM_MAX)
		return -EINVAL;
	if (!chip->qbs)
		return -ENODEV;

	spin_lock_irqsave(&chip->lock, flags);
	req = chip->qbs->cfg;
	field = (which == 0) ? &req.bass_db_x2 :
		(which == 1) ? &req.treble_db_x2 : &req.vocal_db_x2;
	if (*field != (s32)val || req.mode != CT_QBS_MODE_CUSTOM) {
		*field = (s32)val;
		req.mode = CT_QBS_MODE_CUSTOM;
		ct1105_qbs_apply_state(chip->qbs, &req);
		changed = 1;
	}
	spin_unlock_irqrestore(&chip->lock, flags);
	return changed;
}

static int ct1105_qbs_drc_info(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_info *uinfo)
{
	uinfo->type = SNDRV_CTL_ELEM_TYPE_INTEGER;
	uinfo->count = 1;
	uinfo->value.integer.min = 0;
	uinfo->value.integer.max = CT_QBS_DRC_MAX;
	return 0;
}

static int ct1105_qbs_drc_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	unsigned long flags;

	spin_lock_irqsave(&chip->lock, flags);
	ucontrol->value.integer.value[0] = chip->qbs ? chip->qbs->cfg.drc_strength : 50;
	spin_unlock_irqrestore(&chip->lock, flags);
	return 0;
}

static int ct1105_qbs_drc_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	long val = ucontrol->value.integer.value[0];
	struct ct_qbs_state req;
	unsigned long flags;
	int changed = 0;

	if (val < 0 || val > CT_QBS_DRC_MAX)
		return -EINVAL;
	if (!chip->qbs)
		return -ENODEV;

	spin_lock_irqsave(&chip->lock, flags);
	req = chip->qbs->cfg;
	if (req.drc_strength != (u32)val || req.mode != CT_QBS_MODE_CUSTOM) {
		req.drc_strength = (u32)val;
		req.mode = CT_QBS_MODE_CUSTOM;
		ct1105_qbs_apply_state(chip->qbs, &req);
		changed = 1;
	}
	spin_unlock_irqrestore(&chip->lock, flags);
	return changed;
}

static int ct1105_qbs_inv_get(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	unsigned long flags;
	int inv = 1;

	spin_lock_irqsave(&chip->lock, flags);
	if (chip->qbs)
		inv = !!(chip->qbs->cfg.flags & CT_QBS_FLAG_INVERT_R);
	spin_unlock_irqrestore(&chip->lock, flags);
	ucontrol->value.integer.value[0] = inv;
	return 0;
}

static int ct1105_qbs_inv_put(struct snd_kcontrol *kcontrol, struct snd_ctl_elem_value *ucontrol)
{
	struct ct1105_aiao_chip *chip = snd_kcontrol_chip(kcontrol);
	long val = ucontrol->value.integer.value[0];
	struct ct_qbs_state req;
	unsigned long flags;
	u32 want_bit;
	int changed = 0;

	if (val != 0 && val != 1)
		return -EINVAL;
	if (!chip->qbs)
		return -ENODEV;

	want_bit = val ? CT_QBS_FLAG_INVERT_R : 0U;
	spin_lock_irqsave(&chip->lock, flags);
	req = chip->qbs->cfg;
	if ((req.flags & CT_QBS_FLAG_INVERT_R) != want_bit) {
		req.flags = (req.flags & ~CT_QBS_FLAG_INVERT_R) | want_bit;
		ct1105_qbs_apply_state(chip->qbs, &req);
		changed = 1;
	}
	spin_unlock_irqrestore(&chip->lock, flags);
	return changed;
}

static const struct snd_kcontrol_new ct1105_qbs_mixer_ctls[] = {
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "QBS Mode",
		.info = ct1105_qbs_mode_info,
		.get = ct1105_qbs_mode_get,
		.put = ct1105_qbs_mode_put,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "QBS Bass Trim",
		.info = ct1105_qbs_trim_info,
		.get = ct1105_qbs_trim_get,
		.put = ct1105_qbs_trim_put,
		.private_value = 0,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "QBS Treble Trim",
		.info = ct1105_qbs_trim_info,
		.get = ct1105_qbs_trim_get,
		.put = ct1105_qbs_trim_put,
		.private_value = 1,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "QBS Vocal Trim",
		.info = ct1105_qbs_trim_info,
		.get = ct1105_qbs_trim_get,
		.put = ct1105_qbs_trim_put,
		.private_value = 2,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "QBS DRC Strength",
		.info = ct1105_qbs_drc_info,
		.get = ct1105_qbs_drc_get,
		.put = ct1105_qbs_drc_put,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "QBS Right Phase Invert",
		.info = ct1105_sw_info,
		.get = ct1105_qbs_inv_get,
		.put = ct1105_qbs_inv_put,
	},
};

static const struct snd_kcontrol_new ct1105_mixer_ctls[] = {
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "Master Playback Switch",
		.info = ct1105_sw_info,
		.get = ct1105_sw_get,
		.put = ct1105_sw_put,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "Master Playback Volume",
		.info = ct1105_vol_info,
		.get = ct1105_vol_get,
		.put = ct1105_vol_put,
		.private_value = 0,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "PCM Playback Volume",
		.info = ct1105_vol_info,
		.get = ct1105_vol_get,
		.put = ct1105_vol_put,
		.private_value = 1,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "Capture Switch",
		.info = ct1105_sw_info,
		.get = ct1105_cap_sw_get,
		.put = ct1105_cap_sw_put,
	},
	{
		.iface = SNDRV_CTL_ELEM_IFACE_MIXER,
		.name = "Capture Volume",
		.info = ct1105_cap_vol_info,
		.get = ct1105_cap_vol_get,
		.put = ct1105_cap_vol_put,
	},
};

static int ct1105_aiao_probe(struct platform_device *pdev)
{
	struct snd_card *card;
	struct ct1105_aiao_chip *chip;
	unsigned int i;
	int rc;

	rc = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(30));
	if (rc)
		rc = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(32));
	if (rc)
		return rc;

	/* Claim ALSA Card 0 so Android PrimaryMixer / StreamPrimary bind deterministically */
	rc = snd_card_new(&pdev->dev, 0, "CT1105AIAO", THIS_MODULE,
			  sizeof(*chip), &card);
	if (rc < 0)
		return rc;

	chip = card->private_data;
	chip->pdev = pdev;
	chip->card = card;
	chip->amp = dev_get_platdata(&pdev->dev);
	INIT_WORK(&chip->speaker_work, ct1105_speaker_work);
	INIT_DELAYED_WORK(&chip->speaker_idle_work, ct1105_speaker_idle_work_fn);
	if (chip->amp) {
		/* Preserve microphone capture if a warm restart left the speaker's
		 * power state unknown. Playback must verify OFF before arming. */
		chip->speaker_off = !ct1105_amp_verified_off(chip->amp) ||
				    !ct1105_amp_power_down(chip->amp);
		if (!chip->speaker_off)
			dev_err(&pdev->dev, "speaker power-off unconfirmed at probe\n");
	}
	mutex_init(&chip->domain_lock);
	spin_lock_init(&chip->lock);
	spin_lock_init(&chip->cap_lock);
	chip->is_ct1105_board = of_machine_is_compatible("kaonmedia,ct1105-sb");
	chip->master_switch = 1;
	chip->master_vol[0] = 85;
	chip->master_vol[1] = 85;
	chip->pcm_vol[0] = 100;
	chip->pcm_vol[1] = 100;
	chip->capture_switch = 1;
	chip->capture_vol = 100;

	chip->qbs = kvzalloc(sizeof(*chip->qbs), GFP_KERNEL);
	if (!chip->qbs) {
		rc = -ENOMEM;
		goto err_free_card;
	}
	ct1105_qbs_init(chip->qbs);
	if (qbs_default_mode >= 0 && qbs_default_mode < CT_QBS_MODE_COUNT &&
	    qbs_default_mode != CT_QBS_MODE_STOCK_TV) {
		struct ct_qbs_state init_qbs = chip->qbs->cfg;

		init_qbs.mode = (u32)qbs_default_mode;
		ct1105_qbs_apply_state(chip->qbs, &init_qbs);
	}

	hrtimer_init(&chip->timer, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
	chip->timer.function = ct1105_aiao_timer_fn;
	hrtimer_init(&chip->cap_timer, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
	chip->cap_timer.function = ct1105_aiao_cap_timer_fn;

	chip->hw_ring_area = dmam_alloc_coherent(&pdev->dev, HW_RING_BYTES,
						 &chip->hw_ring_phys, GFP_KERNEL);
	if (!chip->hw_ring_area || (chip->hw_ring_phys & 127ULL) ||
	    chip->hw_ring_phys + HW_RING_BYTES > 0x40000000ULL) {
		dev_warn(&pdev->dev,
			 "30-bit aligned TX2 ring unavailable (phys=%pad); using virtual pacing\n",
			 &chip->hw_ring_phys);
		chip->hw_ring_area = NULL;
	}

	chip->hw_rx_ring_area = dmam_alloc_coherent(&pdev->dev, HW_RING_BYTES,
						    &chip->hw_rx_ring_phys, GFP_KERNEL);
	if (!chip->hw_rx_ring_area || (chip->hw_rx_ring_phys & 127ULL) ||
	    chip->hw_rx_ring_phys + HW_RING_BYTES > 0x40000000ULL) {
		dev_warn(&pdev->dev,
			 "30-bit aligned RX0 ring unavailable (phys=%pad); using virtual capture fallback\n",
			 &chip->hw_rx_ring_phys);
		chip->hw_rx_ring_area = NULL;
	}

	strscpy(card->driver, "ct1105_aiao", sizeof(card->driver));
	strscpy(card->shortname, "CT1105-SB AIAO ADAC", sizeof(card->shortname));
	strscpy(card->longname,
		"Kaonmedia CT1105-SB Hi3798CV200 AIAO TX2 ADAC + RX0 CX20921 Mic",
		sizeof(card->longname));

	rc = snd_pcm_new(card, "CT1105 AIAO PCM", 0, 1, 1, &chip->pcm);
	if (rc < 0)
		goto err_free_card;

	chip->pcm->private_data = chip;
	strscpy(chip->pcm->name, "AIAO TX2 Playback / RX0 CX20921 Capture",
		sizeof(chip->pcm->name));
	snd_pcm_set_ops(chip->pcm, SNDRV_PCM_STREAM_PLAYBACK, &ct1105_pcm_ops);
	snd_pcm_set_ops(chip->pcm, SNDRV_PCM_STREAM_CAPTURE, &ct1105_pcm_capture_ops);
	snd_pcm_set_managed_buffer_all(chip->pcm, SNDRV_DMA_TYPE_DEV, &pdev->dev,
				       64 * 1024, 128 * 1024);

	for (i = 0; i < ARRAY_SIZE(ct1105_mixer_ctls); ++i) {
		rc = snd_ctl_add(card, snd_ctl_new1(&ct1105_mixer_ctls[i], chip));
		if (rc < 0)
			goto err_free_card;
	}
	if (chip->amp) {
		rc = snd_ctl_add(card, snd_ctl_new1(&ct1105_gain_limit_ctl, chip));
		if (rc < 0)
			goto err_free_card;
	}
	for (i = 0; i < ARRAY_SIZE(ct1105_qbs_mixer_ctls); ++i) {
		rc = snd_ctl_add(card, snd_ctl_new1(&ct1105_qbs_mixer_ctls[i], chip));
		if (rc < 0)
			goto err_free_card;
	}

	/* Bring up AIAO + I2S0 4.096 MHz MCLK at probe so CX20921 DSP has valid clocks from boot */
	mutex_lock(&chip->domain_lock);
	if (ct1105_hw_wanted(chip))
		ct1105_aiao_domain_init_48k(chip);
	mutex_unlock(&chip->domain_lock);

	if (chip->domain_ready)
		ct1105_adac_set_idle_mute(chip, true);
	rc = snd_card_register(card);
	if (rc < 0)
		goto err_free_card;

	platform_set_drvdata(pdev, chip);
	mutex_lock(&ct1105_qbs_lock);
	ct1105_qbs_chip = chip;
	if (misc_register(&ct1105_qbs_miscdev) == 0)
		chip->qbs_misc_registered = true;
	else
		dev_warn(&pdev->dev, "failed to register /dev/ct1105-qbs\n");
	mutex_unlock(&ct1105_qbs_lock);

	if (device_create_file(&pdev->dev, &dev_attr_qbs) == 0)
		chip->qbs_sysfs_registered = true;

	dev_info(&pdev->dev,
		 "registered ALSA card 0 (%s, hw_aiao=%d, qbs_mode=%u, tx_phys=%pad, rx_phys=%pad)\n",
		 card->shortname, ct1105_hw_wanted(chip), chip->qbs->cfg.mode,
		 &chip->hw_ring_phys, &chip->hw_rx_ring_phys);
	return 0;

err_free_card:
	kvfree(chip->qbs);
	snd_card_free(card);
	return rc;
}

static void ct1105_speaker_quiesce(struct ct1105_aiao_chip *chip)
{
	unsigned long flags;

	if (!chip || !chip->amp)
		return;
	cancel_delayed_work_sync(&chip->speaker_idle_work);
	spin_lock_irqsave(&chip->lock, flags);
	if (!chip->speaker_suspended)
		ct1105_speaker_stop_locked(chip);
	chip->speaker_suspended = true;
	schedule_work(&chip->speaker_work);
	spin_unlock_irqrestore(&chip->lock, flags);
	cancel_delayed_work_sync(&chip->speaker_idle_work);
	flush_work(&chip->speaker_work);
}

static int ct1105_audio_suspend(struct device *dev)
{
	struct ct1105_aiao_chip *chip = dev_get_drvdata(dev);

	if (!chip || !chip->amp)
		return 0;
	ct1105_speaker_quiesce(chip);
	snd_pcm_suspend_all(chip->pcm);
	if (!chip->speaker_off) {
		unsigned long flags;

		/* PM does not resume the device whose suspend callback failed. */
		spin_lock_irqsave(&chip->lock, flags);
		chip->speaker_suspended = false;
		spin_unlock_irqrestore(&chip->lock, flags);
		return -EIO;
	}
	return 0;
}

static int ct1105_audio_resume(struct device *dev)
{
	struct ct1105_aiao_chip *chip = dev_get_drvdata(dev);
	unsigned long flags;

	if (chip && chip->amp) {
		spin_lock_irqsave(&chip->lock, flags);
		chip->speaker_suspended = false;
		spin_unlock_irqrestore(&chip->lock, flags);
	}
	return 0;
}

static DEFINE_SIMPLE_DEV_PM_OPS(ct1105_audio_pm, ct1105_audio_suspend, ct1105_audio_resume);

static void ct1105_audio_shutdown(struct platform_device *pdev)
{
	ct1105_speaker_quiesce(platform_get_drvdata(pdev));
}

static void ct1105_aiao_remove(struct platform_device *pdev)
{
	struct ct1105_aiao_chip *chip = platform_get_drvdata(pdev);
	struct ct1105_qbs_ctx *qbs;

	if (!chip)
		return;
	if (chip->qbs_sysfs_registered) {
		device_remove_file(&pdev->dev, &dev_attr_qbs);
		chip->qbs_sysfs_registered = false;
	}
	mutex_lock(&ct1105_qbs_lock);
	if (chip->qbs_misc_registered) {
		misc_deregister(&ct1105_qbs_miscdev);
		chip->qbs_misc_registered = false;
	}
	if (ct1105_qbs_chip == chip)
		ct1105_qbs_chip = NULL;
	mutex_unlock(&ct1105_qbs_lock);

	ct1105_speaker_quiesce(chip);
	snd_card_disconnect_sync(chip->card);
	hrtimer_cancel(&chip->timer);
	hrtimer_cancel(&chip->cap_timer);
	if (chip->domain_ready && chip->aiao) {
		ct1105_tx2_ensure_stopped(chip);
		ct1105_rx0_ensure_stopped(chip);
	}
	if (chip->amp) {
		cancel_delayed_work_sync(&chip->speaker_idle_work);
		flush_work(&chip->speaker_work);
	}
	qbs = chip->qbs;
	chip->qbs = NULL;
	platform_set_drvdata(pdev, NULL);
	snd_card_free(chip->card);
	kvfree(qbs);
}

static struct platform_driver ct1105_aiao_driver = {
	.probe = ct1105_aiao_probe,
	.remove = ct1105_aiao_remove,
	.shutdown = ct1105_audio_shutdown,
	.driver = {
		.name = DRV_NAME,
		.pm = pm_sleep_ptr(&ct1105_audio_pm),
	},
};

#define CT1105_AMP_COMPAT "kaonmedia,ct1105-sb-analog-speaker"
static const struct of_device_id ct1105_speaker_ids[] = {
	{ .compatible = CT1105_AMP_COMPAT },
	{}
};
MODULE_DEVICE_TABLE(of, ct1105_speaker_ids);

static void ct1105_unregister_card(void *data)
{
	platform_device_unregister(data);
}

static int ct1105_speaker_probe(struct i2c_client *client)
{
	static const struct regmap_config config = {
		.reg_bits = 8, .val_bits = 8, .max_register = 0xff,
	};
	struct ct1105_amp amp;
	struct platform_device *child;
	struct platform_device_info info = {
		.parent = &client->dev, .name = DRV_NAME, .id = PLATFORM_DEVID_NONE,
		.dma_mask = DMA_BIT_MASK(30), .data = &amp, .size_data = sizeof(amp),
	};

	if (!of_machine_is_compatible("kaonmedia,ct1105-sb") || client->addr != 0x3e)
		return -ENODEV;
	amp.map = devm_regmap_init_i2c(client, &config);
	if (IS_ERR(amp.map))
		return PTR_ERR(amp.map);
	/* Acquiring the board input-select line as-is causes no route or power change. */
	amp.input_select = devm_gpiod_get(&client->dev, "digital-input-select", GPIOD_ASIS);
	if (IS_ERR(amp.input_select))
		return dev_err_probe(&client->dev, PTR_ERR(amp.input_select), "speaker input select\n");
	child = platform_device_register_full(&info);
	if (IS_ERR(child))
		return PTR_ERR(child);
	/* Unregister (and drain) the PCM before releasing regmap or the GPIO. */
	return devm_add_action_or_reset(&client->dev, ct1105_unregister_card, child);
}

static struct i2c_driver ct1105_speaker_driver = {
	.driver = { .name = "ct1105-analog-speaker", .of_match_table = ct1105_speaker_ids },
	.probe = ct1105_speaker_probe,
};

static struct platform_device *ct1105_aiao_pdev;

static int __init ct1105_aiao_init(void)
{
	struct device_node *node;
	int rc;

	rc = platform_driver_register(&ct1105_aiao_driver);
	if (rc)
		return rc;

	node = of_find_compatible_node(NULL, NULL, CT1105_AMP_COMPAT);
	if (node && of_machine_is_compatible("kaonmedia,ct1105-sb") && of_device_is_available(node)) {
		of_node_put(node);
		rc = i2c_add_driver(&ct1105_speaker_driver);
		if (rc)
			platform_driver_unregister(&ct1105_aiao_driver);
		return rc;
	}
	of_node_put(node);
	ct1105_aiao_pdev = platform_device_register_simple(DRV_NAME, -1, NULL, 0);
	if (IS_ERR(ct1105_aiao_pdev)) {
		rc = PTR_ERR(ct1105_aiao_pdev);
		platform_driver_unregister(&ct1105_aiao_driver);
		return rc;
	}
	return 0;
}
device_initcall(ct1105_aiao_init);

MODULE_DESCRIPTION("Kaonmedia CT1105-SB Hi3798CV200 AIAO TX2 / ADAC + RX0 CX20921 ALSA Driver");
MODULE_LICENSE("GPL");
