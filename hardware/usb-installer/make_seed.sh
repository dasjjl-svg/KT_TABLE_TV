#!/system/bin/sh
# Make the userdata, metadata and cache packs for an install that resets the TV.
#
# Runs as root on a CT1105-SB that already runs this system:
#
#   sh make_seed.sh INSTALLER OUTPUT_DIRECTORY
#
# INSTALLER is the installer binary from build.sh (its --pack mode is used). The work files go in
# OUTPUT_DIRECTORY, which must be on /data and have about 300 MB free; only the three .pack files
# stay. Nothing outside OUTPUT_DIRECTORY is written.
#
# The userdata pack holds a copy of /data/local/tmp, where this system keeps its display, Wi-Fi and
# Bluetooth drivers and its boot scripts, and an empty /cache. Left out on purpose:
#   - hidden marker files, so the first boot installs the bundled apps again
#   - ct1105_panel_config.json and adb_keys, which belong to the owner of this TV
#   - the developer adb key that display_prepare.sh would otherwise register on every TV
set -u

[ $# -eq 2 ] || { echo "usage: make_seed.sh INSTALLER OUTPUT_DIRECTORY" >&2; exit 2; }
installer=$1
out=$2
source=/data/local/tmp
mount_point=$out/seed-mount

die() {
	echo "make_seed: $*" >&2
	umount "$mount_point" 2>/dev/null
	rm -rf "$mount_point" "$out"/*.seed-image
	exit 1
}

[ -x "$installer" ] || die "$installer is not executable"
mkdir -p "$out" "$mount_point" || die "cannot create $out"

# make_image PARTITION LABEL: an empty ext4 exactly as large as the partition. Sizes are passed in
# KiB and blocks because this shell computes in 32 bits.
make_image() {
	sectors=$(cat "/sys/class/block/$1/size") || die "no partition $1"
	rm -f "$out/$2.seed-image"
	truncate -s "$((sectors / 2))K" "$out/$2.seed-image" || die "truncate $2"
	mke2fs -q -t ext4 -F -b 4096 -L "$2" -E lazy_itable_init=1,lazy_journal_init=1 \
		"$out/$2.seed-image" "$((sectors / 8))" 2>/dev/null || die "mke2fs $2"
}

pack() {
	e2fsck -fn "$out/$1.seed-image" >/dev/null 2>&1 || die "$1 does not pass e2fsck"
	"$installer" --pack "$out/$1.seed-image" "$out/$2.pack" || die "pack $2"
	rm -f "$out/$1.seed-image"
	chmod 644 "$out/$2.pack"
}

make_image mmcblk0p14 CT1105_META_V6
pack CT1105_META_V6 tmpdata
make_image mmcblk0p18 CT1105_CACHE
pack CT1105_CACHE cache

make_image mmcblk0p19 CT1105_DATA_V6
mount -t ext4 -o loop "$out/CT1105_DATA_V6.seed-image" "$mount_point" || die "mount"

# /cache is a link to /data/cache. Without the directory the first boot fails its mount step and
# never starts the main services.
mkdir "$mount_point/cache" || die "mkdir cache"
chown system:cache "$mount_point/cache"
chmod 0770 "$mount_point/cache"
chcon u:object_r:cache_file:s0 "$mount_point/cache" || die "label cache"

mkdir -p "$mount_point/local/tmp" || die "mkdir local/tmp"
chown root:root "$mount_point/local"
chmod 0751 "$mount_point/local"
chcon u:object_r:system_data_file:s0 "$mount_point/local"
chown shell:shell "$mount_point/local/tmp"
chmod 0771 "$mount_point/local/tmp"
chcon u:object_r:shell_data_file:s0 "$mount_point/local/tmp"

# Drops the block of display_prepare.sh that registers the developer's adb key. An owner can still
# put keys in /data/local/tmp/adb_keys, which the next block of that script reads.
drop_adb_key='/^# Ensure authorized developer ADB key/,/^# Seed optional user-provided ADB/{/^# Seed optional user-provided ADB/!d}'

cd "$source" || die "no $source"
for name in *; do
	case "$name" in
	ct1105_panel_config.json | adb_keys) continue ;;
	*.png | *.ppm | *.txt | st_*.xml | dalvik-cache | webview-command-line) continue ;;
	esac
	case "$out/" in "$source/$name"/*) continue ;; esac
	[ "$source/$name" = "$installer" ] && continue
	case "$name" in
	display_*prepare*.sh)
		# Filtered on the way in: text removed after the copy would stay in the freed blocks.
		sed "$drop_adb_key" "$name" >"$mount_point/local/tmp/$name" || die "copy $name"
		chown root:shell "$mount_point/local/tmp/$name"
		chmod 0755 "$mount_point/local/tmp/$name"
		chcon u:object_r:shell_data_file:s0 "$mount_point/local/tmp/$name"
		continue
		;;
	esac
	cp -a --preserve=all "$name" "$mount_point/local/tmp/" || die "copy $name"
done
cd /

script=$mount_point/local/tmp/display_prepare.sh
[ -f "$script" ] || die "no display_prepare.sh in $source"
grep -q dev_adb_pubkey "$script" && die "display_prepare.sh still holds an adb key"
sh -n "$script" || die "display_prepare.sh no longer parses"
for copy in "$mount_point"/local/tmp/display_*prepare*.sh; do
	grep -q dev_adb_pubkey "$copy" && die "$copy holds an adb key"
done

echo "seed: $(find "$mount_point/local/tmp" -type f | wc -l) files, $(du -sm "$mount_point/local/tmp" | cut -f1) MB"
sync
umount "$mount_point" || die "umount"
rmdir "$mount_point"
pack CT1105_DATA_V6 userdata
grep -q -a -e dev_adb_pubkey -e deviceToken "$out/userdata.pack" && die "userdata.pack holds a key or a token"
sha256sum "$out"/tmpdata.pack "$out"/cache.pack "$out"/userdata.pack
