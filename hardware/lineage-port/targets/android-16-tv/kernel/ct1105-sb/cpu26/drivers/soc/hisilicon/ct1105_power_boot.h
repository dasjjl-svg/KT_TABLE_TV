/* SPDX-License-Identifier: GPL-2.0-only */
/* Offline model of the TableTV.reg sys_clk sequence. No hardware supplier. */
#ifndef CT1105_POWER_BOOT_H
#define CT1105_POWER_BOOT_H

#ifdef __KERNEL__
#include <linux/errno.h>
#else
#include <errno.h>
#endif

/* The indices identify the 35 requests in the archived SPI module +0x4fc.
 * No physical addresses. Counts denote NOPs, never time.
 */
static const unsigned int ct1105_boot_request[35] = {
	1, 0x100c9, 0x6500c9, 0x6500c9, 0x915,
	0, 0x204, 0x604, 0,
	0x0a10210a, 0x12000000, 0x0800210a,
	0x0210307d, 0x12000000, 0x0200307d,
	0x0a1020b0, 0x14000000, 0x080020b0,
	0x081020e1, 0x13000000, 0x080020e1,
	0x08102063, 0x12000000, 0x08002063,
	0x0810209b, 0x12a5e354, 0x0800209b,
	0x081020c8, 0x13000000, 0x080020c8,
	0x729, 0x200, 0x600, 0x200, 0x600
};

enum ct1105_boot_phase {
	CT_BOOT_RAILS, CT_BOOT_XTAL, CT_BOOT_PLL, CT_BOOT_CPU, CT_BOOT_FINAL,
	CT_BOOT_PHASES
};

enum ct1105_boot_proof {
	CT_BOOT_EXCLUSIVE = 1U, CT_BOOT_SAFE_TRANSITIONS = 2U,
	CT_BOOT_COUPLED_SAFE = 4U, CT_BOOT_INDEPENDENT = 8U,
	CT_BOOT_PROOFS = 15U
};

struct ct1105_boot_receipt {
	unsigned int epoch, writes, nops, samples, ticks, attempts;
	int fault;
};

/* Independent measurements. Neither the targeted register nor its echo
 * supplies these values. Rate 1 denotes the crystal, 2 the APLL profile.
 * The rail mask covers CPU, CORE and GPU. No inferred voltage units.
 */
struct ct1105_boot_sample {
	unsigned int epoch, tick, phase, valid;
	unsigned int rails, locks, busy, switched, mux, rate, group;
};

struct ct1105_boot_io {
	void *ctx;
	int (*claim)(void *ctx, unsigned int epoch, unsigned int *proof);
	int (*issue)(void *ctx, unsigned int index, unsigned int val,
		     unsigned int nops, unsigned int *readback);
	int (*observe)(void *ctx, struct ct1105_boot_sample *sample);
};

/* Five checkpoints. Each requires three adjacent good samples, first to
 * last separated by two ticks. Eight ticks is a synthetic per-phase cap.
 */
static inline int ct1105_power_boot_check(unsigned int epoch,
					 const struct ct1105_boot_receipt *r)
{
	unsigned int i, sum = 0;

	if (!r || !epoch)
		return -EINVAL;
	if (r->fault)
		return r->fault < 0 ? r->fault : -EIO;
	if (r->epoch != epoch || r->writes != 35 || r->nops != 7400 ||
	    (r->attempts >> (4 * CT_BOOT_PHASES)))
		return -EIO;
	for (i = 0; i < CT_BOOT_PHASES; ++i) {
		unsigned int n = (r->attempts >> (4 * i)) & 15U;

		if (n < 3 || n > 8)
			return -EIO;
		sum += n;
	}
	return sum == r->samples && sum == r->ticks ? 0 : -EIO;
}

/* Return 0 for a pending transition, 1 for a good observation, or an
 * error for missing data or loss of an already established condition.
 */
static inline int ct1105_boot_observed(const struct ct1105_boot_sample *s,
				       unsigned int phase)
{
	if (s->valid != 1 || s->rails > 7 || s->locks > 127 || s->busy > 1 ||
	    s->switched > 1 || s->mux > 7 || s->rate > 2 || s->group > 1)
		return -EIO;
	if (s->rails != 7)
		return phase == CT_BOOT_RAILS ? 0 : -EIO;
	if (phase == CT_BOOT_RAILS)
		return 1;
	if (phase > CT_BOOT_PLL && (s->locks != 127 || s->busy))
		return -EIO;
	if (phase <= CT_BOOT_PLL) {
		if (!s->switched || s->mux != 4 || s->rate != 1)
			return phase == CT_BOOT_XTAL ? 0 : -EIO;
		return phase == CT_BOOT_XTAL || (s->locks == 127 && !s->busy);
	}
	if (!s->switched || s->mux || s->rate != 2)
		return phase == CT_BOOT_CPU ? 0 : -EIO;
	return phase == CT_BOOT_CPU || s->group == 1;
}

static inline int ct1105_power_boot(unsigned int epoch,
				   const struct ct1105_boot_io *io,
				   struct ct1105_boot_receipt *r)
{
	static const unsigned int ends[] = { 5, 9, 30, 33, 35 };
	unsigned int phase, proofs = 0;
	int ret;

	if (!r || !epoch || !io || !io->claim || !io->issue || !io->observe)
		return -EINVAL;
	if (r->epoch || r->writes || r->nops || r->samples || r->ticks ||
	    r->attempts || r->fault)
		return -EBUSY;
	r->epoch = epoch;
	ret = io->claim(io->ctx, epoch, &proofs);
	if (ret)
		goto failed;
	if (proofs != CT_BOOT_PROOFS) {
		ret = -EOPNOTSUPP;
		goto failed;
	}
	for (phase = 0; phase < CT_BOOT_PHASES; ++phase) {
		unsigned int polls, stable = 0;

		while (r->writes < ends[phase]) {
			unsigned int i = r->writes;
			unsigned int val = ct1105_boot_request[i], echo = ~val;
			unsigned int wait = i >= 1 && i <= 4 ? 100 :
				(i >= 10 && i <= 28 && i % 3 == 1 ? 1000 : 0);

			ret = io->issue(io->ctx, i, val, wait, &echo);
			if (ret)
				goto failed;
			if (echo != val) {
				ret = -EIO;
				goto failed;
			}
			++r->writes;
			r->nops += wait;
		}
		for (polls = 1; polls <= 8; ++polls) {
			struct ct1105_boot_sample s = {
				.phase = ~0U, .busy = ~0U, .mux = ~0U
			};

			ret = io->observe(io->ctx, &s);
			if (ret)
				goto failed;
			if (s.epoch != epoch || s.tick != r->ticks + 1 ||
			    s.phase != phase) {
				ret = -EIO;
				goto failed;
			}
			++r->samples;
			r->ticks = s.tick;
			ret = ct1105_boot_observed(&s, phase);
			if (ret < 0)
				goto failed;
			stable = ret ? stable + 1 : 0;
			if (stable == 3)
				break;
		}
		if (stable != 3) {
			ret = -ETIMEDOUT;
			goto failed;
		}
		r->attempts |= polls << (phase * 4);
	}
	ret = ct1105_power_boot_check(epoch, r);
	if (!ret)
		return 0;
failed:
	r->fault = ret < 0 ? ret : -EIO;
	return r->fault;
}

/* Test fixture only. A scripted sensor trajectory progresses on its own
 * clock, not by reading back the commands. No MMIO or wall-clock activity.
 */
enum ct1105_boot_inject {
	CT_BOOT_NONE, CT_BOOT_DROP_PWM, CT_BOOT_PLL_BUSY, CT_BOOT_NO_VOLTAGE,
	CT_BOOT_BAD_MUX, CT_BOOT_BAD_TIME, CT_BOOT_STALE, CT_BOOT_NO_LOCK,
	CT_BOOT_BAD_RATE, CT_BOOT_BAD_SAMPLE, CT_BOOT_BAD_GROUP
};

struct ct1105_boot_ram {
	unsigned int epoch, inject, tick, next;
};

static inline int ct1105_boot_ram_claim(void *ctx, unsigned int epoch,
				       unsigned int *proof)
{
	struct ct1105_boot_ram *f = ctx;

	if (epoch != f->epoch || f->inject > CT_BOOT_BAD_GROUP)
		return -EINVAL;
	*proof = CT_BOOT_PROOFS;
	return 0;
}

static inline int ct1105_boot_ram_issue(void *ctx, unsigned int i, unsigned int val,
				       unsigned int nops, unsigned int *echo)
{
	struct ct1105_boot_ram *f = ctx;

	(void)nops;
	if (i != f->next++)
		return -EIO;
	if (f->inject != CT_BOOT_DROP_PWM || i != 1)
		*echo = val;
	return 0;
}

static inline int ct1105_boot_ram_observe(void *ctx, struct ct1105_boot_sample *s)
{
	struct ct1105_boot_ram *f = ctx;
	unsigned int phase = f->next == 5 ? 0 : f->next == 9 ? 1 :
		f->next == 30 ? 2 : f->next == 33 ? 3 : 4;
	unsigned int t = ++f->tick;

	*s = (struct ct1105_boot_sample){
		.epoch = f->inject == CT_BOOT_STALE ? 0 : f->epoch,
		.tick = f->inject == CT_BOOT_BAD_TIME ? 1 : t,
		.phase = phase, .valid = f->inject != CT_BOOT_BAD_SAMPLE,
		.rails = t >= 2 && f->inject != CT_BOOT_NO_VOLTAGE ? 7U : 0U,
		.locks = t >= 10 && f->inject != CT_BOOT_NO_LOCK ? 127U : 0U,
		.busy = t < 10 || f->inject == CT_BOOT_PLL_BUSY,
		.switched = t >= 6 && (phase < CT_BOOT_CPU || t != 13),
		.mux = phase < CT_BOOT_CPU || t < 14 || f->inject == CT_BOOT_BAD_MUX ? 4U : 0U,
		.rate = phase < CT_BOOT_CPU || t < 14 || f->inject == CT_BOOT_BAD_RATE ? 1U : 2U,
		.group = t >= 18 && f->inject != CT_BOOT_BAD_GROUP
	};
	return 0;
}

static inline int ct1105_power_boot_ram(unsigned int epoch, unsigned int fault,
				       struct ct1105_boot_receipt *r)
{
	struct ct1105_boot_ram ram = { .epoch = epoch, .inject = fault };
	const struct ct1105_boot_io io = {
		.ctx = &ram, .claim = ct1105_boot_ram_claim,
		.issue = ct1105_boot_ram_issue, .observe = ct1105_boot_ram_observe
	};

	return ct1105_power_boot(epoch, &io, r);
}

#endif
