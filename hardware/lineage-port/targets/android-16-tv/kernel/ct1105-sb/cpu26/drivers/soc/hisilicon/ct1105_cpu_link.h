/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_CPU_LINK_H
#define CT1105_CPU_LINK_H

#if !defined(CT1105_CPU_DVFS_LINK_TEST) || !defined(CT1105_CPU_PWM_DRY_RUN) || \
    !defined(CT1105_CPU_DVFS_DRY_RUN)
#error "The CT1105 CPU link requires both dry-run drivers"
#endif

#include <linux/regulator/consumer.h>

#if defined(CT1105_CPU_PMC_HW) && defined(CT1105_CPU_PMC_RAM)
#error "The C01 PMC and RAM providers are mutually exclusive"
#endif

#ifdef CT1105_CPU_PMC_HW
/* Source-level interlock. No Kconfig, command line, module or DT switch. */
static inline bool ct1105_pmc6_writable(void)
{
	return false;
}

#define CT1105_CPU_SUPPLY "ct1105-vcpu-c01"
#define CT1105_PWM_CHILD "ct1105-cpu-pwm-c01"
#else
#define CT1105_CPU_SUPPLY "ct1105-vcpu-sim"
#endif

struct ct1105_pwm_status {
	unsigned int uv;	/* Zero if unavailable or unconfirmed. */
	int fault;		/* Persistent provider failure, never a PM interlock. */
};

/* Success pins the provider through clock polling. Failure returns its final state. */
int ct1105_pwm_acquire(struct regulator **supply, struct ct1105_pwm_status *status);
struct ct1105_pwm_status ct1105_pwm_idle(void);
int ct1105_pwm_safe_boot(void);
#include "ct1105_cpu_sense.h"
int ct1105_pwm_temperature(struct ct1105_temp_sample *s,
			    struct ct1105_adc_confirmation *check);
int ct1105_pwm_expect(unsigned int uv);
int ct1105_pwm_verify_uv(int uv);
unsigned int ct1105_pwm_release(struct regulator *supply, int error);
void ct1105_pwm_reject(void);
#endif
