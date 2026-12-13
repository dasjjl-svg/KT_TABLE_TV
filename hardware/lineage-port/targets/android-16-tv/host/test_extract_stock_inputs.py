#!/usr/bin/env python3
"""Unit tests for extract_stock_inputs.py using synthetic fixtures (zero vendor blobs)."""
from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

import extract_stock_inputs as ext


def make_synthetic_spi(bootid: int = 2, fb_len: int = 4096) -> bytes:
    buf = bytearray(b"\xff" * (4 * 1024 * 1024))
    payload = ext.ADVCA_MAGIC + b"SYNTH_FASTBOOT_BODY" * 80
    buf[:len(payload)] = payload
    buf[fb_len - 4 : fb_len] = b"END!"
    env = f"bootdelay=0\x00bootid={bootid}\x00".encode("ascii")
    buf[0x100000 : 0x100000 + len(env)] = env
    return bytes(buf)


def make_synthetic_kernel_part(bl31_body: bytes = b"SYNTH_BL31_PAYLOAD" * 32) -> bytes:
    part = bytearray(65536)
    part[:8] = b"ANDROID!"
    struct.pack_into("<I", part, 36, 16384)
    fip_off = 24576
    struct.pack_into("<IIQ", part, fip_off, ext.FIP_TOC_NAME, 0x12345678, 0)
    bl31_rel = 136
    part[fip_off + 16 : fip_off + 32] = ext.UUID_BL31
    struct.pack_into("<QQQ", part, fip_off + 32, bl31_rel, len(bl31_body), 0)
    part[fip_off + bl31_rel : fip_off + bl31_rel + len(bl31_body)] = bl31_body
    return bytes(part)


def make_synthetic_ext4_with_firmware() -> tuple[bytes, bytes, bytes, bytes]:
    """Build a minimal 64 KiB synthetic ext4 image with /lib/firmware/{btfw32.tlv,btnv32.bin,fakeboar.bin}."""
    blk = 4096
    img = bytearray(16 * blk)
    # Superblock at 0x400: block_size=4096 (log=2), inodes_per_group=16, inode_size=128, magic=0xEF53
    struct.pack_into("<I", img, 0x400 + 0x18, 2)
    struct.pack_into("<I", img, 0x400 + 0x28, 16)
    struct.pack_into("<H", img, 0x400 + 0x38, 0xEF53)
    struct.pack_into("<H", img, 0x400 + 0x58, 128)
    # Group descriptor at block 1 (offset 4096): inode table at block 2
    struct.pack_into("<I", img, blk + 8, 2)

    def put_inode(ino: int, mode: int, size: int, blocks: list[int]) -> None:
        off = 2 * blk + (ino - 1) * 128
        struct.pack_into("<HHI", img, off, mode, 0, size)
        for idx, b in enumerate(blocks):
            struct.pack_into("<I", img, off + 0x28 + idx * 4, b)

    def make_dir_block(entries: list[tuple[int, str]]) -> bytes:
        b = bytearray(blk)
        pos = 0
        for idx, (d_ino, name) in enumerate(entries):
            nb = name.encode("ascii")
            rec = (blk - pos) if idx == len(entries) - 1 else ((8 + len(nb) + 3) & ~3)
            struct.pack_into("<IHBB", b, pos, d_ino, rec, len(nb), 1)
            b[pos + 8 : pos + 8 + len(nb)] = nb
            pos += rec
        return bytes(b)

    rampatch = bytearray(64)
    rampatch[0] = 0x01
    struct.pack_into("<HH", rampatch, 18, 0x0302, 0x013B)
    nvm = bytearray(16)
    nvm[0] = 0x02
    board_cal = b"B" * ext.QCA6174_BOARD_DATA_BYTES

    # Block 3: root dir (/ -> lib=3), Block 4: lib dir (firmware=4), Block 5: firmware dir
    img[3 * blk : 4 * blk] = make_dir_block([(3, "lib")])
    img[4 * blk : 5 * blk] = make_dir_block([(4, "firmware")])
    img[5 * blk : 6 * blk] = make_dir_block([(5, "btfw32.tlv"), (6, "btnv32.bin"), (7, "fakeboar.bin")])
    img[6 * blk : 6 * blk + len(rampatch)] = rampatch
    img[7 * blk : 7 * blk + len(nvm)] = nvm
    img[8 * blk : 8 * blk + len(board_cal)] = board_cal

    put_inode(2, 0o040755, blk, [3])
    put_inode(3, 0o040755, blk, [4])
    put_inode(4, 0o040755, blk, [5])
    put_inode(5, 0o100644, len(rampatch), [6])
    put_inode(6, 0o100644, len(nvm), [7])
    put_inode(7, 0o100644, len(board_cal), [8, 9])

    return bytes(img), bytes(rampatch), bytes(nvm), board_cal


class ExtractStockInputsTests(unittest.TestCase):
    def test_detect_spi_bootid_and_fastboot_slice(self):
        spi = make_synthetic_spi(bootid=2, fb_len=4096)
        self.assertEqual(ext.detect_spi_bootid(spi), 2)
        fb = ext.extract_fastboot_from_spi(spi)
        self.assertEqual(len(fb), 4096)
        self.assertTrue(fb.startswith(ext.ADVCA_MAGIC))

    def test_bootid_2_prefers_reserved2_and_extracts_ext4_firmware_without_debugfs(self):
        ext4_img, rp, nv, bd = make_synthetic_ext4_with_firmware()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dump = root / "dump"
            dump.mkdir()
            (dump / "spi_flash_4MiB.img").write_bytes(make_synthetic_spi(bootid=2))
            (dump / "kernel.img").write_bytes(make_synthetic_kernel_part(b"OLD_SLOT1_BL31"))
            (dump / "reserved2.img").write_bytes(make_synthetic_kernel_part(b"ACTIVE_SLOT2_BL31"))
            (dump / "reserved3.img").write_bytes(ext4_img)

            out = root / "extracted"
            report = ext.extract_from_directory(dump, out)
            self.assertEqual(report["bootid_detected"], 2)
            self.assertEqual(report["artifacts"]["bl31.bin"]["source"], "reserved2.img")
            self.assertEqual((out / "bl31.bin").read_bytes(), b"ACTIVE_SLOT2_BL31")
            self.assertEqual((out / "firmware/qca/rampatch_usb_00000302.bin").read_bytes(), rp)
            self.assertEqual((out / "firmware/qca/nvm_usb_00000302.bin").read_bytes(), nv)
            self.assertEqual((out / "firmware/ath10k/QCA6174/hw3.0/board.bin").read_bytes(), bd)
            self.assertEqual(report["artifacts"]["qca6174_wifi_board_cal"]["bytes"], 8124)

    def test_bootid_1_prefers_kernel_img(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dump = root / "dump"
            dump.mkdir()
            (dump / "spi_flash_4MiB.img").write_bytes(make_synthetic_spi(bootid=1))
            (dump / "kernel.img").write_bytes(make_synthetic_kernel_part(b"ACTIVE_SLOT1_BL31"))
            (dump / "reserved2.img").write_bytes(make_synthetic_kernel_part(b"OLD_SLOT2_BL31"))

            out = root / "extracted"
            report = ext.extract_from_directory(dump, out)
            self.assertEqual(report["bootid_detected"], 1)
            self.assertEqual(report["artifacts"]["bl31.bin"]["source"], "kernel.img")
            self.assertEqual((out / "bl31.bin").read_bytes(), b"ACTIVE_SLOT1_BL31")

    def test_verify_qca_rome_fw_headers(self):
        rampatch = bytearray(64)
        rampatch[0] = 0x01
        struct.pack_into("<HH", rampatch, 18, 0x0302, 0x013B)
        nvm = bytearray(16)
        nvm[0] = 0x02
        info = ext.verify_qca_rome_fw(bytes(rampatch), bytes(nvm))
        self.assertEqual(info["rom_version"], "0x00000302")
        self.assertEqual(info["patch_version"], "0x013b")


if __name__ == "__main__":
    unittest.main()
