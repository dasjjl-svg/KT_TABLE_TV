#!/system/bin/sh
# Post-boot media apps, Chunjiin IME, OS diet, Widevine L3 DRM & app launch turbo for CT1105-SB.
# Started by Android init on property:sys.boot_completed=1 (seclabel u:r:su:s0):
#   1. Updates HomePanelTV, HomeBrowserTV, RemoteHangulIME, and curated TV media apps (SmartTube, Laftel TV, Metrolist)
#   2. Removes deprecated VoiceServiceTV / Ct1105SystemUiVoiceOverlay packages and Whisper daemon
#   3. Activates org.ct1105.input.tv/.RemoteHangulService (Chunjiin 3x4 keypad) & landscape rotation fix
#   4. Applies package configuration; a low-priority helper (--artopt) AOT-compiles in the background
#   5. Supervises 32-bit Google Widevine L3 AIDL DRM service (IDrmFactory/widevine) when staged
# NOTE: Internal speaker amplifier 0x3e is NEVER touched or unmuted!
set -eu
PATH=/system/bin:/system/xbin:/vendor/bin
export PATH
patches=/data/local/tmp
hp_apk="$patches/HomePanelTV.apk"
hb_apk="$patches/HomeBrowserTV.apk"
ime_apk="$patches/RemoteHangulIME.apk"
smarttube_apk="$patches/media_apps/SmartTube.apk"
metrolist_apk="$patches/media_apps/Metrolist.apk"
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
smarttube_stamp="$patches/.smarttube_v1"
metrolist_stamp="$patches/.metrolist_v1"
laftel_stamp="$patches/.laftel_tv_v1"
chzzk_stamp="$patches/.chzzk_tv_v1"
soop_stamp="$patches/.soop_tv_v1"
voice_removed_stamp="$patches/.voice_removed_v1"
perf_stamp="$patches/.perf_tuned_v3"
ui_stamp="$patches/.ui_defaults_v2"
remote_stamp=/data/system/ct1105-remote-defaults-v1
artopt_pid="$patches/.artopt.pid"
artopt_stamp="$patches/.artopt_bg_dexopt_v1"
artopt_out="$patches/.artopt_bg_dexopt.out"
artopt_packages="org.ct1105.homepanel.tv org.ct1105.homebrowser.tv org.ct1105.input.tv"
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
    for bt_node in /sys/class/bluetooth/hci*; do
        [ -e "$bt_node" ] && return 0
    done
    return 1
}

bluetooth_gate() {
    if bluetooth_controller_present; then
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

artopt_log() {
    log -p "$1" -t ct1105-artopt "$2" >/dev/null 2>&1 || true
}

artopt_put() {
    put_tmp="$(mktemp "$1.XXXXXX" 2>/dev/null)" || return 1
    if printf '%s\n' "$2" > "$put_tmp" && mv -f "$put_tmp" "$1"; then
        return 0
    fi
    rm -f "$put_tmp" 2>/dev/null
    return 1
}

artopt_home_on_top() {
    dumpsys activity activities 2>/dev/null |
        grep -q -E '^[[:space:]]*ResumedActivity: .* org\.ct1105\.homepanel\.tv/'
}

artopt_limit_dex2oat() {
    [ -d /sys/devices/system/cpu/cpu3 ] || return 1
    setprop dalvik.vm.background-dex2oat-cpu-set 2,3 >/dev/null 2>&1
    setprop dalvik.vm.background-dex2oat-threads 2 >/dev/null 2>&1
    [ "$(getprop dalvik.vm.background-dex2oat-cpu-set 2>/dev/null)" = 2,3 ] &&
        [ "$(getprop dalvik.vm.background-dex2oat-threads 2>/dev/null)" = 2 ]
}

artopt_key() {
    key_paths="$(pm path "$1" 2>/dev/null)" || return 1
    [ -n "$key_paths" ] || return 1
    key_text="$(getprop ro.build.fingerprint 2>/dev/null)"
    for key_entry in $key_paths; do
        key_apk="${key_entry#package:}"
        key_text="$key_text $key_apk:$(stat -c %s.%Y "$key_apk" 2>/dev/null)"
    done
    printf '%s\n' "$key_text"
}

artopt_compile_own() {
    for own_pkg in $artopt_packages; do
        own_key="$(artopt_key "$own_pkg")" || continue
        own_stamp="$patches/.artopt_speed_$own_pkg"
        [ "$(cat "$own_stamp" 2>/dev/null)" = "$own_key" ] && continue
        own_result="$(cmd package compile -m speed -f -p PRIORITY_BACKGROUND "$own_pkg" 2>&1)"
        if [ "$own_result" = Success ]; then
            artopt_log i "Compiled $own_pkg with the speed filter"
            artopt_put "$own_stamp" "$own_key" || artopt_log w "Cannot record the speed compile of $own_pkg"
        else
            artopt_log w "Speed compile of $own_pkg failed ($own_result); retrying at next service start"
        fi
    done
}

artopt_daily_due() {
    artopt_now="$(date +%s 2>/dev/null)" || return 1
    case "$artopt_now" in ''|*[!0-9]*) return 1 ;; esac
    due_last="$(cat "$artopt_stamp" 2>/dev/null)" || return 0
    case "$due_last" in ''|*[!0-9]*) return 0 ;; esac
    if [ "$due_last" -le "$artopt_now" ] && [ "$due_last" -ge "$((artopt_now - 86400))" ]; then
        return 1
    fi
    return 0
}

artopt_bg_dexopt() {
    if ! artopt_put "$artopt_stamp" "$artopt_now"; then
        artopt_log w "Cannot record the background dexopt attempt; stopping"
        return 1
    fi
    artopt_log i "Running the ART background dexopt job"
    cmd package bg-dexopt-job > "$artopt_out" 2>&1 &
    job_pid=$!
    while kill -0 "$job_pid" 2>/dev/null; do
        sleep 30 || break
        kill -0 "$job_pid" 2>/dev/null || break
        if ! artopt_home_on_top; then
            artopt_log i "HomePanel left the foreground; cancelling the background dexopt job"
            cmd package bg-dexopt-job --cancel >/dev/null 2>&1
            break
        fi
    done
    wait "$job_pid"
    job_rc=$?
    job_last="$(tail -n 1 "$artopt_out" 2>/dev/null)"
    case "$job_rc:$job_last" in
        "0:Job finished"*) artopt_log i "Background dexopt job finished" ;;
        *) artopt_log w "Background dexopt job ended (exit $job_rc): $job_last" ;;
    esac
    return 0
}

artopt_main() {
    set +e
    set -f
    artopt_boot="$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)"
    artopt_me="$$ ${artopt_boot:-unknown}"
    set -- $(cat "$artopt_pid" 2>/dev/null)
    if [ "$#" -eq 2 ] && [ "$2" = "${artopt_boot:-unknown}" ] && [ "$1" != "$$" ]; then
        case "$1" in
            ''|*[!0-9]*) ;;
            *) kill -0 "$1" 2>/dev/null && return 0 ;;
        esac
    fi
    artopt_put "$artopt_pid" "$artopt_me" || return 0
    renice -n 19 $$ >/dev/null 2>&1
    cmd package bg-dexopt-job --cancel >/dev/null 2>&1
    artopt_log i "Started; first check in 15 min"
    sleep 900 || return 0
    own_pending=1
    while [ "$(cat "$artopt_pid" 2>/dev/null)" = "$artopt_me" ]; do
        daily_due=0
        artopt_daily_due && daily_due=1
        if { [ "$own_pending" = 1 ] || [ "$daily_due" = 1 ]; } && artopt_home_on_top; then
            if ! artopt_limit_dex2oat; then
                artopt_log w "Cannot limit dex2oat to CPUs 2-3 with 2 threads; stopping"
                return 0
            fi
            if [ "$own_pending" = 1 ]; then
                own_pending=0
                artopt_compile_own
            fi
            if [ "$daily_due" = 1 ] && artopt_home_on_top; then
                artopt_bg_dexopt || return 0
            fi
        fi
        sleep 600 || return 0
    done
    artopt_log i "Pid file no longer names this helper; stopping"
    return 0
}

case "${1:-}" in
    --configure-remote) configure_remote_defaults; exit $? ;;
    --artopt) artopt_main; exit 0 ;;
    -r)
        if [ -f "$remote_stamp" ]; then configure_remote_defaults; fi
        exit 0 ;;
esac

evict_prev_seen=""
evict_cached_heavy_media() {
    bg_pids="$(pidof net.laftel.tvapp.gts org.smarttube.stable com.navercorp.game.android.community kr.co.afreecatv.atv org.ct1105.homebrowser.tv com.metrolist.music 2>/dev/null || true)"
    if [ -z "$bg_pids" ]; then
        evict_prev_seen=""
        return 0
    fi
    [ -r /dev/cpuset/top-app/cgroup.procs ] || return 0

    top_evict_list=""
    while IFS= read -r tpid; do
        [ -n "$tpid" ] && [ -r "/proc/$tpid/cmdline" ] || continue
        tcmd="$(tr '\0' ' ' < "/proc/$tpid/cmdline" 2>/dev/null || true)"
        case "$tcmd" in
            org.ct1105.homepanel.tv*)
                top_evict_list="net.laftel.tvapp.gts org.smarttube.stable com.navercorp.game.android.community kr.co.afreecatv.atv org.ct1105.homebrowser.tv"
                break ;;
            net.laftel.tvapp.gts*)
                top_evict_list="org.smarttube.stable com.navercorp.game.android.community kr.co.afreecatv.atv com.metrolist.music org.ct1105.homebrowser.tv"
                break ;;
            org.smarttube.stable*)
                top_evict_list="net.laftel.tvapp.gts com.navercorp.game.android.community kr.co.afreecatv.atv com.metrolist.music org.ct1105.homebrowser.tv"
                break ;;
            com.navercorp.game.android.community*)
                top_evict_list="net.laftel.tvapp.gts org.smarttube.stable kr.co.afreecatv.atv com.metrolist.music org.ct1105.homebrowser.tv"
                break ;;
            kr.co.afreecatv.atv*)
                top_evict_list="net.laftel.tvapp.gts org.smarttube.stable com.navercorp.game.android.community com.metrolist.music org.ct1105.homebrowser.tv"
                break ;;
            com.metrolist.music*)
                top_evict_list="net.laftel.tvapp.gts org.smarttube.stable com.navercorp.game.android.community kr.co.afreecatv.atv org.ct1105.homebrowser.tv"
                break ;;
        esac
    done < /dev/cpuset/top-app/cgroup.procs

    if [ -z "$top_evict_list" ]; then
        evict_prev_seen=""
        return 0
    fi
    next_seen=" "
    for ev_pkg in $top_evict_list; do
        ev_pid="$(pidof "$ev_pkg" 2>/dev/null || true)"
        [ -n "$ev_pid" ] || continue
        first_pid="${ev_pid%% *}"
        adj="$(cat "/proc/$first_pid/oom_score_adj" 2>/dev/null || echo 0)"
        case "$adj" in
            ''|*[!0-9-]*) adj=0 ;;
        esac
        if [ "$adj" -ge 700 ]; then
            case "$evict_prev_seen" in
                *" $ev_pkg:$first_pid "*)
                    am force-stop "$ev_pkg" >/dev/null 2>&1 || true
                    ;;
                *)
                    next_seen="$next_seen$ev_pkg:$first_pid "
                    ;;
            esac
        fi
    done
    evict_prev_seen="$next_seen"
}

cur_power_profile=""
sync_idle_power_profile() {
    want_profile="active"
    if [ -f /data/user_de/0/org.ct1105.homepanel.tv/files/idle_power_state ] &&
       [ -r /dev/cpuset/top-app/cgroup.procs ]; then
        while IFS= read -r tpid; do
            [ -n "$tpid" ] && [ -r "/proc/$tpid/cmdline" ] || continue
            tcmd="$(tr '\0' ' ' < "/proc/$tpid/cmdline" 2>/dev/null || true)"
            case "$tcmd" in
                org.ct1105.homepanel.tv*)
                    want_profile="idle"
                    break ;;
            esac
        done < /dev/cpuset/top-app/cgroup.procs
    fi
    [ "$want_profile" != "$cur_power_profile" ] || return 0
    if [ "$want_profile" = "idle" ]; then
        for pol in /sys/devices/system/cpu/cpufreq/policy*; do
            [ -w "$pol/scaling_min_freq" ] && printf '400000\n' > "$pol/scaling_min_freq" 2>/dev/null || true
            [ -w "$pol/scaling_max_freq" ] && printf '800000\n' > "$pol/scaling_max_freq" 2>/dev/null || true
        done
        for df_dir in /sys/devices/platform/soc@f0000000/f9200000.gpu/devfreq/*; do
            [ -w "$df_dir/min_freq" ] && printf '200000000\n' > "$df_dir/min_freq" 2>/dev/null || true
            [ -w "$df_dir/max_freq" ] && printf '200000000\n' > "$df_dir/max_freq" 2>/dev/null || true
        done
        log_info "Applied standby power profile (CPU 400-800 MHz, GPU 200 MHz)"
    else
        for pol in /sys/devices/system/cpu/cpufreq/policy*; do
            [ -w "$pol/scaling_max_freq" ] && printf '1596000\n' > "$pol/scaling_max_freq" 2>/dev/null || true
            [ -w "$pol/scaling_min_freq" ] && printf '800000\n' > "$pol/scaling_min_freq" 2>/dev/null || true
        done
        for df_dir in /sys/devices/platform/soc@f0000000/f9200000.gpu/devfreq/*; do
            [ -w "$df_dir/max_freq" ] && printf '500000000\n' > "$df_dir/max_freq" 2>/dev/null || true
            [ -w "$df_dir/min_freq" ] && printf '400000000\n' > "$df_dir/min_freq" 2>/dev/null || true
        done
        log_info "Restored active power profile (CPU 800-1596 MHz, GPU 400-500 MHz)"
    fi
    cur_power_profile="$want_profile"
}

run_widevine_or_sleep() {
    has_wv=0
    if [ -x "$wv_bin" ] || [ -x "$wv_dir/bin/hw/android.hardware.drm-service.widevine" ]; then
        mkdir -p /data/vendor/mediadrm "$wv_dir/bin/hw" 2>/dev/null || true
        if [ ! -x "$wv_dir/bin/hw/android.hardware.drm-service.widevine" ] && [ -x "$wv_bin" ]; then
            cp -f "$wv_bin" "$wv_dir/bin/hw/android.hardware.drm-service.widevine" 2>/dev/null || true
            chmod 0755 "$wv_dir/bin/hw/android.hardware.drm-service.widevine" 2>/dev/null || true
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
    while :; do
        if [ "$has_wv" = 1 ] && ! pidof android.hardware.drm-service.widevine >/dev/null 2>&1; then
            log_info "Starting 32-bit Widevine L3 AIDL DRM service (IDrmFactory/widevine)"
            nsenter -t 1 -m -- touch /apex/apex-info-list.xml 2>/dev/null ||
                touch /apex/apex-info-list.xml 2>/dev/null || true
            LD_LIBRARY_PATH="$wv_lib:/system/lib" "$wv_apex_bin" </dev/null >/dev/null 2>&1 &
        fi
        evict_cached_heavy_media
        sync_idle_power_profile
        sleep 2
    done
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

# Performance CPU governor (1.596 GHz) & 1 MiB USB read-ahead for fast app installs
for gov in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor /sys/devices/system/cpu/cpufreq/policy*/scaling_governor; do
    [ -w "$gov" ] && printf 'performance\n' > "$gov" 2>/dev/null || true
done
for ra in /sys/block/sda/queue/read_ahead_kb /sys/block/sdb/queue/read_ahead_kb; do
    [ -w "$ra" ] && printf '1024\n' > "$ra" 2>/dev/null || true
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
    if ! apk_sum="$(cksum < "$apk_path")"; then
        log_warn "Cannot checksum $pkg_name; retrying at next service start"
        return 0
    fi
    set -- $apk_sum
    [ "$#" -eq 2 ] || return 0
    sig="$1-$2"
    cur="$(cat "$stamp_path" 2>/dev/null || true)"
    if [ "$cur" = "$sig" ] && pm path "$pkg_name" >/dev/null 2>&1; then
        return 0
    fi
    log_info "Updating $pkg_name ($sig)"
    install_opts=""
    if [ -d /dev/socket ] && [ "$pkg_name" = "com.metrolist.music" ]; then
        install_opts="--abi armeabi-v7a"
    fi
    if ! pm install -r -g $install_opts "$apk_path" >/dev/null 2>&1; then
        log_warn "Install failed for $pkg_name; retrying at next service start"
        return 0
    fi
    if [ -d /dev/socket ]; then
        cmd package compile -m speed-profile "$pkg_name" >/dev/null 2>&1 || true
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
    if ! apk_sum="$(cksum < "$split_dir/base.apk")"; then
        return 0
    fi
    set -- $apk_sum
    [ "$#" -eq 2 ] || return 0
    sig="$1-$2"
    cur="$(cat "$stamp_path" 2>/dev/null || true)"
    if [ "$cur" = "$sig" ] && pm path "$pkg_name" >/dev/null 2>&1; then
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
        cmd package compile -m speed-profile "$pkg_name" >/dev/null 2>&1 || true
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

# Install curated TV media apps: SmartTube (YouTube), Laftel TV, CHZZK TV, SOOP TV, and Metrolist (YouTube Music)
install_if_changed "org.smarttube.stable" "$smarttube_apk" "$smarttube_stamp"
install_splits_if_changed "net.laftel.tvapp.gts" "$laftel_dir" "$laftel_stamp"
install_splits_if_changed "com.navercorp.game.android.community" "$chzzk_dir" "$chzzk_stamp"
install_splits_if_changed "kr.co.afreecatv.atv" "$soop_dir" "$soop_stamp"
install_if_changed "com.metrolist.music" "$metrolist_apk" "$metrolist_stamp"

# Auto-install user drag-and-drop APKs & Split-APK folders from FAT32 APKS/ directory on USB (sda1 / sdb1)
install_usb_fat_apks() {
    usb_stamp_dir="$patches/.usb_apk_stamps"
    mkdir -p "$usb_stamp_dir" 2>/dev/null || return 0
    apk_fat_mnt=/dev/.ct1105_apkfat
    for fat_dev in /dev/block/sda1 /dev/sda1 /dev/block/sdb1 /dev/sdb1; do
        [ -b "$fat_dev" ] || continue
        mkdir -p "$apk_fat_mnt" 2>/dev/null || continue
        if ! mount -t vfat -o ro,shortname=mixed,utf8 "$fat_dev" "$apk_fat_mnt" >/dev/null 2>&1; then
            rmdir "$apk_fat_mnt" 2>/dev/null || true
            continue
        fi
        for apk_root in "$apk_fat_mnt/APKS" "$apk_fat_mnt/apks"; do
            [ -d "$apk_root" ] || continue
            # 1) Single .apk files placed directly in APKS/
            for single_apk in "$apk_root"/*.apk "$apk_root"/*.APK; do
                [ -r "$single_apk" ] || continue
                base_n="$(basename "$single_apk")"
                case "$base_n" in ._*|.*) continue ;; esac
                safe_n="$(printf '%s' "$base_n" | tr -c 'A-Za-z0-9_.-' '_')"
                stamp_f="$usb_stamp_dir/file_${safe_n}.stamp"
                apk_sum="$(cksum < "$single_apk" 2>/dev/null || true)"
                [ -n "$apk_sum" ] || continue
                set -- $apk_sum
                [ "$#" -eq 2 ] || continue
                sig="$1-$2"
                if [ "$(cat "$stamp_f" 2>/dev/null || true)" = "$sig" ]; then
                    continue
                fi
                log_info "Auto-installing USB FAT32 APK: $base_n ($sig)"
                if pm install -r -g "$single_apk" >/dev/null 2>&1 ||
                   pm install -r -g --abi armeabi-v7a "$single_apk" >/dev/null 2>&1; then
                    printf '%s\n' "$sig" > "$stamp_f" 2>/dev/null || true
                    chmod 0644 "$stamp_f" 2>/dev/null || true
                    installed_any=1
                else
                    log_warn "USB FAT32 APK install failed for $base_n"
                fi
            done
            # 2) Subdirectories containing split APKs (e.g. APKS/chzzk_tv/*.apk)
            for split_sub in "$apk_root"/*; do
                [ -d "$split_sub" ] || continue
                sub_n="$(basename "$split_sub")"
                case "$sub_n" in ._*|.*) continue ;; esac
                has_split=0
                sig_acc=""
                for sp_f in "$split_sub"/*.apk "$split_sub"/*.APK; do
                    [ -r "$sp_f" ] || continue
                    sp_bn="$(basename "$sp_f")"
                    case "$sp_bn" in ._*|.*) continue ;; esac
                    sp_sum="$(cksum < "$sp_f" 2>/dev/null || true)"
                    [ -n "$sp_sum" ] || continue
                    set -- $sp_sum
                    sig_acc="${sig_acc}${sp_bn}:$1-$2;"
                    has_split=1
                done
                [ "$has_split" -eq 1 ] || continue
                safe_sub="$(printf '%s' "$sub_n" | tr -c 'A-Za-z0-9_.-' '_')"
                stamp_d="$usb_stamp_dir/dir_${safe_sub}.stamp"
                if [ "$(cat "$stamp_d" 2>/dev/null || true)" = "$sig_acc" ]; then
                    continue
                fi
                log_info "Auto-installing USB FAT32 split APK bundle: $sub_n"
                create_out="$(pm install-create -r -g 2>/dev/null || true)"
                sid="$(printf '%s\n' "$create_out" | sed -n 's/.*\[\([0-9][0-9]*\)\].*/\1/p' | head -n 1)"
                [ -n "$sid" ] || continue
                w_ok=1
                s_idx=0
                for sp_f in "$split_sub"/*.apk "$split_sub"/*.APK; do
                    [ -r "$sp_f" ] || continue
                    sp_bn="$(basename "$sp_f")"
                    case "$sp_bn" in ._*|.*) continue ;; esac
                    sz="$(stat -c %s "$sp_f" 2>/dev/null || wc -c < "$sp_f" | tr -d '[:space:]')"
                    if ! pm install-write -S "$sz" "$sid" "split_${s_idx}.apk" - < "$sp_f" >/dev/null 2>&1; then
                        w_ok=0
                        break
                    fi
                    s_idx=$((s_idx + 1))
                done
                if [ "$w_ok" -eq 1 ] && pm install-commit "$sid" >/dev/null 2>&1; then
                    printf '%s\n' "$sig_acc" > "$stamp_d" 2>/dev/null || true
                    chmod 0644 "$stamp_d" 2>/dev/null || true
                    installed_any=1
                else
                    pm install-abandon "$sid" >/dev/null 2>&1 || true
                    log_warn "USB FAT32 split APK install failed for $sub_n"
                fi
            done
        done
        umount "$apk_fat_mnt" >/dev/null 2>&1 || true
        rmdir "$apk_fat_mnt" 2>/dev/null || true
    done
}
install_usb_fat_apks

# Remove deprecated voice recognition packages, overlays, & large unused model files on upgrade
if [ "$(cat "$voice_removed_stamp" 2>/dev/null || true)" != v2 ]; then
    cmd overlay disable --user 0 org.ct1105.systemui.voicechip >/dev/null 2>&1 || true
    pm disable-user --user 0 org.ct1105.systemui.voicechip >/dev/null 2>&1 || true
    pm uninstall --user 0 org.ct1105.systemui.voicechip >/dev/null 2>&1 || true
    pm uninstall org.ct1105.systemui.voicechip >/dev/null 2>&1 || true
    am force-stop org.ct1105.voice.tv >/dev/null 2>&1 || true
    pm disable-user --user 0 org.ct1105.voice.tv >/dev/null 2>&1 || true
    pm uninstall --user 0 org.ct1105.voice.tv >/dev/null 2>&1 || true
    pm uninstall org.ct1105.voice.tv >/dev/null 2>&1 || true
    cmd role remove-role-holder --user 0 android.app.role.ASSISTANT org.ct1105.homepanel.tv >/dev/null 2>&1 || true
    settings delete secure voice_recognition_service >/dev/null 2>&1 || true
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
    device_config delete activity_manager max_cached_processes >/dev/null 2>&1 || true
    device_config put activity_manager max_phantom_processes 16 >/dev/null 2>&1 || true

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
svc power stayon true >/dev/null 2>&1 || true

pm enable com.android.bluetooth >/dev/null 2>&1 || true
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
        com.android.sdksandbox \
        com.android.healthconnect.controller \
        com.android.health.connect.backuprestore \
        com.android.rkpdapp \
        com.android.managedprovisioning \
        com.android.photopicker \
        com.android.statementservice \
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
    setprop persist.adb.tcp.port 5555 2>/dev/null || true
    if [ "$(getprop service.adb.tcp.port 2>/dev/null)" != 5555 ]; then
        setprop service.adb.tcp.port 5555 2>/dev/null || true
    fi
    if [ "$(getprop init.svc.adbd 2>/dev/null)" != running ]; then
        setprop ctl.start adbd 2>/dev/null || true
    fi
fi

# Switch post-boot steady-state CPU/GPU profile: responsive 800-1596 MHz schedutil + 400-500 MHz GPU floor with runtime PM always-on
# (prevents Hi3798CV200 0xf9200000 AXI clock-gate bus hang under thermal devfreq polling).
if [ "$(getprop sys.boot_completed 2>/dev/null)" = 1 ]; then
    for pol in /sys/devices/system/cpu/cpufreq/policy*; do
        if [ -r "$pol/scaling_available_governors" ] && [ -w "$pol/scaling_governor" ] &&
           grep -qw schedutil "$pol/scaling_available_governors" 2>/dev/null; then
            printf 'schedutil\n' > "$pol/scaling_governor" 2>/dev/null || true
        fi
        [ -w "$pol/scaling_min_freq" ] && printf '800000\n' > "$pol/scaling_min_freq" 2>/dev/null || true
        [ -w "$pol/scaling_max_freq" ] && printf '1596000\n' > "$pol/scaling_max_freq" 2>/dev/null || true
        [ -w "$pol/schedutil/rate_limit_us" ] && printf '500\n' > "$pol/schedutil/rate_limit_us" 2>/dev/null || true
        [ -w "$pol/schedutil/up_rate_limit_us" ] && printf '500\n' > "$pol/schedutil/up_rate_limit_us" 2>/dev/null || true
    done
    for df_gov in /sys/devices/platform/soc@f0000000/f9200000.gpu/devfreq/*/governor; do
        [ -w "$df_gov" ] && printf 'performance\n' > "$df_gov" 2>/dev/null || true
    done
    for df_min in /sys/devices/platform/soc@f0000000/f9200000.gpu/devfreq/*/min_freq; do
        [ -w "$df_min" ] && printf '400000000\n' > "$df_min" 2>/dev/null || true
    done
    for df_max in /sys/devices/platform/soc@f0000000/f9200000.gpu/devfreq/*/max_freq; do
        [ -w "$df_max" ] && printf '500000000\n' > "$df_max" 2>/dev/null || true
    done
    if [ -w /sys/devices/platform/soc@f0000000/f9200000.gpu/power/control ]; then
        printf 'on\n' > /sys/devices/platform/soc@f0000000/f9200000.gpu/power/control 2>/dev/null || true
    fi
fi

if [ -d /dev/socket ]; then
    if [ "$(getprop persist.ct1105.vdp.overlay.force)" = "true" ]; then
        setprop persist.ct1105.vdp.overlay true 2>/dev/null || true
    else
        setprop persist.ct1105.vdp.overlay false 2>/dev/null || true
    fi
    [ -w /proc/sys/vm/swappiness ] && printf '40\n' > /proc/sys/vm/swappiness 2>/dev/null || true
    [ -w /sys/kernel/mm/lru_gen/enabled ] && printf 'y\n' > /sys/kernel/mm/lru_gen/enabled 2>/dev/null || true
    [ -w /sys/kernel/mm/lru_gen/min_ttl_ms ] && printf '1000\n' > /sys/kernel/mm/lru_gen/min_ttl_ms 2>/dev/null || true
    cmd device_config put activity_manager max_cached_processes 6 >/dev/null 2>&1 || true
    settings put global activity_manager_constants max_cached_processes=6 >/dev/null 2>&1 || true
    for unused_svc in cameraserver traced traced_probes incidentd; do
        setprop ctl.stop "$unused_svc" 2>/dev/null || true
    done
    if pm path org.ct1105.homepanel.tv >/dev/null 2>&1; then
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
    fi
    for pname in surfaceflinger android.hardware.graphics.composer3-service.ranchu c2_hal; do
        disp_pid="$(pidof "$pname" 2>/dev/null || true)"
        if [ -n "$disp_pid" ]; then
            for tid_dir in /proc/$disp_pid/task/*; do
                [ -e "$tid_dir" ] || continue
                tid="${tid_dir##*/}"
                [ -w /dev/cpuset/foreground/tasks ] && printf '%s\n' "$tid" > /dev/cpuset/foreground/tasks 2>/dev/null || true
                renice -n -8 -p "$tid" >/dev/null 2>&1 || true
            done
        fi
    done
    for vp_file in /data/data/org.smarttube.stable/files/app_prefs/video_player_data \
                   /data/data/org.smarttube.stable/files/app_prefs/*_video_player_data; do
        [ -f "$vp_file" ] || continue
        if grep -q 'vp9,3840,2160' "$vp_file" 2>/dev/null; then
            vp_uid="$(stat -c %u:%g "$vp_file" 2>/dev/null || true)"
            sed -e 's/0,0,null,vp9,3840,2160,60\.0,null,false,-1,false/0,0,null,vp9,1280,720,30.0,null,false,-1,false/g' \
                -e 's/1,1,null,ac-3,-1,-1,-1\.0,null,false,-1,false/1,1,null,mp4a,-1,-1,-1.0,null,false,-1,false/g' \
                "$vp_file" > "$vp_file.tmp" &&
                { [ -n "$vp_uid" ] && chown "$vp_uid" "$vp_file.tmp" 2>/dev/null || true; } &&
                chmod 0600 "$vp_file.tmp" 2>/dev/null &&
                mv -f "$vp_file.tmp" "$vp_file" 2>/dev/null || rm -f "$vp_file.tmp" 2>/dev/null || true
        fi
    done
fi

if [ -r "$0" ] && [ "$(getprop sys.boot_completed 2>/dev/null)" = 1 ]; then
    (sh "$0" --artopt </dev/null >/dev/null 2>&1 &) || true
fi

if [ -d /dev/socket ]; then
    : > /dev/.ct1105_voice_boot_done 2>/dev/null || true
    run_widevine_or_sleep
fi
exit 0
