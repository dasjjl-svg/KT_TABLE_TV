#!/usr/bin/env python3
"""Assemble and verify unsigned CT1105-SB (Hi3798CV200) Android 16 real-hardware boot artifacts.

Produces (never writes to any physical device, never fabricates vendor signatures):
  1. ramdisk.cpio.gz             - Android 16 first-stage ramdisk with fstab.bigfish
  2. bootconfig.txt              - Linux Bootconfig payload (androidboot.hardware=bigfish, etc.)
  3. ramdisk-bootconfig.cpio.gz  - ramdisk.cpio.gz + 4-byte-aligned #BOOTCONFIG\\n trailer
  4. bl33-uimage-dtb.bin         - ARM64 uImage (ih_arch=22, ih_comp=0, ep=0x02000000) + appended DTB
  5. fip-bl31-bl33.bin           - ATF FIP container: verified stock BL31 + BL33
  6. boot-unsigned.img           - Unsigned Android boot.img v0 (16384 B pages, zero-overlap RAM map)
  7. manifest.json               - Cryptographic hashes, layout checks, and self-verification verdict

Refuses to assemble anything unless --kernel-config contains every line of
host/windows-wsl-graph/kernel/ct1105_sb.required (the same list 06k-kernel-ct1105.sh enforces at build time).

Verified against CT1105-SB Fastboot (fastboot.analysis.elf) and stock BL31:
  - Fastboot checks uImage ih_arch == 22 (IH_ARCH_ARM64), verifies FDT header at bl33 + 64 + ih_size,
    sets bl33_ep->spsr = 0x3c5 (AArch64 EL1h), copies BL31 to 0x7ca00000, warm-resets into AArch64 EL3.
  - Stock BL31 moves Image to 0x02000000, moves DTB (<=128 KiB) to 0x00010100, sets x0 = 0x00010100,
    and enters Linux Image in AArch64 EL1h.
  - Fastboot loads ramdisk to hdr->ramdisk_addr (0x08000000) and appends initrd=0x8000000,<sz>.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import gzip
import hashlib
import io
import json
import os
import re
import stat
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]

DEFAULT_DTB = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-bringup/hi3798cv200-ct1105-sb-bringup.dtb"
DEFAULT_KERNEL = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-bringup/Image"
DEFAULT_KERNEL_CONFIG = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-bringup/config"
DEFAULT_FSTAB_LIVEUSB = ROOT / "hardware/lineage-port/targets/android-16-tv/device/kaon/ct1105_sb_android16/hw/fstab.bigfish_liveusb"
DEFAULT_FSTAB_EMMC = ROOT / "hardware/lineage-port/targets/android-16-tv/device/kaon/ct1105_sb_android16/hw/fstab.bigfish"
# First-stage init from the Mac abi-linux build (built 2026-11-21), recovered into the project tree on 2026-11-25;
# sha256 matches STOCK_INIT_SHA256 below (same binary, only the location moved onto this PC).
DEFAULT_INIT = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-bringup/init_first_stage/init"
DEFAULT_PREINIT = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-bringup/init_first_stage/liveusb_preinit"
DEFAULT_STOCK_P18 = ROOT / "runtime/system-backup/captures/63f058d0ba694a329f06ebe378a6f9cd/images/mmcblk0p18.img"
# Shared with wsl/06k-kernel-ct1105.sh: exact .config lines the hardware kernel must contain.
REQUIRED_KERNEL_CONFIG = HERE.parents[1] / "host/windows-wsl-graph/kernel/ct1105_sb.required"

STOCK_BL31_OFFSET = 24576 + 136
STOCK_BL31_BYTES = 36904
STOCK_BL31_SHA256 = "6adfcb7f8d78263476646c9d2a6d26ba5a3da14f6b640d5f3b4beb1985ef97ab"
PATCHED_BL31_UNLOCK_NS_SHA256 = "e79d10489acdf4beb0d5854dbd81642eb96c5e9fcc71156480be077985df9f65"
STOCK_INIT_SHA256 = "8d017fe81dd6f91516d7ae517722202f6c10f9c735d135def83fd67e11981d8e"

# FIP ToC constants (verified from stock mmcblk0p18)
FIP_TOC_NAME = 0xAA640001
FIP_TOC_SERIAL = 0x12345678
UUID_BL31 = bytes.fromhex("47d4086d4cfe98469b952950cbbd5a00")
UUID_BL33 = bytes.fromhex("d6d0eea7fcead54b97829934f234b6e4")
UUID_NULL = b"\x00" * 16

# Zero-overlap physical RAM map (below 0x0fff0000 memreserve, above USB SelfBoot 0x01000000..0x03000000):
#   - USB Host SelfBoot loads recovery.img (<32 MiB) at 0x01000000..0x03000000 and parses FIP in-place;
#     setting UIMAGE_LOAD_ADDR = 0x04000000 (64 MiB) prevents BL31's BL33 memmove from overwriting the
#     appended DTB at the end of 0x01000000+boot_img before BL31 copies DTB to 0x00010100.
UIMAGE_LOAD_ADDR = 0x04000000   # 64 MiB (2 MiB aligned, matches ARM64 text_offset=0; > 0x03000000 USB SelfBoot end)
KERNEL_STAGE_ADDR = 0x07000000  # 112 MiB (FIP staging buffer; 48 MiB clear for Image+BSS)
RAMDISK_LOAD_ADDR = 0x09800000  # 152 MiB (40 MiB clear for FIP; ~103.9 MiB below 0x0fff0000 memreserve)
SECOND_LOAD_ADDR = 0x09700000
TAGS_LOAD_ADDR = 0x00010100     # Exact Fastboot/BL31 ARM64 DTB destination
ANDROID_PAGE_SIZE = 16384       # Exact stock mmcblk0p18 page size

USB_SELFBOOT_LOAD_ADDR = 0x01000000             # Fastboot selfboot_from_udisk CONFIG_FILE_READ_ADDR
USB_SELFBOOT_MAX_BYTES = 32 * 1024 * 1024       # 33,554,432 B (Fastboot 0xC0F140 hard cap)
MMCBLK0P18_PARTITION_BYTES = 40 * 1024 * 1024   # 41,943,040 B
MMCBLK0P19_PARTITION_BYTES = 800 * 1024 * 1024  # 838,860,800 B
VENDOR_WRAPPER_RESERVE = 8192 + 256             # Headroom for external wrapper/trailer if any
FASTBOOT_FDT_MAX_BYTES = 0x20000                # 128 KiB

LIVEUSB_BOOT_DEVICES = (
    "soc@f0000000/f9880000.usb,"
    "soc@f0000000/f9890000.usb,"
    "soc@f0000000/f98a0000.usb,"
    "soc@f0000000/f98b0000.usb"
)
EMMC_BOOT_DEVICES = "soc@f0000000/f9830000.mmc"

BOOTCONFIG_MAGIC = b"#BOOTCONFIG\n"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def align_up(n: int, align: int) -> int:
    return (n + align - 1) & ~(align - 1)


def build_cpio_newc(entries) -> bytes:
    """Build deterministic SVR4 newc CPIO archive matching Android first-stage init expectations."""
    out = bytearray()
    ino = 1
    for path, mode, payload, rdev_major, rdev_minor in entries:
        name = path.encode("ascii") + b"\x00"
        hdr = (
            f"070701"
            f"{ino:08x}{mode:08x}{0:08x}{0:08x}{1:08x}{0:08x}"
            f"{len(payload):08x}{0:08x}{0:08x}{rdev_major:08x}{rdev_minor:08x}"
            f"{len(name):08x}{0:08x}"
        ).encode("ascii")
        out.extend(hdr)
        out.extend(name)
        while len(out) % 4:
            out.append(0)
        out.extend(payload)
        while len(out) % 4:
            out.append(0)
        ino += 1
    trailer = b"TRAILER!!!\x00"
    out.extend(
        (
            f"070701"
            f"{0:08x}{0:08x}{0:08x}{0:08x}{1:08x}{0:08x}"
            f"{0:08x}{0:08x}{0:08x}{0:08x}{0:08x}"
            f"{len(trailer):08x}{0:08x}"
        ).encode("ascii")
    )
    out.extend(trailer)
    while len(out) % 4:
        out.append(0)
    return bytes(out)


def build_ramdisk(
    init_bytes: bytes,
    fstab_bytes: bytes,
    adb_debug_prop: str,
    mode: str,
    preinit_bytes: bytes | None = None,
) -> bytes:
    etc_files = [("system/etc/fstab.bigfish", stat.S_IFREG | 0o644, fstab_bytes, 0, 0)]
    if mode == "liveusb":
        etc_files.append(("system/etc/fstab.bigfish_liveusb", stat.S_IFREG | 0o644, fstab_bytes, 0, 0))
    init_entries = (
        [
            ("init", stat.S_IFREG | 0o750, preinit_bytes, 0, 0),
            ("init.real", stat.S_IFREG | 0o750, init_bytes, 0, 0),
        ]
        if (mode == "liveusb" and preinit_bytes is not None)
        else [("init", stat.S_IFREG | 0o750, init_bytes, 0, 0)]
    )
    entries = [
        ("adb_debug.prop", stat.S_IFREG | 0o644, adb_debug_prop.encode("utf-8"), 0, 0),
        ("debug_ramdisk", stat.S_IFDIR | 0o755, b"", 0, 0),
        ("dev", stat.S_IFDIR | 0o755, b"", 0, 0),
        ("dev/console", stat.S_IFCHR | 0o600, b"", 5, 1),
        ("dev/kmsg", stat.S_IFCHR | 0o600, b"", 1, 11),
        ("dev/null", stat.S_IFCHR | 0o600, b"", 1, 3),
        ("dev/urandom", stat.S_IFCHR | 0o600, b"", 1, 9),
        ("force_debuggable", stat.S_IFREG | 0o644, b"", 0, 0),
        *init_entries,
        ("metadata", stat.S_IFDIR | 0o755, b"", 0, 0),
        ("mnt", stat.S_IFDIR | 0o755, b"", 0, 0),
        ("proc", stat.S_IFDIR | 0o755, b"", 0, 0),
        ("second_stage_resources", stat.S_IFDIR | 0o755, b"", 0, 0),
        ("sys", stat.S_IFDIR | 0o755, b"", 0, 0),
        ("system", stat.S_IFDIR | 0o755, b"", 0, 0),
        ("system/etc", stat.S_IFDIR | 0o755, b"", 0, 0),
        *etc_files,
    ]
    cpio_raw = build_cpio_newc(entries)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=9, mtime=0) as gz:
        gz.write(cpio_raw)
    return buf.getvalue()


def append_bootconfig(ramdisk_gz: bytes, bootconfig_text: str) -> bytes:
    """Append Linux 6.12 initrd bootconfig trailer (exact match to init/main.c)."""
    # Pad ramdisk to 4-byte boundary so bootconfig data starts aligned
    ramdisk_pad = ramdisk_gz + b"\x00" * ((4 - len(ramdisk_gz) % 4) % 4)
    bc_raw = bootconfig_text.encode("utf-8")
    if not bc_raw.endswith(b"\n"):
        bc_raw += b"\n"
    # Bootconfig requires null padding to 4-byte boundary (at least 1 NUL terminator)
    bc_pad_len = align_up(len(bc_raw) + 1, 4)
    bc_padded = bc_raw + b"\x00" * (bc_pad_len - len(bc_raw))
    csum = sum(bc_padded) & 0xFFFFFFFF
    trailer = struct.pack("<II", len(bc_padded), csum) + BOOTCONFIG_MAGIC
    return ramdisk_pad + bc_padded + trailer


def build_arm64_uimage_with_dtb(image_bytes: bytes, dtb_bytes: bytes) -> bytes:
    """Build U-Boot legacy uImage (IH_ARCH_ARM64=22, IH_COMP_NONE=0) + appended DTB."""
    assert image_bytes[56:60] == b"ARM\x64", "Kernel is not an ARM64 Image (missing ARMd magic)"
    text_offset = struct.unpack_from("<Q", image_bytes, 8)[0]
    image_size = struct.unpack_from("<Q", image_bytes, 16)[0]
    assert text_offset == 0, f"Unexpected ARM64 text_offset={hex(text_offset)}; adjust UIMAGE_LOAD_ADDR"
    assert UIMAGE_LOAD_ADDR + image_size <= KERNEL_STAGE_ADDR, (
        f"ARM64 Image+BSS ({hex(UIMAGE_LOAD_ADDR + image_size)}) overlaps FIP staging ({hex(KERNEL_STAGE_ADDR)})"
    )
    assert dtb_bytes[:4] == b"\xd0\x0d\xfe\xed", "Invalid FDT magic in DTB"
    assert len(dtb_bytes) <= FASTBOOT_FDT_MAX_BYTES, "DTB exceeds Fastboot 128 KiB FDT buffer"

    dcrc = zlib.crc32(image_bytes) & 0xFFFFFFFF
    name = b"Linux-6.12-ct1105-sb-arm64".ljust(32, b"\x00")[:32]
    hdr_zero = struct.pack(
        ">IIIIIIIBBBB32s",
        0x27051956,         # ih_magic
        0,                  # ih_hcrc placeholder
        0,                  # ih_time (deterministic)
        len(image_bytes),   # ih_size = Image ONLY (Fastboot locates DTB at +64 + ih_size!)
        UIMAGE_LOAD_ADDR,   # ih_load
        UIMAGE_LOAD_ADDR,   # ih_ep
        dcrc,               # ih_dcrc
        5,                  # IH_OS_LINUX
        22,                 # IH_ARCH_ARM64 -> Fastboot sets bl33_ep->spsr = 0x3c5 (AArch64 EL1h)
        2,                  # IH_TYPE_KERNEL
        0,                  # IH_COMP_NONE
        name,
    )
    hcrc = zlib.crc32(hdr_zero) & 0xFFFFFFFF
    hdr = hdr_zero[:4] + struct.pack(">I", hcrc) + hdr_zero[8:]
    return hdr + image_bytes + dtb_bytes


def patch_bl31_unlock_ns_peripherals(bl31_bytes: bytes) -> bytes:
    """Unlock Hi3798CV200 SEC_CFG SEC_ATTR_CTRL (0xf8a80010 = 0xfff9ffff) in EL3 bl31_platform_setup.

    On stock firmware, BL32 TrustedCore (sys_security_config @ mmcblk0p13+0x142bec) writes
    0xfff9ffff to 0xf8a80010 so Non-Secure EL1 Linux can access HI_IR (0xf8001000),
    I2C3 (0xf8b13000), and GPIO5 (0xf8004000). Without BL32, 0xf8a80010 stays 0x00000000
    (RAZ/WI from Non-Secure EL1). Redirects bl31_platform_setup's tail branch at 0x7ca00a2c
    into 6 unused vector-padding NOPs at 0x7ca08fc0..0x7ca08fd4 after EL3 MMU init.
    """
    assert len(bl31_bytes) == STOCK_BL31_BYTES and sha256_bytes(bl31_bytes) == STOCK_BL31_SHA256
    buf = bytearray(bl31_bytes)
    assert struct.unpack_from("<I", buf, 0x0A2C)[0] == 0x17FFFE4E, "Unexpected BL31 tail branch at 0x0a2c"
    for off in range(0x8FC0, 0x8FD8, 4):
        assert struct.unpack_from("<I", buf, off)[0] == 0xD503201F, f"Expected NOP at BL31+{off:#x}"
    struct.pack_into("<I", buf, 0x0A2C, 0x14002165)  # b 0x7ca08fc0
    trampoline = (
        0xD2800200,  # mov  x0, #0x10
        0xF2BF1500,  # movk x0, #0xf8a8, lsl #16   (0xf8a80010)
        0x12A000C1,  # movn w1, #0x6, lsl #16      (0xfff9ffff)
        0xB9000001,  # str  w1, [x0]
        0xD5033F9F,  # dsb  sy
        0x17FFDCE4,  # b    0x7ca00364
    )
    for idx, word in enumerate(trampoline):
        struct.pack_into("<I", buf, 0x8FC0 + idx * 4, word)
    out = bytes(buf)
    assert sha256_bytes(out) == PATCHED_BL31_UNLOCK_NS_SHA256
    return out


def build_fip(bl31_bytes: bytes, bl33_bytes: bytes, unlock_ns_peripherals: bool = False) -> bytes:
    """Build ATF FIP matching stock mmcblk0p18 ToC structure."""
    expected_bl31_sha = PATCHED_BL31_UNLOCK_NS_SHA256 if unlock_ns_peripherals else STOCK_BL31_SHA256
    assert len(bl31_bytes) == STOCK_BL31_BYTES and sha256_bytes(bl31_bytes) == expected_bl31_sha
    toc_header = struct.pack("<IIQ", FIP_TOC_NAME, FIP_TOC_SERIAL, 0)
    bl31_off = 16 + 40 * 3  # 136 bytes (3 ToC entries: BL31, BL33, NULL terminator)
    bl33_off = bl31_off + len(bl31_bytes)
    end_off = bl33_off + len(bl33_bytes)
    entries = (
        UUID_BL31 + struct.pack("<QQQ", bl31_off, len(bl31_bytes), 0)
        + UUID_BL33 + struct.pack("<QQQ", bl33_off, len(bl33_bytes), 0)
        + UUID_NULL + struct.pack("<QQQ", end_off, 0, 0)
    )
    return toc_header + entries + bl31_bytes + bl33_bytes


def build_android_boot_img(kernel_fip: bytes, ramdisk_bytes: bytes) -> bytes:
    """Build unsigned Android boot.img v0 (16384 B pages, legacy 3-component SHA-1 ID)."""
    sha1 = hashlib.sha1()
    sha1.update(kernel_fip)
    sha1.update(struct.pack("<I", len(kernel_fip)))
    sha1.update(ramdisk_bytes)
    sha1.update(struct.pack("<I", len(ramdisk_bytes)))
    sha1.update(b"")
    sha1.update(struct.pack("<I", 0))
    digest_padded = sha1.digest() + b"\x00" * 12

    hdr = struct.pack(
        "<8s10I16s512s32s",
        b"ANDROID!",
        len(kernel_fip),
        KERNEL_STAGE_ADDR,
        len(ramdisk_bytes),
        RAMDISK_LOAD_ADDR,
        0,
        SECOND_LOAD_ADDR,
        TAGS_LOAD_ADDR,
        ANDROID_PAGE_SIZE,
        0,  # unused / dt_size = 0 (DTB is appended inside FIP BL33)
        0,  # os_version = 0 (matches stock header)
        b"",  # name
        b"",  # cmdline (empty, matching stock; bootconfig + CONFIG_CMDLINE_EXTEND supply args)
        digest_padded,
    )
    assert len(hdr) == 608
    page0 = hdr + b"\x00" * (ANDROID_PAGE_SIZE - len(hdr))
    k_pad = kernel_fip + b"\x00" * (align_up(len(kernel_fip), ANDROID_PAGE_SIZE) - len(kernel_fip))
    r_pad = ramdisk_bytes + b"\x00" * (align_up(len(ramdisk_bytes), ANDROID_PAGE_SIZE) - len(ramdisk_bytes))
    return page0 + k_pad + r_pad


def self_verify(boot_img: bytes, expected_dtb: bytes, mode: str, unlock_ns_peripherals: bool | None = None):
    """Independently re-parse boot-unsigned.img exactly as CT1105-SB Fastboot & Linux 6.12 do."""
    assert boot_img[:8] == b"ANDROID!"
    k_sz, k_addr, r_sz, r_addr, s_sz, _, t_addr, pg_sz, dt_sz, _ = struct.unpack_from("<10I", boot_img, 8)
    assert pg_sz == ANDROID_PAGE_SIZE and s_sz == 0 and dt_sz == 0
    assert len(boot_img) <= USB_SELFBOOT_MAX_BYTES, (
        f"boot.img ({len(boot_img)} B) exceeds 32 MiB Fastboot USB SelfBoot hard cap"
    )
    assert USB_SELFBOOT_LOAD_ADDR + len(boot_img) <= UIMAGE_LOAD_ADDR, (
        f"USB SelfBoot buffer ({hex(USB_SELFBOOT_LOAD_ADDR + len(boot_img))}) overlaps UIMAGE_LOAD_ADDR ({hex(UIMAGE_LOAD_ADDR)})"
    )
    assert len(boot_img) + VENDOR_WRAPPER_RESERVE <= MMCBLK0P18_PARTITION_BYTES, (
        f"boot.img ({len(boot_img)} B) exceeds 40 MiB mmcblk0p18 partition limit"
    )
    assert k_addr + k_sz <= r_addr, "FIP staging buffer overlaps ramdisk load address"
    assert r_addr + r_sz <= 0x0FFF0000, "Ramdisk overlaps 0x0fff0000 stock memreserve"

    # Verify legacy 3-component SHA-1
    k_off = pg_sz
    r_off = k_off + align_up(k_sz, pg_sz)
    fip = boot_img[k_off : k_off + k_sz]
    rd = boot_img[r_off : r_off + r_sz]
    sha1 = hashlib.sha1()
    sha1.update(fip); sha1.update(struct.pack("<I", len(fip)))
    sha1.update(rd); sha1.update(struct.pack("<I", len(rd)))
    sha1.update(struct.pack("<I", 0))
    assert boot_img[576:596] == sha1.digest(), "Android boot.img SHA-1 mismatch"

    # Verify FIP ToC
    name, serial, flags = struct.unpack_from("<IIQ", fip, 0)
    assert (name, serial, flags) == (FIP_TOC_NAME, FIP_TOC_SERIAL, 0)
    u0 = fip[16:32]; o0, l0, _ = struct.unpack_from("<QQQ", fip, 32)
    u1 = fip[56:72]; o1, l1, _ = struct.unpack_from("<QQQ", fip, 72)
    u2 = fip[96:112]; o2, l2, _ = struct.unpack_from("<QQQ", fip, 112)
    assert u0 == UUID_BL31 and u1 == UUID_BL33 and u2 == UUID_NULL and l2 == 0 and o2 == len(fip)
    bl31_sha = sha256_bytes(fip[o0 : o0 + l0])
    if unlock_ns_peripherals is True:
        assert bl31_sha == PATCHED_BL31_UNLOCK_NS_SHA256
    elif unlock_ns_peripherals is False:
        assert bl31_sha == STOCK_BL31_SHA256
    else:
        assert bl31_sha in (STOCK_BL31_SHA256, PATCHED_BL31_UNLOCK_NS_SHA256)

    # Verify ARM64 uImage + appended DTB exactly as Fastboot 0xc1b208..0xc1b2b0 does
    bl33 = fip[o1 : o1 + l1]
    magic, hcrc, _, ih_size, load, ep, dcrc, os_v, arch, itype, comp = struct.unpack_from(">IIIIIIIBBBB", bl33, 0)
    assert magic == 0x27051956 and os_v == 5 and arch == 22 and itype == 2 and comp == 0
    assert load == ep == UIMAGE_LOAD_ADDR
    hdr_zero = bl33[:4] + b"\x00\x00\x00\x00" + bl33[8:64]
    assert (zlib.crc32(hdr_zero) & 0xFFFFFFFF) == hcrc
    img_payload = bl33[64 : 64 + ih_size]
    assert (zlib.crc32(img_payload) & 0xFFFFFFFF) == dcrc
    assert img_payload[56:60] == b"ARM\x64"
    appended_dtb = bl33[64 + ih_size :]
    assert appended_dtb == expected_dtb and appended_dtb[:4] == b"\xd0\x0d\xfe\xed"

    # Verify Linux Bootconfig trailer exactly as init/main.c get_boot_config_from_initrd() does
    assert rd.endswith(BOOTCONFIG_MAGIC)
    bc_sz, bc_csum = struct.unpack_from("<II", rd, len(rd) - len(BOOTCONFIG_MAGIC) - 8)
    bc_start = len(rd) - len(BOOTCONFIG_MAGIC) - 8 - bc_sz
    bc_data = rd[bc_start : bc_start + bc_sz]
    assert (sum(bc_data) & 0xFFFFFFFF) == bc_csum
    # Verify gzip or zstd stream decompresses cleanly and any padding before bootconfig is 0..3 NUL bytes
    stream = rd[:bc_start]
    if stream[:4] == b"\x28\xb5\x2f\xfd":
        lib_path = "/opt/homebrew/lib/libzstd.dylib" if os.path.exists("/opt/homebrew/lib/libzstd.dylib") else (
            ctypes.util.find_library("zstd") or "libzstd.so.1"
        )
        lib = ctypes.CDLL(lib_path)
        lib.ZSTD_findFrameCompressedSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        lib.ZSTD_findFrameCompressedSize.restype = ctypes.c_size_t
        lib.ZSTD_getFrameContentSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        lib.ZSTD_getFrameContentSize.restype = ctypes.c_ulonglong
        lib.ZSTD_decompress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
        lib.ZSTD_decompress.restype = ctypes.c_size_t
        lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
        lib.ZSTD_isError.restype = ctypes.c_uint
        fsz = lib.ZSTD_findFrameCompressedSize(stream, len(stream))
        assert not lib.ZSTD_isError(fsz) and fsz <= len(stream), "Invalid zstd initramfs frame"
        unused = stream[fsz:]
        assert len(unused) < 4 and set(unused) <= {0}, f"unexpected trailing bytes before bootconfig: {unused!r}"
        dsz = lib.ZSTD_getFrameContentSize(stream, fsz)
        assert 0 < dsz < (256 << 20), "Invalid zstd initramfs content size"
        out_buf = ctypes.create_string_buffer(dsz)
        res = lib.ZSTD_decompress(out_buf, dsz, stream, fsz)
        assert not lib.ZSTD_isError(res) and res == dsz, "ZSTD initramfs decompression failed"
        cpio_bytes = out_buf.raw
    else:
        dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
        cpio_bytes = dec.decompress(stream) + dec.flush()
        assert dec.eof and len(dec.unused_data) < 4 and set(dec.unused_data) <= {0}, (
            f"unexpected trailing bytes before bootconfig: {dec.unused_data!r}"
        )
    assert b"system/etc/fstab.bigfish" in cpio_bytes and b"TRAILER!!!" in cpio_bytes
    if mode == "liveusb":
        assert b"system/etc/fstab.bigfish_liveusb" in cpio_bytes
        idx = cpio_bytes.index(b"system/etc/fstab.bigfish_liveusb\x00")
        end_idx = cpio_bytes.index(b"070701", idx)
        fstab_body = cpio_bytes[idx + len(b"system/etc/fstab.bigfish_liveusb\x00") : end_idx].strip(b"\x00")
        active_lines = [ln.strip() for ln in fstab_body.splitlines() if ln.strip() and not ln.lstrip().startswith(b"#")]
        assert active_lines and all(
            ln.startswith((b"/dev/block/sda", b"/dev/block/loop")) for ln in active_lines
        ), f"Live-USB fstab has non-USB mount entries: {active_lines!r}"
        assert all(b"mmcblk" not in ln and b"mtd" not in ln and b"by-name" not in ln for ln in active_lines)
        assert b"f9830000.mmc" not in bc_data, "Live-USB bootconfig must not list internal eMMC as boot_devices"

    return {
        "mode": mode,
        "fastboot_arm64_arch_22_ok": True,
        "fastboot_appended_dtb_offset_ok": True,
        "fip_bl31_stock_exact_ok": bl31_sha == STOCK_BL31_SHA256,
        "fip_bl31_ns_peripherals_unlocked": bl31_sha == PATCHED_BL31_UNLOCK_NS_SHA256,
        "android_bootimg_sha1_ok": True,
        "linux_bootconfig_checksum_ok": True,
        "ram_layout_disjoint_ok": True,
        "usb_selfboot_0x01000000_no_overlap_ok": True,
        "fits_usb_selfboot_32mib_ok": True,
        "fits_mmcblk0p18_40mib_ok": True,
        "liveusb_zero_internal_emmc_mounts_ok": mode == "liveusb",
        "boot_img_bytes": len(boot_img),
        "usb_selfboot_32mib_free_bytes": USB_SELFBOOT_MAX_BYTES - len(boot_img),
        "mmcblk0p18_free_bytes_after_wrapper_reserve": MMCBLK0P18_PARTITION_BYTES - len(boot_img) - VENDOR_WRAPPER_RESERVE,
    }


def load_required_kernel_config(path: Path = REQUIRED_KERNEL_CONFIG) -> list:
    """Exact .config lines (CONFIG_X=y) the CT1105-SB hardware kernel must contain.

    Same file wsl/06k-kernel-ct1105.sh enforces at kernel build time, so the two checks cannot drift apart.
    """
    entries = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not re.fullmatch(r"CONFIG_[A-Z0-9_]+=y", line):
            raise ValueError(f"malformed entry in {path}: {line!r}")
        entries.append(line)
    if not entries:
        raise ValueError(f"empty required kernel config list: {path}")
    return entries


def check_kernel_config(config_path: Path, required: list) -> dict:
    """Report which required lines are absent from a kernel .config (built-in only: =m does not count)."""
    cfg_lines = set(config_path.read_text(encoding="utf-8", errors="replace").splitlines())
    missing = [k for k in required if k not in cfg_lines]
    return {"checked": True, "skipped_by_flag": False, "all_present": not missing, "missing": missing,
            "required_count": len(required)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel", type=Path, default=DEFAULT_KERNEL if DEFAULT_KERNEL.is_file() else None,
                    required=not DEFAULT_KERNEL.is_file(), help="Path to uncompressed ARM64 Image")
    ap.add_argument("--kernel-config", type=Path,
                    default=DEFAULT_KERNEL_CONFIG if DEFAULT_KERNEL_CONFIG.is_file() else None,
                    help="Kernel .config that produced --kernel; every line of kernel/ct1105_sb.required must be present")
    ap.add_argument("--skip-kernel-config-check", action="store_true",
                    help="Assemble without verifying the kernel .config (recorded in manifest.json; not for hardware use)")
    ap.add_argument("--mode", choices=("liveusb", "emmc"), default="liveusb",
                    help="Storage mount mode: liveusb (default, zero internal flash writes) or emmc")
    ap.add_argument("--dtb", type=Path, default=DEFAULT_DTB)
    ap.add_argument("--fstab", type=Path, default=None)
    ap.add_argument("--init", type=Path, default=DEFAULT_INIT)
    ap.add_argument("--preinit", type=Path, default=DEFAULT_PREINIT)
    ap.add_argument("--stock-p18", type=Path, default=DEFAULT_STOCK_P18)
    ap.add_argument("--unlock-ns-peripherals", action="store_true",
                    help="Patch EL3 BL31 to set SEC_CFG 0xf8a80010 = 0xfff9ffff (unlocks HI_IR, I2C3, GPIO5 for NS EL1)")
    ap.add_argument("--system", type=Path, help="Optional system.raw.img to verify EROFS & 800 MiB fit")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if args.fstab is None:
        args.fstab = DEFAULT_FSTAB_LIVEUSB if args.mode == "liveusb" else DEFAULT_FSTAB_EMMC

    # Verify the kernel's .config before reading anything else or creating --out, so a kernel built without the
    # CT1105-SB drivers (e.g. the 2026-11-14 GKI + eMMC experiment) can never yield a boot image.
    required = load_required_kernel_config()
    if args.skip_kernel_config_check:
        hw_driver_check = {"checked": False, "skipped_by_flag": True, "all_present": None, "missing": None,
                           "required_count": len(required)}
    else:
        if args.kernel_config is None:
            ap.error("--kernel-config is required (or pass --skip-kernel-config-check explicitly)")
        if not args.kernel_config.is_file():
            ap.error(f"--kernel-config not found: {args.kernel_config}")
        hw_driver_check = check_kernel_config(args.kernel_config, required)
        if not hw_driver_check["all_present"]:
            raise SystemExit("Refusing to assemble: kernel .config lacks required CT1105-SB options: "
                             + ", ".join(hw_driver_check["missing"]))
        hw_driver_check["kernel_config"] = {"path": str(args.kernel_config),
                                            "sha256": sha256_file(args.kernel_config)}
    hw_driver_check["required_list"] = {"path": str(REQUIRED_KERNEL_CONFIG),
                                        "sha256": sha256_file(REQUIRED_KERNEL_CONFIG)}

    args.out.mkdir(parents=True, exist_ok=True)

    init_bytes = args.init.read_bytes()
    assert sha256_bytes(init_bytes) == STOCK_INIT_SHA256, "init_first_stage SHA-256 mismatch"
    fstab_bytes = args.fstab.read_bytes()
    dtb_bytes = args.dtb.read_bytes()
    kernel_bytes = args.kernel.read_bytes()

    p18_data = args.stock_p18.read_bytes()
    bl31_bytes = p18_data[STOCK_BL31_OFFSET : STOCK_BL31_OFFSET + STOCK_BL31_BYTES]
    assert sha256_bytes(bl31_bytes) == STOCK_BL31_SHA256, "stock BL31 SHA-256 mismatch"
    if args.unlock_ns_peripherals:
        bl31_bytes = patch_bl31_unlock_ns_peripherals(bl31_bytes)

    adb_debug_prop = (
        "ro.adb.secure=1\n"
        "ro.debuggable=1\n"
        "ro.force.debuggable=1\n"
        "persist.sys.disable_rescue=true\n"
    )
    if args.mode == "liveusb":
        assert b"/dev/block/by-name/" not in fstab_bytes, "liveusb fstab must not mount internal by-name partitions"
        bootconfig_text = (
            'androidboot.hardware = "bigfish"\n'
            'androidboot.fstab_suffix = "bigfish_liveusb"\n'
            f'androidboot.boot_devices = "{LIVEUSB_BOOT_DEVICES}"\n'
            'androidboot.selinux = "permissive"\n'
            'androidboot.verifiedbootstate = "orange"\n'
            'androidboot.serialno = "CT1105SB0001"\n'
            'androidboot.audio.tinyalsa.ignore_output = "false"\n'
            'androidboot.audio.tinyalsa.simulate_input = "false"\n'
        )
    else:
        bootconfig_text = (
            'androidboot.hardware = "bigfish"\n'
            f'androidboot.boot_devices = "{EMMC_BOOT_DEVICES}"\n'
            'androidboot.selinux = "permissive"\n'
            'androidboot.verifiedbootstate = "orange"\n'
            'androidboot.serialno = "CT1105SB0001"\n'
            'androidboot.audio.tinyalsa.ignore_output = "false"\n'
            'androidboot.audio.tinyalsa.simulate_input = "false"\n'
        )

    preinit_bytes = args.preinit.read_bytes() if (args.mode == "liveusb" and args.preinit and args.preinit.is_file()) else None
    ramdisk_gz = build_ramdisk(init_bytes, fstab_bytes, adb_debug_prop, args.mode, preinit_bytes=preinit_bytes)
    ramdisk_bc = append_bootconfig(ramdisk_gz, bootconfig_text)
    bl33_bytes = build_arm64_uimage_with_dtb(kernel_bytes, dtb_bytes)
    fip_bytes = build_fip(bl31_bytes, bl33_bytes, unlock_ns_peripherals=args.unlock_ns_peripherals)
    boot_img = build_android_boot_img(fip_bytes, ramdisk_bc)

    checks = self_verify(boot_img, dtb_bytes, args.mode, unlock_ns_peripherals=args.unlock_ns_peripherals)

    system_info = None
    if args.system and args.system.is_file():
        sz = args.system.stat().st_size
        with args.system.open("rb") as f:
            f.seek(1024)
            sb = f.read(128)
        assert struct.unpack("<I", sb[:4])[0] == 0xE0F5E1E2, "system image is not raw EROFS"
        erofs_sz = struct.unpack("<I", sb[0x24:0x28])[0] << sb[0x0C]
        assert erofs_sz <= MMCBLK0P19_PARTITION_BYTES, "EROFS exceeds 800 MiB mmcblk0p19"
        system_info = {
            "path": str(args.system),
            "bytes": sz,
            "erofs_bytes": erofs_sz,
            "fits_mmcblk0p19_800mib": True,
            "free_bytes": MMCBLK0P19_PARTITION_BYTES - erofs_sz,
            "sha256": sha256_file(args.system),
        }

    # Write outputs
    artifacts = {
        "ramdisk.cpio.gz": ramdisk_gz,
        "bootconfig.txt": bootconfig_text.encode("utf-8"),
        "ramdisk-bootconfig.cpio.gz": ramdisk_bc,
        "bl33-uimage-dtb.bin": bl33_bytes,
        "fip-bl31-bl33.bin": fip_bytes,
        "boot-unsigned.img": boot_img,
    }
    artifact_meta = {}
    for name, data in artifacts.items():
        p = args.out / name
        p.write_bytes(data)
        artifact_meta[name] = {"bytes": len(data), "sha256": sha256_bytes(data)}

    manifest = {
        "target": "CT1105-SB (HiSilicon Hi3798CV200 / bigfish)",
        "signed": False,
        "vendor_signature_fabricated": False,
        "device_accessed": False,
        "kernel_hw_drivers": hw_driver_check,
        "ram_map": {
            "dtb_dest_by_bl31": hex(TAGS_LOAD_ADDR),
            "kernel_image_load_ep": hex(UIMAGE_LOAD_ADDR),
            "fip_stage_addr": hex(KERNEL_STAGE_ADDR),
            "ramdisk_load_addr": hex(RAMDISK_LOAD_ADDR),
        },
        "inputs": {
            "kernel": {"path": str(args.kernel), "bytes": len(kernel_bytes), "sha256": sha256_bytes(kernel_bytes)},
            "dtb": {"path": str(args.dtb), "bytes": len(dtb_bytes), "sha256": sha256_bytes(dtb_bytes)},
            "fstab": {"path": str(args.fstab), "bytes": len(fstab_bytes), "sha256": sha256_bytes(fstab_bytes)},
            "init_first_stage": {"path": str(args.init), "bytes": len(init_bytes), "sha256": sha256_bytes(init_bytes)},
            "bl31_from_stock_p18": {"bytes": len(bl31_bytes), "sha256": sha256_bytes(bl31_bytes)},
        },
        "system_image": system_info,
        "self_verification": checks,
        "artifacts": artifact_meta,
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
