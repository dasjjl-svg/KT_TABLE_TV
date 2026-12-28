#!/system/bin/sh
# Post-boot media apps, QWERTY IME, OS diet, Widevine L3 DRM & app launch turbo for CT1105-SB.
# Started by Android init on property:sys.boot_completed=1 (seclabel u:r:su:s0):
#   1. Updates HomePanelTV, HomeBrowserTV, RemoteHangulIME, and curated TV media apps (SmartTube, Laftel TV, Metrolist)
#   2. Removes deprecated VoiceServiceTV / Ct1105SystemUiVoiceOverlay packages and Whisper daemon
#   3. Activates org.ct1105.input.tv/.RemoteHangulService (Korean two-set and English QWERTY) & landscape rotation fix
#   4. Applies package configuration and steady-state kernel/CPU/GPU/thread tuning via native ct1105_bootd
#   5. Execs 32-bit Google Widevine L3 AIDL DRM service in-place when staged (0 resident shell processes)
# The kernel owns the speaker bus and mute sequencing. Only request the lower gain via ALSA.
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
patches=/data/local/tmp
hp_apk="$patches/HomePanelTV.apk"
hb_apk="$patches/HomeBrowserTV.apk"
ime_apk="$patches/RemoteHangulIME.apk"
rk_apk="$patches/RemoteKeysTV.apk"
smarttube_apk="$patches/media_apps/SmartTube.apk"
metrolist_apk="$patches/media_apps/Metrolist.apk"
metrolist_tv_apk="$patches/media_apps/MetrolistTV.apk"
laftel_dir="$patches/media_apps/laftel_tv"
chzzk_dir="$patches/media_apps/chzzk_tv"
soop_dir="$patches/media_apps/soop_tv"
wv_dir="$patches/widevine"
wv_bin="$wv_dir/android.hardware.drm-service.widevine"
wv_apex=/apex/com.google.android.widevine
wv_apex_bin="$wv_apex/bin/hw/android.hardware.drm-service.widevine"
wv_lib="$wv_apex/lib"
hp_stamp="$patches/.homepanel_tv_v1"
hb_stamp="$patches/.homebrowser_tv_v1"
ime_stamp="$patches/.remotehangul_ime_v1"
rk_stamp="$patches/.remotekeys_tv_v1"
smarttube_stamp="$patches/.smarttube_v1"
metrolist_stamp="$patches/.metrolist_v1"
metrolist_tv_stamp="$patches/.metrolist_tv_v1"
laftel_stamp="$patches/.laftel_tv_v1"
chzzk_stamp="$patches/.chzzk_tv_v1"
soop_stamp="$patches/.soop_tv_v1"
voice_removed_stamp="$patches/.voice_removed_v1"
perf_stamp="$patches/.perf_tuned_v3"
ui_stamp="$patches/.ui_defaults_v2"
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

run_widevine_or_sleep() {
    if [ -r /data/local/ct1105-panel/start.sh ]; then
        /system/bin/sh /data/local/ct1105-panel/start.sh </dev/null >/dev/null 2>&1 || true
    fi
    has_wv=0
    if [ -x "$wv_bin" ] || [ -x "$wv_dir/bin/hw/android.hardware.drm-service.widevine" ]; then
        mkdir -p /data/vendor/mediadrm "$wv_dir/bin/hw" 2>/dev/null || true
        if [ ! -x "$wv_dir/bin/hw/android.hardware.drm-service.widevine" ] && [ -x "$wv_bin" ]; then
            cp -f "$wv_bin" "$wv_dir/bin/hw/android.hardware.drm-service.widevine" 2>/dev/null || true
            chmod 0755 "$wv_dir/bin/hw/android.hardware.drm-service.widevine" 2>/dev/null || true
        fi
        if [ -x "$wv_dir/bin/hw/android.hardware.drm-service.widevine" ] && [ -f "$wv_bin" ]; then
            rm -f "$wv_bin" 2>/dev/null || true
        fi
        chown 1013:1019 /data/vendor/mediadrm 2>/dev/null || true
        chmod 0770 /data/vendor/mediadrm 2>/dev/null || true
        if [ -r "$wv_dir/apex_manifest.pb" ] && [ ! -r "$wv_apex/apex_manifest.pb" ]; then
            nsenter -t 1 -m -- mkdir -p "$wv_apex" 2>/dev/null || mkdir -p "$wv_apex" 2>/dev/null || true
            nsenter -t 1 -m -- mount -o bind "$wv_dir" "$wv_apex" 2>/dev/null || mount -o bind "$wv_dir" "$wv_apex" 2>/dev/null || true
        fi
        if [ -x "$wv_apex_bin" ]; then
            has_wv=1
            nsenter -t 1 -m -- touch /apex/apex-info-list.xml 2>/dev/null ||
                touch /apex/apex-info-list.xml 2>/dev/null || true
        fi
    fi
    if [ "$has_wv" = 1 ] && ! pidof android.hardware.drm-service.widevine >/dev/null 2>&1; then
        log_info "Starting 32-bit Widevine L3 AIDL DRM service in-place (IDrmFactory/widevine)"
        export LD_LIBRARY_PATH="$wv_lib:/system/lib"
        exec "$wv_apex_bin" </dev/null >/dev/null 2>&1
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

if ! cmp -s "$hp_apk" /system/product/app/HomePanelTV/HomePanelTV.apk; then
    install_if_changed "org.ct1105.homepanel.tv" "$hp_apk" "$hp_stamp"
fi
if ! cmp -s "$hb_apk" /system/product/app/HomeBrowserTV/HomeBrowserTV.apk; then
    install_if_changed "org.ct1105.homebrowser.tv" "$hb_apk" "$hb_stamp"
fi
if ! cmp -s "$ime_apk" /system/product/app/RemoteHangulIME/RemoteHangulIME.apk; then
    install_if_changed "org.ct1105.input.tv" "$ime_apk" "$ime_stamp"
fi
install_if_changed "org.ct1105.remotekeys.tv" "$rk_apk" "$rk_stamp"

# Install curated TV media apps: SmartTube (YouTube), Laftel TV, CHZZK TV, SOOP TV, and Metrolist / Metrolist TV (YouTube Music)
install_if_changed "org.smarttube.stable" "$smarttube_apk" "$smarttube_stamp"
install_splits_if_changed "net.laftel.tvapp.gts" "$laftel_dir" "$laftel_stamp"
install_splits_if_changed "com.navercorp.game.android.community" "$chzzk_dir" "$chzzk_stamp"
install_splits_if_changed "kr.co.afreecatv.atv" "$soop_dir" "$soop_stamp"
install_if_changed "com.metrolist.music" "$metrolist_apk" "$metrolist_stamp"
install_if_changed "com.metrolist.music.ct1105" "$metrolist_tv_apk" "$metrolist_tv_stamp"
configure_metrolist_updates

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
    if [ -d /dev/socket ]; then
        rm -rf "$patches/whisper" "$patches/libgallium_dri.bak.so" 2>/dev/null || true
    fi
    printf 'v2\n' > "$voice_removed_stamp" 2>/dev/null || true
    chmod 0644 "$voice_removed_stamp" 2>/dev/null || true
fi

[ -f "$remote_stamp" ] || configure_remote_defaults || log_warn "Remote defaults incomplete; retrying at next service start"

if [ ! -f "$ui_stamp" ] || [ "$installed_any" = 1 ]; then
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
    printf 'v4\n' > "$perf_stamp"
    chmod 0644 "$perf_stamp" 2>/dev/null || true
    log_info "Applied package configuration (v4 diet)"
fi

if [ -d /dev/socket ] && [ "$(getprop ro.adb.secure 2>/dev/null)" = 1 ]; then
    settings put global adb_allowed_connection_time 0 >/dev/null 2>&1 || true
    if [ "$(settings get global adb_enabled 2>/dev/null)" != 1 ]; then
        settings put global adb_enabled 1 >/dev/null 2>&1 || true
        sleep 1
    fi
    if [ -r "$patches/adb_keys" ]; then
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
        done < "$patches/adb_keys"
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
    if [ -x "$patches/ct1105_bootd" ] && "$patches/ct1105_bootd" --steady >/dev/null 2>&1; then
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
        if [ -x "$patches/ct1105_ir_tune" ]; then
            "$patches/ct1105_ir_tune" 260 65 >/dev/null 2>&1 || true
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
    if [ -d /sys/block/mmcblk0/queue ] && [ ! -f "$patches/.emmc_fstrim_v1" ]; then
        fstrim /data >/dev/null 2>&1 || sm fstrim >/dev/null 2>&1 || true
        fstrim /metadata >/dev/null 2>&1 || true
        fstrim /cache >/dev/null 2>&1 || true
        printf 'v1\n' > "$patches/.emmc_fstrim_v1" 2>/dev/null || true
    fi
    settings put global wifi_sleep_policy 2 >/dev/null 2>&1 || true
    settings put global wifi_scan_always_enabled 0 >/dev/null 2>&1 || true
    settings put global ble_scan_always_enabled 0 >/dev/null 2>&1 || true
    settings put global wifi_wakeup_enabled 0 >/dev/null 2>&1 || true
    cmd wifi set-wifi-low-latency-mode enabled >/dev/null 2>&1 || true
    # Seed Chromium WebView command-line (ro.debuggable=1): 0x MSAA on Mali-T720 + bounded raster/renderer threads
    printf '%s\n' 'webview --enable-gpu-rasterization --gpu-rasterization-msaa-sample-count=0 --num-raster-threads=2 --renderer-process-limit=2 --disable-background-networking' > "$patches/webview-command-line" 2>/dev/null || true
    chmod 0644 "$patches/webview-command-line" 2>/dev/null || true
fi

if [ -d /dev/socket ]; then
    # Clean obsolete /data/local/tmp artifacts, duplicate Widevine binary, and SmartTube update cache
    rm -f "$patches/VoiceServiceTV.apk" \
          "$patches/Ct1105TvSettingsDietRuntime.apk" \
          "$patches/ct1105_whisperd" \
          "$patches/ct1105_cx20921_ctl" \
          "$patches/ct1105_amp_ctl" \
          "$patches/display_v7_prepare.sh" \
          "$patches/hwc3" \
          "$patches/.artopt.pid" \
          "$patches/.artopt_bg_dexopt_v1" \
          "$patches/.artopt_bg_dexopt.out" \
          "$patches"/.artopt_speed_* \
          /data/data/org.smarttube.stable/cache/update.apk 2>/dev/null || true
    if [ -x "$wv_dir/bin/hw/android.hardware.drm-service.widevine" ] && [ -f "$wv_bin" ]; then
        rm -f "$wv_bin" 2>/dev/null || true
    fi
    minigbm_bin=/system/vendor/bin/hw/android.hardware.graphics.allocator-service.minigbm
    if [ -f "$minigbm_bin" ]; then
        if ! chcon u:object_r:hal_graphics_allocator_default_exec:s0 "$minigbm_bin" 2>/dev/null; then
            if [ -x "$patches/bind_ro" ] && ! grep -Fq " $minigbm_bin " /proc/mounts 2>/dev/null; then
                cmp -s "$minigbm_bin" "$patches/allocator_minigbm" 2>/dev/null ||
                    cp -f "$minigbm_bin" "$patches/allocator_minigbm" 2>/dev/null || true
                if [ -f "$patches/allocator_minigbm" ]; then
                    chown 0:0 "$patches/allocator_minigbm" 2>/dev/null || true
                    chmod 0755 "$patches/allocator_minigbm" 2>/dev/null || true
                    chcon u:object_r:hal_graphics_allocator_default_exec:s0 "$patches/allocator_minigbm" 2>/dev/null || true
                    nsenter -t 1 -m -- "$patches/bind_ro" "$patches/allocator_minigbm" "$minigbm_bin" "$patches" >/dev/null 2>&1 ||
                        "$patches/bind_ro" "$patches/allocator_minigbm" "$minigbm_bin" "$patches" >/dev/null 2>&1 || true
                fi
            fi
        fi
    fi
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
    setprop persist.device_config.lmkd_native.use_psi true 2>/dev/null || true
    setprop persist.device_config.lmkd_native.use_minfree_levels false 2>/dev/null || true
    setprop persist.device_config.lmkd_native.psi_partial_stall_ms 70 2>/dev/null || true
    setprop persist.device_config.lmkd_native.psi_complete_stall_ms 600 2>/dev/null || true
    setprop persist.device_config.lmkd_native.swap_free_low_percentage 15 2>/dev/null || true
    setprop persist.device_config.lmkd_native.thrashing_limit 50 2>/dev/null || true
    setprop persist.device_config.lmkd_native.thrashing_limit_decay 25 2>/dev/null || true
    if [ "$bootd_applied" -ne 1 ]; then
        [ -w /proc/sys/vm/page-cluster ] && printf '0\n' > /proc/sys/vm/page-cluster 2>/dev/null || true
        [ -w /proc/sys/vm/swappiness ] && printf '100\n' > /proc/sys/vm/swappiness 2>/dev/null || true
        [ -w /proc/sys/vm/dirty_background_bytes ] && printf '4194304\n' > /proc/sys/vm/dirty_background_bytes 2>/dev/null || true
        [ -w /proc/sys/vm/dirty_bytes ] && printf '16777216\n' > /proc/sys/vm/dirty_bytes 2>/dev/null || true
        [ -w /proc/sys/vm/extra_free_kbytes ] && printf '24576\n' > /proc/sys/vm/extra_free_kbytes 2>/dev/null || true
        [ -w /sys/kernel/mm/lru_gen/enabled ] && printf 'y\n' > /sys/kernel/mm/lru_gen/enabled 2>/dev/null || true
        [ -w /sys/kernel/mm/lru_gen/min_ttl_ms ] && printf '1000\n' > /sys/kernel/mm/lru_gen/min_ttl_ms 2>/dev/null || true
    fi
    setprop sys.sysctl.extra_free_kbytes 24576 2>/dev/null || true
    setprop lmkd.reinit 1 2>/dev/null || true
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
    composer_bin=/system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu
    if [ -x "$patches/hwc3_v2" ] && [ -x "$patches/bind_ro" ] && [ -f "$composer_bin" ] &&
       ! cmp -s "$patches/hwc3_v2" "$composer_bin"; then
        chown 0:0 "$patches/hwc3_v2" 2>/dev/null || true
        chmod 0755 "$patches/hwc3_v2" 2>/dev/null || true
        chcon u:object_r:hal_graphics_composer_default_exec:s0 "$patches/hwc3_v2" 2>/dev/null || true
        if nsenter -t 1 -m -- "$patches/bind_ro" "$patches/hwc3_v2" "$composer_bin" "$patches" >/dev/null 2>&1 ||
           "$patches/bind_ro" "$patches/hwc3_v2" "$composer_bin" "$patches" >/dev/null 2>&1; then
            setprop ctl.restart vendor.hwcomposer-3 2>/dev/null || true
            sleep 2
        fi
        [ -x "$patches/ct1105_bootd" ] && "$patches/ct1105_bootd" --steady >/dev/null 2>&1 && bootd_applied=1 || true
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
    : > /dev/.ct1105_voice_boot_done 2>/dev/null || true
    run_widevine_or_sleep
fi
exit 0
