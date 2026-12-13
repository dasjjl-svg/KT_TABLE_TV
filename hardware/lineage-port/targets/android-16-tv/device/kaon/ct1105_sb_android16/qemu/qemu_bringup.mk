# CT1105-SB Android 16: QEMU virt bring-up additions, enabled only with
# CT1105_SB_ANDROID16_QEMU_BRINGUP=true. Never for CT1105-SB hardware.

# android.hardware.security.keymint-service: software KeyMint 4 (+SecureClock, SharedSecret, RKP).
# keystore2 aborts at start-up without a /default KeyMint, and vold then waits forever for
# android.security.maintenance (QEMU stage A3) or init waits at 'wait_for_prop keystore.module_hash.sent true'.
# android.hardware.health-service.example: needed by system_server BatteryService once a display exists.
PRODUCT_PACKAGES += \
    android.hardware.security.keymint-service \
    android.hardware.health-service.example

PRODUCT_COPY_FILES += \
    device/kaon/ct1105_sb_android16/qemu/fstab.ct1105qemu:$(TARGET_COPY_OUT_VENDOR)/etc/fstab.ct1105qemu \
    device/kaon/ct1105_sb_android16/qemu/init.ct1105qemu.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/hw/init.ct1105qemu.rc

# Stage C2 graphics (QEMU virtio-gpu-pci 2D, software rendering): the Cuttlefish guest_swiftshader set
# (device/google/cuttlefish/host/libs/vm_manager/qemu_manager.cpp:133-145) as plain vendor modules, not APEXes:
# ranchu HWC3 with the DRM display finder and guest (libyuv) composition, minigbm AIDL allocator v2 + stable-C
# mapper 5 (instance minigbm), SwiftShader Vulkan under the system ANGLE EGL/GLES already in the image.
# The ranchu composer lives in the device/generic/goldfish Soong namespace (soong_namespace {}).
PRODUCT_SOONG_NAMESPACES += device/generic/goldfish
PRODUCT_PACKAGES += android.hardware.graphics.composer3-service.ranchu
PRODUCT_PACKAGES += android.hardware.graphics.allocator-service.minigbm
PRODUCT_PACKAGES += mapper.minigbm
PRODUCT_PACKAGES += vulkan.pastel
# ro.hardware.vulkan=pastel also selects the ranchu GuestFrameComposer (keep ro.vendor.hwcomposer.mode unset)
# and makes minigbm add CPU access to GPU buffers for SwiftShader.
PRODUCT_VENDOR_PROPERTIES += ro.hardware.egl=angle
PRODUCT_VENDOR_PROPERTIES += ro.hardware.vulkan=pastel
PRODUCT_VENDOR_PROPERTIES += ro.vendor.hwcomposer.display_finder_mode=drm
PRODUCT_VENDOR_PROPERTIES += ro.opengles.version=196609
PRODUCT_VENDOR_PROPERTIES += debug.renderengine.backend=skiaglthreaded
PRODUCT_VENDOR_PROPERTIES += debug.sf.vsync_reactor_ignore_present_fences=true
PRODUCT_VENDOR_PROPERTIES += ro.sf.lcd_density=213
PRODUCT_SYSTEM_EXT_PROPERTIES += service.sf.prime_shader_cache=0

# Stage C3 audio: AIDL example audio HAL (core + effects) as the vendor APEX com.android.hardware.audio with stub
# streams, as Cuttlefish does (device/google/cuttlefish/shared/device.mk:251-253,291-311). Without a HAL audioserver
# dies in AudioFlinger::onFirstRef every ~5 s and each system_server AudioSystem call waits up to 5 s.
PRODUCT_PACKAGES += com.android.hardware.audio
$(call inherit-product, hardware/interfaces/audio/aidl/default/audio_effects.mk)
$(call inherit-product, frameworks/av/services/audiopolicy/audio_policy_config_vendor_1.mk)
# Modules primary (= IModule/default), r_submix and bluetooth must all exist: the APEX VINTF fragment declares
# all three and audioserver waits for every declared IModule instance.
PRODUCT_COPY_FILES += device/google/cuttlefish/shared/config/audio/policy/audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_policy_configuration.xml
PRODUCT_COPY_FILES += device/google/cuttlefish/shared/config/audio/policy/primary_audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/primary_audio_policy_configuration.xml
PRODUCT_COPY_FILES += frameworks/av/services/audiopolicy/config/bluetooth_with_le_audio_policy_configuration_7_0.xml:$(TARGET_COPY_OUT_VENDOR)/etc/bluetooth_with_le_audio_policy_configuration_7_0.xml

# Stage C3 power: Android 16 HintManagerService dereferences IPower SupportInfo unconditionally
# (frameworks/base/services/core/java/com/android/server/power/hint/HintManagerService.java:330-337), so without a power HAL
# system_server dies in startOtherServices (QEMU stage C run 1, 2026-11-22). AOSP example IPower (getSupportInfo implemented,
# hardware/interfaces/power/aidl/default/Power.cpp:133; label system/sepolicy/vendor/file_contexts:97).
PRODUCT_PACKAGES += android.hardware.power-service.example
