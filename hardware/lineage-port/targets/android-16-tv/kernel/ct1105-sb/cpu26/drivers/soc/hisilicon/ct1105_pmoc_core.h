/* SPDX-License-Identifier: GPL-2.0-only */
/* Single owner. No allocation, sleeps, GPIO, clock or start-control writes. */
#ifndef CT1105_PMOC_CORE_H
#define CT1105_PMOC_CORE_H

#include "ct1105_pmoc_params.h"

#define PMOC_CODE_SIZE 0x6000U
#define PMOC_PARAM_OFF 0x7000U
#define PMOC_WAKE_OFF  0x7ff0U
#define PMOC_SRAM_SIZE 0x8000U
#define PMOC_WORDS     ((PMOC_CODE_SIZE + CT1105_PMOC_PARAM_BYTES + \
                         CT1105_PMOC_WAKE_BYTES) / 4U)

/* Offsets are relative to SRAM. These two tokens refer to separate registers. */
#define PMOC_GEN12     0x10000U
#define PMOC_MCU_BUSY  0x10004U

struct ct1105_pmoc_io {
	void *cookie;
	int (*read)(void *cookie, unsigned int off, ct1105_pmoc_u32 *val);
	int (*write)(void *cookie, unsigned int off, ct1105_pmoc_u32 val);
};

struct ct1105_pmoc_trial {
	/* The firmware must have been validated before binding this instance. */
	const unsigned char *firmware;
	struct ct1105_pmoc_io io;
	struct ct1105_pmoc_wake wake;
	ct1105_pmoc_u32 saved[PMOC_WORDS + 1];
	unsigned int used;
	int fault;
	int returned;
};

static inline int pmoc_idle(const struct ct1105_pmoc_io *io)
{
	ct1105_pmoc_u32 busy;
	int ret = io->read(io->cookie, PMOC_MCU_BUSY, &busy);

	if (ret)
		return ret;
	return busy ? -EBUSY : 0;
}

/* Stable indexing makes rollback independent of the point of failure. */
static inline unsigned int pmoc_offset(unsigned int index)
{
	if (!index)
		return PMOC_GEN12;
	index = (index - 1) * 4;
	if (index < PMOC_CODE_SIZE)
		return index;
	index -= PMOC_CODE_SIZE;
	if (index < CT1105_PMOC_PARAM_BYTES)
		return PMOC_PARAM_OFF + index;
	return PMOC_WAKE_OFF + index - CT1105_PMOC_PARAM_BYTES;
}

static inline int pmoc_selected(const struct ct1105_pmoc_packet *p, unsigned int off)
{
	if (off >= PMOC_PARAM_OFF && off < PMOC_PARAM_OFF + CT1105_PMOC_PARAM_BYTES)
		return !!(p->valid_words & (1U << ((off - PMOC_PARAM_OFF) / 4)));
	return 1;
}

static inline ct1105_pmoc_u32 pmoc_word(const struct ct1105_pmoc_packet *p,
					const unsigned char *code, unsigned int off)
{
	if (off == PMOC_GEN12)
		return p->gen12;
	if (off < PMOC_CODE_SIZE)
		return ct1105_pmoc_get_le32(code + off);
	if (off < PMOC_WAKE_OFF)
		return ct1105_pmoc_get_le32(p->data + (off - PMOC_PARAM_OFF));
	/* Poison all four result words, including elapsed seconds. */
	return 0xffffffffU;
}

static inline int pmoc_restore(struct ct1105_pmoc_trial *t,
			       const struct ct1105_pmoc_packet *p)
{
	const struct ct1105_pmoc_io *io = &t->io;
	ct1105_pmoc_u32 value;
	int ret, failed = 0;

	while (t->used) {
		unsigned int i = t->used - 1;
		unsigned int off = pmoc_offset(i);

		if (pmoc_selected(p, off)) {
			ret = pmoc_idle(io);
			if (ret)
				return ret;
			ret = io->write(io->cookie, off, t->saved[i]);
			if (ret || io->read(io->cookie, off, &value) || value != t->saved[i])
				failed = -EIO;
		}
		t->used--;
	}
	return failed;
}

/* Check ownership and verify every word before yielding control to BL31. */
static inline int pmoc_stage(struct ct1105_pmoc_trial *t,
			     const struct ct1105_pmoc_packet *p)
{
	const struct ct1105_pmoc_io *io = &t->io;
	ct1105_pmoc_u32 value;
	unsigned int i, off;
	int ret;

	for (i = 0; i <= PMOC_WORDS; i++) {
		off = pmoc_offset(i);
		if (!pmoc_selected(p, off))
			continue;
		ret = pmoc_idle(io);
		if (ret)
			return ret;
		ret = io->read(io->cookie, off, &t->saved[i]);
		if (ret)
			return ret;
		t->used = i + 1;
		ret = io->write(io->cookie, off, pmoc_word(p, t->firmware, off));
		if (ret)
			return ret;
	}
	for (i = 0; i <= PMOC_WORDS; i++) {
		off = pmoc_offset(i);
		if (!pmoc_selected(p, off))
			continue;
		ret = io->read(io->cookie, off, &value);
		if (ret)
			return ret;
		if (value != pmoc_word(p, t->firmware, off))
			return -EIO;
	}
	return pmoc_idle(io);
}

static inline int pmoc_read_result(struct ct1105_pmoc_trial *t, unsigned int seconds,
				   enum ct1105_pmoc_mode mode)
{
	unsigned char result[CT1105_PMOC_WAKE_BYTES];
	ct1105_pmoc_u32 word;
	unsigned int i, pass;
	int ret;

	/* The producer writes the key and elapsed time in different routines.
	 * Never accept a frame that changes during a confirmed handoff. */
	for (pass = 0; pass < 2; ++pass) {
		for (i = 0; i < sizeof(result); i += 4) {
			ret = t->io.read(t->io.cookie, PMOC_WAKE_OFF + i, &word);
			if (ret)
				return ret;
			if (pass && ct1105_pmoc_get_le32(result + i) != word)
				return -EIO;
			ct1105_pmoc_put_le32(result + i, word);
		}
	}
	ret = ct1105_pmoc_parse(&t->wake, result, sizeof(result));
	if (ret)
		return ret;
	/* p18 C51 stores the programmed count minus the remaining count.
	 * A partial countdown alone cannot corroborate a timer wake. */
	if (t->wake.seconds > seconds)
		return -EBADMSG;
	if (t->wake.reason == CT1105_PMOC_WAKE_TIMEOUT)
		return t->wake.seconds == seconds ? 0 : -EBADMSG;
	if (mode == CT1105_PMOC_TIMER_IR && t->wake.reason == CT1105_PMOC_WAKE_IR &&
	    t->wake.ir_code == CT1105_PMOC_IR_CODE)
		return 0;
	return -ENOMSG;
}

/*
 * The caller owns the controller exclusively from before stage to after return.
 * enter() is the original PSCI path, or a test double. On success do not write
 * to MCU RAM again: post-resume ownership belongs to the board, not this layer.
 */
static inline int ct1105_pmoc_run(struct ct1105_pmoc_trial *t, enum ct1105_pmoc_ca ca,
				  unsigned int seconds, enum ct1105_pmoc_mode mode,
				  int (*enter)(void *), void *context)
{
	struct ct1105_pmoc_packet p;
	int ret;

	if (!t || !t->firmware || !t->io.read || !t->io.write || !enter)
		return -EINVAL;
	if (t->fault || t->used)
		return -EBUSY;
	t->returned = 0;
	t->wake = (struct ct1105_pmoc_wake){ .reason = CT1105_PMOC_WAKE_INVALID };
	ret = ct1105_pmoc_pack(&p, ca, seconds, mode);
	if (ret)
		return ret;
	ret = pmoc_stage(t, &p);
	if (!ret)
		ret = enter(context);
	if (ret) {
		t->fault = pmoc_restore(t, &p);
		return t->fault ? t->fault : ret;
	}

	t->returned = 1;
	t->used = 0;
	ret = pmoc_read_result(t, seconds, mode);
	if (ret) {
		t->fault = ret;
		t->wake = (struct ct1105_pmoc_wake){ .reason = CT1105_PMOC_WAKE_INVALID };
	}
	return ret;
}

#endif
