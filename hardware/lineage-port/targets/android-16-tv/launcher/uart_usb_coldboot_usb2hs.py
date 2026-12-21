#!/usr/bin/env python3
"""CT1105-SB Live-USB Coldboot Launcher with Stock USB2 High-Speed (480 Mbps) + USB3 Host Calibration.

Wraps the co-located `uart_usb_coldboot.py` without modifying any candidate files or touching flash:
  1. Resolves `uart_usb_coldboot.py` and `LAUNCH_MANIFEST.json` from its own directory first
     (so each candidate directory validates and boots its own `recovery.img` / `recovery-panfrost.img`,
     never silently falling back to an older v3 manifest).
  2. Preserves exact `usb stop force` + CRG46/47 reset readback before touching anything.
  3. Executes the stock Hi3798CV200 `hiclk_enable_usb2` + `hiclk_enable_usb3_host0/1` calibration
     stub in scratch RAM (0x03000100), keeping EHCI USBCMD.RS=0 and OHCI HcControl=0 during bootm.
  4. Removes `phys` / `phy-names` from usb@9880000..98b0000 in RAM FDT so generic phy-hisi-inno-usb2
     does not overwrite InnoPHY reg 0x06=0x07 back to 0x04 or swap port0/port1 resets.
  5. Re-verifies full FDT eMMC (`mmc@9830000`) hardware isolation readback before `bootm`.
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def resolve_base_launcher_dir(here: Path | None = None) -> Path:
    d = (here or HERE).resolve()
    if (d / "uart_usb_coldboot.py").is_file():
        return d
    fallback = d.parent / "candidate-20261130-bootopt-v3"
    if (fallback / "uart_usb_coldboot.py").is_file():
        return fallback
    raise FileNotFoundError(f"uart_usb_coldboot.py not found in {d}")


def resolve_default_manifest(argv: list[str], here: Path | None = None) -> Path | None:
    """Return co-located manifest when present and --payload-manifest was not explicitly passed."""
    for a in argv:
        if a == "--payload-manifest" or a.startswith("--payload-manifest="):
            return None
    d = (here or HERE).resolve()
    want_panfrost = False
    for idx, a in enumerate(argv):
        if a == "--image" and idx + 1 < len(argv) and "panfrost" in argv[idx + 1]:
            want_panfrost = True
        elif a.startswith("--image=") and "panfrost" in a:
            want_panfrost = True
    manifest_name = "LAUNCH_MANIFEST_PANFROST.json" if want_panfrost else "LAUNCH_MANIFEST.json"
    local_manifest = d / manifest_name
    if local_manifest.is_file():
        return local_manifest
    if want_panfrost and (d / "LAUNCH_MANIFEST.json").is_file():
        return d / "LAUNCH_MANIFEST.json"
    return None


BASE_DIR = resolve_base_launcher_dir(HERE)
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
import uart_usb_coldboot as base  # noqa: E402

CACHE_SYNC_03000000 = [0xE3A00403, 0xE2801B02, 0xEE070F3A, 0xE2800020, 0xE1500001, 0x3AFFFFFB, 0xE3A00000, 0xEE070F15, 0xF57FF04F, 0xF57FF06F, 0xE12FFF1E]
USB_HS_STUB_03000100 = [
    0xE92D4FF8, 0xE28DB020, 0xE59F63C8, 0xE5960008, 0xE3800A33, 0xE5860008,
    0xE30C0350, 0xEB0000F3, 0xE596000C, 0xE3800E21, 0xE586000C, 0xE30C0350,
    0xEB0000EE, 0xE59F53A0, 0xE30F1DF6, 0xE34F1FFF, 0xE595000C, 0xE0000001,
    0xE3800008, 0xE585000C, 0xE3070530, 0xEB0000E5, 0xE596000C, 0xE30886A0,
    0xE3408001, 0xE3800001, 0xE586000C, 0xE1A00008, 0xEB0000DE, 0xE596000C,
    0xE30297C0, 0xE3409009, 0xE3C00010, 0xE586000C, 0xE1A00009, 0xEB0000D7,
    0xE1A00005, 0xE3A01000, 0xE3A02006, 0xE3A03004, 0xE3A04000, 0xEB0000DE,
    0xE1A00009, 0xEB0000CF, 0xE1A00005, 0xE3A01001, 0xE3A02000, 0xE3A0301C,
    0xEB0000D7, 0xE1A00005, 0xE3A01000, 0xE3A02006, 0xE3A03007, 0xEB0000D2,
    0xE1A00005, 0xE3A01001, 0xE3A02007, 0xE3A03000, 0xEB0000CD, 0xE1A00005,
    0xE3A01000, 0xE3A0200A, 0xE3A030AB, 0xEB0000C8, 0xE1A00005, 0xE3A01001,
    0xE3A02011, 0xE3A03040, 0xEB0000C3, 0xE1A00005, 0xE3A01001, 0xE3A02010,
    0xE3A03041, 0xEB0000BE, 0xE596000C, 0xE3C00C02, 0xE586000C, 0xE1A00009,
    0xEB0000AC, 0xE5960008, 0xE380003F, 0xE5860008, 0xE30E0A60, 0xEB0000A7,
    0xE5960008, 0xE3C00A33, 0xE5860008, 0xE30E0A60, 0xEB0000A2, 0xE59F0274,
    0xE3A02000, 0xE3A0301C, 0xE5901000, 0xE3C11031, 0xE5801000, 0xE59F0260,
    0xE3A01000, 0xE5804000, 0xE1A00005, 0xEB0000A4, 0xE1A00005, 0xE3A01000,
    0xE3A02007, 0xE3A03000, 0xEB00009F, 0xE1A00005, 0xE3A01000, 0xE3A02011,
    0xE3A03040, 0xEB00009A, 0xE596000C, 0xE3C00C01, 0xE586000C, 0xE1A00009,
    0xEB000088, 0xE59600D8, 0xE3800008, 0xE58600D8, 0xE3070530, 0xEB000083,
    0xE59600D8, 0xE3800001, 0xE58600D8, 0xE30E0A60, 0xEB00007E, 0xE59600D8,
    0xE309A3E0, 0xE340A004, 0xE3C00010, 0xE58600D8, 0xE1A0000A, 0xEB000077,
    0xE5960000, 0xE3800061, 0xE5860000, 0xE3070530, 0xEB000072, 0xE5960000,
    0xE3C00A01, 0xE5860000, 0xE30E0A60, 0xEB00006D, 0xE3000000, 0xE3A01001,
    0xE34F098A, 0xEB000087, 0xE5960000, 0xE380001E, 0xE5860000, 0xE1A0000A,
    0xEB000064, 0xE59F0184, 0xE3004000, 0xE3424310, 0xE3841702, 0xE5804000,
    0xE5801004, 0xE5150118, 0xE2007B06, 0xE3570B02, 0x1595001C, 0x13800020,
    0x1585001C, 0xE596000C, 0xE3800004, 0xE586000C, 0xE1A00008, 0xEB000053,
    0xE596000C, 0xE3C00040, 0xE586000C, 0xE1A00008, 0xEB00004E, 0xE2855004,
    0xE3A01000, 0xE3A02006, 0xE3A03004, 0xE1A00005, 0xEB000055, 0xE3010A80,
    0xE3400006, 0xEB000045, 0xE1A00005, 0xE3A01000, 0xE3A02000, 0xE3A0301C,
    0xEB00004D, 0xE1A00005, 0xE3A01000, 0xE3A02005, 0xE3A03092, 0xEB000048,
    0xE1A00005, 0xE3A01000, 0xE3A02006, 0xE3A03006, 0xEB000043, 0xE1A00005,
    0xE3A01000, 0xE3A0200A, 0xE3A030AB, 0xEB00003E, 0xE1A00005, 0xE3A01000,
    0xE3A02007, 0xE3A03000, 0xEB000039, 0xE1A00005, 0xE3A01000, 0xE3A02011,
    0xE3A03047, 0xEB000034, 0xE596000C, 0xE3C00B01, 0xE586000C, 0xE1A00009,
    0xEB000022, 0xE5960000, 0xE3800861, 0xE5860000, 0xE3070530, 0xEB00001D,
    0xE5960000, 0xE3C00201, 0xE5860000, 0xE30E0A60, 0xEB000018, 0xE2470B02,
    0xE16F0F10, 0xE1A012A0, 0xE3000000, 0xE34F098B, 0xEB000030, 0xE5960000,
    0xE380081E, 0xE5860000, 0xE1A0000A, 0xEB00000D, 0xE59F002C, 0xE2841702,
    0xE5804000, 0xE5801004, 0xE3A00000, 0xF57FF04F, 0xE24BD01C, 0xE8BD8FF0,
    0xF8A220B0, 0xF8A20120, 0xF9890010, 0xF9880004, 0xF98AC108, 0xF98BC108,
    0xE92D4C00, 0xE28DB004, 0xE3A01000, 0xE58D1000, 0xE59D1000, 0xE1510000,
    0x2A000003, 0xE320F000, 0xE59D1000, 0xE2811001, 0xEAFFFFF7, 0xE1A0D00B,
    0xE8BD8800, 0xE92D4C70, 0xE28DB010, 0xE1A04000, 0xE1830402, 0xE1805801,
    0xE3A00F7D, 0xE385660A, 0xE5846000, 0xEBFFFFE9, 0xE385060E, 0xE5840000,
    0xE3A00F7D, 0xEBFFFFE5, 0xE5846000, 0xE3A00E7D, 0xE8BD4C70, 0xEAFFFFE1,
    0xE92D4800, 0xE1A0B00D, 0xE3A02CC2, 0xE1A03000, 0xE7B32002, 0xE1A0C000,
    0xE3510000, 0xE3C22161, 0xE5832000, 0xE30C2110, 0xE3A03001, 0xE7BC2002,
    0xE7CD2613, 0xE58C2000, 0x08BD8800, 0xE30C12C0, 0xE30F2FE9, 0xE7B01001,
    0xE34F2FFD, 0xE0011002, 0xE3811012, 0xE5801000, 0xE8BD8800
]

# Secure U-Boot pre-bootm Realtek RTD2313E DDC/CI init on I2C3 (0xf8b13000 -> 0x37/0x6e):
# Calls stock U-Boot HI_UNF_I2C_Init (0x00c3be74), sends lcdpower=1 (0xe1=1),
# tsppower=1 (0xe0=1, matching stock RTD2313E sub-board init sequence on the 11.6" non-touch panel
# before BL31 warm-reset gates I2C3 under TZPC), and backlight=185 (0x10=185) via
# HI_UNF_I2C_Write (0x00c3bf68), then HI_UNF_I2C_DeInit (0x00c3be8c).
RTK_TSP_STUB_03000600 = [
    0xE92D48F0, 0xE24DD020, 0xE3030848, 0xE3021EB9, 0xE0810000, 0xE58D001C,
    0xE3000384, 0xE59F4094, 0xE3400010, 0xE28028D1, 0xE58D2018, 0xE3032748,
    0xE0812002, 0xE28D3008, 0xE58D2014, 0xE280260D, 0xE8A30007, 0xE12FFF34,
    0xE28450F4, 0xE3A07006, 0xE3A00003, 0xE3A0106E, 0xE3A02051, 0xE3A03001,
    0xE28D6018, 0xE1CD60F0, 0xE12FFF35, 0xE3A00003, 0xE3A0106E, 0xE3A02051,
    0xE3A03001, 0xE28D6010, 0xE1CD60F0, 0xE12FFF35, 0xE3A00003, 0xE3A0106E,
    0xE3A02051, 0xE3A03001, 0xE28D6008, 0xE1CD60F0, 0xE12FFF35, 0xE2840018,
    0xE12FFF30, 0xE3A00000, 0xE28DD020, 0xE8BD88F0, 0x00C3BE74,
]

_ORIG_VALIDATE = base.validate_command
_ORIG_PREPARE = base.prepare_usb_handoff
_ORIG_SEND_REGION = getattr(base, "send_region", None)


def send_region_usb2hs(ser, fp, addr: int, data: bytes, name: str) -> bool:
    assert _ORIG_SEND_REGION is not None
    ok = _ORIG_SEND_REGION(ser, fp, addr, data, name)
    if ok and name.startswith("3/3"):
        # Give RAM fastboot.bin time to decompress and enumerate any attached USB HID/storage
        # devices before draining late startup banner bytes until quiet for 500ms.
        time.sleep(0.75)
        quiet_since = time.monotonic()
        deadline = quiet_since + 3.0
        while time.monotonic() < deadline:
            chunk = ser.read_avail(4096)
            if chunk:
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since >= 0.50:
                break
            else:
                time.sleep(0.02)
        ser.purge()
    return ok


def validate_command_usb2hs(cmd: str) -> None:
    parts = cmd.split("; ")
    if len(parts) >= 1 and all(p.startswith("mw.l ") for p in parts):
        ok_scratch = True
        for p in parts:
            m = re.fullmatch(r"mw\.l (0x[0-9a-fA-F]+) (0x[0-9a-fA-F]+)", p)
            if not m:
                ok_scratch = False
                break
            addr, val = int(m.group(1), 16), int(m.group(2), 16)
            if val > 0xFFFFFFFF or addr % 4 or not (0x03000000 <= addr < 0x03000800):
                ok_scratch = False
                break
        if ok_scratch:
            return
    if cmd in (
        "go 0x03000000",
        "go 0x03000100",
        "go 0x03000600",
        "mw.l 0xf8a80010 0xfff9ffff",
        "md.l 0xf8a80010 1",
        "md.l 0xf8a2012c 1",
        "md.l 0xf9890010 1",
        "md.l 0xf98ac110 1",
        "md.l 0xf98bc110 1",
    ):
        return
    if cmd == "fdt rm /soc@f0000000 dma-ranges":
        return
    if re.fullmatch(r"fdt rm /soc@f0000000/usb@98[89ab]0000 (?:phys|phy-names)", cmd):
        return
    if cmd in (
        "fdt set /soc@f0000000/usb@98a0000 phys-names inno combo",
        "fdt set /soc@f0000000/usb@98b0000 phys-names inno",
    ):
        return
    _ORIG_VALIDATE(cmd)


def prepare_usb_handoff_usb2hs(ser, fp, payload: dict, bootargs: str, keep_ir: bool = True,
                               usb_device: str | None = None) -> None:
    _ORIG_PREPARE(ser, fp, payload, bootargs, True, usb_device)

    base.log_msg(fp, "[*] Secure U-Boot RTD2313E (lcdpower=1, tsppower=1, backlight=185) + 순정 USB2HS/USB3 보정 적용 중...")
    for off in range(0, len(CACHE_SYNC_03000000), 20):
        batch = [f"mw.l {0x03000000 + (off + i) * 4:#010x} {w:#010x}"
                 for i, w in enumerate(CACHE_SYNC_03000000[off:off + 20])]
        base.require_xcmd(ser, fp, "; ".join(batch), echo=False)
    for off in range(0, len(USB_HS_STUB_03000100), 20):
        batch = [f"mw.l {0x03000100 + (off + i) * 4:#010x} {w:#010x}"
                 for i, w in enumerate(USB_HS_STUB_03000100[off:off + 20])]
        base.require_xcmd(ser, fp, "; ".join(batch), echo=False)
    for off in range(0, len(RTK_TSP_STUB_03000600), 20):
        batch = [f"mw.l {0x03000600 + (off + i) * 4:#010x} {w:#010x}"
                 for i, w in enumerate(RTK_TSP_STUB_03000600[off:off + 20])]
        base.require_xcmd(ser, fp, "; ".join(batch), echo=False)

    base.require_xcmd(ser, fp, "go 0x03000000", echo=False)
    base.require_xcmd(ser, fp, "go 0x03000600", timeout_s=5.0)
    base.require_xcmd(ser, fp, "go 0x03000100", timeout_s=8.0)

    # Unlock Hi3798CV200 SEC_CFG SEC_ATTR_CTRL (0xf8a80010 = 0xfff9ffff, exact stock TrustedCore
    # sys_security_config value) so Non-Secure EL1 Linux can access HI_IR (0xf8001000),
    # I2C3 (0xf8b13000), and GPIO5 (0xf8004000) without BL32 TrustedCore.
    base.require_xcmd(ser, fp, "mw.l 0xf8a80010 0xfff9ffff", echo=False)
    sec_out = base.require_xcmd(ser, fp, "md.l 0xf8a80010 1")
    sec_rows = re.findall(r"(?im)^f8a80010:\s+([0-9a-f]{8})", sec_out)
    if len(sec_rows) != 1 or int(sec_rows[0], 16) != 0xFFF9FFFF:
        raise RuntimeError(f"SEC_CFG 0xf8a80010 unlock readback mismatch: {sec_out!r}")

    # Verify CRG46/47 clocks enabled & resets deasserted, PERI_USB3 Host mux, EHCI halted (RS=0), DWC3 GCTL=HOST
    crg_out = base.require_xcmd(ser, fp, "md.l 0xf8a220b8 2")
    crg_rows = re.findall(r"(?im)^f8a220b8:\s+([0-9a-f]{8})\s+([0-9a-f]{8})", crg_out)
    if len(crg_rows) != 1:
        raise RuntimeError("CRG46/47 readback failed after USB2HS calibration")
    crg46, crg47 = int(crg_rows[0][0], 16), int(crg_rows[0][1], 16)
    if (crg46 & 0x3303F) != 0x0003F or (crg47 & 0x755) != 0x005:
        raise RuntimeError(f"Unexpected CRG46/47 state after calibration: {crg46:#x} {crg47:#x}")

    mux_out = base.require_xcmd(ser, fp, "md.l 0xf8a2012c 1")
    mux_rows = re.findall(r"(?im)^f8a2012c:\s+([0-9a-f]{8})", mux_out)
    if len(mux_rows) != 1 or (int(mux_rows[0], 16) & 0x209) != 0x8:
        raise RuntimeError("PERI_USB3 Host mux readback mismatch")

    ehci_out = base.require_xcmd(ser, fp, "md.l 0xf9890010 1")
    ehci_rows = re.findall(r"(?im)^f9890010:\s+([0-9a-f]{8})", ehci_out)
    if len(ehci_rows) != 1 or (int(ehci_rows[0], 16) & 0x1) != 0:
        raise RuntimeError("EHCI USBCMD.RS is not halted; refusing bootm")

    for gctl_addr in ("0xf98ac110", "0xf98bc110"):
        g_out = base.require_xcmd(ser, fp, f"md.l {gctl_addr} 1")
        g_rows = re.findall(rf"(?im)^{gctl_addr[2:]}:\s+([0-9a-f]{{8}})", g_out)
        if len(g_rows) != 1 or ((int(g_rows[0], 16) >> 12) & 0x3) != 0x1:
            raise RuntimeError(f"DWC3 GCTL at {gctl_addr} is not in Host mode")

    # Remove upstream hi3798cv200.dtsi's 1 GiB dma-ranges cap if still present in FDT so all 2 GiB
    # DDR4 pages map 1:1 without SWIOTLB bounce (required for Mali-T720 Panfrost IOMMU page tables).
    base.run_xcmd(ser, fp, "fdt rm /soc@f0000000 dma-ranges", echo=False)

    # Prevent generic Linux phy-hisi-inno-usb2 from overwriting calibrated InnoPHY registers,
    # while supplying "phys-names" expected by upstream xhci-histb.c (line 53 typo) for GUSB2PHYCFG0.
    for unit in ("9880000", "9890000", "98a0000", "98b0000"):
        for prop in ("phys", "phy-names"):
            base.run_xcmd(ser, fp, f"fdt rm /soc@f0000000/usb@{unit} {prop}", echo=False)
    base.require_xcmd(ser, fp, "fdt set /soc@f0000000/usb@98a0000 phys-names inno combo", echo=False)
    base.require_xcmd(ser, fp, "fdt set /soc@f0000000/usb@98b0000 phys-names inno", echo=False)

    # Re-verify eMMC hardware isolation & /chosen integrity after FDT edits
    mmc_out = base.require_xcmd(ser, fp, "fdt print /soc@f0000000/mmc@9830000")
    if re.findall(r'(?m)^\s*status\s*=\s*"([^"\r\n]*)";', mmc_out) != ["disabled"]:
        raise RuntimeError("FDT mmc@9830000 isolation lost after USB FDT edits")
    end = payload["initrd_start"] + payload["overlay"]["ramdisk_bytes"] if payload["overlay"] else payload["initrd_end"]
    base.verify_chosen(base.require_xcmd(ser, fp, "fdt print /chosen"), payload["initrd_start"], end, bootargs)
    base.log_msg(fp, "[+] USB2 High-Speed (480 Mbps) + USB3 DWC3 Host 보정 및 내장 eMMC 격리 재검증 완료!")


base.validate_command = validate_command_usb2hs
base.prepare_usb_handoff = prepare_usb_handoff_usb2hs
if _ORIG_SEND_REGION is not None:
    base.send_region = send_region_usb2hs

if __name__ == "__main__":
    default_manifest = resolve_default_manifest(sys.argv[1:], HERE)
    if default_manifest is not None:
        sys.argv[1:1] = ["--payload-manifest", str(default_manifest)]
    here_logs = HERE / "logs"
    here_logs.mkdir(parents=True, exist_ok=True)
    base.__file__ = str(HERE / Path(__file__).name)
    raise SystemExit(base.main())
