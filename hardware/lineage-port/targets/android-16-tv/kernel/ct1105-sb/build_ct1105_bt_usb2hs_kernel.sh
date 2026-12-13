#!/usr/bin/env bash
set -euo pipefail

PROJECT="${PROJECT_ROOT}"
WORK_HOST="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-kernel-bt-usb2hs-20261130"
OUT_HOST="$PROJECT/runtime/lineage-23.2/kernel/ct1105-sb-bt-usb2hs-20261130"
ACK_SRC="${LINEAGE_SOURCE_ROOT}/ack-workspace"
KTAR="${LINEAGE_SOURCE_ROOT}/kernel-source/android-common-793c58ba801e0ec6ed0c3b71d1a1f091a42d299c.tar.gz"
WSL_K="$PROJECT/hardware/lineage-port/targets/android-16-tv/host/windows-wsl-graph/kernel"
SB_K="$PROJECT/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb"

mkdir -p "$WORK_HOST/inputs" "$OUT_HOST"

echo "[1/5] Staging kernel tarball, prebuilts, and CT1105-SB drivers to $WORK_HOST/inputs..."
[ -f "$WORK_HOST/inputs/android-common.tar.gz" ] || cp -c "$KTAR" "$WORK_HOST/inputs/android-common.tar.gz" 2>/dev/null || cp "$KTAR" "$WORK_HOST/inputs/android-common.tar.gz"
if [ ! -d "$WORK_HOST/inputs/prebuilts/clang-r536225" ]; then
  mkdir -p "$WORK_HOST/inputs/prebuilts"
  rsync -a "$ACK_SRC/prebuilts/clang/host/linux-x86/clang-r536225" "$WORK_HOST/inputs/prebuilts/"
  rsync -a "$ACK_SRC/prebuilts/rust/linux-x86/1.82.0.p2" "$WORK_HOST/inputs/prebuilts/rust-1.82.0.p2"
  rsync -a "$ACK_SRC/prebuilts/kernel-build-tools/linux-x86" "$WORK_HOST/inputs/prebuilts/kernel-build-tools"
  rsync -a "$ACK_SRC/prebuilts/build-tools/linux-x86" "$WORK_HOST/inputs/prebuilts/build-tools"
  install -m 0755 "$ACK_SRC/prebuilts/clang-tools/linux-x86/bin/bindgen" "$WORK_HOST/inputs/prebuilts/bindgen"
fi

cp "$WSL_K/drivers/hisi_ct1105_vdp_handoff.c" "$WORK_HOST/inputs/"
cp "$WSL_K/drivers/snd_ct1105_aiao.c" "$WORK_HOST/inputs/"
cp "$WSL_K/drivers/rc-kt-ct1105.c" "$WORK_HOST/inputs/"
cp "$SB_K/drivers/hisi_ct1105_usb_init.c" "$WORK_HOST/inputs/"
cp "$SB_K/hi3798cv200-ct1105-sb-bringup.dts" "$WORK_HOST/inputs/"
cp "$SB_K/hi3798cv200-ct1105-sb-bringup-usb2hs.dts" "$WORK_HOST/inputs/"

cat "$WSL_K/ct1105_sb.fragment" > "$WORK_HOST/inputs/ct1105_sb_bt_usb2hs.fragment"
cat >> "$WORK_HOST/inputs/ct1105_sb_bt_usb2hs.fragment" <<'FRAG_EOF'

# Native Hi3798CV200 USB2 High-Speed (480 Mbps) + USB3 DWC3 Host + Wireless/BT GPIO init
CONFIG_HISI_CT1105_USB_INIT=y

# Complete built-in Bluetooth drivers & profiles (QCA6174A, Broadcom 0a5c:21ff, RTL, MTK, HIDP, RFCOMM, BNEP, UHID)
CONFIG_BT_RFCOMM=y
CONFIG_BT_RFCOMM_TTY=y
CONFIG_BT_BNEP=y
CONFIG_BT_HIDP=y
CONFIG_BT_HCIBTUSB_BCM=y
CONFIG_BT_HCIBTUSB_RTL=y
CONFIG_BT_HCIBTUSB_MTK=y
# CONFIG_BT_HCIBTUSB_AUTOSUSPEND is not set
CONFIG_BT_INTEL=y
CONFIG_BT_BCM=y
CONFIG_BT_RTL=y
CONFIG_BT_QCA=y
CONFIG_BT_MTK=y
CONFIG_BT_HCIUART=y
CONFIG_BT_HCIUART_SERDEV=y
CONFIG_BT_HCIUART_H4=y
CONFIG_BT_HCIUART_QCA=y
CONFIG_POWER_SEQUENCING=y
CONFIG_NVMEM=y
CONFIG_SERIAL_DEV_BUS=y
CONFIG_SERIAL_DEV_CTRL_TTYPORT=y
CONFIG_UHID=y
FRAG_EOF

cat "$WSL_K/ct1105_sb.required" > "$WORK_HOST/inputs/ct1105_sb_bt_usb2hs.required"
cat >> "$WORK_HOST/inputs/ct1105_sb_bt_usb2hs.required" <<'REQ_EOF'
CONFIG_HISI_CT1105_USB_INIT=y
CONFIG_BT_HCIUART=y
CONFIG_BT_QCA=y
CONFIG_BT_BCM=y
CONFIG_BT_RTL=y
CONFIG_BT_HCIBTUSB_BCM=y
CONFIG_BT_HCIBTUSB_RTL=y
CONFIG_BT_HIDP=y
CONFIG_BT_RFCOMM=y
CONFIG_BT_BNEP=y
CONFIG_UHID=y
REQ_EOF

echo "[2/5] Running hermetic ACK 6.12.96 kernel + DTB build inside Lima 'abi' VM..."
LIMA_HOME="$PROJECT/runtime/abi-linux/l" "$PROJECT/hardware/tooling/lima/bin/limactl" shell abi -- bash -s <<'GUEST_EOF'
set -euo pipefail
unset LANG LANGUAGE LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION || true
mkdir -p /tmp/empty-locale
export LANG=C LC_ALL=C LOCPATH=/tmp/empty-locale

W="/work/ct1105-kernel-bt-usb2hs-20261130"
IN="$W/inputs"
MNT="/tmp/ct1105-kbuild-mnt"
IMG="$W/kbuild.ext4"

sudo mkdir -p "$MNT"
if ! mountpoint -q "$MNT"; then
  if [ ! -f "$IMG" ]; then
    truncate -s 8G "$IMG"
    /sbin/mkfs.ext4 -F -q "$IMG"
  fi
  sudo mount -o loop "$IMG" "$MNT"
  sudo chown "$(id -u):$(id -g)" "$MNT"
fi

K="$MNT/ack"
mkdir -p "$K/common" "$K/bin" "$K/hostlib"
if [ ! -f "$K/common/.unpacked" ]; then
  echo "[guest] Unpacking android-common kernel source into ext4..."
  tar -xzf "$IN/android-common.tar.gz" -C "$K/common"
  touch "$K/common/.unpacked"
fi

GCC_TC="/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8"
GCC_CRT="$GCC_TC/lib/gcc/x86_64-linux/4.8.3"
SYSROOT="$GCC_TC/sysroot"
GCC_LIB64="$GCC_TC/x86_64-linux/lib64"
CLANG_DIR="$IN/prebuilts/clang-r536225"
RUST_DIR="$IN/prebuilts/rust-1.82.0.p2/1.82.0.p2"
KBT_DIR="$IN/prebuilts/kernel-build-tools/linux-x86"
BT_DIR="/source/prebuilts/build-tools/linux-x86"

ln -sf "$IN/prebuilts/bindgen" "$K/bin/bindgen"
ln -sf "$BT_DIR/bin/gavinhoward-bc" "$K/bin/bc"
for t in bison flex m4 make openssl one-true-awk bzip2 xz; do
  [ -f "$BT_DIR/bin/$t" ] && ln -sf "$BT_DIR/bin/$t" "$K/bin/$t"
done
rm -f "$K/bin/pahole"
for t in dtc lz4 depmod; do
  [ -f "$KBT_DIR/bin/$t" ] && ln -sf "$KBT_DIR/bin/$t" "$K/bin/$t"
done
cp -af "$KBT_DIR/lib64/"* "$K/hostlib/"
ln -sf libz-host.so "$K/hostlib/libz.so"
ln -sf libcrypto-host.so "$K/hostlib/libcrypto.so"

cat > "$K/bin/host-clang" <<EOF
#!/bin/sh
exec "$CLANG_DIR/bin/clang" -Wno-unused-command-line-argument --target=x86_64-linux-gnu --sysroot="$SYSROOT" -B"$GCC_CRT" -L"$GCC_CRT" -I"$KBT_DIR/include" -L"$K/hostlib" -L"$GCC_LIB64" -Wl,--disable-new-dtags,-rpath,"$K/hostlib",-rpath,"$SYSROOT/usr/lib",-rpath,"$GCC_LIB64" "\$@"
EOF
cat > "$K/bin/host-clang++" <<EOF
#!/bin/sh
exec "$CLANG_DIR/bin/clang++" -Wno-unused-command-line-argument --target=x86_64-linux-gnu --sysroot="$SYSROOT" -I"$GCC_TC/x86_64-linux/include/c++/4.8.3" -I"$GCC_TC/x86_64-linux/include/c++/4.8.3/x86_64-linux" -B"$GCC_CRT" -L"$GCC_CRT" -I"$KBT_DIR/include" -L"$K/hostlib" -L"$GCC_LIB64" -Wl,--disable-new-dtags,-rpath,"$K/hostlib",-rpath,"$SYSROOT/usr/lib",-rpath,"$GCC_LIB64" "\$@"
EOF
chmod +x "$K/bin/host-clang" "$K/bin/host-clang++"

export LD_LIBRARY_PATH="$SYSROOT/usr/lib:$SYSROOT/lib64:$GCC_LIB64:$K/hostlib:$CLANG_DIR/lib"
export PATH="$K/bin:$CLANG_DIR/bin:$RUST_DIR/bin:/usr/bin:/bin"
export M4="$BT_DIR/bin/m4"
export BISON_PKGDATADIR="/source/prebuilts/build-tools/common/bison"
export LIBCLANG_PATH="$CLANG_DIR/lib"
export RUST_LIB_SRC="$RUST_DIR/lib/rustlib/src/rust/library"
export KBUILD_BUILD_USER=builder
export KBUILD_BUILD_HOST=ct1105-ack

echo "[guest] Toolchain smoke check:"
clang --version | sed -n '1p'
make --version | sed -n '1p'
rustc --version

# Restore any .ct1105.orig files before verifying base .config
for rel in \
  drivers/soc/hisilicon/Kconfig \
  drivers/soc/hisilicon/Makefile \
  drivers/media/rc/keymaps/Kconfig \
  drivers/media/rc/keymaps/Makefile \
  drivers/usb/host/xhci-histb.c \
  drivers/bluetooth/btusb.c; do
  [ -f "$K/common/$rel.ct1105.orig" ] && cp "$K/common/$rel.ct1105.orig" "$K/common/$rel"
done

C="$K/common/arch/arm64/configs"
run_kconfig() {
  local o="$1"; shift
  rm -rf "$o"; mkdir -p "$o"
  (cd "$K/common" && KCONFIG_CONFIG="$o/.config" make O="$o" ARCH=arm64 LLVM=1 HOSTCC=host-clang HOSTCXX=host-clang++ -j1 rustavailable >/dev/null)
  (cd "$o" && KCONFIG_CONFIG="$o/.config" sh "$K/common/scripts/kconfig/merge_config.sh" -m -O "$o" "$@" >/dev/null)
  (KCONFIG_CONFIG="$o/.config" make -C "$K/common" O="$o" ARCH=arm64 LLVM=1 HOSTCC=host-clang HOSTCXX=host-clang++ -j1 olddefconfig >/dev/null)
}

echo "[guest] Verifying unmodified ACK base .config..."
run_kconfig "$K/out-base" "$C/gki_defconfig" "$C/tv_gki.fragment"
base_sha="$(sha256sum "$K/out-base/.config" | cut -d' ' -f1)"
echo "[guest] base .config sha256 = $base_sha"
[ "$base_sha" = "ec2fbdb59ee3efe5145b95256d7f1752d6b880925c7e7b555105ffaeda0b343a" ] || { echo "BASE CONFIG MISMATCH!"; exit 1; }

# Backup original files
for rel in \
  drivers/soc/hisilicon/Kconfig \
  drivers/soc/hisilicon/Makefile \
  drivers/media/rc/keymaps/Kconfig \
  drivers/media/rc/keymaps/Makefile \
  drivers/usb/host/xhci-histb.c \
  drivers/bluetooth/btusb.c; do
  [ -f "$K/common/$rel.ct1105.orig" ] || cp "$K/common/$rel" "$K/common/$rel.ct1105.orig"
done

install -m 0644 "$IN/hisi_ct1105_vdp_handoff.c" "$K/common/drivers/soc/hisilicon/hisi_ct1105_vdp_handoff.c"
install -m 0644 "$IN/snd_ct1105_aiao.c" "$K/common/drivers/soc/hisilicon/snd_ct1105_aiao.c"
install -m 0644 "$IN/hisi_ct1105_usb_init.c" "$K/common/drivers/soc/hisilicon/hisi_ct1105_usb_init.c"
install -m 0644 "$IN/rc-kt-ct1105.c" "$K/common/drivers/media/rc/keymaps/rc-kt-ct1105.c"

python3 - "$K/common" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])

# 1. drivers/soc/hisilicon/Kconfig + Makefile
hisi_kcfg = root / "drivers/soc/hisilicon/Kconfig"
s = hisi_kcfg.read_text()
assert "endmenu" in s
s = s.replace(
    "endmenu",
    "config HISI_CT1105_VDP_HANDOFF\n"
    "\tbool \"Kaonmedia CT1105-SB VDP G0 to simpledrm scanout handoff\"\n"
    "\tdepends on ARCH_HISI && OF\n"
    "\tdefault n\n\n"
    "config SND_CT1105_AIAO\n"
    "\tbool \"Kaonmedia CT1105-SB Hi3798CV200 AIAO TX2 / ADAC ALSA driver\"\n"
    "\tdepends on ARCH_HISI && SND_PCM\n"
    "\tdefault n\n\n"
    "config HISI_CT1105_USB_INIT\n"
    "\tbool \"Kaonmedia CT1105-SB USB2 480M InnoPHY + USB3 Host + Wireless GPIO init\"\n"
    "\tdepends on ARCH_HISI && OF\n"
    "\tdefault n\n\n"
    "endmenu",
)
hisi_kcfg.write_text(s)

hisi_mk = root / "drivers/soc/hisilicon/Makefile"
hisi_mk.write_text(
    hisi_mk.read_text()
    + "obj-$(CONFIG_HISI_CT1105_VDP_HANDOFF)\t+= hisi_ct1105_vdp_handoff.o\n"
    + "obj-$(CONFIG_SND_CT1105_AIAO)\t\t+= snd_ct1105_aiao.o\n"
    + "obj-$(CONFIG_HISI_CT1105_USB_INIT)\t+= hisi_ct1105_usb_init.o\n"
)

# 2. drivers/media/rc/keymaps/Kconfig + Makefile
rc_kcfg = root / "drivers/media/rc/keymaps/Kconfig"
rc_kcfg.write_text(
    rc_kcfg.read_text()
    + "\nconfig RC_MAP_KT_CT1105\n"
      "\ttristate \"KT GiGA Genie TableTV (CT1105-SB) NECX remote keymap\"\n"
      "\tdepends on RC_MAP\n"
      "\tdefault n\n"
)
rc_mk = root / "drivers/media/rc/keymaps/Makefile"
rc_mk.write_text(rc_mk.read_text() + "\nobj-$(CONFIG_RC_MAP_KT_CT1105) += rc-kt-ct1105.o\n")

# 3. drivers/usb/host/xhci-histb.c: fix upstream "phys-names" typo -> accept "phy-names",
#    enforce DWC3 GCTL (0xc110) PRTCAPDIR=HOST (0x1000) and re-apply UTMI+ 8-bit after xhci_gen_setup
xhci_f = root / "drivers/usb/host/xhci-histb.c"
xs = xhci_f.read_text()
assert 'of_property_match_string(np, "phys-names", "inno")' in xs
xs = xs.replace(
    'if (of_property_match_string(np, "phys-names", "inno") >= 0)',
    'if (of_property_match_string(np, "phy-names", "inno") >= 0 ||\n\t    of_property_match_string(np, "phys-names", "inno") >= 0)'
)
xs = xs.replace(
    'if (of_property_match_string(np, "phys-names", "combo") >= 0)',
    'if (of_property_match_string(np, "phy-names", "combo") >= 0 ||\n\t    of_property_match_string(np, "phys-names", "combo") >= 0)'
)
xs = xs.replace(
    '\twritel(0x23100000, histb->ctrl + GTXTHRCFG);\n\twritel(0x23100000, histb->ctrl + GRXTHRCFG);',
    '\tregval = readl(histb->ctrl + 0xc110);\n'
    '\tregval = (regval & ~0x3000U) | 0x1000U;\n'
    '\twritel(regval, histb->ctrl + 0xc110);\n'
    '\twritel(0x23100000, histb->ctrl + GTXTHRCFG);\n'
    '\twritel(0x23100000, histb->ctrl + GRXTHRCFG);'
)
xs = xs.replace(
    '\treturn xhci_gen_setup(hcd, NULL);',
    '\tret = xhci_gen_setup(hcd, NULL);\n'
    '\tif (!ret && usb_hcd_is_primary_hcd(hcd))\n'
    '\t\txhci_histb_config(histb);\n'
    '\treturn ret;'
)
xhci_f.write_text(xs)

# 4. drivers/bluetooth/btusb.c: add stock CT1105-SB Broadcom 0a5c:21ff USB ID alongside 0a5c:21e1
btusb_f = root / "drivers/bluetooth/btusb.c"
bs = btusb_f.read_text()
assert "{ USB_DEVICE(0x0a5c, 0x21e1) }," in bs
bs = bs.replace(
    "{ USB_DEVICE(0x0a5c, 0x21e1) },",
    "{ USB_DEVICE(0x0a5c, 0x21e1) },\n\t{ USB_DEVICE(0x0a5c, 0x21ff), .driver_info = BTUSB_BCM_PATCHRAM },"
)
btusb_f.write_text(bs)
print("[guest] Patched Kconfig/Makefile, xhci-histb.c, and btusb.c cleanly!")
PY

O="$K/out-ct1105-bt-usb2hs"
run_kconfig "$O" "$C/gki_defconfig" "$C/tv_gki.fragment" "$IN/ct1105_sb_bt_usb2hs.fragment"
"$K/common/scripts/diffconfig" "$K/out-base/.config" "$O/.config" > "$O/diffconfig.txt"

python3 - "$O/.config" "$IN/ct1105_sb_bt_usb2hs.required" <<'PY'
import sys
from pathlib import Path
cfg = set(Path(sys.argv[1]).read_text().splitlines())
req = [l.strip() for l in Path(sys.argv[2]).read_text().splitlines() if l.strip() and not l.strip().startswith("#")]
missing = [k for k in req if k not in cfg]
if missing:
    print("MISSING REQUIRED KERNEL CONFIGS:", missing, file=sys.stderr)
    sys.exit(1)
print(f"[guest] Verified all {len(req)} required CT1105-SB + BT + USB2HS configs =y!")
PY

echo "[guest] Building ARM64 Image + Image.gz with -j$(nproc)..."
(cd "$K/common" && KCONFIG_CONFIG="$O/.config" make O="$O" ARCH=arm64 LLVM=1 \
  HOSTCC=host-clang HOSTCXX=host-clang++ \
  KCFLAGS="-D__ANDROID_COMMON_KERNEL__" \
  "HOSTLDLIBS_gendwarfksyms=-L$K/hostlib -Wl,--disable-new-dtags,-rpath,$K/hostlib -ldw -lelf -lz" \
  -j"$(nproc)" Image Image.gz) > "$O/build.log" 2>&1 || {
  for rel in drivers/soc/hisilicon/Kconfig drivers/soc/hisilicon/Makefile drivers/media/rc/keymaps/Kconfig drivers/media/rc/keymaps/Makefile drivers/usb/host/xhci-histb.c drivers/bluetooth/btusb.c; do
    [ -f "$K/common/$rel.ct1105.orig" ] && cp "$K/common/$rel.ct1105.orig" "$K/common/$rel"
  done
  tail -n 80 "$O/build.log"
  exit 1
}
for rel in drivers/soc/hisilicon/Kconfig drivers/soc/hisilicon/Makefile drivers/media/rc/keymaps/Kconfig drivers/media/rc/keymaps/Makefile drivers/usb/host/xhci-histb.c drivers/bluetooth/btusb.c; do
  [ -f "$K/common/$rel.ct1105.orig" ] && cp "$K/common/$rel.ct1105.orig" "$K/common/$rel"
done
echo "[guest] Kernel Image build succeeded!"

echo "[guest] Compiling hi3798cv200-ct1105-sb-bringup-usb2hs.dtb..."
clang -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
  -I"$IN" \
  -I"$K/common/scripts/dtc/include-prefixes" \
  -I"$K/common/arch/arm64/boot/dts/hisilicon" \
  "$IN/hi3798cv200-ct1105-sb-bringup-usb2hs.dts" -o "$O/hi3798cv200-ct1105-sb-bringup-usb2hs.pre.dts"
dtc -I dts -O dtb -o "$O/hi3798cv200-ct1105-sb-bringup-usb2hs.dtb" "$O/hi3798cv200-ct1105-sb-bringup-usb2hs.pre.dts"
dtc -I dtb -O dts -o "$O/hi3798cv200-ct1105-sb-bringup-usb2hs.roundtrip.dts" "$O/hi3798cv200-ct1105-sb-bringup-usb2hs.dtb"

mkdir -p "$W/outputs"
cp "$O/arch/arm64/boot/Image" "$O/arch/arm64/boot/Image.gz" "$O/System.map" "$O/diffconfig.txt" \
   "$O/hi3798cv200-ct1105-sb-bringup-usb2hs.dtb" "$O/hi3798cv200-ct1105-sb-bringup-usb2hs.roundtrip.dts" "$W/outputs/"
cp "$O/.config" "$W/outputs/config"
tail -n 30 "$O/build.log" > "$W/outputs/build-tail.log"
ls -lh "$W/outputs/"
GUEST_EOF

echo "[3/5] Copying kernel & DTB outputs to $OUT_HOST..."
cp "$WORK_HOST/outputs/"* "$OUT_HOST/"
ls -lh "$OUT_HOST"
echo "[DONE] Kernel + DTB ready in $OUT_HOST!"
