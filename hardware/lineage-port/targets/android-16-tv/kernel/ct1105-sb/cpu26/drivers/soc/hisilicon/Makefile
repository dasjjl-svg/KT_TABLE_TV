# SPDX-License-Identifier: GPL-2.0-only
obj-$(CONFIG_KUNPENG_HCCS)	+= kunpeng_hccs.o
obj-$(CONFIG_HISI_CT1105_VDP_HANDOFF)	+= hisi_ct1105_vdp_handoff.o
obj-$(CONFIG_DRM_CT1105_VDP)		+= drm_ct1105_vdp.o
obj-$(CONFIG_HISI_CT1105_VDEC)		+= hisi_ct1105_vdec.o
obj-$(CONFIG_SND_CT1105_AIAO)		+= snd_ct1105_aiao.o
obj-$(CONFIG_HISI_CT1105_USB_INIT)	+= hisi_ct1105_usb_init.o
include $(srctree)/drivers/soc/hisilicon/ct1105_c01_locked.mk
obj-$(CONFIG_HISI_CT1105_PM_THERMAL)	+= hisi_ct1105_pm_thermal.o
obj-y += ct1105_hdmi.o ct1105_cec.o
CFLAGS_drm_ct1105_vdp.o += -DCT1105_HDMI_INTEGRATED
obj-$(CONFIG_CT1105_PMOC) += ct1105_pmoc.o ct1105_pmoc_control.o
obj-$(CONFIG_CT1105_GFXDEC) += hisi_ct1105_gfxdec.o
