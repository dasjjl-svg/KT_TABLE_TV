/* SPDX-License-Identifier: GPL-2.0 */
#ifndef CT1105_PMOC_PANEL_H
#define CT1105_PMOC_PANEL_H

#include <linux/types.h>

/* Board PM only. Pair every successful claim, including aborts. Set safe
 * only after confirming C51 relinquished the pins and mux is back on GPIO.
 * Polling remains disabled until the PM core finishes all device resumes.
 * On a bus fault, false also quarantines a paused, not yet claimed panel.
 */
int ct1105_panel_claim_late(void);
int ct1105_panel_ready_noirq(void);
int ct1105_panel_release_early(bool safe);
int ct1105_panel_pl061_gate(bool inputs);

#endif
