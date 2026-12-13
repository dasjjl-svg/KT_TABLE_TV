#!/system/bin/sh
# Started by Android init during post-fs-data after firmware_class.path is set
# and before zygote/HAL/core classes. Prepares Wi-Fi directories + ath10k_pci
# firmware re-probe, read-only display binds across all mount namespaces, and KMS CRTC.
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
patches=/data/local/tmp
gralloc=/system/vendor/lib/libminigbm_gralloc.so
composer=/system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu
kmsg=/dev/kmsg

fail() {
    echo "<3>[ct1105-display] ERROR: $*" > "$kmsg"
    exit 1
}

# 1. Prepare /data/vendor/wifi directories for wpa_supplicant AIDL service
mkdir -p /data/vendor/wifi/wpa/sockets
chown 1010:1010 /data/vendor/wifi /data/vendor/wifi/wpa /data/vendor/wifi/wpa/sockets 2>/dev/null || true
chmod 0770 /data/vendor/wifi /data/vendor/wifi/wpa /data/vendor/wifi/wpa/sockets 2>/dev/null || true

# 2. If built-in ath10k_pci probed QCA6174A (0000:01:*) at 1s before /data was mounted,
#    re-bind it now that /sys/module/firmware_class/parameters/path points to /data/local/tmp/firmware.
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

# 3. Force simpledrm connector online (supports card0..card2 when companion Panfrost GPU is enabled)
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
"$patches/bind_ro" "$patches/m.so" "$gralloc" "$patches" > "$kmsg" 2>&1 || fail "read-only gralloc bind"
"$patches/bind_ro" "$patches/hwc3" "$composer" "$patches" > "$kmsg" 2>&1 || fail "read-only composer bind"
echo '<6>[ct1105-display] Read-only display + Wi-Fi prep complete; initializing CRTC before Android services' > "$kmsg"
exec "$patches/drm_prime_crtc" > "$kmsg" 2>&1
