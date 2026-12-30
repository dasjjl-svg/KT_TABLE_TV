/* SPDX-License-Identifier: GPL-2.0-only */
/* Keep the CPU11 ABI intact. CPU13 exports a separate thermal history.
 * No sensor, regulator or clock operations in the reader. Both the
 * accounting hook and the snapshot use the CPUFreq transaction mutex.
 */
#ifndef CT1105_CPU_OBSERVATION_H
#define CT1105_CPU_OBSERVATION_H

#if !defined(CT1105_CPU_PMC_HW) || !defined(CT1105_CPU_DVFS_LINK_TEST)
#error "CPU11 observations require the locked hardware profile"
#endif

static struct {
	u64 done, up, down, deferred, blocked, unavailable;
	u32 seen;
} ct1105_obs;

static void ct1105_obs_record(unsigned int index, bool unavailable)
{
	const volatile struct ct1105_dvfs_model *m = &ct1105_dvfs_sim;

	if (m->phase == CT1105_DVFS_BLOCKED) {
		ct1105_obs.blocked++;
	} else if (unavailable) {
		ct1105_obs.unavailable++;
	} else if (m->phase == CT1105_DVFS_DEFERRED) {
		ct1105_obs.deferred++;
	} else if (m->phase == CT1105_DVFS_DONE) {
		ct1105_obs.done++;
		ct1105_obs.up += m->to_khz > m->from_khz;
		ct1105_obs.down += m->to_khz < m->from_khz;
		ct1105_obs.seen |= BIT(index);
	}
}

static ssize_t dvfs_observation_show(struct device *dev,
				     struct device_attribute *attr, char *buf)
{
	const volatile struct ct1105_dvfs_model *m = &ct1105_dvfs_sim;
	ssize_t len;

	mutex_lock(&ct1105_cpufreq_lock);
	len = sysfs_emit(buf,
		"abi=cpu11ro writable=%u done=%llu up=%llu down=%llu "
		"deferred=%llu blocked=%llu unavailable=%llu phase=%u error=%d "
		"from_khz=%u to_khz=%u nominal_uv=%u target_uv=%u readback_uv=%u "
		"temp_mc=%d temp_valid=%u checked_khz=%u seen=%u\n",
		(unsigned int)ct1105_pmc6_writable(), ct1105_obs.done,
		ct1105_obs.up, ct1105_obs.down, ct1105_obs.deferred,
		ct1105_obs.blocked, ct1105_obs.unavailable, m->phase, m->error,
		m->from_khz, m->to_khz, m->nominal_uv, m->target_uv, m->virtual_uv,
		m->temp_mc, m->temp_valid, m->checked.khz, ct1105_obs.seen);
	mutex_unlock(&ct1105_cpufreq_lock);
	return len;
}
static DEVICE_ATTR_RO(dvfs_observation);

static const char * const ct1105_temp_reasons[] = {
	[CT_TEMP_OK] = "ok",
	[CT_TEMP_NO_SENSOR] = "no_sensor",
	[CT_TEMP_EPOCH_BACK] = "epoch_back",
	[CT_TEMP_WARMUP] = "warmup",
	[CT_TEMP_ADC_CHANGED] = "adc_changed",
	[CT_TEMP_TRIM_CHANGED] = "trim_changed",
	[CT_TEMP_CTRL_CHANGED] = "ctrl_changed",
	[CT_TEMP_TIME_BACK] = "time_back",
	[CT_TEMP_EXPIRED] = "expired",
	[CT_TEMP_CTRL_INVALID] = "ctrl_invalid",
	[CT_TEMP_TRIM_INVALID] = "trim_invalid",
	[CT_TEMP_ADC_ZERO] = "adc_zero",
	[CT_TEMP_ADC_FULL] = "adc_full",
	[CT_TEMP_RANGE] = "range",
	[CT_TEMP_HOT] = "hot",
	[CT_TEMP_HYSTERESIS] = "hysteresis",
};

static const char * const ct1105_temp_steps[] = {
	[CT_STEP_NONE] = "none",
	[CT_STEP_PREPARE] = "prepare",
	[CT_STEP_RECHECK] = "recheck",
	[CT_STEP_BEFORE_MUX] = "before_mux",
	[CT_STEP_AFTER_MUX] = "after_mux",
	[CT_STEP_AFTER_LOWER] = "after_lower",
	[CT_STEP_WATCH] = "watch",
};

static int ct1105_emit_temp_event(char *buf, int len, const char *key,
				  const struct ct1105_temp_event *e)
{
	return sysfs_emit_at(buf, len,
		" %s_seq=%llu %s_stage=%s %s_reason=%s %s_channel=%d"
		" %s_sensor_errno=%d %s_valid=%u %s_mc=%d %s_from_khz=%u %s_to_khz=%u",
		key, e->seq, key, ct1105_temp_steps[e->step],
		key, e->seq ? ct1105_temp_reasons[e->sample.reason] : "none",
		key, e->seq ? e->sample.channel : -1, key, e->sensor_errno,
		key, (unsigned int)(e->seq && !e->sensor_errno), key, e->sample.mc,
		key, e->from_khz, key, e->to_khz);
}

/* Counters are per DVFS sensor acquisition; deferrals are per transaction.
 * A cooling sample may update last_fail without changing last_defer.
 */
static ssize_t dvfs_thermal_events_show(struct device *dev,
				       struct device_attribute *attr, char *buf)
{
	const struct ct1105_temp_guard *g = &ct1105_guard;
	int len, i;

	BUILD_BUG_ON(ARRAY_SIZE(ct1105_temp_reasons) != CT_TEMP_REASON_COUNT);
	mutex_lock(&ct1105_cpufreq_lock);
	len = sysfs_emit(buf,
		"abi=cpu13ro writable=%u reads=%llu failures=%llu deferred=%llu"
		" before=%llu after=%llu hot_latched=%u needs_recheck=%u"
		" rechecks=%llu recovered=%llu",
		(unsigned int)ct1105_pmc6_writable(), g->recent.seq, g->failures,
		ct1105_obs.deferred, g->before, g->after, (unsigned int)g->hot,
		(unsigned int)g->needs_recheck, g->rechecks, g->recovered);
	for (i = 0; i < CT_TEMP_REASON_COUNT; i++)
		len += sysfs_emit_at(buf, len, " reads_%s=%llu defers_%s=%llu",
				     ct1105_temp_reasons[i], g->readings[i],
				     ct1105_temp_reasons[i], g->deferrals[i]);
	len += ct1105_emit_temp_event(buf, len, "last_fail", &g->last_failure);
	len += ct1105_emit_temp_event(buf, len, "last_defer", &g->last_defer);
	len += sysfs_emit_at(buf, len, "\n");
	mutex_unlock(&ct1105_cpufreq_lock);
	return len;
}
static DEVICE_ATTR_RO(dvfs_thermal_events);

/* Diagnostics never sample hardware. The two readers each take only the
 * mutex protecting their own copy. Preserve the CPU11 and CPU13 layouts.
 */
static int ct1105_sensor_emit(char *buf, const char *source,
			      const struct ct1105_sensor_log *s)
{
	return sysfs_emit(buf,
		"abi=cpu23ro writable=%u source=%s attempts=%llu errors=%llu"
		" last_error=%llu reason=%s channel=%d sensor_errno=%d"
		" changed=%llu last_change=%llu words=%u lanes=%u other=%u"
		" max_delta=%u near_hot=%u hot=%u",
		(unsigned int)ct1105_pmc6_writable(), source, s->attempts, s->errors,
		s->last_error, s->errors ? ct1105_temp_reasons[s->reason] : "none",
		s->errors ? s->channel : -1, s->err, s->changed, s->last_change,
		s->diff.words, s->diff.lanes, s->diff.other, s->diff.max_delta,
		(unsigned int)s->diff.near_hot, (unsigned int)s->diff.hot);
}

static ssize_t tsensor_diagnostics_show(struct device *dev,
				       struct device_attribute *attr, char *buf)
{
	struct ct1105_tsensor_priv *priv = dev_get_drvdata(dev);
	struct ct1105_zone_log z;
	int len;

	if (!priv)
		return -ENODEV;
	mutex_lock(&priv->lock);
	z = priv->zone;
	mutex_unlock(&priv->lock);
	len = ct1105_sensor_emit(buf, "zone", &z.sensor);
	return len + sysfs_emit_at(buf, len,
		" calls=%llu arm_errors=%llu retries=%llu recovered=%llu"
		" failed=%llu last_errno=%d\n",
		z.calls, z.arm_errors, z.retries, z.recovered, z.failed, z.last_errno);
}

static ssize_t dvfs_sensor_diagnostics_show(struct device *dev,
					    struct device_attribute *attr, char *buf)
{
	const struct ct1105_temp_guard *g = &ct1105_guard;
	int len;

	mutex_lock(&ct1105_cpufreq_lock);
	len = ct1105_sensor_emit(buf, "cpufreq", &g->sensor);
	len += sysfs_emit_at(buf, len,
		" pending_errors=%llu resolved_errors=%llu recovered_episodes=%llu\n",
		g->pending_errors, g->resolved_errors, g->recovered);
	mutex_unlock(&ct1105_cpufreq_lock);
	return len;
}
static DEVICE_ATTR_RO(dvfs_sensor_diagnostics);

/* Keep CPU13/CPU23 logical read counts intact and expose all extra pairs. */
static ssize_t dvfs_adc_stability_show(struct device *dev,
				       struct device_attribute *attr, char *buf)
{
	const struct ct1105_temp_guard *g = &ct1105_guard;
	const struct ct1105_adc_confirmation *c = &g->last_confirm;
	int len;

	mutex_lock(&ct1105_cpufreq_lock);
	len = sysfs_emit(buf,
		"abi=cpu25ro writable=%u attempts=%llu confirmed=%llu rejected=%llu"
		" last_seq=%llu stage=%s from_khz=%u to_khz=%u words=%u lanes=%u"
		" max_delta=%u first_mc=%d second_mc=%d elapsed_ns=%llu result=%u\n",
		(unsigned int)ct1105_pmc6_writable(), g->confirmations, g->confirmed,
		g->confirmations - g->confirmed, g->confirm_seq,
		ct1105_temp_steps[g->confirm_step], g->confirm_from, g->confirm_to,
		c->initial.words, c->initial.lanes, c->initial.max_delta,
		c->first_mc, c->second_mc, c->elapsed_ns, (unsigned int)c->result);
	mutex_unlock(&ct1105_cpufreq_lock);
	return len;
}
static DEVICE_ATTR_RO(dvfs_adc_stability);

/* One snapshot: correlate stages and the extra pair without joining
 * values from multiple sysfs reads during a frequency switch.
 */
static ssize_t dvfs_adc_window_show(struct device *dev,
				    struct device_attribute *attr, char *buf)
{
	const struct ct1105_temp_guard *g = &ct1105_guard;
	const struct ct1105_adc_confirmation *c = &g->last_confirm;
	ssize_t len;

	mutex_lock(&ct1105_cpufreq_lock);
	len = sysfs_emit(buf,
		"abi=cpu26ro writable=%u attempts=%llu confirmed=%llu rejected=%llu"
		" shifted=%llu settled=%llu post=%llu post_ok=%llu"
		" last_seq=%llu stage=%s from_khz=%u to_khz=%u"
		" words=%u lanes=%u max_delta=%u first_mc=%d second_mc=%d"
		" bc_words=%u bc_lanes=%u bc_other=%u max_bc=%u max_ac=%u"
		" fresh_mc=%d extended=%u elapsed_ns=%llu result=%u\n",
		(unsigned int)ct1105_pmc6_writable(), g->confirmations, g->confirmed,
		g->confirmations - g->confirmed, g->shifted, g->settled,
		g->post_checks, g->post_confirmed, g->confirm_seq,
		ct1105_temp_steps[g->confirm_step], g->confirm_from, g->confirm_to,
		c->initial.words, c->initial.lanes, c->initial.max_delta,
		c->first_mc, c->second_mc, c->bc_words, c->bc_lanes, c->bc_other,
		c->max_bc, c->max_ac, c->fresh_mc, (unsigned int)c->shifted,
		c->elapsed_ns, (unsigned int)c->result);
	mutex_unlock(&ct1105_cpufreq_lock);
	return len;
}
static DEVICE_ATTR_RO(dvfs_adc_window);

static struct attribute *ct1105_obs_attrs[] = {
	&dev_attr_dvfs_observation.attr,
	&dev_attr_dvfs_thermal_events.attr,
	&dev_attr_dvfs_sensor_diagnostics.attr,
	&dev_attr_dvfs_adc_stability.attr,
	&dev_attr_dvfs_adc_window.attr,
	NULL
};
ATTRIBUTE_GROUPS(ct1105_obs);
#endif
