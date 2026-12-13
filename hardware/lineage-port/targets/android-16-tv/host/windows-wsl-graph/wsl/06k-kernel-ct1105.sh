#!/usr/bin/env bash
# CT1105-SB real-hardware bring-up kernel (only with CT1105_SB_ANDROID16_HW_BRINGUP=true):
# Builds the ACK android16-6.12 ARM64 TV Image + Image.gz with gki_defconfig + tv_gki.fragment
# + kernel/ct1105_sb.fragment merged third (plus CT1105-SB VDP G0 -> simpledrm handoff and KT
# TableTV NECX IR remote keymap), and verifies every line of kernel/ct1105_sb.required survived
# olddefconfig as built-in (=y). A cached build is re-checked against the current list.
# Output: out/ct1105-kernel/tv-ct1105-<input sha12>/ (collected automatically by 07-collect-build.sh).
set -euo pipefail
[ "${CT1105_SB_ANDROID16_HW_BRINGUP:-}" = true ] || { echo "HW 브링업 플래그 없음: CT1105-SB 커널 단계 건너뜀"; exit 0; }
B="$(cd "$(dirname "$0")/.." && pwd)"; W="$HOME/ct1105"; SRC="$W/android"; K="$W/ack"; DL="$W/ack-dl"
MAC="$(cat "$B/wsl/mac.url")"; FRAG="$B/kernel/ct1105_sb.fragment"
VDP_C="$B/kernel/drivers/hisi_ct1105_vdp_handoff.c"
AIAO_C="$B/kernel/drivers/snd_ct1105_aiao.c"
IR_C="$B/kernel/drivers/rc-kt-ct1105.c"
FSHA="$(sha256sum "$FRAG" "$VDP_C" "$AIAO_C" "$IR_C" | sha256sum | cut -c1-12)"
REQ="$B/kernel/ct1105_sb.required"
OUTD="$SRC/out/ct1105-kernel/tv-ct1105-$FSHA"
# Every line of kernel/ct1105_sb.required must appear verbatim (built in, =y) in the given .config.
verify_cfg() {
python3 - "$1" "$REQ" <<'PY'
import re, sys
from pathlib import Path
cfg = set(Path(sys.argv[1]).read_text().splitlines())
req = [l.strip() for l in Path(sys.argv[2]).read_text().splitlines()]
req = [l for l in req if l and not l.startswith("#")]
bad = [l for l in req if not re.fullmatch(r"CONFIG_[A-Z0-9_]+=y", l)]
if not req or bad:
    sys.exit(f"INVALID REQUIRED KERNEL CONFIG LIST {sys.argv[2]}: empty={not req} malformed={bad}")
missing = [k for k in req if k not in cfg]
if missing:
    print("MISSING REQUIRED KERNEL CONFIGS:", missing, file=sys.stderr)
    sys.exit(1)
print(f"Verified all {len(req)} required CT1105-SB kernel configs =y")
PY
}
if [ -f "$OUTD/receipt.json" ]; then verify_cfg "$OUTD/config" || exit 1; echo "CT1105-SB 커널 이미 빌드됨: $OUTD"; exit 0; fi
missing=""; for t in bc pkg-config cpio openssl; do command -v $t >/dev/null || missing="$missing $t"; done
[ -f /usr/include/libelf.h ] || missing="$missing libelf-dev"; [ -f /usr/include/elfutils/libdw.h ] || missing="$missing libdw-dev"
[ -f /usr/include/openssl/opensslv.h ] || missing="$missing libssl-dev"
[ -z "$missing" ] || { echo "호스트 패키지 없음:$missing"; exit 1; }
mkdir -p "$DL" "$K"
curl -fsS -m 60 "$MAC/blobs.json" -o "$DL/blobs.json"
blob() {
  local n="$1" want; want="$(python3 -c "import json,sys;print(json.load(open('$DL/blobs.json'))['$n']['sha256'])")"
  if [ ! -f "$DL/$n" ] || [ "$(sha256sum "$DL/$n" | cut -d' ' -f1)" != "$want" ]; then
    curl -fsS -m 7200 "$MAC/blob/$n" -o "$DL/$n.part"; [ "$(sha256sum "$DL/$n.part" | cut -d' ' -f1)" = "$want" ] || { echo "해시 불일치: $n"; exit 1; }
    mv "$DL/$n.part" "$DL/$n"
  fi
  echo "$DL/$n"
}
unpack() {
  local f; f="$(blob "$1")"; local stamp="$2/.ct1105-unpacked-$(sha256sum "$f" | cut -c1-16)"
  [ -f "$stamp" ] && return 0
  mkdir -p "$2"; tar -xzf "$f" -C "$2"; touch "$stamp"
}
unpack ack-common.tar.gz "$K/common"
unpack ack-clang-r536225.tar.gz "$K/prebuilts/clang/host/linux-x86/clang-r536225"
unpack ack-rust-1.82.0.p2.tar.gz "$K/prebuilts/rust/linux-x86/1.82.0.p2"
unpack ack-kernel-build-tools-lib64.tar.gz "$K/prebuilts/kernel-build-tools/linux-x86/lib64"
mkdir -p "$K/prebuilts/clang-tools/linux-x86/bin"; install -m 0755 "$(blob ack-bindgen)" "$K/prebuilts/clang-tools/linux-x86/bin/bindgen"
cd "$K" && sha256sum -c --quiet - <<'SUMS'
2603435cc1f030ded14648f6ad19c70fa640c9f4b53aad73a83321753571a4b5  prebuilts/clang/host/linux-x86/clang-r536225/bin/clang
93d88cfd3d346b0ba009ff4119f9c3b4e642bddedbd08e547bfbe7e27fffa1ed  prebuilts/clang/host/linux-x86/clang-r536225/bin/clang.real
530fcc1ada9016b14788c953d3fa7cc915b6946346071c1e842be8f9c6355cc9  prebuilts/clang/host/linux-x86/clang-r536225/bin/ld.lld
e6164de33a9f4a5499b7e4412e2176d6b8fd7d26173dba9a6522790f3c525a01  prebuilts/rust/linux-x86/1.82.0.p2/bin/rustc
90d1431a67ce543267b7a67c024444fac68cfe1267ca7e4123d319841a98abcc  prebuilts/kernel-build-tools/linux-x86/lib64/libdw.so
437ce378786ab14f3e8f3d7a4e075d29097b6bb9f85f1f02e72639b14e219793  prebuilts/kernel-build-tools/linux-x86/lib64/libelf.so
ae96f11d788644103731b2087e6136ac059e781f4cf7a5d9ab8bc343c879cd2f  prebuilts/kernel-build-tools/linux-x86/lib64/libc++.so
SUMS
export PATH="$K/prebuilts/clang/host/linux-x86/clang-r536225/bin:$K/prebuilts/rust/linux-x86/1.82.0.p2/bin:$K/prebuilts/clang-tools/linux-x86/bin:$PATH"
export LIBCLANG_PATH="$K/prebuilts/clang/host/linux-x86/clang-r536225/lib"
export RUST_LIB_SRC="$K/prebuilts/rust/linux-x86/1.82.0.p2/lib/rustlib/src/rust/library"
export KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=ct1105-ack
C="$K/common/arch/arm64/configs"
config() {
  local o="$1"; shift; rm -rf "$o"; mkdir -p "$o"
  (cd "$K/common" && KCONFIG_CONFIG="$o/.config" make O="$o" ARCH=arm64 LLVM=1 -j1 rustavailable >/dev/null)
  (cd "$o" && KCONFIG_CONFIG="$o/.config" sh "$K/common/scripts/kconfig/merge_config.sh" -m -O "$o" "$@" >/dev/null)
  (KCONFIG_CONFIG="$o/.config" make -C "$K/common" O="$o" ARCH=arm64 LLVM=1 -j1 olddefconfig >/dev/null)
}

# Restore pristine ACK Kconfig/Makefile files first so base .config hash is verified against unmodified upstream ACK.
for rel in drivers/soc/hisilicon/Kconfig drivers/soc/hisilicon/Makefile drivers/media/rc/keymaps/Kconfig drivers/media/rc/keymaps/Makefile; do
  [ -f "$K/common/$rel.ct1105.orig" ] && cp "$K/common/$rel.ct1105.orig" "$K/common/$rel"
done

config "$K/out-base" "$C/gki_defconfig" "$C/tv_gki.fragment"
base="$(sha256sum "$K/out-base/.config" | cut -d' ' -f1)"; echo "base .config $base"
[ "$base" = ec2fbdb59ee3efe5145b95256d7f1752d6b880925c7e7b555105ffaeda0b343a ] || { echo "기준 .config 불일치"; exit 1; }

# Stage CT1105-SB VDP G0 handoff driver and KT TableTV NECX IR remote keymap into ACK tree (with .ct1105.orig backups).
for rel in drivers/soc/hisilicon/Kconfig drivers/soc/hisilicon/Makefile drivers/media/rc/keymaps/Kconfig drivers/media/rc/keymaps/Makefile; do
  [ -f "$K/common/$rel.ct1105.orig" ] || cp "$K/common/$rel" "$K/common/$rel.ct1105.orig"
done
install -m 0644 "$VDP_C" "$K/common/drivers/soc/hisilicon/hisi_ct1105_vdp_handoff.c"
install -m 0644 "$AIAO_C" "$K/common/drivers/soc/hisilicon/snd_ct1105_aiao.c"
install -m 0644 "$IR_C" "$K/common/drivers/media/rc/keymaps/rc-kt-ct1105.c"
python3 - "$K/common" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])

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
    "\tdepends on ARCH_HISI && SND_PCM && I2C=y && GPIOLIB\n"
    "\tselect REGMAP_I2C\n"
    "\tdefault n\n\n"
    "endmenu",
)
hisi_kcfg.write_text(s)

hisi_mk = root / "drivers/soc/hisilicon/Makefile"
hisi_mk.write_text(
    hisi_mk.read_text()
    + "obj-$(CONFIG_HISI_CT1105_VDP_HANDOFF)\t+= hisi_ct1105_vdp_handoff.o\n"
    + "obj-$(CONFIG_SND_CT1105_AIAO)\t\t+= snd_ct1105_aiao.o\n"
)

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
PY

O="$K/out-ct1105-$FSHA"; config "$O" "$C/gki_defconfig" "$C/tv_gki.fragment" "$FRAG"
"$K/common/scripts/diffconfig" "$K/out-base/.config" "$O/.config" > "$O/diffconfig.txt"

# Verify every line of kernel/ct1105_sb.required survived olddefconfig as =y
verify_cfg "$O/.config" || exit 1

LIBS="$K/prebuilts/kernel-build-tools/linux-x86/lib64"
(cd "$K/common" && KCONFIG_CONFIG="$O/.config" /usr/bin/time -v make O="$O" ARCH=arm64 LLVM=1 KCFLAGS=-D__ANDROID_COMMON_KERNEL__ \
   "HOSTLDLIBS_gendwarfksyms=-L$LIBS -Wl,--disable-new-dtags,-rpath,$LIBS -ldw -lelf -lz" -j"$(nproc)" Image Image.gz) > "$O/build.log" 2>&1 || {
  for rel in drivers/soc/hisilicon/Kconfig drivers/soc/hisilicon/Makefile drivers/media/rc/keymaps/Kconfig drivers/media/rc/keymaps/Makefile; do
    [ -f "$K/common/$rel.ct1105.orig" ] && cp "$K/common/$rel.ct1105.orig" "$K/common/$rel"
  done
  tail -80 "$O/build.log"; exit 1
}
for rel in drivers/soc/hisilicon/Kconfig drivers/soc/hisilicon/Makefile drivers/media/rc/keymaps/Kconfig drivers/media/rc/keymaps/Makefile; do
  [ -f "$K/common/$rel.ct1105.orig" ] && cp "$K/common/$rel.ct1105.orig" "$K/common/$rel"
done
llvm-readelf -SW "$O/vmlinux" > "$O/vmlinux-sections.txt"; llvm-readelf -h "$O/vmlinux" > "$O/vmlinux-elf-header.txt"
mkdir -p "$OUTD"
cp "$O/arch/arm64/boot/Image" "$O/arch/arm64/boot/Image.gz" "$O/System.map" "$O/diffconfig.txt" "$O/vmlinux-sections.txt" "$O/vmlinux-elf-header.txt" "$OUTD/"
cp "$O/.config" "$OUTD/config"; cp "$FRAG" "$OUTD/ct1105_sb.fragment"; cp "$REQ" "$OUTD/ct1105_sb.required"; tail -25 "$O/build.log" > "$OUTD/build-tail.log"
python3 - "$OUTD" "$O" "$DL" <<'PY'
import hashlib, json, struct, sys
from pathlib import Path
o, b, dl = map(Path, sys.argv[1:])
h = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
hdr = (b / 'arch/arm64/boot/Image').read_bytes()[:64]
assert hdr[56:60] == b'ARM\x64', 'Missing ARM64 Image magic'
r = {
    'target': 'ct1105-sb-hi3798cv200-hw-bringup',
    'qemu_only': False,
    'flash_ready': False,
    'signed': False,
    'recipe': 'gki_defconfig + tv_gki.fragment + ct1105_sb.fragment + ct1105_drivers',
    'base_config_sha256': 'ec2fbdb59ee3efe5145b95256d7f1752d6b880925c7e7b555105ffaeda0b343a',
    'image_header': {
        'text_offset': struct.unpack_from('<Q', hdr, 8)[0],
        'image_size': struct.unpack_from('<Q', hdr, 16)[0],
        'flags': struct.unpack_from('<Q', hdr, 24)[0],
    },
    'files': {p.name: {'bytes': p.stat().st_size, 'sha256': h(p)} for p in sorted(o.iterdir()) if p.is_file()},
    'vmlinux': {'bytes': (b / 'vmlinux').stat().st_size, 'sha256': h(b / 'vmlinux')},
    'inputs': json.loads((dl / 'blobs.json').read_text()),
}
(o / 'receipt.json').write_text(json.dumps(r, indent=1) + '\n')
PY
grep -E "Elapsed|Maximum resident" "$O/build.log" | tail -2; ls -la "$OUTD"
