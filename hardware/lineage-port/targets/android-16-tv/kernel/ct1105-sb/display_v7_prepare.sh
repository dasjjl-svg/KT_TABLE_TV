#!/system/bin/sh
# Started by Android init during post-fs-data after firmware_class.path is set
# and before zygote/HAL/core classes.
# Prepares (v7):
#   1. Wi-Fi directories + PCIe QCA6174A ath10k_pci firmware re-probe
#   2. KT GiGA Genie IR remote keylayouts in /data/system/devices/keylayout/
#   3. Realtek RTD2313E scaler power (lcdpower 1), 15.6" touchscreen power (tsppower 1),
#      and safe initial LCD brightness (backlight 185) via DDC/CI on /dev/i2c-3 (0x37)
#      [NOTE: internal speaker amp 0x3e is NEVER touched or unmuted!]
#   4. Read-only /system/vendor/etc overlayfs exposing BOTH:
#        - audio_policy_configuration.xml (Card 0 snd_ct1105_aiao + USB + BT A2DP/BLE + r_submix)
#        - media_codecs.xml + media_codecs_performance.xml (c2.ct1105.{avc,hevc,vp8,vp9,av1}.decoder)
#   5. Codec2 & DMA-BUF heap permissions + 4-core AV1 fallback tuning
#   6. Native Hi3798CV200 VDP KMS (card*-HDMI-A-1) or simpledrm (card*-Unknown-1) connector bring-up
#   7. Dynamic GPU selection (Panfrost Mesa3D 25.3 on Mali-T720 renderD128, else ANGLE) +
#      upgraded multi-plane zero-copy m.so + VDP V0 hardware-underlay hwc3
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

# Dalvik VM heap first: zygote reads these when it starts after post-fs-data, and a later
# failure in this script must not leave apps on the 16 MiB default heap.
setprop dalvik.vm.heapstartsize 8m 2>/dev/null || true
setprop dalvik.vm.heapgrowthlimit 192m 2>/dev/null || true
setprop dalvik.vm.heapsize 384m 2>/dev/null || true
setprop dalvik.vm.heaptargetutilization 0.75 2>/dev/null || true
setprop dalvik.vm.heapminfree 2m 2>/dev/null || true
setprop dalvik.vm.heapmaxfree 8m 2>/dev/null || true

fail() {
    echo "<3>[ct1105-display] ERROR: $*" > "$kmsg"
    exit 1
}

crtc_ready_done=0
ensure_crtc_marker() {
    rc=$?
    if [ "$crtc_ready_done" -eq 0 ] && [ "$rc" -ne 0 ]; then
        : > /dev/.ct1105-crtc-failed 2>/dev/null || true
        : > /dev/.ct1105-crtc-ready 2>/dev/null || true
        chmod 0644 /dev/.ct1105-crtc-failed /dev/.ct1105-crtc-ready 2>/dev/null || true
        echo "<3>[ct1105-display] WARN: display_v7_prepare exited ($rc); wrote fallback crtc-ready marker" > "$kmsg" 2>/dev/null || true
    fi
}
trap ensure_crtc_marker EXIT

configure_zram() {
    zram=/dev/block/zram0
    zsys=/sys/block/zram0
    if grep -Eq '^/dev/(block/)?zram0[[:space:]]' /proc/swaps; then
        return 0
    fi
    if [ ! -b "$zram" ]; then
        echo "<4>[ct1105-mem] zram0 unavailable; check the kernel zram driver" > "$kmsg"
        return 0
    fi
    if ! size=$(cat "$zsys/disksize"); then
        echo "<4>[ct1105-mem] Cannot read zram0 disksize" > "$kmsg"
        return 0
    fi
    if [ "$size" = 0 ]; then
        printf 'lz4\n' > "$zsys/comp_algorithm" ||
            echo "<4>[ct1105-mem] Could not select LZ4; using current zram compressor" > "$kmsg"
        if ! printf '805306368\n' > "$zsys/disksize"; then
            echo "<4>[ct1105-mem] Could not set zram0 disksize" > "$kmsg"
            return 0
        fi
        if ! mkswap "$zram" > "$kmsg" 2>&1; then
            echo "<4>[ct1105-mem] Could not initialize zram0 swap header" > "$kmsg"
            return 0
        fi
    fi
    if swapon "$zram" > "$kmsg" 2>&1 &&
       grep -Eq '^/dev/(block/)?zram0[[:space:]]' /proc/swaps; then
        printf '0\n' > /proc/sys/vm/page-cluster 2>/dev/null || true
        printf '100\n' > /proc/sys/vm/swappiness ||
            echo "<4>[ct1105-mem] Could not set swappiness" > "$kmsg"
        echo "<6>[ct1105-mem] Activated zram0 swap" > "$kmsg"
    else
        echo "<4>[ct1105-mem] zram0 inactive after swapon; check swap header and kernel log" > "$kmsg"
    fi
}
configure_zram
# 256 KiB USB read-ahead & ZRAM/USB 2.0 writeback byte limits before zygote starts.
for ra in /sys/block/sda/queue/read_ahead_kb /sys/block/sdb/queue/read_ahead_kb; do
    [ -w "$ra" ] && printf '256\n' > "$ra" 2>/dev/null || true
done
for qnr in /sys/block/sda/queue/nr_requests /sys/block/sdb/queue/nr_requests; do
    [ -w "$qnr" ] && printf '64\n' > "$qnr" 2>/dev/null || true
done
for lra in /sys/block/loop*/queue/read_ahead_kb; do
    [ -w "$lra" ] && printf '256\n' > "$lra" 2>/dev/null || true
done
for gov in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor /sys/devices/system/cpu/cpufreq/policy*/scaling_governor; do
    [ -w "$gov" ] && printf 'performance\n' > "$gov" 2>/dev/null || true
done
printf '0\n' > /proc/sys/vm/page-cluster 2>/dev/null || true
printf '100\n' > /proc/sys/vm/swappiness 2>/dev/null || true
printf '4194304\n' > /proc/sys/vm/dirty_background_bytes 2>/dev/null || true
printf '16777216\n' > /proc/sys/vm/dirty_bytes 2>/dev/null || true
printf '80\n' > /proc/sys/vm/vfs_cache_pressure 2>/dev/null || true
if [ -w /sys/kernel/mm/lru_gen/enabled ]; then
    printf 'y\n' > /sys/kernel/mm/lru_gen/enabled 2>/dev/null || true
fi
if [ -w /sys/kernel/mm/lru_gen/min_ttl_ms ]; then
    printf '1000\n' > /sys/kernel/mm/lru_gen/min_ttl_ms 2>/dev/null || true
fi
setprop debug.sf.nobootanimation 1 2>/dev/null || true
setprop service.sf.prime_shader_cache 0 2>/dev/null || true
if [ -x "$patches/ct1105_resetprop" ]; then
    "$patches/ct1105_resetprop" config.disable_cameraservice true > "$kmsg" 2>&1 || true
fi
setprop config.disable_cameraservice true 2>/dev/null || true
setprop ctl.stop cameraserver 2>/dev/null || true

# Seed optional user-provided ADB public keys (/data/local/tmp/adb_keys) for ro.adb.secure=1 before adbd starts
if [ -r "$patches/adb_keys" ]; then
    mkdir -p /data/misc/adb 2>/dev/null || true
    chown 1000:2000 /data/misc/adb 2>/dev/null || true
    chmod 0750 /data/misc/adb 2>/dev/null || true
    chcon u:object_r:adb_keys_file:s0 /data/misc/adb 2>/dev/null || true
    touch /data/misc/adb/adb_keys 2>/dev/null || true
    while IFS= read -r kline || [ -n "$kline" ]; do
        [ -n "$kline" ] || continue
        kbody="${kline%% *}"
        if ! grep -Fq "$kbody" /data/misc/adb/adb_keys 2>/dev/null; then
            printf '%s\n' "$kline" >> /data/misc/adb/adb_keys 2>/dev/null || true
        fi
    done < "$patches/adb_keys"
    chown 1000:2000 /data/misc/adb/adb_keys 2>/dev/null || true
    chmod 0640 /data/misc/adb/adb_keys 2>/dev/null || true
    chcon u:object_r:adb_keys_file:s0 /data/misc/adb/adb_keys 2>/dev/null || true
fi
setprop persist.sys.usb.config adb 2>/dev/null || true
setprop persist.adb.tcp.port 5555 2>/dev/null || true

# Persist and apply deterministic eth0 MAC before netd brings eth0 up so DHCP IP stays stable
if [ -d /sys/class/net/eth0 ]; then
    mkdir -p /data/misc/dhcp 2>/dev/null || true
    eth_mac_file=/data/misc/dhcp/eth0.mac
    eth_mac=""
    if [ -r "$eth_mac_file" ]; then
        eth_mac="$(tr 'A-F' 'a-f' < "$eth_mac_file" 2>/dev/null | tr -d '[:space:]')"
    fi
    case "$eth_mac" in
        [0-9a-f][02468ace]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]) ;;
        *)
            rand_hex="$(od -An -N3 -tx1 /dev/urandom 2>/dev/null | tr -d '[:space:]')"
            case "$rand_hex" in
                [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f])
                    b1="$(printf '%s' "$rand_hex" | cut -c1-2)"
                    b2="$(printf '%s' "$rand_hex" | cut -c3-4)"
                    b3="$(printf '%s' "$rand_hex" | cut -c5-6)"
                    ;;
                *)
                    b1="64"
                    b2="30"
                    b3="de"
                    ;;
            esac
            eth_mac="02:11:05:$b1:$b2:$b3"
            printf '%s\n' "$eth_mac" > "$eth_mac_file" 2>/dev/null || true
            chmod 0644 "$eth_mac_file" 2>/dev/null || true
            ;;
    esac
    cur_mac="$(tr 'A-F' 'a-f' < /sys/class/net/eth0/address 2>/dev/null | tr -d '[:space:]')"
    if [ -n "$eth_mac" ] && [ "$cur_mac" != "$eth_mac" ]; then
        ip link set dev eth0 down 2>/dev/null || true
        if ip link set dev eth0 address "$eth_mac" 2>/dev/null; then
            echo "<6>[ct1105-net] Set stable eth0 MAC $eth_mac" > "$kmsg"
        fi
    fi
fi

# Lock down root/HAL executables in /data/local/tmp and self-bind wpa_supp read-only (SEC-2)
for root_bin in "$patches/wpa_supp" "$patches/bt_hci" "$patches/c2_hal" "$patches/ct1105-dav1d64" "$patches/clearkey_hal" "$patches/light_hal" "$patches/ct1105_whisperd" "$patches/hwc3" "$patches/hwc3_v2"; do
    if [ -f "$root_bin" ]; then
        chown 0:0 "$root_bin" 2>/dev/null || true
        chmod 0755 "$root_bin" 2>/dev/null || true
    fi
done
if [ -x "$patches/bind_ro" ] && [ -x "$patches/wpa_supp" ] &&
   ! grep -Fq " $patches/wpa_supp " /proc/mounts 2>/dev/null; then
    chcon u:object_r:hal_wifi_supplicant_default_exec:s0 "$patches/wpa_supp" 2>/dev/null || true
    "$patches/bind_ro" "$patches/wpa_supp" "$patches/wpa_supp" "$patches" > "$kmsg" 2>&1 || true
fi

# Older USB system partitions load this updated ramdisk script at post-fs-data,
# before init starts the main-class Codec2 services.
if [ "$(getprop media.c2.hal.selection)" != aidl ]; then
    setprop media.c2.hal.selection aidl ||
        echo "<4>[ct1105-media] Could not select the AIDL Codec2 stores" > "$kmsg"
fi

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
# Updated product images ship the browser and static settings RRO together.
# Only the older product needs either APK supplied by userdata.
product_settings=/system/product/overlay/Ct1105TvSettingsOverlay.apk
if [ ! -f "$product_settings" ] && [ -x "$patches/bind_ro" ] && [ -r "$patches/HomeBrowserTV.apk" ] &&
   [ -f /system/product/app/HomeBrowserTV/HomeBrowserTV.apk ]; then
    chcon u:object_r:system_file:s0 "$patches/HomeBrowserTV.apk" 2>/dev/null || true
    "$patches/bind_ro" "$patches/HomeBrowserTV.apk" /system/product/app/HomeBrowserTV/HomeBrowserTV.apk "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-browser] WARN: HomeBrowserTV.apk bind_ro skipped" > "$kmsg"
fi
# Only the original v7 product needs the early launcher replacement. Newer
# product launchers are authoritative; PackageManager handles signed updates.
product_home=/system/product/app/HomePanelTV/HomePanelTV.apk
legacy_home_sha=e520bdd76a15addf851c0cbda6f776b4cb2b75f2bd7e9fdfc2b9501604e8c7aa
if [ -x "$patches/bind_ro" ] && [ -r "$product_home" ] &&
   [ "$(sha256sum "$product_home" 2>/dev/null | cut -d ' ' -f 1)" = "$legacy_home_sha" ] &&
   cmp -s "$patches/HomePanelTV.apk" /ct1105_boot_sync/HomePanelTV.apk; then
    chcon u:object_r:system_file:s0 "$patches/HomePanelTV.apk" 2>/dev/null || true
    "$patches/bind_ro" "$patches/HomePanelTV.apk" "$product_home" "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-homepanel] WARN: HomePanelTV.apk bind_ro skipped" > "$kmsg"
fi
if [ -x "$patches/bind_ro" ] && [ -r "$patches/RemoteHangulIME.apk" ] &&
   [ -f /system/product/app/RemoteHangulIME/RemoteHangulIME.apk ]; then
    chcon u:object_r:system_file:s0 "$patches/RemoteHangulIME.apk" 2>/dev/null || true
    "$patches/bind_ro" "$patches/RemoteHangulIME.apk" /system/product/app/RemoteHangulIME/RemoteHangulIME.apk "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-ime] WARN: RemoteHangulIME.apk bind_ro skipped" > "$kmsg"
fi
if [ ! -f "$product_settings" ] && [ -x "$patches/overlay_ro" ] && [ -r "$patches/Ct1105TvSettingsOverlay.apk" ] &&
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

# 2. Non-blocking background ath10k_pci re-probe ONLY when early initramfs firmware was absent (-2)
#    and NEVER after a -110 (ETIMEDOUT) target wait failure (prevents post-fs-data critical-path hang).
for pdev in /sys/bus/pci/devices/0000:01:*; do
    [ -e "$pdev" ] || continue
    if [ ! -d "$pdev/net" ]; then
        bdf="${pdev##*/}"
        (
            ath_log="$(dmesg 2>/dev/null | grep -E 'ath10k_pci' || true)"
            if printf '%s\n' "$ath_log" | grep -Eq '(-110|failed to wait for target)'; then
                echo "<4>[ct1105-wifi] Skipping ath10k_pci unbind on $bdf after -110 timeout to prevent bus hang" > "$kmsg" 2>/dev/null || true
                exit 0
            fi
            if printf '%s\n' "$ath_log" | grep -Eq '(-2|Failed to find firmware)'; then
                echo "<6>[ct1105-wifi] Background 1-shot ath10k_pci re-probe on $bdf after early -2" > "$kmsg" 2>/dev/null || true
                echo "$bdf" > /sys/bus/pci/drivers/ath10k_pci/unbind 2>/dev/null || true
                echo "$bdf" > /sys/bus/pci/drivers/ath10k_pci/bind 2>/dev/null ||
                    echo "$bdf" > /sys/bus/pci/drivers_probe 2>/dev/null || true
            fi
        ) </dev/null >/dev/null 2>&1 &
    fi
done

# 3. Install KT GiGA Genie IR remote keylayouts where EventHub searches natively
if [ -r "$patches/kt_ir.kl" ]; then
    kl_dir=/data/system/devices/keylayout
    mkdir -p "$kl_dir"
    chown 1000:1000 /data/system /data/system/devices "$kl_dir" 2>/dev/null || true
    chmod 0775 /data/system /data/system/devices "$kl_dir" 2>/dev/null || true
    for kl_name in Vendor_0001_Product_0001_Version_0100.kl Vendor_0001_Product_0001.kl hix5hd2-ir.kl; do
        sed -E \
            -e 's/^key (102|582|428)[[:space:]]+ASSIST[[:space:]]+WAKE$/key \1   MACRO_4             WAKE/' \
            -e 's/^key (116|142)[[:space:]]+POWER[[:space:]]+WAKE$/key \1   MACRO_4             WAKE/' \
            "$patches/kt_ir.kl" > "$kl_dir/$kl_name"
        chown 1000:1000 "$kl_dir/$kl_name" 2>/dev/null || true
        chmod 0644 "$kl_dir/$kl_name" 2>/dev/null || true
    done
    restorecon -R /data/system/devices 2>/dev/null || true
    echo "<6>[ct1105-input] Installed KT IR remote keylayouts in $kl_dir" > "$kmsg"
fi

# 4. Ensure /dev/i2c-3 permissions for Lights HAL and power on RTD2313E 11.6" FHD IPS LCD
if [ -e /dev/i2c-3 ]; then
    chmod 0660 /dev/i2c-3 2>/dev/null || true
    chown 0:1000 /dev/i2c-3 2>/dev/null || true
fi
if [ -x "$patches/ct1105_rtk_ctl" ]; then
    "$patches/ct1105_rtk_ctl" --nonfatal lcdpower 1 > "$kmsg" 2>&1 || true
    sleep 0.05 2>/dev/null || true
    "$patches/ct1105_rtk_ctl" --nonfatal tsppower 1 > "$kmsg" 2>&1 || true
    sleep 0.05 2>/dev/null || true
    "$patches/ct1105_rtk_ctl" --nonfatal backlight 185 > "$kmsg" 2>&1 || true
    "$patches/ct1105_rtk_ctl" --nonfatal ir-repeat 350 85 > "$kmsg" 2>&1 || true
    echo "<6>[ct1105-rtk] Initialized RTD2313E lcdpower=1 tsppower=1 backlight=185 (speaker 0x3e untouched)" > "$kmsg"
fi

# The AOSP dav1d decoder presents planar Android YV12 buffers. Prepare the
# vendor default first, including when userdata came from a previous trial.
codec_profile() {
    sed -E '/<MediaCodec name="c2[.]ct1105[.]av1[.]decoder"/s/rank="[0-9]+"/rank="'"$1"'"/' \
        "$patches/media_codecs.xml" > "$2.tmp" &&
        chmod 0644 "$2.tmp" && mv -f "$2.tmp" "$2"
}

# 5. Mount read-only overlay on /system/vendor/etc exposing audio_policy + media_codecs (c2.ct1105.*) + microphone feature
etc_overlaid=0
if [ -x "$patches/overlay_ro" ] && [ -d "$patches/vendor_etc" ]; then
    if [ -r "$patches/audio_policy_configuration.xml" ]; then
        cp "$patches/audio_policy_configuration.xml" "$patches/vendor_etc/audio_policy_configuration.xml"
    fi
    if [ -r "$patches/media_codecs.xml" ]; then
        codec_profile 6 "$patches/vendor_etc/media_codecs.xml" || fail "prepare vendor codec profile"
    fi
    if [ -r "$patches/media_codecs_performance.xml" ]; then
        cp "$patches/media_codecs_performance.xml" "$patches/vendor_etc/media_codecs_performance.xml"
    fi
    if [ -r "$patches/android.hardware.microphone.xml" ]; then
        mkdir -p "$patches/vendor_etc/permissions"
        cp "$patches/android.hardware.microphone.xml" "$patches/vendor_etc/permissions/android.hardware.microphone.xml"
    fi
    if [ -x "$patches/widevine/android.hardware.drm-service.widevine" ] || [ -x "$patches/widevine/bin/hw/android.hardware.drm-service.widevine" ]; then
        mkdir -p /data/vendor/mediadrm "$patches/vendor_etc/vintf/manifest" "$patches/widevine/bin/hw"
        if [ ! -x "$patches/widevine/bin/hw/android.hardware.drm-service.widevine" ] && [ -x "$patches/widevine/android.hardware.drm-service.widevine" ]; then
            cp -f "$patches/widevine/android.hardware.drm-service.widevine" "$patches/widevine/bin/hw/android.hardware.drm-service.widevine"
            chmod 0755 "$patches/widevine/bin/hw/android.hardware.drm-service.widevine" 2>/dev/null || true
        fi
        if [ -r "$patches/widevine/apex_manifest.pb" ] && [ -d /apex ]; then
            mkdir -p /apex/com.google.android.widevine 2>/dev/null || true
            mount -o bind "$patches/widevine" /apex/com.google.android.widevine 2>/dev/null || true
        fi
        chown 1013:1019 /data/vendor/mediadrm 2>/dev/null || true
        chmod 0770 /data/vendor/mediadrm 2>/dev/null || true
        cat > "$patches/vendor_etc/vintf/manifest/com.google.android.widevine.xml" <<'WV_EOF'
<?xml version="1.0" encoding="utf-8"?>
<manifest version="9.0" type="device">
    <hal format="aidl">
        <name>android.hardware.drm</name>
        <version>1</version>
        <fqname>IDrmFactory/widevine</fqname>
    </hal>
</manifest>
WV_EOF
        chmod 0755 "$patches/vendor_etc/vintf" "$patches/vendor_etc/vintf/manifest" 2>/dev/null || true
        chmod 0644 "$patches/vendor_etc/vintf/manifest/com.google.android.widevine.xml" 2>/dev/null || true
    fi
    chmod 0755 "$patches/vendor_etc" "$patches/vendor_etc/permissions" 2>/dev/null || true
    chmod 0644 "$patches/vendor_etc/"*.xml "$patches/vendor_etc/permissions/"*.xml 2>/dev/null || true
    chcon -R u:object_r:vendor_configs_file:s0 "$patches/vendor_etc" 2>/dev/null || true
    if "$patches/overlay_ro" "$patches/vendor_etc" "$vendor_etc" "$patches" > "$kmsg" 2>&1; then
        etc_overlaid=1
        [ -e /apex/apex-info-list.xml ] && touch /apex/apex-info-list.xml 2>/dev/null || true
        echo "<6>[ct1105-media] Activated read-only /system/vendor/etc overlay (audio_policy + c2.ct1105 media_codecs + microphone)" > "$kmsg"
    fi
fi
if [ "$etc_overlaid" -eq 0 ] && [ -r "$patches/audio_policy_configuration.xml" ] && [ -f "$audio_xml" ]; then
    "$patches/bind_ro" "$patches/audio_policy_configuration.xml" "$audio_xml" "$patches" > "$kmsg" 2>&1 ||
        echo "<4>[ct1105-audio] WARN: audio_policy_configuration.xml bind_ro skipped" > "$kmsg"
fi
swcodec_ready=0
if [ -x "$patches/bind_ro" ] && [ -r /apex/com.android.media.swcodec/etc/media_codecs.xml ]; then
    sed -E \
        -e 's/max="4096x4096"/max="1920x1088"/g' \
        -e 's/max="2048x2048"/max="1920x1088"/g' \
        -e 's/range="1-34560"/range="1-8160"/g' \
        -e 's/range="1-16384"/range="1-8160"/g' \
        -e 's/range="1-196608"/range="1-32640"/g' \
        -e 's/range="1-65536"/range="1-32640"/g' \
        -e 's/range="1-2073600"/range="1-489600"/g' \
        -e 's/range="1-2000000"/range="1-1958400"/g' \
        -e 's/range="1-491520"/range="1-489600"/g' \
        -e 's/range="1-500000"/range="1-489600"/g' \
        -e 's/range="1-8192"/range="1-3600"/g' \
        -e 's/range="1-245760"/range="1-108000"/g' \
        -e '/c2\.android\.av1/,/<\/MediaCodec>/s/max="1920x1088"/max="1280x720"/g' \
        /apex/com.android.media.swcodec/etc/media_codecs.xml > "$patches/swcodec_media_codecs_1080p.xml" &&
        chmod 0644 "$patches/swcodec_media_codecs_1080p.xml" &&
        swcodec_ready=1 || true
fi

# 6. Configure DMA-BUF CMA heap permissions, KMS/renderD128 node permissions, and 4-core Codec2 threading
#    NOTE: hisi-vdp (card1) is a KMS-only driver without a renderD* node; same-process minigbm (m.so)
#    inside app RenderThreads opens /dev/dri/card1 for PRIME DMA-BUF import, while Linux DRM core
#    enforces DRM_MASTER so only HWC3 can perform KMS modesetting/commits.
if [ -d /dev/dma_heap ]; then
    chmod 0666 /dev/dma_heap/* 2>/dev/null || true
fi
chmod 0666 /dev/dri/card* /dev/dri/renderD* 2>/dev/null || true
chcon u:object_r:gpu_device:s0 /dev/dri/card* /dev/dri/renderD* 2>/dev/null || true
if [ -e /dev/ct1105-vdec ]; then
    chown 1046:1006 /dev/ct1105-vdec 2>/dev/null || true
    chmod 0660 /dev/ct1105-vdec 2>/dev/null || true
    chcon u:object_r:video_device:s0 /dev/ct1105-vdec 2>/dev/null || true
fi
# Enable VDP V0 hardware zero-copy NV12/NV21 underlay by default now that V0 IFIR 422->444
# and VDM->VCVM SDR color pipe + VDP_HDR_REGUP match stock Hi3798CV200 true-color output.
# Set persist.ct1105.vdp.overlay.force=false to force Panfrost GLES client composition.
if [ "$(getprop persist.ct1105.vdp.overlay.force)" = "false" ]; then
    setprop persist.ct1105.vdp.overlay false 2>/dev/null || true
else
    setprop persist.ct1105.vdp.overlay true 2>/dev/null || true
fi
if [ "$(getprop persist.ct1105.egl_720p.force)" = "true" ]; then
    setprop persist.ct1105.egl_720p true 2>/dev/null || true
elif [ "$(getprop persist.ct1105.vdp.overlay)" = "true" ] || [ -z "$(getprop persist.ct1105.egl_720p)" ]; then
    setprop persist.ct1105.egl_720p false 2>/dev/null || true
fi
if [ -z "$(getprop persist.sys.timezone)" ]; then
    setprop persist.sys.timezone Asia/Seoul 2>/dev/null || true
fi
setprop debug.dav1d.numthreads 4 2>/dev/null || true
setprop debug.stagefright.ccodec 4 2>/dev/null || true

# 7. Ensure KMS connector online: prefers native hisi-vdp (HDMI-A-1), supports simpledrm (Unknown-1)
found_conn=""
for c in \
    /sys/class/drm/card0-HDMI-A-1/status \
    /sys/class/drm/card1-HDMI-A-1/status \
    /sys/class/drm/card2-HDMI-A-1/status \
    /sys/class/drm/card0-Unknown-1/status \
    /sys/class/drm/card1-Unknown-1/status \
    /sys/class/drm/card2-Unknown-1/status; do
    if [ -w "$c" ]; then
        found_conn="$c"
        break
    fi
done

[ -r "$patches/m.so" ] &&
    [ -x "$patches/drm_prime_crtc" ] && [ -x "$patches/bind_ro" ] || fail "display payload missing"
[ -n "$found_conn" ] && [ -f "$gralloc" ] && [ -f "$composer" ] ||
    fail "display targets unavailable"
printf 'on\n' > "$found_conn" || fail "force connector on"

# 8. Dynamic GPU selection: Mesa3D Panfrost (Mali-T720) when renderD128 exists, else ANGLE + Pastel
gpu_mode="angle"
if [ -e /dev/dri/renderD128 ] && [ -x "$patches/overlay_ro" ] &&
   [ -f "$patches/mesa_vendor_lib/egl/libEGL_mesa.so" ]; then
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
        echo "<6>[ct1105-gpu] Activated Mesa3D 25.3 Panfrost hardware GLES + v7 minigbm on /dev/dri/renderD128" > "$kmsg"
    else
        echo "<4>[ct1105-gpu] WARN: overlay_ro failed; falling back to ANGLE + bind_ro gralloc" > "$kmsg"
    fi
fi

if [ "$gpu_mode" = "angle" ]; then
    setprop persist.graphics.egl angle 2>/dev/null || true
    chcon u:object_r:same_process_hal_file:s0 "$patches/m.so" 2>/dev/null || true
    "$patches/bind_ro" "$patches/m.so" "$gralloc" "$patches" > "$kmsg" 2>&1 || fail "read-only gralloc bind"
    echo "<6>[ct1105-gpu] Using ANGLE + v7 zero-copy VDP minigbm path (renderD128 absent or fallback)" > "$kmsg"
fi

# Keep the Android 720p fallback behind vendor dav1d on Mesa.
if [ "$swcodec_ready" -eq 1 ]; then
    swcodec_target=/apex/com.android.media.swcodec/etc/media_codecs.xml
    swcodec_base="$patches/swcodec_media_codecs_1080p.xml"
    dav1d_profile="$patches/swcodec_dav1d_720p.xml"
    dav1d_tmp=""
    if [ "$gpu_mode" = "panfrost-mesa" ] && [ "$(getprop ro.hardware.egl)" = mesa ] &&
       [ "$etc_overlaid" -eq 1 ] && [ -f "$patches/media_codecs.xml" ] &&
       egl_digest=$(sha256sum "$vendor_lib/egl/libEGL_mesa.so" 2>/dev/null) &&
       [ "${egl_digest%% *}" = "60834e6b3d29984d464246351b6341d4dab06efecbc2860f72d432240e1aec13" ] &&
       dav1d_tmp=$(mktemp "$patches/swcodec_dav1d.XXXXXXXX") &&
       sed -E 's@<MediaCodec name="c2[.]android[.]av1-dav1d[.]decoder"@& rank="7"@' "$swcodec_base" > "$dav1d_tmp" &&
       dav1d_digest=$(sha256sum "$dav1d_tmp" 2>/dev/null) &&
       [ "${dav1d_digest%% *}" = "a25ecb2f202414f3e96562cf4127ce9c07fa567da123202f124e42515180a4b2" ] &&
       chmod 0644 "$dav1d_tmp" && mv -f "$dav1d_tmp" "$dav1d_profile" &&
       "$patches/bind_ro" "$dav1d_profile" "$swcodec_target" "$patches" > "$kmsg" 2>&1; then
        echo "<6>[ct1105-media] Selected dav1d rank 7 with existing AV1 limits" > "$kmsg"
    else
        [ -z "$dav1d_tmp" ] || rm -f "$dav1d_tmp" 2>/dev/null || true
        "$patches/bind_ro" "$swcodec_base" "$swcodec_target" "$patches" > "$kmsg" 2>&1 || true
    fi
fi

# The EGL720 product carries its composer in the read-only vendor image. Older
# products still select their seeded userdata HAL when this marker is absent,
# while hwc3_v2 (non-blocking VBlank pipelining + direct G0 scanout) upgrades both.
if [ -x "$patches/hwc3_v2" ]; then
    chcon u:object_r:hal_graphics_composer_default_exec:s0 "$patches/hwc3_v2" 2>/dev/null || true
    "$patches/bind_ro" "$patches/hwc3_v2" "$composer" "$patches" > "$kmsg" 2>&1 || fail "read-only composer v2 bind"
elif [ "$(getprop ro.vendor.ct1105.system_hwc)" != 1 ]; then
    [ -x "$patches/hwc3" ] || fail "userdata composer missing"
    chcon u:object_r:hal_graphics_composer_default_exec:s0 "$patches/hwc3" 2>/dev/null || true
    "$patches/bind_ro" "$patches/hwc3" "$composer" "$patches" > "$kmsg" 2>&1 || fail "read-only composer bind"
fi
case "$found_conn" in
    *HDMI-A-1*)
        # Native hisi-vdp atomic KMS: HWC3 DrmClient sets mode & owns DRM Master directly
        rm -f /dev/.ct1105-crtc-failed 2>/dev/null || true
        : > /dev/.ct1105-crtc-ready
        chmod 0644 /dev/.ct1105-crtc-ready 2>/dev/null || true
        crtc_ready_done=1
        echo "<6>[ct1105-display] v7 native VDP KMS ready (gpu=$gpu_mode, conn=$found_conn); handing KMS master to HWC3" > "$kmsg"
        # BT2: init has passed the CRTC barrier. mediaextractor starts in class main.
        # Keep this in the foreground of the oneshot and bound the poll.
        bt2_main() {
            bt2_node=/sys/devices/platform/ct1105-bt2/pulse
            [ -w "$bt2_node" ] || return 0
            bt2_i=0
            while [ "$bt2_i" -lt 100 ]; do
                bt2_state=$(getprop init.svc.mediaextractor 2>/dev/null) || return 0
                if [ "$bt2_state" = running ]; then
                    bt2_done=$(getprop sys.boot_completed 2>/dev/null) || return 0
                    case "$bt2_done" in ""|0) ;; *) return 0 ;; esac
                    for bt2_hci in /sys/class/bluetooth/hci*; do
                        [ ! -d "$bt2_hci" ] || return 0
                    done
                    if ( printf 'main\n' > "$bt2_node" ) 2>/dev/null; then
                        echo "<6>[ct1105-bt2] main pulse completed" > "$kmsg" || :
                    else
                        echo "<4>[ct1105-bt2] pulse skipped or failed" > "$kmsg" || :
                    fi
                    return 0
                fi
                bt2_i=$((bt2_i + 1))
                sleep 0.1 || return 0
            done
            echo "<4>[ct1105-bt2] main timeout, no pulse" > "$kmsg" || :
        }
        bt2_main || :
        exit 0
        ;;
esac
echo "<6>[ct1105-display] v7 simpledrm fallback prep complete (gpu=$gpu_mode, conn=$found_conn); initializing CRTC before Android services" > "$kmsg"
exec "$patches/drm_prime_crtc" > "$kmsg" 2>&1
