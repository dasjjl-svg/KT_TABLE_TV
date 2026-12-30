// SPDX-License-Identifier: GPL-2.0-only
/* All "registers" are local arrays. Only a read operation is available. */
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>

typedef unsigned int u32;
typedef unsigned long long u64;
#define __iomem
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define BIT(i) (1u << (i))
#define BUILD_BUG_ON(x) _Static_assert(!(x), #x)
struct mutex { bool taken; };
static void mutex_lock(struct mutex *m) { assert(!m->taken); m->taken = true; }
static void mutex_unlock(struct mutex *m) { assert(m->taken); m->taken = false; }
static struct mutex sensor;
static u32 pmc[32], sysctrl[64], adc[6][4], ctrl[6], trim[6];
static u64 clock_ns[6];
static unsigned clocks, accesses;

static u64 ktime_get_ns(void)
{
	assert(sensor.taken && clocks < 6);
	return clock_ns[clocks++];
}

static u32 readl(const volatile void *p)
{
	unsigned n = accesses++, step = n % 12, pass = 2 * (n / 12);

	assert(sensor.taken && n < 36);
	if (step == 0 || step == 11) {
		assert(p == pmc + 10);
		return ctrl[pass + (step == 11)];
	}
	if (step == 1 || step == 10) {
		assert(p == sysctrl + 59);
		return trim[pass + (step == 10)];
	}
	step -= 2;
	assert(p == pmc + 12 + step % 4);
	return adc[pass + step / 4][step % 4];
}

#include "ct1105_cpu_pwm.h"
#include "ct1105_cpu_guard.h"

static struct ct1105_pwm_inputs in = {pmc, sysctrl, &sensor};
static struct ct1105_zone_log z;
static const int sentinel = -123456;
static int out;

static void fill(int pass, u32 raw)
{
	for (int i = 0; i < 4; i++)
		adc[pass][i] = raw * 0x10001u;
}

static void reset(void)
{
	assert(!sensor.taken);
	memset(&z, 0, sizeof(z));
	clocks = accesses = 0;
	out = sentinel;
	for (int i = 0; i < 6; i++) {
		ctrl[i] = 0x72;
		trim[i] = 0;
		clock_ns[i] = 100 + i;
		fill(i, 630);
	}
}

static void lane(unsigned pass, unsigned i, u32 raw)
{
	unsigned shift = (i % 2) * 16;
	u32 *reg = &adc[pass][i / 2];

	*reg = (*reg & ~(1023u << shift)) | (raw << shift);
}

static struct ct1105_adc_confirmation c;
static struct ct1105_temp_sample s;

static void setup(unsigned mask, int direction)
{
	reset();
	c = (struct ct1105_adc_confirmation) { .allow_shift = true };
	for (int i = 0; i < 8; i++)
		if (mask & BIT(i))
			lane(1, i, 630 + direction);
}

static void sample(int err, enum ct1105_confirm_result result, int passes)
{
	assert(ct1105_hw_temp_checked(&in, &s, &c) == err);
	assert(c.result == result && !sensor.taken);
	assert(accesses == (unsigned)passes * 6);
	assert(!err ? (s.mc == 63380 && s.reason == CT_TEMP_OK) :
		       (!s.mc && s.reason != CT_TEMP_OK));
}

static void envelope(void)
{
	for (unsigned mask = 1; mask < 256; mask++)
		for (int d = -1; d <= 1; d += 2) {
			setup(mask, d);
			sample(0, CT_CONFIRM_OK, 6);
			assert(c.shifted && c.bc_lanes == mask && c.max_ac == 0 &&
			       c.max_bc == 1 && c.elapsed_ns == 5 && c.fresh_mc == s.mc);
			setup(mask, d);
			c.allow_shift = false;
			sample(-EAGAIN, CT_CONFIRM_MOVED, 4);
			assert(!c.shifted);
		}
	for (unsigned i = 0; i < 8; i++) {
		setup(BIT(i), 1);
		lane(2, i, 632); lane(3, i, 632);
		sample(-EAGAIN, CT_CONFIRM_MOVED, 4);
		assert(c.max_bc == 1 && c.max_ac == 2);
		setup(BIT(i), 1);
		lane(2, i, 629); lane(3, i, 629);
		sample(-EAGAIN, CT_CONFIRM_MOVED, 4);
		assert(c.max_bc == 2 && c.max_ac == 1);
		setup(BIT(i), 1);
		lane(4, i, 631); lane(5, i, 631);
		sample(-EAGAIN, CT_CONFIRM_MOVED, 6);
		for (unsigned j = 4; j <= 5; j++) {
			setup(BIT(i), 1); lane(j, i, 631);
			sample(-EAGAIN, CT_CONFIRM_INVALID, 6);
			setup(BIT(i), 1); lane(j, i, 0);
			sample(-EIO, CT_CONFIRM_INVALID, 6);
			setup(BIT(i), 1); lane(j, i, 1023);
			sample(-EIO, CT_CONFIRM_INVALID, 6);
		}
	}
	for (int w = 0; w < 4; w++)
		for (int bit = 0; bit < 32; bit++) {
			if (bit % 16 < 10)
				continue;
			setup(1, 1);
			adc[2][w] ^= BIT(bit); adc[3][w] ^= BIT(bit);
			sample(-EAGAIN, CT_CONFIRM_MOVED, 4);
			assert(c.bc_other == BIT(w));
			setup(1, 1);
			adc[4][w] ^= BIT(bit); adc[5][w] ^= BIT(bit);
			sample(-EAGAIN, CT_CONFIRM_MOVED, 6);
		}
	puts("PASS 510 signed masks, two-step movement, all ADC and non-data bits at end");
}

static void limits(void)
{
	setup(1, 1);
	clock_ns[5] = clock_ns[0] + CT1105_CONFIRM_NS - 1;
	sample(0, CT_CONFIRM_OK, 6);
	setup(1, 1);
	clock_ns[5] = clock_ns[0] + CT1105_CONFIRM_NS;
	sample(-EAGAIN, CT_CONFIRM_LATE, 6);
	setup(1, 1); clock_ns[4] = clock_ns[3] - 1;
	sample(-EAGAIN, CT_CONFIRM_INVALID, 4);
	for (int i = 4; i < 6; i++) {
		setup(1, 1); ctrl[i] |= 0x100;
		sample(-EAGAIN, CT_CONFIRM_INVALID, 6);
		setup(1, 1); trim[i] = BIT(18);
		sample(-EAGAIN, CT_CONFIRM_INVALID, 6);
		setup(1, 1); fill(i, 751);
		sample(-EAGAIN, CT_CONFIRM_INVALID, 6);
		assert(s.diff.hot);
	}
	setup(1, 1); fill(4, 751); fill(5, 751);
	sample(-EAGAIN, CT_CONFIRM_MOVED, 6);
	assert(s.diff.hot);
	puts("PASS combined deadline and rollback, hot warning, ctrl, trim");
}

static void order(void)
{
	const u32 lo = 600000, hi = 1596000;
	struct ct1105_temp_sample clean = { .mc = 60000 };
	for (int down = 0; down < 2; down++) {
		u32 from = down ? hi : lo, to = down ? lo : hi;
		struct ct1105_temp_guard g = {};

		assert(!ct1105_can_confirm(&g, CT_STEP_AFTER_MUX, from, to));
		ct1105_guard_read(&g, CT_STEP_PREPARE, from, to, clean, 0);
		assert(ct1105_can_confirm(&g, CT_STEP_BEFORE_MUX, from, to) == !down);
		ct1105_guard_read(&g, CT_STEP_BEFORE_MUX, from, to, clean, 0);
		assert(ct1105_can_confirm(&g, CT_STEP_AFTER_MUX, from, to));
		assert(!ct1105_can_confirm(&g, CT_STEP_AFTER_MUX, from, 800000));
		assert(!ct1105_can_confirm(&g, CT_STEP_AFTER_MUX, from, from));
		g.needs_recheck = true;
		assert(!ct1105_can_confirm(&g, CT_STEP_AFTER_MUX, from, to));
	}
	for (int first = 0; first <= 1; first++) {
		struct ct1105_temp_guard g = {};
		struct ct1105_adc_confirmation used = { .result = CT_CONFIRM_OK };
		if (first)
			ct1105_record_confirm(&g, CT_STEP_PREPARE, lo, hi, &used);
		ct1105_guard_read(&g, CT_STEP_PREPARE, lo, hi, clean, 0);
		if (!first)
			ct1105_record_confirm(&g, CT_STEP_BEFORE_MUX, lo, hi, &used);
		ct1105_guard_read(&g, CT_STEP_BEFORE_MUX, lo, hi, clean, 0);
		assert(!ct1105_can_confirm(&g, CT_STEP_AFTER_MUX, lo, hi));
	}
	puts("PASS one confirmation per transaction, both post-switch directions, no pending recheck");
}

int main(void)
{
	envelope();
	limits();
	order();
	return 0;
}
