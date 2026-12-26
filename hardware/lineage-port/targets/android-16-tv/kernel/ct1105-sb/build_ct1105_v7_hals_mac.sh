#!/usr/bin/env bash
# macOS adaptation of the canonical HAL recipe, using pre-staged source trees.
set -euo pipefail
if [[ $# != 2 || ( "$1" != --hwc-only && "$1" != --all ) ]]; then
  echo "Usage: $0 [--hwc-only|--all] OUTPUT_DIRECTORY" >&2
  exit 2
fi
export SB_K="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
project="${PROJECT_ROOT:-$(cd "$SB_K/../../../../../.." && pwd -P)}"
export PROJECT_ROOT="$project"
stage="${CT1105_HWC_SYNC:-$project/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-hwc-sync}"
export ANDROID_NDK_HOME="${ANDROID_NDK_HOME:-$project/hardware/tooling/android/android-ndk-r30}"
export NDK="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/darwin-x86_64"
mkdir -p "$2"
out="$(cd "$2" && pwd -P)"
cd "$stage"
hwc_only=1
if [[ "$1" == --all ]]; then
  hwc_only=0
  export CT1105_HWC_SYNC="$PWD"
fi
# Clang preserves some __FILE__ diagnostics. Never embed a user-specific Darwin TMPDIR.
BUILD_ROOT=$(mktemp -d /tmp/ct1105-hwc-build.XXXXXXXX)
export BUILD_ROOT TMPDIR="$BUILD_ROOT"
trap 'rm -rf "$BUILD_ROOT"' EXIT
python3 "$SB_K/stage_ct1105_v7_mac.py" "$SB_K" "$BUILD_ROOT/local.sh" "$hwc_only"
bash "$BUILD_ROOT/local.sh" "${CT1105_SB_HWC_ENGINEERING_EGL_720P:-0}"
install -m 0755 "$BUILD_ROOT/stage/out/hwc3" "$out/hwc3"
if [[ "$hwc_only" == 0 ]]; then
  install -m 0644 "$BUILD_ROOT/stage/out/m.so" "$out/m.so"
  install -m 0755 "$BUILD_ROOT/stage/out/c2_hal" "$out/c2_hal"
  install -m 0755 "$BUILD_ROOT/stage/out/ct1105-dav1d64" "$out/ct1105-dav1d64"
  shasum -a 256 "$out/m.so" "$out/hwc3" "$out/c2_hal" "$out/ct1105-dav1d64"
else
  shasum -a 256 "$out/hwc3"
fi
