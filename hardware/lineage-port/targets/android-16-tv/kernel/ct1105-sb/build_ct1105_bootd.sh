#!/usr/bin/env bash
# Build, but never run, the boot-time tuner on the host.
set -euo pipefail
if [[ $# != 1 ]]; then
  echo "Usage: ANDROID_NDK_HOME=... $0 OUTPUT_DIRECTORY" >&2
  exit 2
fi
src=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
: "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to Android NDK r30}"
tools=("$ANDROID_NDK_HOME"/toolchains/llvm/prebuilt/*/bin)
[[ ${#tools[@]} == 1 && -x "${tools[0]}/aarch64-linux-android31-clang" ]] || {
  echo "Expected one Android NDK with API 31 AArch64 clang" >&2
  exit 1
}
mkdir -p "$1"
tmp=$(mktemp -d "$1/.bootd.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
"${tools[0]}/aarch64-linux-android31-clang" -nostdlib -ffreestanding -fno-stack-protector -static -Os -s \
    "$src/ct1105_bootd.c" -o "$tmp/ct1105_bootd"
# The program selects the standalone IR mode by argv[0].
install -m 0755 "$tmp/ct1105_bootd" "$1/ct1105_bootd"
install -m 0755 "$tmp/ct1105_bootd" "$1/ct1105_ir_tune"
