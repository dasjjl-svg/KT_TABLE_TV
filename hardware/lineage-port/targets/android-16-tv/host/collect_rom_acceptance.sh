#!/system/bin/sh
set -u
nonce=${1-}
case "$nonce" in ''|*[!a-zA-Z0-9_-]*) exit 2 ;; esac
printf 'CT1105_BEGIN %s\n' "$nonce"
field() { printf 'CT1105_FIELD %s %s\n' "$1" "$2"; }
field sdk "$(getprop ro.build.version.sdk)"
field release "$(getprop ro.build.version.release)"
field abi "$(getprop ro.product.cpu.abilist)"
field hardware "$(getprop ro.hardware)"
field boot_completed "$(getprop sys.boot_completed)"
field bootanim "$(getprop init.svc.bootanim)"
field kernel "$(uname -r)"
field kernel_arch "$(uname -m)"
field selinux "$(getenforce 2>/dev/null)"
field simulated_audio_input "$(getprop ro.boot.audio.tinyalsa.simulate_input)"
field uptime "$(cut -d ' ' -f 1 /proc/uptime)"
section() { printf 'CT1105_SECTION %s\n' "$1"; }
section mounts
cat /proc/mounts
section block_devices
for path in /sys/class/block/mmcblk* /sys/class/block/mtd* /sys/class/mtd/mtd*; do
    [ ! -e "$path" ] || basename "$path"
done
section loop_backing
for n in 12 13 14; do
    printf 'loop%s ' "$n"
    cat "/sys/block/loop$n/loop/backing_file" 2>/dev/null || true
done
section network_interfaces
for path in /sys/class/net/*; do
    [ ! -e "$path" ] || basename "$path"
done
section bluetooth_devices
for path in /sys/class/bluetooth/hci*; do
    [ ! -e "$path" ] || basename "$path"
done
section audio_cards
cat /proc/asound/cards 2>/dev/null || true
section input_devices
cat /proc/bus/input/devices 2>/dev/null || true
section graphics
dumpsys SurfaceFlinger 2>/dev/null | grep -E 'GLES:|DisplayDevice|activeMode|1920.*1080|SwiftShader|Mali|Panfrost' || true
section vendor_services
getprop | grep -E 'init.svc.*(audio|composer|allocator|wifi|bluetooth|surfaceflinger)' || true
section drm_plugins
ls /vendor/lib/mediadrm /vendor/lib64/mediadrm 2>/dev/null || true
section apps
for pkg in org.ct1105.homepanel.tv org.ct1105.homebrowser.tv com.netflix.ninja com.netflix.mediaclient net.laftel.tvapp.gts net.laftel.laftel com.coupang.mobile.play com.google.android.youtube.tv com.google.android.youtube com.google.android.youtube.tvmusic com.google.android.apps.youtube.music; do
    pm path "$pkg" 2>/dev/null | grep -q '^package:' && printf '%s\n' "$pkg"
done
printf 'CT1105_END %s\n' "$nonce"
