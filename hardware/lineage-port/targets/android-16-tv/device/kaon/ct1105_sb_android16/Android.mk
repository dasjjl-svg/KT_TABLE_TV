LOCAL_PATH := $(call my-dir)

ifeq ($(TARGET_DEVICE),ct1105_sb_android16)
ifneq ($(strip $(CT1105_SB_ANDROID16_OFFLINE_BUILD)),true)
$(error CT1105-SB Android16: configuration-only candidate; full module build is not enabled)
endif
endif
