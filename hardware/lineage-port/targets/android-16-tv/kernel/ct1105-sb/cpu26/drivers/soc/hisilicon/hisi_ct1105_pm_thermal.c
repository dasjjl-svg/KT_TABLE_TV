// SPDX-License-Identifier: GPL-2.0
/*
 * HiSilicon Hi3798CV200 (Kaonmedia CT1105-SB) PMC Thermal Sensor, Mali-T720 GPU
 * CRG Clock, and Safe Glitchless CPUFreq Driver.
 *
 * Reverse-engineered 1:1 from CT1105-SB stock kernel (mmcblk0p18.analysis.elf)
 * and stock DTB (mmcblk0p18-007fb738.dtb):
 *   - mpu_get_temperature @ 0xa06df9c0:
 *       PERI_PMC10 (0xf8a23028) = 0x72 (8-sample continuous tsensor capture)
 *       PERI_PMC12..15 (0xf8a23030..0x3c): 8 x 10-bit ADC samples
 *       temp_mc = ((avg - 125) * 165000) / 806 - 40000 +/- (SC_GEN27 trim * 1000)
 *       SC_GEN27 (0xf80000ec): bit 22 sign (0=add, 1=sub), bits [21:18] offset (0..15 C)
 *       Returns -EIO if all ADC samples read 0 or rail-saturated 0x3ff so sensor
 *       initialization or hardware faults are never masked as normal temperatures.
 *   - hiclk_enable_gpu @ 0xa053a740 / hiclk_set_rate_gpu @ 0xa053a5f8 (table @ 0xa0c2eba0):
 *       PERI_CRG53 (0xf8a220d4): bit 0 GPU clock gate enable, bit 4 GPU soft reset
 *       PERI_CRG73 (0xf8a22124): bits [2:0] glitchless GPU clock mux:
 *         7 = 200 MHz, 4 = 300 MHz, 1 = 400 MHz, 6 = 500 MHz (all 880 mV nominal vdd-gpu),
 *         3 = 600 MHz, 5 = 675 MHz
 *       bits [10:9] (0x200 -> 0x600) glitchless mux trigger, status in PERI_CRG85
 *       (0xf8a22154) bits [7:5].
 *   - mpu_clk_init @ 0xa06e1c34 & mpu_init_clocks @ 0xa06e1f48:
 *       PERI_CRG18 (0xf8a22048): bits [2:0] glitchless CPU clock source mux:
 *         6 = 400 MHz, 7 = 600 MHz, 2 = 800 MHz, 5 = 1200 MHz, 3 = 1350 MHz, 0 = APLL (boot rate)
 *       Preserve the existing bit 9 sequence. Confirm the switch via
 *       PERI_CRG85 (0xf8a22154) bits [3:1] and mpu_clk_sw_ok [0].
 *       Leaves PERI_PMC6 (0xf8a23018) vdd-cpu and PERI_PMC8 (0xf8a23020) vdd-gpu
 *       untouched at Fastboot nominal voltage.
 */

#include <linux/clk-provider.h>
#include <linux/clk.h>
#include <linux/cpufreq.h>
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/spinlock.h>
#include <linux/thermal.h>

#define HI3798CV200_SYSCTRL_PHYS	0xf8000000UL
#define HI3798CV200_SYSCTRL_SIZE	0x100UL
#define SC_GEN27_OFFSET			0x0ecU

#define HI3798CV200_CRG_PHYS		0xf8a22000UL
#define HI3798CV200_CRG_SIZE		0x300UL
#define PERI_CRG_APLL0			0x000U
#define PERI_CRG_APLL1			0x004U
#define PERI_CRG18_CPU_LP		0x048U
#define CPU_CLK_SEL_MASK		0x7U
#define CPU_CLK_LEGACY_BIT9		BIT(9)
#define PERI_CRG85_CPU_STAT		0x154U
#define CPU_STAT_SEL_SHIFT		1
#define CPU_STAT_SW_OK			BIT(0)
#define CPU_CLK_ANY_MUX			U32_MAX
#define CPU_CLK_POLL_SAMPLES		50
#define PERI_CRG_APLL_TUNE_STAT		0x294U
#define APLL_TUNE_BUSY			BIT(13)
#define APLL_FBDIV_MASK			0xfffU

#define PERI_CRG53_GPU_CTRL		0x0d4U
#define GPU_CLK_ENABLE_BIT		BIT(0)
#define GPU_SRST_REQ_BIT		BIT(4)

#define PERI_CRG73_GPU_LP		0x124U
#define GPU_CLK_SEL_MASK		0x7U
#define GPU_CLK_SW_BEGIN_CFG		BIT(9)
#define GPU_CLK_SW_LOAD_CFG		BIT(10)
#define PERI_CRG85_GPU_STAT		0x154U
#define GPU_STAT_SEL_SHIFT		5
#define GPU_STAT_SEL_MASK		0x7U

#define HI3798CV200_PMC_PHYS		0xf8a23000UL
#define HI3798CV200_PMC_SIZE		0x100UL
#define PERI_PMC10_TSENSOR_CTRL		0x028U
#define PERI_PMC12_TSENSOR_OUT0		0x030U
#define TSENSOR_CTRL_ENABLE_VAL		0x72U
#define TSENSOR_ADC_MAX_RAW		0x3ffU

#ifdef CT1105_CPU_PMC_HW
#include "ct1105_cpu_sensor_hw.h"
#else
struct ct1105_tsensor_priv {
	struct device *dev;
	void __iomem *pmc_base;
	void __iomem *sysctrl_base;
};

static u32 ct1105_tsensor_read_sum(void __iomem *pmc_base)
{
	u32 sum = 0;
	int i;

	for (i = 0; i < 4; i++) {
		u32 word = readl_relaxed(pmc_base + PERI_PMC12_TSENSOR_OUT0 + i * 4);

		sum += (word & TSENSOR_ADC_MAX_RAW);
		sum += ((word >> 16) & TSENSOR_ADC_MAX_RAW);
	}
	return sum;
}

static int ct1105_tsensor_get_temp(struct thermal_zone_device *tz, int *temp_mc)
{
	struct ct1105_tsensor_priv *priv = thermal_zone_device_priv(tz);
	u32 sum, avg, trim_reg, trim_deg;
	s64 val_mc;

	if (!priv || !priv->pmc_base || !temp_mc)
		return -EINVAL;

	/* Ensure 8-sample continuous capture is armed (matches mpu_get_temperature) */
	if ((readl_relaxed(priv->pmc_base + PERI_PMC10_TSENSOR_CTRL) & 0xffU) !=
	    TSENSOR_CTRL_ENABLE_VAL) {
		writel_relaxed(TSENSOR_CTRL_ENABLE_VAL,
			       priv->pmc_base + PERI_PMC10_TSENSOR_CTRL);
		usleep_range(2000, 3000);
	} else {
		writel_relaxed(TSENSOR_CTRL_ENABLE_VAL,
			       priv->pmc_base + PERI_PMC10_TSENSOR_CTRL);
	}

	sum = ct1105_tsensor_read_sum(priv->pmc_base);
	if (sum == 0) {
		/* Allow one conversion window if tsensor was just re-armed */
		usleep_range(2000, 3000);
		sum = ct1105_tsensor_read_sum(priv->pmc_base);
	}

	avg = sum >> 3;
	if (avg == 0 || avg >= TSENSOR_ADC_MAX_RAW) {
		if (priv->dev)
			dev_warn_ratelimited(priv->dev,
					     "PMC tsensor invalid ADC avg=%u (ctrl=0x%08x)\n",
					     avg,
					     readl_relaxed(priv->pmc_base + PERI_PMC10_TSENSOR_CTRL));
		return -EIO;
	}

	val_mc = div_s64(((s64)avg - 125LL) * 165000LL, 806) - 40000LL;

	if (priv->sysctrl_base) {
		trim_reg = readl_relaxed(priv->sysctrl_base + SC_GEN27_OFFSET);
		trim_deg = (trim_reg >> 18) & 0xfU;
		if (trim_reg & BIT(22))
			val_mc -= (s64)trim_deg * 1000LL;
		else
			val_mc += (s64)trim_deg * 1000LL;
	}

	*temp_mc = clamp_t(int, (int)val_mc, -40000, 150000);
	return 0;
}

static const struct thermal_zone_device_ops ct1105_tsensor_ops = {
	.get_temp = ct1105_tsensor_get_temp,
};

static int ct1105_tsensor_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct ct1105_tsensor_priv *priv;
	struct thermal_zone_device *tzd;
	int temp_mc = 0;
	int err, retry;

	priv = devm_kzalloc(dev, sizeof(*priv), GFP_KERNEL);
	if (!priv)
		return -ENOMEM;

	priv->dev = dev;
	priv->pmc_base = ioremap(HI3798CV200_PMC_PHYS, HI3798CV200_PMC_SIZE);
	if (!priv->pmc_base)
		return -ENOMEM;

	priv->sysctrl_base = ioremap(HI3798CV200_SYSCTRL_PHYS, HI3798CV200_SYSCTRL_SIZE);
	platform_set_drvdata(pdev, priv);

	/* Arm 8-sample capture and wait for first valid sample window */
	writel_relaxed(TSENSOR_CTRL_ENABLE_VAL, priv->pmc_base + PERI_PMC10_TSENSOR_CTRL);
	for (retry = 0; retry < 5; retry++) {
		usleep_range(2000, 3000);
		if (ct1105_tsensor_read_sum(priv->pmc_base) != 0)
			break;
	}

	tzd = devm_thermal_of_zone_register(dev, 0, priv, &ct1105_tsensor_ops);
	if (IS_ERR(tzd)) {
		err = PTR_ERR(tzd);
		if (priv->sysctrl_base)
			iounmap(priv->sysctrl_base);
		iounmap(priv->pmc_base);
		dev_warn(dev, "thermal_of_zone_register failed: %d\n", err);
		return err;
	}

	err = ct1105_tsensor_get_temp(tzd, &temp_mc);
	if (!err)
		dev_info(dev, "Hi3798CV200 PMC tsensor online (%d.%d C)\n",
			 temp_mc / 1000, abs(temp_mc % 1000) / 100);
	else
		dev_warn(dev, "Hi3798CV200 PMC tsensor registered, initial read failed: %d\n",
			 err);

	return 0;
}

static void ct1105_tsensor_remove(struct platform_device *pdev)
{
	struct ct1105_tsensor_priv *priv = platform_get_drvdata(pdev);

	if (priv) {
		if (priv->sysctrl_base)
			iounmap(priv->sysctrl_base);
		if (priv->pmc_base)
			iounmap(priv->pmc_base);
	}
}
#endif
static const struct of_device_id ct1105_tsensor_of_match[] = {
	{ .compatible = "hisilicon,hi3798cv200-tsensor" },
	{ }
};
MODULE_DEVICE_TABLE(of, ct1105_tsensor_of_match);

static struct platform_driver ct1105_tsensor_driver = {
	.probe	= ct1105_tsensor_probe,
	.remove	= ct1105_tsensor_remove,
	.driver	= {
		.name		= "ct1105-hi3798cv200-tsensor",
		.of_match_table	= ct1105_tsensor_of_match,
#ifdef CT1105_CPU_PMC_HW
		.dev_groups	= ct1105_tsensor_groups,
#endif
	},
};

/*
 * Hi3798CV200 Mali-T720 GPU CRG clock provider (PERI_CRG53 @ 0xd4 + PERI_CRG73 @ 0x124)
 */
struct ct1105_gpu_opp {
	unsigned long rate_hz;
	u32 mux;
};

/* Nominal 880 mV (0xd6d80 uV) OPPs from stock GPU table @ 0xa0c2eba0 */
static const struct ct1105_gpu_opp ct1105_gpu_safe_opps[] = {
	{ .rate_hz = 200000000UL, .mux = 0x7U },
	{ .rate_hz = 300000000UL, .mux = 0x4U },
	{ .rate_hz = 400000000UL, .mux = 0x1U },
	{ .rate_hz = 500000000UL, .mux = 0x6U },
};

struct ct1105_gpu_clk {
	struct clk_hw hw;
	void __iomem *crg_base;
	spinlock_t lock;
};

#define to_ct1105_gpu_clk(_hw) container_of(_hw, struct ct1105_gpu_clk, hw)

static int ct1105_gpu_clk_set_mux_locked(void __iomem *crg_base, u32 mux)
{
	u32 target = mux & GPU_CLK_SEL_MASK;
	u32 ctrl, val, stat = ~0U;
	int tries;

	/* Glitchless mux switch requires PERI_CRG53 clock gate enabled and reset deasserted */
	ctrl = readl_relaxed(crg_base + PERI_CRG53_GPU_CTRL);
	if ((ctrl & (GPU_CLK_ENABLE_BIT | GPU_SRST_REQ_BIT)) != GPU_CLK_ENABLE_BIT) {
		ctrl = (ctrl & ~GPU_SRST_REQ_BIT) | GPU_CLK_ENABLE_BIT;
		writel_relaxed(ctrl, crg_base + PERI_CRG53_GPU_CTRL);
		(void)readl_relaxed(crg_base + PERI_CRG53_GPU_CTRL);
		udelay(2);
	}

	val = readl_relaxed(crg_base + PERI_CRG73_GPU_LP);
	val &= ~(GPU_CLK_SW_LOAD_CFG | GPU_CLK_SEL_MASK);
	val |= target;
	writel_relaxed(val | GPU_CLK_SW_BEGIN_CFG, crg_base + PERI_CRG73_GPU_LP);
	writel_relaxed(val | GPU_CLK_SW_BEGIN_CFG | GPU_CLK_SW_LOAD_CFG,
		       crg_base + PERI_CRG73_GPU_LP);
	(void)readl_relaxed(crg_base + PERI_CRG73_GPU_LP);

	for (tries = 0; tries < 100; tries++) {
		stat = (readl_relaxed(crg_base + PERI_CRG85_GPU_STAT) >>
			GPU_STAT_SEL_SHIFT) & GPU_STAT_SEL_MASK;
		if (stat == target)
			return 0;
		udelay(1);
	}

	pr_err_ratelimited("ct1105-gpu-clk: mux switch to 0x%x timed out (stat=0x%x, crg73=0x%08x)\n",
			   target, stat, readl_relaxed(crg_base + PERI_CRG73_GPU_LP));
	return -ETIMEDOUT;
}

static int ct1105_gpu_clk_enable(struct clk_hw *hw)
{
	struct ct1105_gpu_clk *gclk = to_ct1105_gpu_clk(hw);
	unsigned long flags;
	u32 val, mux;
	int ret = 0;

	spin_lock_irqsave(&gclk->lock, flags);
	val = readl_relaxed(gclk->crg_base + PERI_CRG53_GPU_CTRL);
	if ((val & (GPU_CLK_ENABLE_BIT | GPU_SRST_REQ_BIT)) != GPU_CLK_ENABLE_BIT) {
		/* Match stock hiclk_enable_gpu @ 0xa053a740 on cold bring-up */
		writel_relaxed(val | GPU_CLK_ENABLE_BIT | GPU_SRST_REQ_BIT,
			       gclk->crg_base + PERI_CRG53_GPU_CTRL);
		(void)readl_relaxed(gclk->crg_base + PERI_CRG53_GPU_CTRL);
		udelay(2);
		val = (val & ~GPU_SRST_REQ_BIT) | GPU_CLK_ENABLE_BIT;
		writel_relaxed(val, gclk->crg_base + PERI_CRG53_GPU_CTRL);
		val = readl_relaxed(gclk->crg_base + PERI_CRG53_GPU_CTRL);
		if ((val & (GPU_CLK_ENABLE_BIT | GPU_SRST_REQ_BIT)) != GPU_CLK_ENABLE_BIT) {
			spin_unlock_irqrestore(&gclk->lock, flags);
			pr_err_ratelimited("ct1105-gpu-clk: CRG53 enable readback failed (0x%08x)\n",
					   val);
			return -EIO;
		}
	}

	mux = readl_relaxed(gclk->crg_base + PERI_CRG73_GPU_LP) & GPU_CLK_SEL_MASK;
	if (mux != 0x7U && mux != 0x4U && mux != 0x1U && mux != 0x6U)
		ret = ct1105_gpu_clk_set_mux_locked(gclk->crg_base, 0x6U); /* 500 MHz nominal */
	spin_unlock_irqrestore(&gclk->lock, flags);

	return ret;
}

static void ct1105_gpu_clk_disable(struct clk_hw *hw)
{
	struct ct1105_gpu_clk *gclk = to_ct1105_gpu_clk(hw);
	unsigned long flags;

	/*
	 * Hi3798CV200 AXI slave @ 0xf9200000 (Mali-T720) hangs CPU#0 indefinitely if MMIO is
	 * read while PERI_CRG53 GPU_CLK_ENABLE_BIT is gated (e.g. devfreq_cooling thermal poll
	 * or late IRQ during Panfrost runtime autosuspend). Park at 200 MHz (mux 0x7) instead
	 * of gating PERI_CRG53 bit 0 so AXI transactions always complete cleanly.
	 */
	spin_lock_irqsave(&gclk->lock, flags);
	(void)ct1105_gpu_clk_set_mux_locked(gclk->crg_base, 0x7U);
	spin_unlock_irqrestore(&gclk->lock, flags);
}

static int ct1105_gpu_clk_is_enabled(struct clk_hw *hw)
{
	struct ct1105_gpu_clk *gclk = to_ct1105_gpu_clk(hw);
	u32 val = readl_relaxed(gclk->crg_base + PERI_CRG53_GPU_CTRL);

	return (val & (GPU_CLK_ENABLE_BIT | GPU_SRST_REQ_BIT)) == GPU_CLK_ENABLE_BIT;
}

static unsigned long ct1105_gpu_clk_recalc_rate(struct clk_hw *hw,
						unsigned long parent_rate)
{
	struct ct1105_gpu_clk *gclk = to_ct1105_gpu_clk(hw);
	u32 mux = readl_relaxed(gclk->crg_base + PERI_CRG73_GPU_LP) & GPU_CLK_SEL_MASK;

	switch (mux) {
	case 0x7U:
		return 200000000UL;
	case 0x4U:
		return 300000000UL;
	case 0x1U:
		return 400000000UL;
	case 0x6U:
		return 500000000UL;
	case 0x3U:
		return 600000000UL;
	case 0x5U:
		return 675000000UL;
	default:
		return 500000000UL;
	}
}

static int ct1105_gpu_clk_determine_rate(struct clk_hw *hw,
					 struct clk_rate_request *req)
{
	unsigned long best = ct1105_gpu_safe_opps[0].rate_hz;
	size_t i;

	for (i = 0; i < ARRAY_SIZE(ct1105_gpu_safe_opps); i++) {
		if (ct1105_gpu_safe_opps[i].rate_hz <= req->rate)
			best = ct1105_gpu_safe_opps[i].rate_hz;
	}
	req->rate = best;
	return 0;
}

static int ct1105_gpu_clk_set_rate(struct clk_hw *hw, unsigned long rate,
				   unsigned long parent_rate)
{
	struct ct1105_gpu_clk *gclk = to_ct1105_gpu_clk(hw);
	unsigned long flags;
	u32 mux = 0x6U;
	size_t i;
	int ret;

	for (i = 0; i < ARRAY_SIZE(ct1105_gpu_safe_opps); i++) {
		if (ct1105_gpu_safe_opps[i].rate_hz <= rate)
			mux = ct1105_gpu_safe_opps[i].mux;
	}

	spin_lock_irqsave(&gclk->lock, flags);
	ret = ct1105_gpu_clk_set_mux_locked(gclk->crg_base, mux);
	spin_unlock_irqrestore(&gclk->lock, flags);

	return ret;
}

static const struct clk_ops ct1105_gpu_clk_ops = {
	.enable		= ct1105_gpu_clk_enable,
	.disable	= ct1105_gpu_clk_disable,
	.is_enabled	= ct1105_gpu_clk_is_enabled,
	.recalc_rate	= ct1105_gpu_clk_recalc_rate,
	.determine_rate	= ct1105_gpu_clk_determine_rate,
	.set_rate	= ct1105_gpu_clk_set_rate,
};

static void __init ct1105_gpu_clk_of_init(struct device_node *np)
{
	struct ct1105_gpu_clk *gclk;
	struct clk_init_data init = {};
	const char *clk_name = "clk_mali";
	int ret;

	gclk = kzalloc(sizeof(*gclk), GFP_KERNEL);
	if (!gclk)
		return;

	gclk->crg_base = ioremap(HI3798CV200_CRG_PHYS, HI3798CV200_CRG_SIZE);
	if (!gclk->crg_base) {
		kfree(gclk);
		return;
	}

	spin_lock_init(&gclk->lock);
	of_property_read_string(np, "clock-output-names", &clk_name);
	init.name = clk_name;
	init.ops = &ct1105_gpu_clk_ops;
	init.flags = CLK_IS_CRITICAL;
	init.num_parents = 0;
	gclk->hw.init = &init;

	ret = clk_hw_register(NULL, &gclk->hw);
	if (ret) {
		pr_err("ct1105-gpu-clk: clk_hw_register failed: %d\n", ret);
		iounmap(gclk->crg_base);
		kfree(gclk);
		return;
	}

	ret = of_clk_add_hw_provider(np, of_clk_hw_simple_get, &gclk->hw);
	if (ret)
		pr_err("ct1105-gpu-clk: of_clk_add_hw_provider failed: %d\n", ret);
}
CLK_OF_DECLARE(ct1105_gpu_clk, "hisilicon,hi3798cv200-gpu-clk", ct1105_gpu_clk_of_init);

/*
 * Safe glitchless CPUFreq driver (PERI_CRG18 fixed-PLL + boot APLL mux)
 */
static void __iomem *ct1105_crg_base;
static DEFINE_MUTEX(ct1105_cpufreq_lock);
static u32 ct1105_apll_boot_khz;

#define CT1105_APLL_PLACEHOLDER_KHZ	CPUFREQ_TABLE_END
#define CT1105_APLL_OPP_IDX		5

/* driver_data encodes PERI_CRG18 bits [2:0] mux selector */
static struct cpufreq_frequency_table ct1105_freq_table[] = {
	{ .driver_data = 6, .frequency = 400000 },
	{ .driver_data = 7, .frequency = 600000 },
	{ .driver_data = 2, .frequency = 800000 },
	{ .driver_data = 5, .frequency = 1200000 },
	{ .driver_data = 3, .frequency = 1350000 },
	{ .driver_data = 0, .frequency = CT1105_APLL_PLACEHOLDER_KHZ }, /* optional boot APLL > 1.375 GHz */
	{ .driver_data = 0, .frequency = CPUFREQ_TABLE_END },
};

static u32 ct1105_read_apll_khz(void)
{
	u32 apll0, apll1, fbdiv, refdiv, pd1, pd2, div, tune;

	if (!ct1105_crg_base)
		return 0;

	apll0 = readl(ct1105_crg_base + PERI_CRG_APLL0);
	apll1 = readl(ct1105_crg_base + PERI_CRG_APLL1);
	tune = readl(ct1105_crg_base + PERI_CRG_APLL_TUNE_STAT);
	if (apll0 == U32_MAX || apll1 == U32_MAX || (tune & APLL_TUNE_BUSY))
		return 0;

	pd1 = (apll0 >> 24) & 0x7U;
	pd2 = (apll0 >> 28) & 0x7U;
	fbdiv = apll1 & APLL_FBDIV_MASK;
	refdiv = (apll1 >> 12) & 0x3fU;

	/* Only the fixed boot APLL is supported. Zero means no tune result. */
	tune &= APLL_FBDIV_MASK;
	if (tune && tune != fbdiv)
		return 0;

	div = refdiv * pd1 * pd2;
	if (!div || !fbdiv)
		return 0;

	return (u32)div_u64(24000ULL * (u64)fbdiv, div);
}

static bool ct1105_apll_matches_boot(void)
{
	return ct1105_apll_boot_khz &&
	       ct1105_read_apll_khz() == ct1105_apll_boot_khz;
}

/*
 * SW_OK can stay high across a switch. Require two consecutive matches
 * separated by 1 us, including when the request was already programmed.
 * Only the low nibble of CRG85 belongs to the CPU. The poll count bounds
 * the busy wait even when the clock source for timekeeping is suspended.
 */
static int ct1105_cpu_wait_mux(u32 target, u32 *control)
{
	u32 reg, stat, req, sel, previous = U32_MAX;
	int i;

	for (i = 0; i < CPU_CLK_POLL_SAMPLES; i++) {
		if (i)
			udelay(1);
		reg = readl(ct1105_crg_base + PERI_CRG18_CPU_LP);
		stat = readl(ct1105_crg_base + PERI_CRG85_CPU_STAT);
		req = reg & CPU_CLK_SEL_MASK;
		sel = (stat >> CPU_STAT_SEL_SHIFT) & CPU_CLK_SEL_MASK;
		if (reg == U32_MAX || stat == U32_MAX ||
		    !(stat & CPU_STAT_SW_OK) || sel != req ||
		    (target != CPU_CLK_ANY_MUX && req != target) ||
		    (!sel && !ct1105_apll_matches_boot())) {
			previous = U32_MAX;
			continue;
		}
		if (previous == reg) {
			*control = reg;
			return 0;
		}
		previous = reg;
	}

	pr_err_ratelimited("ct1105-cpufreq: mux unconfirmed target=%#x crg18=%#010x crg85=%#010x\n",
			   target, reg, stat);
	if (reg == U32_MAX || stat == U32_MAX ||
	    (target != CPU_CLK_ANY_MUX && req != target))
		return -EIO;
	return -ETIMEDOUT;
}

static unsigned int ct1105_cpu_mux_khz(u32 reg)
{
	struct cpufreq_frequency_table *entry;

	cpufreq_for_each_valid_entry(entry, ct1105_freq_table) {
		if (entry->driver_data == (reg & CPU_CLK_SEL_MASK))
			return entry->frequency;
	}

	/* Unknown or unlisted source, including an unavailable boot APLL. */
	return 0;
}

static unsigned int ct1105_cpufreq_get(unsigned int cpu)
{
	u32 reg;

	if (!ct1105_crg_base || ct1105_cpu_wait_mux(CPU_CLK_ANY_MUX, &reg))
		return 0;

	return ct1105_cpu_mux_khz(reg);
}

static inline __attribute__((always_inline)) int ct1105_cpu_switch(u32 mux, u32 *reg)
{
	u32 word = (*reg & ~(CPU_CLK_SEL_MASK | CPU_CLK_LEGACY_BIT9)) | mux;

	writel_relaxed(word, ct1105_crg_base + PERI_CRG18_CPU_LP);
	writel_relaxed(word | CPU_CLK_LEGACY_BIT9, ct1105_crg_base + PERI_CRG18_CPU_LP);
	/* Drain posted writes before the existing settling delay. */
	readl(ct1105_crg_base + PERI_CRG18_CPU_LP);
	udelay(5);
	return ct1105_cpu_wait_mux(mux, reg);
}

#define CT1105_TRANSITION_NS 50000U /* Default clock-only budget, 50 us. */
#ifdef CT1105_CPU_DVFS_DRY_RUN
#include "ct1105_cpu_dvfs.h"
#include "ct1105_cpu_observation.h"
#else
#define ct1105_dvfs_reject(err) (err)
#endif

static int ct1105_cpufreq_target_index(struct cpufreq_policy *policy,
				       unsigned int index)
{
	u32 reg, mux;
	int ret;

	if (!ct1105_crg_base)
		return ct1105_dvfs_reject(-ENODEV);
	if (index > CT1105_APLL_OPP_IDX ||
	    ct1105_freq_table[index].frequency == CPUFREQ_TABLE_END ||
	    ct1105_freq_table[index].frequency == CPUFREQ_ENTRY_INVALID)
		return ct1105_dvfs_reject(-EINVAL);
	mux = ct1105_freq_table[index].driver_data;

	mutex_lock(&ct1105_cpufreq_lock);
#ifdef CT1105_CPU_DVFS_DRY_RUN
	ret = ct1105_dvfs_target_open(&ct1105_dvfs_sim, index);
	if (ret) {
		ret = ct1105_dvfs_unavailable(&ct1105_dvfs_sim, index, ret);
		ct1105_obs_record(index, true);
		mutex_unlock(&ct1105_cpufreq_lock);
		return ret;
	}
#endif
	/* Do not overwrite a previous switch that has yet to settle. */
	ret = ct1105_cpu_wait_mux(CPU_CLK_ANY_MUX, &reg);
	if (ret)
		goto out;
	if (!ct1105_cpu_mux_khz(reg) || (!mux && !ct1105_apll_matches_boot())) {
		ret = -EIO;
		goto out;
	}
#ifdef CT1105_CPU_DVFS_DRY_RUN
	ret = ct1105_dvfs_prepare(&ct1105_dvfs_sim, ct1105_cpu_mux_khz(reg));
#ifdef CT1105_CPU_DVFS_LINK_TEST
	if (!ret && (reg & CPU_CLK_SEL_MASK) != mux)
		ret = ct1105_dvfs_before_mux(&ct1105_dvfs_sim, reg, mux);
#endif
	if (ret)
		goto out;
#endif
	if ((reg & CPU_CLK_SEL_MASK) != mux)
		ret = ct1105_cpu_switch(mux, &reg);
#ifdef CT1105_CPU_DVFS_DRY_RUN
	/* A same-rate voltage drop also needs a fresh clock confirmation. */
	if (!ret && ct1105_dvfs_sim.target_uv < ct1105_dvfs_sim.virtual_uv &&
	    ct1105_dvfs_sim.from_khz == ct1105_dvfs_sim.to_khz)
		ret = ct1105_cpu_wait_mux(mux, &reg);
	if (!ret)
		ret = ct1105_dvfs_finish(&ct1105_dvfs_sim, ct1105_cpu_mux_khz(reg));
#endif
out:
#ifdef CT1105_CPU_DVFS_DRY_RUN
	ret = ct1105_dvfs_close(&ct1105_dvfs_sim, ret);
	ct1105_obs_record(index, false);
#endif
	mutex_unlock(&ct1105_cpufreq_lock);

	return ret;
}

static int ct1105_cpufreq_cpu_init(struct cpufreq_policy *policy)
{
	cpumask_setall(policy->cpus);
	policy->freq_table = ct1105_freq_table;
	policy->cpuinfo.transition_latency = CT1105_TRANSITION_NS;
	policy->cur = ct1105_cpufreq_get(policy->cpu);
	return policy->cur ? 0 : -EIO;
}

static struct cpufreq_driver ct1105_cpufreq_driver = {
	.name		= "hi3798cv200",
	.flags		= CPUFREQ_NEED_INITIAL_FREQ_CHECK |
			  CPUFREQ_IS_COOLING_DEV,
	.verify		= cpufreq_generic_frequency_table_verify,
	.target_index	= ct1105_cpufreq_target_index,
	.get		= ct1105_cpufreq_get,
	.init		= ct1105_cpufreq_cpu_init,
	.attr		= cpufreq_generic_attr,
};

static int ct1105_cpufreq_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	u32 reg, boot_sel;
	int ret;

	ct1105_crg_base = ioremap(HI3798CV200_CRG_PHYS, HI3798CV200_CRG_SIZE);
	if (!ct1105_crg_base)
		return -ENOMEM;

	ct1105_apll_boot_khz = ct1105_read_apll_khz();

	/* Keep fastboot's exact APLL rate as the top OPP even on a warm
	 * reboot with PERI_CRG18 still selecting a lower mux. */
	ct1105_freq_table[CT1105_APLL_OPP_IDX].frequency = CPUFREQ_TABLE_END;
	/* Never advertise a PLL rate the C01 timing policy would reject. */
	if (ct1105_apll_boot_khz == 1596000 &&
	    ct1105_settle_opp(ct1105_apll_boot_khz)) {
		ct1105_freq_table[CT1105_APLL_OPP_IDX].driver_data = 0;
		ct1105_freq_table[CT1105_APLL_OPP_IDX].frequency = ct1105_apll_boot_khz;
	}

	/* Never replay a stale boot request while an earlier switch is pending. */
	ret = ct1105_cpu_wait_mux(CPU_CLK_ANY_MUX, &reg);
	if (ret)
		goto err_unmap;
	boot_sel = reg & CPU_CLK_SEL_MASK;
	if (!ct1105_cpu_mux_khz(reg)) {
		dev_warn(dev, "unsupported CPU boot mux %u\n", boot_sel);
		ret = -EIO;
		goto err_unmap;
	}

	/* Keep the original mpu_clk_init bit, avoiding a redundant write. */
	if (!(reg & CPU_CLK_LEGACY_BIT9))
		writel_relaxed(reg | CPU_CLK_LEGACY_BIT9,
			       ct1105_crg_base + PERI_CRG18_CPU_LP);

	ret = cpufreq_register_driver(&ct1105_cpufreq_driver);
	if (ret)
		goto err_unmap;

	dev_info(dev, "Hi3798CV200 glitchless CPUFreq registered (boot_sel=%u, cur=%u kHz, apll=%u kHz)\n",
		 boot_sel, ct1105_cpufreq_get(0), ct1105_apll_boot_khz);
	return 0;

err_unmap:
	iounmap(ct1105_crg_base);
	ct1105_crg_base = NULL;
	dev_warn(dev, "CPUFreq initialization failed: %d\n", ret);
	return ret;
}

static void ct1105_cpufreq_remove(struct platform_device *pdev)
{
	cpufreq_unregister_driver(&ct1105_cpufreq_driver);
#ifdef CT1105_CPU_DVFS_LINK_TEST
	ct1105_dvfs_detach();
#endif
	if (ct1105_crg_base) {
		iounmap(ct1105_crg_base);
		ct1105_crg_base = NULL;
	}
}

static const struct of_device_id ct1105_cpufreq_of_match[] = {
	{ .compatible = "hisilicon,hi3798cv200-cpufreq" },
	{ }
};
MODULE_DEVICE_TABLE(of, ct1105_cpufreq_of_match);

static struct platform_driver ct1105_cpufreq_plat_driver = {
	.probe	= ct1105_cpufreq_probe,
	.remove	= ct1105_cpufreq_remove,
	.driver	= {
		.name		= "ct1105-hi3798cv200-cpufreq",
		.of_match_table	= ct1105_cpufreq_of_match,
		.dev_groups	= ct1105_obs_groups,
	},
};

static int __init ct1105_pm_thermal_init(void)
{
	int ret;

	ret = platform_driver_register(&ct1105_tsensor_driver);
	if (ret)
		return ret;

	ret = platform_driver_register(&ct1105_cpufreq_plat_driver);
	if (ret) {
		platform_driver_unregister(&ct1105_tsensor_driver);
		return ret;
	}
	return 0;
}
device_initcall(ct1105_pm_thermal_init);

MODULE_DESCRIPTION("Kaonmedia CT1105-SB Hi3798CV200 PMC Thermal, Mali-T720 CRG Clock & Safe CPUFreq Driver");
MODULE_LICENSE("GPL");
