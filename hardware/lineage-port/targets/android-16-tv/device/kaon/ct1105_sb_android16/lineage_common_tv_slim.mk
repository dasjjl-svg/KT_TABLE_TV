# Inherit common Lineage stuff
$(call inherit-product, device/kaon/ct1105_sb_android16/lineage_common_slim.mk)

# Include AOSP audio files
$(call inherit-product-if-exists, frameworks/base/data/sounds/AudioTv.mk)

# Inherit Lineage atv device tree
$(call inherit-product, device/lineage/atv/lineage_atv.mk)

# AOSP packages
PRODUCT_PACKAGES += \
    LeanbackIME

# Lineage packages
PRODUCT_PACKAGES += \
    Catapult \
    LineageCustomizer

PRODUCT_PACKAGE_OVERLAYS += vendor/lineage/overlay/tv
