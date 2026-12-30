// SPDX-License-Identifier: GPL-2.0-only
/* C01 software timing policy. No MMIO, sleep, regulator vote or I/O. */
#include <linux/errno.h>
#include "ct1105_cpu_settle.h"

/* BSP CPU PWM delay floor. No board-specific differential times measured. */
static const struct ct1105_settle_opp ct1105_settle_table[CT1105_OPP_COUNT] = {
	{  400000, 10000, 1000000 },
	{  600000, 10000, 1000000 },
	{  800000, 10000, 1000000 },
	{ 1200000, 10000, 1150000 },
	{ 1350000, 10000, 1150000 },
	{ 1596000, 10000, 1150000 },
};

const struct ct1105_settle_opp *ct1105_settle_opp(u32 khz)
{
	int i;

	for (i = 0; i < CT1105_OPP_COUNT; i++)
		if (ct1105_settle_table[i].khz == khz)
			return &ct1105_settle_table[i];
	return 0;
}

static int ct1105_legal(const struct ct1105_settle_opp *opp, u32 uv)
{
	return opp && uv >= opp->min_uv &&
	       (uv == 1000000 || uv == 1050000 || uv == 1150000);
}

int ct1105_settle_verify(const struct ct1105_settle_event *e,
			 struct ct1105_settle_result *result)
{
	const struct ct1105_settle_opp *dest;
	u64 elapsed;

	if (!result)
		return -EINVAL;
	*result = (struct ct1105_settle_result){};
	if (!e)
		return -EINVAL;
	dest = ct1105_settle_opp(e->to_khz);
	if (!ct1105_legal(dest, e->to_uv) ||
	    !ct1105_legal(ct1105_settle_opp(e->from_khz), e->from_uv))
		return -EINVAL;
	if (e->first_uv != e->to_uv || e->second_uv != e->to_uv)
		return -EIO;
	if (e->from_uv == e->to_uv) {
		/* No PWM transaction. Never treat a hold as a measured delay. */
		if (e->write_ns || e->first_ns || e->second_ns || e->clock_ns)
			return -EINVAL;
		result->khz = dest->khz;
		return 0;
	}
	if (!e->write_ns || e->first_ns < e->write_ns ||
	    e->second_ns <= e->first_ns ||
	    ((e->from_khz == e->to_khz) != !e->clock_ns))
		return -EINVAL;
	/* Compare before subtraction. Check ordering by voltage direction,
	 * including cold-to-warm changes within the low-frequency band. */
	if (e->clock_ns && (e->to_uv > e->from_uv ?
	    e->clock_ns <= e->second_ns : e->clock_ns >= e->write_ns))
		return -EPROTO;
	elapsed = e->first_ns - e->write_ns;
	if (elapsed < (u64)dest->min_us * 1000)
		return -ETIMEDOUT;
	result->khz = dest->khz;
	result->required_us = dest->min_us;
	result->elapsed_ns = elapsed;
	return 0;
}
