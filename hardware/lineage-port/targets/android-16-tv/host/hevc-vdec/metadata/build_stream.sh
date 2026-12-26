#!/bin/bash
# Produce an ARMv7 relocatable object for a module that already links FFmpeg.
set -eu
set -o pipefail
src=$(cd "$(dirname "$0")" && pwd)
work=${1:?Supply an HEVC metadata build directory}
tools=${NDK:?Supply the NDK LLVM bin directory}
bash "$src/build.sh" "$work"
export PATH="$tools:$PATH"
cd "$work/armv7"
# First resolve all private FFmpeg references within a single ELF object.
ld.lld -r -o core.o build/ct_hevc.o build/libavcodec/libavcodec.a build/libavutil/libavutil.a
printf '%s\n' ct_hevc_stream_color ct_hevc_stream_free ct_hevc_stream_new ct_hevc_stream_push > public.syms
llvm-nm --defined-only --extern-only --format=posix core.o |
    awk '$1 !~ /^ct_hevc_stream_(new|free|push|color)$/ {print $1, "ct1105_private_" $1}' > rename.syms
llvm-objcopy --redefine-syms=rename.syms core.o private.o
llvm-objcopy --keep-global-symbols=public.syms private.o ct_hevc_stream.tmp.o
llvm-nm --defined-only --extern-only --format=posix ct_hevc_stream.tmp.o |
    awk '{ print $1 }' | LC_ALL=C sort > exports.syms
cmp exports.syms public.syms
llvm-nm --undefined-only --format=posix ct_hevc_stream.tmp.o | awk '{print $1}' > imports.syms
if grep -E '^(av|ff_|ct_)' imports.syms; then
    echo "Unexpected frontend dependency" >&2
    exit 1
fi
armv7a-linux-androideabi31-clang -shared -Wl,-z,defs ct_hevc_stream.tmp.o -lm -ldl -o link-test.so
mv ct_hevc_stream.tmp.o ct_hevc_stream.o
