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
