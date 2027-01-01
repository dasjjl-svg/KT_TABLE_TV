// SPDX-License-Identifier: MIT
#ifndef CT1105_USB_MODEL_H
#define CT1105_USB_MODEL_H
#include <string.h>

static inline int ct1105_usb_model(const char *model)
{
	/* This is the USB kernel DT name, not Android Build.MODEL. Keep the SoC check. */
	return model && (!strcmp(model, "Kaonmedia CT1105 (Hi3798CV200)") ||
			 !strcmp(model, "Kaonmedia CT1105-SB (Hi3798CV200)") ||
			 !strcmp(model, "Kaonmedia CT1105-LW (Hi3798CV200)"));
}
#endif
