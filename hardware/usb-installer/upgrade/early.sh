# Embedded in display_prepare.sh before the optional owner key import.
# Remove only the exact line that v1.0.x bundled, once. An owner can still
# authorize the same host later. Never log or embed the original key.
clean_previous_authorization() (
    dir=/data/misc/adb
    keys=$dir/adb_keys
    marker=/data/system/ct1105-adb-migrated-110
    [ ! -e "$marker" ] || exit 0
    if [ -s "$keys" ]; then
        [ -f "$keys" ] && [ ! -L "$keys" ] || exit 1
        umask 077
        before=$(sha256sum < "$keys") || exit 1
        tmp=$(mktemp "$dir/.ct1105.XXXXXX") || exit 1
        trap 'rm -f "$tmp"' EXIT
        changed=0
        while IFS= read -r line || [ -n "$line" ]; do
            fingerprint=$(printf %s "$line" | sha256sum) || exit 1
            case "$fingerprint" in
                ddda87d467a79f322c84a173aac64e903d60d3f68012acb113bcf15b006c70da\ *)
                    changed=1 ;;
                *) printf '%s\n' "$line" >> "$tmp" || exit 1 ;;
            esac
        done < "$keys" || exit 1
        if [ "$changed" = 1 ]; then
            chown 1000:2000 "$tmp" && chmod 0640 "$tmp" &&
                chcon u:object_r:adb_keys_file:s0 "$tmp" || exit 1
            [ "$(sha256sum < "$keys")" = "$before" ] || exit 1
            mv -f "$tmp" "$keys" || exit 1
        fi
    fi
    (umask 077 && : > "$marker")
)
clean_previous_authorization || echo '<4>[ct1105] ADB migration pending' > "$kmsg"

# Keep-data installs do not unpack userdata. Stage the same Mesa driver
# there before the existing display code applies permissions and labels.
refresh_panel_driver() (
    src=/system/etc/ct1105/libgallium_dri.so
    dst="$patches/mesa_vendor_lib/libgallium_dri.so"
    [ -f "$src" ] && [ -d "$patches/mesa_vendor_lib" ] || exit 0
    cmp -s "$src" "$dst" && exit 0
    tmp=$(mktemp "$patches/mesa_vendor_lib/.dri.XXXXXX") || exit 1
    trap 'rm -f "$tmp"' EXIT
    cat "$src" > "$tmp" && cmp -s "$tmp" "$src" &&
        chmod 0644 "$tmp" && mv -f "$tmp" "$dst" || exit 1
)
refresh_panel_driver || echo '<4>[ct1105] Mesa update pending' > "$kmsg"
