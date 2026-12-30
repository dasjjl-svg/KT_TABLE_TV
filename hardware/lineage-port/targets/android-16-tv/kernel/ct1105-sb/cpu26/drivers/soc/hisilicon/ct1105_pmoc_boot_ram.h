/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PMOC_BOOT_RAM_H
#define CT1105_PMOC_BOOT_RAM_H
#include "ct1105_pmoc_return.h"
#include "ct1105_pmoc_publish.h"
#include "ct1105_phy_replay.h"
#include "ct1105_supply_ram.h"
#ifdef __KERNEL__
#include <linux/string.h>
#else
#include <string.h>
#endif

/* Only included by dummy-virt and host tests. This is a simulated early
 * boot producer. The assumptions below do not qualify any real platform.
 */
struct ct1105_boot_model {
	struct ct1105_return result;
	struct ct1105_gpio_ram gpio;
	struct ct1105_ir_state ir;
	struct ct1105_publication pub;
	struct ct1105_phy_ram phy;
	struct ct1105_supply_ram supply;
	unsigned int issued, power_fault, drop, ir_reads, updates;
	ct1105_pmoc_u32 table[2][CT_DDR_WORDS];
};

static inline int ct1105_model_read(void *ctx, struct ct1105_ir_state *s)
{
	struct ct1105_boot_model *m = ctx;

	if (ct1105_gpio_proven(&m->gpio.state) || m->gpio.epoch != m->ir.epoch)
		return -EBUSY;
	*s = m->ir;
	m->ir_reads++;
	return 0;
}

static inline int ct1105_model_update(void *ctx, unsigned int epoch, unsigned int expected,
				      unsigned int mask, unsigned int value)
{
	struct ct1105_boot_model *m = ctx;

	if (expected != CT_SPI_SYS48 || mask != CT_IR_MASK || value != CT_IR_RESET ||
	    m->updates || m->ir.clk != expected || ct1105_ir_guard(&m->ir, epoch) ||
	    ct1105_gpio_proven(&m->gpio.state) || m->gpio.epoch != epoch ||
	    (m->gpio.state.dir & 7U) || (m->gpio.state.levels & 7U) != 7U)
		return -EBUSY;
	m->updates++;
	if (!m->drop)
		m->ir.clk = (m->ir.clk & ~mask) | value;
	return 0;
}

static inline struct ct1105_ir_io ct1105_model_ir(struct ct1105_boot_model *m)
{
	return (struct ct1105_ir_io){ m, ct1105_model_read, ct1105_model_update };
}

static inline void ct1105_model_begin(struct ct1105_boot_model *m, unsigned int epoch,
				     unsigned int gen, unsigned int mux, unsigned int start,
				     unsigned int stopped)
{
	memset(m, 0, sizeof(*m));
	m->pub.epoch = epoch;
	m->gpio = (struct ct1105_gpio_ram){
		.epoch = epoch, .pullups = 7,
		.state = { .start = start, .stopped = stopped, .owner = 1,
			   .mux = mux, .dir = 0x83, .levels = 7 },
	};
	m->ir = (struct ct1105_ir_state){
		.epoch = epoch, .clk = CT_SPI_SYS48, .mux = mux, .gen = gen,
		.owner = 1, .stopped = stopped, .irq_masked = 1, .spi_applied = 1,
	};
}

static inline int ct1105_model_confirm(struct ct1105_boot_model *m, unsigned int epoch)
{
	struct ct1105_gpio_io gpio = ct1105_gpio_ram_io(&m->gpio);
	struct ct1105_ir_io ir = ct1105_model_ir(m);
	int ret = ct1105_return_check(&m->result, epoch, &gpio, &ir);

	if (!ret)
		ret = ct1105_publish_check(&m->pub, epoch, m->table[0], 1);
	if (!ret)
		ret = ct1105_phy_check(&m->phy, &m->result.ddr, epoch);
	if (!ret)
		ret = ct1105_supply_confirm(&m->supply, epoch);
	m->result.fault = ret;
	return ret;
}

/* The simulation must issue two real loads even with optimization. */
static inline ct1105_pmoc_u32 ct1105_sample_word(const volatile unsigned char *s)
{
	return (unsigned int)s[0] | (unsigned int)s[1] << 8 |
	       (unsigned int)s[2] << 16 | (unsigned int)s[3] << 24;
}

static inline int ct1105_model_boot(struct ct1105_boot_model *m, unsigned int epoch,
				    unsigned int tag, const unsigned char *sram, unsigned int words,
				    const ct1105_pmoc_u32 *before)
{
	struct ct1105_return *r = &m->result;
	struct ct1105_gpio_io gpio = ct1105_gpio_ram_io(&m->gpio);
	struct ct1105_ir_io ir = ct1105_model_ir(m);
	unsigned int i, j;
	int ret;

	if (m->issued)
		return -EBUSY;
	m->issued = 1;
	ret = ct1105_gpio_guard(&gpio, epoch);
	if (!ret)
		ret = ct1105_ir_guard(&m->ir, epoch);
	if (!ret)
		ret = ct1105_supply_boot(&m->supply, epoch, m->power_fault, &r->power);
	if (!ret && (!sram || words != CT_DDR_WORDS || tag != CT_DDR_TAG))
		ret = -EINVAL;
	if (!ret) {
		for (i = 0; i < 2; ++i)
			for (j = 0; j < CT_DDR_WORDS; ++j)
				m->table[i][j] = ct1105_sample_word(sram + 4 * j);
		ret = ct1105_publish_check(&m->pub, epoch, m->table[0], 0);
	}
	if (!ret) {
		m->pub.consumed = 1;
		ret = ct1105_ddr_boot(tag, m->table[0], m->table[1], words, before,
				      epoch, m->pub.epoch, &r->ddr);
	}
	if (!ret)
		ret = ct1105_phy_seed(&m->phy, before);
	if (!ret)
		ret = ct1105_phy_apply(&m->phy, &r->ddr, epoch);
	if (!ret)
		ret = ct1105_gpio_return(&gpio, epoch, &r->gpio);
	if (!ret)
		ret = ct1105_ir_return(&ir, epoch, &r->ir);
	r->fault = ret;
	return ret ? ret : ct1105_model_confirm(m, epoch);
}
#endif
