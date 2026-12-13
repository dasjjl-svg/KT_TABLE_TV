#!/usr/bin/env python3
"""Compile and structurally verify the CT1105-SB real-hardware bring-up DTBs.

Produces:
  1. hi3798cv200-ct1105-sb-bringup.dtb  - Default safe bring-up DTB (Mali-T720 disabled so
                                          simpledrm owns /dev/dri/card0 deterministically)
  2. hi3798cv200-ct1105-sb-panfrost.dtb - Companion DTB with Mali-T720 (0xf9200000) enabled
                                          for post-bringup Panfrost GPU testing (zero rebuild)

Verifies every enabled hardware node, I2C/GPIO controller base against stock g_I2cPhyAddr /
g_GpioPhyAddr, memory reservation, VDP simple-framebuffer scanout node, and KT IR keymap.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
DTS = HERE / "hi3798cv200-ct1105-sb-bringup.dts"
DTS_PANFROST = HERE / "hi3798cv200-ct1105-sb-panfrost.dts"
STOCK_DTB = ROOT / "runtime/bootloader-analysis/kernel/mmcblk0p18-007fb738.dtb"
STOCK_IOMEM = ROOT / "runtime/system-backup/captures/de9024607faf4a8d84115ea818225ded/files/proc_iomem.bin"
OUT_DIR = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-bringup"

WSL_ACK_ROOT = "/home/user/ct1105/ack"
MAC_ACK_KERNEL = Path("${LINEAGE_SOURCE_ROOT}/kernel-source/android-common-793c58ba801e0ec6ed0c3b71d1a1f091a42d299c")
MAC_ABI_WORK = ROOT / "runtime/lineage-23.2/host/abi-linux-run02/work"
MAC_LIMACTL = ROOT / "hardware/tooling/lima/bin/limactl"
MAC_LIMA_HOME = ROOT / "runtime/abi-linux/l"
FASTBOOT_FDT_MAX_BYTES = 0x20000  # 128 KiB window reserved by Fastboot at 0x00010100


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def win_to_wsl(p: Path) -> str:
    s = p.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def parse_fdt(blob: bytes):
    magic, size, off_struct, off_strings, reserve, version, _, _, strings_size, struct_size = struct.unpack_from(">10I", blob)
    assert magic == 0xD00DFEED and size == len(blob) and version == 17, "invalid FDT header"
    assert off_struct + struct_size <= size and off_strings + strings_size <= size, "FDT overflow"
    reserves, pos = [], reserve
    while pos + 16 <= len(blob):
        start, count = struct.unpack_from(">QQ", blob, pos)
        pos += 16
        if start == 0 and count == 0:
            break
        reserves.append((start, count))
    strings = blob[off_strings : off_strings + strings_size]
    pos, end, stack, nodes = off_struct, off_struct + struct_size, [], {}
    while pos < end:
        token = struct.unpack_from(">I", blob, pos)[0]
        pos += 4
        if token == 1:
            stop = blob.index(b"\0", pos, end)
            stack.append(blob[pos:stop].decode("ascii"))
            nodes["/" + "/".join(stack[1:])] = {}
            pos = (stop + 4) & ~3
        elif token == 2:
            stack.pop()
        elif token == 3:
            length, name_offset = struct.unpack_from(">II", blob, pos)
            pos += 8
            name = strings[name_offset : strings.index(b"\0", name_offset)].decode("ascii")
            nodes["/" + "/".join(stack[1:])][name] = blob[pos : pos + length]
            pos = (pos + length + 3) & ~3
        elif token == 4:
            continue
        elif token == 9:
            assert not stack
            return nodes, reserves
        else:
            raise ValueError(f"unexpected FDT token {token}")
    raise ValueError("missing FDT end token")


def cells(raw: bytes):
    assert len(raw) % 4 == 0
    return list(struct.unpack(">" + "I" * (len(raw) // 4), raw))


def validate(dtb_bytes: bytes, expect_gpu_enabled: bool = False):
    assert len(dtb_bytes) <= FASTBOOT_FDT_MAX_BYTES, f"DTB {len(dtb_bytes)} exceeds Fastboot 128 KiB window"
    nodes, reserves = parse_fdt(dtb_bytes)
    _, stock_reserves = parse_fdt(STOCK_DTB.read_bytes())
    iomem = STOCK_IOMEM.read_text(encoding="utf-8")

    # Memory & reservations
    assert reserves == stock_reserves == [(0, 0x10000), (0x0FFF0000, 0x100000)], f"memreserve mismatch: {reserves}"
    ram = re.findall(r"^([0-9a-f]+)-([0-9a-f]+) : System RAM$", iomem, re.M)
    assert ram == [("00000000", "7befffff")]
    assert cells(nodes["/memory@0"]["reg"]) == [0, 0, 0, 0x7BF00000]

    # VDP G0 -> simpledrm scanout reservation & chosen framebuffer node
    rmem = nodes["/reserved-memory/framebuffer@3e000000"]
    assert cells(rmem["reg"]) == [0, 0x3E000000, 0, 0x01000000]
    assert "no-map" in rmem
    assert 0x3E000000 + 0x01000000 <= 0x40000000, "Framebuffer reservation exceeds 1 GiB DMA aperture"

    chosen = nodes["/chosen"]
    assert "ranges" in chosen and cells(chosen["#address-cells"]) == [2] and cells(chosen["#size-cells"]) == [2]
    sfb = nodes["/chosen/framebuffer@3e000000"]
    assert sfb["compatible"] == b"simple-framebuffer\0"
    assert cells(sfb["reg"]) == [0, 0x3E000000, 0, 1920 * 1080 * 4]
    assert cells(sfb["width"]) == [1920]
    assert cells(sfb["height"]) == [1080]
    assert cells(sfb["stride"]) == [7680]
    assert sfb["format"] == b"a8r8g8b8\0"

    # CPUs, PSCI, GIC, Timer
    assert nodes["/psci"]["compatible"] == b"arm,psci-0.2\0"
    assert nodes["/psci"]["method"] == b"smc\0"
    for i in range(4):
        assert cells(nodes[f"/cpus/cpu@{i}"]["reg"]) == [0, i]
        assert nodes[f"/cpus/cpu@{i}"]["enable-method"] == b"psci\0"
    assert cells(nodes["/interrupt-controller@f1001000"]["reg"]) == [0, 0xF1001000, 0, 0x1000, 0, 0xF1002000, 0, 0x2000]
    assert "interrupts" not in nodes["/interrupt-controller@f1001000"]
    assert cells(nodes["/timer"]["interrupts"]) == [1, 13, 0xF04, 1, 14, 0xF04]
    assert cells(nodes["/timer"]["clock-frequency"]) == [24000000]

    # SoC range + DMA aperture
    soc = "/soc@f0000000"
    assert cells(nodes[soc]["ranges"]) == [0, 0, 0xF0000000, 0x10000000]
    assert cells(nodes[soc]["dma-ranges"]) == [0, 0, 0, 0x40000000]

    def is_okay(path: str) -> bool:
        p = path
        while True:
            if nodes[p].get("status", b"okay\0") not in (b"okay\0", b"ok\0"):
                return False
            if p == "/":
                return True
            p = p.rsplit("/", 1)[0] or "/"

    # Required enabled CT1105-SB hardware peripherals + I2C0..4 + GPIO0..12 + simple-framebuffer
    required_enabled = [
        "/chosen/framebuffer@3e000000",
        soc + "/clock-reset-controller@8a22000",
        soc + "/system-controller@8000000",
        soc + "/peripheral-controller@8a20000",
        soc + "/pinconf@8a21000",
        soc + "/serial@8b00000",
        soc + "/serial@8b02000",
        soc + "/i2c@8b10000",
        soc + "/i2c@8b11000",
        soc + "/i2c@8b12000",
        soc + "/i2c@8b13000",
        soc + "/i2c@8b14000",
        soc + "/gpio@8b20000",
        soc + "/gpio@8b21000",
        soc + "/gpio@8b22000",
        soc + "/gpio@8b23000",
        soc + "/gpio@8b24000",
        soc + "/gpio@8004000",
        soc + "/gpio@8b26000",
        soc + "/gpio@8b27000",
        soc + "/gpio@8b28000",
        soc + "/gpio@8b29000",
        soc + "/gpio@8b2a000",
        soc + "/gpio@8b2b000",
        soc + "/gpio@8b2c000",
        soc + "/mmc@9830000",
        soc + "/ethernet@9841000",
        soc + "/usb@9880000",
        soc + "/usb@9890000",
        soc + "/usb@98a0000",
        soc + "/usb@98b0000",
        soc + "/pcie@9860000",
        soc + "/ir@8001000",
    ]
    for p in required_enabled:
        assert p in nodes and is_okay(p), f"missing/disabled required node: {p}"

    assert nodes[soc + "/ir@8001000"]["linux,rc-map-name"] == b"rc-kt-ct1105\0"

    # Verify disabled nodes stay disabled (no Poplar / unverified hardware leakage)
    for p in (soc + "/ethernet@9840000", soc + "/mmc@9820000", soc + "/spi@8b1a000"):
        assert not is_okay(p), f"unexpectedly enabled node: {p}"
    assert is_okay(soc + "/gpu@9200000") == expect_gpu_enabled, (
        f"gpu@9200000 status mismatch (expected {expect_gpu_enabled})"
    )

    # Verify exact register bases match stock proc_iomem.bin + stock g_I2cPhyAddr / g_GpioPhyAddr
    expected_phys = {
        soc + "/serial@8b00000": 0xF8B00000,
        soc + "/serial@8b02000": 0xF8B02000,
        soc + "/i2c@8b10000": 0xF8B10000,
        soc + "/i2c@8b11000": 0xF8B11000,
        soc + "/i2c@8b12000": 0xF8B12000,
        soc + "/i2c@8b13000": 0xF8B13000,
        soc + "/i2c@8b14000": 0xF8B14000,
        soc + "/gpio@8b20000": 0xF8B20000,
        soc + "/gpio@8b21000": 0xF8B21000,
        soc + "/gpio@8b22000": 0xF8B22000,
        soc + "/gpio@8b23000": 0xF8B23000,
        soc + "/gpio@8b24000": 0xF8B24000,
        soc + "/gpio@8004000": 0xF8004000,
        soc + "/gpio@8b26000": 0xF8B26000,
        soc + "/gpio@8b27000": 0xF8B27000,
        soc + "/gpio@8b28000": 0xF8B28000,
        soc + "/gpio@8b29000": 0xF8B29000,
        soc + "/gpio@8b2a000": 0xF8B2A000,
        soc + "/gpio@8b2b000": 0xF8B2B000,
        soc + "/gpio@8b2c000": 0xF8B2C000,
        soc + "/mmc@9830000": 0xF9830000,
        soc + "/ethernet@9841000": 0xF9841000,
        soc + "/pcie@9860000": 0xF9860000,
        soc + "/usb@9880000": 0xF9880000,
        soc + "/usb@9890000": 0xF9890000,
        soc + "/usb@98a0000": 0xF98A0000,
        soc + "/usb@98b0000": 0xF98B0000,
    }
    for path, phys in expected_phys.items():
        actual_phys = 0xF0000000 + cells(nodes[path]["reg"])[0]
        assert actual_phys == phys, f"{path}: expected {hex(phys)}, got {hex(actual_phys)}"

    # Verify every enabled gpio-ranges property is a clean multiple of 4 cells (catches hi3798cv200.dtsi gpio9 bug)
    for path, props in nodes.items():
        if is_okay(path) and "gpio-ranges" in props:
            assert len(cells(props["gpio-ranges"])) % 4 == 0, f"malformed gpio-ranges in {path}"

    # Verify eMMC conservative speed & 8-bit width
    emmc = nodes[soc + "/mmc@9830000"]
    assert cells(emmc["bus-width"]) == [8]
    assert cells(emmc["max-frequency"]) == [100000000]
    assert "non-removable" in emmc

    # Verify gmac1 RGMII + PHY@3
    gmac1 = nodes[soc + "/ethernet@9841000"]
    assert gmac1["phy-mode"] == b"rgmii\0"
    assert cells(nodes[soc + "/ethernet@9841000/phy@3"]["reg"]) == [3]

    # Verify no Poplar strings, no unverified GPIO consumers, no device-identifying secrets
    assert not any(b"poplar" in v.lower() for props in nodes.values() for v in props.values()), "Poplar reference leaked"
    enabled_compat = sorted(p for p, props in nodes.items() if "compatible" in props and is_okay(p))
    assert not any("gpios" in k for p in enabled_compat for k in nodes[p]), "unverified GPIO consumer enabled"
    forbidden = {"serial-number", "mac-address", "local-mac-address", "wifi-password", "ssid"}
    assert not any(forbidden & set(props) for props in nodes.values()), "identifying property present"

    return {
        "status": "passed",
        "dtb_bytes": len(dtb_bytes),
        "dtb_sha256": sha256(dtb_bytes),
        "fastboot_128k_limit_ok": len(dtb_bytes) <= FASTBOOT_FDT_MAX_BYTES,
        "memory_bytes": 0x7BF00000,
        "memreserve": [{"start": hex(a), "bytes": hex(b)} for a, b in reserves],
        "vdp_simplefb_reserved": {"phys": "0x3e000000", "bytes": "0x1000000", "scanout_bytes": "0x7e9000", "no_map": True},
        "ir_rc_map_name": "rc-kt-ct1105",
        "i2c_controllers_enabled": 5,
        "gpio_banks_enabled": 13,
        "dma_aperture_bytes": 0x40000000,
        "enabled_compatible_nodes": enabled_compat,
        "gpu_mali_t720_enabled": expect_gpu_enabled,
        "poplar_properties_imported": False,
        "device_accessed": False,
    }


def compile_in_wsl_or_linux(dts_path: Path, pre_dts: Path, out_dtb: Path, rt_dts: Path) -> str:
    inc_here = win_to_wsl(HERE) if os.name == "nt" else str(HERE)
    if os.name == "nt":
        dts_w = win_to_wsl(dts_path)
        pre_w = win_to_wsl(pre_dts)
        dtb_w = win_to_wsl(out_dtb)
        rt_w = win_to_wsl(rt_dts)
        cmd = (
            f"set -euo pipefail; "
            f"CLANG={WSL_ACK_ROOT}/prebuilts/clang/host/linux-x86/clang-r536225/bin/clang; "
            f"K={WSL_ACK_ROOT}/common; "
            f"DTC=$(command -v dtc || ls /home/user/ct1105/android/prebuilts/misc/linux-x86/dtc/dtc {WSL_ACK_ROOT}/out-ct1105-*/scripts/dtc/dtc 2>/dev/null | head -1); "
            f"\"$CLANG\" -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp "
            f"-I\"{inc_here}\" -I\"$K/scripts/dtc/include-prefixes\" -I\"$K/arch/arm64/boot/dts/hisilicon\" "
            f"\"{dts_w}\" -o \"{pre_w}\"; "
            f"\"$DTC\" --version; "
            f"\"$DTC\" -I dts -O dtb -o \"{dtb_w}\" \"{pre_w}\"; "
            f"\"$DTC\" -I dtb -O dts -o \"{rt_w}\" \"{dtb_w}\""
        )
        proc = subprocess.run(["wsl", "-d", "ct1105", "-e", "bash", "-lc", cmd], text=True, capture_output=True)
    elif sys.platform == "darwin":
        clang = shutil.which("clang") or "/usr/bin/clang"
        assert MAC_ACK_KERNEL.is_dir(), f"Missing Mac ACK kernel source: {MAC_ACK_KERNEL}"
        subprocess.run(
            [
                clang, "-E", "-nostdinc", "-undef", "-D__DTS__", "-x", "assembler-with-cpp",
                f"-I{inc_here}",
                f"-I{MAC_ACK_KERNEL / 'scripts/dtc/include-prefixes'}",
                f"-I{MAC_ACK_KERNEL / 'arch/arm64/boot/dts/hisilicon'}",
                str(dts_path), "-o", str(pre_dts),
            ],
            check=True,
        )
        local_dtc = shutil.which("dtc")
        if local_dtc:
            v = subprocess.run([local_dtc, "--version"], text=True, capture_output=True, check=True)
            subprocess.run([local_dtc, "-I", "dts", "-O", "dtb", "-o", str(out_dtb), str(pre_dts)], check=True)
            subprocess.run([local_dtc, "-I", "dtb", "-O", "dts", "-o", str(rt_dts), str(out_dtb)], check=True)
            return (v.stdout + v.stderr).strip()
        # Fallback to dtc inside the Lima 'abi' VM via /work staging
        lima_stage = MAC_ABI_WORK / "ct1105-sb-bringup-dtb"
        lima_stage.mkdir(parents=True, exist_ok=True)
        guest_pre = lima_stage / pre_dts.name
        guest_dtb = lima_stage / out_dtb.name
        guest_rt = lima_stage / rt_dts.name
        guest_pre.write_bytes(pre_dts.read_bytes())
        env = dict(os.environ, LIMA_HOME=str(MAC_LIMA_HOME))
        g_dir = "/work/ct1105-sb-bringup-dtb"
        dtc_cmd = (
            f"set -euo pipefail; dtc --version; "
            f"dtc -I dts -O dtb -o '{g_dir}/{out_dtb.name}' '{g_dir}/{pre_dts.name}'; "
            f"dtc -I dtb -O dts -o '{g_dir}/{rt_dts.name}' '{g_dir}/{out_dtb.name}'"
        )
        proc = subprocess.run([str(MAC_LIMACTL), "shell", "abi", "--", "bash", "-lc", dtc_cmd],
                              env=env, text=True, capture_output=True)
        if proc.returncode == 0:
            out_dtb.write_bytes(guest_dtb.read_bytes())
            rt_dts.write_bytes(guest_rt.read_bytes())
    else:
        ack = Path(WSL_ACK_ROOT)
        clang = ack / "prebuilts/clang/host/linux-x86/clang-r536225/bin/clang"
        k = ack / "common"
        dtc = (
            shutil.which("dtc")
            or "/home/user/ct1105/android/prebuilts/misc/linux-x86/dtc/dtc"
        )
        subprocess.run(
            [
                str(clang), "-E", "-nostdinc", "-undef", "-D__DTS__", "-x", "assembler-with-cpp",
                f"-I{inc_here}",
                f"-I{k / 'scripts/dtc/include-prefixes'}",
                f"-I{k / 'arch/arm64/boot/dts/hisilicon'}",
                str(dts_path), "-o", str(pre_dts),
            ],
            check=True,
        )
        v = subprocess.run([dtc, "--version"], text=True, capture_output=True, check=True)
        subprocess.run([dtc, "-I", "dts", "-O", "dtb", "-o", str(out_dtb), str(pre_dts)], check=True)
        subprocess.run([dtc, "-I", "dtb", "-O", "dts", "-o", str(rt_dts), str(out_dtb)], check=True)
        return (v.stdout + v.stderr).strip()

    if proc.returncode != 0:
        sys.stderr.write(proc.stdout + proc.stderr)
        sys.exit(proc.returncode)
    return (proc.stdout + proc.stderr).strip()


def build_variant(stage_dir: Path, dts_path: Path, stem: str, expect_gpu_enabled: bool):
    pre_dts = stage_dir / f"{stem}.preprocessed.dts"
    out_dtb = stage_dir / f"{stem}.dtb"
    rt_dts = stage_dir / f"{stem}.roundtrip.dts"
    dtc_out = compile_in_wsl_or_linux(dts_path, pre_dts, out_dtb, rt_dts)
    dtb_bytes = out_dtb.read_bytes()
    report = validate(dtb_bytes, expect_gpu_enabled=expect_gpu_enabled)
    report["dts_path"] = dts_path.relative_to(ROOT).as_posix()
    report["dts_sha256"] = sha256(dts_path.read_bytes())
    report["dtc_output"] = dtc_out
    for src in (pre_dts, out_dtb, rt_dts):
        (OUT_DIR / src.name).write_bytes(src.read_bytes())
    return report


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ct1105-dtb-", dir=str(OUT_DIR)) as tmp:
        stage_dir = Path(tmp)
        primary_report = build_variant(stage_dir, DTS, "hi3798cv200-ct1105-sb-bringup", expect_gpu_enabled=False)
        panfrost_report = build_variant(stage_dir, DTS_PANFROST, "hi3798cv200-ct1105-sb-panfrost", expect_gpu_enabled=True)
        primary_report["companion_panfrost_dtb"] = {
            "dtb_path": "runtime/lineage-23.2/kernel/ct1105-sb-bringup/hi3798cv200-ct1105-sb-panfrost.dtb",
            "dtb_bytes": panfrost_report["dtb_bytes"],
            "dtb_sha256": panfrost_report["dtb_sha256"],
            "gpu_mali_t720_enabled": panfrost_report["gpu_mali_t720_enabled"],
        }
        (OUT_DIR / "validation.json").write_text(json.dumps(primary_report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(primary_report, indent=2))


if __name__ == "__main__":
    main()
