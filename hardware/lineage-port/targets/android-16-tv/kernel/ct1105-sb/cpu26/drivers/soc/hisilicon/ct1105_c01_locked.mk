# SPDX-License-Identifier: GPL-2.0-only
# Included just before the existing built-in hisi_ct1105_pm_thermal.o.
# The PWM child must have a driver by the time the thermal parent probes.
ifeq ($(CONFIG_HISI_CT1105_PM_THERMAL),y)
ifneq ($(CONFIG_REGULATOR)$(CONFIG_THERMAL_OF)$(CONFIG_CPU_FREQ),yyy)
$(error CT1105 C01 requires built-in REGULATOR, THERMAL_OF and CPU_FREQ)
endif
obj-y += ct1105_cpu_pwm.o ct1105_cpu_settle.o
ct1105_locked_flags := -DCT1105_CPU_DVFS_DRY_RUN -DCT1105_CPU_PWM_DRY_RUN \
                       -DCT1105_CPU_DVFS_LINK_TEST -DCT1105_CPU_PMC_HW
CFLAGS_hisi_ct1105_pm_thermal.o += $(ct1105_locked_flags)
CFLAGS_ct1105_cpu_pwm.o += $(ct1105_locked_flags)
endif
