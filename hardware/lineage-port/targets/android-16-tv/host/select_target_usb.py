#!/usr/bin/env python3
"""Fail-closed target USB disk selector for CT1105-SB Live-USB writers.

Safety invariants:
1. NEVER selects a disk by capacity alone (prevents erasing personal 32 GB backup USBs).
2. Hard-blocks internal disks, non-USB buses (NVMe/Thunderbolt/SATA/Virtual), non-removable
   external SSDs, and any disk backing '/', the workspace root, or the image file.
3. Auto-proposes a target ONLY when it already carries a verified CT1105 Live-USB 4-partition
   layout ('CT1105BOOT' + 3 Linux slices under FDisk_partition_scheme) OR matches explicit
   '--usb-serial' / '--usb-vid-pid' filters.
4. Initializing a non-CT1105 / blank USB requires explicit '--disk /dev/diskN --allow-new-usb'
   (and additionally '--allow-apple-fs' if APFS/HFS+ volumes are present).
5. Requires interactive TTY confirmation ('ERASE diskN' / 'INITIALIZE diskN') unless explicit
   non-interactive identity + '--confirm-erase diskN' flags are supplied.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import os
from pathlib import Path
import plistlib
import re
import struct
import subprocess
import sys
from typing import Any, Callable

CT1105_MBR_DISK_ID = 0xC1105A16
MIN_USB_BYTES = 3_500_000_000      # >= 3.5 GB (candidate image is 3.19 GB)
MAX_USB_BYTES = 275_000_000_000    # <= 256 GiB class USB flash drive

APPLE_PROTECTED_CONTENTS = {
    "Apple_APFS",
    "Apple_APFS_ISC",
    "Apple_APFS_Recovery",
    "Apple_HFS",
    "Apple_HFSX",
    "Apple_CoreStorage",
}


@dataclass
class PartitionSummary:
    bsd_name: str
    content: str
    volume_name: str
    size: int
    mount_point: str = ""


@dataclass
class UsbDiskCandidate:
    bsd_name: str
    device_node: str
    total_size: int
    bus_protocol: str
    internal: bool
    removable: bool
    virtual_or_image: bool
    media_name: str
    whole_content: str
    usb_vid: int | None = None
    usb_pid: int | None = None
    usb_vendor_name: str = ""
    usb_product_name: str = ""
    usb_serial: str = ""
    mbr_disk_id: int | None = None
    partitions: list[PartitionSummary] = field(default_factory=list)

    @property
    def vid_pid_str(self) -> str:
        if self.usb_vid is not None and self.usb_pid is not None:
            return f"{self.usb_vid:04x}:{self.usb_pid:04x}"
        return "unknown"

    @property
    def display_product(self) -> str:
        parts = [p.strip() for p in (self.usb_vendor_name, self.usb_product_name) if p.strip()]
        if parts:
            return " ".join(parts)
        return self.media_name or "Unknown USB Media"

    @property
    def has_apple_fs(self) -> bool:
        if self.whole_content in APPLE_PROTECTED_CONTENTS:
            return True
        return any(p.content in APPLE_PROTECTED_CONTENTS for p in self.partitions)

    @property
    def is_ct1105_liveusb(self) -> bool:
        if self.mbr_disk_id == CT1105_MBR_DISK_ID:
            return True
        if self.whole_content != "FDisk_partition_scheme" or len(self.partitions) != 4:
            return False
        p1, p2, p3, p4 = self.partitions
        p1_ok = (
            p1.content in ("DOS_FAT_32", "Windows_FAT_32", "FAT32")
            and (p1.volume_name.upper() == "CT1105BOOT" or 120_000_000 <= p1.size <= 145_000_000)
            and p1.volume_name.upper() in ("CT1105BOOT", "")
        )
        # Require explicit CT1105BOOT label or exact 4-slice Live-USB byte geometry
        exact_sizes = (
            p1.size == 262144 * 512
            and p2.size == 1638400 * 512
            and p3.size == 131072 * 512
            and p4.size == 4194304 * 512
        )
        linux_ok = all(px.content == "Linux" for px in (p2, p3, p4))
        return linux_ok and ((p1_ok and p1.volume_name.upper() == "CT1105BOOT") or exact_sizes)


def _walk_ioreg_usb_map(nodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Map BSD whole-disk name (e.g. 'disk4') -> enclosing IOUSBHostDevice attributes."""
    mapping: dict[str, dict[str, Any]] = {}

    def collect_bsd_names(entry: dict[str, Any], usb_attrs: dict[str, Any] | None) -> None:
        cur_usb = usb_attrs
        if "idVendor" in entry and "idProduct" in entry:
            cur_usb = {
                "vid": int(entry["idVendor"]),
                "pid": int(entry["idProduct"]),
                "vendor": str(entry.get("kUSBVendorString") or entry.get("USB Vendor Name") or "").strip(),
                "product": str(entry.get("kUSBProductString") or entry.get("USB Product Name") or "").strip(),
                "serial": str(entry.get("kUSBSerialNumberString") or entry.get("USB Serial Number") or "").strip(),
            }
        bsd = entry.get("BSD Name")
        if isinstance(bsd, str) and re.fullmatch(r"disk\d+", bsd) and cur_usb is not None:
            mapping[bsd] = cur_usb
        children = entry.get("IORegistryEntryChildren")
        if isinstance(children, list):
            for ch in children:
                if isinstance(ch, dict):
                    collect_bsd_names(ch, cur_usb)

    for root in nodes:
        if isinstance(root, dict):
            collect_bsd_names(root, None)
    return mapping


def _try_read_mbr_disk_id(dev_node: str) -> int | None:
    try:
        with open(dev_node, "rb") as f:
            hdr = f.read(512)
        if len(hdr) == 512 and hdr[510:512] == b"\x55\xaa":
            return struct.unpack_from("<I", hdr, 0x1B8)[0]
    except OSError:
        return None
    return None


def discover_usb_candidates(
    run_cmd: Callable[[list[str]], bytes] = subprocess.check_output,
    mbr_reader: Callable[[str], int | None] = _try_read_mbr_disk_id,
) -> list[UsbDiskCandidate]:
    raw_list = run_cmd(["diskutil", "list", "-plist", "external", "physical"])
    pl = plistlib.loads(raw_list)

    usb_map: dict[str, dict[str, Any]] = {}
    try:
        ioreg_raw = run_cmd(["ioreg", "-r", "-c", "IOUSBHostDevice", "-l", "-a"])
        if ioreg_raw.strip():
            ioreg_pl = plistlib.loads(ioreg_raw)
            if isinstance(ioreg_pl, list):
                usb_map = _walk_ioreg_usb_map(ioreg_pl)
    except Exception:
        usb_map = {}

    whole_entries_by_disk: dict[str, dict[str, Any]] = {}
    for entry in pl.get("AllDisksAndPartitions", []):
        if isinstance(entry, dict) and isinstance(entry.get("DeviceIdentifier"), str):
            whole_entries_by_disk[entry["DeviceIdentifier"]] = entry

    candidates: list[UsbDiskCandidate] = []
    for bsd in pl.get("WholeDisks", []):
        if not isinstance(bsd, str) or not re.fullmatch(r"disk\d+", bsd):
            continue
        dev_node = f"/dev/{bsd}"
        info = plistlib.loads(run_cmd(["diskutil", "info", "-plist", dev_node]))
        internal = bool(info.get("Internal", True))
        removable = bool(
            info.get("Removable", False)
            or info.get("RemovableMedia", False)
            or info.get("Ejectable", False)
        )
        bus = str(info.get("BusProtocol", ""))
        virtual = bool(info.get("VirtualOrPhysical", "") == "Virtual" or info.get("DiskImageURL"))
        total_size = int(info.get("TotalSize", 0))
        media_name = str(info.get("MediaName") or info.get("IORegistryEntryName") or "")
        whole_content = str(info.get("Content") or "")

        parts: list[PartitionSummary] = []
        whole_entry = whole_entries_by_disk.get(bsd, {})
        for p in whole_entry.get("Partitions", []) or []:
            if not isinstance(p, dict):
                continue
            p_bsd = str(p.get("DeviceIdentifier") or "")
            p_mount = str(p.get("MountPoint") or "")
            p_vol = str(p.get("VolumeName") or "")
            if not p_mount and p_bsd:
                try:
                    p_info = plistlib.loads(run_cmd(["diskutil", "info", "-plist", f"/dev/{p_bsd}"]))
                    p_mount = str(p_info.get("MountPoint") or "")
                    if not p_vol:
                        p_vol = str(p_info.get("VolumeName") or "")
                except Exception:
                    pass
            parts.append(
                PartitionSummary(
                    bsd_name=p_bsd,
                    content=str(p.get("Content") or ""),
                    volume_name=p_vol,
                    size=int(p.get("Size", 0)),
                    mount_point=p_mount,
                )
            )

        usb_info = usb_map.get(bsd, {})
        cand = UsbDiskCandidate(
            bsd_name=bsd,
            device_node=dev_node,
            total_size=total_size,
            bus_protocol=bus,
            internal=internal,
            removable=removable,
            virtual_or_image=virtual,
            media_name=media_name,
            whole_content=whole_content,
            usb_vid=usb_info.get("vid"),
            usb_pid=usb_info.get("pid"),
            usb_vendor_name=usb_info.get("vendor", ""),
            usb_product_name=usb_info.get("product", ""),
            usb_serial=usb_info.get("serial", ""),
            mbr_disk_id=mbr_reader(dev_node),
            partitions=parts,
        )
        candidates.append(cand)
    return candidates


def _normalize_disk_arg(disk_arg: str) -> str:
    s = disk_arg.strip()
    if s.startswith("/dev/rdisk"):
        s = "/dev/disk" + s[len("/dev/rdisk"):]
    elif re.fullmatch(r"rdisk\d+", s):
        s = "disk" + s[1:]
    elif re.fullmatch(r"disk\d+", s):
        s = f"/dev/{s}"
    return s


def _is_protected_mount(mp: str, protected_paths: list[Path]) -> bool:
    if not mp:
        return False
    mp_path = Path(mp).resolve()
    if mp_path == Path("/") or mp_path.parts[:2] == ("/", "System"):
        return True
    for p in protected_paths:
        try:
            rp = p.resolve()
            if rp == mp_path or mp_path in rp.parents:
                return True
        except OSError:
            continue
    return False


def format_candidate_table(candidates: list[UsbDiskCandidate]) -> str:
    if not candidates:
        return "  (감지된 외장 물리 디스크 없음)\n"
    lines = []
    for c in candidates:
        vols = ", ".join(
            f"{p.bsd_name}:{p.content}" + (f"({p.volume_name})" if p.volume_name else "")
            for p in c.partitions
        ) or "(파티션 없음)"
        gb = c.total_size / 1_000_000_000
        tag = "CT1105_LIVEUSB" if c.is_ct1105_liveusb else "일반/타용도 디스크"
        serial_disp = f"{c.usb_serial[:4]}***" if len(c.usb_serial) > 4 else (c.usb_serial or "n/a")
        lines.append(
            f"  - {c.device_node} | {gb:.2f} GB | Bus={c.bus_protocol} | VID:PID={c.vid_pid_str} | "
            f"Product='{c.display_product}' | Serial={serial_disp} | [{tag}] | {vols}"
        )
    return "\n".join(lines) + "\n"


def select_usb_disk(
    candidates: list[UsbDiskCandidate],
    *,
    requested_disk: str | None = None,
    expected_vid_pid: str | None = None,
    expected_serial: str | None = None,
    allow_new_usb: bool = False,
    allow_apple_fs: bool = False,
    confirm_erase: str | None = None,
    interactive: bool = False,
    prompt_fn: Callable[[str], str] | None = None,
    protected_paths: list[Path] | None = None,
    err_out: Any = sys.stderr,
) -> UsbDiskCandidate:
    protected = protected_paths or []

    def eligible(c: UsbDiskCandidate) -> tuple[bool, str]:
        if c.internal:
            return False, "내장 디스크(Internal=True) 차단"
        if c.virtual_or_image:
            return False, "가상/디스크 이미지 차단"
        if c.bus_protocol != "USB":
            return False, f"USB 외 인터페이스({c.bus_protocol}) 차단"
        if not c.removable:
            return False, "비분리형 외장 고정 스토리지 차단"
        if not (MIN_USB_BYTES <= c.total_size <= MAX_USB_BYTES):
            return False, f"허용 용량 범위(3.5~275 GB) 외 디스크({c.total_size:,} B) 차단"
        for p in c.partitions:
            if _is_protected_mount(p.mount_point, protected):
                return False, f"보호된 작업/시스템 볼륨({p.mount_point}) 포함 디스크 차단"
        if c.has_apple_fs and not allow_apple_fs:
            return False, "APFS/HFS+ (Mac 백업/볼륨) 감지됨 — 보호를 위해 차단 (--allow-apple-fs 미지정)"
        if expected_vid_pid and c.vid_pid_str.lower() != expected_vid_pid.strip().lower():
            return False, f"VID:PID 불일치 ({c.vid_pid_str} != {expected_vid_pid})"
        if expected_serial and c.usb_serial != expected_serial.strip():
            return False, "USB 시리얼 번호 불일치"
        return True, "ok"

    norm_req = _normalize_disk_arg(requested_disk) if requested_disk else None
    target: UsbDiskCandidate | None = None

    if norm_req:
        matched = [c for c in candidates if c.device_node == norm_req]
        if len(matched) != 1:
            err_out.write(
                f"[안전 검증 실패] 지정한 디스크({norm_req})를 외장 물리 목록에서 찾을 수 없습니다.\n"
                + format_candidate_table(candidates)
            )
            raise ValueError(f"Requested disk not found: {norm_req}")
        ok, reason = eligible(matched[0])
        if not ok:
            err_out.write(f"[안전 검증 실패] {norm_req}: {reason}\n" + format_candidate_table(candidates))
            raise ValueError(reason)
        cand = matched[0]
        if not cand.is_ct1105_liveusb and not allow_new_usb:
            err_out.write(
                f"[안전 검증 실패] {cand.device_node} ({cand.display_product})에는 기존 CT1105 Live-USB "
                "파티션 서명(CT1105BOOT)이 없습니다.\n"
                "개인 백업 USB 오삭제 방지를 위해 새/타용도 USB 초기화 시에는 반드시 '--allow-new-usb'를 함께 지정해야 합니다.\n"
                + format_candidate_table(candidates)
            )
            raise ValueError("Non-CT1105 USB requires --allow-new-usb")
        target = cand
    else:
        # Auto-discovery NEVER picks a generic USB by size! Only verified CT1105 Live-USB or explicit VID:PID/Serial.
        has_explicit_hw_id = bool(expected_vid_pid or expected_serial)
        auto_matches: list[UsbDiskCandidate] = []
        for c in candidates:
            ok, _ = eligible(c)
            if not ok:
                continue
            if c.is_ct1105_liveusb or (has_explicit_hw_id and allow_new_usb):
                auto_matches.append(c)

        if len(auto_matches) != 1:
            err_out.write(
                "[안전 검증 실패] 자동으로 기록할 수 있는 검증된 CT1105 Live-USB가 정확히 1개여야 합니다.\n"
                "  - 단순 용량(29~34GB)만으로는 절대 자동 선택하지 않습니다 (개인 백업 USB 보호).\n"
                "  - 새 USB를 처음 기록할 때는: --disk /dev/diskN --allow-new-usb 옵션을 지정하세요.\n"
                "현재 감지된 외장 디스크 목록:\n"
                + format_candidate_table(candidates)
            )
            raise ValueError(f"Expected exactly 1 verified CT1105 Live-USB, found {len(auto_matches)}")
        target = auto_matches[0]

    expected_token = (
        f"ERASE {target.bsd_name}" if target.is_ct1105_liveusb else f"INITIALIZE {target.bsd_name}"
    )

    if interactive:
        if prompt_fn is None:
            raise ValueError("Interactive mode requires prompt_fn")
        err_out.write(
            "\n=== 대상 USB 최종 하드웨어 확인 ===\n"
            + format_candidate_table([target])
            + f"위 디스크({target.device_node})의 모든 데이터가 덮어쓰기됩니다.\n"
            + f"계속하려면 정확히 '{expected_token}' 를 입력하세요: "
        )
        err_out.flush()
        typed = prompt_fn("").strip()
        if typed != expected_token:
            err_out.write(f"[취소됨] 입력값('{typed}')이 '{expected_token}'와 일치하지 않아 중단합니다.\n")
            raise ValueError("Interactive confirmation rejected")
        return target

    # Non-interactive mode: require explicit --confirm-erase <bsd_name> AND hardware/signature proof
    has_identity_proof = target.is_ct1105_liveusb or bool(expected_serial) or bool(expected_vid_pid)
    if not confirm_erase or _normalize_disk_arg(confirm_erase) != target.device_node or not has_identity_proof:
        err_out.write(
            "[안전 검증 실패] 비대화형(Non-TTY) 실행에서는 임의 기록이 차단됩니다.\n"
            f"대화형 터미널에서 실행하거나, 검증된 디스크에 대해 '--disk {target.device_node} --confirm-erase {target.bsd_name}' 를 명시하세요.\n"
        )
        raise ValueError("Non-interactive execution refused without explicit confirmation and identity proof")

    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Safe CT1105-SB Live-USB target disk selector")
    parser.add_argument("--disk", help="Explicit target whole disk (e.g. /dev/disk4)")
    parser.add_argument("--usb-vid-pid", help="Require exact USB VID:PID in hex (e.g. 090c:1000)")
    parser.add_argument("--usb-serial", help="Require exact USB serial string")
    parser.add_argument("--allow-new-usb", action="store_true",
                        help="Allow initializing a USB that does not yet have a CT1105BOOT signature (requires --disk)")
    parser.add_argument("--allow-apple-fs", action="store_true",
                        help="Allow overwriting a USB containing APFS/HFS+ partitions")
    parser.add_argument("--confirm-erase", help="Non-interactive confirmation disk name (e.g. disk4)")
    parser.add_argument("--protect-path", action="append", default=[],
                        help="Filesystem path whose backing disk must never be touched")
    parser.add_argument("--list-only", action="store_true",
                        help="Print detected external disks and exit 0 without selecting")
    args = parser.parse_args(argv)

    candidates = discover_usb_candidates()
    if args.list_only:
        sys.stdout.write(format_candidate_table(candidates))
        return 0

    tty_in = None
    interactive = sys.stdin.isatty()
    if not interactive and not args.confirm_erase:
        # Support double-clicked macOS .command if /dev/tty is available
        try:
            if os.environ.get("CT1105_DISABLE_DEV_TTY") != "1":
                tty_in = open("/dev/tty", "r", encoding="utf-8")
                interactive = True
        except OSError:
            tty_in = None

    def reader(prompt: str) -> str:
        if prompt:
            sys.stderr.write(prompt)
            sys.stderr.flush()
        stream = tty_in if tty_in is not None else sys.stdin
        line = stream.readline()
        return line if line else ""

    try:
        protected = [Path(p) for p in args.protect_path if p]
        chosen = select_usb_disk(
            candidates,
            requested_disk=args.disk,
            expected_vid_pid=args.usb_vid_pid,
            expected_serial=args.usb_serial,
            allow_new_usb=args.allow_new_usb,
            allow_apple_fs=args.allow_apple_fs,
            confirm_erase=args.confirm_erase,
            interactive=interactive,
            prompt_fn=reader if interactive else None,
            protected_paths=protected,
        )
        print(chosen.device_node)
        return 0
    except ValueError:
        return 1
    finally:
        if tty_in is not None:
            tty_in.close()


if __name__ == "__main__":
    raise SystemExit(main())
