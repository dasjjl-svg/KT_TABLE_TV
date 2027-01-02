#!/bin/bash
# SPDX-License-Identifier: MIT
# Linux side of build.py. Runs as root in a private mount and network namespace of the build VM:
#   guest.sh <sha256 of certs/signing_key.x509> <sha256 of the TV kernel's vmlinux.symvers>
# Standard input: a tar with the TV kernel's vmlinux.symvers. Standard output: a tar with the signed modules.
# The prepared kernel tree is mounted read-only below an overlay in memory, so nothing in it changes.
set -euo pipefail
cd /
mount --make-rprivate /
mount -t tmpfs -o mode=1777,size=400m none /tmp
mkdir /tmp/{base,upper,work,ct1105-kbuild-mnt,ha}
mount -t ext4 -o loop,ro,noload /work/ct1105-kernel-gain/kbuild.ext4 /tmp/base
mount -t overlay -o lowerdir=/tmp/base,upperdir=/tmp/upper,workdir=/tmp/work none /tmp/ct1105-kbuild-mnt
trap 'cd /; umount /tmp/ct1105-kbuild-mnt; umount /tmp/base; umount /tmp' EXIT
builder=$(stat -c %U /tmp/base/ack)
[[ "$builder" != root && "$builder" == "$SUDO_USER" ]]
chown "$builder" /tmp/ha
runuser -u "$builder" -- tar -C /tmp/ha -xf -
runuser -u "$builder" -- nice -n 10 bash -seu -- "$@" >&2 <<'BUILD'
set -o pipefail
K=/tmp/ct1105-kbuild-mnt/ack
O="$K/out-ct1105-bt-usb2hs"
M=/tmp/ha
IN=/work/ct1105-kernel-bt-usb2hs-20261130/inputs/prebuilts
GCC=/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8
CLANG="$IN/clang-r536225"
RUST="$IN/rust-1.82.0.p2/1.82.0.p2"
export LD_LIBRARY_PATH="$GCC/sysroot/usr/lib:$GCC/sysroot/lib64:$GCC/x86_64-linux/lib64:$K/hostlib:$CLANG/lib"
export PATH="$K/bin:$CLANG/bin:$RUST/bin:/usr/bin:/bin" LC_ALL=C LANG=C
export M4=/source/prebuilts/build-tools/linux-x86/bin/m4
export BISON_PKGDATADIR=/source/prebuilts/build-tools/common/bison
export LIBCLANG_PATH="$CLANG/lib" RUST_LIB_SRC="$RUST/lib/rustlib/src/rust/library"
export KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=ct1105-ack
cd "$K/common"
echo "$1  $O/certs/signing_key.x509" | sha256sum -c -
echo "$2  $M/vmlinux.symvers" | sha256sum -c -
grep -Fxq '#define UTS_RELEASE "6.12.96-4k"' "$O/include/generated/utsrelease.h"
args=(O="$O" ARCH=arm64 LLVM=1 HOSTCC=host-clang HOSTCXX=host-clang++
      KCFLAGS=-D__ANDROID_COMMON_KERNEL__ -j2
      "HOSTLDLIBS_gendwarfksyms=-L/usr/lib/aarch64-linux-gnu -ldw -lelf -lz")
[[ -f "$O/scripts/module.lds" ]] || make "${args[@]}" modules_prepare
# Unchanged kernel sources. The tree's own config leaves some of these drivers out, hence the own Makefile.
cp drivers/usb/serial/{usb-serial,generic,bus,cp210x,ch341,ftdi_sio}.c drivers/usb/serial/ftdi_sio{,_ids}.h "$M/"
cp drivers/usb/class/cdc-acm.[ch] "$M/"
sha256sum "$M"/*.[ch]
cat > "$M/Makefile" <<'MAKE'
obj-m := usbserial.o cp210x.o ch341.o ftdi_sio.o cdc-acm.o
usbserial-y := usb-serial.o generic.o bus.o
MAKE
# Symbol versions come from the kernel the modules are for. build.py checks that the tree agrees with them.
cp "$O/vmlinux.symvers" "$M/tree.symvers"
cp "$M/vmlinux.symvers" "$O/Module.symvers"
make "${args[@]}" M="$M" modules
for name in usbserial cp210x ch341 ftdi_sio cdc-acm; do
    llvm-strip --strip-debug "$M/$name.ko"
    "$O/scripts/sign-file" sha256 "$O/certs/signing_key.pem" "$O/certs/signing_key.x509" "$M/$name.ko"
done
BUILD
runuser -u "$builder" -- tar -C /tmp/ha -cf - usbserial.ko cp210x.ko ch341.ko ftdi_sio.ko cdc-acm.ko tree.symvers Module.symvers
