#!/bin/bash
# Build the AV1 decoder against the same Android LLVM toolchain as Codec2.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
root=${PROJECT_ROOT:-$(cd "$here/../../../../../.." && pwd -P)}
cache="${DAV1D_CACHE:-$root/runtime/ct1105-60fps/av1}"
ndk=${NDK:-"$root/hardware/tooling/android/android-ndk-r30/toolchains/llvm/prebuilt/darwin-x86_64/bin"}
[[ ! -d "$ndk/bin" ]] || ndk="$ndk/bin"
export PATH="$ndk:$cache/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
archive=${DAV1D_TARBALL:-"$cache/pkg/dav1d-1.6.0.tar.xz"}
[[ "$(shasum -a 256 < "$archive" | cut -d' ' -f1)" = bf6e056c1260cd0de03bacc41a49c738809750c7c3544ec2629070dc512562b7 ]]
mkdir -p "${1:?supply the dav1d staging directory}/include/dav1d"
dest=$(cd "$1" && pwd -P)
work=$(mktemp -d /tmp/ct-dav1d.XXXXXXXX)
trap 'rm -rf "$work"' EXIT
tar -xJf "$archive" -C "$work"
cd "$work"
source_dir=dav1d-1.6.0
cross() {
    local arch=$1
    meson setup "build-$arch" "$source_dir" --cross-file "$here/$arch.ini" \
        --buildtype=release --default-library=static -Db_ndebug=true \
        -Denable_tests=false -Denable_tools=false -Denable_asm=true >"$dest/$arch.meson.log"
    ninja -C "build-$arch" -j"${JOBS:-6}" >"$dest/$arch.ninja.log"
    grep -qx '#define HAVE_ASM 1' "build-$arch/config.h"
}
cross arm
cp "$source_dir"/include/dav1d/*.h "$dest/include/dav1d/"
cp build-arm/src/libdav1d.a "$dest/"
cp "$here"/{C2SoftDav1dDec.cpp,C2SoftDav1dDec.h,C2SoftDav1dDump.h,COPYING.dav1d} "$dest/"
cp "$here"/{dav1d_remote.h,dav1d_wire.h} "$dest/"
cross aarch64
aarch64-linux-android31-clang -Wall -Wextra -Werror -O3 -D_GNU_SOURCE \
    -mcpu=cortex-a53 -std=c11 -fdata-sections -ffunction-sections \
    -static -Wl,--gc-sections,--icf=safe -s -Ibuild-aarch64/include -I"$source_dir/include" \
    "$here/worker.c" build-aarch64/src/libdav1d.a -lm -o "$dest/ct1105-dav1d64"
chmod 0755 "$dest/ct1105-dav1d64"
