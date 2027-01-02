#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Build the QEMU of the virtual TV in an AArch64 Linux (Ubuntu 24.04) without network or root rights.
#   build_qemu.sh qemu-11.2.0.tar.xz FOLDER_WITH_DEBS OUTPUT_DIRECTORY [WORK_DIRECTORY]
# The .deb files are only unpacked into the work directory. They are libglib2.0-dev, libpixman-1-0 and -dev,
# libfdt1, libfdt-dev, libffi-dev, libpcre2-dev, zlib1g-dev, libmount-dev, libblkid-dev, libselinux1-dev,
# libpkgconf3, pkgconf-bin and python3-{packaging,pip,pyparsing,setuptools,tomli,wheel}.
set -euo pipefail
[[ $# == 3 || $# == 4 ]] || { sed -n '4,7s/^# *//p' "$0" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
source=$(realpath "$1") debs=$(realpath "$2")
mkdir -p "$3/lib"
out=$(realpath "$3")
work=$(mktemp -d "${4:-/tmp}/ct1105-vtv-qemu.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
echo "baae6eac4a6dbeffaff194e23f0fe7f72514480071bb2d0f0e9b70c3b4aaded5  $source" | sha256sum --check --status
mkdir "$work/deps" "$work/build"
# With -P tar writes links at once; its placeholder files fail on a folder shared from a Mac.
for deb in "$debs"/*.deb; do dpkg-deb --fsys-tarfile "$deb" | tar -xP --no-same-owner -C "$work/deps"; done
tar -C "$work" -P --no-same-owner --exclude='qemu-11.2.0/roms/*' --exclude='qemu-11.2.0/tests/lcitool' -xf "$source"
patch -d "$work/qemu-11.2.0" -p1 --fuzz=0 < "$here/qemu-emmc.patch"

d=$work/deps/usr lib=$work/deps/usr/lib/aarch64-linux-gnu
export PATH="$d/bin:$PATH" LD_LIBRARY_PATH="$lib" LIBRARY_PATH="$lib" PKG_CONFIG="$d/bin/pkgconf" TMPDIR="$work"
export PKG_CONFIG_PATH="$lib/pkgconfig:$d/share/pkgconfig" PYTHONPATH="$d/lib/python3/dist-packages"
export C_INCLUDE_PATH="$d/include:$d/include/aarch64-linux-gnu"
sed -i "s|^prefix=/usr$|prefix=$d|" "$lib"/pkgconfig/*.pc
for name in glib-2.0 gobject-2.0 gmodule-2.0 gio-2.0 gthread-2.0; do
  ln -sf "/usr/lib/aarch64-linux-gnu/lib$name.so.0" "$lib/lib$name.so.0"
done
ln -sf /usr/lib/aarch64-linux-gnu/libz.so.1 "$lib/libz.so.1.3"
printf 'CONFIG_%s=y\n' ARM_VIRT SDHCI_PCI USB_XHCI_PCI USB_STORAGE_CLASSIC \
  > "$work/qemu-11.2.0/configs/devices/aarch64-softmmu/virtualtv.mak"
cd "$work/build"
"$work/qemu-11.2.0/configure" --target-list=aarch64-softmmu --without-default-features --without-default-devices \
  --with-devices-aarch64=virtualtv --disable-debug-info --disable-werror --disable-docs --disable-download \
  --disable-tools --enable-tcg --enable-fdt=system --enable-pixman > "$out/config.log" 2>&1 || {
    tail -n 30 "$out/config.log" >&2; exit 1; }
ninja -j4 qemu-system-aarch64 > "$out/compile.log" 2>&1 || { tail -n 20 "$out/compile.log" >&2; exit 1; }
cp qemu-system-aarch64 "$out/"
cp -L "$lib/libfdt.so.1" "$lib/libpixman-1.so.0" "$out/lib/"
LD_LIBRARY_PATH="$out/lib" "$out/qemu-system-aarch64" --version
