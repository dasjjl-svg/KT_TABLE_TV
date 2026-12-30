/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_CPU_GUARD_H
#define CT1105_CPU_GUARD_H

#include "ct1105_cpu_sense.h"

enum ct1105_temp_step {
	CT_STEP_NONE,
	CT_STEP_PREPARE,
	CT_STEP_RECHECK,
	CT_STEP_BEFORE_MUX,
	CT_STEP_AFTER_MUX,
	CT_STEP_AFTER_LOWER,
	CT_STEP_WATCH,
};

struct ct1105_temp_event {
	u64 seq;
	u32 from_khz, to_khz;
	enum ct1105_temp_step step;
	struct ct1105_temp_sample sample;
	int sensor_errno;
};

struct ct1105_temp_guard {
	struct ct1105_temp_event recent, last_failure, last_defer;
	u64 readings[CT_TEMP_REASON_COUNT];
	u64 deferrals[CT_TEMP_REASON_COUNT];
	u64 failures, before, after, rechecks, recovered;
	bool hot, needs_recheck;
	bool recheck_ok;
	u64 pending_errors, resolved_errors;
	struct ct1105_sensor_log sensor;
	u64 confirmations, confirmed, confirm_seq;
	u32 confirm_from, confirm_to;
	enum ct1105_temp_step confirm_step;
	struct ct1105_adc_confirmation last_confirm;
	u64 shifted, settled, post_checks, post_confirmed;
	bool post_ready;
};

/* Never extend a recheck or delay a cooling mux. Post-mux confirmation
 * requires clean prepare and before-mux reads in this very request.
 */
static inline bool ct1105_can_confirm(const struct ct1105_temp_guard *g,
				       enum ct1105_temp_step step, u32 from, u32 to)
{
	const struct ct1105_temp_event *e = &g->recent;

	if (to == from || g->hot || g->needs_recheck || g->pending_errors)
		return false;
	if (step == CT_STEP_PREPARE)
		return to > from;
	if (e->from_khz != from || e->to_khz != to || e->seq == g->confirm_seq ||
	    e->sensor_errno || e->sample.reason != CT_TEMP_OK ||
	    e->sample.mc <= 30000 || e->sample.mc >= 75000)
		return false;
	if (step == CT_STEP_BEFORE_MUX)
		return to > from && e->step == CT_STEP_PREPARE;
	return step == CT_STEP_AFTER_MUX && e->step == CT_STEP_BEFORE_MUX &&
	       g->post_ready;
}

static inline void ct1105_record_confirm(struct ct1105_temp_guard *g,
					 enum ct1105_temp_step step, u32 from, u32 to,
					 const struct ct1105_adc_confirmation *check)
{
	if (check->result == CT_CONFIRM_NONE)
		return;
	g->confirmations++;
	g->confirmed += check->result == CT_CONFIRM_OK;
	if (check->shifted) {
		g->shifted++;
		g->settled += check->result == CT_CONFIRM_OK;
	}
	if (step == CT_STEP_AFTER_MUX) {
		g->post_checks++;
		g->post_confirmed += check->result == CT_CONFIRM_OK;
	}
	g->confirm_seq = g->recent.seq + 1;
	g->confirm_step = step;
	g->confirm_from = from;
	g->confirm_to = to;
	g->last_confirm = *check;
}

/* Only the CPUFreq mutex owner calls these helpers or publishes a snapshot.
 * A bad reading is never retried into success within the failed upclock.
 * Downclocks remain available, even while a fault is pending.
 */
static inline bool ct1105_guard_read(struct ct1105_temp_guard *g,
				     enum ct1105_temp_step step, u32 from, u32 to,
				     struct ct1105_temp_sample s, int err)
{
	struct ct1105_temp_event *e = &g->recent;

	/* Record the clean PREPARE -> BEFORE_MUX edge before replacing recent.
	 * A confirmation at either end consumes the entire request's budget.
	 */
	g->post_ready = step == CT_STEP_BEFORE_MUX && e->step == CT_STEP_PREPARE &&
		e->from_khz == from && e->to_khz == to &&
		e->seq != g->confirm_seq && !e->sensor_errno &&
		e->sample.reason == CT_TEMP_OK &&
		e->sample.mc > 30000 && e->sample.mc < 75000;
	ct1105_sensor_record(&g->sensor, &s, err);
	/* Bind recovery to the same rising request through all four steps. */
	if (step == CT_STEP_RECHECK)
		g->recheck_ok = g->needs_recheck && to > from &&
			e->step == CT_STEP_PREPARE && !e->sensor_errno &&
			e->sample.reason == CT_TEMP_OK &&
			e->from_khz == from && e->to_khz == to;
	else if (g->recheck_ok)
		g->recheck_ok = e->from_khz == from && e->to_khz == to &&
			((step == CT_STEP_BEFORE_MUX && e->step == CT_STEP_RECHECK) ||
			 (step == CT_STEP_AFTER_MUX && e->step == CT_STEP_BEFORE_MUX));
	if (err) {
		g->failures++;
		g->pending_errors++;
		g->needs_recheck = true;
		/* A torn pair cannot clear a trip. A hot half is a warning,
		 * never a valid sample for an upclock.
		 */
		if (s.diff.hot)
			g->hot = true;
	} else if (s.mc >= CT1105_HOT_MC) {
		g->hot = true;
		s.reason = CT_TEMP_HOT;
	} else if (g->hot && s.mc >= CT1105_RELEASE_MC) {
		s.reason = CT_TEMP_HYSTERESIS;
	} else {
		g->hot = false;
	}

	if (err || g->hot)
		g->recheck_ok = false;

	*e = (struct ct1105_temp_event){
		.seq = e->seq + 1, .from_khz = from, .to_khz = to,
		.step = step, .sample = s, .sensor_errno = err,
	};
	g->readings[s.reason]++;
	if (err)
		g->last_failure = *e;
	return !err && !g->hot;
}

/* Record only a completed, safe veto. PWM/clock errors stay hard faults. */
static inline void ct1105_guard_deferred(struct ct1105_temp_guard *g, bool switched)
{
	g->last_defer = g->recent;
	g->deferrals[g->recent.sample.reason]++;
	if (switched)
		g->after++;
	else
		g->before++;
}

static inline void ct1105_guard_done(struct ct1105_temp_guard *g, u32 from, u32 to)
{
	if (to > from && g->needs_recheck && g->recheck_ok && !g->hot &&
	    g->recent.step == CT_STEP_AFTER_MUX && !g->recent.sensor_errno &&
	    g->recent.from_khz == from && g->recent.to_khz == to) {
		g->needs_recheck = false;
		g->recovered++;
		g->resolved_errors += g->pending_errors;
		g->pending_errors = 0;
	}
	g->recheck_ok = false;
}
#endif
