#!/usr/bin/env python3
"""Cross-platform (macOS / Windows / Linux) pure-Python One-Click ('딸깍') Live-USB Suite for CT1105-SB.

Requires ONLY standard Python 3 (zero WSL2, zero Linux VM, zero AOSP tree, zero external e2fsprogs/erofs-utils/zstd):
  1. prepare-extractor : Downloads prebuilt open-source SmartFactory.apk and copies it onto a USB drive so the
                         stock KT Table TV exports its own boot inputs (fastboot.bin, bl31.bin, wireless firmware)
                         directly onto that USB drive (CT1105_STOCK_INPUTS/) in 1 click.
  2. make-liveusb      : Automatically rescues CT1105_STOCK_INPUTS/ from the USB drive (or --stock-dir), downloads
                         the prebuilt Open-Source LineageOS 23.2 (Android 16 TV) Base Bundle from GitHub Releases,
                         fetches upstream linux-firmware ath10k files, injects user firmware & optional ~/.android/adbkey.pub
                         in pure Python, builds and verifies the strict_mbr 4-partition Live-USB .img (with FAT32 APKS/
                         drag-and-drop auto-install directory), and flashes the USB drive safely.
  3. coldboot          : Auto-detects the 3.3V USB-TTL serial port (macOS /dev/cu.*, Linux /dev/ttyUSB*, Windows COM*)
                         and launches the 480 Mbps zero-flash-write UART0 cold-boot.
"""
from __future__ import annotations

import argparse
import ctypes
import gzip
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
import zlib

REPO_ROOT = Path(__file__).resolve().parents[1]
TARGET_DIR = REPO_ROOT / "hardware/lineage-port/targets/android-16-tv"
HOST_DIR = TARGET_DIR / "host"
KERNEL_SB_DIR = TARGET_DIR / "kernel/ct1105-sb"
LAUNCHER_DIR = TARGET_DIR / "launcher"

RELEASE_TAG = os.environ.get("CT1105_RELEASE_TAG", "v0.33-liveusb")
GITHUB_RELEASE_BASE = os.environ.get(
    "CT1105_RELEASE_BASE_URL",
    f"https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/{RELEASE_TAG}",
)
EXTRACTOR_APK_NAME = "SmartFactory.apk"
BASE_BUNDLE_NAME = "ct1105-lineage-23.2-opensource-base-v0.33.tar.gz"

UPSTREAM_LINUX_FW_BASE = "https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain"
UPSTREAM_ATH10K_FILES = (
    ("ath10k/QCA6174/hw3.0/board-2.bin", "ath10k/QCA6174/hw3.0/board-2.bin"),
    ("ath10k/QCA6174/hw3.0/firmware-6.bin", "ath10k/QCA6174/hw3.0/firmware-6.bin"),
    ("regulatory.db", "regulatory.db"),
    ("regulatory.db.p7s", "regulatory.db.p7s"),
)

APKS_README_KO = (
    "====================================================================\n"
    " [CT1105BOOT / APKS] 스트리밍 앱 · 외부 APK 드래그 앤 드롭 자동 설치 폴더\n"
    "====================================================================\n\n"
    "이 APKS 폴더 안에 원하는 안드로이드 TV용 APK를 복사해 넣으면\n"
    "부팅 직후 자동으로 설치됩니다! (한 번 설치된 앱은 중복 재설치하지 않음)\n\n"
    "1) 단일 APK 파일 (예: SmartTube, Metrolist 등)\n"
    "   -> 이 폴더 바로 아래에 넣으세요. (예: APKS/SmartTube.apk)\n\n"
    "2) 분할(Split) APK 묶음 (예: 치지직 TV, SOOP TV, 라프텔 TV 등)\n"
    "   -> 앱별로 하위 폴더를 만들고 그 안에 base.apk와 config.*.apk를 함께 넣으세요.\n"
    "      예시:\n"
    "        APKS/chzzk_tv/base.apk\n"
    "        APKS/chzzk_tv/config.armeabi_v7a.apk\n"
    "        APKS/chzzk_tv/config.ko.apk\n"
    "        APKS/chzzk_tv/config.xhdpi.apk\n\n"
    "※ 주의: CT1105-SB의 Android 16 TV 유저스페이스는 32비트 ARM(armeabi-v7a)입니다.\n"
    "   네이티브 라이브러리가 포함된 앱은 armeabi-v7a(또는 유니버설) APK를 넣어주세요.\n"
)

PANEL_CONFIG_EXAMPLE = (
    "{\n"
    '  "panelUrl": "http://192.0.2.20:4181",\n'
    '  "deviceToken": "<YOUR_LOCAL_PANEL_TOKEN>"\n'
    "}\n"
)


def load_mod(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_sha256_text(text: str) -> str:
    m = re.search(r"\b([0-9a-fA-F]{64})\b", text)
    if not m:
        raise ValueError("SHA-256 텍스트에서 64자리 해시를 찾지 못했습니다.")
    return m.group(1).lower()


def download_file(url: str, dest: Path, expected_sha256: str | None = None, label: str = "") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and expected_sha256 and sha256_file(dest) == expected_sha256:
        print(f"[캐시 사용] {dest.name} (SHA-256 검증 완료)")
        return dest

    part = dest.with_suffix(dest.suffix + ".part")
    existing = part.stat().st_size if part.is_file() else 0
    headers = {"User-Agent": "KT_TABLE_TV-OneClick/0.32"}
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"

    title = label or dest.name
    print(f"[다운로드] {title}\n  URL: {url}")
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            code = getattr(resp, "status", 200)
            mode = "ab" if (existing > 0 and code == 206) else "wb"
            if mode == "wb":
                existing = 0
            total_hdr = resp.headers.get("Content-Length")
            total = (existing + int(total_hdr)) if (total_hdr and total_hdr.isdigit()) else 0
            done = existing
            last_pct = -1
            with part.open(mode) as out:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if total > 0:
                        pct = int(done * 100 // total)
                        if pct != last_pct and (pct % 5 == 0 or done == total):
                            print(f"\r  진행률: {pct:3d}% ({done / (1 << 20):.1f} / {total / (1 << 20):.1f} MiB)",
                                  end="", flush=True)
                            last_pct = pct
            if total > 0:
                print()
    except urllib.error.HTTPError as err:
        if err.code == 416 and part.is_file():
            part.unlink(missing_ok=True)
            return download_file(url, dest, expected_sha256, label)
        raise

    if expected_sha256:
        actual = sha256_file(part)
        if actual != expected_sha256:
            part.unlink(missing_ok=True)
            raise ValueError(f"{dest.name} SHA-256 무결성 불일치 (기대값 {expected_sha256[:16]}..., 실제 {actual[:16]}...)")
    part.replace(dest)
    return dest


def fetch_release_asset(asset_name: str, cache_dir: Path) -> Path:
    sha_url = f"{GITHUB_RELEASE_BASE}/{asset_name}.sha256"
    req = urllib.request.Request(sha_url, headers={"User-Agent": "KT_TABLE_TV-OneClick/0.32"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        expected_sha = parse_sha256_text(resp.read().decode("utf-8", "replace"))
    return download_file(f"{GITHUB_RELEASE_BASE}/{asset_name}", cache_dir / asset_name, expected_sha, asset_name)


def list_mounted_usb_volumes() -> list[dict]:
    """Return safe removable USB volumes currently mounted as filesystems (never / or REPO_ROOT)."""
    protected = {Path("/").resolve(), REPO_ROOT.resolve()}
    volumes: list[dict] = []

    if sys.platform == "darwin":
        vol_root = Path("/") / "Volumes"
        if not vol_root.is_dir():
            return volumes
        for entry in sorted(vol_root.iterdir()):
            if not entry.is_dir() or entry.is_symlink():
                continue
            resolved = entry.resolve()
            if any(p == resolved or resolved in p.parents for p in protected):
                continue
            try:
                raw = subprocess.check_output(["diskutil", "info", "-plist", str(entry)], stderr=subprocess.DEVNULL)
                info = plistlib.loads(raw)
            except Exception:
                continue
            proto = str(info.get("BusProtocol", "")).upper()
            internal = info.get("Internal", True)
            removable = bool(info.get("Removable") or info.get("RemovableMedia") or info.get("Ejectable"))
            if proto != "USB" or (internal and not removable):
                continue
            size_b = int(info.get("TotalSize") or info.get("VolumeTotalSpace") or 0)
            volumes.append({
                "path": resolved,
                "label": info.get("VolumeName") or entry.name,
                "device": info.get("DeviceNode") or "",
                "whole_disk": f"/dev/{info.get('ParentWholeDisk', '')}" if info.get("ParentWholeDisk") else "",
                "size_gb": round(size_b / 1e9, 1) if size_b else 0.0,
            })
    elif os.name == "nt":
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            drive = f"{chr(65 + idx)}:\\"
            dtype = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive))
            if dtype != 2:  # DRIVE_REMOVABLE
                continue
            dp = Path(drive)
            if not dp.exists():
                continue
            if any(p == dp.resolve() or dp.resolve() in p.parents for p in protected):
                continue
            try:
                usage = shutil.disk_usage(dp)
                sz = round(usage.total / 1e9, 1)
            except Exception:
                sz = 0.0
            volumes.append({"path": dp, "label": drive, "device": drive, "whole_disk": "", "size_gb": sz})
    else:
        mounts_p = Path("/proc/mounts")
        if mounts_p.is_file():
            for line in mounts_p.read_text(encoding="utf-8", errors="replace").splitlines():
                parts = line.split()
                if len(parts) < 3:
                    continue
                dev, mnt, fstype = parts[0], parts[1], parts[2]
                if fstype not in ("vfat", "exfat", "msdos"):
                    continue
                m_sd = re.match(r"^/dev/(sd[a-z])[0-9]*$", dev)
                if not m_sd:
                    continue
                sys_link = Path(f"/sys/block/{m_sd.group(1)}")
                try:
                    if "/usb" not in os.readlink(sys_link):
                        continue
                except OSError:
                    continue
                mp = Path(mnt)
                if not mp.is_dir() or any(p == mp.resolve() or mp.resolve() in p.parents for p in protected):
                    continue
                try:
                    sz = round(shutil.disk_usage(mp).total / 1e9, 1)
                except Exception:
                    sz = 0.0
                volumes.append({
                    "path": mp,
                    "label": mp.name,
                    "device": dev,
                    "whole_disk": f"/dev/{m_sd.group(1)}",
                    "size_gb": sz,
                })
    return volumes


def verify_stock_inputs_dir(stock_inputs_dir: Path) -> dict:
    fb_p = stock_inputs_dir / "fastboot.bin"
    bl_p = stock_inputs_dir / "bl31.bin"
    if not fb_p.is_file() or not bl_p.is_file():
        raise ValueError(f"필수 부트파일(fastboot.bin, bl31.bin)이 없습니다: {stock_inputs_dir}")
    fb = fb_p.read_bytes()
    bl = bl_p.read_bytes()
    if (
        b"Hisilicon_ADVCA_ImgHead_MagicNum" not in fb[:0x4000]
        and not (len(fb) >= 0x3400 and b"Hi3798CV200" in fb[0x3000:0x3040])
    ):
        raise ValueError("fastboot.bin에 순정 Hi3798CV200 BootROM / ADVCA 서명 헤더가 없습니다.")
    if len(bl) != 36904:
        raise ValueError(f"bl31.bin 크기가 예상(36,904 B)과 다릅니다: {len(bl)} B")
    return {
        "fastboot_bytes": len(fb),
        "fastboot_sha256": sha256_bytes(fb),
        "bl31_bytes": len(bl),
        "bl31_sha256": sha256_bytes(bl),
    }


def import_or_extract_stock_inputs(source_dir: Path, dest_dir: Path) -> dict:
    """Import an already-exported CT1105_STOCK_INPUTS dir OR run extract_stock_inputs on a stock dump."""
    source_dir = source_dir.resolve()
    nested = source_dir / "CT1105_STOCK_INPUTS"
    if nested.is_dir():
        source_dir = nested
    tmp_dest = dest_dir.parent / (dest_dir.name + ".staging")
    if tmp_dest.exists():
        shutil.rmtree(tmp_dest)

    if (source_dir / "fastboot.bin").is_file() and (source_dir / "bl31.bin").is_file():
        shutil.copytree(source_dir, tmp_dest)
        if not (tmp_dest / "boot.bin").is_file():
            shutil.copyfile(tmp_dest / "fastboot.bin", tmp_dest / "boot.bin")
        if not (tmp_dest / "bootargs.bin").is_file():
            (tmp_dest / "bootargs.bin").write_bytes(b"\xff" * 65536)
    else:
        ex_mod = load_mod(HOST_DIR / "extract_stock_inputs.py", "extract_stock_inputs")
        ex_mod.extract_from_directory(source_dir, tmp_dest)
        if not (tmp_dest / "boot.bin").is_file():
            shutil.copyfile(tmp_dest / "fastboot.bin", tmp_dest / "boot.bin")
        if not (tmp_dest / "bootargs.bin").is_file():
            spi_cands = sorted(source_dir.glob("*spi*4MiB*.img")) + sorted(source_dir.glob("*SPI*4MiB*.img"))
            if spi_cands:
                spi_raw = spi_cands[0].read_bytes()
                (tmp_dest / "bootargs.bin").write_bytes(spi_raw[0x100000:0x110000])
            else:
                (tmp_dest / "bootargs.bin").write_bytes(b"\xff" * 65536)

    info = verify_stock_inputs_dir(tmp_dest)
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest.rename(dest_dir)
    return info


def inject_into_ramdisk(base_ramdisk_bytes: bytes, extra_files: dict[str, tuple[int, bytes]], bc_mod) -> bytes:
    """Pure-Python CPIO+GZIP+BOOTCONFIG ramdisk injector (works on Windows, macOS, and Linux without zstd)."""
    entries, config = bc_mod.split_ramdisk(base_ramdisk_bytes)
    trailer = base_ramdisk_bytes[-(20 + len(config)):]
    template_fields = [0, stat.S_IFREG | 0o644, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0]
    dir_template = [0, stat.S_IFDIR | 0o755, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0]

    existing_names = {n for n, _, _ in entries}
    out_entries = []
    for name, fields, body in entries:
        if name == "TRAILER!!!":
            continue
        if name in extra_files:
            fmode, fbody = extra_files[name]
            nf = list(fields)
            nf[1] = stat.S_IFREG | fmode
            nf[6] = len(fbody)
            out_entries.append((name, nf, fbody))
        else:
            out_entries.append((name, list(fields), body))

    def ensure_parent_dirs(rel_path: str) -> None:
        parts = rel_path.split("/")[:-1]
        cur = ""
        for seg in parts:
            cur = f"{cur}/{seg}" if cur else seg
            if cur not in existing_names:
                existing_names.add(cur)
                df = list(dir_template)
                out_entries.append((cur, df, b""))

    for rel_path, (fmode, fbody) in sorted(extra_files.items()):
        if rel_path in existing_names:
            continue
        ensure_parent_dirs(rel_path)
        existing_names.add(rel_path)
        rf = list(template_fields)
        rf[1] = stat.S_IFREG | fmode
        rf[6] = len(fbody)
        out_entries.append((rel_path, rf, fbody))

    for idx, (nm, flds, bd) in enumerate(out_entries, start=1):
        if nm != "TRAILER!!!":
            flds[0] = idx
    out_entries.append(("TRAILER!!!", [0] * 13, b""))

    raw_cpio = bc_mod.write_cpio(out_entries)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as gz:
        gz.write(raw_cpio)
    packed = buf.getvalue()
    return packed.ljust(bc_mod.align(len(packed)), b"\0") + trailer


def make_launch_dict(fastboot_path: Path, boot_name: str, boot_bytes: bytes) -> dict:
    ksz = struct.unpack_from("<I", boot_bytes, 8)[0]
    page = struct.unpack_from("<I", boot_bytes, 36)[0]
    fip = boot_bytes[page : page + ksz]
    _, bl33_off, bl33_sz, _ = struct.unpack_from("<16sQQQ", fip, 56)
    bl33 = fip[bl33_off : bl33_off + bl33_sz]
    uimage_size = struct.unpack_from(">I", bl33, 12)[0]
    dtb_offset = page + bl33_off + 64 + uimage_size
    if boot_bytes[dtb_offset : dtb_offset + 4] != b"\xd0\x0d\xfe\xed":
        raise ValueError(f"{boot_name} 내부 DTB 헤더 오프셋 검증 실패 ({dtb_offset})")
    rsz, raddr = struct.unpack_from("<II", boot_bytes, 16)
    return {
        "schema": 1,
        "fastboot": {
            "path": "p1-fat32-root/fastboot.bin",
            "bytes": fastboot_path.stat().st_size,
            "sha256": sha256_file(fastboot_path),
        },
        "boot_image": {
            "path": f"p1-fat32-root/{boot_name}",
            "usb_name": boot_name,
            "bytes": len(boot_bytes),
            "sha256": sha256_bytes(boot_bytes),
            "usb_crc32": f"{zlib.crc32(boot_bytes) & 0xffffffff:08x}",
            "dtb_offset": dtb_offset,
            "initrd_start": raddr,
            "initrd_end": raddr + rsz,
        },
    }


def fetch_upstream_wifi_firmware(fw_cache_dir: Path, offline: bool = False) -> dict[str, bytes]:
    fw_cache_dir.mkdir(parents=True, exist_ok=True)
    collected: dict[str, bytes] = {}
    for remote_rel, local_rel in UPSTREAM_ATH10K_FILES:
        cached = fw_cache_dir / local_rel
        if cached.is_file() and cached.stat().st_size > 0:
            collected[local_rel] = cached.read_bytes()
            continue
        if offline:
            continue
        try:
            download_file(f"{UPSTREAM_LINUX_FW_BASE}/{remote_rel}", cached, None, f"linux-firmware/{remote_rel}")
            collected[local_rel] = cached.read_bytes()
        except Exception as err:
            print(f"[안내] 공식 linux-firmware ({remote_rel}) 다운로드 건너뜀 ({err}) — 유선랜은 정상 동작합니다.")
    return collected


def assemble_liveusb_pure_python(
    base_dir: Path,
    stock_inputs_dir: Path,
    out_dir: Path,
    fw_files: dict[str, bytes],
    adb_pubkey_bytes: bytes | None = None,
    user_apks_dir: Path | None = None,
    include_angle_on_usb: bool = False,
) -> Path:
    """Assemble and verify the complete 3.19 GB Live-USB candidate image using 100% pure Python stdlib."""
    bc_mod = load_mod(HOST_DIR / "build_liveusb_candidate.py", "bc_mod")
    vs_mod = load_mod(HOST_DIR / "verify_candidate_storage.py", "vs_mod")
    hw_mod = load_mod(KERNEL_SB_DIR / "prepare_hw_boot.py", "hw_mod")
    fat_mod = load_mod(LAUNCHER_DIR / "build_flashable_usb_img.py", "fat_mod")

    bundle_manifest = json.loads((base_dir / "BASE_BUNDLE_MANIFEST.json").read_text(encoding="utf-8"))
    verify_stock_inputs_dir(stock_inputs_dir)

    kernel_img = (base_dir / "kernel/Image").read_bytes()
    dtb_main = (base_dir / "kernel/hi3798cv200-ct1105-sb-v7-usb2hs.dtb").read_bytes()
    dtb_panfrost = (base_dir / "kernel/hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dtb").read_bytes()
    preinit_sha = sha256_file(base_dir / "kernel/liveusb_preinit")

    raw_bl31 = (stock_inputs_dir / "bl31.bin").read_bytes()
    patched_bl31 = hw_mod.patch_bl31_unlock_ns_peripherals(raw_bl31)

    extra_ramdisk: dict[str, tuple[int, bytes]] = {}
    fat_extra: list[tuple[str, bytes]] = [
        ("APKS/PUT_APKS_HERE_KO.txt", APKS_README_KO.encode("utf-8")),
        ("PANEL_CONFIG.EXAMPLE.JSON", PANEL_CONFIG_EXAMPLE.encode("utf-8")),
    ]

    # Collect stock + upstream wireless firmware
    merged_fw: dict[str, bytes] = dict(fw_files)
    for rel_fw in (
        "qca/rampatch_usb_00000302.bin",
        "qca/nvm_usb_00000302.bin",
        "ath10k/QCA6174/hw3.0/board.bin",
    ):
        cand_fw = stock_inputs_dir / "firmware" / rel_fw
        if cand_fw.is_file():
            merged_fw[rel_fw] = cand_fw.read_bytes()

    for rel_fw, fw_body in sorted(merged_fw.items()):
        extra_ramdisk[f"lib/firmware/{rel_fw}"] = (0o644, fw_body)
        fat_extra.append((f"FIRMWARE/{rel_fw}", fw_body))

    if adb_pubkey_bytes and adb_pubkey_bytes.strip():
        clean_key = adb_pubkey_bytes.strip() + b"\n"
        extra_ramdisk["adb_keys"] = (0o640, clean_key)
        fat_extra.append(("ADB_KEYS", clean_key))

    # Optional pre-staged user APKs from ./my-apks/
    if user_apks_dir and user_apks_dir.is_dir():
        for item in sorted(user_apks_dir.rglob("*")):
            if item.is_file() and item.suffix.lower() == ".apk" and not item.name.startswith("."):
                rel_apk = item.relative_to(user_apks_dir).as_posix()
                fat_extra.append((f"APKS/{rel_apk}", item.read_bytes()))

    rd_default = inject_into_ramdisk((base_dir / "default.ramdisk-bootconfig.cpio.gz").read_bytes(), extra_ramdisk, bc_mod)
    rd_panfrost = inject_into_ramdisk((base_dir / "panfrost.ramdisk-bootconfig.cpio.gz").read_bytes(), extra_ramdisk, bc_mod)

    def make_boot_img(dtb_bytes: bytes, rd_bytes: bytes) -> bytes:
        bl33 = hw_mod.build_arm64_uimage_with_dtb(kernel_img, dtb_bytes)
        fip = hw_mod.build_fip(patched_bl31, bl33, unlock_ns_peripherals=True)
        b_img = hw_mod.build_android_boot_img(fip, rd_bytes)
        hw_mod.self_verify(b_img, dtb_bytes, "liveusb", unlock_ns_peripherals=True)
        return b_img

    boot_main = make_boot_img(dtb_main, rd_default)
    boot_panfrost = make_boot_img(dtb_panfrost, rd_panfrost)

    if out_dir.exists():
        shutil.rmtree(out_dir)
    p1_dir = out_dir / "p1-fat32-root"
    p1_dir.mkdir(parents=True)
    (out_dir / "logs").mkdir()

    shutil.copyfile(stock_inputs_dir / "fastboot.bin", p1_dir / "fastboot.bin")
    shutil.copyfile(stock_inputs_dir / "boot.bin", p1_dir / "boot.bin")
    shutil.copyfile(stock_inputs_dir / "bootargs.bin", p1_dir / "bootargs.bin")
    (p1_dir / "recovery-panfrost.img").write_bytes(boot_panfrost)
    (p1_dir / "recovery.img").write_bytes(boot_main)

    # Keep ~95 MiB free on 128 MiB CT1105BOOT FAT32 by placing recovery-panfrost.img on USB by default
    usb_root_names = ["boot.bin", "bootargs.bin", "fastboot.bin", "recovery-panfrost.img"]
    if include_angle_on_usb:
        usb_root_names.append("recovery.img")

    sha_lines = "".join(f"{sha256_file(p1_dir / n)}  {n}\n" for n in sorted(usb_root_names))
    (p1_dir / "SHA256SUMS").write_text(sha_lines, encoding="utf-8")

    fat_files: list[tuple[str, bytes]] = [(n, (p1_dir / n).read_bytes()) for n in sorted(usb_root_names)]
    fat_files.append(("SHA256SUMS", sha_lines.encode("utf-8")))
    fat_files.extend(fat_extra)

    shutil.copyfile(LAUNCHER_DIR / "uart_usb_coldboot.py", out_dir / "uart_usb_coldboot.py")
    shutil.copyfile(LAUNCHER_DIR / "uart_usb_coldboot_usb2hs.py", out_dir / "uart_usb_coldboot_usb2hs.py")
    (out_dir / "uart_usb_coldboot_usb2hs.py").chmod(0o755)

    launch_main = make_launch_dict(p1_dir / "fastboot.bin", "recovery.img", boot_main)
    launch_panfrost = make_launch_dict(p1_dir / "fastboot.bin", "recovery-panfrost.img", boot_panfrost)
    (out_dir / "LAUNCH_MANIFEST.json").write_text(json.dumps(launch_main, indent=2) + "\n", encoding="utf-8")
    (out_dir / "LAUNCH_MANIFEST_PANFROST.json").write_text(json.dumps(launch_panfrost, indent=2) + "\n", encoding="utf-8")

    selftest_pf = subprocess.check_output(
        [sys.executable, "-B", str(out_dir / "uart_usb_coldboot_usb2hs.py"), "--selftest", "--image", "recovery-panfrost.img"],
        text=True,
    )
    if launch_panfrost["boot_image"]["usb_crc32"] not in selftest_pf:
        raise ValueError("콜드부트 런처 자체 무결성 점검(--selftest)에 실패했습니다.")

    system_img = base_dir / "system.raw.img"
    metadata_img = base_dir / "metadata.ext4.img"
    userdata_img = base_dir / "userdata.ext4.img"

    fat_bytes = fat_mod.build_fat32_partition(262144, 2048, "CT1105BOOT", fat_files)
    partitions = [
        (True, 12, 2048, 262144),
        (False, 131, 264192, 1638400),
        (False, 131, 1902592, 131072),
        (False, 131, 2033664, 4194304),
    ]
    image_path = out_dir / "ct1105-lineage-23.2-candidate.img"
    print("[조립 중] 3.19 GB Live-USB 디스크 이미지(ct1105-lineage-23.2-candidate.img) 생성 중...")
    with image_path.open("xb") as f:
        f.truncate((2033664 + 4194304) * 512)
        f.write(fat_mod.build_dos_mbr(0xC1105A16, partitions))
        f.seek(2048 * 512)
        f.write(fat_bytes)
        for start_lba, src_p in ((264192, system_img), (1902592, metadata_img), (2033664, userdata_img)):
            f.seek(start_lba * 512)
            with src_p.open("rb") as sf:
                shutil.copyfileobj(sf, f, 8 << 20)

    fat_readback = fat_mod.verify_fat32_in_disk_image(
        image_path, 2048, 262144, {n: sha256_bytes(b) for n, b in fat_files}
    )
    img_sha = sha256_file(image_path)
    sys_sha = bundle_manifest["system_erofs"]["sha256"]
    meta_sha = bundle_manifest["metadata_ext4"]["sha256"]
    ud_sha = bundle_manifest["userdata_ext4"]["sha256"]

    manifest = {
        "schema": 1,
        "status": "oneclick_verified_ready",
        "bundle_version": bundle_manifest["bundle_version"],
        "device_accessed": False,
        "build_wrote_to_physical_drives": False,
        "storage_contract": {"mode": "strict_mbr", "disk_id": "c1105a16", "partitions": [list(p) for p in partitions]},
        "system_sha256": sys_sha,
        "system_patch": {"image": {"bytes": system_img.stat().st_size, "sha256": sys_sha}},
        "preinit_sha256": preinit_sha,
        "compiled_build_report": bundle_manifest["compiled_build_report"],
        "launcher_sha256": sha256_file(out_dir / "uart_usb_coldboot.py"),
        "ext4_slices": {
            "metadata.ext4.img": {"bytes": metadata_img.stat().st_size, "sha256": meta_sha},
            "userdata.ext4.img": {"bytes": userdata_img.stat().st_size, "sha256": ud_sha},
        },
        "checks": {
            "fat_readback": fat_readback,
            "launcher_panfrost_selftest": selftest_pf.strip(),
        },
        "image": {"path": image_path.name, "bytes": image_path.stat().st_size, "sha256": img_sha},
        "launch_manifest": launch_main,
        "launch_manifest_panfrost": launch_panfrost,
    }
    manifest_p = out_dir / "CANDIDATE_MANIFEST.json"
    manifest_p.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    verdict = vs_mod.verify(image_path, manifest_p)
    (out_dir / "STORAGE_VERIFICATION.json").write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    print(f"[검증 완료] {image_path} (STORAGE_VERIFICATION={verdict['status']})")
    return image_path


def detect_serial_ports() -> list[str]:
    if sys.platform == "darwin":
        patterns = ("cu.usbserial*", "cu.wchusbserial*", "cu.SLAB_USBtoUART*", "cu.usbmodem*")
        ports = []
        for pat in patterns:
            ports.extend(str(p) for p in sorted(Path("/dev").glob(pat)))
        return ports
    if os.name == "nt":
        import winreg
        ports = []
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
                idx = 0
                while True:
                    try:
                        _, val, _ = winreg.EnumValue(key, idx)
                        if isinstance(val, str) and val.upper().startswith("COM"):
                            ports.append(val)
                        idx += 1
                    except OSError:
                        break
        except OSError:
            pass
        return sorted(set(ports))
    ports = []
    for pat in ("ttyUSB*", "ttyACM*"):
        ports.extend(str(p) for p in sorted(Path("/dev").glob(pat)))
    return ports


def flash_usb_interactive(image_path: Path) -> None:
    if os.name == "nt":
        print("\n====================================================================")
        print(" [Windows USB 굽기 안내]")
        print("====================================================================")
        print(f"생성된 Live-USB 이미지 파일:\n  {image_path}")
        print("\n1) Rufus (https://rufus.ie) 또는 Win32DiskImager를 실행하세요.")
        print("2) 위 이미지 파일을 선택하고 [DD 이미지 모드]로 16GB 이상 USB에 구워주세요.")
        print("   (완료 직후 윈도우의 '디스크 포맷' 팝업이 뜨면 [취소]를 누르세요!)")
        print("3) 내 PC 탐색기에 열리는 [CT1105BOOT] 드라이브 안의 [APKS] 폴더에")
        print("   원하는 APK를 드래그해 넣은 뒤 3단계(Lineage-3-ColdBoot.bat)를 실행하세요!")
        try:
            subprocess.run(["explorer.exe", f"/select,{image_path}"], check=False)
        except Exception:
            pass
        return

    vols = list_mounted_usb_volumes()
    disks = []
    seen = set()
    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(["diskutil", "list", "-plist", "external", "physical"])
            pl = plistlib.loads(out)
            for dname in pl.get("WholeDisks", []):
                dev = f"/dev/{dname}"
                info = plistlib.loads(subprocess.check_output(["diskutil", "info", "-plist", dev]))
                if str(info.get("BusProtocol", "")).upper() != "USB":
                    continue
                sz = round(int(info.get("TotalSize") or 0) / 1e9, 1)
                disks.append((dev, info.get("MediaName") or dname, sz))
                seen.add(dev)
        except Exception:
            pass
    else:
        for v in vols:
            wd = v["whole_disk"]
            if wd and wd not in seen:
                disks.append((wd, v["label"], v["size_gb"]))
                seen.add(wd)

    if not disks:
        print(f"\n[안내] 연결된 외장 USB 메모리를 찾지 못했습니다. 완성된 이미지 위치:\n  {image_path}")
        return

    print("\n====================================================================")
    print(" [외장 USB 메모리에 Live-USB 바로 굽기]")
    print("====================================================================")
    for idx, (dev, model, sz) in enumerate(disks, start=1):
        print(f"  [{idx}] {dev}  ({model}, {sz} GB)")
    ans = input("\n지금 바로 USB에 구우시겠습니까? 번호를 입력하세요 (건너뛰려면 엔터): ").strip()
    if not ans:
        print(f"건너뛰었습니다. 완성된 이미지 위치: {image_path}")
        return
    if not ans.isdigit() or not (1 <= int(ans) <= len(disks)):
        print("잘못된 번호입니다. USB 굽기를 건너뜁니다.")
        return
    chosen_dev, chosen_model, chosen_sz = disks[int(ans) - 1]
    confirm = input(f"⚠️ 경고: {chosen_dev} ({chosen_model}, {chosen_sz} GB)의 모든 데이터가 삭제됩니다. 진행하려면 YES 입력: ").strip()
    if confirm != "YES":
        print("취소되었습니다.")
        return

    if sys.platform == "darwin":
        bsd = chosen_dev.removeprefix("/dev/")
        verified = subprocess.check_output([
            sys.executable, "-B", str(HOST_DIR / "select_target_usb.py"),
            "--disk", chosen_dev,
            "--allow-new-usb",
            "--confirm-erase", bsd,
            "--protect-path", "/",
            "--protect-path", str(REPO_ROOT),
            "--protect-path", str(image_path.parent),
        ], text=True).strip()
        rdisk = f"/dev/r{verified.removeprefix('/dev/')}"
        subprocess.run(["diskutil", "unmountDisk", verified], check=True)
        print(f"[기록 중] {rdisk} 에 Live-USB 이미지를 굽고 있습니다 (관리자 암호 입력 필요)...")
        subprocess.run(["sudo", "dd", f"if={image_path}", f"of={rdisk}", "bs=4m", "status=progress", "conv=sync"], check=True)
        subprocess.run(["sync"], check=False)
        subprocess.run(["diskutil", "mount", f"{verified}s1"], check=False)
    else:
        for part in sorted(Path("/dev").glob(chosen_dev.removeprefix("/dev/") + "*")):
            subprocess.run(["sudo", "umount", f"/dev/{part.name}"], check=False, stderr=subprocess.DEVNULL)
        print(f"[기록 중] {chosen_dev} 에 Live-USB 이미지를 굽고 있습니다...")
        subprocess.run(["sudo", "dd", f"if={image_path}", f"of={chosen_dev}", "bs=4M", "status=progress", "conv=fsync"], check=True)
        subprocess.run(["sync"], check=False)

    print("\n✅ Live-USB 굽기 완료!")
    print("  • 원하는 스트리밍 앱(치지직·SOOP·라프텔·SmartTube 등) APK가 있다면")
    print("    마운트된 [CT1105BOOT] 드라이브 안의 [APKS] 폴더에 드래그해서 넣어주세요!")
    print("  • 준비가 끝나면 USB를 꺼내 기가지니 테이블 TV에 꽂고 3단계(Lineage-3-ColdBoot)를 실행하세요.")


def cmd_prepare_extractor(args: argparse.Namespace) -> int:
    runtime_dir = REPO_ROOT / "runtime"
    stock_dir = runtime_dir / "stock-inputs"
    cache_dir = runtime_dir / "release-cache"

    if (stock_dir / "fastboot.bin").is_file() and (stock_dir / "bl31.bin").is_file() and not args.force:
        try:
            verify_stock_inputs_dir(stock_dir)
            print("✅ 이미 이 PC에 추출된 순정 부트파일(runtime/stock-inputs/)이 준비되어 있습니다!")
            ans = input("그래도 추출용 USB를 다시 만드시겠습니까? (y/N): ").strip().lower()
            if ans != "y":
                print("바로 2단계(Lineage-2-MakeLiveUSB)를 실행하시면 됩니다!")
                return 0
        except Exception:
            pass

    apk_path = args.extractor_apk.resolve() if args.extractor_apk else fetch_release_asset(EXTRACTOR_APK_NAME, cache_dir)
    vols = list_mounted_usb_volumes()
    if not vols:
        print(f"\n[안내] FAT32로 포맷된 일반 USB 메모리를 PC에 꽂지 않았거나 찾지 못했습니다.")
        print(f"다운로드된 추출기 파일({apk_path})을 USB 메모리 최상위 폴더에 'SmartFactory.apk' 이름으로 복사해 주세요.")
        return 0

    print("\n감지된 외장 USB 메모리:")
    for idx, v in enumerate(vols, start=1):
        print(f"  [{idx}] {v['path']}  ({v['label']}, {v['size_gb']} GB)")
    choice = "1" if (len(vols) == 1 and args.yes) else input(f"복사할 USB 번호 선택 [기본 1]: ").strip() or "1"
    if not choice.isdigit() or not (1 <= int(choice) <= len(vols)):
        raise ValueError("올바른 USB 번호를 선택해 주세요.")
    target_usb = vols[int(choice) - 1]["path"]
    dest_apk = target_usb / "SmartFactory.apk"
    data = apk_path.read_bytes()
    with dest_apk.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if sha256_file(dest_apk) != sha256_bytes(data):
        raise ValueError("USB 복사 후 SHA-256 검증에 실패했습니다.")

    print(f"\n✅ [{dest_apk}] 복사 및 검증 완료! (포맷 없이 파일 1개만 추가됨)")
    print("\n이제 아래 3가지만 순서대로 해주세요:")
    print("  1) USB를 안전하게 꺼내서 전원이 꺼진 순정 기가지니 테이블 TV에 꽂고 전원을 켭니다.")
    print("  2) 화면에 추출기가 뜨면 [① 개발자 옵션 열기]를 눌러 'USB 디버깅'을 켜고 뒤로 돌아옵니다.")
    print("  3) [② 순정 부트파일 USB로 추출 시작]을 눌러 완료 창(약 1분)이 뜨면 전원을 끄고,")
    print("     그 USB를 그대로 다시 이 PC에 꽂은 뒤 [2단계: Lineage-2-MakeLiveUSB]를 실행하세요!")
    return 0


def cmd_make_liveusb(args: argparse.Namespace) -> int:
    runtime_dir = REPO_ROOT / "runtime"
    stock_dir = runtime_dir / "stock-inputs"
    cache_dir = runtime_dir / "release-cache"
    fw_cache = runtime_dir / "firmware-cache"
    oneclick_dir = runtime_dir / "lineage-oneclick"
    extracted_base = oneclick_dir / "base-v0.33"
    candidate_out = args.output.resolve() if args.output else (oneclick_dir / "candidate-liveusb")

    # 1. Auto-discover or rescue stock inputs
    if args.stock_dir:
        print(f"[1/4] 지정된 경로에서 순정 부트파일 가져오는 중: {args.stock_dir}")
        import_or_extract_stock_inputs(args.stock_dir, stock_dir)
    else:
        rescued = False
        for v in list_mounted_usb_volumes():
            usb_export = v["path"] / "CT1105_STOCK_INPUTS"
            if (usb_export / "fastboot.bin").is_file() and (usb_export / "bl31.bin").is_file():
                print(f"[1/4] 꽂혀 있는 USB({v['path']})에서 추출된 순정 부트파일을 발견했습니다! PC로 안전하게 백업합니다...")
                import_or_extract_stock_inputs(usb_export, stock_dir)
                rescued = True
                break
        if not rescued:
            if (stock_dir / "fastboot.bin").is_file() and (stock_dir / "bl31.bin").is_file():
                verify_stock_inputs_dir(stock_dir)
                print(f"[1/4] PC에 보관된 순정 부트파일({stock_dir})을 사용합니다.")
            else:
                print("\n[!] 아직 추출된 본인 기기 순정 부트파일(fastboot.bin · bl31.bin)이 없습니다.")
                manual = input("기존 순정 백업 폴더 경로가 있다면 붙여넣어 주세요 (없으면 엔터 → 1단계 안내): ").strip().strip("'\"")
                if manual:
                    import_or_extract_stock_inputs(Path(manual), stock_dir)
                else:
                    print("먼저 [1단계: Lineage-1-ExtractStock]을 실행해 순정 기기에서 부트파일을 추출해 주세요!")
                    return 1

    # 2. Download or reuse prebuilt Open-Source Base Bundle
    print("[2/4] 사전 빌드된 오픈소스 LineageOS 23.2 (Android 16 TV) 베이스 번들 준비 중...")
    tar_path = args.base_bundle.resolve() if args.base_bundle else fetch_release_asset(BASE_BUNDLE_NAME, cache_dir)
    manifest_file = extracted_base / "BASE_BUNDLE_MANIFEST.json"
    if not manifest_file.is_file():
        if extracted_base.exists():
            shutil.rmtree(extracted_base)
        oneclick_dir.mkdir(parents=True, exist_ok=True)
        print("  베이스 번들 압축 해제 중 (약 10~20초 소요)...")
        with tarfile.open(tar_path, "r:gz") as tf:
            top_prefix = None
            for member in tf.getmembers():
                parts = Path(member.name).parts
                if not parts or ".." in parts or member.name.startswith("/"):
                    raise ValueError(f"안전하지 않은 아카이브 경로: {member.name}")
                if top_prefix is None:
                    top_prefix = parts[0]
            tf.extractall(oneclick_dir)
            if top_prefix and (oneclick_dir / top_prefix) != extracted_base and (oneclick_dir / top_prefix).is_dir():
                (oneclick_dir / top_prefix).rename(extracted_base)

    # 3. Upstream linux-firmware ath10k redistributable files
    print("[3/4] 무선랜(QCA6174A) 공식 linux-firmware 확인 중...")
    fw_files = fetch_upstream_wifi_firmware(fw_cache, offline=args.offline)

    # 4. Assemble personalized Live-USB .img
    adb_pub = None
    adb_cand = args.adb_pubkey.resolve() if args.adb_pubkey else (Path.home() / ".android/adbkey.pub")
    if adb_cand.is_file():
        adb_pub = adb_cand.read_bytes()
        print(f"  로컬 ADB 공개키 자동 등록: {adb_cand}")

    user_apks = REPO_ROOT / "my-apks"
    print("[4/4] 내 기기 부트파일 합체 및 Live-USB 이미지 조립·무결성 검증 중...")
    img_path = assemble_liveusb_pure_python(
        base_dir=extracted_base,
        stock_inputs_dir=stock_dir,
        out_dir=candidate_out,
        fw_files=fw_files,
        adb_pubkey_bytes=adb_pub,
        user_apks_dir=user_apks if user_apks.is_dir() else None,
        include_angle_on_usb=args.include_angle_on_usb,
    )
    if not args.no_flash:
        flash_usb_interactive(img_path)
    return 0


def cmd_coldboot(args: argparse.Namespace) -> int:
    cand_dir = args.candidate_dir.resolve() if args.candidate_dir else (REPO_ROOT / "runtime/lineage-oneclick/candidate-liveusb")
    launcher = cand_dir / "uart_usb_coldboot_usb2hs.py"
    if not launcher.is_file():
        print("[!] 아직 생성된 Live-USB 부트 폴더가 없습니다. 먼저 [2단계: Lineage-2-MakeLiveUSB]를 실행해 주세요!")
        return 1

    port = args.port
    if not port:
        ports = detect_serial_ports()
        if not ports:
            print("[!] 연결된 3.3V USB-TTL 시리얼 어댑터를 찾지 못했습니다.")
            print("    PC USB 포트에 어댑터를 꽂았는지, 드라이버(FTDI/CP2102/CH340)가 인식되었는지 확인해 주세요.")
            manual = input("시리얼 포트 이름을 직접 입력하시려면 입력하세요 (예: COM3 또는 /dev/cu.usbserial-0001): ").strip()
            if not manual:
                return 1
            port = manual
        elif len(ports) == 1:
            port = ports[0]
            print(f"[자동 감지] 시리얼 포트 선택됨: {port}")
        else:
            print("\n감지된 시리얼 포트 목록:")
            for idx, p in enumerate(ports, start=1):
                print(f"  [{idx}] {p}")
            sel = input("사용할 포트 번호 선택 [기본 1]: ").strip() or "1"
            port = ports[int(sel) - 1] if (sel.isdigit() and 1 <= int(sel) <= len(ports)) else ports[0]

    image_name = args.image or "recovery-panfrost.img"
    print("\n====================================================================")
    print(" [3단계] 480Mbps 무플래싱(내장 쓰기 0 Byte) 안드로이드 16 TV 콜드부트")
    print("====================================================================")
    print("  1) 구운 Live-USB 메모리가 기가지니 테이블 TV 후면에 꽂혀 있는지 확인하세요.")
    print("  2) 아래 '대기 중' 메시지가 뜨면 테이블 TV 전원 플러그를 꽂아주세요!\n")
    cmd = [sys.executable, "-u", str(launcher), "-p", port, "--image", image_name, "--keep-ir"]
    return subprocess.call(cmd, cwd=cand_dir)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("prepare-extractor", help="1단계: 순정 부트파일 원클릭 추출용 USB 준비")
    p1.add_argument("--extractor-apk", type=Path, help="로컬 SmartFactory.apk 경로 (미지정 시 GitHub Releases 자동 다운로드)")
    p1.add_argument("--force", action="store_true")
    p1.add_argument("--yes", action="store_true")

    p2 = sub.add_parser("make-liveusb", help="2단계: 사전 빌드된 LineageOS 23.2 다운로드 + 부트파일 합체 + USB 굽기")
    p2.add_argument("--stock-dir", type=Path, help="추출된 CT1105_STOCK_INPUTS 또는 순정 백업 폴더")
    p2.add_argument("--base-bundle", type=Path, help="로컬 오픈소스 베이스 번들 .tar.gz 경로 (오프라인 테스트용)")
    p2.add_argument("--output", type=Path, help="생성할 candidate 폴더 경로")
    p2.add_argument("--adb-pubkey", type=Path, help="사전 등록할 adbkey.pub 경로")
    p2.add_argument("--offline", action="store_true", help="외부 다운로드 생략")
    p2.add_argument("--no-flash", action="store_true", help="이미지 파일만 생성하고 USB 굽기 프롬프트 생략")
    p2.add_argument("--include-angle-on-usb", action="store_true", help="ANGLE 폴백 이미지도 USB FAT32에 함께 수록")

    p3 = sub.add_parser("coldboot", help="3단계: 시리얼 포트 자동 감지 및 480Mbps 콜드부트 실행")
    p3.add_argument("-p", "--port", help="시리얼 포트 (미지정 시 자동 감지)")
    p3.add_argument("--candidate-dir", type=Path)
    p3.add_argument("--image", default="recovery-panfrost.img")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "prepare-extractor":
        return cmd_prepare_extractor(args)
    if args.command == "make-liveusb":
        return cmd_make_liveusb(args)
    if args.command == "coldboot":
        return cmd_coldboot(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
