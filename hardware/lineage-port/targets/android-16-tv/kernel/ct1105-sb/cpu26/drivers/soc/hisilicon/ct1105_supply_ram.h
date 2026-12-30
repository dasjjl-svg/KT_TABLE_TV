/* SPDX-License-Identifier: GPL-2.0-only */
/* Synthetic TableTV.reg devices. Addresses are keys, never pointers. */
#ifndef CT1105_SUPPLY_RAM_H
#define CT1105_SUPPLY_RAM_H
#include "ct1105_power_boot.h"

static const unsigned int ct1105_supply_addr[23] = {
	0xf8a220c8U, 0xf8a23018U, 0xf8a2301cU, 0xf8a23020U, 0xf8a23024U,
	0xf8000000U, 0xf8a22048U, 0xf8a22058U,
	0xf8a22004U, 0xf8a22000U, 0xf8a2200cU, 0xf8a22008U,
	0xf8a22014U, 0xf8a22010U, 0xf8a22024U, 0xf8a22020U,
	0xf8a2202cU, 0xf8a22028U, 0xf8a22034U, 0xf8a22030U,
	0xf8a2203cU, 0xf8a22038U, 0xf8a22128U
};

static const unsigned char ct1105_supply_slot[35] = {
	0, 1, 2, 3, 4, 5, 6, 6, 7,
	8, 9, 8, 10, 11, 10, 12, 13, 12, 14, 15, 14,
	16, 17, 16, 18, 19, 18, 20, 21, 20, 7, 6, 6, 22, 22
};

struct ct1105_supply_ram {
	unsigned int epoch, inject, writes, checks, tick, age, nops;
	unsigned int regs[23], edges;
	struct ct1105_boot_sample sense;
	int fault;
};

/* Read back every currently programmed register, including the latest of
 * repeated writes. The separate edge mask records completed transitions.
 */
static inline int ct1105_supply_bank(const struct ct1105_supply_ram *s)
{
	unsigned int seen = 0, i = s->writes;

	if (i > 35)
		return -EINVAL;
	while (i) {
		unsigned int k = ct1105_supply_slot[--i];

		if (!(seen & (1U << k)) && s->regs[k] != ct1105_boot_request[i])
			return -EIO;
		seen |= 1U << k;
	}
	return 0;
}

static inline int ct1105_supply_claim(void *ctx, unsigned int epoch, unsigned int *proof)
{
	struct ct1105_supply_ram *s = ctx;

	if (s->epoch != epoch || s->inject > CT_BOOT_BAD_GROUP)
		return -EINVAL;
	*proof = CT_BOOT_PROOFS; /* simulation assumptions only */
	return 0;
}

static inline int ct1105_supply_write(struct ct1105_supply_ram *s, unsigned int addr,
				      unsigned int val, unsigned int nops, unsigned int *echo)
{
	unsigned int i = s->writes, k, expected;

	if (i >= 35 || ct1105_supply_bank(s))
		return -EIO;
	for (k = 0; k < 23 && ct1105_supply_addr[k] != addr; k++)
		;
	expected = k >= 1 && k <= 4 ? 100U :
		(k >= 9 && k <= 21 && (k & 1U) ? 1000U : 0U);
	if (k != ct1105_supply_slot[i] || val != ct1105_boot_request[i] ||
	    nops != expected || (s->inject == CT_BOOT_DROP_PWM && i == 1))
		return -EIO;
	/* Check the old state *before* replacing a setup word or mux request. */
	if ((k == 6 || k == 22) && (val & 0x400U)) {
		if (s->regs[k] != (val & ~0x400U))
			return -EIO;
		s->edges |= k == 22 ? 512U : ((val & 7U) ? 128U : 256U);
	}
	if (k >= 8 && k <= 20 && !(k & 1U) && !(val & (1U << 20))) {
		if (!(s->regs[k] & (1U << 20)) || !s->regs[k+1])
			return -EIO;
		s->edges |= 1U << ((k-8)/2);
	}
	s->regs[k] = val;
	*echo = s->regs[k];
	s->nops += nops;
	s->age = 0;
	s->writes++;
	return 0;
}

static inline int ct1105_supply_issue(void *ctx, unsigned int i, unsigned int val,
				      unsigned int nops, unsigned int *echo)
{
	struct ct1105_supply_ram *s = ctx;

	if (i >= 35 || i != s->writes)
		return -EIO;
	return ct1105_supply_write(s, ct1105_supply_addr[ct1105_supply_slot[i]],
				   val, nops, echo);
}

/* The second tick after each command group latches a synthetic response.
 * The rate is a profile identifier. No measured Hz or voltage is inferred.
 */
static inline void ct1105_supply_settle(struct ct1105_supply_ram *s,
					unsigned int phase)
{
	struct ct1105_boot_sample *v = &s->sense;
	unsigned int j, f = s->inject;

	v->rails = 0;
	if (s->regs[0] == 1 && s->regs[4] == 0x915 && f != CT_BOOT_NO_VOLTAGE)
		for (j = 0; j < 3; j++)
			if (s->regs[1+j] == ct1105_boot_request[1+j])
				v->rails |= 1U << j;
	if (phase >= CT_BOOT_XTAL) {
		v->switched = !!(s->regs[6] & 0x400U);
		v->mux = s->regs[6] & 7U;
		v->rate = v->mux == 4 ? 1U : 2U;
	}
	if (phase >= CT_BOOT_PLL) {
		v->locks = f == CT_BOOT_NO_LOCK ? 0 : (s->edges & 127U);
		v->busy = f == CT_BOOT_PLL_BUSY || v->locks != 127;
	}
	if (phase >= CT_BOOT_CPU) {
		if (f == CT_BOOT_BAD_MUX)
			v->mux = 4;
		if (f == CT_BOOT_BAD_RATE)
			v->rate = 1;
	}
	if (phase == CT_BOOT_FINAL)
		v->group = s->edges == 1023 && s->regs[7] == 0x729 &&
			   s->regs[22] == 0x600 && f != CT_BOOT_BAD_GROUP;
}

static inline int ct1105_supply_observe(void *ctx, struct ct1105_boot_sample *out)
{
	struct ct1105_supply_ram *s = ctx;
	struct ct1105_boot_sample *v = &s->sense;
	unsigned int n = s->writes, phase;

	if (ct1105_supply_bank(s) || s->tick == ~0U || s->age == ~0U)
		return -EIO;
	switch (n) {
	case 5: phase = CT_BOOT_RAILS; break;
	case 9: phase = CT_BOOT_XTAL; break;
	case 30: phase = CT_BOOT_PLL; break;
	case 33: phase = CT_BOOT_CPU; break;
	case 35: phase = CT_BOOT_FINAL; break;
	default: return -EIO;
	}
	if (++s->age == 2)
		ct1105_supply_settle(s, phase);
	v->epoch = s->inject == CT_BOOT_STALE ? 0 : s->epoch;
	v->valid = s->inject != CT_BOOT_BAD_SAMPLE;
	v->phase = phase;
	s->tick++;
	v->tick = s->inject == CT_BOOT_BAD_TIME ? 1 : s->tick;
	*out = *v;
	return 0;
}

static inline int ct1105_supply_boot(struct ct1105_supply_ram *s, unsigned int epoch,
				     unsigned int fault, struct ct1105_boot_receipt *r)
{
	const struct ct1105_boot_io io = {
		.ctx = s, .claim = ct1105_supply_claim,
		.issue = ct1105_supply_issue, .observe = ct1105_supply_observe
	};

	if (!s || !epoch || !r)
		return -EINVAL;
	if (s->epoch || s->fault || s->writes || s->tick)
		return -EBUSY;
	*s = (struct ct1105_supply_ram){ .epoch = epoch, .inject = fault };
	s->fault = ct1105_power_boot(epoch, &io, r);
	return s->fault;
}

/* Re-observe the retained RAM device twice without reissuing a command.
 * Any discrepancy quarantines this model for the remainder of the epoch.
 */
static inline int ct1105_supply_confirm(struct ct1105_supply_ram *s, unsigned int epoch)
{
	struct ct1105_boot_sample v;
	unsigned int j;

	if (!s)
		return -EINVAL;
	if (s->fault)
		return s->fault;
	if (!epoch || s->epoch != epoch || s->inject || s->writes != 35 ||
	    s->edges != 1023 || s->nops != 7400 || s->checks >= 0x7ffffff0U ||
	    s->tick != 20 + 2*s->checks || s->age != 4 + 2*s->checks ||
	    s->sense.epoch != epoch || s->sense.phase != CT_BOOT_FINAL ||
	    s->sense.valid != 1 || s->sense.tick != s->tick)
		goto fail;
	for (j = 0; j < 2; j++) {
		unsigned int next_tick = s->tick + 1;

		if (ct1105_supply_observe(s, &v) || v.tick != next_tick ||
		    v.epoch != epoch || v.phase != CT_BOOT_FINAL ||
		    ct1105_boot_observed(&v, CT_BOOT_FINAL) != 1)
			goto fail;
	}
	s->checks++;
	return 0;
fail:
	s->fault = -EIO;
	return -EIO;
}
#endif
