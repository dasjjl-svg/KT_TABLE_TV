#!/bin/sh
# Build for the 32-bit Android userspace that runs the TV panel services.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
headers="$here/../../kernel/ct1105-sb/w8-lcd/drivers/soc/hisilicon"
: "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to the Android NDK directory}"
case "$(uname -s)" in
    Darwin) host=darwin-x86_64 ;;
    Linux) host=linux-x86_64 ;;
    *) echo "Use macOS or Linux with the Android NDK." >&2; exit 1 ;;
esac
cc="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/$host/bin/armv7a-linux-androideabi28-clang"
out=${1:?Specify an output directory}
mkdir -p "$out"
for name in ct1105_usb_music ct1105_lcd_clock ct1105_hdmid ct1105_pqd ct1105_qbsd ct1105_ird; do
    "$cc" -O2 -std=gnu11 -Wall -Wextra -Werror -Wl,-s -I"$headers" \
        "$here/$name.c" -llog -o "$out/$name"
done
cp "$here/start.sh" "$out/start.sh"
"$cc" -O2 -std=gnu11 -Wall -Wextra -Werror -Wl,-s "$here/ct1105_ir.c" -o "$out/ct1105_ir"
