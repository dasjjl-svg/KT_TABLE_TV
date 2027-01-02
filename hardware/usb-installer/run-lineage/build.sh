#!/usr/bin/env bash
# Build run-lineage as one static AArch64 executable (/ct1105/run-lineage in the ramdisk of the USB boot image).
#   ANDROID_NDK_HOME=... ./build.sh OUTPUT_DIRECTORY
set -euo pipefail
if [[ $# != 1 ]]; then
  echo "Usage: ANDROID_NDK_HOME=... $0 OUTPUT_DIRECTORY" >&2
  exit 2
fi
src=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
: "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to an Android NDK (r30 was used)}"
tools=("$ANDROID_NDK_HOME"/toolchains/llvm/prebuilt/*/bin)
cc="${tools[0]}/aarch64-linux-android31-clang"
[[ -x "$cc" ]] || { echo "No AArch64 clang in $ANDROID_NDK_HOME" >&2; exit 1; }
mkdir -p "$1"
"${PYTHON:-python3}" "$src/../gen_logo.py" "$src/../logo.png" "$1/logo_data.h"
"$cc" -static -Os -s -Wall -Wextra -I"$1" "$src/run-lineage.c" -o "$1/run-lineage"
ls -l "$1/run-lineage"
