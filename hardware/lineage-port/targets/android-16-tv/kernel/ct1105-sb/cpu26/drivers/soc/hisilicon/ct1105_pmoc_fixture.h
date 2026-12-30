/* SPDX-License-Identifier: GPL-2.0-only */
/* Only the virt machine gets this resource-free RAM backend. It exercises
 * the board coordinator, kernel PM functions and the same IO allow-list.
 */
#include "ct1105_pmoc_boot_ram.h"
#define FIXTURE_LAST_FAULT 31U
#include "ct1105_pmoc_dma_ram.h"
#define FIXTURE_STRESS 32U
#define FIXTURE_OVERFLOW 41U
#define FIXTURE_MAX FIXTURE_OVERFLOW
#define FIXTURE_REPEAT 128U
#define FIXTURE_DDR_BYTES ((CT_DDR_WORDS + 2 * CT_DDR_STATE) * 4)

enum fixture_step {
	F_SKIP, F_GEN_BUSY, F_SDA_LOW, F_IR_BUSY, F_LATE, F_ABORT,
	F_TIMER, F_IR, F_RETURN_BUSY, F_END,
};

#define FIXTURE_ORIGINAL 0xaa55fe21U
struct pmoc_fixture {
	struct pmoc_linux lp;
	struct ct1105_dma_ram dma;
	struct pmoc_ram ram;
	struct ct1105_boot_model boot;
	struct ct1105_pmoc_board board;
	enum fixture_step step;
	unsigned int holds;
	unsigned int unsafe;
	unsigned int repeats;
	u8 vector[FIXTURE_DDR_BYTES + 4 * CT1105_PMOC_WAKE_BYTES];
	unsigned int us, transitions, cpu, pll, core;
};

static struct pmoc_fixture *fixture_data;

static struct pmoc_fixture *fixture_get(struct device *dev)
{
	return container_of((struct pmoc_linux *)dev_get_drvdata(dev), struct pmoc_fixture, lp);
}

static int fixture_dma(void *arg, unsigned int attempt, unsigned int phase,
		       struct ct1105_dma_view *v)
{
	struct pmoc_fixture *f = arg;

	if (f->holds != 7 || !!irqs_disabled() != (phase < CT_DMA_SUPPLY))
		return -EPERM;
	return ct1105_dma_ram_sample(&f->dma, attempt, phase, v);
}

static int fixture_take_gen(struct device *dev)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (f->holds || f->step >= F_END || f->unsafe)
		return -EINVAL;
	if (f->step == F_GEN_BUSY) {
		if (f->ram.gen != FIXTURE_ORIGINAL || f->ram.writes)
			return -EIO;
		pr_info("fixture genbusy\n");
		f->step++;
		return -EBUSY;
	}
	f->ram.simulate_abort = f->step == F_ABORT;
	f->holds = 1;
	return 0;
}

static int fixture_gen_read(struct device *dev, u32 *v)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (!(f->holds & 1))
		return -EPERM;
	return pmoc_ram_read(&f->ram, PMOC_GEN12, v);
}

static int fixture_gen_write(struct device *dev, u32 v)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (f->holds != 7 || !irqs_disabled())
		return -EPERM;
	return pmoc_ram_write(&f->ram, PMOC_GEN12, v);
}

static int fixture_snapshot(struct device *dev, u32 *mux, u32 *clk)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (!(f->holds & 1))
		return -EPERM;
	*mux = 0x180;
	*clk = f->boot.ir.clk;
	return 0;
}

static int fixture_take_panel(struct device *dev)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (f->holds != 1)
		return -EINVAL;
	if (f->step == F_SDA_LOW)
		return -EBUSY;
	f->holds |= 2;
	return 0;
}

static int fixture_take_ir(struct device *dev)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (f->holds != 3)
		return -EINVAL;
	if (f->step == F_IR_BUSY)
		return -EBUSY;
	f->holds |= 4;
	return 0;
}

static int fixture_panel_check(struct device *dev)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (f->holds != 7 || !irqs_disabled())
		return -EINVAL;
	if (selftest == 6 && f->ram.handoffs)
		return -EBUSY;
	if (f->step == F_LATE && f->lp.control.checks == 1)
		return f->ram.writes && f->ram.gen == CT1105_PMOC_GEN12 ? -EBUSY : -EIO;
	return 0;
}

static int fixture_ir_check(struct device *dev)
{
	return fixture_get(dev)->holds == 7 && irqs_disabled() ? 0 : -EINVAL;
}

static int fixture_drop_ir(struct device *dev, int safe)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (selftest == 3 && f->holds == 1 && !safe && !f->unsafe) {
		f->unsafe = 4;
		return -EBUSY;
	}
	if (f->holds != 7)
		return -EINVAL;
	f->holds &= ~4U;
	if (!safe)
		f->unsafe |= 4;
	return safe ? 0 : -EBUSY;
}

static int fixture_drop_panel(struct device *dev, int safe)
{
	struct pmoc_fixture *f = fixture_get(dev);

	if (selftest == 3 && f->holds == 1 && !safe && f->unsafe == 4) {
		f->unsafe |= 2;
		return -EBUSY;
	}
	if (f->holds != 3)
		return -EINVAL;
	f->holds &= ~2U;
	if (!safe)
		f->unsafe |= 2;
	return safe ? 0 : -EBUSY;
}

static int fixture_drop_gen(struct device *dev)
{
	static const char * const labels[] = {
		"skip", "genbusy", "sda", "irbusy", "late", "abort", "timer", "ir", "quarantine",
	};
	struct pmoc_fixture *f = fixture_get(dev);
	struct ct1105_pmoc_trial *t = &f->lp.t;
	enum fixture_step s = f->step;
	unsigned int i;

	if (selftest >= 33 && selftest <= 40) {
		static const char * const failures[] = {
			"dmamissing", "dmastaged", "dmachild", "dmagen",
			"dmasupply", "dmarelease", "dmafabric", "dmastale",
		};
		struct ct1105_dma_guard *g = &f->lp.dma;
		unsigned int phase = selftest >= 39 ? 0 : selftest - 33;
		int error = selftest == 36 || selftest == 40 ? -ESTALE : -EBUSY;
		bool returned = phase >= CT_DMA_RETURN;

		if (s != F_TIMER || f->holds != 1 || f->unsafe != 6 ||
		    g->fault != error || f->lp.control.fault != error ||
		    g->observed != phase * 2 + 1 || g->next != phase ||
		    t->used || !!t->returned != returned || f->ram.handoffs != returned ||
		    f->ram.gen != (returned ? CT1105_PMOC_GEN12 : FIXTURE_ORIGINAL) ||
		    !!f->ram.writes != (phase != CT_DMA_STAGE) ||
		    t->wake.reason != (phase >= CT_DMA_SUPPLY ?
					CT1105_PMOC_WAKE_TIMEOUT : CT1105_PMOC_WAKE_INVALID) ||
		    !!f->transitions != (phase == CT_DMA_RELEASE))
			return -EIO;
		if (!returned)
			for (i = 0; i < sizeof(f->ram.bytes); i++)
				if (f->ram.bytes[i] != 0x5a)
					return -EIO;
		f->holds = 0;
		f->step = F_END;
		pr_info("fixture %s\n", failures[selftest - 33]);
		return 0;
	}
	if (selftest >= 4 && selftest <= FIXTURE_LAST_FAULT) {
		static const char * const causes[] = {
			"ddrpage", "ddrtable", "pins", "pll", "tag", "training", "readback",
			"irwrite", "iractive", "ddrstale", "ddrshort", "bootpll", "rails",
			"nogrant", "sdaheld", "irlate", "staleproof", "rearm", "ddrproof",
			"shortpub", "phywrite", "phyread", "phycmd", "clocklost",
			"waketorn", "lateowner", "doublepub", "phydrift",
		};
		static const int errors[] = {
			-EIO, -EBADMSG, -EBUSY, -ETIMEDOUT, -EBADMSG, -EIO, -EIO,
			-EIO, -EBUSY, -ESTALE, -EINVAL, -ETIMEDOUT, -ETIMEDOUT,
			-EBUSY, -EIO, -EIO, -ESTALE, -EBUSY, -EBADMSG,
			-EBADMSG, -EIO, -EIO, -ETIMEDOUT, -EIO, -EIO, -EBUSY, -ESTALE, -EIO,
		};

		BUILD_BUG_ON(ARRAY_SIZE(causes) != FIXTURE_LAST_FAULT - 3);
		BUILD_BUG_ON(ARRAY_SIZE(errors) != ARRAY_SIZE(causes));
		if (selftest >= 23) {
			struct ct1105_boot_model *m = &f->boot;
			bool late = selftest >= 27 && selftest != 30;

			if (m->issued != 1 || m->updates != late || m->gpio.writes != late ||
			    (late && (m->phy.writes != 80 || m->phy.reads != 77)) ||
			    ((selftest == 23 || selftest == 30) && m->phy.writes) ||
			    (selftest == 24 && (m->phy.writes != 18 || m->phy.reads)) ||
			    (selftest == 25 && m->phy.reads != 77) ||
			    (selftest == 26 && (m->phy.writes != 80 || m->phy.reads)) ||
			    (selftest == 28 && f->ram.wake_reads != 7))
				return -EIO;
		} else if (selftest >= 11) {
			struct ct1105_boot_model *m = &f->boot;

			if (m->issued != 1 || m->updates != (selftest == 11 || selftest >= 19) ||
			    m->gpio.writes != (selftest == 11 || selftest >= 18) ||
			    m->result.ddr.writes != (selftest == 11 || selftest >= 18 ? 80 : 0))
				return -EIO;
		}
		if (selftest > FIXTURE_MAX || s != F_TIMER || f->holds != 1 || f->unsafe != 6 ||
		    !t->returned || t->used || f->ram.handoffs != 1 ||
		    f->ram.gen != CT1105_PMOC_GEN12 ||
		    f->lp.control.fault != errors[selftest - 4])
			return -EIO;
		if (selftest == 29) {
			if (t->wake.reason != CT1105_PMOC_WAKE_TIMEOUT ||
			    f->lp.power.last != CT_PWR_DONE || !f->transitions || !f->boot.result.gpio.fault)
				return -EIO;
		} else if (selftest == 7) {
			if (t->wake.reason != CT1105_PMOC_WAKE_TIMEOUT ||
			    f->lp.power.fault != -ETIMEDOUT || f->lp.power.polls != 8 || f->core)
				return -EIO;
		} else if (t->wake.reason != CT1105_PMOC_WAKE_INVALID || f->transitions) {
			return -EIO;
		}
		f->holds = 0;
		f->step = F_END;
		pr_info("fixture %s\n", causes[selftest - 4]);
		return 0;
	}
	if (selftest == 3) {
		if (s != F_SKIP || f->holds != 1 || f->unsafe != 6 || t->used ||
		    f->lp.control.fault != -EBUSY || f->ram.writes ||
		    f->ram.handoffs || f->ram.gen != FIXTURE_ORIGINAL)
			return -EIO;
		f->holds = 0;
		f->ram.busy = 0;
		f->step = F_END;
		pr_info("fixture earlybusy\n");
		return 0;
	}
	if (s >= F_END || f->holds != 1 || t->used ||
	    f->ram.handoffs != ((selftest == FIXTURE_STRESS || selftest == FIXTURE_OVERFLOW) ? f->repeats + 1 :
				(s >= F_ABORT ? s - F_ABORT + 1 : 0)))
		return -EIO;
	if (s < F_TIMER) {
		if (t->returned || f->ram.gen != FIXTURE_ORIGINAL || t->fault || f->unsafe ||
		    t->wake.reason != CT1105_PMOC_WAKE_INVALID || (s < F_LATE && f->ram.writes))
			return -EIO;
		for (i = 0; i < sizeof(f->ram.bytes); i++)
			if (f->ram.bytes[i] != 0x5a)
				return -EIO;
	} else if (!t->returned || f->ram.gen != CT1105_PMOC_GEN12) {
		return -EIO;
	} else if (s == F_RETURN_BUSY) {
		if (f->boot.updates || f->boot.gpio.writes || f->boot.result.power.writes ||
		    f->unsafe != 6 || t->wake.reason != CT1105_PMOC_WAKE_INVALID || t->fault != -EBUSY)
			return -EIO;
	} else if (t->fault || f->unsafe || f->lp.power.last != CT_PWR_DONE ||
		   f->lp.power.polls != 2 || f->us != 15010 ||
		   f->cpu != 2 || f->pll != 3 || f->core != 4) {
		return -EIO;
	} else if (s == F_TIMER) {
		if (t->wake.reason != CT1105_PMOC_WAKE_TIMEOUT || t->wake.ir_code || t->wake.seconds != 10)
			return -EIO;
	} else if (t->wake.reason != CT1105_PMOC_WAKE_IR ||
		   t->wake.ir_code != CT1105_PMOC_IR_CODE || t->wake.seconds != 3) {
		return -EIO;
	}
	if (s == F_TIMER || s == F_IR) {
		struct ct1105_boot_model *m = &f->boot;

		if (f->lp.dma.observed != CT_DMA_PHASES * 2 ||
		    f->lp.dma.next != CT_DMA_PHASES || f->lp.dma.fault ||
		    m->pub.bytes != 484 || m->pub.consumed != 1 || m->phy.reads != 77 ||
		    m->supply.checks != 4 || m->supply.tick != 28 ||
		    m->updates != 1 || m->gpio.writes != 1 || m->result.power.samples != 20 ||
		    m->result.gpio.released != 3 || m->ir.clk != CT_C51_SYS48 ||
		    m->result.ir.initial != CT_SPI_SYS48 || m->result.ddr.writes != 80)
			return -EIO;
		if (selftest == FIXTURE_STRESS || selftest == FIXTURE_OVERFLOW) {
			bool overflow = selftest == FIXTURE_OVERFLOW;

			if (f->lp.epoch != f->repeats + 1 || s != (f->repeats % 2 ? F_IR : F_TIMER))
				return -EIO;
			f->holds = 0;
			f->repeats++;
			f->step = f->repeats % 2 ? F_IR : F_TIMER;
			f->board.mode = !overflow && f->step == F_TIMER ?
					CT1105_PMOC_TIMER : CT1105_PMOC_TIMER_IR;
			if (f->repeats == (overflow ? 2 : FIXTURE_REPEAT)) {
				pr_info("fixture %s\n", overflow ? "overflow2" : "repeat128");
				f->step = F_END;
			}
			return 0;
		}
		pr_info("boot epoch=%u sys48=%08x->%08x power=%u ddr=%u gpio=%x phy=%u rechecks=%u pub=%u\n",
			f->lp.epoch, m->result.ir.initial, m->ir.clk, m->result.power.samples,
			m->result.ddr.writes, m->result.gpio.released,
			m->phy.reads, m->supply.checks, m->pub.bytes);
	}
	f->holds = 0;
	f->step++;
	f->board.mode = f->step == F_TIMER ? CT1105_PMOC_TIMER : CT1105_PMOC_TIMER_IR;
	pr_info("fixture %s\n", labels[s]);
	return 0;
}

static int fixture_confirm(struct pmoc_linux *p)
{
	struct pmoc_fixture *f = fixture_get(p->dev);

	if (f->holds != 7 || f->ram.busy || f->ram.gen != CT1105_PMOC_GEN12)
		return -EBUSY;
	return ct1105_model_confirm(&f->boot, p->epoch);
}

static void fixture_boot(struct pmoc_fixture *f)
{
	struct ct1105_boot_model *m = &f->boot;
	unsigned int epoch = f->lp.epoch;

	/* Independent, simulated MCU stop acknowledgement. */
	ct1105_model_begin(m, epoch, f->ram.gen, 0x180, f->ram.busy, 1);
	switch (selftest) {
	case 11: m->drop = 1; break;
	case 12: m->ir.enabled = 1; break;
	case 13: m->pub.epoch--; break;
	case 15: m->power_fault = CT_BOOT_PLL_BUSY; break;
	case 16: m->power_fault = CT_BOOT_NO_VOLTAGE; break;
	case 17: m->gpio.state.owner = 0; break;
	case 18: m->gpio.pullups = 5; break;
	case 24: m->phy.fail_write = 19; break;
	case 25: m->phy.corrupt_read = 77; break;
	case 26: m->phy.stuck = 1; break;
	}
	/* Reproduce observed p18 byte events independently from the RAM window. */
	ct1105_publish_trace(&m->pub, epoch, f->vector, selftest == 23 ? 483 : 484);
	if (selftest == 30)
		ct1105_publish_tag(&m->pub, epoch, CT_DDR_TAG);
	/* No rollback beyond this boundary, even on an early-boot fault. */
	if (ct1105_model_boot(m, epoch, CT_DDR_TAG, f->ram.bytes + CT_DDR_START,
			       selftest == 14 ? 73 : CT_DDR_WORDS, f->lp.before))
		return;
	switch (selftest) {
	case 19: m->ir.clk = CT_SPI_SYS48; break;
	case 20: m->result.ir.epoch--; break;
	case 21: m->gpio.state.start = 1; break;
	case 22: m->result.ddr.value[5] ^= 1; break;
	case 27: m->supply.sense.locks ^= 1; break;
	case 28: f->ram.drift = 7; break;
	case 31: m->phy.state[0] ^= 1; break;
	}
}

static int fixture_handoff(void *arg)
{
	struct pmoc_fixture *f = arg;
	int ret = pmoc_ram_stage_check(&f->ram);

	if (!ret) {
		unsigned int idx = f->step == F_IR || f->step == F_RETURN_BUSY;

		/* Use records captured from the p18 interpreter, never synthesize
		 * a successful result from the expected reason inside the kernel. */
		if (selftest == FIXTURE_OVERFLOW)
			idx += 2;
		memcpy(f->ram.bytes + PMOC_WAKE_OFF, f->vector + FIXTURE_DDR_BYTES +
		       idx * CT1105_PMOC_WAKE_BYTES, CT1105_PMOC_WAKE_BYTES);
		memcpy(f->ram.bytes + CT_DDR_START, f->vector, CT_DDR_WORDS * 4);
		if (f->step == F_RETURN_BUSY)
			f->ram.busy = 1;
		fixture_boot(f);
		f->lp.ram_tag = selftest == 8 ? 0xdeadbeef : CT_DDR_TAG;
		if (selftest == 4) {
			/* Model external corruption at the point of coherency. */
			WRITE_ONCE(f->lp.watch[512], f->lp.watch[512] ^ 1);
			dcache_clean_poc((unsigned long)f->lp.watch,
					 (unsigned long)f->lp.watch + PAGE_SIZE);
		}
		if (selftest == 5)
			f->ram.bytes[CT_DDR_START + 480] = 1;
		if (selftest == 9)
			f->ram.bytes[CT_DDR_START + 8] ^= 1;
	}
	return ret;
}

static int fixture_training(struct pmoc_linux *p, bool restored, u32 *v)
{
	struct pmoc_fixture *f = fixture_get(p->dev);
	unsigned int i, n = CT_DDR_WORDS + (restored ? CT_DDR_STATE : 0);

	if (!irqs_disabled() || f->holds != 7)
		return -EPERM;
	for (i = 0; i < CT_DDR_STATE; i++) {
		u32 ref = ct1105_pmoc_get_le32(f->vector + (n + i) * 4);

		v[i] = restored ? f->boot.phy.state[i] : ref;
		if (v[i] != ref)
			return -EIO;
	}
	if (restored && selftest == 10)
		v[75] ^= 1;
	return 0;
}

static int fixture_supply(struct pmoc_linux *p)
{
	struct pmoc_fixture *f = fixture_get(p->dev);

	f->us = f->transitions = f->cpu = f->core = f->pll = 0;
	p->plan = (struct ct1105_power_plan){ 2, 3, 4, 8, CT_PWR_ALL };
	return 0;
}

/* Opaque test levels and virtual delays. No C01 hardware tuning. */
static int fixture_supply_step(void *ctx, enum ct1105_power_step op,
			       unsigned int arg, unsigned int *out)
{
	struct pmoc_fixture *f = ctx;

	if (irqs_disabled() || !f->lp.t.returned || f->holds != 7)
		return -EINVAL;
	f->transitions++;
	switch (op) {
	case CT_PWR_CHECK:
		return 0;
	case CT_PWR_SAMPLE_CPU:
		*out = f->step == F_IR ? 5 : 1;
		return 0;
	case CT_PWR_CPU:
		if ((f->step == F_IR) != !!f->pll)
			return -EIO;
		f->cpu = arg;
		return 0;
	case CT_PWR_PLL:
		if ((f->step == F_IR) == !!f->cpu)
			return -EIO;
		f->pll = arg;
		return 0;
	case CT_PWR_BUSY:
		*out = selftest == 7 || !f->lp.power.polls;
		return 0;
	case CT_PWR_DELAY_US:
		f->us += arg;
		return 0;
	case CT_PWR_HPM:
	case CT_PWR_VERIFY_CLOCK:
		return f->pll == arg ? 0 : -EIO;
	case CT_PWR_VERIFY_CPU:
		return f->cpu == arg ? 0 : -EIO;
	case CT_PWR_CORE:
		f->core = arg;
		return 0;
	case CT_PWR_VERIFY_CORE:
		return f->core == arg ? 0 : -EIO;
	case CT_PWR_VERIFY_GROUP:
		if (selftest == 29)
			f->boot.gpio.state.owner = 0;
		return f->cpu == 2 && f->pll == 3 && f->core == 4 ? 0 : -EIO;
	default:
		return -EINVAL;
	}
}

static int fixture_enter(suspend_state_t state)
{
	struct pmoc_fixture *f = fixture_data;

	if (state != PM_SUSPEND_MEM || !f || target_board)
		return -EOPNOTSUPP;
	return pmoc_enter(&f->lp, fixture_handoff, f);
}

static const struct platform_suspend_ops fixture_ops = {
	.valid = suspend_valid_only_mem,
	.enter = fixture_enter,
};

static ssize_t fixture_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	if (!fixture_data || dev != fixture_data->lp.dev || target_board)
		return -ENODEV;
	return sysfs_emit(buf, "ram-only\n");
}
static DEVICE_ATTR_RO(fixture);

static int fixture_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct pmoc_fixture *f;
	const struct firmware *fw;
	unsigned char *copy;
	int ret;

	if (target_board || selftest < 2 || selftest > FIXTURE_MAX ||
	    !of_machine_is_compatible("linux,dummy-virt") ||
	    fixture_data || pdev->num_resources)
		return -EPERM;
	f = devm_kzalloc(dev, sizeof(*f), GFP_KERNEL);
	if (!f)
		return -ENOMEM;
	ret = pmoc_firmware(dev, &fw);
	if (ret)
		return ret;
	copy = devm_kmemdup(dev, fw->data, fw->size, GFP_KERNEL);
	release_firmware(fw);
	if (!copy)
		return -ENOMEM;
	ret = pmoc_alloc_watch(&f->lp, dev);
	if (ret)
		return ret;
	ret = request_firmware_direct(&fw, "ct1105/ram-ddr.bin", dev);
	if (ret)
		return ret;
	if (fw->size != sizeof(f->vector)) {
		release_firmware(fw);
		return -EBADMSG;
	}
	memcpy(f->vector, fw->data, sizeof(f->vector));
	release_firmware(fw);
	pmoc_ram_init(&f->ram, copy);
	f->ram.busy = selftest == 3;
	f->board = (struct ct1105_pmoc_board){
		.verified = {
			.chip_class = CT1105_PMOC_NON_CA, .exclusive_sram = 1,
			.pm_scratch = 1, .ddr_resume = 1, .dma_quiescence = 1,
			.voltage_clocks = 1, .return_before_pl061 = 1, .ir_handoff = 1,
		},
		.take_gen = fixture_take_gen, .snapshot = fixture_snapshot,
		.read_gen = fixture_gen_read, .write_gen = fixture_gen_write,
		.drop_gen = fixture_drop_gen,
		.take_panel = fixture_take_panel, .check_panel = fixture_panel_check,
		.drop_panel = fixture_drop_panel,
		.take_ir = fixture_take_ir, .check_ir = fixture_ir_check,
		.drop_ir = fixture_drop_ir,
		.mode = CT1105_PMOC_TIMER_IR, .seconds = 10,
	};
	f->lp.t.firmware = copy;
	if (selftest >= 4) {
		f->step = F_TIMER;
		if (selftest != FIXTURE_OVERFLOW)
			f->board.mode = CT1105_PMOC_TIMER;
	}
	f->dma.inject = selftest;
	f->lp.dma.context = f;
	f->lp.dma.sample = fixture_dma;
	f->boot.ir.clk = CT_C51_SYS48;
	f->lp.proof = &f->boot.result;
	f->lp.confirm = fixture_confirm;
	f->lp.training = fixture_training;
	f->lp.snapshot_power = fixture_supply;
	f->lp.power_io = (struct ct1105_power_io){ .context = f, .step = fixture_supply_step };
	f->lp.ram = &f->ram;
	f->ram.gen = FIXTURE_ORIGINAL;
	pmoc_connect(&f->lp, dev, &f->board);
	ret = device_create_file(dev, &dev_attr_fixture);
	if (ret)
		return ret;
	fixture_data = f;
	suspend_set_ops(&fixture_ops);
	return 0;
}

static struct platform_driver fixture_driver = {
	.probe = fixture_probe,
	.driver = {
		.name = "ct1105-pmoc-ram",
		.pm = &pmoc_ops,
		.suppress_bind_attrs = true,
	},
};

static int __init fixture_init(void)
{
	struct platform_device *pdev;
	int ret;

	ret = platform_driver_register(&fixture_driver);
	if (ret)
		return ret;
	pdev = platform_device_register_simple("ct1105-pmoc-ram", PLATFORM_DEVID_NONE, NULL, 0);
	if (IS_ERR(pdev)) {
		platform_driver_unregister(&fixture_driver);
		return PTR_ERR(pdev);
	}
	return 0;
}
