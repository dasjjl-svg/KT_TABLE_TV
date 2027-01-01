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
