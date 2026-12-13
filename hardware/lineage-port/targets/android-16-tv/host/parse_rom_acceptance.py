#!/usr/bin/env python3
"""Interpret a completed collect_rom_acceptance.sh transcript, without device access."""
import argparse
import json
from pathlib import Path
import re


def parse(text, nonce):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", nonce):
        raise ValueError("Invalid collection nonce")
    raw_lines = [line.rstrip("\r") for line in text.replace("\r\n", "\n").split("\n")]
    lines = [re.sub(r"\[\s*\d+\.\d+\]\[[^\]]+\][^\n]*$", "", line).rstrip("\r")
             for line in raw_lines if not re.match(r"^\[\s*\d+\.\d+\]\[[^\]]+\]", line)]
    start, end = f"CT1105_BEGIN {nonce}", f"CT1105_END {nonce}"
    if lines.count(start) != 1 or lines.count(end) != 1:
        raise ValueError("Missing or duplicated complete collection frame")
    a, b = lines.index(start), lines.index(end)
    if b <= a:
        raise ValueError("Collection frame out of order")
    fields, sections, section = {}, {}, None
    for line in lines[a + 1:b]:
        if line.startswith("CT1105_FIELD "):
            key, _, value = line[len("CT1105_FIELD "):].partition(" ")
            if key in fields:
                raise ValueError(f"Duplicate field: {key}")
            fields[key] = value
        elif line.startswith("CT1105_SECTION "):
            section = line[len("CT1105_SECTION "):]
            if section in sections:
                raise ValueError(f"Duplicate section: {section}")
            sections[section] = []
        elif section is not None:
            sections[section].append(line)
    required_fields = {"sdk", "release", "abi", "hardware", "boot_completed", "bootanim", "kernel",
                       "kernel_arch", "selinux", "simulated_audio_input", "uptime"}
    required_sections = {"mounts", "block_devices", "loop_backing", "network_interfaces", "bluetooth_devices",
                         "audio_cards", "input_devices", "graphics", "vendor_services", "drm_plugins", "apps"}
    if not required_fields <= fields.keys() or not required_sections <= sections.keys():
        raise ValueError("Incomplete collection; required fields/sections missing")
    mounts = [line.split() for line in sections["mounts"] if line.strip()]
    system = [m for m in mounts if len(m) >= 4 and (m[1] == "/system" or (m[1] == "/" and m[2] == "erofs"))]
    internal_mounts = [m for m in mounts if m and re.search(r"(?:mmcblk|mtdblock|/by-name/)", m[0])]
    data_mounts = [m for m in mounts if len(m) >= 4 and m[1] == "/data"]
    display_paths = {"/system/vendor/lib/libminigbm_gralloc.so", "/vendor/lib/libminigbm_gralloc.so",
                     "/system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu",
                     "/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu"}
    display_mounts = [m for m in mounts if len(m) >= 4 and m[1] in display_paths]
    interfaces = sections["network_interfaces"]
    graphics = "\n".join(sections["graphics"])
    checks = {
        "android_16": fields["sdk"] == "36",
        "boot_completed": fields["boot_completed"] == "1" and fields["bootanim"] == "stopped",
        "arm64_kernel": fields["kernel_arch"] in ("aarch64", "armv8l"),
        "arm32_userspace": "armeabi-v7a" in fields["abi"].split(",") and "arm64-v8a" not in fields["abi"].split(","),
        "system_readonly": bool(system) and all("ro" in m[3].split(",") for m in system),
        "data_writable": bool(data_mounts) and all("rw" in m[3].split(",") for m in data_mounts),
        "display_bind_mounts_readonly": len({m[1].split("/vendor/")[-1] for m in display_mounts}) == 2 and
                                        all("ro" in m[3].split(",") for m in display_mounts),
        "internal_block_device_enumerated": bool([s for s in sections["block_devices"] if s.strip()]),
        "internal_mount_detected": bool(internal_mounts),
        "wifi_interface_enumerated": any(re.fullmatch(r"wlan\d+|wlp[^ /]+", s) for s in interfaces),
        "ethernet_interface_enumerated": any(re.fullmatch(r"eth\d+|en[^ /]+", s) for s in interfaces),
        "bluetooth_controller_enumerated": any(re.fullmatch(r"hci\d+", s) for s in sections["bluetooth_devices"]),
        "software_renderer_reported": "SwiftShader" in graphics,
        "simulated_microphone": fields["simulated_audio_input"] == "true",
    }
    return {"status": "collected_not_functionally_certified", "nonce": nonce, "checks": checks,
            "properties": fields, "observations": sections,
            "not_tested": ["Wi-Fi association/DHCP", "Bluetooth pairing", "audible audio", "microphone capture",
                           "IR key events", "GPU acceleration", "streaming playback/DRM", "restore from backup"]}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("transcript", type=Path)
    ap.add_argument("--nonce", required=True)
    args = ap.parse_args()
    print(json.dumps(parse(args.transcript.read_bytes().decode("utf-8", errors="replace"), args.nonce), indent=2))


if __name__ == "__main__":
    main()
