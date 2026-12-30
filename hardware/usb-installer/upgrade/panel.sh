# Deploy the read-only system copies on reset and on data-preserving upgrades.
# Copy the launcher last. A failed update is retried without running a partial set.
sync_panel_helpers() (
    src=/system/etc/ct1105
    dst=/data/local/ct1105-panel
    [ ! -L "$dst" ] || exit 1
    if [ ! -e "$dst" ]; then
        mkdir -m 0755 "$dst" || exit 1
    fi
    [ -d "$dst" ] && [ "$(stat -c %u:%g:%a "$dst")" = 0:0:755 ] || exit 1
    for name in ct1105_hdmid ct1105_lcd_clock ct1105_usb_music ct1105_pqd ct1105_qbsd ct1105_ir ct1105_ird ntfs3.ko ct1105_cpu21.sh start.sh; do
        file=$src/$name
        target=$dst/$name
        mode=755
        [ "$name" != ntfs3.ko ] || mode=600
        [ -s "$file" ] && [ ! -L "$file" ] && [ ! -L "$target" ] || exit 1
        if [ -e "$target" ]; then
            [ -f "$target" ] || exit 1
            if [ "$(stat -c %u:%g:%a "$target")" = "0:0:$mode" ] &&
               cmp -s "$file" "$target"; then
                continue
            fi
        fi
        tmp=$(mktemp "$dst/.update.XXXXXX") || exit 1
        trap 'rm -f "$tmp"' EXIT
        cat "$file" > "$tmp" && cmp -s "$file" "$tmp" &&
            chown 0:0 "$tmp" && chmod "$mode" "$tmp" && mv -f "$tmp" "$target" || exit 1
        trap - EXIT
    done
    exit 0
)
