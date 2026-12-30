// SPDX-License-Identifier: GPL-2.0-only
/*
 * CT1105-SB C01 CPU regulator. Unbound by default. The optional C01
 * sensor child reads physical registers with hardware writes locked.
 */
#include <linux/io.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/platform_device.h>
#include <linux/regulator/driver.h>
#include "ct1105_cpu_pwm.h"
#ifdef CT1105_CPU_DVFS_LINK_TEST
#include <linux/regulator/machine.h>
#include <linux/sched.h>
#include "ct1105_cpu_link.h"
#endif

struct ct1105_cpu_pwm {
	struct ct1105_pwm_state state;
	struct mutex lock;
#ifdef CT1105_CPU_PWM_DRY_RUN
	struct ct1105_pwm_inputs *inputs;
	bool suspended;
#ifdef CT1105_CPU_DVFS_LINK_TEST
	struct task_struct *writer;
#if defined(CT1105_CPU_PMC_RAM) || defined(CT1105_CPU_PMC_HW)
	u64 epoch_ns;
#endif
#endif
#else
	void __iomem *pmc6;
#endif
};

#ifdef CT1105_CPU_DVFS_LINK_TEST
/*
 * One CPU cluster. Lock order: CPUFreq -> link -> regulator core -> provider.
 * PM and removal also take the link lock. Never enter the consumer API with
 * cpu->lock held, since the callbacks below take it again.
 */
static DEFINE_MUTEX(ct1105_pwm_link_lock);
static struct ct1105_cpu_pwm *ct1105_pwm_live;
/* A failed final restore survives devres freeing the last provider. */
static int ct1105_pwm_detach_error;
static struct regulator_consumer_supply ct1105_pwm_supply = {
	.supply = CT1105_CPU_SUPPLY,
};
static struct regulator_init_data ct1105_pwm_init = {
	.constraints = {
		.min_uV = 1000000,
		.max_uV = 1150000,
		.valid_ops_mask = 0,
	},
	.num_consumer_supplies = 1,
	.consumer_supplies = &ct1105_pwm_supply,
};

/* Called with the link lock held, outside a regulator callback. */
static struct ct1105_pwm_status ct1105_pwm_snapshot(struct ct1105_cpu_pwm *cpu)
{
	struct ct1105_pwm_status status = { .fault = ct1105_pwm_detach_error };
	int uv;

	if (cpu) {
		mutex_lock(&cpu->lock);
		uv = ct1105_pwm_decode(cpu->state.confirmed_raw);
		status.uv = cpu->suspended || uv < 0 ? 0 : uv;
		status.fault = cpu->state.fault;
		mutex_unlock(&cpu->lock);
	}
	return status;
}

struct ct1105_pwm_status ct1105_pwm_idle(void)
{
	struct ct1105_pwm_status status;
	struct ct1105_cpu_pwm *cpu;

	mutex_lock(&ct1105_pwm_link_lock);
	cpu = ct1105_pwm_live;
	if (cpu) {
		mutex_lock(&cpu->lock);
		if (!cpu->suspended)
			ct1105_pwm_restore(&cpu->state, cpu->inputs);
		mutex_unlock(&cpu->lock);
	}
	status = ct1105_pwm_snapshot(cpu);
	mutex_unlock(&ct1105_pwm_link_lock);
	return status;
}

int ct1105_pwm_acquire(struct regulator **supply, struct ct1105_pwm_status *status)
{
	struct ct1105_cpu_pwm *cpu;
	struct regulator *reg;
	int ret;

	*supply = NULL;
	mutex_lock(&ct1105_pwm_link_lock);
	cpu = ct1105_pwm_live;
	if (!cpu) {
		ret = ct1105_pwm_detach_error ?: -ENODEV;
		goto unlock;
	}
	mutex_lock(&cpu->lock);
	ret = cpu->state.fault ?: (cpu->suspended ? -EBUSY : 0);
	if (!ret && cpu->writer) {
		ret = -EPERM;
		cpu->writer = NULL;
		cpu->state.confirmed_raw = 0;
		cpu->state.restore_error = ret;
		cpu->state.fault = ret;
	}
	if (!ret)
		ret = ct1105_pwm_locked_check(&cpu->state, cpu->inputs, false);
	mutex_unlock(&cpu->lock);
	if (ret)
		goto unlock;
	/* A fresh vote per transaction cannot reuse a pre-suspend voltage request. */
	reg = regulator_get_optional(NULL, CT1105_CPU_SUPPLY);
	if (IS_ERR(reg)) {
		ret = PTR_ERR(reg);
		goto abort;
	}
	/* A name match alone is insufficient. Reject any other supply before use. */
	if (regulator_get_drvdata(reg) != cpu || cpu->state.boot_raw != CT1105_PWM_BOOT) {
		regulator_put(reg);
		ret = -EIO;
		goto abort;
	}
	*supply = reg;
	return 0;
abort:
	mutex_lock(&cpu->lock);
	ct1105_pwm_abort(&cpu->state, cpu->inputs, ret);
	mutex_unlock(&cpu->lock);
unlock:
	*status = ct1105_pwm_snapshot(cpu);
	mutex_unlock(&ct1105_pwm_link_lock);
	return ret;
}

/* The caller owns the link lock throughout both operations. */
int ct1105_pwm_safe_boot(void)
{
	struct ct1105_cpu_pwm *cpu = ct1105_pwm_live;
	int ret;

	mutex_lock(&cpu->lock);
	ret = cpu->state.fault ?: ct1105_pwm_restore(&cpu->state, cpu->inputs);
	mutex_unlock(&cpu->lock);
	return ret;
}

/* CPUFreq holds the provider link for this entire synchronous acquisition. */
int ct1105_pwm_temperature(struct ct1105_temp_sample *s,
			    struct ct1105_adc_confirmation *check)
{
	struct ct1105_cpu_pwm *cpu = ct1105_pwm_live;
	int ret;

	if (!s)
		return -EINVAL;
	if (!cpu || cpu->suspended)
		return ct1105_temp_fail(s, CT_TEMP_NO_SENSOR, -1, -ENODEV);
	ret = ct1105_temp_epoch(ktime_get_ns(), cpu->epoch_ns, CT1105_TS_START_NS, s);
	return ret ?: ct1105_hw_temp_checked(cpu->inputs, s, check);
}

int ct1105_pwm_expect(unsigned int uv)
{
	return -EPERM;
}

int ct1105_pwm_verify_uv(int uv)
{
	struct ct1105_cpu_pwm *cpu = ct1105_pwm_live;
	int ret = 0;

	mutex_lock(&cpu->lock);
	/* Pending writer means the core returned without calling our setter. */
	if (cpu->writer || cpu->state.fault || ct1105_pwm_selector(uv) < 0 ||
	    ct1105_pwm_decode(cpu->state.confirmed_raw) != uv)
		ret = cpu->state.fault ?: -EIO;
#if defined(CT1105_CPU_PMC_RAM) || defined(CT1105_CPU_PMC_HW)
	if (!ret)
		ret = ct1105_pwm_locked_check(&cpu->state, cpu->inputs, false);
#endif
	mutex_unlock(&cpu->lock);
	return ret;
}

unsigned int ct1105_pwm_release(struct regulator *supply, int error)
{
	struct ct1105_cpu_pwm *cpu = ct1105_pwm_live;
	int uv;

	mutex_lock(&cpu->lock);
	cpu->writer = NULL;
	if (error)
		ct1105_pwm_abort(&cpu->state, cpu->inputs, error);
	else
		ct1105_pwm_discard(cpu->inputs);
	uv = ct1105_pwm_decode(cpu->state.confirmed_raw);
	mutex_unlock(&cpu->lock);
	regulator_put(supply);
	mutex_unlock(&ct1105_pwm_link_lock);
	return uv < 0 ? 0 : uv;
}

void ct1105_pwm_reject(void)
{
	mutex_lock(&ct1105_pwm_link_lock);
	if (ct1105_pwm_live)
		ct1105_pwm_discard(ct1105_pwm_live->inputs);
	mutex_unlock(&ct1105_pwm_link_lock);
}
#endif

static int ct1105_pwm_get_voltage_sel(struct regulator_dev *rdev)
{
	struct ct1105_cpu_pwm *cpu = rdev_get_drvdata(rdev);
	int ret;

	mutex_lock(&cpu->lock);
	ret = cpu->state.fault ?: (cpu->suspended ? -EBUSY : 0);
	if (!ret)
		ret = ct1105_pwm_locked_check(&cpu->state, cpu->inputs, false);
	mutex_unlock(&cpu->lock);
	return ret ?: ct1105_pwm_selector(ct1105_pwm_decode(CT1105_PWM_BOOT));
}

#ifdef CT1105_CPU_PWM_DRY_RUN
static int ct1105_pwm_set_voltage_sel(struct regulator_dev *rdev, unsigned int sel)
{
	return -EPERM;
}

static int ct1105_pwm_quiesce(struct device *dev, bool detach)
{
	struct ct1105_cpu_pwm *cpu = dev_get_drvdata(dev);
	int ret;

#ifdef CT1105_CPU_DVFS_LINK_TEST
	mutex_lock(&ct1105_pwm_link_lock);
	if (detach && ct1105_pwm_live == cpu)
		ct1105_pwm_live = NULL;
#else
	(void)detach;
#endif
	mutex_lock(&cpu->lock);
	ret = cpu->suspended ? cpu->state.restore_error :
	      ct1105_pwm_restore(&cpu->state, cpu->inputs);
	cpu->suspended = true;
	if (!ret)
		ret = cpu->state.fault;
	mutex_unlock(&cpu->lock);
#ifdef CT1105_CPU_DVFS_LINK_TEST
	if (detach && ret && !ct1105_pwm_detach_error)
		ct1105_pwm_detach_error = ret;
	mutex_unlock(&ct1105_pwm_link_lock);
#endif
	return ret;
}

static int ct1105_pwm_suspend(struct device *dev)
{
	return ct1105_pwm_quiesce(dev, false);
}

static int ct1105_pwm_resume(struct device *dev)
{
	struct ct1105_cpu_pwm *cpu = dev_get_drvdata(dev);
	int ret;

#ifdef CT1105_CPU_DVFS_LINK_TEST
	mutex_lock(&ct1105_pwm_link_lock);
#endif
	mutex_lock(&cpu->lock);
	if (!cpu->suspended) {
		ret = cpu->state.fault ?: ct1105_pwm_locked_check(&cpu->state, cpu->inputs, false);
		goto out;
	}
	/* A pre-sleep cache cannot confirm a post-resume voltage. */
	cpu->state.confirmed_raw = 0;
	ret = ct1105_pwm_restore(&cpu->state, cpu->inputs);
#if defined(CT1105_CPU_PMC_RAM) || defined(CT1105_CPU_PMC_HW)
	cpu->epoch_ns = ktime_get_ns();
#endif
	if (!ret)
		ret = cpu->state.fault;
	if (!ret)
		cpu->suspended = false;
out:
	mutex_unlock(&cpu->lock);
#ifdef CT1105_CPU_DVFS_LINK_TEST
	mutex_unlock(&ct1105_pwm_link_lock);
#endif
	return ret;
}

static void ct1105_pwm_stop(struct platform_device *pdev)
{
	int ret = ct1105_pwm_quiesce(&pdev->dev, true);

	if (ret)
		dev_err(&pdev->dev, "boot PWM recovery failed (%d)\n", ret);
}

static const struct dev_pm_ops ct1105_pwm_pm = {
	SYSTEM_SLEEP_PM_OPS(ct1105_pwm_suspend, ct1105_pwm_resume)
};
#endif

static const struct regulator_ops ct1105_pwm_ops = {
	.list_voltage = regulator_list_voltage_table,
	.map_voltage = regulator_map_voltage_ascend,
	.get_voltage_sel = ct1105_pwm_get_voltage_sel,
#ifdef CT1105_CPU_PWM_DRY_RUN
	.set_voltage_sel = ct1105_pwm_set_voltage_sel,
#endif
};

static const struct regulator_desc ct1105_pwm_desc = {
	.name = "ct1105-cpu-pwm",
	.type = REGULATOR_VOLTAGE,
	.owner = THIS_MODULE,
	.ops = &ct1105_pwm_ops,
	.n_voltages = CT1105_PWM_COUNT,
	.volt_table = ct1105_pwm_uv,
};

static int ct1105_pwm_probe(struct platform_device *pdev)
{
	struct regulator_config config = {};
	struct device *dev = &pdev->dev;
	struct ct1105_cpu_pwm *cpu;
	struct regulator_dev *rdev;
#ifndef CT1105_CPU_PWM_DRY_RUN
	struct resource *res;
#endif
	u32 first, second;
	int ret;

	cpu = devm_kzalloc(dev, sizeof(*cpu), GFP_KERNEL);
	if (!cpu)
		return -ENOMEM;
	mutex_init(&cpu->lock);

#ifdef CT1105_CPU_PWM_DRY_RUN
	/* No independent PMC mapping. Only a verified sensor child may borrow it. */
	cpu->inputs = dev_get_platdata(dev);
	if (!cpu->inputs || pdev->num_resources)
		return -EINVAL;
#ifdef CT1105_CPU_PMC_HW
	if (dev->of_node || !ct1105_tsensor_owns(dev->parent, cpu->inputs))
		return -EINVAL;
	first = ct1105_hw_read(cpu->inputs);
	second = ct1105_hw_read(cpu->inputs);
	cpu->epoch_ns = ktime_get_ns();
#elif defined(CT1105_CPU_PMC_RAM)
	first = READ_ONCE(cpu->inputs->pmc6);
	second = READ_ONCE(cpu->inputs->pmc6);
	cpu->epoch_ns = ktime_get_ns();
#else
	first = cpu->inputs->boot_first;
	second = cpu->inputs->boot_second;
#endif
	ct1105_pwm_discard(cpu->inputs);
#else
	res = platform_get_resource(pdev, IORESOURCE_MEM, 0);
	if (!res || res->start != CT1105_PMC6_PHYS || resource_size(res) != sizeof(u32))
		return -EINVAL;
	cpu->pmc6 = devm_ioremap_resource(dev, res);
	if (IS_ERR(cpu->pmc6))
		return PTR_ERR(cpu->pmc6);
	first = readl(cpu->pmc6);
	second = readl(cpu->pmc6);
#endif
	ret = ct1105_pwm_capture(&cpu->state, first, second);
	if (ret)
		return ret;

	config.dev = dev;
	config.driver_data = cpu;
#ifdef CT1105_CPU_DVFS_LINK_TEST
	if (dev->of_node)
		return -EINVAL;
	mutex_lock(&ct1105_pwm_link_lock);
	if (ct1105_pwm_live || ct1105_pwm_detach_error) {
		ret = ct1105_pwm_detach_error ?: -EBUSY;
		mutex_unlock(&ct1105_pwm_link_lock);
		return ret;
	}
	if (ct1105_pmc6_writable()) {
		mutex_unlock(&ct1105_pwm_link_lock);
		return -EPERM;
	}
	config.init_data = &ct1105_pwm_init;
#endif
	rdev = devm_regulator_register(dev, &ct1105_pwm_desc, &config);
	ret = IS_ERR(rdev) ? PTR_ERR(rdev) : 0;
	if (!ret)
		platform_set_drvdata(pdev, cpu);
#ifdef CT1105_CPU_DVFS_LINK_TEST
	if (!ret)
		ct1105_pwm_live = cpu;
	mutex_unlock(&ct1105_pwm_link_lock);
#endif
	return ret;
}

static struct platform_driver ct1105_pwm_driver = {
	.probe = ct1105_pwm_probe,
#ifdef CT1105_CPU_PWM_DRY_RUN
	.remove = ct1105_pwm_stop,
	.shutdown = ct1105_pwm_stop,
	.driver = {
#ifdef CT1105_CPU_PMC_HW
		.name = CT1105_PWM_CHILD,
#else
		.name = "ct1105-cpu-pwm-sim",
#endif
		.pm = pm_sleep_ptr(&ct1105_pwm_pm),
	},
#else
	.driver = { .name = "ct1105-cpu-pwm-ro" },
#endif
};
module_platform_driver(ct1105_pwm_driver);

MODULE_DESCRIPTION("CT1105-SB CPU PWM regulator (no hardware voltage writes)");
MODULE_LICENSE("GPL");
