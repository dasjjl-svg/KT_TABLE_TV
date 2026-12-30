/* SPDX-License-Identifier: GPL-2.0-only */
/* CT1105 GPIO5 handback. No MMIO, clock, MCU control, or output operation. */
#ifndef CT1105_GPIO_RETURN_H
#define CT1105_GPIO_RETURN_H

#ifdef __KERNEL__
#include <linux/errno.h>
#else
#include <errno.h>
#endif

#define CT_GPIO_BUS_MASK 3U
#define CT_GPIO_PANEL_MASK 7U
#define CT_GPIO_MUX_MASK 0x4cU

struct ct1105_gpio_state {
	unsigned int start, stopped, owner, mux, dir, levels;
};

struct ct1105_gpio_receipt {
	unsigned int epoch, started, done, released;
	unsigned int prior_dir, dir, levels;
	int fault;
};

/* Caller serializes the transaction. Each callback is bounded and non-sleeping.
 * proof: report current MCU_START, separate positive stop evidence, an exclusive
 * lease for this epoch and panel mux, before touching GPIO. A zero START alone
 * is insufficient. The lease must protect the entire operation against restart.
 * pins: report all eight directions and actual sampled levels after settling.
 * release: atomically check the lease, proofs and expected direction again,
 * then clear only the specified direction bits. No DATA writes or forced stop.
 */
struct ct1105_gpio_io {
	void *context;
	int (*proof)(void *, unsigned int, struct ct1105_gpio_state *);
	int (*pins)(void *, unsigned int, unsigned int *, unsigned int *);
	int (*release)(void *, unsigned int, unsigned int, unsigned int);
};

static inline int ct1105_gpio_proven(const struct ct1105_gpio_state *s)
{
	return !s->start && s->stopped == 1 && s->owner == 1 &&
	       !(s->mux & CT_GPIO_MUX_MASK) ? 0 : -EBUSY;
}

static inline int ct1105_gpio_guard(const struct ct1105_gpio_io *io, unsigned int epoch)
{
	struct ct1105_gpio_state s = { .start = ~0U, .mux = ~0U };
	int rc;

	if (!epoch || !io || !io->proof || !io->pins || !io->release)
		return -EINVAL;
	rc = io->proof(io->context, epoch, &s);
	return rc ? rc : ct1105_gpio_proven(&s);
}

static inline int ct1105_gpio_pins(const struct ct1105_gpio_io *io, unsigned int epoch,
				   unsigned int *dir, unsigned int *levels)
{
	int rc = ct1105_gpio_guard(io, epoch);

	if (rc)
		return rc;
	*dir = *levels = ~0U;
	rc = io->pins(io->context, epoch, dir, levels);
	if (rc)
		return rc;
	if (*dir > 255 || *levels > 255 || (*dir & 4U) || !(*levels & 4U))
		return -EIO;
	return 0;
}

static inline int ct1105_gpio_valid(const struct ct1105_gpio_receipt *r, unsigned int epoch)
{
	if (!r || !epoch)
		return -EINVAL;
	if (r->fault)
		return r->fault;
	if (r->epoch != epoch || r->started != 1 || r->done != 1 ||
	    r->prior_dir > 255 || r->released != (r->prior_dir & CT_GPIO_BUS_MASK) ||
	    r->dir != (r->prior_dir & ~CT_GPIO_BUS_MASK) || (r->dir & CT_GPIO_PANEL_MASK) ||
	    r->levels > 255 || (r->levels & CT_GPIO_PANEL_MASK) != CT_GPIO_PANEL_MASK)
		return -EIO;
	return 0;
}

static inline int ct1105_gpio_verify_pins(const struct ct1105_gpio_io *io,
					  struct ct1105_gpio_receipt *r)
{
	unsigned int n, dir, levels;
	int rc;

	for (n = 0; n < 2; n++) {
		rc = ct1105_gpio_pins(io, r->epoch, &dir, &levels);
		if (rc)
			return rc;
		if (dir != (r->prior_dir & ~CT_GPIO_BUS_MASK) ||
		    (levels & CT_GPIO_PANEL_MASK) != CT_GPIO_PANEL_MASK)
			return -EIO;
		r->dir = dir;
		r->levels = levels;
	}
	return ct1105_gpio_guard(io, r->epoch);
}

/* One zero-initialized receipt per transaction. A failed lease or readback
 * quarantines the bank. Caller must retain this fault, never retry or undo.
 */
static inline int ct1105_gpio_return(const struct ct1105_gpio_io *io, unsigned int epoch,
				     struct ct1105_gpio_receipt *r)
{
	unsigned int levels, mask;
	int rc;

	if (!r)
		return -EINVAL;
	if (r->started || r->fault || r->done || r->epoch)
		return -EBUSY;
	r->started = 1;
	r->epoch = epoch;
	r->released = 0;
	rc = ct1105_gpio_pins(io, epoch, &r->prior_dir, &levels);
	/* A LOW already on an input cannot be corrected by releasing outputs. */
	if (!rc && ((levels | r->prior_dir) & CT_GPIO_BUS_MASK) != CT_GPIO_BUS_MASK)
		rc = -EIO;
	if (!rc) {
		mask = r->prior_dir & CT_GPIO_BUS_MASK;
		if (mask) {
			rc = ct1105_gpio_guard(io, epoch);
			if (!rc)
				rc = io->release(io->context, epoch, r->prior_dir, mask);
			if (!rc)
				r->released = mask;
		}
	}
	if (!rc)
		rc = ct1105_gpio_verify_pins(io, r);
	r->fault = rc;
	r->done = !rc;
	return rc;
}

/* Recheck before resuming other owners. Never release a second time. */
static inline int ct1105_gpio_confirm(const struct ct1105_gpio_io *io, unsigned int epoch,
				      struct ct1105_gpio_receipt *r)
{
	int rc = ct1105_gpio_valid(r, epoch);

	if (!rc)
		rc = ct1105_gpio_verify_pins(io, r);
	if (r && rc && !r->fault) {
		r->fault = rc;
		r->done = 0;
	}
	return rc;
}

/* Synthetic RAM provider. Pullups describe the newly sampled inputs only.
 * Never populate these proof fields from an assumed board reset value.
 */
struct ct1105_gpio_ram {
	unsigned int epoch;
	struct ct1105_gpio_state state;
	unsigned int pullups, writes;
};

static inline int ct1105_gpio_ram_proof(void *arg, unsigned int epoch,
					struct ct1105_gpio_state *s)
{
	struct ct1105_gpio_ram *g = arg;

	if (!g || !epoch || g->epoch != epoch)
		return -EBUSY;
	*s = g->state;
	return 0;
}

static inline int ct1105_gpio_ram_pins(void *arg, unsigned int epoch, unsigned int *dir,
				       unsigned int *levels)
{
	struct ct1105_gpio_ram *g = arg;

	if (!g || g->epoch != epoch || ct1105_gpio_proven(&g->state))
		return -EBUSY;
	*dir = g->state.dir;
	*levels = g->state.levels;
	return 0;
}

static inline int ct1105_gpio_ram_release(void *arg, unsigned int epoch,
					  unsigned int expected, unsigned int mask)
{
	struct ct1105_gpio_ram *g = arg;

	if (!g || !epoch || g->epoch != epoch || ct1105_gpio_proven(&g->state) ||
	    g->state.dir != expected || !mask || mask != (expected & CT_GPIO_BUS_MASK))
		return -EBUSY;
	g->state.dir &= ~mask;
	g->state.levels = (g->state.levels & ~mask) | (g->pullups & mask);
	g->writes++;
	return 0;
}

static inline struct ct1105_gpio_io ct1105_gpio_ram_io(struct ct1105_gpio_ram *g)
{
	return (struct ct1105_gpio_io) {
		.context = g,
		.proof = ct1105_gpio_ram_proof,
		.pins = ct1105_gpio_ram_pins,
		.release = ct1105_gpio_ram_release,
	};
}
#endif
