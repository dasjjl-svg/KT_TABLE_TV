/* SPDX-License-Identifier: GPL-2.0 */
#ifndef __CT1105_USB_S2IDLE_H
#define __CT1105_USB_S2IDLE_H

#include <linux/of.h>
#include <linux/suspend.h>

/*
 * On CT1105, EHCI and OHCI share the USB2 bus clock.  The two ports
 * of InnoPHY1 serve EHCI/OHCI and the first HiSTB xHCI controller.
 * Keep the boot-time tuning and the HCDs' existing clock references
 * through s2idle.  A platform reset also discards saved xHC state.
 * Leave root-hub suspend, the HCD callbacks and wakeup policy intact.
 *
 * The PM core holds this target through dpm_resume_end(), including
 * TEST_DEVICES and error unwind.  Do not acquire extra clock references
 * on resume.  This is independent of the selected mem_sleep state.
 */
static inline bool ct1105_usb_keep_power(struct device *dev)
{
	return pm_suspend_target_state == PM_SUSPEND_TO_IDLE &&
	       dev->of_node && of_machine_is_compatible("kaonmedia,ct1105-sb");
}

#endif
