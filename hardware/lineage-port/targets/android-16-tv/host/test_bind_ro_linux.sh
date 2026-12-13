#!/bin/sh
# Run ONLY in a disposable Linux mount namespace, e.g. sudo unshare -m --fork sh THIS HELPER.
# This tests a temporary ext4 loop file, not the CT1105 device or its /data.
set -eu
[ "$(uname -s)" = Linux ] || { echo 'Linux required' >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo 'Root inside an isolated namespace required' >&2; exit 2; }
[ "$(readlink /proc/self/ns/mnt)" != "$(readlink /proc/1/ns/mnt)" ] || {
    echo 'Refusing to test in the guest initial mount namespace' >&2; exit 2;
}
[ "$#" = 1 ] && [ -x "$1" ] || { echo 'Provide compiled AArch64 bind_ro' >&2; exit 2; }
helper=$1
mount --make-rprivate /
test_dir=$(mktemp -d /tmp/ct1105-bind-ro.XXXXXX)
cleanup() {
    umount "$test_dir/target-a" 2>/dev/null || :
    umount "$test_dir/target-b" 2>/dev/null || :
    umount "$test_dir/data" 2>/dev/null || :
    rm -rf "$test_dir"
}
trap cleanup EXIT HUP INT TERM
mkdir "$test_dir/data"
truncate -s 32M "$test_dir/data.ext4"
mkfs.ext4 -q -F "$test_dir/data.ext4"
mount -o loop,rw "$test_dir/data.ext4" "$test_dir/data"
printf 'source-a\n' > "$test_dir/data/a"
printf 'source-b\n' > "$test_dir/data/b"
: > "$test_dir/target-a"
: > "$test_dir/target-b"
"$helper" "$test_dir/data/a" "$test_dir/target-a" "$test_dir/data"
"$helper" "$test_dir/data/b" "$test_dir/target-b" "$test_dir/data"
cmp "$test_dir/data/a" "$test_dir/target-a"
cmp "$test_dir/data/b" "$test_dir/target-b"
for target in "$test_dir/target-a" "$test_dir/target-b"; do
    if (printf 'must-fail\n' >> "$target") 2>/dev/null; then
        echo 'FAIL: bind target accepted a write' >&2; exit 1
    fi
done
printf 'still-writable\n' >> "$test_dir/data/a"
printf 'new-file\n' > "$test_dir/data/write-probe"
cmp "$test_dir/data/a" "$test_dir/target-a"
awk -v root="$test_dir" 'index($5,root)==1 {print}' /proc/self/mountinfo
echo "PASS: Linux $(uname -r) $(uname -m); two file binds ro, ext4 source rw, contents match"
