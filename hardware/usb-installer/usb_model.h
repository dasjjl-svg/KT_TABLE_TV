// SPDX-License-Identifier: MIT
#ifndef CT1105_USB_MODEL_H
#define CT1105_USB_MODEL_H
#include <string.h>

enum { CT1105_NO_BOARD, CT1105_SB_BOARD, CT1105_BW_BOARD };

/* This is the USB kernel DT name, not Android Build.MODEL. Keep the SoC check. */
static inline int ct1105_usb_board(const char *model)
{
	if (model && (!strcmp(model, "Kaonmedia CT1105 (Hi3798CV200)") ||
		      !strcmp(model, "Kaonmedia CT1105-SB (Hi3798CV200)") ||
		      !strcmp(model, "Kaonmedia CT1105-LW (Hi3798CV200)")))
		return CT1105_SB_BOARD;
	return model && !strcmp(model, "Kaonmedia CT1105-BW (Hi3798CV200)") ? CT1105_BW_BOARD : CT1105_NO_BOARD;
}
#endif
