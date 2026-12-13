#!/system/bin/sh
# Started by Android init after its normal post-fs-data/APEX work and before
# zygote/HAL/core classes. exec keeps the CRTC framebuffer in this service.
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
patches=/data/local/tmp
connector=/sys/class/drm/card0-Unknown-1/status
gralloc=/system/vendor/lib/libminigbm_gralloc.so
composer=/system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu
kmsg=/dev/kmsg

fail() {
    echo "<3>[ct1105-display] ERROR: $*" > "$kmsg"
    exit 1
}

[ -r "$patches/m.so" ] && [ -x "$patches/hwc3" ] &&
    [ -x "$patches/drm_prime_crtc" ] && [ -x "$patches/bind_ro" ] || fail "display payload missing"
[ -w "$connector" ] && [ -f "$gralloc" ] && [ -f "$composer" ] ||
    fail "display targets unavailable"
printf 'on\n' > "$connector" || fail "force connector on"
"$patches/bind_ro" "$patches/m.so" "$gralloc" > "$kmsg" 2>&1 || fail "read-only gralloc bind"
"$patches/bind_ro" "$patches/hwc3" "$composer" > "$kmsg" 2>&1 || fail "read-only composer bind"
echo '<6>[ct1105-display] Read-only display binds complete; initializing CRTC before Android services' > "$kmsg"
exec "$patches/drm_prime_crtc" > "$kmsg" 2>&1
