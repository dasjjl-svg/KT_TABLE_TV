TARGET_ARCH := arm
TARGET_ARCH_VARIANT := armv8-a
TARGET_CPU_VARIANT := cortex-a53
TARGET_CPU_ABI := armeabi-v7a
TARGET_CPU_ABI2 := armeabi
TARGET_SUPPORTS_32_BIT_APPS := true
TARGET_SUPPORTS_64_BIT_APPS := false
TARGET_BOARD_PLATFORM := bigfish
TARGET_BOOTLOADER_BOARD_NAME := bigfish

TARGET_NO_BOOTLOADER := true
TARGET_NO_KERNEL := true
TARGET_NO_RECOVERY := true
TARGET_NO_RADIOIMAGE := true
TARGET_USERIMAGES_USE_EXT4 := true
BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE := erofs
# Compressed read-only system: the staged tree (801.6 MiB) does not fit the fixed 800 MiB partition as ext4.
# .apex payloads stay uncompressed so apexd keeps direct-I/O loop devices (the same hint file as
# device/google/cuttlefish/shared/erofs_compress_hints.txt). The kernel needs CONFIG_EROFS_FS(+_XATTR,_SECURITY,_ZIP)
# and the fstab must declare /system as erofs.
BOARD_EROFS_COMPRESSOR := lz4hc,9
BOARD_EROFS_COMPRESS_HINTS := device/kaon/ct1105_sb_android16/erofs_compress_hints.txt
BOARD_SYSTEMIMAGE_PARTITION_SIZE := 838860800
TARGET_COPY_OUT_VENDOR := system/vendor
ifneq ($(filter true,$(CT1105_SB_ANDROID16_QEMU_BRINGUP) $(CT1105_SB_ANDROID16_HW_BRINGUP)),)
BOARD_VENDOR_SEPOLICY_DIRS += device/kaon/ct1105_sb_android16/sepolicy
endif
TARGET_COPY_OUT_PRODUCT := system/product
TARGET_COPY_OUT_SYSTEM_EXT := system/system_ext

include vendor/lineage/config/BoardConfigSoong.mk

ifeq ($(strip $(CT1105_SB_ANDROID16_OFFLINE_BUILD)),true)
PARSE_TIME_MAKE_GOALS += HomePanelTV systemimage
ifeq ($(strip $(MAKECMDGOALS)),)
# soong_ui's Kati cleanspec pass (-f build/make/core/cleanbuild.mk) evaluates the board without goals and builds nothing.
# It is the only soong_ui pass that sets SOONG_MAKEVARS_MK without SOONG_ANDROID_MK (MAKEFILE_LIST cannot tell it apart:
# product inheritance in node_fns.mk resets MAKEFILE_LIST before the board config is read).
ifeq ($(if $(strip $(SOONG_MAKEVARS_MK)),$(if $(strip $(SOONG_ANDROID_MK)),,cleanspec)),)
ifneq ($(strip $(CALLED_FROM_SETUP)):$(strip $(DUMP_MANY_VARS)),true:PRODUCT_RELEASE_CONFIG_MAPS)
$(error CT1105-SB Android16: offline build requires an explicit systemimage or HomePanelTV goal)
endif
endif
endif
ifneq ($(filter-out dumpvars dump-many-vars dumpvar-% systemimage HomePanelTV,$(MAKECMDGOALS)),)
$(error CT1105-SB Android16: offline build permits systemimage or HomePanelTV only; boot, recovery, OTA and flash targets are disabled)
endif
else
ifneq ($(strip $(CT1105_SB_ANDROID16_CONFIG_ONLY)),true)
$(error CT1105-SB Android16: configuration-only target; CT1105_SB_ANDROID16_CONFIG_ONLY=true is required)
endif
ifneq ($(filter-out dumpvars dump-many-vars dumpvar-%,$(MAKECMDGOALS)),)
$(error CT1105-SB Android16: image/module/OTA/flash targets are disabled pending kernel, HAL, partition and recovery integration)
endif
endif

# QEMU virt bring-up only: without a vendor VINTF manifest, libvintf ignores every
# /vendor/etc/vintf/manifest/*.xml fragment and servicemanager rejects vendor AIDL HALs.
# Stage C3: /metadata mount point in the system image root (system/core/rootdir/create_root_structure.mk:72-74)
# for aconfigd storage, apexd sessions and vold checkpoints; qemu/fstab.ct1105qemu mounts GPT 'metadata' on it.
ifeq ($(strip $(CT1105_SB_ANDROID16_QEMU_BRINGUP)),true)
ifeq ($(strip $(CT1105_SB_ANDROID16_HW_BRINGUP)),true)
$(error CT1105-SB Android16: CT1105_SB_ANDROID16_QEMU_BRINGUP and CT1105_SB_ANDROID16_HW_BRINGUP are mutually exclusive)
endif
DEVICE_MANIFEST_FILE += device/kaon/ct1105_sb_android16/qemu/manifest.xml
BOARD_USES_METADATA_PARTITION := true
endif

# CT1105-SB real-hardware bring-up (Hi3798CV200 / bigfish): uses the same target-level 202504
# VINTF root manifest and /metadata mount point (mapped onto stock 32 MiB tmpdata = mmcblk0p21).
ifeq ($(strip $(CT1105_SB_ANDROID16_HW_BRINGUP)),true)
DEVICE_MANIFEST_FILE += device/kaon/ct1105_sb_android16/hw/manifest.xml
BOARD_USES_METADATA_PARTITION := true
endif
