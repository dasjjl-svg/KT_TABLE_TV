/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PHY_REPLAY_H
#define CT1105_PHY_REPLAY_H

#include "ct1105_ddr_boot.h"

/* Model RAM only. Start from zero for each trial. All fault indices are
 * one-based, zero disables injection. Counters count completed bus transfers.
 */
struct ct1105_phy_ram {
	ct1105_pmoc_u32 state[CT_DDR_STATE];
	volatile unsigned int command;
	unsigned int seeded, epoch, writes, reads, done;
	unsigned int fail_write, fail_read, corrupt_read, stuck;
	int fault;
};

/* TableTV.reg after the SPI wake polls, before SDK ddr_wakeup_restore().
 * The 20 lane words not targeted by the register table are assumed retained.
 */
static inline int ct1105_phy_seed(struct ct1105_phy_ram *p,
				  const ct1105_pmoc_u32 *before)
{
	unsigned int i;

	if (!p || !before)
		return -EINVAL;
	if (p->fault || p->seeded || p->epoch || p->writes || p->reads || p->done || p->command)
		return -EBUSY;
	for (i = 0; i < 52; i++)
		p->state[i] = i % 13 == 10 ? before[i] : i % 13 == 9 ? 0xb00 : 0;
	for (; i < 76; i++) {
		unsigned int j = (i - 52) % 6;

		p->state[i] = j < 4 ? before[i] : j == 4 ? 0x18 : 0x10;
	}
	p->state[76] = 0x20400e0d;
	p->seeded = 1;
	return 0;
}

/* Decode bus addresses independently of the table producer. XDATA words are
 * never pointers. Slot 77 is the command register, outside the state array.
 */
static inline unsigned int ct1105_phy_slot(unsigned int addr)
{
	unsigned int n, off;

	if (addr == 0xf8a3c070U)
		return 76;
	if (addr == 0xf8a3c004U)
		return 77;
	if (addr < 0xf8a3c200U || addr >= 0xf8a3c800U || (addr & 3))
		return 78;
	n = (addr - 0xf8a3c200U) >> 7;
	off = addr & 0x7f;
	if (n < 4) {
		if (off >= 0x10 && off <= 0x40)
			return 13 * n + ((off - 0x10) >> 2);
		if (off == 0x70 || off == 0x74)
			return 56 + n * 6 + ((off - 0x70) >> 2);
	} else if (n >= 8) {
		if (off >= 0x1c && off <= 0x24)
			return 52 + (n - 8) * 6 + ((off - 0x1c) >> 2);
		if (off == 0x40)
			return 55 + (n - 8) * 6;
	}
	return 78;
}

/* Validate the whole transaction before a single modeled write. */
static inline int ct1105_phy_plan(const struct ct1105_ddr_receipt *r, unsigned int epoch)
{
	unsigned int i;

	if (!r || !epoch || r->epoch != epoch)
		return -ESTALE;
	if (r->read_words != CT_DDR_WORDS || r->writes != 80 || r->readbacks != 77)
		return -EIO;
	for (i = 0; i < 80; i++)
		if (ct1105_phy_slot(r->addr[i]) != (i < 76 ? i : i < 78 ? 76U : 77U))
			return -EBADMSG;
	for (i = 0; i < 76; i++)
		if (r->value[i] != r->state[i])
			return -EBADMSG;
	if ((r->state[76] & 0x80000U) || r->value[76] != (r->state[76] | 0x80000U) ||
	    r->value[77] != r->state[76] || r->value[78] != 0x8000 || r->value[79])
		return -EBADMSG;
	return 0;
}

static inline int ct1105_phy_apply(struct ct1105_phy_ram *p,
				   const struct ct1105_ddr_receipt *r, unsigned int epoch)
{
	volatile ct1105_pmoc_u32 *bank;
	unsigned int i;
	int ret;

	if (!p)
		return -EINVAL;
	if (p->fault)
		return p->fault;
	if (p->seeded != 1 || p->epoch || p->writes || p->reads || p->command || p->done)
		return -EBUSY;
	p->epoch = epoch;
	ret = ct1105_phy_plan(r, epoch);
	if (ret)
		goto failed;
	if (p->fail_write > 80 || p->fail_read > 77 || p->corrupt_read > 77 || p->stuck > 1) {
		ret = -EINVAL;
		goto failed;
	}
	bank = p->state;
	for (i = 0; i < 80; i++) {
		unsigned int slot = ct1105_phy_slot(r->addr[i]);

		ret = -EIO;
		if (p->fail_write == i + 1)
			goto failed;
		if (slot < 77)
			bank[slot] = r->value[i];
		else if (slot == 77) {
			if (i != 79 || !p->stuck)
				p->command = r->value[i];
		} else {
			goto failed;
		}
		p->writes++;
		if (i == 79 && p->command) {
			ret = -ETIMEDOUT;
			goto failed;
		}
	}
	/* Separate pass over a fixed register order, independent of receipt addresses. */
	for (i = 0; i < 77; i++) {
		ct1105_pmoc_u32 sample;

		ret = -EIO;
		if (p->fail_read == i + 1)
			goto failed;
		sample = bank[i];
		p->reads++;
		if (p->corrupt_read == i + 1)
			sample ^= 1;
		if (sample != r->state[i])
			goto failed;
	}
	p->done = 1;
	return 0;
failed:
	p->fault = ret;
	return ret;
}

static inline int ct1105_phy_check(const struct ct1105_phy_ram *p,
				   const struct ct1105_ddr_receipt *r, unsigned int epoch)
{
	unsigned int i;
	int ret;

	if (!p)
		return -EINVAL;
	if (p->fault)
		return p->fault;
	ret = ct1105_phy_plan(r, epoch);
	if (ret)
		return ret;
	if (p->epoch != epoch || p->seeded != 1 || p->done != 1 ||
	    p->writes != 80 || p->reads != 77 || p->command)
		return -EIO;
	for (i = 0; i < 77; i++)
		if (p->state[i] != r->state[i])
			return -EIO;
	return 0;
}
#endif
