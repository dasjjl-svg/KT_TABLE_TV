#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Build run-ha as one static AArch64 executable (it becomes /ct1105/run-ha of the installer image).
#   ANDROID_NDK_HOME=... FONT=/path/to/NotoSansKR-Regular.ttf ./build.sh OUTPUT_DIRECTORY
# The kernel modules for USB radio sticks are built separately, see modules/build.py.
set -euo pipefail
if [[ $# != 1 ]]; then
  echo "Usage: ANDROID_NDK_HOME=... FONT=font.ttf $0 OUTPUT_DIRECTORY" >&2
  exit 2
fi
src=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
: "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to an Android NDK (r30 was used)}"
: "${FONT:?Set FONT to a TrueType/OpenType font with Korean glyphs, e.g. Noto Sans KR}"
tools=("$ANDROID_NDK_HOME"/toolchains/llvm/prebuilt/*/bin)
cc="${tools[0]}/aarch64-linux-android31-clang"
[[ -x "$cc" ]] || { echo "No AArch64 clang in $ANDROID_NDK_HOME" >&2; exit 1; }
mkdir -p "$1"
"${PYTHON:-python3}" "$src/../gen_font.py" "$FONT" "$1/font_data.h" "$src/run_ha.c"
"$cc" -static -Os -s -Wall -Wextra -I"$1" "$src/run_ha.c" -o "$1/run-ha"
ls -l "$1/run-ha"
