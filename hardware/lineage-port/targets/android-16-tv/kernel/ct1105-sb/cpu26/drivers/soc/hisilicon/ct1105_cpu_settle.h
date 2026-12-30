/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_CPU_SETTLE_H
#define CT1105_CPU_SETTLE_H

#include <linux/types.h>

#define CT1105_OPP_COUNT 6
struct ct1105_settle_opp {
	u32 khz;
	u32 min_us;
	u32 min_uv;
};

/* One monotonic domain. Zero write_ns denotes an unchanged setpoint.
 * Observations are decoded PWM commands, not voltmeter readings. */
struct ct1105_settle_event {
	u32 from_khz, to_khz;
	u32 from_uv, to_uv;
	u32 first_uv, second_uv;
	u64 write_ns, first_ns, second_ns, clock_ns;
};

struct ct1105_settle_result {
	u32 khz;
	u32 required_us;
	u64 elapsed_ns;
};

const struct ct1105_settle_opp *ct1105_settle_opp(u32 khz);
int ct1105_settle_verify(const struct ct1105_settle_event *e,
			 struct ct1105_settle_result *result);

#endif
