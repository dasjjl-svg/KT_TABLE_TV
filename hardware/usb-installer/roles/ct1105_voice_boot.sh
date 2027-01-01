#!/system/bin/sh
# Post-boot media apps, QWERTY IME, OS diet, Widevine L3 DRM & app launch turbo for CT1105-SB.
# Started by Android init on property:sys.boot_completed=1 (seclabel u:r:su:s0):
#   1. Configure the installed system apps and optional user media packages.
#   2. Removes deprecated VoiceServiceTV / Ct1105SystemUiVoiceOverlay packages and Whisper daemon
#   3. Activates org.ct1105.input.tv/.RemoteHangulService (Korean two-set and English QWERTY) & landscape rotation fix
#   4. Applies package configuration and steady-state kernel/CPU/GPU/thread tuning via native ct1105_bootd
#   5. Execs 32-bit Google Widevine L3 AIDL DRM service in-place when staged (0 resident shell processes)
# The kernel owns the speaker bus and mute sequencing. Only request the lower gain via ALSA.
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
# Retain optional media, owner inputs and existing per-device provisioning stamps.
provision=/data/local/tmp
smarttube_apk="$provision/media_apps/SmartTube.apk"
metrolist_apk="$provision/media_apps/Metrolist.apk"
metrolist_tv_apk="$provision/media_apps/MetrolistTV.apk"
laftel_dir="$provision/media_apps/laftel_tv"
chzzk_dir="$provision/media_apps/chzzk_tv"
soop_dir="$provision/media_apps/soop_tv"
wv_bin=/vendor/bin/hw/android.hardware.drm-service.widevine
wv_lib=/vendor/lib/ct1105-widevine
smarttube_stamp="$provision/.smarttube_v1"
metrolist_stamp="$provision/.metrolist_v1"
metrolist_tv_stamp="$provision/.metrolist_tv_v1"
laftel_stamp="$provision/.laftel_tv_v1"
chzzk_stamp="$provision/.chzzk_tv_v1"
soop_stamp="$provision/.soop_tv_v1"
voice_removed_stamp="$provision/.voice_removed_v1"
perf_stamp="$provision/.perf_tuned_v3"
ui_stamp="$provision/.ui_defaults_v2"
remote_stamp=/data/system/ct1105-remote-defaults-v1
kmsg=/dev/kmsg

log_info() {
    echo "<6>[ct1105-boot] $*" > "$kmsg" 2>/dev/null || true
}

log_warn() {
    echo "<4>[ct1105-boot] WARN: $*" > "$kmsg" 2>/dev/null || true
}

set_remote_pref() {
    expected="$1"
    shift
    current="$(settings get "$@")" || return 1
    [ "$current" = "$expected" ] && return 0
    settings put "$@" "$expected" >/dev/null && [ "$(settings get "$@")" = "$expected" ]
}

check_wake_policy() {
    # PhoneWindowManager uses the android system context for this shared resource.
    resource=lineageos.platform:integer/config_deviceHardwareWakeKeys
    raw="$(cmd overlay lookup --user 0 android "$resource")" || return 1
    case "$raw" in
        0x*|0X*) digits="${raw#??}"; case "$digits" in ''|*[!0-9a-fA-F]*) return 1;; esac ;;
        ''|*[!0-9]*) return 1 ;;
    esac
    mask="$(printf '%d' "$raw")" || return 1
    [ "$((mask & 79))" = 79 ] && return 0
    log_warn "Android wake policy mask is $mask; physical product requires HOME/BACK/MENU/ASSIST/VOLUME bits (79)"
    return 1
}

set_remote_defaults() {
    set_remote_pref 3 global power_button_short_press || return 1
    for key in home back menu assist volume; do
        set_remote_pref 1 --lineage --user 0 system "${key}_wake_screen" || return 1
    done
    mkdir -p "${remote_stamp%/*}" 2>/dev/null || true
    (umask 077 && : > "$remote_stamp")
}

configure_remote_defaults() {
    [ -f "$remote_stamp" ] || set_remote_defaults || return 1
    check_wake_policy
}

mark_setup_complete() {
    set_remote_pref 1 global device_provisioned || return 1
    set_remote_pref 1 --user 0 secure user_setup_complete || return 1
    set_remote_pref 1 --user 0 secure tv_user_setup_complete
}

bluetooth_controller_present() {
    for bt_node in /sys/class/bluetooth/hci[0-9]*; do
        case "${bt_node##*/hci}" in *[!0-9]*) continue ;; esac
        [ -d "$bt_node" ] && return 0
    done
    return 1
}

bluetooth_profile_defaults() {
    # The Bluetooth APEX reads these when the adapter process starts. Respect
    # explicit product choices, including a build set up to receive phone audio.
    bt_profiles="gatt hid.host bas.client"
    case "$(getprop bluetooth.profile.a2dp.sink.enabled)" in
        true|1) bt_profiles="$bt_profiles avrcp.controller" ;;
        *) bt_profiles="$bt_profiles a2dp.source avrcp.target" ;;
    esac
    for bt_profile in $bt_profiles; do
        bt_prop="bluetooth.profile.$bt_profile.enabled"
        [ -z "$(getprop "$bt_prop")" ] || continue
        setprop "$bt_prop" true || log_warn "Could not set $bt_prop"
    done
}

bluetooth_gate() {
    if bluetooth_controller_present; then
        bluetooth_profile_defaults
        pm set-user-restriction --user 0 no_bluetooth 0 >/dev/null 2>&1 || true
        settings put global bluetooth_on 1 >/dev/null 2>&1 || true
        bt_try=1
        until cmd bluetooth_manager enable >/dev/null 2>&1; do
            if [ "$bt_try" -ge 5 ]; then
                log_warn "Bluetooth enable refused; retrying at next service start"
                return 1
            fi
            bt_try=$((bt_try + 1))
            sleep 1
        done
    else
        settings put global bluetooth_on 0 >/dev/null 2>&1 || true
        cmd bluetooth_manager disable >/dev/null 2>&1 || true
        cmd bluetooth_manager wait-for-state:STATE_OFF >/dev/null 2>&1 || true
        pm set-user-restriction --user 0 no_bluetooth 1 >/dev/null 2>&1 || true
    fi
}

case "${1:-}" in
    --enable-bluetooth)
        # A late USB enumeration must not require running unrelated boot tasks.
        if ! bluetooth_controller_present; then
            echo "No HCI controller registered" >&2
            exit 2
        fi
        bluetooth_gate || exit 1
        cmd bluetooth_manager wait-for-state:STATE_ON || exit 1
        exit 0 ;;
    --configure-remote) configure_remote_defaults; exit $? ;;
    -r)
        if [ -f "$remote_stamp" ]; then configure_remote_defaults; fi
        exit 0 ;;
esac

configure_metrolist_updates() {
    ml_data="${CT1105_METROLIST_DATA_DIR:-/data/data/com.metrolist.music}"
    [ -d "$ml_data" ] || return 0
    if pidof com.metrolist.music >/dev/null 2>&1; then return 0; fi
    ml_ds="$ml_data/files/datastore"
    ml_pb="$ml_ds/settings.preferences_pb"
    # Jetpack DataStore PreferencesProto$PreferenceMap entries:
    #   checkForUpdates    = false (0a 15 0a 0f "checkForUpdates"    12 02 08 00)
    #   autoInstallUpdates = false (0a 18 0a 12 "autoInstallUpdates" 12 02 08 00)
    cfu_false_hex="0a150a0f636865636b466f725570646174657312020800"
    cfu_true_hex="0a150a0f636865636b466f725570646174657312020801"
    aiu_false_hex="0a180a126175746f496e7374616c6c5570646174657312020800"
    aiu_true_hex="0a180a126175746f496e7374616c6c5570646174657312020801"
    # Only seed stopMusicOnTaskClear. Either stored boolean is a user choice.
    stop_on_clear_key_hex="0a1473746f704d757369634f6e5461736b436c656172"
    need_stop_on_clear=1
    need_cfu=1
    need_aiu=1
    if [ -f "$ml_pb" ]; then
        pb_hex="$(od -An -v -tx1 "$ml_pb" 2>/dev/null)" || return 0
        pb_hex="$(printf '%s' "$pb_hex" | tr -d '[:space:]')" || return 0
        case "$pb_hex" in
            *"$stop_on_clear_key_hex"*) need_stop_on_clear=0 ;;
        esac
        case "$pb_hex" in
            *"$cfu_false_hex"*)
                after_false="${pb_hex##*"$cfu_false_hex"}"
                case "$after_false" in
                    *"$cfu_true_hex"*) need_cfu=1 ;;
                    *) need_cfu=0 ;;
                esac ;;
        esac
        case "$pb_hex" in
            *"$aiu_false_hex"*)
                after_false="${pb_hex##*"$aiu_false_hex"}"
                case "$after_false" in
                    *"$aiu_true_hex"*) need_aiu=1 ;;
                    *) need_aiu=0 ;;
                esac ;;
        esac
        if [ "$need_cfu" = 0 ] && [ "$need_aiu" = 0 ] && [ "$need_stop_on_clear" = 0 ]; then
            return 0
        fi
    fi
    ml_owner=""
    if [ -f "$ml_pb" ]; then
        ml_owner="$(stat -c %u:%g "$ml_pb" 2>/dev/null || true)"
    else
        ml_owner="$(stat -c %u:%g "$ml_data" 2>/dev/null || true)"
    fi
    case "$ml_owner" in
        [0-9]*:[0-9]*) ;;
        *) ml_owner="" ;;
    esac
    mkdir -p "$ml_ds" 2>/dev/null || return 0
    if [ -n "$ml_owner" ]; then
        chown "$ml_owner" "$ml_data/files" "$ml_ds" 2>/dev/null || true
    fi
    chmod 0700 "$ml_data/files" "$ml_ds" 2>/dev/null || true
    ml_tmp="$ml_pb.ct1105.$$"
    if [ -f "$ml_pb" ]; then
        cp -p "$ml_pb" "$ml_tmp" 2>/dev/null || cp "$ml_pb" "$ml_tmp" 2>/dev/null || return 0
    else
        : > "$ml_tmp" 2>/dev/null || return 0
    fi
    if [ "$need_cfu" = 1 ]; then
        printf '\012\025\012\017checkForUpdates\022\002\010\000' >> "$ml_tmp" || { rm -f "$ml_tmp"; return 0; }
        printf '\012\031\012\023updateNotifications\022\002\010\000' >> "$ml_tmp" || { rm -f "$ml_tmp"; return 0; }
        printf '\012\031\012\023updatePromptVersion\022\002\052\000' >> "$ml_tmp" || { rm -f "$ml_tmp"; return 0; }
        printf '\012\037\012\031cachedAvailableUpdateJson\022\002\052\000' >> "$ml_tmp" || { rm -f "$ml_tmp"; return 0; }
    fi
    if [ "$need_aiu" = 1 ]; then
        printf '\012\030\012\022autoInstallUpdates\022\002\010\000' >> "$ml_tmp" || { rm -f "$ml_tmp"; return 0; }
    fi
    if [ "$need_stop_on_clear" = 1 ]; then
        printf '\012\032\012\024stopMusicOnTaskClear\022\002\010\000' >> "$ml_tmp" || { rm -f "$ml_tmp"; return 0; }
    fi
    if [ -n "$ml_owner" ]; then
        chown "$ml_owner" "$ml_tmp" 2>/dev/null || true
    fi
    chmod 0600 "$ml_tmp" 2>/dev/null || true
    # The launcher may have started playback while we were staging the preferences.
    if pidof com.metrolist.music >/dev/null 2>&1; then
        rm -f "$ml_tmp"
        return 0
    fi
    mv -f "$ml_tmp" "$ml_pb" 2>/dev/null || { rm -f "$ml_tmp" 2>/dev/null || true; return 0; }
    restorecon -R "$ml_data/files" 2>/dev/null || true
}

# Only mutable remote-control presets belong on data.
run_widevine_or_sleep() {
    if [ ! -e /data/local/ct1105-panel ]; then
        mkdir -m 0755 /data/local/ct1105-panel 2>/dev/null || true
    fi
    /system/bin/sh /vendor/bin/ct1105-panel/start.sh </dev/null >/dev/null 2>&1 || true
    if [ -x "$wv_bin" ] && ! pidof android.hardware.drm-service.widevine >/dev/null 2>&1; then
        mkdir -p /data/vendor/mediadrm 2>/dev/null || true
        chown 1013:1019 /data/vendor/mediadrm 2>/dev/null || true
        chmod 0770 /data/vendor/mediadrm 2>/dev/null || true
        export LD_LIBRARY_PATH="$wv_lib:/system/lib"
        exec "$wv_bin" </dev/null >/dev/null 2>&1
    fi
    setprop ctl.stop ct1105-voice 2>/dev/null || true
    exit 0
}

# Fast-restart path if init restarts ct1105-voice mid-session on Android (/dev/socket present).
if [ -d /dev/socket ] && [ -f /dev/.ct1105_voice_boot_done ]; then
    run_widevine_or_sleep
fi

# First action of the service run: the remote's HOME key must not wait for the APK phase below.
mark_setup_complete || log_warn "Setup-complete flags not applied; HOME/ASSIST keys stay ignored until the next service start"

rear_led_ready() {
    rear_ready=$(getprop sys.boot_completed 2>/dev/null) || return 0
    [ "$rear_ready" = 1 ] || return 0
    rear_red=/sys/class/leds/ct1105:red:status/brightness
    rear_green=/sys/class/leds/ct1105:green:status/brightness
    [ -w "$rear_red" ] && [ -w "$rear_green" ] || return 1
    printf '0\n' 2>/dev/null > "$rear_red" || return 1
    [ "$(cat "$rear_red" 2>/dev/null)" = 0 ] || return 1
    printf '1\n' 2>/dev/null > "$rear_green" || :
    rear_level=$(cat "$rear_green" 2>/dev/null) || return 1
    case "$rear_level" in
        1|255) return 0 ;;
        0) printf '1\n' 2>/dev/null > "$rear_red" || : ;;
    esac
    return 1
}
rear_led_ready || log_warn "Rear status LED unavailable"

# Restore is already in the audio driver. Bring up the HomePanel command
# socket before app provisioning. The existing late start remains a fallback.
(
    dir=/vendor/bin/ct1105-panel
    service="$dir/ct1105_qbsd"
    [ -c /dev/ct1105-qbs ] || exit 0
    [ ! -L "$dir" ] && [ "$(stat -c %u:%a "$dir")" = 0:755 ] || exit 0
    [ -f "$service" ] && [ ! -L "$service" ] &&
        [ "$(stat -c %u:%a "$service")" = 0:755 ] || exit 0
    if pidof ct1105_qbsd >/dev/null 2>&1; then exit 0; fi
    uid=$(cmd package list packages -U --user 0 org.ct1105.homepanel.tv |
        sed -n 's/^package:org\.ct1105\.homepanel\.tv uid:\(1[0-9][0-9][0-9][0-9]\)$/\1/p')
    case "$uid" in 1[0-9][0-9][0-9][0-9]) ;; *) exit 0 ;; esac
    state=$(cat /sys/bus/platform/devices/snd_ct1105_aiao/qbs 2>/dev/null) || state=unknown
    log_info "QBS before control: $state"
    exec setsid "$service" "$uid"
) </dev/null >/dev/null 2>&1 &

if [ -w /sys/power/wake_lock ]; then
    printf 'ct1105_ir_wake\n' > /sys/power/wake_lock 2>/dev/null || true
fi

# Performance CPU governor (1.596 GHz) & 256 KiB USB read-ahead for fast app installs without USB 2.0 amplification
for gov in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor /sys/devices/system/cpu/cpufreq/policy*/scaling_governor; do
    [ -w "$gov" ] && printf 'performance\n' > "$gov" 2>/dev/null || true
done
for ra in /sys/block/sda/queue/read_ahead_kb /sys/block/sdb/queue/read_ahead_kb; do
    [ -w "$ra" ] && printf '256\n' > "$ra" 2>/dev/null || true
done

if [ "$(getprop persist.ct1105.uart_debug 2>/dev/null)" != 1 ] && [ -w /proc/sys/kernel/printk ]; then
    printf '3 4 1 7\n' > /proc/sys/kernel/printk 2>/dev/null || true
fi

tries=0
while [ "$tries" -lt 15 ]; do
    if cmd package list packages org.ct1105.homepanel.tv >/dev/null 2>&1; then
        break
    fi
    sleep 1
    tries=$((tries + 1))
done

if ! bluetooth_controller_present; then
    bluetooth_gate || true
fi

installed_any=0

install_if_changed() {
    pkg_name="$1"
    apk_path="$2"
    stamp_path="$3"
    [ -r "$apk_path" ] || return 0
    if apk_sig="$(stat -c '%s-%Y' "$apk_path" 2>/dev/null)" && [ -n "$apk_sig" ]; then
        sig="$apk_sig"
    else
        if ! apk_sum="$(cksum < "$apk_path")"; then
            log_warn "Cannot stat/checksum $pkg_name; retrying at next service start"
            return 0
        fi
        set -- $apk_sum
        [ "$#" -eq 2 ] || return 0
        sig="$1-$2"
    fi
    cur="$(cat "$stamp_path" 2>/dev/null || true)"
    if [ -n "$sig" ] && [ "$cur" = "$sig" ] && pm path "$pkg_name" >/dev/null 2>&1; then
        return 0
    fi
    log_info "Updating $pkg_name ($sig)"
    install_opts=""
    if [ -d /dev/socket ] && { [ "$pkg_name" = "com.metrolist.music" ] || [ "$pkg_name" = "com.metrolist.music.ct1105" ]; }; then
        install_opts="--abi armeabi-v7a"
    fi
    if ! pm install -r -g $install_opts "$apk_path" >/dev/null 2>&1; then
        log_warn "Install failed for $pkg_name; retrying at next service start"
        return 0
    fi
    if [ -d /dev/socket ]; then
        cmd package compile -m speed "$pkg_name" >/dev/null 2>&1 || true
    fi
    installed_any=1
    if temp_stamp="$(mktemp "$stamp_path.XXXXXX")"; then
        if printf '%s\n' "$sig" > "$temp_stamp" && chmod 0644 "$temp_stamp" &&
           mv -f "$temp_stamp" "$stamp_path"; then
            return 0
        fi
        rm -f "$temp_stamp" || true
    fi
    log_warn "Cannot record install of $pkg_name; retrying at next service start"
}

install_splits_if_changed() {
    pkg_name="$1"
    split_dir="$2"
    stamp_path="$3"
    [ -r "$split_dir/base.apk" ] || return 0
    if apk_sig="$(stat -c '%s-%Y' "$split_dir/base.apk" 2>/dev/null)" && [ -n "$apk_sig" ]; then
        sig="$apk_sig"
    else
        if ! apk_sum="$(cksum < "$split_dir/base.apk")"; then
            return 0
        fi
        set -- $apk_sum
        [ "$#" -eq 2 ] || return 0
        sig="$1-$2"
    fi
    cur="$(cat "$stamp_path" 2>/dev/null || true)"
    if [ -n "$sig" ] && [ "$cur" = "$sig" ] && pm path "$pkg_name" >/dev/null 2>&1; then
        return 0
    fi
    log_info "Installing split package $pkg_name ($sig)"
    create_out="$(pm install-create -r -g 2>/dev/null || true)"
    sid="$(printf '%s\n' "$create_out" | sed -n 's/.*\[\([0-9][0-9]*\)\].*/\1/p' | head -n 1)"
    [ -n "$sid" ] || return 0
    write_ok=1
    idx=0
    for split_apk in "$split_dir"/*.apk; do
        [ -r "$split_apk" ] || continue
        sz="$(stat -c %s "$split_apk" 2>/dev/null || wc -c < "$split_apk" | tr -d '[:space:]')"
        if ! pm install-write -S "$sz" "$sid" "split_${idx}.apk" - < "$split_apk" >/dev/null 2>&1; then
            write_ok=0
            break
        fi
        idx=$((idx + 1))
    done
    if [ "$write_ok" -ne 1 ] || ! pm install-commit "$sid" >/dev/null 2>&1; then
        pm install-abandon "$sid" >/dev/null 2>&1 || true
        log_warn "Split install failed for $pkg_name; retrying at next service start"
        return 0
    fi
    if [ -d /dev/socket ]; then
        cmd package compile -m speed "$pkg_name" >/dev/null 2>&1 || true
    fi
    installed_any=1
    if temp_stamp="$(mktemp "$stamp_path.XXXXXX")"; then
        if printf '%s\n' "$sig" > "$temp_stamp" && chmod 0644 "$temp_stamp" &&
           mv -f "$temp_stamp" "$stamp_path"; then
            return 0
        fi
        rm -f "$temp_stamp" || true
    fi
}

# UI9 uses the signed system versions. Also replace older user 0 overrides.
hp_apk=/product/app/HomePanelTV/HomePanelTV.apk
hb_apk=/product/app/HomeBrowserTV/HomeBrowserTV.apk
ime_apk=/product/app/RemoteHangulIME/RemoteHangulIME.apk
rk_apk=/system_ext/app/RemoteKeysTV/RemoteKeysTV.apk
# Embedded in voice_boot.sh after Package Manager becomes available.
# Treat a user-installed override as the active app, even when the base APK
# is current. Use ordinary signed updates. Never clear data or force a downgrade.
apply_usb_app() (
    pkg=$1
    file=$2
    case "$pkg" in
        org.ct1105.homepanel.tv|org.ct1105.remotekeys.tv|org.ct1105.tvsettings.diet|com.android.tv.settings)
            stamp=/data/system/ct1105-usb-117-$pkg ;;
        org.ct1105.homebrowser.tv|org.ct1105.input.tv|org.ct1105.voice.tv)
            stamp=/data/system/ct1105-usb-116-$pkg ;;
        *) stamp=/data/system/ct1105-usb-111-$pkg ;;
    esac
    [ -f "$file" ] || exit 1
    [ ! -f "$stamp" ] || exit 0
    path=$(pm path --user 0 "$pkg" 2>/dev/null | sed -n '1s/^package://p')
    if [ -z "$path" ] || ! cmp -s "$path" "$file"; then
        bytes=$(stat -c %s "$file") || exit 1
        pm install --user 0 -r -S "$bytes" < "$file" >/dev/null 2>&1 || exit 1
        path=$(pm path --user 0 "$pkg" 2>/dev/null | sed -n '1s/^package://p')
        [ -n "$path" ] && cmp -s "$path" "$file" || exit 1
    fi
    if [ "$pkg" = org.ct1105.av1player ]; then
        cmd package compile -m speed "$pkg" >/dev/null 2>&1 || true
    fi
    (umask 077 && : > "$stamp")
)
apply_usb_apps() {
    usb_dir=/system/etc/ct1105
    [ -d "$usb_dir" ] || return 0
    apply_usb_app org.ct1105.homepanel.tv "$hp_apk" || log_warn "Home update pending"
    apply_usb_app org.ct1105.homebrowser.tv "$hb_apk" || log_warn "Browser update pending"
    apply_usb_app org.ct1105.input.tv "$ime_apk" || log_warn "Keyboard update pending"
    apply_usb_app org.ct1105.remotekeys.tv "$rk_apk" || log_warn "Remote update pending"
    apply_usb_app org.ct1105.systemui.miccorner "$usb_dir/Ct1105MicCorner.apk" &&
        cmd overlay enable --user 0 org.ct1105.systemui.miccorner >/dev/null 2>&1 ||
        log_warn "Privacy indicator update pending"
    # Only upgrade a provisioned voice client. Do not enable recording or change consent.
    if pm path --user 0 org.ct1105.voice.tv 2>/dev/null | grep -q '^package:'; then
        apply_usb_app org.ct1105.voice.tv "$usb_dir/VoiceServiceTV.apk" ||
            log_warn "Voice client update pending"
    fi
    if apply_usb_app com.android.tv.settings /system/system_ext/priv-app/TvSettingsTwoPanel/TvSettingsTwoPanel.apk &&
       apply_usb_app org.ct1105.tvsettings.diet "$usb_dir/Ct1105TvSettingsDietRuntime.apk"; then
        cmd overlay enable --user 0 org.ct1105.tvsettings.diet >/dev/null 2>&1 &&
            cmd overlay set-priority --user 0 org.ct1105.tvsettings.diet highest >/dev/null 2>&1 ||
            log_warn "Settings overlay activation pending"
    else
        log_warn "Settings update pending"
    fi
    apply_usb_app org.ct1105.wifi.retry "$usb_dir/WifiRetry.apk" &&
        cmd overlay enable --user 0 org.ct1105.wifi.retry >/dev/null 2>&1 ||
        log_warn "Wi-Fi overlay activation pending"
    if [ ! -f /data/system/ct1105-window-defaults-110 ]; then
        settings put global enable_freeform_support 1 &&
            settings put global force_resizable_activities 1 &&
            (umask 077 && : > /data/system/ct1105-window-defaults-110) ||
            log_warn "Window defaults pending"
    fi
    apply_usb_app org.ct1105.av1player "$usb_dir/CT1105Player.apk" || log_warn "Player update pending"
}
apply_usb_apps

# Only clean installations have this directory. Never replace an installed copy
# or restore an app that the owner removed after provisioning.
provision_netflix() (
    dir="$provision/media_apps/netflix"
    done_file=/data/system/ct1105-usb-117-netflix
    [ -d "$dir" ] && [ ! -e "$done_file" ] || exit 0
    if pm path --user 0 com.netflix.mediaclient 2>/dev/null | grep -q '^package:'; then
        (umask 077 && : > "$done_file")
        exit $?
    fi
    [ ! -L "$dir" ] && cd "$dir" || exit 1
    set -- base.apk config.armeabi_v7a.apk config.en.apk config.ko.apk config.xhdpi.apk
    for file do
        [ -f "$file" ] && [ ! -L "$file" ] || exit 1
    done
    sha256sum -c - >/dev/null <<'CHECKS' || exit 1
9aa81ec19eecce8a35f776e8a8b006d85d5101186acda1c70e689f6d23edf34f  base.apk
1217e4ad661fe1e522cfc6eacb01baf9e45e3b590c16e518715328613eaf0579  config.armeabi_v7a.apk
bd0f30cb209973e03e9cf98e816bc04622a7f23b3e4abe8bfdedcb00d1707d7e  config.en.apk
4cc7e8891aaf280946b3c95d3181982b251f05a55d04dea0d471aef4381a515a  config.ko.apk
aec95fb33f246a0ce31e486e75502dd3038f04182d5f0f34ce926fb1f1bc1962  config.xhdpi.apk
CHECKS
    result="$(pm install-create --user 0 2>/dev/null)" || exit 1
    session="$(printf '%s\n' "$result" | sed -n 's/^Success:.*\[\([0-9][0-9]*\)\]$/\1/p')"
    case "$session" in ''|*[!0-9]*) exit 1 ;; esac
    for file do
        if ! bytes="$(stat -c %s "$file")" ||
           ! pm install-write -S "$bytes" "$session" "$file" - < "$file" >/dev/null 2>&1; then
            pm install-abandon "$session" >/dev/null 2>&1 || true
            exit 1
        fi
    done
    if ! pm install-commit "$session" >/dev/null 2>&1; then
        pm install-abandon "$session" >/dev/null 2>&1 || true
        exit 1
    fi
    (umask 077 && : > "$done_file")
)
provision_netflix || log_warn "Mobile video app pending"

# Install curated TV media apps: SmartTube (YouTube), Laftel TV, CHZZK TV, SOOP TV, and Metrolist / Metrolist TV (YouTube Music)
install_if_changed "org.smarttube.stable" "$smarttube_apk" "$smarttube_stamp"
install_splits_if_changed "net.laftel.tvapp.gts" "$laftel_dir" "$laftel_stamp"
install_splits_if_changed "com.navercorp.game.android.community" "$chzzk_dir" "$chzzk_stamp"
install_splits_if_changed "kr.co.afreecatv.atv" "$soop_dir" "$soop_stamp"
install_if_changed "com.metrolist.music" "$metrolist_apk" "$metrolist_stamp"
install_if_changed "com.metrolist.music.ct1105" "$metrolist_tv_apk" "$metrolist_tv_stamp"
# Isolate optional preference writes, including fatal ':' redirection errors.
(configure_metrolist_updates) || log_warn "Could not stage Metrolist preferences"

# Remove deprecated voice recognition packages, overlays, & large unused model files on upgrade
if [ "$(cat "$voice_removed_stamp" 2>/dev/null || true)" != v2 ]; then
    cmd overlay disable --user 0 org.ct1105.systemui.voicechip >/dev/null 2>&1 || true
    pm disable-user --user 0 org.ct1105.systemui.voicechip >/dev/null 2>&1 || true
    pm uninstall --user 0 org.ct1105.systemui.voicechip >/dev/null 2>&1 || true
    pm uninstall org.ct1105.systemui.voicechip >/dev/null 2>&1 || true
    # A new per-request worker lives outside the retired /data/local/tmp stack.
    # Do not uninstall its APK or clear another user's recognizer on first upgrade.
    if [ ! -f /system/etc/ct1105/VoiceServiceTV.apk ] &&
       { [ ! -x /data/local/ct1105-voice/voice-engine ] || [ ! -s /data/local/ct1105-voice/ggml-base-q5_1.bin ]; }; then
        case "$(settings get secure voice_recognition_service 2>/dev/null)" in
            org.ct1105.voice.tv/*) settings delete secure voice_recognition_service >/dev/null 2>&1 || true ;;
        esac
        am force-stop org.ct1105.voice.tv >/dev/null 2>&1 || true
        pm disable-user --user 0 org.ct1105.voice.tv >/dev/null 2>&1 || true
        pm uninstall --user 0 org.ct1105.voice.tv >/dev/null 2>&1 || true
        pm uninstall org.ct1105.voice.tv >/dev/null 2>&1 || true
    fi
    cmd role remove-role-holder --user 0 android.app.role.ASSISTANT org.ct1105.homepanel.tv >/dev/null 2>&1 || true
    printf 'v2\n' > "$voice_removed_stamp" 2>/dev/null || true
    chmod 0644 "$voice_removed_stamp" 2>/dev/null || true
fi

[ -f "$remote_stamp" ] || configure_remote_defaults || log_warn "Remote defaults incomplete; retrying at next service start"

if [ ! -f "$ui_stamp" ]; then
    cmd role add-role-holder --user 0 android.app.role.HOME org.ct1105.homepanel.tv >/dev/null 2>&1 || true

    ime enable org.ct1105.input.tv/.RemoteHangulService >/dev/null 2>&1 || true
    ime set org.ct1105.input.tv/.RemoteHangulService >/dev/null 2>&1 || true
    settings put secure default_input_method org.ct1105.input.tv/.RemoteHangulService >/dev/null 2>&1 || true

    device_config set_sync_disabled_for_tests persistent >/dev/null 2>&1 || true
    device_config put privacy camera_toggle_enabled false >/dev/null 2>&1 || true
    device_config put privacy mic_toggle_enabled false >/dev/null 2>&1 || true
    device_config put adservices global_kill_switch true >/dev/null 2>&1 || true
    device_config put activity_manager max_cached_processes 4 >/dev/null 2>&1 || true
    device_config put activity_manager max_phantom_processes 4 >/dev/null 2>&1 || true

    settings put global force_resizable_activities 1 >/dev/null 2>&1 || true
    settings put secure sleep_timeout -1 >/dev/null 2>&1 || true
    settings put global attentive_timeout -1 >/dev/null 2>&1 || true
    settings put global window_animation_scale 0.0 >/dev/null 2>&1 || true
    settings put global transition_animation_scale 0.0 >/dev/null 2>&1 || true
    settings put global animator_duration_scale 0.15 >/dev/null 2>&1 || true

    printf 'v2\n' > "$ui_stamp" 2>/dev/null || true
    chmod 0644 "$ui_stamp" 2>/dev/null || true
fi

# Runtime window landscape rotation & stay-on policy (non-persistent across boots)
wm fixed-to-user-rotation enabled >/dev/null 2>&1 || wm set-fix-to-user-rotation enabled >/dev/null 2>&1 || true
wm set-ignore-orientation-request true >/dev/null 2>&1 || true
# Keep older panels awake when no active clock is available. Do not reset
# the user's timeout or replace another selected screen saver.
configure_panel_clock() {
    panel_pkg=org.ct1105.homepanel.tv
    panel_clock="$panel_pkg/$panel_pkg.PanelClockDreamService"
    selected_clock="$(settings get secure screensaver_components 2>/dev/null || true)"
    [ "$(settings get secure screensaver_enabled 2>/dev/null || true)" = 1 ] || return 1
    cmd package query-services --brief -a android.service.dreams.DreamService 2>/dev/null |
        grep -Fq "$panel_pkg/.PanelClockDreamService" || return 1
    case "$selected_clock" in
        null|"") set_remote_pref "$panel_clock" secure screensaver_components || return 1 ;;
        "$panel_clock"|"$panel_pkg/.PanelClockDreamService") ;;
        *) return 1 ;;
    esac
    set_remote_pref 1 secure screensaver_activate_on_sleep || return 1
    case "$(settings get global stay_on_while_plugged_in 2>/dev/null || true)" in
        15|null|"") set_remote_pref 0 global stay_on_while_plugged_in || return 1 ;;
    esac
    return 0
}

configure_panel_clock || svc power stayon true >/dev/null 2>&1 || true
set_remote_pref 0 global low_power_standby_enabled || log_warn "Could not disable low power standby"
appops set org.ct1105.homepanel.tv WRITE_SETTINGS allow >/dev/null 2>&1 || true
cmd notification allow_listener org.ct1105.homepanel.tv/org.ct1105.homepanel.tv.MediaNoticeListener >/dev/null 2>&1 || true
for ml_pkg in com.metrolist.music com.metrolist.music.ct1105; do
    if pm path "$ml_pkg" >/dev/null 2>&1; then
        dumpsys deviceidle whitelist "+$ml_pkg" >/dev/null 2>&1 || true
        for op in TAKE_AUDIO_FOCUS CONTROL_AUDIO CONTROL_AUDIO_PARTIAL RUN_IN_BACKGROUND RUN_ANY_IN_BACKGROUND WAKE_LOCK START_FOREGROUND; do
            appops set "$ml_pkg" "$op" allow >/dev/null 2>&1 || true
        done
        am set-standby-bucket "$ml_pkg" active >/dev/null 2>&1 || true
    fi
done
if [ -d /dev/socket ] && pm path org.ct1105.remotekeys.tv >/dev/null 2>&1; then
    rk_svc="org.ct1105.remotekeys.tv/org.ct1105.remotekeys.tv.RemoteKeysService"
    cur_acc="$(settings get secure enabled_accessibility_services 2>/dev/null || true)"
    case ":$cur_acc:" in
        *":$rk_svc:"*) ;;
        ":null:"|"::")
            settings put secure enabled_accessibility_services "$rk_svc" >/dev/null 2>&1 || true ;;
        *)
            settings put secure enabled_accessibility_services "${cur_acc}:$rk_svc" >/dev/null 2>&1 || true ;;
    esac
    settings put secure accessibility_enabled 1 >/dev/null 2>&1 || true
fi

pm enable com.android.bluetooth >/dev/null 2>&1 || true
pm enable com.android.sdksandbox >/dev/null 2>&1 || true
pm enable com.android.statementservice >/dev/null 2>&1 || true
pm enable com.android.tv.settings/.accessories.AddAccessoryActivity >/dev/null 2>&1 || true
bluetooth_gate || true
cmd overlay enable --user 0 org.ct1105.tvsettings.diet >/dev/null 2>&1 || true

if [ "$(cat "$perf_stamp" 2>/dev/null || true)" != v4 ]; then
    for bloat_pkg in \
        com.android.cameraextensions \
        com.android.DeviceAsWebcam \
        com.android.tv.feedbackconsent \
        com.android.ondevicepersonalization.services \
        com.android.adservices.api \
        com.android.healthconnect.controller \
        com.android.health.connect.backuprestore \
        com.android.rkpdapp \
        com.android.managedprovisioning \
        com.android.photopicker \
        com.android.federatedcompute.services \
        com.android.dynsystem \
        com.android.calllogbackup \
        com.android.wallpaperbackup \
        com.android.providers.contacts \
        com.android.providers.contactkeys \
        com.android.providers.userdictionary \
        com.android.providers.tv \
        com.android.backupconfirm \
        com.android.sharedstoragebackup \
        com.android.localtransport \
        com.android.se \
        com.android.inputmethod.leanback \
        com.android.cts.ctsshim \
        com.android.cts.priv.ctsshim \
        com.android.hotspot2.osulogin \
        com.android.settings.intelligence \
        org.lineageos.setupwizard \
        org.lineageos.lineageparts \
        org.lineageos.tv.customizer \
        org.lineageos.tvcustomizer \
        org.lineageos.catapult; do
        pm disable-user --user 0 "$bloat_pkg" >/dev/null 2>&1 || true
        am force-stop "$bloat_pkg" >/dev/null 2>&1 || true
    done
    # Let this boot finish even if /data cannot persist the package marker.
    # Exiting here makes init replay the bootstrap before the per-boot marker.
    if (printf 'v4\n' > "$perf_stamp") 2>/dev/null; then
        chmod 0644 "$perf_stamp" 2>/dev/null || true
        log_info "Applied package configuration (v4 diet)"
    else
        log_warn "Cannot record package configuration (v4 diet), retrying next boot"
    fi
fi

if [ -d /dev/socket ] && [ "$(getprop ro.adb.secure 2>/dev/null)" = 1 ]; then
    settings put global adb_allowed_connection_time 0 >/dev/null 2>&1 || true
    if [ "$(settings get global adb_enabled 2>/dev/null)" != 1 ]; then
        settings put global adb_enabled 1 >/dev/null 2>&1 || true
        sleep 1
    fi
    if [ -r "$provision/adb_keys" ]; then
        mkdir -p /data/misc/adb 2>/dev/null || true
        chown 1000:2000 /data/misc/adb 2>/dev/null || true
        chmod 2750 /data/misc/adb 2>/dev/null || true
        chcon u:object_r:adb_keys_file:s0 /data/misc/adb 2>/dev/null || true
        touch /data/misc/adb/adb_keys 2>/dev/null || true
        while IFS= read -r kline || [ -n "$kline" ]; do
            [ -n "$kline" ] || continue
            kbody="${kline%% *}"
            if ! grep -Fq "$kbody" /data/misc/adb/adb_keys 2>/dev/null; then
                printf '%s\n' "$kline" >> /data/misc/adb/adb_keys 2>/dev/null || true
            fi
        done < "$provision/adb_keys"
        chown 1000:2000 /data/misc/adb/adb_keys 2>/dev/null || true
        chmod 0640 /data/misc/adb/adb_keys 2>/dev/null || true
        chcon u:object_r:adb_keys_file:s0 /data/misc/adb/adb_keys 2>/dev/null || true
    elif [ -f /data/misc/adb/adb_keys ]; then
        chown 1000:2000 /data/misc/adb /data/misc/adb/adb_keys 2>/dev/null || true
        chmod 2750 /data/misc/adb 2>/dev/null || true
        chmod 0640 /data/misc/adb/adb_keys 2>/dev/null || true
        chcon u:object_r:adb_keys_file:s0 /data/misc/adb /data/misc/adb/adb_keys 2>/dev/null || true
    fi
    setprop persist.adb.tcp.port 5555 2>/dev/null || true
    if [ "$(getprop service.adb.tcp.port 2>/dev/null)" != 5555 ]; then
        setprop service.adb.tcp.port 5555 2>/dev/null || true
    fi
    if [ "$(getprop init.svc.adbd 2>/dev/null)" != running ]; then
        setprop ctl.start adbd 2>/dev/null || true
    fi
fi

# Switch post-boot steady-state CPU/GPU/IO/VM/Net/IRQ/Thread profile in <2 ms via native ct1105_bootd
# (CPU schedutil 400-1596 MHz + Panfrost simple_ondemand 200-500 MHz @ 50 ms with runtime PM always-on).
bootd_applied=0
if [ "$(getprop sys.boot_completed 2>/dev/null)" = 1 ]; then
    if [ "$(getprop persist.ct1105.audio.amp_limit 2>/dev/null)" = true ]; then
        tinymix 'Speaker 0dB Limit' 1 >/dev/null 2>&1 ||
            log -p w -t CT1105Audio 'Speaker gain limit unavailable' || true
    fi
    if [ -x "/vendor/bin/ct1105_bootd" ] && "/vendor/bin/ct1105_bootd" --steady >/dev/null 2>&1; then
        bootd_applied=1
    else
        for pol in /sys/devices/system/cpu/cpufreq/policy*; do
            [ -w "$pol/scaling_governor" ] && printf 'schedutil\n' > "$pol/scaling_governor" 2>/dev/null || true
            [ -w "$pol/scaling_max_freq" ] && printf '1596000\n' > "$pol/scaling_max_freq" 2>/dev/null || true
            [ -w "$pol/scaling_min_freq" ] && printf '400000\n' > "$pol/scaling_min_freq" 2>/dev/null || true
            [ -w "$pol/scaling_max_freq" ] && printf '1596000\n' > "$pol/scaling_max_freq" 2>/dev/null || true
            [ -w "$pol/schedutil/rate_limit_us" ] && printf '5000\n' > "$pol/schedutil/rate_limit_us" 2>/dev/null || true
        done
        [ -w /sys/devices/system/cpu/cpufreq/schedutil/rate_limit_us ] && printf '5000\n' > /sys/devices/system/cpu/cpufreq/schedutil/rate_limit_us 2>/dev/null || true
        if [ -w /sys/devices/platform/soc@f0000000/f9200000.gpu/power/control ]; then
            printf 'on\n' > /sys/devices/platform/soc@f0000000/f9200000.gpu/power/control 2>/dev/null || true
        fi
        for df_dir in /sys/devices/platform/soc@f0000000/f9200000.gpu/devfreq/*; do
            [ -w "$df_dir/governor" ] && printf 'simple_ondemand\n' > "$df_dir/governor" 2>/dev/null || true
            [ -w "$df_dir/max_freq" ] && printf '500000000\n' > "$df_dir/max_freq" 2>/dev/null || true
            [ -w "$df_dir/min_freq" ] && printf '300000000\n' > "$df_dir/min_freq" 2>/dev/null || true
            [ -w "$df_dir/max_freq" ] && printf '500000000\n' > "$df_dir/max_freq" 2>/dev/null || true
            [ -w "$df_dir/polling_interval" ] && printf '50\n' > "$df_dir/polling_interval" 2>/dev/null || true
        done
        if [ -d /sys/block/mmcblk0/queue ]; then
            [ -w /sys/block/mmcblk0/queue/rotational ] && printf '0\n' > /sys/block/mmcblk0/queue/rotational 2>/dev/null || true
            [ -w /sys/block/mmcblk0/queue/add_random ] && printf '0\n' > /sys/block/mmcblk0/queue/add_random 2>/dev/null || true
            [ -w /sys/block/mmcblk0/queue/iostats ] && printf '0\n' > /sys/block/mmcblk0/queue/iostats 2>/dev/null || true
            [ -w /sys/block/mmcblk0/queue/read_ahead_kb ] && printf '128\n' > /sys/block/mmcblk0/queue/read_ahead_kb 2>/dev/null || true
            [ -w /sys/block/mmcblk0/queue/nr_requests ] && printf '128\n' > /sys/block/mmcblk0/queue/nr_requests 2>/dev/null || true
            [ -w /sys/block/mmcblk0/queue/rq_affinity ] && printf '2\n' > /sys/block/mmcblk0/queue/rq_affinity 2>/dev/null || true
        fi
        if [ -x "/vendor/bin/ct1105_ir_tune" ]; then
            "/vendor/bin/ct1105_ir_tune" 260 65 >/dev/null 2>&1 || true
        fi
        printf 'fq_codel\n' > /proc/sys/net/core/default_qdisc 2>/dev/null || true
        printf '3\n' > /proc/sys/net/ipv4/tcp_fastopen 2>/dev/null || true
        printf '131072\n' > /proc/sys/net/ipv4/tcp_notsent_lowat 2>/dev/null || true
        printf '0\n' > /proc/sys/net/ipv4/tcp_slow_start_after_idle 2>/dev/null || true
        printf '2048\n' > /proc/sys/net/core/netdev_max_backlog 2>/dev/null || true
        printf '4096 131072 2097152\n' > /proc/sys/net/ipv4/tcp_rmem 2>/dev/null || true
        printf '4096 65536 1048576\n' > /proc/sys/net/ipv4/tcp_wmem 2>/dev/null || true
        [ -w /sys/class/net/eth0/tx_queue_len ] && printf '256\n' > /sys/class/net/eth0/tx_queue_len 2>/dev/null || true
        for net_rx in /sys/class/net/eth0/queues/rx-0/rps_cpus /sys/class/net/wlan0/queues/rx-0/rps_cpus; do
            [ -w "$net_rx" ] && printf 'c\n' > "$net_rx" 2>/dev/null || true
        done
        grep -E 'f9841000[.]ethernet|ath10k_pci' /proc/interrupts 2>/dev/null | while IFS=: read -r irq _rest; do
            irq="$(printf '%s' "$irq" | tr -d '[:space:]')"
            [ -n "$irq" ] && [ -w "/proc/irq/$irq/smp_affinity" ] && printf '4\n' > "/proc/irq/$irq/smp_affinity" 2>/dev/null || true
        done
        grep -E 'f9200000[.]gpu' /proc/interrupts 2>/dev/null | while IFS=: read -r irq _rest; do
            irq="$(printf '%s' "$irq" | tr -d '[:space:]')"
            [ -n "$irq" ] && [ -w "/proc/irq/$irq/smp_affinity" ] && printf '2\n' > "/proc/irq/$irq/smp_affinity" 2>/dev/null || true
        done
    fi
    # An older --steady binary in userdata can still restore the 1 s TTL.
    # Cover both the native and shell tuning paths before package/IO work.
    if [ -w /sys/kernel/mm/lru_gen/min_ttl_ms ]; then
        printf '0\n' > /sys/kernel/mm/lru_gen/min_ttl_ms 2>/dev/null || true
    fi
    if [ -d /sys/block/mmcblk0/queue ] && [ ! -f "$provision/.emmc_fstrim_v1" ]; then
        fstrim /data >/dev/null 2>&1 || sm fstrim >/dev/null 2>&1 || true
        fstrim /metadata >/dev/null 2>&1 || true
        fstrim /cache >/dev/null 2>&1 || true
        printf 'v1\n' > "$provision/.emmc_fstrim_v1" 2>/dev/null || true
    fi
    settings put global wifi_sleep_policy 2 >/dev/null 2>&1 || true
    settings put global wifi_scan_always_enabled 0 >/dev/null 2>&1 || true
    settings put global ble_scan_always_enabled 0 >/dev/null 2>&1 || true
    settings put global wifi_wakeup_enabled 0 >/dev/null 2>&1 || true
    cmd wifi set-wifi-low-latency-mode enabled >/dev/null 2>&1 || true
    # Seed Chromium WebView command-line (ro.debuggable=1): 0x MSAA on Mali-T720 + bounded raster/renderer threads
    printf '%s\n' 'webview --enable-gpu-rasterization --gpu-rasterization-msaa-sample-count=0 --num-raster-threads=2 --renderer-process-limit=2 --disable-background-networking' > "$provision/webview-command-line" 2>/dev/null || true
    chmod 0644 "$provision/webview-command-line" 2>/dev/null || true
fi

if [ -d /dev/socket ]; then
    if [ "$(getprop persist.ct1105.vdp.overlay.force)" = "false" ]; then
        setprop persist.ct1105.vdp.overlay false 2>/dev/null || true
    else
        setprop persist.ct1105.vdp.overlay true 2>/dev/null || true
    fi
    if [ "$(getprop persist.ct1105.egl_720p.force)" = "true" ]; then
        setprop persist.ct1105.egl_720p true 2>/dev/null || true
    elif [ "$(getprop persist.ct1105.vdp.overlay)" = "true" ]; then
        setprop persist.ct1105.egl_720p false 2>/dev/null || true
    fi
    setprop config.disable_cameraservice true 2>/dev/null || true
    # init triggers lmkd --reinit on writes to the pressure thresholds,
    # including writes of their current values. Avoid replay on service retries.
    lmkd_changed=0
    for lm_setting in use_psi=true use_minfree_levels=false \
        psi_partial_stall_ms=70 psi_complete_stall_ms=600 \
        swap_free_low_percentage=15 thrashing_limit=50 thrashing_limit_decay=25; do
        lm_key=persist.device_config.lmkd_native.${lm_setting%%=*}
        lm_value=${lm_setting#*=}
        if [ "$(getprop "$lm_key" 2>/dev/null)" != "$lm_value" ] &&
           setprop "$lm_key" "$lm_value" 2>/dev/null; then
            lmkd_changed=1
        fi
    done
    if [ "$bootd_applied" -ne 1 ]; then
        [ -w /proc/sys/vm/page-cluster ] && printf '0\n' > /proc/sys/vm/page-cluster 2>/dev/null || true
        [ -w /proc/sys/vm/swappiness ] && printf '100\n' > /proc/sys/vm/swappiness 2>/dev/null || true
        [ -w /proc/sys/vm/dirty_background_bytes ] && printf '4194304\n' > /proc/sys/vm/dirty_background_bytes 2>/dev/null || true
        [ -w /proc/sys/vm/dirty_bytes ] && printf '16777216\n' > /proc/sys/vm/dirty_bytes 2>/dev/null || true
        [ -w /proc/sys/vm/extra_free_kbytes ] && printf '24576\n' > /proc/sys/vm/extra_free_kbytes 2>/dev/null || true
        [ -w /sys/kernel/mm/lru_gen/enabled ] && printf 'y\n' > /sys/kernel/mm/lru_gen/enabled 2>/dev/null || true
    fi
    setprop sys.sysctl.extra_free_kbytes 24576 2>/dev/null || true
    # The two mode flags have no individual triggers in lmkd.rc.
    if [ "$lmkd_changed" = 1 ]; then
        setprop lmkd.reinit 1 2>/dev/null || true
    fi
    cmd device_config put activity_manager max_cached_processes 4 >/dev/null 2>&1 || true
    cmd device_config put activity_manager max_phantom_processes 4 >/dev/null 2>&1 || true
    cmd device_config put adservices global_kill_switch true >/dev/null 2>&1 || true
    for unused_svc in cameraserver traced traced_probes incidentd; do
        setprop ctl.stop "$unused_svc" 2>/dev/null || true
    done
    if pm path org.ct1105.homepanel.tv >/dev/null 2>&1; then
        appops set org.ct1105.homepanel.tv WRITE_SETTINGS allow >/dev/null 2>&1 || true
        cmd notification allow_listener org.ct1105.homepanel.tv/org.ct1105.homepanel.tv.MediaNoticeListener >/dev/null 2>&1 || true
        cmd package set-home-activity org.ct1105.homepanel.tv/.HomeActivity >/dev/null 2>&1 || true
        pm disable-user --user 0 org.lineageos.tv.launcher >/dev/null 2>&1 || true
        am force-stop org.lineageos.tv.launcher >/dev/null 2>&1 || true
    fi
    if [ "$bootd_applied" -ne 1 ]; then
        for pname in surfaceflinger android.hardware.graphics.composer3-service.ranchu audioserver org.ct1105.homepanel.tv c2_hal media.swcodec; do
            target_nice=-8
            if [ "$pname" = "c2_hal" ] || [ "$pname" = "media.swcodec" ]; then
                target_nice=-4
            elif [ "$pname" = "org.ct1105.homepanel.tv" ]; then
                target_nice=-6
            fi
            disp_pid="$(pidof "$pname" 2>/dev/null || true)"
            if [ -n "$disp_pid" ]; then
                for tid_dir in /proc/$disp_pid/task/*; do
                    [ -e "$tid_dir" ] || continue
                    tid="${tid_dir##*/}"
                    if [ "$pname" = "org.ct1105.homepanel.tv" ] && [ "$tid" != "$disp_pid" ]; then
                        tcomm="$(cat "$tid_dir/comm" 2>/dev/null || true)"
                        case "$tcomm" in
                            RenderThread*|hwuiTask*) ;;
                            *) continue ;;
                        esac
                    fi
                    [ -w /dev/cpuset/foreground/tasks ] && printf '%s\n' "$tid" > /dev/cpuset/foreground/tasks 2>/dev/null || true
                    renice -n "$target_nice" -p "$tid" >/dev/null 2>&1 || true
                done
            fi
        done
    fi
    # SmartTube owns its per-profile codec, resolution and frame-rate preferences.
fi

if [ -d /dev/socket ]; then
# The signed APEX lives in the read-only system image. Leave the factory CAPEX
# available for Android rollback. Never re-apply after a rollback or force a reboot.
stage_wifi_w6() (
    umask 077
    file=/system/etc/ct1105/w6.apex
    factory=/system/apex/com.android.wifi.capex
    service=/apex/com.android.wifi/javalib/service-wifi.jar
    marker=/data/system/ct1105-w6-1c0f73ae
    [ ! -e "$marker" ] || exit 0
    case "$(uname -v)" in
        '#35-bt2-w8-lcd-pq-qbs '*|'#35-lcd-c03-qbs7-r7 '*|'#35-lcd-c03-qbs7-r7-mod '*|'#35-lcd-c03-qbs7-r7-f2 '*|'#45tx2-c06-pm5-cpu11ro-lp6 '*|'#45tx3-lk3-cpu11ro-k7 '*|'#51x1-lp6-cpu26ro '*) ;;
        *) exit 1 ;;
    esac
    current=$(sha256sum "$service") || exit 1
    case "${current%% *}" in
        7c56dcd14d94af52c9c6eef3c8fe77b390ea6153478c66c569900533d5511fc5)
            printf 'active\n' > "$marker" || exit 1
            exit 0 ;;
        9c42a3cbf224e5c4436c2b20a92c334899273ecaeaf3f91238b80a9baf05cf93|1534a0603df2b4688d6dfc0895af4a31e770a2a024ffa7e7f8db625607b92daf) ;;
        *) exit 1 ;;
    esac
    [ "$(sha256sum "$factory" | cut -d' ' -f1)" = 9b050026b603eccf8eb24dbef068c7b7a47e43d545c72621666925a279715f12 ] || exit 1
    [ "$(sha256sum "$file" | cut -d' ' -f1)" = 1c0f73ae7f377cc774e6e82594c566bb43de4c6283b3079496a9580427ee1431 ] || exit 1
    pending=$(pm list staged-sessions --only-ready) || exit 1
    [ -z "$pending" ] || exit 1
    size=$(stat -c %s "$file") || exit 1
    [ "$size" = 8970888 ] || exit 1
    created=$(pm install-create --apex --staged --enable-rollback 2 -S "$size") || exit 1
    sid=$(printf '%s\n' "$created" | sed -n 's/^Success: .*\[\([0-9][0-9]*\)\]$/\1/p')
    case "$sid" in ''|*[!0-9]*) exit 1 ;; esac
    if ! pm install-write -S "$size" "$sid" base.apex - < "$file" ||
       ! (set -C; printf '%s\n' "$sid" > "$marker"); then
        pm install-abandon "$sid" || true
        exit 1
    fi
    # A timeout can also mean the framework is still processing the session.
    # Keep the one-shot marker even then. Do not submit another session.
    pm install-commit --staged-ready-timeout 180000 "$sid" || exit 1
)

stage_wifi_w6 >/dev/null 2>&1 || log_warn "Wi-Fi W6 staging skipped or incomplete"

    (: > /dev/.ct1105_voice_boot_done) 2>/dev/null || log_warn "Cannot record voice bootstrap completion"
    # The immutable boot script owns the guarded policy. The panel no longer
    # launches from /data/local. Do not use a stale policy from that directory.
    (
        set --
#!/system/bin/sh
# CT1105-SB / CT1105-LW / CT1105 CPU17/CPU23/CPU25/CPU26 post-boot policy. No daemon. The only writes are to
# schedutil/rate_limit_us and policy0/scaling_min_freq. Keep thermal limits.
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
case "$#:${1-}" in 0:) mode=apply;; 1:--check) mode=check;; *) exit 64;; esac
policy=/sys/devices/system/cpu/cpufreq/policy0
interval=/sys/devices/system/cpu/cpufreq/schedutil/rate_limit_us
minimum=$policy/scaling_min_freq
obs=/sys/devices/platform/cpufreq-ct1105
zone=/sys/class/thermal/thermal_zone0
provider=/sys/devices/platform/soc@f0000000/f8a23000.tsensor/ct1105-cpu-pwm-c01

note() { log -t CT1105CPU21 "$*" 2>/dev/null || :; }
same() { IFS= read -r actual < "$1" && [ "$actual" = "$2" ]; }
[ "$(id -u)" = 0 ] && [ "$(getprop ro.product.device)" = ct1105_sb_android16 ] &&
    [ "$(getprop sys.boot_completed)" = 1 ] &&
    [ -f /dev/.ct1105_voice_boot_done ] || exit 65
# Both finishes use the same Lineage product. The boot serial is shared
# and cannot identify a particular enclosure.
case "$(tr -d '\000' < /proc/device-tree/model)" in
    'Kaonmedia CT1105-SB (Hi3798CV200)'|'Kaonmedia CT1105-LW (Hi3798CV200)'|'Kaonmedia CT1105 (Hi3798CV200)') ;;
    *) exit 65 ;;
esac
case "$(uname -rv)" in
    '6.12.96-4k #51x1-ir4-lk3-cpu17ro SMP PREEMPT Wed Dec 30 19:08:00 KST 2026') profile=17 ;;
    '6.12.96-4k #51x1-ir4-lk3-cpu23ro SMP PREEMPT Wed Dec 30 23:00:00 KST 2026') profile=23 ;;
    '6.12.96-4k #51x1-ir4-lk3-cpu25ro SMP PREEMPT Thu Dec 31 00:08:00 KST 2026') profile=25 ;;
    '6.12.96-4k #51x1-ir4-lk3-cpu26ro SMP PREEMPT Thu Dec 31 00:58:00 KST 2026') profile=26 ;;
    '6.12.96-4k #51x1-lp6-cpu26ro SMP PREEMPT Thu Dec 31 02:30:00 KST 2026') profile=26 ;;
    *) exit 66 ;;
esac
IFS= read -r boot < /proc/sys/kernel/random/boot_id
[ -n "$boot" ] || exit 67
set -- "$provider"/regulator/regulator.*
[ "$#" = 1 ] && same "$1/name" ct1105-cpu-pwm || exit 68
reg=$1/microvolts
same "$policy/related_cpus" '0 1 2 3' && same "$policy/affected_cpus" '0 1 2 3' || exit 69
read -r available < "$policy/scaling_available_frequencies"
[ "$available" = '400000 600000 800000 1200000 1350000 1596000' ] || exit 70

cool() {
    case "$1" in ''|*[!0-9]*) return 1;; esac
    [ "$1" -lt 78000 ]
}
diagnostics() {
    [ "$profile" != 17 ] || return 0
    # Keep both CPU23 checks. Each consumer publishes its own snapshot.
    if [ "$profile" = 26 ]; then
        IFS= read -r window < "$obs/dvfs_adc_window" || return 1
        case "$window" in
            'abi=cpu26ro writable=0 attempts='*' confirmed='*' rejected=0 shifted='*' settled='*' post='*' post_ok='*' last_seq='*' result='[01]) ;;
            *) return 1 ;;
        esac
    fi
    if [ "$profile" = 25 ] || [ "$profile" = 26 ]; then
        IFS= read -r stability < "$obs/dvfs_adc_stability" || return 1
        case "$stability" in
            'abi=cpu25ro writable=0 attempts='*' confirmed='*' rejected=0 last_seq='*' result='[01]) ;;
            'abi=cpu25ro writable=0 attempts='[1-9]*' confirmed='[1-9]*' rejected='[1-9]*' last_seq='*' result=1')
                # A later confirmed read on CPU25 can be inspected after
                # recovery. This branch cannot apply or change a profile.
                [ "$profile" = 25 ] && [ "$mode" = check ] &&
                    same "$minimum" 600000 && same "$interval" 10000 || return 1 ;;
            *) return 1 ;;
        esac
    fi
    IFS= read -r diag < "$obs/dvfs_sensor_diagnostics" || return 1
    case "$diag" in
        'abi=cpu23ro writable=0 source=cpufreq attempts='[1-9]*' pending_errors=0 resolved_errors='*' recovered_episodes='*) ;;
        *) return 1 ;;
    esac
    IFS= read -r zone_diag < "${provider%/*}/tsensor_diagnostics" || return 1
    case "$zone_diag" in
        'abi=cpu23ro writable=0 source=zone attempts='[1-9]*' arm_errors=0 retries='*' failed=0 last_errno=0') ;;
        *) return 1 ;;
    esac
}
healthy() {
    same "$policy/scaling_driver" hi3798cv200 &&
        same "$policy/scaling_governor" schedutil &&
        same "$policy/scaling_max_freq" 1596000 &&
        same "$zone/type" soc-thermal && same "$zone/mode" enabled &&
        same "$zone/trip_point_3_temp" 88000 && same "$reg" 1150000 || return 1
    IFS= read -r temp < "$zone/temp" && cool "$temp" || return 1
    IFS= read -r cpu < "$obs/dvfs_observation" || return 1
    case "$cpu" in
        'abi=cpu11ro writable=0 done='*' blocked=0 unavailable=0 phase=4 error=0 '*' target_uv=1150000 readback_uv=1150000 temp_mc='*' temp_valid=1 checked_khz='*) ;;
        *) return 1;;
    esac
    value=${cpu#* temp_mc=}
    cool "${value%% *}" || return 1
    IFS= read -r thermal < "$obs/dvfs_thermal_events" || return 1
    case "$thermal" in
        'abi=cpu13ro writable=0 reads='*' hot_latched=0 needs_recheck=0 '*) ;;
        *) return 1;;
    esac
    diagnostics && same "$reg" 1150000
}

# A service restart must not rewrite an applied profile or displace a different one.
healthy || { note "hold boot=$boot guard"; exit 71; }
if same "$minimum" 600000 && same "$interval" 10000; then
    note "unchanged boot=$boot min=600000 rate=10000 writable=0"
    exit 0
fi
same "$minimum" 400000 && same "$interval" 5000 || { note "hold boot=$boot policy"; exit 72; }
[ "$mode" = apply ] || exit 0
changed_min=0
changed_rate=0
finish() {
    rc=$?
    trap - EXIT
    trap '' HUP INT TERM
    set +e
    if [ "$rc" != 0 ]; then
        if [ "$changed_min" = 1 ] && same "$minimum" 600000; then
            printf '400000\n' > "$minimum" || rc=81
        fi
        if [ "$changed_rate" = 1 ] && same "$interval" 10000; then
            printf '5000\n' > "$interval" || rc=82
        fi
        same "$minimum" 400000 && same "$interval" 5000 || rc=83
        note "hold boot=$boot rc=$rc"
    fi
    exit "$rc"
}
trap finish EXIT
trap 'exit 84' HUP INT TERM
changed_rate=1
printf '10000\n' > "$interval"
same "$interval" 10000 && same "$minimum" 400000 && healthy || exit 73
changed_min=1
printf '600000\n' > "$minimum"
same "$minimum" 600000 && same "$interval" 10000 && healthy || exit 74
note "applied boot=$boot min=600000 max=1596000 rate=10000 writable=0"
exit 0
    ) || log_warn "CPU profile unchanged"
    run_widevine_or_sleep
fi
exit 0
