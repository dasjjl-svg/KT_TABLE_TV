/* SPDX-License-Identifier: GPL-2.0-only WITH Linux-syscall-note */
#ifndef CT1105_HDMI_H
#define CT1105_HDMI_H
#include <linux/ioctl.h>
#include <linux/types.h>

/* Fixed-width ABI shared by armv7 Android and the arm64 output driver. */
struct ct_hdmi_state {
	__u32 vic;		/* 0 = LCD, otherwise active CTA video ID */
	__u32 supported;	/* bit per VIC, intersection of TV and driver */
	__u32 physical;		/* CEC address, 0xffff if missing */
	__u32 automatic;
	__u32 trial;		/* nonzero token required for confirmation */
	__u32 seconds;
	__s32 error;
};

#define CT_HDMI_STATUS	_IOR('H', 0xc0, struct ct_hdmi_state)
#define CT_HDMI_TRY	_IOW('H', 0xc1, __u32) /* 0 for auto, or a VIC */
#define CT_HDMI_KEEP	_IOW('H', 0xc2, __u32)
#define CT_HDMI_LCD	_IO('H', 0xc3)

#ifdef __KERNEL__
struct device;
int ct_hdmi_register(struct device *dev, void *data, int (*resize)(void *, bool));
void ct_hdmi_unregister(struct device *dev);
#endif
#endif
