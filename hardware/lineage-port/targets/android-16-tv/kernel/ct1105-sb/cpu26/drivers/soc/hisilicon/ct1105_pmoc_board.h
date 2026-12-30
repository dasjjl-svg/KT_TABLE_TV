/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PMOC_BOARD_H
#define CT1105_PMOC_BOARD_H

#include "ct1105_pmoc_core.h"
struct device;

/* Qualification is a property of the board port, never supplied via a
 * userspace setting or the device tree. Unknown does not mean non-CA.
 */
struct ct1105_qualification {
	enum ct1105_pmoc_ca chip_class;
	int exclusive_sram;
	int pm_scratch;
	int ddr_resume;
	int dma_quiescence;
	int voltage_clocks;
	int return_before_pl061;
	int ir_handoff;
};

struct ct1105_pmoc_board {
	struct ct1105_qualification verified;
	enum ct1105_pmoc_mode mode;
	unsigned int seconds;
	int (*take_gen)(struct device *);
	int (*snapshot)(struct device *, ct1105_pmoc_u32 *, ct1105_pmoc_u32 *);
	int (*read_gen)(struct device *, ct1105_pmoc_u32 *);
	int (*write_gen)(struct device *, ct1105_pmoc_u32);
	int (*drop_gen)(struct device *);
	int (*take_panel)(struct device *);
	int (*check_panel)(struct device *);
	int (*drop_panel)(struct device *, int safe);
	int (*take_ir)(struct device *);
	int (*check_ir)(struct device *);
	int (*drop_ir)(struct device *, int safe);
};

struct ct1105_control {
	const struct ct1105_pmoc_board *board;
	struct device *dev;
	struct ct1105_pmoc_trial *trial;
	int gen, panel, ir, fault;
	unsigned int checks;
	ct1105_pmoc_u32 saved_gen;
};

#define CT_PANEL_MUX ((1U << 2) | (1U << 3) | (1U << 6))
#define CT_IR_MUX (1U << 5)
#define CT_IR_CLOCK (1U << 4)
#define CT_IR_RESET (1U << 5)

static inline int ct1105_qualified(const struct ct1105_control *c)
{
	const struct ct1105_pmoc_board *b = c->board;
	const struct ct1105_qualification *q;
	struct ct1105_pmoc_packet packet;

	if (!b || !c->dev || !c->trial || !b->take_gen || !b->snapshot ||
	    !b->read_gen || !b->write_gen || !b->drop_gen || !b->take_panel ||
	    !b->check_panel || !b->drop_panel || !b->take_ir || !b->check_ir ||
	    !b->drop_ir || !c->trial->io.read ||
	    !c->trial->io.write)
		return -EINVAL;
	if (c->fault || c->trial->fault || c->trial->used || c->gen || c->panel || c->ir)
		return -EBUSY;
	q = &b->verified;
	if (q->chip_class != CT1105_PMOC_NON_CA || !q->exclusive_sram ||
	    !q->ddr_resume || !q->dma_quiescence || !q->voltage_clocks ||
	    !q->return_before_pl061 || !q->pm_scratch || !q->ir_handoff)
		return -EOPNOTSUPP;
	if (!c->trial->firmware)
		return -ENOENT;
	return ct1105_pmoc_pack(&packet, q->chip_class, b->seconds, b->mode);
}

/* Snapshot also checks SYSID via the controller's existing mapping. Bits
 * 2,3,6 select the panel GPIOs. Bit 4 is GPIO5_5 and is unrelated.
 * At entry the Linux IR receiver must already be clock gated and reset.
 */
static inline int ct1105_bus_check(struct ct1105_control *c)
{
	ct1105_pmoc_u32 mux, clk;
	int ret;

	if (!c->gen)
		return -EPERM;
	if (c->fault)
		return c->fault;
	ret = c->board->snapshot(c->dev, &mux, &clk);
	if (!ret && ((mux & (CT_PANEL_MUX | CT_IR_MUX)) ||
		     (clk & (CT_IR_CLOCK | CT_IR_RESET)) != CT_IR_RESET))
		ret = -EBUSY;
	if (!ret)
		ret = pmoc_idle(&c->trial->io);
	/* Do not forget even a transient loss of ownership across PM phases. */
	if (ret)
		c->fault = ret;
	return ret;
}

/* No retries on a failed release. Mark the port unusable until reboot.
 * Panel release records whether Linux may resume polling in .complete.
 */
static inline int ct1105_release_early(struct ct1105_control *c)
{
	const struct ct1105_pmoc_board *b = c->board;
	int ret, rc;

	if (!c->gen)
		return 0;
	ret = ct1105_bus_check(c);
	if (!ret && c->panel) {
		ct1105_pmoc_u32 gen;

		ret = b->read_gen(c->dev, &gen);
		if (!ret && gen != (c->trial->returned ? CT1105_PMOC_GEN12 : c->saved_gen))
			ret = -EIO;
	}
	/* Even before claim, both devices have completed normal suspend.
	 * A bad initial snapshot must prevent their automatic resume.
	 */
	if (c->ir || ret) {
		rc = b->drop_ir(c->dev, !ret && !c->trial->fault && !c->trial->used);
		c->ir = 0;
		if (!ret)
			ret = rc;
	}
	if (c->panel || ret) {
		rc = b->drop_panel(c->dev, !ret && !c->trial->fault && !c->trial->used);
		c->panel = 0;
		if (!ret)
			ret = rc;
	}
	rc = b->drop_gen(c->dev);
	c->gen = 0;
	if (!ret)
		ret = rc;
	if (ret)
		c->fault = ret;
	return ret;
}

static inline int ct1105_claim_late(struct ct1105_control *c)
{
	const struct ct1105_pmoc_board *b = c->board;
	int ret = ct1105_qualified(c);
	int err;

	if (ret)
		return ret;
	c->trial->returned = 0;
	c->trial->wake = (struct ct1105_pmoc_wake){ .reason = CT1105_PMOC_WAKE_INVALID };
	c->checks = 0;
	ret = b->take_gen(c->dev);
	if (ret)
		return ret;
	c->gen = 1;
	ret = ct1105_bus_check(c);
	if (!ret)
		ret = b->read_gen(c->dev, &c->saved_gen);
	if (!ret)
		ret = b->take_panel(c->dev);
	if (!ret) {
		c->panel = 1;
		ret = b->take_ir(c->dev);
		if (!ret) {
			c->ir = 1;
			return 0;
		}
	}
	err = ct1105_release_early(c);
	return err ? err : ret;
}

static inline int ct1105_ready_noirq(struct ct1105_control *c)
{
	ct1105_pmoc_u32 gen;
	int ret;

	if (!c->gen || !c->panel || !c->ir || c->checks >= 2 || c->fault)
		return -EPERM;
	ret = ct1105_bus_check(c);
	if (!ret)
		ret = c->board->check_panel(c->dev);
	if (!ret)
		ret = c->board->check_ir(c->dev);
	if (!ret)
		ret = c->board->read_gen(c->dev, &gen);
	if (!ret && gen != (c->checks ? CT1105_PMOC_GEN12 : c->saved_gen)) {
		c->fault = -EIO;
		return -EIO;
	}
	if (!ret)
		c->checks++;
	return ret;
}

static inline int ct1105_link_read(struct ct1105_control *c, ct1105_pmoc_u32 *v)
{
	int ret;

	if (!c->gen || !c->panel || !c->ir || !c->checks || c->fault)
		return -EPERM;
	ret = c->board->read_gen(c->dev, v);
	if (!ret && !c->trial->used && *v != c->saved_gen) {
		c->fault = -EIO;
		return -EIO;
	}
	return ret;
}

static inline int ct1105_link_write(struct ct1105_control *c, ct1105_pmoc_u32 v)
{
	ct1105_pmoc_u32 live;
	int ret;

	if (!c->gen || !c->panel || !c->ir || !c->checks || c->fault || c->trial->returned ||
	    (v != CT1105_PMOC_GEN12 && v != c->saved_gen))
		return -EPERM;
	/* Never overwrite a third value discovered during stage or rollback. */
	ret = c->board->read_gen(c->dev, &live);
	if (ret)
		return ret;
	if (live != c->saved_gen && (v != c->saved_gen || live != CT1105_PMOC_GEN12)) {
		c->fault = -EIO;
		return -EIO;
	}
	return c->board->write_gen(c->dev, v);
}

#ifdef __KERNEL__
int ct1105_pmoc_psci_enter(int (*enter)(void *), void *arg);
int ct1105_pmoc_register_board(void);
#endif
#endif
