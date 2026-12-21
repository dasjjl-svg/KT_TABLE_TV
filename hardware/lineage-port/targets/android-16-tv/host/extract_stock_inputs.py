#!/usr/bin/env python3
"""Read-only extractor for stock CT110X bootloader, ATF BL31, and QCA6174A Wi-Fi/BT firmware.

Accepts either:
  - an unpacked CT110X stock firmware dump directory (spi_flash_4MiB.img, kernel.img / reserved2.img,
    system.img / reserved3.img), automatically detecting the active A/B slot (bootid=1 vs bootid=2), OR
  - a local read-only system-backup capture directory (mmcblk0p18.img / mmcblk0p19.img).

Includes a pure-Python read-only ext4 extent reader so firmware extraction works on macOS, Linux,
and Windows without requiring external e2fsprogs/debugfs binaries.
Never modifies input images and never fabricates vendor signatures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess

FIP_TOC_NAME = 0xAA640001
UUID_BL31 = bytes.fromhex("47d4086d4cfe98469b952950cbbd5a00")
ADVCA_MAGIC = b"Hisilicon_ADVCA_ImgHead_MagicNum"
CT1105_SB_FASTBOOT_BYTES = 300032
CT1105_SB_FASTBOOT_SHA256 = "c4461947bdeebe3d81dfb0c0162e4d257397c93866518486bd178f8cd139cf26"
CT1105_SB_BL31_SHA256 = "6adfcb7f8d78263476646c9d2a6d26ba5a3da14f6b640d5f3b4beb1985ef97ab"
QCA6174_BOARD_DATA_BYTES = 8124


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise ValueError(msg)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_regular_ro(path: Path) -> bytes:
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode), f"Input must be a regular non-symlink file: {path}")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as f:
        after = os.fstat(f.fileno())
        require((st.st_dev, st.st_ino) == (after.st_dev, after.st_ino), "File changed while opening")
        return f.read()


class ReadOnlyExt4:
    """Minimal read-only ext4 directory/file reader (supports direct blocks and extent trees)."""

    def __init__(self, path: Path) -> None:
        st = path.lstat()
        require(stat.S_ISREG(st.st_mode), f"ext4 image must be a regular file: {path}")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        self._fp = os.fdopen(fd, "rb")
        self._fp.seek(0x400)
        sb = self._fp.read(0x400)
        require(len(sb) == 0x400 and struct.unpack_from("<H", sb, 0x38)[0] == 0xEF53, "Not a valid raw ext4 image")
        log_blk = struct.unpack_from("<I", sb, 0x18)[0]
        self.block_size = 1024 << log_blk
        self.inodes_per_group = struct.unpack_from("<I", sb, 0x28)[0]
        self.inode_size = struct.unpack_from("<H", sb, 0x58)[0]
        incompat = struct.unpack_from("<I", sb, 0x60)[0]
        desc = struct.unpack_from("<H", sb, 0xFE)[0] if (incompat & 0x80) else 32
        self.desc_size = desc or 32
        self.gdt_offset = self.block_size if self.block_size > 1024 else 2048

    def close(self) -> None:
        self._fp.close()

    def __enter__(self) -> ReadOnlyExt4:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _read_inode_raw(self, ino: int) -> bytes:
        grp = (ino - 1) // self.inodes_per_group
        idx = (ino - 1) % self.inodes_per_group
        self._fp.seek(self.gdt_offset + grp * self.desc_size)
        gd = self._fp.read(self.desc_size)
        it_lo = struct.unpack_from("<I", gd, 8)[0]
        it_hi = struct.unpack_from("<I", gd, 40)[0] if self.desc_size >= 64 else 0
        it_blk = (it_hi << 32) | it_lo
        self._fp.seek(it_blk * self.block_size + idx * self.inode_size)
        return self._fp.read(self.inode_size)

    def _read_inode_bytes(self, ino: int) -> tuple[int, bytes]:
        raw = self._read_inode_raw(ino)
        mode, _, size_lo = struct.unpack_from("<HHI", raw, 0)
        flags = struct.unpack_from("<I", raw, 0x20)[0]
        iblock = raw[0x28:0x64]
        out = bytearray()
        if flags & 0x80000:
            def walk_ext(buf: bytes) -> None:
                magic, entries, _, depth, _ = struct.unpack_from("<4HI", buf, 0)
                require(magic == 0xF30A, "Corrupt ext4 extent header")
                if depth == 0:
                    for i in range(entries):
                        ee_blk, ee_len, ee_hi, ee_lo = struct.unpack_from("<IHHI", buf, 12 + i * 12)
                        pblk = (ee_hi << 32) | ee_lo
                        nblks = ee_len & 0x7FFF
                        while len(out) < ee_blk * self.block_size:
                            out.extend(b"\x00" * self.block_size)
                        if ee_len > 0x8000:
                            out.extend(b"\x00" * (nblks * self.block_size))
                        else:
                            self._fp.seek(pblk * self.block_size)
                            out.extend(self._fp.read(nblks * self.block_size))
                else:
                    for i in range(entries):
                        _, lo, hi, _ = struct.unpack_from("<IIHH", buf, 12 + i * 12)
                        self._fp.seek(((hi << 32) | lo) * self.block_size)
                        walk_ext(self._fp.read(self.block_size))
            walk_ext(iblock)
        else:
            for i in range(12):
                blk = struct.unpack_from("<I", iblock, i * 4)[0]
                if blk:
                    self._fp.seek(blk * self.block_size)
                    out.extend(self._fp.read(self.block_size))
        return mode, bytes(out[:size_lo])

    def _listdir(self, ino: int) -> dict[str, int]:
        _, data = self._read_inode_bytes(ino)
        pos = 0
        entries: dict[str, int] = {}
        while pos + 8 <= len(data):
            d_ino, rec_len, name_len, _ = struct.unpack_from("<IHBB", data, pos)
            if rec_len == 0:
                break
            if d_ino != 0:
                name = data[pos + 8 : pos + 8 + name_len].decode("utf-8", "replace")
                entries[name] = d_ino
            pos += rec_len
        return entries

    def read_file(self, posix_path: str) -> bytes | None:
        ino = 2
        parts = [p for p in posix_path.split("/") if p]
        for part in parts:
            children = self._listdir(ino)
            if part not in children:
                return None
            ino = children[part]
        mode, data = self._read_inode_bytes(ino)
        require(stat.S_ISREG(mode), f"Expected regular file in ext4: {posix_path}")
        return data


def detect_spi_bootid(spi_bytes: bytes) -> int:
    """Detect active slot (1 or 2) from signed SPI bootargs at 0x100000 / 0x200000."""
    for env_off in (0x100000, 0x200000):
        if env_off + 0x20000 <= len(spi_bytes):
            window = spi_bytes[env_off : env_off + 0x20000]
            m = re.search(rb"bootid=([12])\x00", window)
            if m:
                return int(m.group(1))
    return 2


def is_valid_fastboot_header(region: bytes) -> bool:
    if ADVCA_MAGIC in region[:0x4000]:
        return True
    if len(region) >= 0x3400 and b"Hi3798CV200" in region[0x3000:0x3040]:
        return True
    return False


def extract_fastboot_from_spi(spi_bytes: bytes, max_partition_bytes: int = 0x100000) -> bytes:
    """Extract the signed Fastboot image from the first 1 MiB of a 4 MiB SPI NOR dump."""
    require(len(spi_bytes) >= max_partition_bytes, "SPI dump smaller than 1 MiB fastboot partition")
    region = spi_bytes[:max_partition_bytes]
    require(is_valid_fastboot_header(region), "SPI fastboot region lacks Hi3798CV200 BootROM / ADVCA header")
    if len(region) >= 0x6400 and b"Hi3798CV200" in region[0x3000:0x3040]:
        aux_off, aux_len = struct.unpack_from("<II", region, 0x0214)
        boot_len = struct.unpack_from("<I", region, 0x0408)[0]
        hdr_total = aux_off + aux_len + boot_len
        if 0x6400 < hdr_total <= max_partition_bytes and not region[hdr_total:].strip(b"\x00\xff"):
            return region[:hdr_total]
    end = len(region.rstrip(b"\x00\xff"))
    aligned_end = (end + 511) & ~511
    require(0 < aligned_end <= max_partition_bytes, "Invalid fastboot image length in SPI dump")
    return region[:aligned_end]


def extract_bl31_from_kernel_partition(part_bytes: bytes) -> tuple[bytes, int]:
    """Locate ATF FIP ToC inside stock (raw or ADVCA-wrapped) Android boot.img partition and extract BL31."""
    boot_off = part_bytes.find(b"ANDROID!", 0, 32768)
    require(boot_off >= 0, "Kernel partition does not contain ANDROID! boot header within first 32 KiB")
    page_size = struct.unpack_from("<I", part_bytes, boot_off + 36)[0]
    require(page_size in (2048, 4096, 8192, 16384), f"Unsupported boot.img page size: {page_size}")
    for fip_off in (boot_off + page_size, 24576, 16384, 32768):
        if fip_off + 136 <= len(part_bytes) and struct.unpack_from("<I", part_bytes, fip_off)[0] == FIP_TOC_NAME:
            pos = fip_off + 16
            for _ in range(8):
                uuid = part_bytes[pos : pos + 16]
                off, size, _ = struct.unpack_from("<QQQ", part_bytes, pos + 16)
                if uuid == b"\x00" * 16:
                    break
                if uuid == UUID_BL31:
                    require(size > 0 and fip_off + off + size <= len(part_bytes), "BL31 entry out of bounds")
                    return part_bytes[fip_off + off : fip_off + off + size], fip_off + off
                pos += 40
    raise ValueError("ATF FIP ToC with UUID_BL31 not found in kernel partition")


def verify_qca_rome_fw(rampatch: bytes, nvm: bytes) -> dict:
    """Verify QCA6174A Rome 3.2 USB rampatch (ver_offset=16, hdr=28) and NVM (hdr=4) headers."""
    require(len(rampatch) > 28 and rampatch[0] == 0x01, "Invalid QCA rampatch TLV header")
    rom_low, patch_ver = struct.unpack_from("<HH", rampatch, 18)
    require(len(nvm) > 4 and nvm[0] == 0x02, "Invalid QCA NVM TLV header")
    return {
        "rom_version": f"0x{rom_low:08x}",
        "patch_version": f"0x{patch_ver:04x}",
        "rampatch_bytes": len(rampatch),
        "rampatch_sha256": sha256_bytes(rampatch),
        "nvm_bytes": len(nvm),
        "nvm_sha256": sha256_bytes(nvm),
    }


def find_debugfs() -> str | None:
    hb = Path("/opt/homebrew/opt/e2fsprogs/sbin/debugfs")
    return str(hb) if hb.is_file() else shutil.which("debugfs")


def extract_system_firmware_files(sys_src: Path, out_dir: Path) -> dict:
    """Extract QCA6174A Bluetooth (btfw32.tlv + btnv32.bin) and Wi-Fi board cal (fakeboar.bin -> board.bin)."""
    found: dict = {}
    rp_bytes: bytes | None = None
    nv_bytes: bytes | None = None
    bd_bytes: bytes | None = None

    try:
        with ReadOnlyExt4(sys_src) as fs:
            rp_bytes = fs.read_file("/lib/firmware/btfw32.tlv")
            nv_bytes = fs.read_file("/lib/firmware/btnv32.bin")
            bd_bytes = fs.read_file("/lib/firmware/fakeboar.bin")
    except ValueError:
        dbg = find_debugfs()
        if dbg is not None:
            tmp = out_dir / ".dbg_tmp"
            tmp.mkdir(parents=True, exist_ok=True)
            for src_p, dst_n in (
                ("/lib/firmware/btfw32.tlv", "rp"),
                ("/lib/firmware/btnv32.bin", "nv"),
                ("/lib/firmware/fakeboar.bin", "bd"),
            ):
                subprocess.run([dbg, "-R", f"dump {src_p} {dst_n}", str(sys_src)],
                               cwd=tmp, check=False, capture_output=True)
            if (tmp / "rp").is_file():
                rp_bytes = (tmp / "rp").read_bytes()
            if (tmp / "nv").is_file():
                nv_bytes = (tmp / "nv").read_bytes()
            if (tmp / "bd").is_file():
                bd_bytes = (tmp / "bd").read_bytes()
            shutil.rmtree(tmp, ignore_errors=True)

    if rp_bytes is not None and nv_bytes is not None:
        qca_dir = out_dir / "firmware/qca"
        qca_dir.mkdir(parents=True, exist_ok=True)
        (qca_dir / "rampatch_usb_00000302.bin").write_bytes(rp_bytes)
        (qca_dir / "nvm_usb_00000302.bin").write_bytes(nv_bytes)
        found["qca_bluetooth_firmware"] = {
            "source": sys_src.name,
            **verify_qca_rome_fw(rp_bytes, nv_bytes),
        }

    if bd_bytes is not None and len(bd_bytes) == QCA6174_BOARD_DATA_BYTES:
        ath_dir = out_dir / "firmware/ath10k/QCA6174/hw3.0"
        ath_dir.mkdir(parents=True, exist_ok=True)
        (ath_dir / "board.bin").write_bytes(bd_bytes)
        found["qca6174_wifi_board_cal"] = {
            "source": sys_src.name,
            "bytes": len(bd_bytes),
            "sha256": sha256_bytes(bd_bytes),
        }

    return found


def extract_from_directory(src_dir: Path, out_dir: Path) -> dict:
    src_dir, out_dir = src_dir.resolve(), out_dir.resolve()
    require(src_dir.is_dir() and not src_dir.is_symlink(), "Source must be a regular directory")
    require(not out_dir.exists(), f"Output directory already exists: {out_dir}")
    out_dir.mkdir(parents=True)

    report: dict = {"schema": 2, "device_modified": False, "artifacts": {}}

    spi_candidates = sorted(src_dir.glob("*spi*4MiB*.img")) + sorted(src_dir.glob("*SPI*4MiB*.img"))
    bootid = 2
    if spi_candidates:
        spi_raw = open_regular_ro(spi_candidates[0])
        bootid = detect_spi_bootid(spi_raw)
        fb = extract_fastboot_from_spi(spi_raw)
        fb_out = out_dir / "fastboot.bin"
        fb_out.write_bytes(fb)
        report["bootid_detected"] = bootid
        report["artifacts"]["fastboot.bin"] = {
            "source": spi_candidates[0].name,
            "bytes": len(fb),
            "sha256": sha256_bytes(fb),
            "matches_ct1105_sb_1_0_2430": sha256_bytes(fb) == CT1105_SB_FASTBOOT_SHA256,
        }

    images_sub = src_dir / "images" if (src_dir / "images").is_dir() else src_dir
    kernel_order = (
        ["reserved2.img", "mmcblk0p18.img", "kernel.img", "mmcblk0p15.img"]
        if bootid == 2
        else ["kernel.img", "mmcblk0p15.img", "reserved2.img", "mmcblk0p18.img"]
    )
    kernel_src = next((images_sub / n for n in kernel_order if (images_sub / n).is_file()), None)
    require(kernel_src is not None, "No stock kernel partition (reserved2.img / mmcblk0p18.img / kernel.img) found")
    bl31, bl31_off = extract_bl31_from_kernel_partition(open_regular_ro(kernel_src))
    (out_dir / "bl31.bin").write_bytes(bl31)
    report["artifacts"]["bl31.bin"] = {
        "source": kernel_src.name,
        "offset": bl31_off,
        "bytes": len(bl31),
        "sha256": sha256_bytes(bl31),
        "matches_ct1105_sb_stock": sha256_bytes(bl31) == CT1105_SB_BL31_SHA256,
    }

    sys_order = (
        ["reserved3.img", "mmcblk0p19.img", "system.img", "mmcblk0p16.img"]
        if bootid == 2
        else ["system.img", "mmcblk0p16.img", "reserved3.img", "mmcblk0p19.img"]
    )
    sys_src = next((images_sub / n for n in sys_order if (images_sub / n).is_file()), None)
    if sys_src is not None:
        report["artifacts"].update(extract_system_firmware_files(sys_src, out_dir))

    (out_dir / "STOCK_INPUTS_MANIFEST.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stock-dir", type=Path, required=True, help="Unpacked CT110X dump or system-backup directory")
    ap.add_argument("--out-dir", type=Path, required=True, help="New directory for extracted read-only inputs")
    args = ap.parse_args()
    print(json.dumps(extract_from_directory(args.stock_dir, args.out_dir), indent=2))


if __name__ == "__main__":
    main()
