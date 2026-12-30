/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_CPU_TEMP_H
#define CT1105_CPU_TEMP_H
#include "ct1105_cpu_sense.h"

/* C01 PMC10, PMC12..15 and SC_GEN27. No clamping for voltage decisions. */
#define CT1105_SAMPLE_TTL_NS	100000000ULL

static inline int ct1105_decode_temp(u32 control, const u32 adc[4], u32 trim,
				     struct ct1105_temp_sample *s)
{
	u32 magnitude, raw, sum = 0;
	int i, value;

	if ((control & 0xffU) != 0x72U)
		return ct1105_temp_fail(s, CT_TEMP_CTRL_INVALID, -1, -EIO);
	if (trim == ~0U)
		return ct1105_temp_fail(s, CT_TEMP_TRIM_INVALID, -1, -EIO);
	for (i = 0; i < 8; i++) {
		raw = (adc[i / 2] >> (16 * (i % 2))) & 0x3ffU;
		if (!raw)
			return ct1105_temp_fail(s, CT_TEMP_ADC_ZERO, i, -EIO);
		if (raw == 0x3ffU)
			return ct1105_temp_fail(s, CT_TEMP_ADC_FULL, i, -EIO);
		sum += raw;
	}
	value = (((int)(sum >> 3) - 125) * 165000) / 806 - 40000;
	magnitude = (trim >> 18) & 15U;
	value += (trim & (1U << 22) ? -1000 : 1000) * (int)magnitude;
	if (value < -40000 || value > 150000)
		return ct1105_temp_fail(s, CT_TEMP_RANGE, -1, -EIO);
	*s = (struct ct1105_temp_sample){ .mc = value, .channel = -1 };
	return 0;
}
#endif
