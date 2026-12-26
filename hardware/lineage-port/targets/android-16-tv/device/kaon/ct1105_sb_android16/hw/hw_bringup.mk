# CT1105-SB (HiSilicon Hi3798CV200) real-hardware bring-up additions, enabled only with
# CT1105_SB_ANDROID16_HW_BRINGUP=true. Keeps QEMU bring-up and CONFIG_ONLY guards untouched.

# PhoneWindowManager reads Lineage framework resources through the android system context.
# Link the wake-key mask into the shared resource APK at build time.
PRODUCT_PACKAGE_OVERLAYS += device/kaon/ct1105_sb_android16/hw/overlay
PRODUCT_ENFORCE_RRO_EXCLUDED_OVERLAYS += device/kaon/ct1105_sb_android16/hw/overlay
PRODUCT_PACKAGES += Ct1105TvSettingsOverlay Ct1105RemoteKeyOverlay

# Set the CT1105 accessory profiles before the Bluetooth process starts.
# HCI detection and the separate phone-audio sink path remain independent.
PRODUCT_PRODUCT_PROPERTIES += \
    bluetooth.profile.hid.host.enabled=true \
    bluetooth.profile.a2dp.source.enabled=true \
    bluetooth.profile.avrcp.target.enabled=true \
    bluetooth.profile.bas.client.enabled=true

# IR is available at power-on. Keep Settings Bluetooth pairing for manual use.
PRODUCT_COPY_FILES += \
    device/kaon/ct1105_sb_android16/hw/ct1105-ir-home.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/sysconfig/ct1105-ir-home.xml \
    device/kaon/ct1105_sb_android16/hw/ct1105-keys.kl:$(TARGET_COPY_OUT_VENDOR)/usr/keylayout/ct1105-keys.kl

# Core Android 16 AIDL HALs proven in QEMU stage C2 (KeyMint 4 software, Health, Power).
PRODUCT_PACKAGES += \
    android.hardware.security.keymint-service \
    android.hardware.health-service.example \
    android.hardware.power-service.example

# CT1105-SB fstabs (default write-free Live-USB fstab.bigfish_liveusb + reference fstab.bigfish),
# hardware init, and KT GiGA Genie TableTV IR remote keylayout (hix5hd2-ir).
PRODUCT_COPY_FILES += \
    device/kaon/ct1105_sb_android16/hw/fstab.bigfish_liveusb:$(TARGET_COPY_OUT_VENDOR)/etc/fstab.bigfish_liveusb \
    device/kaon/ct1105_sb_android16/hw/fstab.bigfish:$(TARGET_COPY_OUT_VENDOR)/etc/fstab.bigfish \
    device/kaon/ct1105_sb_android16/hw/init.bigfish.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/hw/init.bigfish.rc \
    device/kaon/ct1105_sb_android16/hw/hix5hd2-ir.kl:$(TARGET_COPY_OUT_VENDOR)/usr/keylayout/hix5hd2-ir.kl

# Hardware feature permissions (Ethernet gmac1, USB host, Wi-Fi/BT QCA6174A, capacitive multitouch,
# KT IR receiver, and AIAO/USB audio output + microphone).
PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.ethernet.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.ethernet.xml \
    frameworks/native/data/etc/android.hardware.usb.host.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.usb.host.xml \
    frameworks/native/data/etc/android.hardware.wifi.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.xml \
    frameworks/native/data/etc/android.hardware.bluetooth.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.bluetooth.xml \
    frameworks/native/data/etc/android.hardware.bluetooth_le.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.bluetooth_le.xml \
    frameworks/native/data/etc/android.hardware.faketouch.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.faketouch.xml \
    frameworks/native/data/etc/android.hardware.touchscreen.multitouch.jazzhand.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.touchscreen.multitouch.jazzhand.xml \
    frameworks/native/data/etc/android.hardware.audio.output.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.audio.output.xml \
    device/kaon/ct1105_sb_android16/hw/android.hardware.microphone.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.microphone.xml

# Graphics & Built-in 1080p60 LCD (VDP G0 -> simpledrm /dev/dri/card0 + SwiftShader Vulkan / ANGLE GLES):
# SurfaceFlinger + ranchu DRM HWC3 + minigbm composite directly onto /dev/dri/card0 backed by the
# reserved 0x3e000000 VDP G0 ARGB8888 scanout buffer handed off by hisi_ct1105_vdp_handoff.
PRODUCT_SOONG_NAMESPACES += device/generic/goldfish
PRODUCT_PACKAGES += \
    android.hardware.graphics.composer3-service.ranchu \
    android.hardware.graphics.allocator-service.minigbm \
    mapper.minigbm \
    vulkan.pastel

# Mali-T720 Panfrost exposes OpenGL ES 2.0 on the physical panel.
PRODUCT_VENDOR_PROPERTIES += \
    media.c2.hal.selection=aidl \
    ro.hardware.egl=angle \
    ro.hardware.vulkan=pastel \
    ro.vendor.hwcomposer.display_finder_mode=drm \
    ro.opengles.version=131072 \
    debug.renderengine.backend=skiaglthreaded \
    debug.sf.vsync_reactor_ignore_present_fences=true \
    ro.sf.lcd_density=213 \
    wifi.interface=wlan0

# Expose an additional render resolution only in an explicitly selected test build.
# The HWC probes the active kernel with a real client target before offering it.
ifeq ($(strip $(CT1105_SB_TEST_GP0_720P)),true)
PRODUCT_VENDOR_PROPERTIES += ro.vendor.ct1105.gp0_720p=true
endif
# Optional client target scaled in GLES on the original 1:1-only kernel.
# Debuggable CT1105 also accepts a persist.ct1105.egl_720p true/false override.
# Native 1080p stays selectable in both profiles.
ifeq ($(strip $(CT1105_SB_TEST_EGL_720P)),true)
PRODUCT_VENDOR_PROPERTIES += ro.vendor.ct1105.egl_720p=true
endif

PRODUCT_SYSTEM_EXT_PROPERTIES += \
    service.sf.prime_shader_cache=0

# CT1105-SB has no camera hardware; disable cameraservice so system_server CameraManagerGlobal
# never polls ICameraService every 1.000s.
PRODUCT_PROPERTY_OVERRIDES += \
    config.disable_cameraservice=true

# Audio: Android 16 AIDL audio HAL (Primary AIAO TX2 -> ADAC card 0 + USB Audio IModule/usb for
# built-in Conexant USB_Mic & external USB DAC/speakers + Bluetooth LE/A2DP + Remote Submix)
# plus TinyALSA CLI diagnostic tools (tinymix, tinypcminfo, tinyplay, tinycap).
PRODUCT_PACKAGES += \
    com.android.hardware.audio \
    tinymix \
    tinypcminfo \
    tinyplay \
    tinycap
$(call inherit-product, hardware/interfaces/audio/aidl/default/audio_effects.mk)
$(call inherit-product, frameworks/av/services/audiopolicy/audio_policy_config_vendor_1.mk)
PRODUCT_COPY_FILES += \
    device/kaon/ct1105_sb_android16/hw/audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_policy_configuration.xml \
    device/google/cuttlefish/shared/config/audio/policy/primary_audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/primary_audio_policy_configuration.xml \
    frameworks/av/services/audiopolicy/config/bluetooth_with_le_audio_policy_configuration_7_0.xml:$(TARGET_COPY_OUT_VENDOR)/etc/bluetooth_with_le_audio_policy_configuration_7_0.xml

# Wi-Fi & Bluetooth userspace + official linux-firmware blobs for Qualcomm Atheros QCA6174A
# (ath10k_pci @ PCIe 0xf9860000 and ROME btusb on internal USB 2.0 host).
PRODUCT_PACKAGES += \
    com.android.hardware.wifi \
    wpa_supplicant
$(call add_soong_config_namespace, wpa_supplicant)
$(call add_soong_config_var_value, wpa_supplicant, platform_version, $(PLATFORM_VERSION))
$(call add_soong_config_var_value, wpa_supplicant, nl80211_driver, CONFIG_DRIVER_NL80211_QCA)

PRODUCT_COPY_FILES += \
    device/kaon/ct1105_sb_android16/hw/firmware/LICENSE.qualcomm:$(TARGET_COPY_OUT_VENDOR)/firmware/ath10k/LICENSE.qualcomm \
    device/kaon/ct1105_sb_android16/hw/firmware/ath10k/QCA6174/hw3.0/board-2.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/ath10k/QCA6174/hw3.0/board-2.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/ath10k/QCA6174/hw3.0/board.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/ath10k/QCA6174/hw3.0/board.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/ath10k/QCA6174/hw3.0/firmware-6.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/ath10k/QCA6174/hw3.0/firmware-6.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/ath10k/QCA6174/hw3.0/firmware-4.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/ath10k/QCA6174/hw3.0/firmware-4.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/ath10k/QCA6174/hw2.1/board-2.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/ath10k/QCA6174/hw2.1/board-2.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/ath10k/QCA6174/hw2.1/board.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/ath10k/QCA6174/hw2.1/board.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/ath10k/QCA6174/hw2.1/firmware-5.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/ath10k/QCA6174/hw2.1/firmware-5.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/qca/rampatch_usb_00000200.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/qca/rampatch_usb_00000200.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/qca/rampatch_usb_00000201.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/qca/rampatch_usb_00000201.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/qca/rampatch_usb_00000300.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/qca/rampatch_usb_00000300.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/qca/rampatch_usb_00000302.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/qca/rampatch_usb_00000302.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/qca/nvm_usb_00000200.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/qca/nvm_usb_00000200.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/qca/nvm_usb_00000201.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/qca/nvm_usb_00000201.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/qca/nvm_usb_00000300.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/qca/nvm_usb_00000300.bin \
    device/kaon/ct1105_sb_android16/hw/firmware/qca/nvm_usb_00000302.bin:$(TARGET_COPY_OUT_VENDOR)/firmware/qca/nvm_usb_00000302.bin
