/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PMOC_RETURN_H
#define CT1105_PMOC_RETURN_H
#include "ct1105_pmoc_board.h"
#include "ct1105_power_boot.h"
#include "ct1105_ddr_boot.h"
#include "ct1105_gpio_return.h"

/* Consumer contract at the early firmware boundary. No blind repair in
 * Linux. A supplier must hold the sole SYSCTRL/IR lease, including against
 * the MCU, and serialize the compare and masked update in one operation.
 */
#define CT_IR_MASK (CT_IR_CLOCK | CT_IR_RESET)
#define CT_SPI_SYS48 0x60001151U
#define CT_C51_SYS48 0x60001161U

struct ct1105_ir_state {
	unsigned int epoch, clk, mux, gen;
	unsigned int owner, stopped, irq_masked, spi_applied;
	unsigned int enabled, busy, pending;
};

struct ct1105_ir_io {
	void *ctx;
	int (*read)(void *, struct ct1105_ir_state *);
	int (*update)(void *, unsigned int epoch, unsigned int expected,
		      unsigned int mask, unsigned int value);
};

struct ct1105_ir_receipt {
	unsigned int epoch, initial, final, writes, done;
	int fault;
};

struct ct1105_return {
	struct ct1105_boot_receipt power;
	struct ct1105_ddr_receipt ddr;
	struct ct1105_gpio_receipt gpio;
	struct ct1105_ir_receipt ir;
	int fault;
};

static inline int ct1105_ir_guard(const struct ct1105_ir_state *s, unsigned int epoch)
{
	if (!epoch || s->epoch != epoch)
		return -ESTALE;
	if (s->gen != CT1105_PMOC_GEN12 || (s->mux & (CT_PANEL_MUX | CT_IR_MUX)) ||
	    s->owner != 1 || s->stopped != 1 || s->irq_masked != 1 ||
	    s->enabled || s->busy || s->pending)
		return -EBUSY;
	if (s->clk == CT_C51_SYS48)
		return 0;
	return s->clk == CT_SPI_SYS48 && s->spi_applied == 1 ? 0 : -EBUSY;
}

static inline int ct1105_ir_samples(const struct ct1105_ir_io *io, unsigned int epoch,
				    unsigned int *value)
{
	struct ct1105_ir_state s = { 0 };
	unsigned int i, prev = 0;
	int ret;

	for (i = 0; i < 2; i++) {
		s = (struct ct1105_ir_state){ 0 };
		ret = io->read(io->ctx, &s);
		if (!ret)
			ret = ct1105_ir_guard(&s, epoch);
		if (ret)
			return ret;
		if (i && prev != s.clk)
			return -EAGAIN;
		prev = s.clk;
	}
	*value = prev;
	return 0;
}

static inline int ct1105_ir_return(const struct ct1105_ir_io *io, unsigned int epoch,
				   struct ct1105_ir_receipt *r)
{
	int ret;

	if (!io || !io->read || !io->update || !epoch || !r)
		return -EINVAL;
	if (r->epoch || r->fault || r->done || r->writes)
		return -EBUSY;
	r->epoch = epoch;
	ret = ct1105_ir_samples(io, epoch, &r->initial);
	if (!ret && r->initial == CT_SPI_SYS48) {
		r->writes++;
		ret = io->update(io->ctx, epoch, r->initial, CT_IR_MASK, CT_IR_RESET);
	}
	if (!ret)
		ret = ct1105_ir_samples(io, epoch, &r->final);
	if (!ret && (r->final != CT_C51_SYS48 || ((r->initial ^ r->final) & ~CT_IR_MASK)))
		ret = -EIO;
	r->done = !ret;
	r->fault = ret;
	return ret;
}

/* Check a single producer epoch before accepting the wake record, then
 * again before releasing owners. Linux separately samples the real bus,
 * panel, GEN16, DDR data and watch page. No write callback used here.
 */
static inline int ct1105_return_check(struct ct1105_return *r, unsigned int epoch,
				       const struct ct1105_gpio_io *gpio,
				       const struct ct1105_ir_io *ir)
{
	unsigned int clk;
	int ret;

	if (!r || !epoch || !ir || !ir->read)
		return -EINVAL;
	if (r->fault)
		return r->fault;
	ret = ct1105_power_boot_check(epoch, &r->power);
	if (!ret && (r->ddr.epoch != epoch || r->ir.epoch != epoch))
		ret = -ESTALE;
	if (!ret && (r->ddr.read_words != CT_DDR_WORDS || r->ddr.writes != CT_DDR_WRITES ||
		     r->ddr.readbacks != CT_DDR_STATE || r->ir.fault || r->ir.done != 1 ||
		     r->ir.final != CT_C51_SYS48 ||
		     (r->ir.initial != CT_SPI_SYS48 && r->ir.initial != CT_C51_SYS48) ||
		     r->ir.writes != (r->ir.initial == CT_SPI_SYS48)))
		ret = -EIO;
	if (!ret)
		ret = ct1105_gpio_confirm(gpio, epoch, &r->gpio);
	if (!ret)
		ret = ct1105_ir_samples(ir, epoch, &clk);
	if (!ret && clk != r->ir.final)
		ret = -EIO;
	r->fault = ret;
	return ret;
}
#endif
