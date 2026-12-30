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
        '#35-bt2-w8-lcd-pq-qbs '*|'#35-lcd-c03-qbs7-r7 '*|'#51x1-ir4-lk3-cpu26ro '*) ;;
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
