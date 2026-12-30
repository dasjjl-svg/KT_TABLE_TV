/* SPDX-License-Identifier: GPL-2.0 */
/* CT1105-SB C01 CPU DVFS test control. No physical voltage I/O. */
#ifndef CT1105_CPU_DVFS_H
#define CT1105_CPU_DVFS_H

#if !defined(CT1105_CPU_PMC_HW) || defined(CT1105_CPU_PMC_RAM) || \
    !defined(CT1105_CPU_DVFS_LINK_TEST) || !defined(CT1105_CPU_PWM_DRY_RUN)
#error "The C01 integrated CPU profile requires its locked sensor child"
#endif
#include "ct1105_cpu_settle.h"
#include "ct1105_cpu_guard.h"

#define CT1105_C01_BOOT_PWM	0x000100c9U /* Archived PMC6 setpoint */
#define CT1105_C01_BOOT_UV	1150000U
#define CT1105_DVFS_SETTLE_US	10000U /* Simulated budget only */

enum ct1105_dvfs_phase {
	CT1105_DVFS_CHECK,
	CT1105_DVFS_RAISE,
	CT1105_DVFS_CLOCK,
	CT1105_DVFS_LOWER,
	CT1105_DVFS_DONE,
	CT1105_DVFS_BLOCKED,
	CT1105_DVFS_DEFERRED,
};

/*
 * Fixture inputs are supplied by the offline harness only. The explicit
 * voltage acknowledgement and elapsed time are simulated, never sensed.
 * The fixture is inaccessible through any kernel userspace interface.
 */
struct ct1105_dvfs_model {
	u32 boot_pwm;
	int temp_mc;
	u32 temp_valid;
	u32 ack_uv;
	u32 elapsed_us;
	/* Only the virtual setpoint persists across successful transitions. */
	u32 virtual_uv;
	u32 from_khz;
	u32 to_khz;
	u32 target_uv;
	u32 phase;
	int error;
#ifdef CT1105_CPU_PMC_HW
	u32 nominal_uv; /* Separate policy intent from the locked setpoint. */
	struct ct1105_settle_result checked;
	u32 initial_uv;
#endif
};

/* Make the state transitions observable in the offline ARM64 emulator. */
static volatile struct ct1105_dvfs_model ct1105_dvfs_sim;
static struct ct1105_temp_guard ct1105_guard;

#ifdef CT1105_CPU_DVFS_LINK_TEST
#include "ct1105_cpu_link.h"
#if defined(CT1105_CPU_PMC_RAM) || defined(CT1105_CPU_PMC_HW)
#include <linux/workqueue.h>
static void ct1105_dvfs_watch(struct work_struct *work);
static DECLARE_DELAYED_WORK(ct1105_rail_watch, ct1105_dvfs_watch);
#undef CT1105_TRANSITION_NS
#define CT1105_TRANSITION_NS	10150000U /* 10 ms + timer slack + mux */
#endif

/* Serialized by ct1105_cpufreq_lock. Only the provider holds rail state. */
static struct regulator *ct1105_dvfs_supply;

static void ct1105_dvfs_record(volatile struct ct1105_dvfs_model *m,
			       struct ct1105_pwm_status status)
{
	m->virtual_uv = status.uv;
	if (status.fault && m->phase != CT1105_DVFS_BLOCKED) {
		m->error = status.fault;
		m->phase = CT1105_DVFS_BLOCKED;
	}
}

static void ct1105_dvfs_detach(void)
{
#if defined(CT1105_CPU_PMC_RAM) || defined(CT1105_CPU_PMC_HW)
	/* CPUFreq has already stopped issuing requests. Do not wait under its lock. */
	cancel_delayed_work_sync(&ct1105_rail_watch);
#endif
	mutex_lock(&ct1105_cpufreq_lock);
	ct1105_dvfs_record(&ct1105_dvfs_sim, ct1105_pwm_idle());
	mutex_unlock(&ct1105_cpufreq_lock);
}

static int ct1105_dvfs_read(volatile struct ct1105_dvfs_model *m)
{
	int uv = regulator_get_voltage(ct1105_dvfs_supply);
	int ret = uv < 0 ? uv : ct1105_pwm_verify_uv(uv);

	m->virtual_uv = ret ? 0 : uv;
	return ret;
}

static int ct1105_dvfs_begin(volatile struct ct1105_dvfs_model *m)
{
	/* Acquire already validated the provider's immutable boot snapshot. */
	m->boot_pwm = CT1105_C01_BOOT_PWM;
	return ct1105_dvfs_read(m);
}

static int ct1105_dvfs_request(volatile struct ct1105_dvfs_model *m)
{
	/* Never issue a voltage vote in the integrated kernel. */
	return -EPERM;
}
#elif defined(CT1105_CPU_PWM_DRY_RUN)
#include "ct1105_cpu_pwm.h"

/* A private RAM rail, never a regulator consumer or a second PMC mapping. */
static volatile struct ct1105_pwm_state ct1105_dvfs_pwm;
static volatile struct ct1105_pwm_inputs ct1105_dvfs_replies;

static u32 ct1105_dvfs_confirmed_uv(void)
{
	int uv = ct1105_pwm_decode(ct1105_dvfs_pwm.confirmed_raw);

	return uv < 0 ? 0 : uv;
}

static int ct1105_dvfs_begin(volatile struct ct1105_dvfs_model *m)
{
	int ret;

	if (!ct1105_dvfs_pwm.boot_raw) {
		ret = ct1105_pwm_capture(&ct1105_dvfs_pwm, ct1105_dvfs_replies.boot_first,
					 ct1105_dvfs_replies.boot_second);
		if (ret)
			return ret;
	}
	if (m->boot_pwm != ct1105_dvfs_pwm.boot_raw ||
	    ct1105_dvfs_pwm.boot_raw != CT1105_C01_BOOT_PWM)
		return -EIO;
	m->virtual_uv = ct1105_dvfs_confirmed_uv();
	return ct1105_dvfs_pwm.fault;
}
#endif

static void ct1105_dvfs_end(volatile struct ct1105_dvfs_model *m, int ret)
{
#ifdef CT1105_CPU_DVFS_LINK_TEST
	if (ct1105_dvfs_supply) {
		m->virtual_uv = ct1105_pwm_release(ct1105_dvfs_supply, ret);
		ct1105_dvfs_supply = NULL;
	} else {
		ct1105_pwm_reject();
	}
#elif defined(CT1105_CPU_PWM_DRY_RUN)
	if (ret)
		ct1105_pwm_abort(&ct1105_dvfs_pwm, &ct1105_dvfs_replies, ret);
	else
		ct1105_pwm_discard(&ct1105_dvfs_replies);
	m->virtual_uv = ct1105_dvfs_confirmed_uv();
#endif
	m->ack_uv = 0;
	m->elapsed_us = 0;
}

static int ct1105_dvfs_open(volatile struct ct1105_dvfs_model *m)
{
#ifdef CT1105_CPU_DVFS_LINK_TEST
	struct ct1105_pwm_status status;
#endif

	if (m->phase == CT1105_DVFS_BLOCKED) {
		ct1105_dvfs_end(m, m->error);
		return m->error ?: -EIO;
	}
#ifdef CT1105_CPU_DVFS_LINK_TEST
	m->boot_pwm = 0;
	m->from_khz = 0;
	m->to_khz = 0;
	m->target_uv = 0;
#ifdef CT1105_CPU_PMC_HW
	m->nominal_uv = 0;
	m->initial_uv = 0;
	m->checked = (struct ct1105_settle_result){};
#endif
	m->virtual_uv = 0;
	m->phase = CT1105_DVFS_CHECK;
	m->error = ct1105_pwm_acquire(&ct1105_dvfs_supply, &status);
	if (m->error)
		ct1105_dvfs_record(m, status);
	return m->error;
#else
	return 0;
#endif
}

static int ct1105_dvfs_target_open(volatile struct ct1105_dvfs_model *m, unsigned int index)
{
	int ret = ct1105_dvfs_open(m);

	if (!ret) {
		m->phase = CT1105_DVFS_CHECK;
		m->from_khz = 0;
		m->to_khz = ct1105_freq_table[index].frequency;
		m->target_uv = 0;
	}
	return ret;
}

/* No child yet: retain cooling on the locked profile. Never convert a
 * suspended provider, a latched fault or an unknown mux into permission.
 */
static int ct1105_dvfs_unavailable(volatile struct ct1105_dvfs_model *m,
				    unsigned int index, int error)
{
#ifdef CT1105_CPU_PMC_HW
	u32 reg, from, to = ct1105_freq_table[index].frequency;
	int ret;

	if (error != -ENODEV || m->phase != CT1105_DVFS_CHECK || ct1105_pmc6_writable())
		return error;
	ret = ct1105_cpu_wait_mux(CPU_CLK_ANY_MUX, &reg);
	if (ret)
		return ret;
	from = ct1105_cpu_mux_khz(reg);
	if (!from || !to || to >= from)
		return error;
	m->from_khz = from;
	m->to_khz = to;
	m->temp_valid = 0;
	ret = ct1105_cpu_switch(ct1105_freq_table[index].driver_data, &reg);
	if (ret) {
		m->phase = CT1105_DVFS_BLOCKED;
		m->error = ret;
	}
	return ret;
#else
	return error;
#endif
}

/* Invalid indices never start a transaction or authorize the next one. */
static int ct1105_dvfs_reject(int err)
{
	mutex_lock(&ct1105_cpufreq_lock);
	ct1105_dvfs_end(&ct1105_dvfs_sim, 0);
	mutex_unlock(&ct1105_cpufreq_lock);
	return err;
}

static bool ct1105_dvfs_temp_ok(const volatile struct ct1105_dvfs_model *m)
{
	int temp = m->temp_mc;

	return m->temp_valid == 1 && temp >= -40000 && temp < CT1105_HOT_MC;
}

static bool ct1105_dvfs_sample(volatile struct ct1105_dvfs_model *m,
			       enum ct1105_temp_step step)
{
	struct ct1105_temp_sample s;
	struct ct1105_adc_confirmation check = {
		.allow_shift = step == CT_STEP_BEFORE_MUX,
	};
	bool allow = !ct1105_pmc6_writable() &&
		ct1105_can_confirm(&ct1105_guard, step, m->from_khz, m->to_khz);
	int ret = ct1105_pwm_temperature(&s, allow ? &check : NULL);

	ct1105_record_confirm(&ct1105_guard, step, m->from_khz, m->to_khz, &check);
	m->temp_valid = !ret;
	m->temp_mc = s.mc;
	return ct1105_guard_read(&ct1105_guard, step, m->from_khz, m->to_khz, s, ret);
}

/*
 * KT p18 low OPPs with the SPC060 cold allowance through 800 MHz.
 * Retain the C01 boot setting at 1200 MHz and above. No interpolation
 * at 1350 MHz or substitution of a 1600 MHz OPP for the measured APLL.
 */
static u32 ct1105_dvfs_target_uv(const volatile struct ct1105_dvfs_model *m,
				u32 khz)
{
	if (m->boot_pwm != CT1105_C01_BOOT_PWM)
		return 0;
	switch (khz) {
	case 400000:
	case 600000:
	case 800000:
		if (!ct1105_dvfs_temp_ok(m))
			return CT1105_C01_BOOT_UV;
		return m->temp_mc <= 30000 ? 1050000 : 1000000;
	case 1200000:
	case 1350000:
		return CT1105_C01_BOOT_UV;
	default:
		if (khz > 1375000 && khz <= 1650000 && khz == ct1105_apll_boot_khz)
			return CT1105_C01_BOOT_UV;
		return 0;
	}
}

static u32 ct1105_dvfs_goal(volatile struct ct1105_dvfs_model *m)
{
	u32 nominal = ct1105_dvfs_target_uv(m, m->to_khz);

#ifdef CT1105_CPU_PMC_HW
	m->nominal_uv = nominal;
	/* Unknown OPPs still fail, even at the fixed boot voltage. */
	if (nominal && !ct1105_pmc6_writable())
		return CT1105_C01_BOOT_UV;
#endif
	return nominal;
}

#ifdef CT1105_CPU_DVFS_LINK_TEST
static int ct1105_dvfs_confirm(u32 khz);

/* A thermal veto must not lock out the next cooling request. A failure
 * to recover the boot setting, however, is a hard fault.
 */
static int ct1105_dvfs_veto(volatile struct ct1105_dvfs_model *m, bool switched)
{
	int ret = ct1105_pwm_safe_boot();

	if (ret)
		return ret;
	/* A veto before the mux must still confirm the original clock. After
	 * a switch, account only the selected clock. Polling can span a drift.
	 */
	ret = ct1105_dvfs_confirm(switched ? m->to_khz : m->from_khz);
	if (ret)
		return ret;
	ret = ct1105_pwm_verify_uv(CT1105_C01_BOOT_UV);
	if (ret)
		return ret;
	m->virtual_uv = CT1105_C01_BOOT_UV;
	/* Never classify a voltage-policy mismatch as a temperature veto. */
	if (ct1105_guard.recent.sample.reason == CT_TEMP_OK)
		return -EIO;
	ct1105_guard_deferred(&ct1105_guard, switched);
	m->phase = CT1105_DVFS_DEFERRED;
	m->error = -EAGAIN;
	/* CPUFreq must account for an already completed clock transition. */
	return switched ? 0 : -EAGAIN;
}

static bool ct1105_dvfs_policy_ok(volatile struct ct1105_dvfs_model *m,
				  enum ct1105_temp_step step)
{
	bool safe = ct1105_dvfs_sample(m, step);

	return ct1105_dvfs_goal(m) == m->target_uv &&
	       (m->to_khz <= m->from_khz || safe);
}

/* The regulator may have slept since the first CRG sample. Never replay
 * a stale read-modify-write or switch to an APLL that started tuning.
 */
static int ct1105_dvfs_before_mux(volatile struct ct1105_dvfs_model *m,
				  u32 initial, u32 mux)
{
	u32 reg;
	int ret;

	/* The physical sensor lock may sleep. Do this before final CRG checks. */
	if (!ct1105_dvfs_policy_ok(m, CT_STEP_BEFORE_MUX))
		return ct1105_dvfs_veto(m, false);
	ret = ct1105_cpu_wait_mux(initial & CPU_CLK_SEL_MASK, &reg);
	if (ret)
		return ret;
	if (reg != initial || (!mux && !ct1105_apll_matches_boot()) ||
	    ct1105_pwm_verify_uv(m->virtual_uv))
		return -EIO;
	return 0;
}

static int ct1105_dvfs_confirm(u32 khz)
{
	u32 reg;
	int ret = ct1105_cpu_wait_mux(CPU_CLK_ANY_MUX, &reg);

	if (ret)
		return ret;
	return ct1105_cpu_mux_khz(reg) == khz ? 0 : -EIO;
}
#endif

static int ct1105_dvfs_ack(volatile struct ct1105_dvfs_model *m, u32 phase)
{
	m->phase = phase;
#ifdef CT1105_CPU_DVFS_LINK_TEST
	return ct1105_dvfs_request(m);
#elif defined(CT1105_CPU_PWM_DRY_RUN)
	{
		int ret = ct1105_pwm_set_sel(&ct1105_dvfs_pwm, &ct1105_dvfs_replies,
					     ct1105_pwm_selector(m->target_uv));

		m->virtual_uv = ct1105_dvfs_confirmed_uv();
		return ret;
	}
#else
	if (m->elapsed_us < CT1105_DVFS_SETTLE_US)
		return -ETIMEDOUT;
	if (m->ack_uv != m->target_uv)
		return -EIO;
	m->virtual_uv = m->target_uv;
	return 0;
#endif
}

/* Called under the CPUFreq mutex after the CPU2 preflight. */
static int ct1105_dvfs_prepare(volatile struct ct1105_dvfs_model *m, u32 from_khz)
{
	u32 uv, to_khz = m->to_khz;
	bool safe;
	int ret;

#ifdef CT1105_CPU_PWM_DRY_RUN
	ret = ct1105_dvfs_begin(m);
	if (ret)
		return ret;
#endif
	uv = m->virtual_uv;
	/* Validate both ends before touching CRG18, even on same-rate calls. */
	if (!ct1105_settle_opp(from_khz) || !ct1105_settle_opp(to_khz))
		return -EINVAL;
	if (uv != CT1105_C01_BOOT_UV || ct1105_pmc6_writable() ||
	    m->boot_pwm != CT1105_C01_BOOT_PWM)
		return -EPERM;
	m->initial_uv = uv;
	m->from_khz = from_khz;
	safe = ct1105_dvfs_sample(m, CT_STEP_PREPARE);
	/* One additional coherent read on a later rising request only.
	 * It does not prove that a new ADC conversion has completed.
	 */
	if (safe && to_khz > from_khz && ct1105_guard.needs_recheck) {
		ct1105_guard.rechecks++;
		safe = ct1105_dvfs_sample(m, CT_STEP_RECHECK);
	}
	m->target_uv = ct1105_dvfs_goal(m);
	if (!ct1105_dvfs_target_uv(m, from_khz) || !m->target_uv)
		return -EINVAL;
	if (m->target_uv != CT1105_C01_BOOT_UV)
		return -EPERM;
	if (!safe && to_khz > from_khz) {
#ifdef CT1105_CPU_DVFS_LINK_TEST
		return ct1105_dvfs_veto(m, false);
#else
		return -EAGAIN;
#endif
	}

	/* Compare voltage independently of frequency, including same-rate calls. */
	if (m->target_uv > uv) {
		ret = ct1105_dvfs_ack(m, CT1105_DVFS_RAISE);
		if (ret)
			return ret;
	}
	m->phase = CT1105_DVFS_CLOCK;
	return 0;
}

/* Only a successful, fresh CPU2 status check can reach the lowering phase. */
static int ct1105_dvfs_finish(volatile struct ct1105_dvfs_model *m, u32 confirmed_khz)
{
	int ret;

#ifdef CT1105_CPU_DVFS_LINK_TEST
	ret = ct1105_dvfs_read(m);
	if (ret)
		return ret;
#endif
	if (m->phase != CT1105_DVFS_CLOCK || !confirmed_khz ||
	    confirmed_khz != m->to_khz || !m->target_uv ||
	    m->virtual_uv < m->target_uv)
		return -EIO;
#ifdef CT1105_CPU_DVFS_LINK_TEST
	if (!ct1105_dvfs_policy_ok(m, CT_STEP_AFTER_MUX))
		return ct1105_dvfs_veto(m, confirmed_khz != m->from_khz);
	/* Both voltage and temperature reads can sleep. */
	if (m->target_uv < m->virtual_uv) {
		ret = ct1105_dvfs_confirm(confirmed_khz);
		if (ret)
			return ret;
	}
#else
	if (ct1105_dvfs_target_uv(m, confirmed_khz) != m->target_uv ||
	    (!ct1105_dvfs_temp_ok(m) && confirmed_khz > m->from_khz))
		return -EAGAIN;
#endif
	if (m->target_uv < m->virtual_uv) {
		ret = ct1105_dvfs_ack(m, CT1105_DVFS_LOWER);
		if (ret)
			return ret;
#ifdef CT1105_CPU_DVFS_LINK_TEST
		ret = ct1105_dvfs_confirm(confirmed_khz);
		if (ret)
			return ret;
		if (!ct1105_dvfs_policy_ok(m, CT_STEP_AFTER_LOWER))
			return ct1105_dvfs_veto(m, confirmed_khz != m->from_khz);
#endif
	}
	/* Recheck after the sensor lock. A hold must not fabricate a write,
	 * a delay or a physical voltage observation.
	 */
	{
		struct ct1105_settle_result result;
		struct ct1105_settle_event event = {
			.from_khz = m->from_khz, .to_khz = m->to_khz,
			.from_uv = m->initial_uv, .to_uv = m->target_uv,
			.first_uv = m->initial_uv, .second_uv = m->virtual_uv,
		};

		ret = ct1105_dvfs_confirm(confirmed_khz);
		if (ret)
			return ret;
		if (event.to_uv != CT1105_C01_BOOT_UV ||
		    ct1105_pwm_verify_uv(event.second_uv))
			return -EIO;
		ret = ct1105_settle_verify(&event, &result);
		if (ret)
			return ret;
		m->checked = result;
	}
	ct1105_guard_done(&ct1105_guard, m->from_khz, confirmed_khz);
	m->phase = CT1105_DVFS_DONE;
	return 0;
}

static int ct1105_dvfs_close(volatile struct ct1105_dvfs_model *m, int ret)
{
	bool deferred = m->phase == CT1105_DVFS_DEFERRED;
#ifdef CT1105_CPU_DVFS_LINK_TEST
	bool lowered = m->phase == CT1105_DVFS_LOWER && m->to_khz < m->from_khz;
#endif

	ct1105_dvfs_end(m, deferred ? 0 : ret);
	if (ret && !deferred) {
		m->error = ret;
		m->phase = CT1105_DVFS_BLOCKED;
#ifdef CT1105_CPU_DVFS_LINK_TEST
		/* A failed voltage drop need not undo a verified downclock.
		 * Preserve the latched error, but don't tell the core it is
		 * still at the old frequency when boot recovery succeeded.
		 */
		if (lowered && m->virtual_uv == CT1105_C01_BOOT_UV &&
		    !ct1105_dvfs_confirm(m->to_khz))
			return 0;
#endif
	}
#if defined(CT1105_CPU_PMC_RAM) || defined(CT1105_CPU_PMC_HW)
	if (m->phase == CT1105_DVFS_DONE && m->virtual_uv < CT1105_C01_BOOT_UV)
		queue_delayed_work(system_freezable_wq, &ct1105_rail_watch,
				   msecs_to_jiffies(50));
#endif
	return ret;
}

#if defined(CT1105_CPU_PMC_RAM) || defined(CT1105_CPU_PMC_HW)
/* The governor can skip identical frequency requests. Reassess a low
 * rail independently. This worker can only maintain or raise voltage.
 */
static void ct1105_dvfs_watch(struct work_struct *work)
{
	volatile struct ct1105_dvfs_model *m = &ct1105_dvfs_sim;
	u32 reg, khz;
	int ret;

	mutex_lock(&ct1105_cpufreq_lock);
	if (!ct1105_crg_base || m->phase != CT1105_DVFS_DONE ||
	    m->virtual_uv >= CT1105_C01_BOOT_UV || ct1105_dvfs_open(m))
		goto out;
	ret = ct1105_cpu_wait_mux(CPU_CLK_ANY_MUX, &reg);
	if (ret)
		goto close;
	khz = ct1105_cpu_mux_khz(reg);
	if (!khz) {
		ret = -EIO;
		goto close;
	}
	m->to_khz = khz;
	ret = ct1105_dvfs_prepare(m, khz);
	if (ret)
		goto close;
	ret = ct1105_dvfs_confirm(khz);
	if (!ret) {
		if (!ct1105_dvfs_policy_ok(m, CT_STEP_WATCH))
			ret = ct1105_dvfs_veto(m, false);
		else
			m->phase = CT1105_DVFS_DONE;
	}
close:
	ct1105_dvfs_close(m, ret);
out:
	mutex_unlock(&ct1105_cpufreq_lock);
}
#endif
#endif
