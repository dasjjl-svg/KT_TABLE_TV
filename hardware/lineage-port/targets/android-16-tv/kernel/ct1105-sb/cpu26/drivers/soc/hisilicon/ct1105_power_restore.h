/* SPDX-License-Identifier: GPL-2.0-only */
/* CT1105 resume sequencing model. No MMIO, OPP tables or regulator provider. */
#ifndef CT1105_POWER_RESTORE_H
#define CT1105_POWER_RESTORE_H

#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/stddef.h>
#else
#include <errno.h>
#include <stddef.h>
#endif

/* A snapshot belongs to one sleep transaction under exclusive control.
 * CPU references are ordered levels, never raw PWM duty counts. Other
 * references are opaque IDs from one validated provider. Zero is unknown.
 */
struct ct1105_power_plan {
	unsigned int cpu, clock, core;
	unsigned int poll_budget;
	unsigned int verified;
};

enum ct1105_power_proof {
	CT_PWR_EARLY_BOOT_SAFE  = 1U << 0,
	CT_PWR_OWNERS_HELD      = 1U << 1,
	CT_PWR_SNAPSHOT_VALID   = 1U << 2,
	CT_PWR_TRANSITIONS_SAFE = 1U << 3,
	CT_PWR_CORE_GPU_SAFE    = 1U << 4,
	CT_PWR_THERMAL_SAFE     = 1U << 5,
	CT_PWR_READBACK_VALID   = 1U << 6,
	CT_PWR_ALL              = (1U << 7) - 1,
};

enum ct1105_power_step {
	CT_PWR_CHECK,
	CT_PWR_SAMPLE_CPU,
	CT_PWR_CPU,
	CT_PWR_PLL,
	CT_PWR_BUSY,
	CT_PWR_DELAY_US,
	CT_PWR_HPM,
	CT_PWR_VERIFY_CPU,
	CT_PWR_VERIFY_CLOCK,
	CT_PWR_CORE,
	CT_PWR_VERIFY_CORE,
	CT_PWR_VERIFY_GROUP,
	CT_PWR_DONE,
};

/* SAMPLE_CPU and BUSY must return an observation through out. Other steps
 * must return 0 only after success. VERIFY_CLOCK covers the actual applied
 * frequency and mux. VERIFY_CORE includes every coupled consumer. Neither
 * a request echo nor the disappearance of PLL busy is confirmation.
 */
struct ct1105_power_io {
	void *context;
	int (*step)(void *context, enum ct1105_power_step op, unsigned int arg,
		    unsigned int *out);
};

struct ct1105_power_result {
	enum ct1105_power_step last;
	unsigned int started;
	unsigned int polls;
	int fault;
};

static inline int ct1105_power_check(const struct ct1105_power_plan *p)
{
	if (!p || !p->cpu || !p->clock || !p->core ||
	    !p->poll_budget || p->poll_budget > 64)
		return -EINVAL;
	return p->verified == CT_PWR_ALL ? 0 : -EOPNOTSUPP;
}

/* Model of the deferred, sleepable Linux restore only. The early firmware
 * state must already be safe for executing Linux. Never retry a partial
 * sequence or guess a rollback voltage. Keep other clients stopped on error.
 */
static inline int ct1105_power_restore(const struct ct1105_power_plan *plan,
				       const struct ct1105_power_io *io,
				       struct ct1105_power_result *r)
{
	struct ct1105_power_plan p;
	unsigned int level, busy, i;
	int ret;

	if (!r || !io || !io->step)
		return -EINVAL;
	if (r->started || r->fault)
		return -EBUSY;
	r->started = 1;
	r->last = CT_PWR_CHECK;
	ret = ct1105_power_check(plan);
	if (ret)
		goto fail;
	p = *plan;
#define CT_PWR_STEP(op, arg, out) do {					\
	r->last = (op);							\
	ret = io->step(io->context, (op), (arg), (out));			\
	if (ret)								\
		goto fail;						\
} while (0)
	CT_PWR_STEP(CT_PWR_CHECK, 0, NULL);
	level = 0;
	CT_PWR_STEP(CT_PWR_SAMPLE_CPU, 0, &level);
	if (!level) {
		ret = -EIO;
		goto fail;
	}
	if (level <= p.cpu) {
		CT_PWR_STEP(CT_PWR_CPU, p.cpu, NULL);
		for (i = 0; i < 15; ++i)
			CT_PWR_STEP(CT_PWR_DELAY_US, 1000, NULL);
		CT_PWR_STEP(CT_PWR_VERIFY_CPU, p.cpu, NULL);
	}

	CT_PWR_STEP(CT_PWR_PLL, p.clock, NULL);
	for (;;) {
		busy = 2;
		CT_PWR_STEP(CT_PWR_BUSY, 0, &busy);
		++r->polls;
		if (!busy)
			break;
		if (busy != 1 || r->polls >= p.poll_budget) {
			ret = busy == 1 ? -ETIMEDOUT : -EIO;
			goto fail;
		}
		CT_PWR_STEP(CT_PWR_DELAY_US, 10, NULL);
	}
	CT_PWR_STEP(CT_PWR_HPM, p.clock, NULL);
	if (level > p.cpu) {
		for (i = 0; i < 15; ++i)
			CT_PWR_STEP(CT_PWR_DELAY_US, 1000, NULL);
	}
	CT_PWR_STEP(CT_PWR_VERIFY_CLOCK, p.clock, NULL);
	if (level > p.cpu) {
		CT_PWR_STEP(CT_PWR_CPU, p.cpu, NULL);
		CT_PWR_STEP(CT_PWR_VERIFY_CPU, p.cpu, NULL);
	}
	CT_PWR_STEP(CT_PWR_CORE, p.core, NULL);
	CT_PWR_STEP(CT_PWR_VERIFY_CORE, p.core, NULL);
	CT_PWR_STEP(CT_PWR_VERIFY_GROUP, 0, NULL);
#undef CT_PWR_STEP
	r->last = CT_PWR_DONE;
	return 0;

fail:
	r->fault = ret < 0 ? ret : -EIO;
	return r->fault;
}
#endif
