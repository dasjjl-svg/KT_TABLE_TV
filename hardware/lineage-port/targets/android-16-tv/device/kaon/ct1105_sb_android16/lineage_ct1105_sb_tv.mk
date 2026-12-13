PRODUCT_IS_ATV := true
PRODUCT_SUPPORTS_TUNER := false

ifeq ($(CT1105_SB_ANDROID16_WITHOUT_CAMERA),true)
PRODUCT_SUPPORTS_CAMERA := false
endif

$(call inherit-product, device/kaon/ct1105_sb_android16/atv_system_slim.mk)
$(call inherit-product, device/google/atv/products/atv_system_ext.mk)
$(call inherit-product, device/google/atv/products/atv_product.mk)
$(call inherit-product, device/google/atv/products/atv_vendor.mk)
$(call inherit-product, device/kaon/ct1105_sb_android16/lineage_common_tv_slim.mk)
$(call inherit-product, device/kaon/ct1105_sb_android16/device.mk)
ifeq ($(strip $(CT1105_SB_ANDROID16_QEMU_BRINGUP)),true)
$(call inherit-product, device/kaon/ct1105_sb_android16/qemu/qemu_bringup.mk)
endif
ifeq ($(strip $(CT1105_SB_ANDROID16_HW_BRINGUP)),true)
$(call inherit-product, device/kaon/ct1105_sb_android16/hw/hw_bringup.mk)
endif

PRODUCT_NAME := lineage_ct1105_sb_tv
PRODUCT_DEVICE := ct1105_sb_android16
PRODUCT_BRAND := Kaonmedia
PRODUCT_MODEL := CT1105_SB
PRODUCT_MANUFACTURER := Kaonmedia
