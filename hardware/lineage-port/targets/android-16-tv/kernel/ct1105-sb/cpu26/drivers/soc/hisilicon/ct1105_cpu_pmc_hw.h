/* SPDX-License-Identifier: GPL-2.0-only */
/* C01 CPU rail. The thermal device owns both mappings and outlives its child. */
#ifndef CT1105_CPU_PMC_HW_H
#define CT1105_CPU_PMC_HW_H

#include "ct1105_cpu_link.h"
#include "ct1105_cpu_temp.h"
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/ktime.h>
#include <linux/mutex.h>
#include <linux/timekeeping.h>

#define CT1105_PMC6_OFFSET	0x018U
#define CT1105_TS_CTRL		0x028U
#define CT1105_TS_ADC		0x030U
#define CT1105_TS_TRIM		0x0ecU
#define CT1105_TS_START_NS	2000000ULL

struct ct1105_pwm_inputs {
	void __iomem *pmc_base;
	void __iomem *sysctrl_base;
	struct mutex *sensor_lock;
};

struct device;
bool ct1105_tsensor_owns(struct device *parent, const struct ct1105_pwm_inputs *in);

/* All register reads of an acquisition run under the sensor mutex.
 * It serializes software, not PMC.
 */
struct ct1105_capture {
	u64 start, last;
	u32 ctrl, trim;
	u32 first[4], second[4];
	int first_mc, second_mc;
};

struct ct1105_zone_log {
	struct ct1105_sensor_log sensor;
	u64 calls, arm_errors, retries, recovered, failed;
	int last_errno;
};

static inline int ct1105_adc_compare(const u32 a[4], const u32 b[4],
				    u32 ctrl, u32 trim, struct ct1105_temp_sample *s,
				    struct ct1105_capture *c)
{
	struct ct1105_temp_sample other;
	struct ct1105_adc_diff diff = {};
	int i, first = -1, left, right;

	for (i = 0; i < 4; i++) {
		u32 bits = a[i] ^ b[i];

		if (!bits)
			continue;
		if (first < 0)
			first = i;
		diff.words |= 1U << i;
		if (bits & ~0x03ff03ffU)
			diff.other |= 1U << i;
	}
	left = ct1105_decode_temp(ctrl, a, trim, s);
	if (first < 0)
		return left;

	/* Decode both candidates only to reject invalid data or retain a hot
	 * warning. Neither a midpoint nor either half can be returned as valid.
	 */
	right = ct1105_decode_temp(ctrl, b, trim, &other);
	for (i = 0; i < 8; i++) {
		unsigned int shift = 16 * (i % 2);
		u32 x = (a[i / 2] >> shift) & 0x3ffU;
		u32 y = (b[i / 2] >> shift) & 0x3ffU;
		u32 delta = x > y ? x - y : y - x;

		if (delta)
			diff.lanes |= 1U << i;
		if (delta > diff.max_delta)
			diff.max_delta = delta;
	}
	diff.hot = (!left && s->mc >= CT1105_HOT_MC) ||
		   (!right && other.mc >= CT1105_HOT_MC);
	diff.near_hot = (!left && s->mc >= CT1105_RELEASE_MC) ||
			(!right && other.mc >= CT1105_RELEASE_MC);
	if (!left && right)
		*s = other;
	if (!left && !right) {
		c->first_mc = s->mc;
		c->second_mc = other.mc;
		ct1105_temp_fail(s, CT_TEMP_ADC_CHANGED, first, -EAGAIN);
	}
	s->diff = diff;
	return left ?: right ?: -EAGAIN;
}

static inline int ct1105_pair_locked(struct ct1105_pwm_inputs *in,
				      struct ct1105_temp_sample *s,
				      struct ct1105_capture *c, bool retry)
{
	u32 ctrl, trim, ctrl_end, trim_end;
	u32 *a = c->first, *b = c->second;
	u64 start = ktime_get_ns(), end;
	int i;

	if (retry) {
		if (start < c->last)
			return ct1105_temp_fail(s, CT_TEMP_TIME_BACK, -1, -EAGAIN);
		if (start - c->start >= CT1105_SAMPLE_TTL_NS)
			return ct1105_temp_fail(s, CT_TEMP_EXPIRED, -1, -EAGAIN);
	} else {
		c->start = start;
	}
	ctrl = readl(in->pmc_base + CT1105_TS_CTRL);
	trim = readl(in->sysctrl_base + CT1105_TS_TRIM);
	for (i = 0; i < 4; i++)
		a[i] = readl(in->pmc_base + CT1105_TS_ADC + i * 4);
	for (i = 0; i < 4; i++)
		b[i] = readl(in->pmc_base + CT1105_TS_ADC + i * 4);
	trim_end = readl(in->sysctrl_base + CT1105_TS_TRIM);
	ctrl_end = readl(in->pmc_base + CT1105_TS_CTRL);
	end = ktime_get_ns();
	c->last = end;
	if (end < start)
		return ct1105_temp_fail(s, CT_TEMP_TIME_BACK, -1, -EAGAIN);
	if (end - c->start >= CT1105_SAMPLE_TTL_NS)
		return ct1105_temp_fail(s, CT_TEMP_EXPIRED, -1, -EAGAIN);
	if (ctrl != ctrl_end || (retry && ctrl != c->ctrl))
		return ct1105_temp_fail(s, CT_TEMP_CTRL_CHANGED, -1, -EAGAIN);
	if (trim != trim_end || (retry && trim != c->trim))
		return ct1105_temp_fail(s, CT_TEMP_TRIM_CHANGED, -1, -EAGAIN);
	c->ctrl = ctrl;
	c->trim = trim;
	return ct1105_adc_compare(a, b, ctrl, trim, s, c);
}

/* Compare the two endpoints of a coherent C=D against BOTH A and B.
 * Two one-code changes in the same direction must never walk the band.
 * Non-payload bits must be identical across the entire acquisition.
 */
static inline void ct1105_adc_span(const struct ct1105_capture *ab,
				   const u32 cd[4], struct ct1105_adc_confirmation *c)
{
	int i;

	for (i = 0; i < 8; i++) {
		unsigned int word = i / 2, shift = (i % 2) * 16;
		u32 a = (ab->first[word] >> shift) & 0x3ffU;
		u32 b = (ab->second[word] >> shift) & 0x3ffU;
		u32 d = (cd[word] >> shift) & 0x3ffU;
		u32 ac = a > d ? a - d : d - a;
		u32 bc = b > d ? b - d : d - b;

		if (ac > c->max_ac)
			c->max_ac = ac;
		if (bc > c->max_bc)
			c->max_bc = bc;
		if (bc)
			c->bc_lanes |= 1U << i;
		if (ab->second[word] != cd[word])
			c->bc_words |= 1U << word;
		if ((ab->second[word] ^ cd[word]) & ~0x03ff03ffU)
			c->bc_other |= 1U << word;
	}
}

/* A != B is never itself usable. Normally require B=C=D. Only the last
 * pre-mux check on a rising request may instead accept C=D=E=F, still
 * within the original one-code envelope, control/trim epoch and deadline.
 */
static inline int ct1105_confirm_locked(struct ct1105_pwm_inputs *in,
				       struct ct1105_temp_sample *s,
				       const struct ct1105_capture *first,
				       struct ct1105_adc_confirmation *check)
{
	struct ct1105_capture next = *first;
	struct ct1105_temp_sample fresh;
	bool allow_shift = check->allow_shift;
	int i, ret;

	if (ct1105_pmc6_writable() || !s->diff.lanes || s->diff.other ||
	    s->diff.max_delta != 1 || s->diff.near_hot || s->diff.hot ||
	    first->first_mc <= 30000 || first->second_mc <= 30000 ||
	    first->first_mc >= 75000 || first->second_mc >= 75000 ||
	    first->last - first->start >= CT1105_CONFIRM_NS)
		return -EAGAIN;

	*check = (struct ct1105_adc_confirmation) {
		.initial = s->diff, .first_mc = first->first_mc,
		.allow_shift = allow_shift,
		.second_mc = first->second_mc, .result = CT_CONFIRM_INVALID,
	};
	ret = ct1105_pair_locked(in, &fresh, &next, true);
	if (next.last >= first->start)
		check->elapsed_ns = next.last - first->start;
	if (ret) {
		*s = fresh;
		return ret;
	}
	/* A coherent hot result on the extra pass must still latch the trip. */
	s->diff.hot = fresh.mc >= CT1105_HOT_MC;
	s->diff.near_hot = fresh.mc >= CT1105_RELEASE_MC;
	if (check->elapsed_ns >= CT1105_CONFIRM_NS) {
		check->result = CT_CONFIRM_LATE;
		return -EAGAIN;
	}
	check->fresh_mc = fresh.mc;
	ct1105_adc_span(first, next.second, check);
	if (check->bc_words) {
		u32 cd[4];

		check->result = CT_CONFIRM_MOVED;
		if (!allow_shift || check->bc_other || check->max_bc != 1 ||
		    check->max_ac > 1 || fresh.mc <= 30000 || fresh.mc >= 75000)
			return -EAGAIN;
		for (i = 0; i < 4; i++)
			cd[i] = next.second[i];
		check->shifted = true;
		ret = ct1105_pair_locked(in, &fresh, &next, true);
		if (next.last >= first->start)
			check->elapsed_ns = next.last - first->start;
		if (ret) {
			check->result = CT_CONFIRM_INVALID;
			*s = fresh;
			return ret;
		}
		s->diff.hot = fresh.mc >= CT1105_HOT_MC;
		s->diff.near_hot = fresh.mc >= CT1105_RELEASE_MC;
		if (check->elapsed_ns >= CT1105_CONFIRM_NS) {
			check->result = CT_CONFIRM_LATE;
			return -EAGAIN;
		}
		for (i = 0; i < 4; i++)
			if (next.second[i] != cd[i])
				return -EAGAIN;
	}
	check->result = CT_CONFIRM_OK;
	*s = fresh;
	return 0;
}

/* No arming, delays, cached zone value or power writes in this path. */
static inline int ct1105_hw_temp_checked(struct ct1105_pwm_inputs *in,
					 struct ct1105_temp_sample *s,
					 struct ct1105_adc_confirmation *check)
{
	struct ct1105_capture capture = {};
	int ret;

	if (!s)
		return -EINVAL;
	if (!in || !in->pmc_base || !in->sysctrl_base || !in->sensor_lock)
		return ct1105_temp_fail(s, CT_TEMP_NO_SENSOR, -1, -EINVAL);
	mutex_lock(in->sensor_lock);
	ret = ct1105_pair_locked(in, s, &capture, false);
	if (check && ret == -EAGAIN && s->reason == CT_TEMP_ADC_CHANGED)
		ret = ct1105_confirm_locked(in, s, &capture, check);
	mutex_unlock(in->sensor_lock);
	return ret;
}

static inline int ct1105_hw_temp_sample(struct ct1105_pwm_inputs *in,
					struct ct1105_temp_sample *s)
{
	return ct1105_hw_temp_checked(in, s, NULL);
}

/* Thermal framework only. Discard the entire pair and try once more only
 * for a pure ADC payload delta between two plausible, cool candidates.
 * Bound the total window across both pairs. A coherent hot result must
 * reach the thermal core. Failure never overwrites the caller's output.
 */
static inline int ct1105_zone_read_locked(struct ct1105_pwm_inputs *in,
					   struct ct1105_zone_log *log, int *mc)
{
	struct ct1105_temp_sample s;
	struct ct1105_capture capture;
	int ret;

	ret = ct1105_pair_locked(in, &s, &capture, false);
	ct1105_sensor_record(&log->sensor, &s, ret);
	if (ret == -EAGAIN && s.reason == CT_TEMP_ADC_CHANGED &&
	    s.diff.lanes && !s.diff.other && !s.diff.near_hot) {
		log->retries++;
		ret = ct1105_pair_locked(in, &s, &capture, true);
		ct1105_sensor_record(&log->sensor, &s, ret);
		if (!ret)
			log->recovered++;
	}
	if (!ret)
		*mc = s.mc;
	return ret;
}

static inline u32 ct1105_hw_read(const volatile struct ct1105_pwm_inputs *in)
{
	return readl(in->pmc_base + CT1105_PMC6_OFFSET);
}

static inline bool ct1105_pmc_matches(const volatile struct ct1105_pwm_inputs *in, u32 raw)
{
	return ct1105_hw_read(in) == raw && ct1105_hw_read(in) == raw;
}

static inline void ct1105_pwm_discard(volatile struct ct1105_pwm_inputs *in)
{
	/* No queued replies or simulated state in this backend. */
	(void)in;
}

static inline int ct1105_pwm_commit(volatile struct ct1105_pwm_state *s, u32 raw,
				    volatile struct ct1105_pwm_inputs *in, bool restore)
{
	/* No commit path, including error handling and PM resume. */
	return -EPERM;
}
#endif
