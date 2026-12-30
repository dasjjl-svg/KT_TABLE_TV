/* SPDX-License-Identifier: GPL-2.0-only */
/* Included only by the C01 hardware-profile TSENSOR platform driver. */
#ifndef CT1105_CPU_SENSOR_HW_H
#define CT1105_CPU_SENSOR_HW_H

#include "ct1105_cpu_pwm.h"

struct ct1105_tsensor_priv {
	struct ct1105_pwm_inputs io;
	struct mutex lock;
	struct platform_device *child;
	struct ct1105_zone_log zone;
};

static ssize_t tsensor_diagnostics_show(struct device *dev,
				       struct device_attribute *attr, char *buf);
static DEVICE_ATTR_RO(tsensor_diagnostics);
static struct attribute *ct1105_tsensor_attrs[] = {
	&dev_attr_tsensor_diagnostics.attr, NULL
};
ATTRIBUTE_GROUPS(ct1105_tsensor);

bool ct1105_tsensor_owns(struct device *parent, const struct ct1105_pwm_inputs *in)
{
	struct ct1105_tsensor_priv *priv;

	if (!parent || !in || !of_device_is_compatible(parent->of_node,
						      "hisilicon,hi3798cv200-tsensor"))
		return false;
	priv = dev_get_drvdata(parent);
	return priv && in->pmc_base && in->pmc_base == priv->io.pmc_base &&
	       in->sysctrl_base && in->sysctrl_base == priv->io.sysctrl_base &&
	       in->sensor_lock == &priv->lock;
}

/* Only the thermal driver may re-arm continuous capture. Keep its writes to
 * PMC10 serialized with the read-only CPUFreq sample path.
 */
static int ct1105_tsensor_arm_locked(struct ct1105_tsensor_priv *priv)
{
	void __iomem *ctrl = priv->io.pmc_base + PERI_PMC10_TSENSOR_CTRL;
	u32 value;

	value = readl(ctrl);
	if (value != U32_MAX && (value & 0xffU) != TSENSOR_CTRL_ENABLE_VAL) {
		writel_relaxed(TSENSOR_CTRL_ENABLE_VAL, ctrl);
		readl(ctrl);
		usleep_range(2000, 3000);
		value = readl(ctrl);
	}
	return (value & 0xffU) == TSENSOR_CTRL_ENABLE_VAL ? 0 : -EIO;
}

static int ct1105_tsensor_get_temp(struct thermal_zone_device *tz, int *temp_mc)
{
	struct ct1105_tsensor_priv *priv = thermal_zone_device_priv(tz);
	int ret;

	if (!priv || !temp_mc)
		return -EINVAL;
	mutex_lock(&priv->lock);
	priv->zone.calls++;
	ret = ct1105_tsensor_arm_locked(priv);
	if (ret)
		priv->zone.arm_errors++;
	else
		ret = ct1105_zone_read_locked(&priv->io, &priv->zone, temp_mc);
	if (ret) {
		priv->zone.failed++;
		priv->zone.last_errno = ret;
	}
	mutex_unlock(&priv->lock);
	return ret;
}

static const struct thermal_zone_device_ops ct1105_tsensor_ops = {
	.get_temp = ct1105_tsensor_get_temp,
};

static int ct1105_tsensor_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct ct1105_tsensor_priv *priv;
	struct thermal_zone_device *tzd;
	struct resource *res;
	int ret;

	BUILD_BUG_ON(HI3798CV200_PMC_PHYS + CT1105_PMC6_OFFSET != CT1105_PMC6_PHYS);
	BUILD_BUG_ON(CT1105_TS_ADC != PERI_PMC12_TSENSOR_OUT0);
	BUILD_BUG_ON(CT1105_TS_CTRL != PERI_PMC10_TSENSOR_CTRL);
	BUILD_BUG_ON(CT1105_TS_TRIM != SC_GEN27_OFFSET);
	if (!of_machine_is_compatible("kaonmedia,ct1105-sb"))
		return -ENODEV;
	res = platform_get_resource(pdev, IORESOURCE_MEM, 0);
	if (!res || res->start != HI3798CV200_PMC_PHYS ||
	    resource_size(res) != HI3798CV200_PMC_SIZE)
		return -EINVAL;
	priv = devm_kzalloc(dev, sizeof(*priv), GFP_KERNEL);
	if (!priv)
		return -ENOMEM;
	mutex_init(&priv->lock);
	priv->io.sensor_lock = &priv->lock;
	priv->io.pmc_base = devm_ioremap_resource(dev, res);
	if (IS_ERR(priv->io.pmc_base))
		return PTR_ERR(priv->io.pmc_base);
	/* SYSCTRL is shared. Only SC_GEN27 is read through this mapping. */
	priv->io.sysctrl_base = devm_ioremap(dev, HI3798CV200_SYSCTRL_PHYS,
					     HI3798CV200_SYSCTRL_SIZE);
	if (!priv->io.sysctrl_base)
		return -ENOMEM;
	platform_set_drvdata(pdev, priv);
	mutex_lock(&priv->lock);
	ret = ct1105_tsensor_arm_locked(priv);
	mutex_unlock(&priv->lock);
	if (ret)
		return ret;
	tzd = devm_thermal_of_zone_register(dev, 0, priv, &ct1105_tsensor_ops);
	if (IS_ERR(tzd))
		return PTR_ERR(tzd);

	/* The child borrows the mappings. Its removal runs before devres
	 * unregisters the thermal zone and finally releases both mappings.
	 */
	priv->child = platform_device_register_data(dev, CT1105_PWM_CHILD,
						     PLATFORM_DEVID_NONE,
						     &priv->io, sizeof(priv->io));
	if (IS_ERR(priv->child)) {
		dev_warn(dev, "CPU PWM child unavailable (%ld), retaining thermal zone\n",
			 PTR_ERR(priv->child));
		priv->child = NULL;
	}
	return 0;
}

static void ct1105_tsensor_remove(struct platform_device *pdev)
{
	struct ct1105_tsensor_priv *priv = platform_get_drvdata(pdev);

	if (priv->child)
		platform_device_unregister(priv->child);
}
#endif
