#!/bin/bash
# Build the ARMv7 HEVC metadata parser from a pinned FFmpeg release.
set -eu
src=$(cd "$(dirname "$0")" && pwd)
work=${1:?Supply an HEVC metadata build directory}
tools=${NDK:?Supply the NDK LLVM bin directory}
archive=${FFMPEG_TAR:?Supply the FFmpeg 7.1.1 source archive}
mode=armv7
dest="$work/armv7"
cc="$tools/armv7a-linux-androideabi31-clang"
export PATH="$tools:$PATH"
cfg=(--disable-asm --target-os=android --arch=arm --cpu=armv7-a --enable-cross-compile
     --enable-pic --ar=llvm-ar --ranlib=llvm-ranlib --nm=llvm-nm --strip=llvm-strip)
mkdir -p "$dest/build"
cd "$dest/build"
test "$(shasum -a 256 < "$archive" | awk '{print $1}')" = 733984395e0dbbe5c046abda2dc49a5544e7e0e1e2366bba849222ae9e3a03b1
if ! test -f .trace-source; then
    tar -xJf "$archive" --strip-components 1
    ./configure --cc="${cc##*/}" "${cfg[@]}" --disable-everything --disable-autodetect --disable-programs --disable-doc \
        --disable-avdevice --disable-avformat --disable-avfilter --disable-swresample --disable-swscale \
        --disable-postproc --disable-network --disable-debug --enable-static --disable-shared \
        --enable-decoder=hevc --enable-parser=hevc > configure.log
    touch .trace-source
fi
if ! test -f .trace-hooks || test "$src/prepare.py" -nt .trace-hooks; then
    python3 "$src/prepare.py" "$archive" "$mode"
    touch .trace-hooks
fi
make -j"${JOBS:-8}" libavcodec/libavcodec.a libavutil/libavutil.a > build.log
flags=(-std=c11 -D_DARWIN_C_SOURCE -I. -I"$src" -O3 -fPIC -ffunction-sections -fdata-sections)
"$cc" "${flags[@]}" -c "$src/ct_hevc.c" -o ct_hevc.o
