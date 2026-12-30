/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PMOC_IR_H
#define CT1105_PMOC_IR_H

#include <linux/types.h>

/* Pair each successful claim, including aborts. The board must confirm
 * MCU ownership and sysctrl state before granting Linux access again.
 * On a bus fault, false also quarantines a paused, not yet claimed receiver.
 */
int ct1105_ir_claim_late(void);
int ct1105_ir_ready_noirq(void);
int ct1105_ir_release_early(bool safe);

#endif
