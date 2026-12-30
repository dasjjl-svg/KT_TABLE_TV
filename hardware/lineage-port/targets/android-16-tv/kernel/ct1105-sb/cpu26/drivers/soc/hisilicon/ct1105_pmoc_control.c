// SPDX-License-Identifier: GPL-2.0-only
/* Board instantiation for the built-in C01 PMOC driver. */
#include <linux/ct1105_gen12.h>
#include <linux/ct1105_pmoc_ir.h>
#include <linux/init.h>
#include <linux/ioport.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include "ct1105_pmoc_board.h"
#include "ct1105_pmoc_panel.h"

static int take_panel(struct device *dev)
{
	return ct1105_panel_claim_late();
}

static int check_panel(struct device *dev)
{
	return ct1105_panel_ready_noirq();
}

static int drop_panel(struct device *dev, int safe)
{
	return ct1105_panel_release_early(!!safe);
}

static int take_ir(struct device *dev)
{
	return ct1105_ir_claim_late();
}

static int check_ir(struct device *dev)
{
	return ct1105_ir_ready_noirq();
}

static int drop_ir(struct device *dev, int safe)
{
	return ct1105_ir_release_early(!!safe);
}

/* Only reviewed board evidence belongs here. Neither a working emulator
 * nor the presence of firmware establishes physical handoff or DDR safety.
 * No DT property, module parameter, sysfs switch or fallback changes this.
 */
static const struct ct1105_pmoc_board ct1105_c01_board __initconst = {
	.verified = { .chip_class = CT1105_PMOC_UNKNOWN },
	.mode = CT1105_PMOC_TIMER,
	.seconds = 10,
	.take_gen = ct1105_gen12_claim,
	.snapshot = ct1105_gen12_snapshot,
	.read_gen = ct1105_gen12_read,
	.write_gen = ct1105_gen12_write,
	.drop_gen = ct1105_gen12_release,
	.take_panel = take_panel,
	.check_panel = check_panel,
	.drop_panel = drop_panel,
	.take_ir = take_ir,
	.check_ir = check_ir,
	.drop_ir = drop_ir,
};

int __init ct1105_pmoc_register_board(void)
{
	struct platform_device *pdev;

	if (!of_machine_is_compatible("kaonmedia,ct1105-sb") ||
	    !of_machine_is_compatible("hisilicon,hi3798cv200"))
		return -ENODEV;
	pdev = platform_device_register_data(NULL, "ct1105-pmoc", PLATFORM_DEVID_NONE,
			&ct1105_c01_board, sizeof(ct1105_c01_board));
	return PTR_ERR_OR_ZERO(pdev);
}
