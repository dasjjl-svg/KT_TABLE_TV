/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_CPU_SENSE_H
#define CT1105_CPU_SENSE_H

/* One synchronous C01 conversion snapshot. No cached values or register writes. */
enum ct1105_temp_reason {
	CT_TEMP_OK,
	CT_TEMP_NO_SENSOR,
	CT_TEMP_EPOCH_BACK,
	CT_TEMP_WARMUP,
	CT_TEMP_ADC_CHANGED,
	CT_TEMP_TRIM_CHANGED,
	CT_TEMP_CTRL_CHANGED,
	CT_TEMP_TIME_BACK,
	CT_TEMP_EXPIRED,
	CT_TEMP_CTRL_INVALID,
	CT_TEMP_TRIM_INVALID,
	CT_TEMP_ADC_ZERO,
	CT_TEMP_ADC_FULL,
	CT_TEMP_RANGE,
	/* These two are valid measurements, not sensor errors. */
	CT_TEMP_HOT,
	CT_TEMP_HYSTERESIS,
	CT_TEMP_REASON_COUNT,
};

/* A disagreement describes one acquisition, never a replacement temperature. */
#define CT1105_HOT_MC		88000
#define CT1105_RELEASE_MC	85000
struct ct1105_adc_diff {
	u32 words, lanes, other, max_delta;
	bool near_hot, hot;
};

/* One bounded extended acquisition per switch on the locked rail. */
#define CT1105_CONFIRM_NS	1000000ULL
enum ct1105_confirm_result {
	CT_CONFIRM_NONE,
	CT_CONFIRM_OK,
	CT_CONFIRM_INVALID,
	CT_CONFIRM_MOVED,
	CT_CONFIRM_LATE,
};

struct ct1105_adc_confirmation {
	enum ct1105_confirm_result result;
	struct ct1105_adc_diff initial;
	int first_mc, second_mc;
	u64 elapsed_ns;
	bool allow_shift, shifted;
	u32 bc_words, bc_lanes, bc_other, max_bc, max_ac;
	int fresh_mc;
};

struct ct1105_temp_sample {
	enum ct1105_temp_reason reason;
	int mc;
	int channel; /* ADC word 0..3 on mismatch, lane 0..7 on decode error, else -1 */
	struct ct1105_adc_diff diff;
};

/* Per consumer. Serialize with the existing CPUFreq or TSENSOR mutex. */
struct ct1105_sensor_log {
	u64 attempts, errors, changed, last_change, last_error;
	struct ct1105_adc_diff diff;
	enum ct1105_temp_reason reason;
	int channel, err;
};

static inline void ct1105_sensor_record(struct ct1105_sensor_log *log,
				       const struct ct1105_temp_sample *s, int err)
{
	log->attempts++;
	if (!err)
		return;
	log->errors++;
	log->last_error = log->attempts;
	log->reason = s->reason;
	log->channel = s->channel;
	log->err = err;
	if (s->diff.words) {
		log->changed++;
		log->last_change = log->attempts;
		log->diff = s->diff;
	}
}

static inline int ct1105_temp_fail(struct ct1105_temp_sample *s,
				   enum ct1105_temp_reason why, int channel, int err)
{
	*s = (struct ct1105_temp_sample){ .reason = why, .channel = channel };
	return err;
}

static inline int ct1105_temp_epoch(u64 now, u64 epoch, u64 wait,
				    struct ct1105_temp_sample *s)
{
	if (now < epoch)
		return ct1105_temp_fail(s, CT_TEMP_EPOCH_BACK, -1, -EAGAIN);
	if (now - epoch < wait)
		return ct1105_temp_fail(s, CT_TEMP_WARMUP, -1, -EAGAIN);
	return 0;
}
#endif
