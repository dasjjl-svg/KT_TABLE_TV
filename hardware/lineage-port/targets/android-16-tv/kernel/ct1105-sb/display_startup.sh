#!/system/bin/sh
# Runs in the new Android root after the external USB /data is mounted.
# The candidate packager supplies the three hash-verified files below.
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
patches=/data/local/tmp
ready=/dev/.ct1105-crtc-ready
connector=/sys/class/drm/card0-Unknown-1/status
gralloc=/system/vendor/lib/libminigbm_gralloc.so
composer=/system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu
kmsg=/dev/kmsg
crtc_pid=

fail() {
    echo "<3>[ct1105-display] ERROR: $*" > "$kmsg"
    exit 1
}

cleanup() {
    if [ -n "$crtc_pid" ]; then kill "$crtc_pid" 2>/dev/null || :; fi
    rm -f "$ready" "${ready}.out"
}
trap cleanup EXIT HUP INT TERM

[ -r "$patches/m.so" ] && [ -x "$patches/hwc3" ] &&
    [ -x "$patches/drm_prime_crtc" ] || fail "display payload missing"
if [ "${CT1105_BIND_IPC:-}" != 1 ]; then
    [ -x "$patches/bind_ro" ] || fail "native bind helper missing"
fi
[ -w "$connector" ] && [ -f "$gralloc" ] && [ -f "$composer" ] ||
    fail "display targets unavailable"

# /data and DRM can be ready long before post-fs-data/APEX/classpath setup.
# Let Android init start zygote first. An empty or initially stopped service
# property does not prove that its normal startup prerequisites have run.
count=0
while :; do
    case "$(getprop init.svc.zygote)" in
        running|restarting) break ;;
    esac
    count=$((count + 1))
    [ "$count" -lt 12000 ] || fail "Android init has not started zygote after 20 minutes"
    sleep 0.1
done
echo '<6>[ct1105-display] Android init has started zygote; preparing display restart' > "$kmsg"

# Stop consumers before taking DRM master or replacing their mapped libraries.
services='zygote surfaceflinger vendor.hwcomposer-3 vendor.graphics.allocator'
for service in $services; do stop "$service" || fail "stop $service"; done
for service in $services; do
    count=0
    while [ "$(getprop "init.svc.$service")" != stopped ]; do
        count=$((count + 1))
        [ "$count" -lt 100 ] || fail "$service did not stop"
        sleep 0.1
    done
done

printf 'on\n' > "$connector" || fail "force connector on"
if [ "${CT1105_BIND_IPC:-}" = 1 ]; then
    printf 'B' >&8 || fail "request kernel bind"
    IFS= read -r bind_rc <&9 || fail "read kernel bind status"
    [ "$bind_rc" = 0 ] || fail "bind gralloc/composer readonly"
else
    "$patches/bind_ro" "$patches/m.so" "$gralloc" > "$kmsg" 2>&1 || fail "read-only gralloc bind"
    "$patches/bind_ro" "$patches/hwc3" "$composer" > "$kmsg" 2>&1 || fail "read-only composer bind"
fi

crtc_out="${ready}.out"
rm -f "$ready" "$crtc_out"
"$patches/drm_prime_crtc" > "$crtc_out" 2>&1 &
crtc_pid=$!
count=0
while :; do
    if [ -f "$ready" ] && [ "$(cat "$ready" 2>/dev/null)" = ready ]; then
        break
    fi
    case "$(cat "$crtc_out" 2>/dev/null)" in
        *setcrtc=0*drop=0*) break ;;
    esac
    kill -0 "$crtc_pid" 2>/dev/null || fail "CRTC initializer exited"
    count=$((count + 1))
    [ "$count" -lt 100 ] || fail "CRTC readiness timed out"
    sleep 0.1
done
cat "$crtc_out" > "$kmsg" 2>/dev/null || :
rm -f "$crtc_out"
# The marker is created only after SETCRTC and DROP_MASTER both succeed.
# The initializer remains alive to retain its framebuffer, without DRM master.
for service in vendor.graphics.allocator vendor.hwcomposer-3 surfaceflinger zygote; do
    start "$service" || fail "start $service"
done
kill -0 "$crtc_pid" 2>/dev/null || fail "CRTC initializer died during startup"
echo '<6>[ct1105-display] Bind mounts and CRTC ready; Android services started' > "$kmsg"
trap - EXIT HUP INT TERM
