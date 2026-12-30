/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_CPU_PWM_H
#define CT1105_CPU_PWM_H

#if !defined(CT1105_CPU_PMC_HW) || defined(CT1105_CPU_PMC_RAM) || \
    !defined(CT1105_CPU_PWM_DRY_RUN) || !defined(CT1105_CPU_DVFS_LINK_TEST)
#error "CPU17 is for the voltage-locked C01 profile only"
#endif

/* CPU PMC6 only. The other PWM channels are not part of this interface. */
#define CT1105_PMC6_PHYS	0xf8a23018UL
#define CT1105_PWM_PERIOD	201U
#define CT1105_PWM_MIN_UV	650000U
#define CT1105_PWM_STEP_UV	2500U
#define CT1105_PWM_BOOT		0x000100c9U
#define CT1105_PWM_SETTLE_US	10000U

/* Linux selectors are dense policy indices, not hardware duty counts. */
static const unsigned int ct1105_pwm_uv[] = { 1000000, 1050000, 1150000 };
#define CT1105_PWM_COUNT (sizeof(ct1105_pwm_uv) / sizeof(ct1105_pwm_uv[0]))

static inline int ct1105_pwm_decode(u32 word)
{
	u32 duty = word >> 16;

	if ((word & 0xffffU) != CT1105_PWM_PERIOD || !duty || duty > CT1105_PWM_PERIOD)
		return -EIO;
	return CT1105_PWM_MIN_UV + (CT1105_PWM_PERIOD - duty) * CT1105_PWM_STEP_UV;
}

static inline int ct1105_pwm_encode(u32 uv, u32 *word)
{
	u32 delta;

	if (uv < CT1105_PWM_MIN_UV)
		return -EINVAL;
	delta = uv - CT1105_PWM_MIN_UV;
	if (delta % CT1105_PWM_STEP_UV || delta / CT1105_PWM_STEP_UV >= CT1105_PWM_PERIOD)
		return -EINVAL;
	*word = ((CT1105_PWM_PERIOD - delta / CT1105_PWM_STEP_UV) << 16) |
		CT1105_PWM_PERIOD;
	return 0;
}

static inline int ct1105_pwm_selector(int uv)
{
	unsigned int i;

	if (uv < 0)
		return uv;
	for (i = 0; i < CT1105_PWM_COUNT; i++)
		if (ct1105_pwm_uv[i] == (u32)uv)
			return i;
	return -EINVAL;
}

struct ct1105_pwm_state {
	u32 boot_raw;
	u32 confirmed_raw;	/* Zero means unknown, including a failed write. */
	u32 requested_raw;
	int fault;		/* First failure survives successful recovery. */
	int restore_error;
};

static inline int ct1105_pwm_capture(volatile struct ct1105_pwm_state *s,
				     u32 first, u32 second)
{
	if (s->boot_raw || s->confirmed_raw || s->requested_raw || s->fault)
		return -EBUSY;
	if (first != second || first != CT1105_PWM_BOOT)
		return -EIO;
	s->boot_raw = first;
	s->confirmed_raw = first;
	return 0;
}

#if defined(CT1105_CPU_PMC_HW) && !defined(CT1105_CPU_PWM_DRY_RUN)
#error "C01 PMC requires the locked CPU DVFS test configuration"
#endif
#if defined(CT1105_CPU_PMC_RAM) && !defined(CT1105_CPU_PWM_DRY_RUN)
#error "The RAM PMC requires the test regulator"
#endif
#ifdef CT1105_CPU_PWM_DRY_RUN
#ifdef CT1105_CPU_PMC_HW
#include "ct1105_cpu_pmc_hw.h"
#elif defined(CT1105_CPU_PMC_RAM)
#include "ct1105_cpu_pmc_ram.h"
#else
/*
 * One independent reply per operation. The only command destination is a
 * word in RAM. No device pointer, I/O callback or physical write exists.
 * The caller serializes the rail with the CPUFreq or provider mutex.
 */
struct ct1105_pwm_reply {
	u32 first;
	u32 second;
	u32 elapsed_us;
};

struct ct1105_pwm_inputs {
	u32 boot_first;
	u32 boot_second;
	struct ct1105_pwm_reply change;
	struct ct1105_pwm_reply restore;
};

static inline void ct1105_pwm_discard(volatile struct ct1105_pwm_inputs *in)
{
	in->boot_first = 0;
	in->boot_second = 0;
	in->change = (struct ct1105_pwm_reply){};
	in->restore = (struct ct1105_pwm_reply){};
}

static inline int ct1105_pwm_commit(volatile struct ct1105_pwm_state *s, u32 raw,
				    volatile struct ct1105_pwm_inputs *in, bool restore)
{
	volatile struct ct1105_pwm_reply *reply = restore ? &in->restore : &in->change;

	s->confirmed_raw = 0;
	s->requested_raw = raw;
	if (reply->elapsed_us < CT1105_PWM_SETTLE_US)
		return -ETIMEDOUT;
	if (reply->first != raw || reply->second != raw)
		return -EIO;
	s->confirmed_raw = raw;
	return 0;
}
#endif

/* One observation pair, never a second attempt after a failed comparison.
 * Called with the provider lock held. A PM resume may invalidate the cache,
 * but must not clear a previous integrity failure or a pending transaction.
 */
static inline int ct1105_pwm_locked_check(volatile struct ct1105_pwm_state *s,
					  volatile struct ct1105_pwm_inputs *in,
					  bool refresh)
{
	int ret = s->restore_error;

	if (!ret && (!in || !in->pmc_base || s->boot_raw != CT1105_PWM_BOOT ||
		     s->requested_raw || ct1105_pmc6_writable() ||
		     (s->confirmed_raw != CT1105_PWM_BOOT && (!refresh || s->confirmed_raw))))
		ret = -EPERM;
	if (!ret && !ct1105_pmc_matches(in, CT1105_PWM_BOOT))
		ret = -EIO;
	if (ret) {
		s->confirmed_raw = 0;
		s->restore_error = ret;
		if (!s->fault)
			s->fault = ret;
	} else {
		s->confirmed_raw = CT1105_PWM_BOOT;
	}
	return ret;
}

static inline int ct1105_pwm_restore(volatile struct ct1105_pwm_state *s,
				     volatile struct ct1105_pwm_inputs *in)
{
	int ret = ct1105_pwm_locked_check(s, in, true);

	ct1105_pwm_discard(in);
	return ret;
}

/* A clock failure may occur without a voltage request in this transition. */
static inline void ct1105_pwm_abort(volatile struct ct1105_pwm_state *s,
				    volatile struct ct1105_pwm_inputs *in, int err)
{
	if (!s->fault) {
		s->fault = err;
		ct1105_pwm_restore(s, in);
	} else {
		ct1105_pwm_discard(in);
	}
}

static inline int ct1105_pwm_set_sel(volatile struct ct1105_pwm_state *s,
				    volatile struct ct1105_pwm_inputs *in, int sel)
{
	u32 raw;
	int ret = s->fault;

	if (ret || sel < 0 || (unsigned int)sel >= CT1105_PWM_COUNT) {
		ct1105_pwm_discard(in);
		return ret ? ret : -EINVAL;
	}
#if defined(CT1105_CPU_PMC_RAM) || defined(CT1105_CPU_PMC_HW)
	if (!ct1105_pmc_matches(in, s->confirmed_raw))
		s->confirmed_raw = 0;
#endif
	if (s->boot_raw != CT1105_PWM_BOOT ||
	    ct1105_pwm_selector(ct1105_pwm_decode(s->confirmed_raw)) < 0) {
		ret = -EIO;
	} else {
		ret = ct1105_pwm_encode(ct1105_pwm_uv[sel], &raw);
		if (!ret && raw != s->confirmed_raw)
			ret = ct1105_pwm_commit(s, raw, in, false);
	}
	if (ret)
		ct1105_pwm_abort(s, in, ret);
#if !defined(CT1105_CPU_PMC_RAM) && !defined(CT1105_CPU_PMC_HW)
	/* Keep the independent restore reply until the clock result is known. */
	in->change = (struct ct1105_pwm_reply){};
#endif
	return ret;
}
#endif
#endif
