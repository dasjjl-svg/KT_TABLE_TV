#!/usr/bin/env bash
# Build the manual speaker CLI with the Android r30 NDK, including libc for a 32-bit Android userspace.
set -euo pipefail

output=${1:?Usage: build_ct1105_amp_ctl.sh OUTPUT}
source_dir=$(cd "$(dirname "$0")" && pwd)
project=$(cd "$source_dir/../../../../../.." && pwd)
ndk=${ANDROID_NDK_HOME:-${ANDROID_NDK_ROOT:-"$project/hardware/tooling/android/android-ndk-r30"}}
host=$(uname -s | tr '[:upper:]' '[:lower:]')
compiler="$ndk/toolchains/llvm/prebuilt/$host-x86_64/bin/aarch64-linux-android36-clang"

mkdir -p "$(dirname "$output")"
temporary=$(mktemp "$output.XXXXXX")
trap 'rm -f "$temporary"' EXIT
"$compiler" -std=gnu11 -Oz -Wall -Wextra -Werror -static -Wl,--gc-sections,--build-id=sha1,-s \
    "$source_dir/tools/ct1105_amp_ctl.c" "$source_dir/../experimental-aiao-amp/amp_core.c" -o "$temporary"
chmod 0755 "$temporary"
mv -f "$temporary" "$output"
