// SPDX-License-Identifier: GPL-2.0-only
/* Kaonmedia CT1105-SB, local C01 built-in. No legacy userspace ioctl ABI. */
#define pr_fmt(fmt) "ct1105-pmoc: " fmt
#include <crypto/sha2.h>
#include <asm/cacheflush.h>
#include <linux/ct1105_gen12.h>
#include <linux/mm.h>
#include <linux/device.h>
#include <linux/firmware.h>
#include <linux/init.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/slab.h>
#include <linux/suspend.h>
#include <linux/vmalloc.h>

#include "ct1105_pmoc_board.h"
#include "ct1105_pmoc_ram.h"
#include "ct1105_pmoc_ddr.h"
#include "ct1105_power_restore.h"
#include "ct1105_pmoc_return.h"
#include "ct1105_pmoc_dma.h"

#define PMOC_FW "ct1105/pmoc-c51-p18.bin"

static const u8 pmoc_digest[SHA256_DIGEST_SIZE] = {
	0x51, 0xb1, 0x99, 0x49, 0xe4, 0x11, 0x28, 0x5c,
	0x85, 0xc8, 0xf8, 0x9c, 0xb1, 0xca, 0xef, 0xa6,
	0x25, 0x01, 0xe1, 0xb1, 0x2b, 0x27, 0x58, 0x25,
	0x96, 0x3a, 0x69, 0x40, 0x86, 0x93, 0x9c, 0xd6,
};

static int pmoc_firmware(struct device *dev, const struct firmware **fw)
{
	u8 digest[SHA256_DIGEST_SIZE];
	int ret = request_firmware_direct(fw, PMOC_FW, dev);

	if (ret)
		return ret;
	if ((*fw)->size == PMOC_CODE_SIZE) {
		sha256((*fw)->data, PMOC_CODE_SIZE, digest);
		if (!memcmp(digest, pmoc_digest, sizeof(digest)))
			return 0;
	}
	release_firmware(*fw);
	*fw = NULL;
	return -EBADMSG;
}

struct pmoc_linux {
	struct ct1105_pmoc_trial t;
	struct device *dev;
	struct ct1105_control control;
	struct pmoc_ram *ram; /* Set only by the isolated virt fixture. */
	void __iomem *sram, *mcu_status;
	u32 *watch;
	u32 epoch, ram_tag;
	u32 ddr[CT_DDR_WORDS];
	u32 before[CT_DDR_STATE], after[CT_DDR_STATE];
	int (*training)(struct pmoc_linux *, bool restored, u32 *values);
	struct ct1105_power_plan plan;
	struct ct1105_power_io power_io;
	struct ct1105_power_result power;
	int (*snapshot_power)(struct pmoc_linux *);
	/* Read-only contract. No supplier on unqualified physical boards. */
	const struct ct1105_return *proof;
	int (*confirm)(struct pmoc_linux *);
	struct ct1105_dma_guard dma;
	bool armed;
};

static bool target_board __ro_after_init;
static unsigned int selftest;
module_param(selftest, uint, 0400);
MODULE_PARM_DESC(selftest, "RAM-only C51 transaction test on QEMU virt");

static bool pmoc_word_allowed(unsigned int off)
{
	return !(off & 3) &&
		(off < PMOC_CODE_SIZE ||
		 (off >= PMOC_PARAM_OFF && off < PMOC_PARAM_OFF + CT1105_PMOC_PARAM_BYTES &&
		  off != PMOC_PARAM_OFF + 0x28) ||
		 (off >= PMOC_WAKE_OFF && off < PMOC_SRAM_SIZE));
}

static int pmoc_read(void *cookie, unsigned int off, u32 *val)
{
	struct pmoc_linux *p = cookie;
	int ret;

	if (p->control.fault)
		return p->control.fault;
	if (off == PMOC_GEN12)
		return ct1105_link_read(&p->control, val);
	if (off != PMOC_MCU_BUSY) {
		if (!pmoc_word_allowed(off) || !p->control.checks || !p->control.ir)
			return -EPERM;
		if (p->t.returned) {
			if (off < PMOC_WAKE_OFF)
				return -EPERM;
			ret = ct1105_bus_check(&p->control);
			if (ret)
				return ret;
		}
	}
	if (p->ram) {
		ret = pmoc_ram_read(p->ram, off, val);
		if (ret)
			return ret;
	} else {
		*val = readl(off == PMOC_MCU_BUSY ? p->mcu_status : p->sram + off);
	}
	if (off == PMOC_MCU_BUSY && *val)
		p->control.fault = -EBUSY;
	return 0;
}

static int pmoc_write(void *cookie, unsigned int off, u32 val)
{
	struct pmoc_linux *p = cookie;

	if (p->control.fault)
		return p->control.fault;
	if (off == PMOC_GEN12)
		return ct1105_link_write(&p->control, val);
	if (!pmoc_word_allowed(off) || !p->control.checks || !p->control.ir || p->t.returned)
		return -EPERM;
	if (p->ram)
		return pmoc_ram_write(p->ram, off, val);
	writel(val, p->sram + off);
	return 0;
}

static void pmoc_connect(struct pmoc_linux *p, struct device *dev,
			 const struct ct1105_pmoc_board *board)
{
	p->dev = dev;
	p->control = (struct ct1105_control){ .dev = dev, .trial = &p->t, .board = board };
	p->t.io = (struct ct1105_pmoc_io){
		.cookie = p, .read = pmoc_read, .write = pmoc_write,
	};
	dev_set_drvdata(dev, p);
}

struct pmoc_handoff {
	struct pmoc_linux *p;
	int (*enter)(void *);
	void *arg;
};

/* The only page touched for retention checking is normal, exclusively
 * allocated memory. Cache maintenance excludes any neighbouring object.
 */
static void pmoc_watch_arm(struct pmoc_linux *p)
{
	p->epoch++;
	ct1105_watch_fill(p->watch, p->epoch);
#ifdef __KERNEL__
	dcache_clean_inval_poc((unsigned long)p->watch, (unsigned long)p->watch + PAGE_SIZE);
#endif
}

static int pmoc_tag(struct pmoc_linux *p, u32 *tag)
{
	if (!p->ram)
		return ct1105_gen16_read(p->dev, tag);
	*tag = p->ram_tag;
	return 0;
}

/* Validate on the returning CPU, before accepting a wake reason. Use two
 * stable reads of the bounded window. This does not establish freshness
 * of opaque training data, nor does it program the memory controller.
 */
static int pmoc_postflight(struct pmoc_linux *p)
{
	struct ct1105_control *c = &p->control;
	unsigned int pass, i;
	u32 tag, v;
	int ret;

#ifdef __KERNEL__
	dcache_inval_poc((unsigned long)p->watch, (unsigned long)p->watch + PAGE_SIZE);
#endif
	ret = ct1105_watch_verify(p->watch, p->epoch);
	if (!ret)
		ret = p->confirm(p);
	if (!ret)
		ret = ct1105_bus_check(c);
	if (!ret)
		ret = c->board->check_panel(p->dev);
	if (!ret)
		ret = c->board->check_ir(p->dev);
	if (!ret)
		ret = c->board->read_gen(p->dev, &v);
	if (ret || v != CT1105_PMOC_GEN12)
		return ret ? ret : -EIO;
	for (pass = 0; pass != 2; pass++) {
		ret = pmoc_tag(p, &tag);
		if (ret || tag != CT_DDR_TAG)
			return ret ? ret : -EBADMSG;
		for (i = 0; i < CT_DDR_WORDS; i++) {
			unsigned int off = CT_DDR_START + i * 4;

			ret = pmoc_idle(&p->t.io);
			if (ret)
				return ret;
			if (p->ram)
				v = ct1105_pmoc_get_le32(p->ram->bytes + off);
			else
				v = readl(p->sram + off);
			if (pass && v != p->ddr[i])
				return -EIO;
			p->ddr[i] = v;
		}
	}
	ret = pmoc_tag(p, &tag);
	if (!ret)
		ret = ct1105_ddr_table(tag, p->ddr, CT_DDR_WORDS);
	if (!ret)
		ret = ct1105_bus_check(c);
	if (!ret)
		ret = p->training(p, true, p->after);
	if (!ret)
		ret = ct1105_ddr_postflight(tag, p->ddr, CT_DDR_WORDS, p->before,
					       p->after, p->epoch, &p->proof->ddr);
	return ret ? ret : ct1105_bus_check(c);
}

static int pmoc_commit(void *cookie)
{
	struct pmoc_handoff *h = cookie;
	struct pmoc_linux *p = h->p;
	int ret = ct1105_bus_check(&p->control);

	if (ret)
		return ret;
	if (pm_wakeup_pending())
		return -EBUSY;
	if (p->epoch == ~0U)
		return -ERANGE;
	ret = p->training(p, false, p->before);
	if (ret)
		return ret;
	pmoc_watch_arm(p);
	ret = ct1105_ready_noirq(&p->control);
	if (ret)
		return ret;
	if (pm_wakeup_pending())
		return -EBUSY;
	ret = ct1105_dma_check(&p->dma, CT_DMA_COMMIT);
	if (ret)
		return ret;
	if (pm_wakeup_pending())
		return -EBUSY;
	ret = h->enter(h->arg);
	if (!ret) {
		/* A post-return error is never a pre-entry abort. Latch it for
		 * the result reader. Never roll back into returned MCU RAM.
		 */
		p->control.fault = ct1105_dma_check(&p->dma, CT_DMA_RETURN);
		if (!p->control.fault)
			p->control.fault = pmoc_postflight(p);
	}
	return ret;
}

/* The real path is reached only after pm_test and late wake checks.
 * Revalidate readiness after staging, before yielding control to BL31.
 */
static int pmoc_enter(struct pmoc_linux *p, int (*enter)(void *), void *arg)
{
	struct pmoc_handoff h = { .p = p, .enter = enter, .arg = arg };
	int ret;

	if (!p || !p->armed || !p->control.ir || !irqs_disabled() ||
	    pm_suspend_target_state != PM_SUSPEND_MEM)
		return -EOPNOTSUPP;
	ret = ct1105_ready_noirq(&p->control);
	if (ret)
		return ret;
	ret = ct1105_dma_begin(&p->dma);
	if (ret) {
		p->control.fault = ret;
		return ret;
	}
	ret = ct1105_pmoc_run(&p->t, p->control.board->verified.chip_class,
			       p->control.board->seconds, p->control.board->mode,
			       pmoc_commit, &h);
	if (!ret) {
		ret = ct1105_dma_check(&p->dma, CT_DMA_RESULT);
		if (ret) {
			p->t.fault = ret;
			p->t.wake = (struct ct1105_pmoc_wake){ .reason = CT1105_PMOC_WAKE_INVALID };
		}
	}
	/* Allow the pre-handoff RAM rollback to finish before quarantine. */
	if (ret && (p->t.returned || p->dma.fault) && !p->control.fault)
		p->control.fault = ret;
	return ret;
}

int ct1105_pmoc_psci_enter(int (*enter)(void *), void *arg)
{
	/* Independent last line of defence if registration or probe failed. */
	if (target_board)
		return -EOPNOTSUPP;
	return enter(arg);
}

/* Stop unqualified boards before normal device suspend. The final PSCI
 * hook independently refuses a missing driver or failed registration.
 */
static int pmoc_prepare(struct device *dev)
{
	struct pmoc_linux *p = dev_get_drvdata(dev);
	int ret;

	p->armed = false;
	if (pm_suspend_target_state != PM_SUSPEND_MEM)
		return 0;
	/* Stage 1 permits transactions on the resource-free virt backend only. */
	if (target_board || !p->ram)
		return -EOPNOTSUPP;
	ret = ct1105_qualified(&p->control);
	if (ret)
		return ret;
	/* C01 has no confirmed board power provider. Never fabricate one. */
	/* Never reuse an epoch during the lifetime of this device. */
	if (p->epoch == ~0U)
		return -ERANGE;
	if (!p->dma.sample || p->dma.fault || !p->proof || !p->confirm ||
	    !p->watch || !p->training || !p->snapshot_power || !p->power_io.step)
		return -EOPNOTSUPP;
	p->plan = (struct ct1105_power_plan){};
	p->power = (struct ct1105_power_result){};
	ret = p->snapshot_power(p);
	if (!ret)
		ret = ct1105_power_check(&p->plan);
	p->armed = !ret;
	return ret;
}

static int pmoc_suspend_late(struct device *dev)
{
	struct pmoc_linux *p = dev_get_drvdata(dev);

	if (pm_suspend_target_state != PM_SUSPEND_MEM)
		return 0;
	return p->armed ? ct1105_claim_late(&p->control) : -EOPNOTSUPP;
}

static int pmoc_resume_early(struct device *dev)
{
	struct pmoc_linux *p = dev_get_drvdata(dev);
	int ret;

	if (!p->control.gen)
		return 0;
	p->armed = false;
	if (p->t.returned && !p->t.fault && !p->control.fault) {
		ret = ct1105_dma_check(&p->dma, CT_DMA_SUPPLY);
		if (!ret)
			ret = p->confirm(p);
		if (!ret)
			ret = ct1105_bus_check(&p->control);
		if (!ret)
			ret = ct1105_power_restore(&p->plan, &p->power_io, &p->power);
		if (!ret)
			ret = p->confirm(p);
		if (!ret)
			ret = ct1105_dma_check(&p->dma, CT_DMA_RELEASE);
		if (ret)
			p->control.fault = ret;
	}
	ret = ct1105_release_early(&p->control);
	if (ret)
		p->t.fault = ret;
	if (p->t.returned)
		dev_info(dev, "wake reason=%u elapsed=%us ir=%#llx fault=%d\n",
			 p->t.wake.reason, p->t.wake.seconds,
			 (unsigned long long)p->t.wake.ir_code, p->t.fault);
	return ret;
}

static const struct dev_pm_ops pmoc_ops = {
	.prepare = pmoc_prepare,
	.suspend_late = pmoc_suspend_late,
	.resume_early = pmoc_resume_early,
};

static int pmoc_alloc_watch(struct pmoc_linux *p, struct device *dev)
{
	BUILD_BUG_ON(PAGE_SIZE != CT_WATCH_WORDS * sizeof(u32));
	p->watch = (u32 *)devm_get_free_pages(dev, GFP_KERNEL | __GFP_ZERO, 0);
	return p->watch ? 0 : -ENOMEM;
}

/* Read-only observation of software bindings. Never sample a device register. */
static ssize_t stage1_status_show(struct device *dev, struct device_attribute *attr,
				  char *buf)
{
	struct pmoc_linux *p = dev_get_drvdata(dev);

	if (!target_board || !p || p->dev != dev)
		return -ENODEV;
	return sysfs_emit(buf, "stage=1 deep=blocked firmware=%u mmio=%u dma=%u armed=%u fixture=%u\n",
			  !!p->t.firmware, !!(p->sram || p->mcu_status),
			  !!p->dma.sample, !!READ_ONCE(p->armed), !!p->ram);
}
static DEVICE_ATTR_RO(stage1_status);
static struct attribute *pmoc_stage1_attrs[] = {
	&dev_attr_stage1_status.attr,
	NULL,
};
ATTRIBUTE_GROUPS(pmoc_stage1);

static int pmoc_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	const struct ct1105_pmoc_board *board = dev_get_platdata(dev);
	struct pmoc_linux *p;

	if (!target_board || !board || pdev->num_resources)
		return -EOPNOTSUPP;
	p = devm_kzalloc(dev, sizeof(*p), GFP_KERNEL);
	if (!p)
		return -ENOMEM;
	/* No firmware request, watch page, SRAM or MCU mapping in this build. */
	pmoc_connect(p, dev, board);
	dev_info(dev, "stage1 observation only, deep sleep blocked\n");
	return 0;
}

static struct platform_driver pmoc_driver = {
	.probe = pmoc_probe,
	.driver = {
		.name = "ct1105-pmoc",
		.dev_groups = pmoc_stage1_groups,
		.pm = &pmoc_ops,
		.suppress_bind_attrs = true,
	},
};

static int __init pmoc_test(void)
{
	const struct firmware *fw;
	struct device *dev;
	struct pmoc_ram *ram;
	int ret;

	dev = root_device_register("ct1105-pmoc-ram");
	if (IS_ERR(dev))
		return PTR_ERR(dev);
	ret = pmoc_firmware(dev, &fw);
	if (ret) {
		pr_info("RAM selftest REJECT firmware=%d\n", ret);
		goto done;
	}
	ram = kvzalloc(sizeof(*ram), GFP_KERNEL);
	ret = ram ? pmoc_ram_test(ram, fw->data) : -ENOMEM;
	kvfree(ram);
	release_firmware(fw);
	if (!ret)
		pr_info("RAM selftest PASS timer=10 IR=0xff001539 abort=restored\n");
	else
		pr_err("RAM selftest FAIL rc=%d\n", ret);
done:
	root_device_unregister(dev);
	return ret;
}

#include "ct1105_pmoc_fixture.h"

static int __init pmoc_init(void)
{
	int ret;

	target_board = of_machine_is_compatible("kaonmedia,ct1105-sb");
	if (target_board) {
		ret = platform_driver_register(&pmoc_driver);
		if (ret)
			return ret;
		ret = ct1105_pmoc_register_board();
		if (ret)
			platform_driver_unregister(&pmoc_driver);
		return ret;
	}
	if (!of_machine_is_compatible("linux,dummy-virt"))
		return 0;
	if (selftest >= 2 && selftest <= FIXTURE_MAX)
		return fixture_init();
	if (selftest == 1)
		return pmoc_test();
	return 0;
}
late_initcall_sync(pmoc_init);

MODULE_FIRMWARE(PMOC_FW);
MODULE_DESCRIPTION("CT1105-SB PMOC guarded suspend and C51 wake transport");
MODULE_LICENSE("GPL");
