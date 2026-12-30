#!/system/bin/sh
# Called by the Media3 boot hook in init's mount namespace, after package updates.
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
[ "$(id -u)" = 0 ] && [ "$(getprop ro.product.device)" = ct1105_sb_android16 ] || exit 1
dir=/data/local/ct1105-panel
[ "$(stat -c %u:%a "$dir")" = 0:755 ] || exit 1
# CPU21 runs after the steady-state tuner. Keep panel helpers independent.
cpu21="$dir/ct1105_cpu21.sh"
if [ ! -L "$dir" ] && [ -f "$cpu21" ] && [ ! -L "$cpu21" ] &&
    [ "$(stat -c %u:%g:%a "$cpu21")" = 0:0:755 ]; then
    /system/bin/sh "$cpu21" </dev/null >/dev/null 2>&1 ||
        log -t CT1105CPU21 "profile skipped rc=$?" || :
fi
home_uid="$(cmd package list packages -U --user 0 org.ct1105.homepanel.tv |
    sed -n 's/^package:org\.ct1105\.homepanel\.tv uid:\(1[0-9][0-9][0-9][0-9]\)$/\1/p')"
case "$home_uid" in
    1[0-9][0-9][0-9][0-9]) ;;
    *) exit 1 ;;
esac
# Deployed W4, W5, W5-HiPQ and W5-QBS kernels share the same ABI. Future built-in
# drivers take precedence. An optional module failure must not stop FAT,
# the clock, HDMI, HiPQ, QBS or UEI IR.
module="$dir/ntfs3.ko"
digest=a4e62ef94e0bfe222ec698d7142e547e5126be4a5eab249619c3c065ad8070bf
if ! grep -qw ntfs3 /proc/filesystems && [ -f "$module" ] && [ ! -L "$module" ] &&
    [ "$(uname -r)" = 6.12.96-4k ] && [ "$(stat -c %u:%a "$module")" = 0:600 ] &&
    [ "$(sha256sum "$module" | cut -d' ' -f1)" = "$digest" ]; then
    insmod "$module" || log -t CtUsbMusic "NTFS3 unavailable" || true
fi
# The USB lock and the abstract UNIX sockets prevent duplicate instances.
for helper in ct1105_usb_music ct1105_lcd_clock ct1105_hdmid ct1105_pqd ct1105_qbsd ct1105_ird; do
    if [ "$helper" = ct1105_hdmid ]; then
        [ -c /dev/ct1105-hdmi ] && [ -x "$dir/$helper" ] || continue
    fi
    if [ "$helper" = ct1105_pqd ]; then
        [ -c /dev/ct1105-pq ] && [ -x "$dir/$helper" ] || continue
    fi
    if [ "$helper" = ct1105_qbsd ]; then
        [ -c /dev/ct1105-qbs ] && [ -x "$dir/$helper" ] || continue
    fi
    if [ "$helper" = ct1105_ird ]; then
        [ -c /dev/ttyAMA2 ] && [ -x "$dir/$helper" ] || continue
    fi
    [ -f "$dir/$helper" ] && [ "$(stat -c %u:%a "$dir/$helper")" = 0:755 ] || continue
    setsid "$dir/$helper" "$home_uid" </dev/null >/dev/null 2>&1 &
done
