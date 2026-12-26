#!/usr/bin/env bash
set -euo pipefail

PROJECT="${PROJECT_ROOT:?Set PROJECT_ROOT to your workspace root}"
LINEAGE_SRC="${LINEAGE_SOURCE_ROOT:?Set LINEAGE_SOURCE_ROOT to your LineageOS source root}"
WORK_HOST="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-kernel-bt-usb2hs-20261130"
OUT_HOST="$PROJECT/runtime/lineage-23.2/kernel/ct1105-sb-vdp-c2-v7-20261130"
KTAR="$LINEAGE_SRC/kernel-source/android-common-793c58ba801e0ec6ed0c3b71d1a1f091a42d299c.tar.gz"
WSL_K="$PROJECT/hardware/lineage-port/targets/android-16-tv/host/windows-wsl-graph/kernel"
SB_K="$PROJECT/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb"

mkdir -p "$WORK_HOST/inputs" "$OUT_HOST"

echo "[1/4] Staging CT1105-SB v7 Native VDP KMS drivers, DTBs, and fragments to $WORK_HOST/inputs..."
[ -f "$WORK_HOST/inputs/android-common.tar.gz" ] || cp -c "$KTAR" "$WORK_HOST/inputs/android-common.tar.gz" 2>/dev/null || cp "$KTAR" "$WORK_HOST/inputs/android-common.tar.gz"

cp "$WSL_K/drivers/hisi_ct1105_vdp_handoff.c" "$WORK_HOST/inputs/"
cp "$SB_K/drivers/snd_ct1105_aiao.c" "$WORK_HOST/inputs/"
cp "$WSL_K/drivers/rc-kt-ct1105.c" "$WORK_HOST/inputs/"
cp "$SB_K/drivers/hisi_ct1105_usb_init.c" "$WORK_HOST/inputs/"
# v5 and v6 share the original PCIe timing. Only v7 pairs BT2 with its
# pinctrl table and display service, so patch the fresh staging copy only.
patch -s -f -F 0 -p2 -d "$WORK_HOST/inputs" < "$SB_K/drivers/ct1105-bt2.patch"
cp "$SB_K/drivers/ct1105_panel_bus.h" "$WORK_HOST/inputs/"
cp "$SB_K/drivers/hisi_ct1105_pm_thermal.c" "$WORK_HOST/inputs/"
cp "$SB_K/drivers/drm_ct1105_vdp.c" "$WORK_HOST/inputs/"
cp "$SB_K/drivers/hisi_ct1105_vdec.c" "$WORK_HOST/inputs/"
cp "$SB_K/hi3798cv200-ct1105-sb-bringup.dts" "$WORK_HOST/inputs/"
cp "$SB_K/hi3798cv200-ct1105-sb-bringup-usb2hs.dts" "$WORK_HOST/inputs/"
cp "$SB_K/hi3798cv200-ct1105-sb-v6-usb2hs.dts" "$WORK_HOST/inputs/"
cp "$SB_K/hi3798cv200-ct1105-sb-v7-usb2hs.dts" "$WORK_HOST/inputs/"
cp "$SB_K/ct1105-bt2.dtsi" "$WORK_HOST/inputs/"
cp "$SB_K/hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dts" "$WORK_HOST/inputs/"
cp "$SB_K/ct1105-sb-analog-speaker.dtsi" "$SB_K/"*v7*usb2hs-speaker.dts "$WORK_HOST/inputs/"

cat "$WSL_K/ct1105_sb.fragment" > "$WORK_HOST/inputs/ct1105_sb_v7.fragment"
cat >> "$WORK_HOST/inputs/ct1105_sb_v7.fragment" <<'FRAG_EOF'

# Native Hi3798CV200 VDP Atomic KMS driver (zero-copy CMA G0 + V0 NV12/NV21 ZME + VBlank)
CONFIG_DRM_CT1105_VDP=y
CONFIG_HISI_CT1105_VDEC=y
CONFIG_CMA=y
CONFIG_DMA_CMA=y
CONFIG_DMABUF_HEAPS=y
CONFIG_DMABUF_HEAPS_SYSTEM=y
CONFIG_DMABUF_HEAPS_CMA=y

# Native Hi3798CV200 I2C0..4 + PCIe/QCA6174A + USB2 480M + USB3 Host + Mali-T720 init
CONFIG_HISI_CT1105_USB_INIT=y

# Native Hi3798CV200 PMC tsensor + safe glitchless CPUFreq DVFS + thermal cooling
CONFIG_HISI_CT1105_PM_THERMAL=y
CONFIG_CPU_THERMAL=y

# Per-device < 1 GiB restricted DMA + SWIOTLB pool for 30-bit hisi-gmac alongside 2 GiB Mali-T720
CONFIG_DMA_RESTRICTED_POOL=y

# Built-in LZ4 ZRAM compressed swap for 2 GiB Android 16 TV multitasking headroom
CONFIG_ZSMALLOC=y
CONFIG_ZRAM=y
CONFIG_ZRAM_BACKEND_LZ4=y
CONFIG_ZRAM_DEF_COMP_LZ4=y
CONFIG_ZRAM_DEF_COMP="lz4"

# Complete built-in Bluetooth + Wi-Fi drivers & profiles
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

# Built-in 15.6" USB HID Multitouch + I2C/USB Capacitive Touchscreen drivers
CONFIG_INPUT_TOUCHSCREEN=y
CONFIG_HID_MULTITOUCH=y
CONFIG_I2C_HID_CORE=y
CONFIG_I2C_HID_OF=y
CONFIG_I2C_HID_OF_GOODIX=y
CONFIG_TOUCHSCREEN_GOODIX=y
CONFIG_TOUCHSCREEN_EDT_FT5X06=y
CONFIG_TOUCHSCREEN_ILITEK=y
CONFIG_TOUCHSCREEN_ELAN=y

# Built-in USB Ethernet adapters (RTL8152/8153, AX88179, CDC-ECM/NCM/RNDIS, SMSC95xx)
CONFIG_USB_NET_DRIVERS=y
CONFIG_USB_RTL8150=y
CONFIG_USB_RTL8152=y
CONFIG_USB_USBNET=y
CONFIG_USB_NET_AX8817X=y
CONFIG_USB_NET_AX88179_178A=y
CONFIG_USB_NET_CDCETHER=y
CONFIG_USB_NET_CDC_EEM=y
CONFIG_USB_NET_CDC_NCM=y
CONFIG_USB_NET_RNDIS_HOST=y
CONFIG_USB_NET_SMSC95XX=y

# Full 22+ partition minor table on internal 8 GiB Samsung 8GTF4R eMMC (mmcblk0p1..p22)
CONFIG_MMC_BLOCK_MINORS=32

# HiSilicon STB hardware RNG driver
CONFIG_HW_RANDOM=y
CONFIG_HW_RANDOM_HISTB=y

# Release-grade kernel diet: strip debug sanitizers, tracing, probes, hypervisor, and dead drivers
# CONFIG_KFENCE is not set
# CONFIG_KASAN is not set
# CONFIG_SLUB_DEBUG is not set
# CONFIG_PAGE_OWNER is not set
# CONFIG_FUNCTION_TRACER is not set
# CONFIG_DYNAMIC_FTRACE is not set
# CONFIG_FTRACE is not set
# CONFIG_KPROBE_EVENTS is not set
# CONFIG_UPROBE_EVENTS is not set
# CONFIG_TRACING is not set
# CONFIG_EVENT_TRACING is not set
# CONFIG_KPROBES is not set
# CONFIG_UPROBES is not set
# CONFIG_SCHEDSTATS is not set
# CONFIG_KVM is not set
# CONFIG_VIRTUALIZATION is not set
# CONFIG_AUDITSYSCALL is not set
# CONFIG_TOUCHSCREEN_USB_COMPOSITE is not set
# CONFIG_MMC_SDHCI is not set
# CONFIG_SAMPLES is not set
# CONFIG_RUNTIME_TESTING_MENU is not set
# CONFIG_ANDROID_BINDER_IPC_RUST is not set
FRAG_EOF

cat "$WSL_K/ct1105_sb.required" > "$WORK_HOST/inputs/ct1105_sb_v7.required"
cat >> "$WORK_HOST/inputs/ct1105_sb_v7.required" <<'REQ_EOF'
CONFIG_DRM_CT1105_VDP=y
CONFIG_HISI_CT1105_VDEC=y
CONFIG_DRM_GEM_DMA_HELPER=y
CONFIG_CMA=y
CONFIG_DMA_CMA=y
CONFIG_DMABUF_HEAPS_CMA=y
CONFIG_HISI_CT1105_USB_INIT=y
CONFIG_HISI_CT1105_PM_THERMAL=y
CONFIG_DMA_RESTRICTED_POOL=y
CONFIG_ZSMALLOC=y
CONFIG_ZRAM=y
CONFIG_PCIE_HISI_STB=y
CONFIG_PHY_HISTB_COMBPHY=y
CONFIG_CFG80211=y
CONFIG_MAC80211=y
CONFIG_ATH10K=y
CONFIG_ATH10K_PCI=y
CONFIG_DRM_PANFROST=y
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
CONFIG_INPUT_TOUCHSCREEN=y
CONFIG_HID_MULTITOUCH=y
CONFIG_TOUCHSCREEN_GOODIX=y
CONFIG_TOUCHSCREEN_EDT_FT5X06=y
CONFIG_TOUCHSCREEN_ILITEK=y
CONFIG_TOUCHSCREEN_ELAN=y
CONFIG_USB_RTL8152=y
CONFIG_USB_USBNET=y
CONFIG_USB_NET_AX8817X=y
CONFIG_USB_NET_AX88179_178A=y
CONFIG_USB_NET_CDCETHER=y
CONFIG_USB_NET_CDC_NCM=y
CONFIG_USB_NET_RNDIS_HOST=y
CONFIG_MMC_DW_HI3798CV200=y
CONFIG_CMDLINE_PARTITION=y
REQ_EOF

echo "[2/4] Running incremental ACK 6.12.96 v7 kernel + dual DTB build inside Lima 'abi' VM..."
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
  sudo mount -o loop "$IMG" "$MNT"
  sudo chown "$(id -u):$(id -g)" "$MNT"
fi

K="$MNT/ack"
GCC_TC="/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8"
SYSROOT="$GCC_TC/sysroot"
GCC_LIB64="$GCC_TC/x86_64-linux/lib64"
CLANG_DIR="$IN/prebuilts/clang-r536225"
RUST_DIR="$IN/prebuilts/rust-1.82.0.p2/1.82.0.p2"
BT_DIR="/source/prebuilts/build-tools/linux-x86"

rm -f "$K/bin/pahole"
export LD_LIBRARY_PATH="$SYSROOT/usr/lib:$SYSROOT/lib64:$GCC_LIB64:$K/hostlib:$CLANG_DIR/lib"
export PATH="$K/bin:$CLANG_DIR/bin:$RUST_DIR/bin:/usr/bin:/bin"
export M4="$BT_DIR/bin/m4"
export BISON_PKGDATADIR="/source/prebuilts/build-tools/common/bison"
export LIBCLANG_PATH="$CLANG_DIR/lib"
export RUST_LIB_SRC="$RUST_DIR/lib/rustlib/src/rust/library"
export KBUILD_BUILD_USER=builder
export KBUILD_BUILD_HOST=ct1105-ack

PATCHED_FILES=(
  drivers/soc/hisilicon/Kconfig
  drivers/soc/hisilicon/Makefile
  drivers/media/rc/keymaps/Kconfig
  drivers/media/rc/keymaps/Makefile
  drivers/usb/host/xhci-histb.c
  drivers/bluetooth/btusb.c
  drivers/clk/hisilicon/crg-hi3798cv200.c
  drivers/media/rc/ir-hix5hd2.c
  drivers/pci/controller/dwc/pcie-histb.c
  drivers/net/phy/realtek.c
  drivers/net/ethernet/hisilicon/hix5hd2_gmac.c
  drivers/mmc/host/dw_mmc-hi3798cv200.c
)

restore_orig() {
  for rel in "${PATCHED_FILES[@]}"; do
    if [ -f "$K/common/$rel.ct1105.orig" ]; then
      cp "$K/common/$rel.ct1105.orig" "$K/common/$rel"
    fi
  done
}
restore_orig

C="$K/common/arch/arm64/configs"
run_kconfig() {
  local o="$1"; shift
  mkdir -p "$o"
  (cd "$K/common" && KCONFIG_CONFIG="$o/.config" make O="$o" ARCH=arm64 LLVM=1 HOSTCC=host-clang HOSTCXX=host-clang++ -j1 rustavailable >/dev/null)
  (cd "$o" && KCONFIG_CONFIG="$o/.config" sh "$K/common/scripts/kconfig/merge_config.sh" -m -O "$o" "$@" >/dev/null)
  (KCONFIG_CONFIG="$o/.config" make -C "$K/common" O="$o" ARCH=arm64 LLVM=1 HOSTCC=host-clang HOSTCXX=host-clang++ -j1 olddefconfig >/dev/null)
}

echo "[guest] Verifying unmodified ACK base .config..."
rm -rf "$K/out-base"
run_kconfig "$K/out-base" "$C/gki_defconfig" "$C/tv_gki.fragment"
base_sha="$(sha256sum "$K/out-base/.config" | cut -d' ' -f1)"
echo "[guest] base .config sha256 = $base_sha"
case "$base_sha" in
  ec2fbdb59ee3efe5145b95256d7f1752d6b880925c7e7b555105ffaeda0b343a|052229ddbad2c0222b1668f4059d46eacf74cd9ffe8e391be30134ade6bf3790) ;;
  *) echo "BASE CONFIG MISMATCH!"; exit 1 ;;
esac

for rel in "${PATCHED_FILES[@]}"; do
  if [ ! -f "$K/common/$rel.ct1105.orig" ]; then
    cp "$K/common/$rel" "$K/common/$rel.ct1105.orig"
  fi
done

install -m 0644 "$IN/hisi_ct1105_vdp_handoff.c" "$K/common/drivers/soc/hisilicon/hisi_ct1105_vdp_handoff.c"
install -m 0644 "$IN/snd_ct1105_aiao.c" "$K/common/drivers/soc/hisilicon/snd_ct1105_aiao.c"
install -m 0644 "$IN/hisi_ct1105_usb_init.c" "$K/common/drivers/soc/hisilicon/hisi_ct1105_usb_init.c"
install -m 0644 "$IN/ct1105_panel_bus.h" "$K/common/drivers/soc/hisilicon/ct1105_panel_bus.h"
install -m 0644 "$IN/hisi_ct1105_pm_thermal.c" "$K/common/drivers/soc/hisilicon/hisi_ct1105_pm_thermal.c"
install -m 0644 "$IN/drm_ct1105_vdp.c" "$K/common/drivers/soc/hisilicon/drm_ct1105_vdp.c"
install -m 0644 "$IN/hisi_ct1105_vdec.c" "$K/common/drivers/soc/hisilicon/hisi_ct1105_vdec.c"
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
    "config DRM_CT1105_VDP\n"
    "\tbool \"Kaonmedia CT1105-SB Hi3798CV200 Native VDP Atomic KMS driver\"\n"
    "\tdepends on ARCH_HISI && OF && DRM\n"
    "\tselect DRM_KMS_HELPER\n"
    "\tselect DRM_GEM_DMA_HELPER\n"
    "\tdefault n\n\n"
    "config HISI_CT1105_VDEC\n"
    "\tbool \"Kaonmedia CT1105-SB Hi3798CV200 HiVDHV400R003 Stateless Video Decoder\"\n"
    "\tdepends on ARCH_HISI && OF && DMA_SHARED_BUFFER\n"
    "\tdefault n\n\n"
    "config SND_CT1105_AIAO\n"
    "\tbool \"Kaonmedia CT1105-SB Hi3798CV200 AIAO TX2 / ADAC ALSA driver\"\n"
    "\tdepends on ARCH_HISI && SND_PCM && I2C=y && GPIOLIB\n"
    "\tselect REGMAP_I2C\n"
    "\tdefault n\n\n"
    "config HISI_CT1105_USB_INIT\n"
    "\tbool \"Kaonmedia CT1105-SB I2C + PCIe + USB2 480M + USB3 Host + Mali GPU init\"\n"
    "\tdepends on ARCH_HISI && OF\n"
    "\tdefault n\n\n"
    "config HISI_CT1105_PM_THERMAL\n"
    "\tbool \"Kaonmedia CT1105-SB Hi3798CV200 PMC tsensor, Mali-T720 CRG clk & CPUFreq\"\n"
    "\tdepends on ARCH_HISI && OF && COMMON_CLK && THERMAL && CPU_FREQ\n"
    "\tdefault n\n\n"
    "endmenu",
)
hisi_kcfg.write_text(s)

hisi_mk = root / "drivers/soc/hisilicon/Makefile"
hisi_mk.write_text(
    hisi_mk.read_text()
    + "obj-$(CONFIG_HISI_CT1105_VDP_HANDOFF)\t+= hisi_ct1105_vdp_handoff.o\n"
    + "obj-$(CONFIG_DRM_CT1105_VDP)\t\t+= drm_ct1105_vdp.o\n"
    + "obj-$(CONFIG_HISI_CT1105_VDEC)\t\t+= hisi_ct1105_vdec.o\n"
    + "obj-$(CONFIG_SND_CT1105_AIAO)\t\t+= snd_ct1105_aiao.o\n"
    + "obj-$(CONFIG_HISI_CT1105_USB_INIT)\t+= hisi_ct1105_usb_init.o\n"
    + "obj-$(CONFIG_HISI_CT1105_PM_THERMAL)\t+= hisi_ct1105_pm_thermal.o\n"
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

# 3. drivers/usb/host/xhci-histb.c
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

# 4. drivers/bluetooth/btusb.c
btusb_f = root / "drivers/bluetooth/btusb.c"
bs = btusb_f.read_text()
assert "{ USB_DEVICE(0x0a5c, 0x21e1) }," in bs
bs = bs.replace(
    "{ USB_DEVICE(0x0a5c, 0x21e1) },",
    "{ USB_DEVICE(0x0a5c, 0x21e1) },\n\t{ USB_DEVICE(0x0a5c, 0x21ff), .driver_info = BTUSB_BCM_PATCHRAM },"
)
btusb_f.write_text(bs)

# 5. drivers/media/rc/ir-hix5hd2.c: fix bitfield operator precedence, init order, and NS TZPC RAZ/WI probe
ir_f = root / "drivers/media/rc/ir-hix5hd2.c"
irs = ir_f.read_text()
old_ir_cfg = (
    '\tval = IR_CFG_SYMBOL_MAXWIDTH & IR_CFG_WIDTH_MASK << IR_CFG_WIDTH_SHIFT;\n'
    '\tval |= IR_CFG_SYMBOL_FMT & IR_CFG_FORMAT_MASK << IR_CFG_FORMAT_SHIFT;\n'
    '\tval |= (IR_CFG_INT_THRESHOLD - 1) & IR_CFG_INT_LEVEL_MASK\n'
    '\t       << IR_CFG_INT_LEVEL_SHIFT;\n'
    '\tval |= IR_CFG_MODE_RAW;\n'
    '\tval |= (rate - 1) & IR_CFG_FREQ_MASK << IR_CFG_FREQ_SHIFT;\n'
    '\twritel_relaxed(val, priv->base + IR_CONFIG);\n\n'
    '\twritel_relaxed(0x00, priv->base + IR_INTM);'
)
new_ir_cfg = (
    '\tval = (IR_CFG_SYMBOL_MAXWIDTH & IR_CFG_WIDTH_MASK) << IR_CFG_WIDTH_SHIFT;\n'
    '\tval |= (IR_CFG_SYMBOL_FMT & IR_CFG_FORMAT_MASK) << IR_CFG_FORMAT_SHIFT;\n'
    '\tval |= ((IR_CFG_INT_THRESHOLD - 1) & IR_CFG_INT_LEVEL_MASK)\n'
    '\t       << IR_CFG_INT_LEVEL_SHIFT;\n'
    '\tval |= IR_CFG_MODE_RAW;\n'
    '\tval |= ((rate - 1) & IR_CFG_FREQ_MASK) << IR_CFG_FREQ_SHIFT;\n'
    '\twritel_relaxed(val, priv->base + IR_CONFIG);\n\n'
    '\twritel_relaxed(INT_CLR_OVERFLOW | INT_CLR_RCVTIMEOUT, priv->base + IR_INTC);\n'
    '\twritel_relaxed(0x00, priv->base + IR_INTM);'
)
assert old_ir_cfg in irs, "Expected hix5hd2_ir_config bitfield block in ir-hix5hd2.c"
irs = irs.replace(old_ir_cfg, new_ir_cfg, 1)

old_ir_probe = (
    '\tret = rc_register_device(rdev);\n'
    '\tif (ret < 0)\n'
    '\t\tgoto clkerr;\n\n'
    '\tif (devm_request_irq(dev, priv->irq, hix5hd2_ir_rx_interrupt,\n'
    '\t\t\t     0, pdev->name, priv) < 0) {\n'
    '\t\tdev_err(dev, "IRQ %d register failed\\n", priv->irq);\n'
    '\t\tret = -EINVAL;\n'
    '\t\tgoto regerr;\n'
    '\t}\n\n'
    '\tpriv->rdev = rdev;\n'
    '\tpriv->dev = dev;\n'
    '\tplatform_set_drvdata(pdev, priv);'
)
new_ir_probe = (
    '\thix5hd2_ir_clk_enable(priv, true);\n'
    '\twritel_relaxed(0x07, priv->base + IR_INTM);\n'
    '\twritel_relaxed(INT_CLR_OVERFLOW | INT_CLR_RCVTIMEOUT, priv->base + IR_INTC);\n'
    '\thix5hd2_ir_enable(priv);\n'
    '\tif (!(readl_relaxed(priv->base + IR_ENABLE) & IR_ENABLE_EN) &&\n'
    '\t    !(readl_relaxed(priv->base + 0x44) & IR_ENABLE_EN)) {\n'
    '\t\tdev_info(dev, "IR MMIO gated by TZPC in Non-Secure EL1; skipping\\n");\n'
    '\t\tret = -ENODEV;\n'
    '\t\tgoto clkerr;\n'
    '\t}\n\n'
    '\tpriv->rdev = rdev;\n'
    '\tpriv->dev = dev;\n'
    '\tplatform_set_drvdata(pdev, priv);\n\n'
    '\tret = rc_register_device(rdev);\n'
    '\tif (ret < 0)\n'
    '\t\tgoto clkerr;\n\n'
    '\tif (devm_request_irq(dev, priv->irq, hix5hd2_ir_rx_interrupt,\n'
    '\t\t\t     0, pdev->name, priv) < 0) {\n'
    '\t\tdev_err(dev, "IRQ %d register failed\\n", priv->irq);\n'
    '\t\tret = -EINVAL;\n'
    '\t\tgoto regerr;\n'
    '\t}'
)
assert old_ir_probe in irs, "Expected hix5hd2_ir_probe registration block in ir-hix5hd2.c"
ir_f.write_text(irs.replace(old_ir_probe, new_ir_probe, 1))

# 6. drivers/pci/controller/dwc/pcie-histb.c
pcie_f = root / "drivers/pci/controller/dwc/pcie-histb.c"
ps = pcie_f.read_text()
old_host_init = (
    '\t/* PCIe RC work mode */\n'
    '\tregval = histb_pcie_readl(hipcie, PCIE_SYS_CTRL0);\n'
    '\tregval &= ~PCIE_DEVICE_TYPE_MASK;\n'
    '\tregval |= PCIE_WM_RC;\n'
    '\thistb_pcie_writel(hipcie, PCIE_SYS_CTRL0, regval);'
)
new_host_init = (
    '\t/* Enable 2 GiB inbound PCIe->DDR AXI master windows 0 & 1 (stock hipcie_pltm_probe) */\n'
    '\thistb_pcie_writel(hipcie, PCIE_SYS_CTRL15, 0x80000000U);\n'
    '\thistb_pcie_writel(hipcie, PCIE_SYS_CTRL16, 0x80000000U);\n'
    '\thistb_pcie_writel(hipcie, PCIE_SYS_CTRL17, 0x00000011U);\n\n'
    + old_host_init
)
assert old_host_init in ps, "Expected histb_pcie_host_init RC work mode block"
pcie_f.write_text(ps.replace(old_host_init, new_host_init, 1))

# 7. drivers/net/phy/realtek.c: preserve CT1105-SB PCB RGMII RXDLY/TXDLY strap pins on RTL8211E
rt_f = root / "drivers/net/phy/realtek.c"
rs = rt_f.read_text()
old_rt = (
    '\tcase PHY_INTERFACE_MODE_RGMII:\n'
    '\t\tval = RTL8211E_CTRL_DELAY | 0;\n'
    '\t\tbreak;'
)
new_rt = (
    '\tcase PHY_INTERFACE_MODE_RGMII:\n'
    '\t\tif (of_machine_is_compatible("kaonmedia,ct1105-sb"))\n'
    '\t\t\tval = 0;\n'
    '\t\telse\n'
    '\t\t\tval = RTL8211E_CTRL_DELAY | 0;\n'
    '\t\tbreak;'
)
assert old_rt in rs, "Expected rtl8211e_config_init RGMII case in realtek.c"
rt_f.write_text(rs.replace(old_rt, new_rt, 1))

# 8. drivers/net/ethernet/hisilicon/hix5hd2_gmac.c:
#    - 30-bit (< 1 GiB) DMA mask + bus_dma_limit for restricted-dma-pool coexistence with 2 GiB Panfrost
#    - stock higmac_set_macif reset ordering (assert mac_ifc_rst -> write ctrl_base -> deassert mac_ifc_rst)
#    - core reset + station MAC programming before phy_start() in hix5hd2_net_open()
gm_f = root / "drivers/net/ethernet/hisilicon/hix5hd2_gmac.c"
gs = gm_f.read_text()
assert "#include <linux/circ_buf.h>" in gs
gs = gs.replace(
    "#include <linux/circ_buf.h>",
    "#include <linux/circ_buf.h>\n#include <linux/dma-mapping.h>",
    1,
)
old_cfg_port = (
    '\tif (duplex)\n'
    '\t\tval |= GMAC_FULL_DUPLEX;\n'
    '\twritel_relaxed(val, priv->ctrl_base);\n'
    '\thix5hd2_mac_interface_reset(priv);'
)
new_cfg_port = (
    '\tif (duplex)\n'
    '\t\tval |= GMAC_FULL_DUPLEX;\n'
    '\tif (priv->mac_ifc_rst)\n'
    '\t\treset_control_assert(priv->mac_ifc_rst);\n'
    '\twritel_relaxed(val, priv->ctrl_base);\n'
    '\tif (priv->mac_ifc_rst)\n'
    '\t\treset_control_deassert(priv->mac_ifc_rst);'
)
assert old_cfg_port in gs, "Expected hix5hd2_config_port macif reset block"
gs = gs.replace(old_cfg_port, new_cfg_port, 1)

old_open = (
    '\tphy_start(phy);\n'
    '\thix5hd2_hw_init(priv);\n'
    '\thix5hd2_rx_refill(priv);'
)
new_open = (
    '\tif (priv->mac_core_rst) {\n'
    '\t\treset_control_assert(priv->mac_core_rst);\n'
    '\t\treset_control_deassert(priv->mac_core_rst);\n'
    '\t}\n'
    '\thix5hd2_hw_init(priv);\n'
    '\thix5hd2_hw_set_mac_addr(dev);\n'
    '\thix5hd2_rx_refill(priv);\n'
    '\tphy_start(phy);'
)
assert old_open in gs, "Expected hix5hd2_net_open init block"
gs = gs.replace(old_open, new_open, 1)

old_probe_q = '\tret = hix5hd2_init_hw_desc_queue(priv);'
new_probe_q = (
    '\tret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));\n'
    '\tif (ret)\n'
    '\t\tgoto out_phy_node;\n'
    '\tdev->bus_dma_limit = DMA_BIT_MASK(30);\n\n'
    '\tret = hix5hd2_init_hw_desc_queue(priv);'
)
assert old_probe_q in gs, "Expected hix5hd2_init_hw_desc_queue call in hix5hd2_dev_probe"
gs = gs.replace(old_probe_q, new_probe_q, 1)
gm_f.write_text(gs)

# 9. drivers/mmc/host/dw_mmc-hi3798cv200.c:
#    Stock himciv200_set_ios (@ 0xa04d358c) & get_mmc_io_voltage (@ 0xa04d55f8) clock/phase/pad parity:
#    - Program IOSHARE eMMC pads (0xf8a21000 regs 0..7,9,10) pull-up + 0xd0 drive strength
#    - Program sample_clk = 45 deg + drive_clk = 180 deg in LEGACY (100 MHz CIU) & MMC_HS (50 MHz CIU)
#    - Program sample_clk = 225 deg (1.8V IO) / 135 deg (3.3V IO) + drive_clk = 180 deg in MMC_DDR52 (100 MHz CIU -> 50 MHz DDR)
mmc_f = root / "drivers/mmc/host/dw_mmc-hi3798cv200.c"
ms = mmc_f.read_text()
assert "struct hi3798cv200_priv {" in ms
ms = ms.replace(
    "#include <linux/clk.h>",
    "#include <linux/clk.h>\n#include <linux/io.h>",
    1,
)
old_mmc_priv_and_ios = (
    "struct hi3798cv200_priv {\n"
    "\tstruct clk *sample_clk;\n"
    "\tstruct clk *drive_clk;\n"
    "};\n\n"
    "static void dw_mci_hi3798cv200_set_ios(struct dw_mci *host, struct mmc_ios *ios)\n"
    "{\n"
    "\tstruct hi3798cv200_priv *priv = host->priv;\n"
    "\tu32 val;\n\n"
    "\tval = mci_readl(host, UHS_REG);\n"
    "\tif (ios->timing == MMC_TIMING_MMC_DDR52 ||\n"
    "\t    ios->timing == MMC_TIMING_UHS_DDR50)\n"
    "\t\tval |= SDMMC_UHS_DDR;\n"
    "\telse\n"
    "\t\tval &= ~SDMMC_UHS_DDR;\n"
    "\tmci_writel(host, UHS_REG, val);\n\n"
    "\tval = mci_readl(host, ENABLE_SHIFT);\n"
    "\tif (ios->timing == MMC_TIMING_MMC_DDR52)\n"
    "\t\tval |= SDMMC_ENABLE_PHASE;\n"
    "\telse\n"
    "\t\tval &= ~SDMMC_ENABLE_PHASE;\n"
    "\tmci_writel(host, ENABLE_SHIFT, val);\n\n"
    "\tval = mci_readl(host, DDR_REG);\n"
    "\tif (ios->timing == MMC_TIMING_MMC_HS400)\n"
    "\t\tval |= SDMMC_DDR_HS400;\n"
    "\telse\n"
    "\t\tval &= ~SDMMC_DDR_HS400;\n"
    "\tmci_writel(host, DDR_REG, val);\n\n"
    "\tif (ios->timing == MMC_TIMING_MMC_HS ||\n"
    "\t    ios->timing == MMC_TIMING_LEGACY)\n"
    "\t\tclk_set_phase(priv->drive_clk, 180);\n"
    "\telse if (ios->timing == MMC_TIMING_MMC_HS200)\n"
    "\t\tclk_set_phase(priv->drive_clk, 135);\n"
    "}"
)
new_mmc_priv_and_ios = (
    "struct hi3798cv200_priv {\n"
    "\tstruct clk *sample_clk;\n"
    "\tstruct clk *drive_clk;\n"
    "\tu32 io_1v8;\n"
    "};\n\n"
    "static void dw_mci_hi3798cv200_set_ios(struct dw_mci *host, struct mmc_ios *ios)\n"
    "{\n"
    "\tstruct hi3798cv200_priv *priv = host->priv;\n"
    "\tunsigned long target_hz = 0;\n"
    "\tu32 val;\n\n"
    "\tval = mci_readl(host, UHS_REG);\n"
    "\tif (ios->timing == MMC_TIMING_MMC_DDR52 ||\n"
    "\t    ios->timing == MMC_TIMING_UHS_DDR50)\n"
    "\t\tval |= SDMMC_UHS_DDR;\n"
    "\telse\n"
    "\t\tval &= ~SDMMC_UHS_DDR;\n"
    "\tmci_writel(host, UHS_REG, val);\n\n"
    "\tval = mci_readl(host, ENABLE_SHIFT);\n"
    "\tif (ios->timing == MMC_TIMING_MMC_DDR52 ||\n"
    "\t    ios->timing == MMC_TIMING_UHS_DDR50)\n"
    "\t\tval |= SDMMC_ENABLE_PHASE;\n"
    "\telse\n"
    "\t\tval &= ~SDMMC_ENABLE_PHASE;\n"
    "\tmci_writel(host, ENABLE_SHIFT, val);\n\n"
    "\tval = mci_readl(host, DDR_REG);\n"
    "\tif (ios->timing == MMC_TIMING_MMC_HS400)\n"
    "\t\tval |= SDMMC_DDR_HS400;\n"
    "\telse\n"
    "\t\tval &= ~SDMMC_DDR_HS400;\n"
    "\tmci_writel(host, DDR_REG, val);\n\n"
    "\tif (ios->timing == MMC_TIMING_LEGACY) {\n"
    "\t\ttarget_hz = 100000000UL;\n"
    "\t\tclk_set_phase(priv->drive_clk, 180);\n"
    "\t\tclk_set_phase(priv->sample_clk, 45);\n"
    "\t} else if (ios->timing == MMC_TIMING_MMC_HS ||\n"
    "\t\t   ios->timing == MMC_TIMING_SD_HS) {\n"
    "\t\ttarget_hz = 50000000UL;\n"
    "\t\tclk_set_phase(priv->drive_clk, 180);\n"
    "\t\tclk_set_phase(priv->sample_clk, 45);\n"
    "\t} else if (ios->timing == MMC_TIMING_MMC_DDR52 ||\n"
    "\t\t   ios->timing == MMC_TIMING_UHS_DDR50) {\n"
    "\t\ttarget_hz = 100000000UL;\n"
    "\t\tclk_set_phase(priv->drive_clk, 180);\n"
    "\t\tclk_set_phase(priv->sample_clk, priv->io_1v8 ? 225 : 135);\n"
    "\t} else if (ios->timing == MMC_TIMING_MMC_HS200) {\n"
    "\t\ttarget_hz = 200000000UL;\n"
    "\t\tclk_set_phase(priv->drive_clk, 135);\n"
    "\t}\n\n"
    "\tif (target_hz && !IS_ERR(host->ciu_clk) && host->bus_hz != target_hz) {\n"
    "\t\tif (!clk_set_rate(host->ciu_clk, target_hz)) {\n"
    "\t\t\thost->bus_hz = clk_get_rate(host->ciu_clk);\n"
    "\t\t\thost->current_speed = 0;\n"
    "\t\t}\n"
    "\t}\n"
    "}"
)
assert old_mmc_priv_and_ios in ms, "Expected dw_mci_hi3798cv200_set_ios block"
ms = ms.replace(old_mmc_priv_and_ios, new_mmc_priv_and_ios, 1)

old_mmc_init_tail = (
    "\thost->priv = priv;\n"
    "\treturn 0;"
)
new_mmc_init_tail = (
    "\t{\n"
    "\t\tstatic const u8 hs_pads[] = { 0, 1, 2, 3, 4, 5, 6, 7, 9, 10 };\n"
    "\t\tvoid __iomem *sc = ioremap(0xf80000f4UL, 0x4UL);\n"
    "\t\tvoid __iomem *pad = ioremap(0xf8a21000UL, 0x40UL);\n"
    "\t\tint k;\n\n"
    "\t\tpriv->io_1v8 = sc ? (readl(sc) & 0x1U) : 1U;\n"
    "\t\tif (sc)\n"
    "\t\t\tiounmap(sc);\n"
    "\t\tif (pad) {\n"
    "\t\t\tfor (k = 0; k < ARRAY_SIZE(hs_pads); k++) {\n"
    "\t\t\t\tu32 off = (u32)hs_pads[k] * 4U;\n"
    "\t\t\t\tu32 v = (readl(pad + off) & ~0xf0U) | 0x1d0U;\n"
    "\t\t\t\twritel(v, pad + off);\n"
    "\t\t\t}\n"
    "\t\t\tiounmap(pad);\n"
    "\t\t}\n"
    "\t}\n"
    "\tclk_set_phase(priv->drive_clk, 180);\n"
    "\tclk_set_phase(priv->sample_clk, 45);\n"
    "\tdev_info(host->dev, \"CT1105-SB eMMC phase/pad init ready (io_1v8=%u, bus_hz=%u)\\n\",\n"
    "\t\t priv->io_1v8, host->bus_hz);\n"
    "\thost->priv = priv;\n"
    "\treturn 0;"
)
assert old_mmc_init_tail in ms, "Expected dw_mci_hi3798cv200_init tail"
ms = ms.replace(old_mmc_init_tail, new_mmc_init_tail, 1)
mmc_f.write_text(ms)

print("[guest] Patched v7 Kconfig/Makefile (with DRM_CT1105_VDP), xhci-histb.c, btusb.c, crg-hi3798cv200.c, pcie-histb.c, realtek.c, hix5hd2_gmac.c, and dw_mmc-hi3798cv200.c cleanly!")
PY

O="$K/out-ct1105-bt-usb2hs"
run_kconfig "$O" "$C/gki_defconfig" "$C/tv_gki.fragment" "$IN/ct1105_sb_v7.fragment"
"$K/common/scripts/diffconfig" "$K/out-base/.config" "$O/.config" > "$O/diffconfig.txt"

python3 - "$O/.config" "$IN/ct1105_sb_v7.required" <<'PY'
import sys
from pathlib import Path
cfg = set(Path(sys.argv[1]).read_text().splitlines())
req = [l.strip() for l in Path(sys.argv[2]).read_text().splitlines() if l.strip() and not l.strip().startswith("#")]
missing = [k for k in req if k not in cfg]
if missing:
    print("MISSING REQUIRED KERNEL CONFIGS:", missing, file=sys.stderr)
    sys.exit(1)
print(f"[guest] Verified all {len(req)} required CT1105-SB v7 configs =y!")
PY

echo "[guest] Building ARM64 Image + Image.gz incrementally with -j$(nproc)..."
(cd "$K/common" && KCONFIG_CONFIG="$O/.config" make O="$O" ARCH=arm64 LLVM=1 \
  HOSTCC=host-clang HOSTCXX=host-clang++ \
  KCFLAGS="-D__ANDROID_COMMON_KERNEL__" \
  "HOSTLDLIBS_gendwarfksyms=-L/usr/lib/aarch64-linux-gnu -ldw -lelf -lz" \
  -j"$(nproc)" Image Image.gz) > "$O/build-v7.log" 2>&1 || {
  restore_orig
  tail -n 80 "$O/build-v7.log"
  exit 1
}
restore_orig
echo "[guest] Incremental Kernel Image v7 build succeeded!"

for dts_base in hi3798cv200-ct1105-sb-v7{,-panfrost}-usb2hs{,-speaker}; do
  echo "[guest] Compiling ${dts_base}.dtb (-S 0x5000)..."
  clang -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
    -I"$IN" \
    -I"$K/common/scripts/dtc/include-prefixes" \
    -I"$K/common/arch/arm64/boot/dts/hisilicon" \
    "$IN/${dts_base}.dts" -o "$O/${dts_base}.pre.dts"
  dtc -I dts -O dtb -S 0x5000 -o "$O/${dts_base}.dtb" "$O/${dts_base}.pre.dts"
  dtc -I dtb -O dts -o "$O/${dts_base}.roundtrip.dts" "$O/${dts_base}.dtb"
done

rm -rf "$W/outputs-v7"
mkdir -p "$W/outputs-v7"
cp "$O/arch/arm64/boot/Image" "$O/arch/arm64/boot/Image.gz" "$O/System.map" "$O/diffconfig.txt" \
   "$O/hi3798cv200-ct1105-sb-v7-usb2hs.dtb" "$O/hi3798cv200-ct1105-sb-v7-usb2hs.roundtrip.dts" \
   "$O/hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dtb" "$O/hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.roundtrip.dts" \
   "$W/outputs-v7/"
cp "$O"/hi3798cv200-ct1105-sb-v7{,-panfrost}-usb2hs-speaker.dtb "$W/outputs-v7/"
cp "$O/.config" "$W/outputs-v7/config"
tail -n 30 "$O/build-v7.log" > "$W/outputs-v7/build-tail.log"
ls -lh "$W/outputs-v7/"
stat -c "Image bytes: %s, Image.gz bytes: %s" "$W/outputs-v7/Image" "$W/outputs-v7/Image.gz"
GUEST_EOF

echo "[3/4] Copying v7 kernel and default / speaker DTBs to $OUT_HOST..."
cp "$WORK_HOST/outputs-v7/"* "$OUT_HOST/"
ls -lh "$OUT_HOST"
shasum -a 256 "$OUT_HOST/Image" "$OUT_HOST"/hi3798cv200-ct1105-sb-v7{,-panfrost}-usb2hs{,-speaker}.dtb
echo "[DONE] v7 kernel and four DTBs ready in $OUT_HOST!"
