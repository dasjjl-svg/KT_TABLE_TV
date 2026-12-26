#!/usr/bin/env bash
# Offline ARMv7 libavcodec/libavutil inputs for the API 31 Codec2 build.
set -euo pipefail
if [[ ( ${1:-} == --stage && $# != 3 ) || ( ${1:-} != --stage && $# != 2 ) ]]; then
  echo "Usage: ANDROID_NDK_HOME=... $0 ffmpeg-7.1.1.tar.xz CT1105_HWC_SYNC_DIRECTORY" >&2
  echo "       ANDROID_NDK_HOME=... $0 --stage CT1105_HWC_SYNC_DIRECTORY HAL_SOURCE_DIRECTORY" >&2
  exit 2
fi
: "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to Android NDK r30}"
tools=("$ANDROID_NDK_HOME"/toolchains/llvm/prebuilt/*/bin)
[[ ${#tools[@]} == 1 && -x "${tools[0]}/armv7a-linux-androideabi31-clang" ]] || {
  echo "Expected one Android NDK with API 31 ARMv7 clang" >&2
  exit 1
}
export PATH="$(cd "${tools[0]}" && pwd -P):$PATH"
# Stage the same archive for both builders. A pre-VP8 shared installation
# must stay usable by earlier images and by standalone decoder benchmarks.
if [[ $1 == --stage ]]; then
  sync=$2
  dest=$3
  input=${CT1105_FFMPEG_INSTALL:-"$sync/ffmpeg-install"}
  supports_web_video() {
    [[ -s "$1/lib/libavutil.a" && -s "$1/lib/libavcodec.a" &&
       -s "$1/include/libavcodec/avcodec.h" && -s "$1/include/libavutil/avutil.h" ]] &&
    llvm-nm --defined-only --extern-only --format=posix "$1/lib/libavcodec.a" |
      awk '/^ff_(h264|hevc|vp8|vp9)_decoder / { n++ } END { exit (n != 4) }'
  }
  if ! supports_web_video "$input"; then
    if [[ -n ${CT1105_FFMPEG_INSTALL:-} ]]; then
      echo "CT1105_FFMPEG_INSTALL must contain H.264, HEVC, VP8 and VP9 decoders" >&2
      exit 1
    fi
    input="$dest/ffmpeg-with-vp8/ffmpeg-install"
    if [[ ! -e "$input" ]]; then
      echo "Building a private FFmpeg with VP8 for the full Codec2 build"
      bash "$0" "${FFMPEG_TAR:-$sync/archives/ffmpeg-7.1.1.tar.xz}" "$dest/ffmpeg-with-vp8"
    fi
    supports_web_video "$input" || { echo "Incomplete FFmpeg at $input" >&2; exit 1; }
  fi
  mkdir -p "$dest/ffmpeg/include" "$dest/ffmpeg/lib"
  cp -R "$input/include/." "$dest/ffmpeg/include/"
  cp "$input"/lib/{libavcodec.a,libavutil.a} "$dest/ffmpeg/lib/"
  exit 0
fi
expected=733984395e0dbbe5c046abda2dc49a5544e7e0e1e2366bba849222ae9e3a03b1
[[ "$(shasum -a 256 < "$1" | awk '{print $1}')" = "$expected" ]] || {
  echo "Unexpected FFmpeg input" >&2
  exit 1
}
mkdir -p "$2"
dest="$(cd "$2" && pwd -P)/ffmpeg-install"
if [[ -e "$dest" || -L "$dest" ]]; then
  echo "Move the existing ffmpeg-install directory out of the build tree first" >&2
  exit 1
fi
tmp=$(mktemp -d "$2/.ffmpeg.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/build"
tar -xJf "$1" -C "$tmp/build" --strip-components 1
python3 - "$tmp/build/libavcodec/vp9.c" <<'PY'
from pathlib import Path
import sys

p = Path(sys.argv[1])
s = p.read_text()
helper = """static av_always_inline int vp9_should_loopfilter(const AVCodecContext *avctx, const VP9Context *s)
{
    if (!s->s.h.filter.level || avctx->skip_loop_filter >= AVDISCARD_ALL)
        return 0;
    if (avctx->skip_loop_filter >= AVDISCARD_NONKEY && !s->s.h.keyframe)
        return 0;
    if (avctx->skip_loop_filter >= AVDISCARD_NONINTRA && !s->s.h.keyframe && !s->s.h.intraonly)
        return 0;
    if (avctx->skip_loop_filter >= AVDISCARD_NONREF &&
        !s->s.h.keyframe && !s->s.h.intraonly && !s->s.h.refreshrefmask)
        return 0;
    return 1;
}

"""
anchor = "static int decode_tiles(AVCodecContext *avctx,"
assert s.count(anchor) == 1, f"Unexpected decode_tiles count: {s.count(anchor)}"
assert s.count("if (s->s.h.filter.level) {") == 2, f"Unexpected filter.level count: {s.count('if (s->s.h.filter.level) {')}"
s = s.replace(anchor, helper + anchor, 1)
s = s.replace("if (s->s.h.filter.level) {", "if (vp9_should_loopfilter(avctx, s)) {", 2)
p.write_text(s)
PY
(
  cd "$tmp/build"
  ./configure --prefix=../ffmpeg-install --enable-cross-compile --target-os=android \
    --arch=arm --cpu=cortex-a53 --cc=armv7a-linux-androideabi31-clang \
    --cxx=armv7a-linux-androideabi31-clang++ --ar=llvm-ar --ranlib=llvm-ranlib \
    --strip=llvm-strip --nm=llvm-nm \
    --extra-cflags='-march=armv8-a+crc -mtune=cortex-a53 -mfpu=crypto-neon-fp-armv8 -marm -O3 -fPIC -DNDEBUG' \
    --disable-shared --enable-static --enable-pic --enable-pthreads --enable-asm \
    --enable-neon --disable-programs --disable-doc --disable-avdevice --disable-avformat \
    --disable-avfilter --disable-swresample --disable-swscale --disable-postproc \
    --disable-network --disable-autodetect --disable-everything \
    --enable-decoder=h264,hevc,vp9,vp8 --enable-parser=h264,hevc,vp9,vp8
  make -j"${JOBS:-4}"
  make install
)
for lib in avcodec avutil; do
  test -s "$tmp/ffmpeg-install/lib/lib$lib.a"
  llvm-objcopy --strip-debug "$tmp/ffmpeg-install/lib/lib$lib.a"
done
mv "$tmp/ffmpeg-install" "$dest"
