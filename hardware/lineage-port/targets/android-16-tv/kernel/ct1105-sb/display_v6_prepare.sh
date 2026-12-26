#!/system/bin/sh
# Started by Android init during post-fs-data after firmware_class.path is set
# and before zygote/HAL/core classes.
# Prepares:
#   1. Wi-Fi directories + PCIe QCA6174A ath10k_pci firmware re-probe
#   2. KT GiGA Genie IR remote keylayouts in /data/system/devices/keylayout/
#   3. Realtek RTD2313E scaler power (lcdpower 1), 15.6" touchscreen power (tsppower 1),
#      and safe initial LCD brightness (backlight 185) via DDC/CI on /dev/i2c-3 (0x37)
#      [NOTE: internal speaker amp 0x3e is NEVER touched or unmuted!]
#   4. Audio policy XML bind-mount (Card 0 snd_ct1105_aiao + USB + Bluetooth A2DP/BLE + r_submix)
#   5. Dynamic GPU selection:
#        - If /dev/dri/renderD128 (Mali-T720 Panfrost) is present: read-only overlayfs on
#          /system/vendor/lib with Mesa3D 25.3 Panfrost + m.so, persist.graphics.egl=mesa
#        - Otherwise (simpledrm recovery.img): persist.graphics.egl=angle + bind_ro m.so
#   6. HWC3 composer bind_ro + KMS CRTC bring-up (drm_prime_crtc)
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
patches=/data/local/tmp
vendor_lib=/system/vendor/lib
vendor_etc=/system/vendor/etc
gralloc=/system/vendor/lib/libminigbm_gralloc.so
composer=/system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu
apex_audio=/apex/com.android.hardware.audio/bin/hw/android.hardware.audio.service-aidl.example
apex_wifi=/apex/com.android.hardware.wifi/bin/hw/android.hardware.wifi-service
audio_xml=/system/vendor/etc/audio_policy_configuration.xml
kmsg=/dev/kmsg

fail() {
    echo "<3>[ct1105-display] ERROR: $*" > "$kmsg"
    exit 1
}

# 0. Bind-mount CT1105 Audio & Wi-Fi AIDL HALs onto APEX entrypoints before HAL class starts
if [ -x "$patches/bind_ro" ] && [ -x "$patches/audio_hal" ] && [ -f "$apex_audio" ]; then
    chcon u:object_r:hal_audio_default_exec:s0 "$patches/audio_hal" 2>/dev/null || true
    "$patches/bind_ro" "$patches/audio_hal" "$apex_audio" "$patches" > "$kmsg" 2>&1 ||
        fail "read-only apex audio_hal bind"
fi
if [ -x "$patches/bind_ro" ] && [ -x "$patches/wifi_hal" ] && [ -f "$apex_wifi" ]; then
    chcon u:object_r:hal_wifi_default_exec:s0 "$patches/wifi_hal" 2>/dev/null || true
    "$patches/bind_ro" "$patches/wifi_hal" "$apex_wifi" "$patches" > "$kmsg" 2>&1 ||
        fail "read-only apex wifi_hal bind"
fi
if [ -x "$patches/bind_ro" ] && [ -r "$patches/HomeBrowserTV.apk" ] &&
   [ -f /system/product/app/HomeBrowserTV/HomeBrowserTV.apk ]; then
    chcon u:object_r:system_file:s0 "$patches/HomeBrowserTV.apk" 2>/dev/null || true
    "$patches/bind_ro" "$patches/HomeBrowserTV.apk" /system/product/app/HomeBrowserTV/HomeBrowserTV.apk "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-browser] WARN: HomeBrowserTV.apk bind_ro skipped" > "$kmsg"
fi
if [ -x "$patches/bind_ro" ] && [ -r "$patches/HomePanelTV.apk" ] &&
   [ -f /system/product/app/HomePanelTV/HomePanelTV.apk ]; then
    chcon u:object_r:system_file:s0 "$patches/HomePanelTV.apk" 2>/dev/null || true
    "$patches/bind_ro" "$patches/HomePanelTV.apk" /system/product/app/HomePanelTV/HomePanelTV.apk "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-homepanel] WARN: HomePanelTV.apk bind_ro skipped" > "$kmsg"
fi
if [ -x "$patches/bind_ro" ] && [ -r "$patches/RemoteHangulIME.apk" ] &&
   [ -f /system/product/app/RemoteHangulIME/RemoteHangulIME.apk ]; then
    chcon u:object_r:system_file:s0 "$patches/RemoteHangulIME.apk" 2>/dev/null || true
    "$patches/bind_ro" "$patches/RemoteHangulIME.apk" /system/product/app/RemoteHangulIME/RemoteHangulIME.apk "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-ime] WARN: RemoteHangulIME.apk bind_ro skipped" > "$kmsg"
fi
if [ -x "$patches/overlay_ro" ] && [ -r "$patches/Ct1105TvSettingsOverlay.apk" ] &&
   [ -d /system/product/overlay ]; then
    mkdir -p "$patches/product_overlay"
    cp "$patches/Ct1105TvSettingsOverlay.apk" "$patches/product_overlay/Ct1105TvSettingsOverlay.apk"
    chmod 0755 "$patches/product_overlay" 2>/dev/null || true
    chmod 0644 "$patches/product_overlay/Ct1105TvSettingsOverlay.apk" 2>/dev/null || true
    chcon -R u:object_r:system_file:s0 "$patches/product_overlay" 2>/dev/null || true
    "$patches/overlay_ro" "$patches/product_overlay" /system/product/overlay "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-overlay] WARN: product_overlay skipped" > "$kmsg"
fi
if [ -w /sys/power/wake_lock ]; then
    printf 'ct1105_ir_wake\n' > /sys/power/wake_lock 2>/dev/null || true
fi
if [ -x "$patches/clearkey_hal" ]; then
    chcon u:object_r:hal_drm_clearkey_aidl_exec:s0 "$patches/clearkey_hal" 2>/dev/null || true
fi

# 1. Prepare /data/vendor/wifi directories & default configs for wpa_supplicant AIDL service
mkdir -p /data/vendor/wifi/wpa/sockets
for wconf in /data/vendor/wifi/wpa/wpa_supplicant.conf /data/vendor/wifi/wpa/p2p_supplicant.conf; do
    if [ ! -s "$wconf" ]; then
        printf 'update_config=1\neapol_version=1\nap_scan=1\nfast_reauth=1\npmf=1\n' > "$wconf"
    fi
done
chown 1010:1010 /data/vendor/wifi /data/vendor/wifi/wpa /data/vendor/wifi/wpa/sockets /data/vendor/wifi/wpa/*.conf 2>/dev/null || true
chmod 0770 /data/vendor/wifi /data/vendor/wifi/wpa /data/vendor/wifi/wpa/sockets 2>/dev/null || true
chmod 0660 /data/vendor/wifi/wpa/*.conf 2>/dev/null || true

# 2. Re-probe built-in ath10k_pci (0000:01:*) now that firmware_class.path=/data/local/tmp/firmware
for pdev in /sys/bus/pci/devices/0000:01:*; do
    [ -e "$pdev" ] || continue
    if [ ! -d "$pdev/net" ]; then
        bdf="${pdev##*/}"
        echo "<6>[ct1105-wifi] Re-probing PCIe Wi-Fi endpoint $bdf with firmware path active" > "$kmsg"
        echo "$bdf" > /sys/bus/pci/drivers/ath10k_pci/unbind 2>/dev/null || true
        echo "$bdf" > /sys/bus/pci/drivers/ath10k_pci/bind 2>/dev/null ||
            echo "$bdf" > /sys/bus/pci/drivers_probe 2>/dev/null || true
    fi
done

# 3. Install KT GiGA Genie IR remote keylayouts where EventHub searches natively
if [ -r "$patches/kt_ir.kl" ]; then
    kl_dir=/data/system/devices/keylayout
    mkdir -p "$kl_dir"
    chown 1000:1000 /data/system /data/system/devices "$kl_dir" 2>/dev/null || true
    chmod 0775 /data/system /data/system/devices "$kl_dir" 2>/dev/null || true
    for kl_name in Vendor_0001_Product_0001_Version_0100.kl Vendor_0001_Product_0001.kl hix5hd2-ir.kl; do
        cp "$patches/kt_ir.kl" "$kl_dir/$kl_name"
        chown 1000:1000 "$kl_dir/$kl_name" 2>/dev/null || true
        chmod 0644 "$kl_dir/$kl_name" 2>/dev/null || true
    done
    restorecon -R /data/system/devices 2>/dev/null || true
    echo "<6>[ct1105-input] Installed KT IR remote keylayouts in $kl_dir" > "$kmsg"
fi

# 4. Ensure /dev/i2c-3 permissions for Lights HAL and power on RTD2313E LCD + 15.6" USB Touch Panel
if [ -e /dev/i2c-3 ]; then
    chmod 0660 /dev/i2c-3 2>/dev/null || true
    chown 0:1000 /dev/i2c-3 2>/dev/null || true
fi
if [ -x "$patches/ct1105_rtk_ctl" ]; then
    "$patches/ct1105_rtk_ctl" --nonfatal lcdpower 1 > "$kmsg" 2>&1 || true
    "$patches/ct1105_rtk_ctl" --nonfatal tsppower 1 > "$kmsg" 2>&1 || true
    "$patches/ct1105_rtk_ctl" --nonfatal backlight 185 > "$kmsg" 2>&1 || true
    echo "<6>[ct1105-rtk] Initialized RTD2313E lcdpower=1 tsppower=1 backlight=185 (speaker 0x3e untouched)" > "$kmsg"
fi

# 5. Mount read-only overlay on /system/vendor/etc exposing audio_policy + microphone feature (with bind_ro fallback)
etc_overlaid=0
if [ -x "$patches/overlay_ro" ] && [ -d "$patches/vendor_etc" ]; then
    if [ -r "$patches/audio_policy_configuration.xml" ]; then
        cp "$patches/audio_policy_configuration.xml" "$patches/vendor_etc/audio_policy_configuration.xml"
    fi
    if [ -r "$patches/android.hardware.microphone.xml" ]; then
        mkdir -p "$patches/vendor_etc/permissions"
        cp "$patches/android.hardware.microphone.xml" "$patches/vendor_etc/permissions/android.hardware.microphone.xml"
    fi
    chmod 0755 "$patches/vendor_etc" "$patches/vendor_etc/permissions" 2>/dev/null || true
    chmod 0644 "$patches/vendor_etc/"*.xml "$patches/vendor_etc/permissions/"*.xml 2>/dev/null || true
    chcon -R u:object_r:vendor_configs_file:s0 "$patches/vendor_etc" 2>/dev/null || true
    if "$patches/overlay_ro" "$patches/vendor_etc" "$vendor_etc" "$patches" > "$kmsg" 2>&1; then
        etc_overlaid=1
        echo "<6>[ct1105-audio] Activated read-only /system/vendor/etc overlay (audio_policy + microphone)" > "$kmsg"
    fi
fi
if [ "$etc_overlaid" -eq 0 ] && [ -r "$patches/audio_policy_configuration.xml" ] && [ -f "$audio_xml" ]; then
    "$patches/bind_ro" "$patches/audio_policy_configuration.xml" "$audio_xml" "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-audio] WARN: audio_policy_configuration.xml bind_ro skipped" > "$kmsg"
fi

# 6. Configure 2 GiB Dalvik VM heap, ZRAM swap, and force simpledrm connector online
setprop dalvik.vm.heapstartsize 8m 2>/dev/null || true
setprop dalvik.vm.heapgrowthlimit 192m 2>/dev/null || true
setprop dalvik.vm.heapsize 384m 2>/dev/null || true
setprop dalvik.vm.heaptargetutilization 0.75 2>/dev/null || true
setprop dalvik.vm.heapminfree 2m 2>/dev/null || true
setprop dalvik.vm.heapmaxfree 8m 2>/dev/null || true

if [ -b /dev/block/zram0 ] && ! grep -q zram0 /proc/swaps 2>/dev/null; then
    printf 'lz4\n' > /sys/block/zram0/comp_algorithm 2>/dev/null || true
    printf '805306368\n' > /sys/block/zram0/disksize 2>/dev/null || true
    mkswap /dev/block/zram0 >/dev/null 2>&1 && swapon /dev/block/zram0 2>/dev/null || true
    printf '80\n' > /proc/sys/vm/swappiness 2>/dev/null || true
fi
printf '5\n' > /proc/sys/vm/dirty_background_ratio 2>/dev/null || true
printf '15\n' > /proc/sys/vm/dirty_ratio 2>/dev/null || true
printf '80\n' > /proc/sys/vm/vfs_cache_pressure 2>/dev/null || true

found_conn=""
for c in /sys/class/drm/card0-Unknown-1/status /sys/class/drm/card1-Unknown-1/status /sys/class/drm/card2-Unknown-1/status; do
    if [ -w "$c" ]; then
        found_conn="$c"
        break
    fi
done

[ -r "$patches/m.so" ] && [ -x "$patches/hwc3" ] &&
    [ -x "$patches/drm_prime_crtc" ] && [ -x "$patches/bind_ro" ] || fail "display payload missing"
[ -n "$found_conn" ] && [ -f "$gralloc" ] && [ -f "$composer" ] ||
    fail "display targets unavailable"
printf 'on\n' > "$found_conn" || fail "force connector on"

# 7. Dynamic GPU selection: Mesa3D Panfrost (Mali-T720) when renderD128 exists, else ANGLE + Pastel
gpu_mode="angle"
if [ -e /dev/dri/renderD128 ] && [ -x "$patches/overlay_ro" ] &&
   [ -f "$patches/mesa_vendor_lib/egl/libEGL_mesa.so" ]; then
    chmod 0666 /dev/dri/renderD128 /dev/dri/card* 2>/dev/null || true
    chcon u:object_r:gpu_device:s0 /dev/dri/renderD128 /dev/dri/card* 2>/dev/null || true
    cp "$patches/m.so" "$patches/mesa_vendor_lib/libminigbm_gralloc.so"
    if [ -f "$vendor_lib/libdrm.so" ] && [ ! -f "$patches/mesa_vendor_lib/libdrm.so" ]; then
        cp "$vendor_lib/libdrm.so" "$patches/mesa_vendor_lib/libdrm.so"
    fi
    chmod 0755 "$patches/mesa_vendor_lib" "$patches/mesa_vendor_lib/egl" 2>/dev/null || true
    chmod 0644 "$patches/mesa_vendor_lib/"*.so "$patches/mesa_vendor_lib/egl/"*.so 2>/dev/null || true
    chcon u:object_r:vendor_file:s0 "$patches/mesa_vendor_lib" "$patches/mesa_vendor_lib/egl" 2>/dev/null || true
    chcon u:object_r:same_process_hal_file:s0 "$patches/mesa_vendor_lib/"*.so "$patches/mesa_vendor_lib/egl/"*.so 2>/dev/null || true
    if "$patches/overlay_ro" "$patches/mesa_vendor_lib" "$vendor_lib" "$patches" > "$kmsg" 2>&1; then
        setprop persist.graphics.egl mesa 2>/dev/null || true
        if [ -x "$patches/ct1105_resetprop" ]; then
            "$patches/ct1105_resetprop" ro.hardware.egl mesa > "$kmsg" 2>&1 || true
            "$patches/ct1105_resetprop" ro.hardware.vulkan "" > "$kmsg" 2>&1 || true
            "$patches/ct1105_resetprop" ro.hwui.use_vulkan false > "$kmsg" 2>&1 || true
        fi
        setprop debug.hwui.renderer opengl 2>/dev/null || true
        for df_min in /sys/devices/platform/soc@f0000000/f9200000.gpu/devfreq/*/min_freq; do
            [ -w "$df_min" ] && printf '300000000\n' > "$df_min" 2>/dev/null || true
        done
        gpu_mode="panfrost-mesa"
        echo "<6>[ct1105-gpu] Activated Mesa3D 25.3 Panfrost hardware GLES on /dev/dri/renderD128" > "$kmsg"
    else
        echo "<4>[ct1105-gpu] WARN: overlay_ro failed; falling back to ANGLE + bind_ro gralloc" > "$kmsg"
    fi
fi

if [ "$gpu_mode" = "angle" ]; then
    setprop persist.graphics.egl angle 2>/dev/null || true
    chcon u:object_r:same_process_hal_file:s0 "$patches/m.so" 2>/dev/null || true
    "$patches/bind_ro" "$patches/m.so" "$gralloc" "$patches" > "$kmsg" 2>&1 || fail "read-only gralloc bind"
    echo "<6>[ct1105-gpu] Using ANGLE + Pastel Vulkan GLES path (renderD128 absent or fallback)" > "$kmsg"
fi

chcon u:object_r:hal_graphics_composer_default_exec:s0 "$patches/hwc3" 2>/dev/null || true
"$patches/bind_ro" "$patches/hwc3" "$composer" "$patches" > "$kmsg" 2>&1 || fail "read-only composer bind"
echo "<6>[ct1105-display] v6 prep complete (gpu=$gpu_mode); initializing CRTC before Android services" > "$kmsg"
exec "$patches/drm_prime_crtc" > "$kmsg" 2>&1
