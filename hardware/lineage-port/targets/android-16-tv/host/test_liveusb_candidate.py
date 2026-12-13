#!/usr/bin/env python3
"""Offline contract tests for the Live-USB candidate packager.

Uses synthetic boot images and temporary directories only. No device, filesystem
image builder, service, network, or production output is touched.
"""
from __future__ import annotations

import contextlib
import gzip
import hashlib
import importlib.util
import io
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location(
    "liveusb_candidate_under_test", Path(__file__).with_name("build_liveusb_candidate.py"))
candidate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(candidate)

FSTAB = (b"/dev/block/loop12 /system erofs ro wait,first_stage_mount\n"
         b"/dev/block/loop13 /metadata ext4 noatime wait,formattable\n"
         b"/dev/block/loop14 /data ext4 noatime wait,formattable\n")
CONFIG = b'androidboot.hardware = "bigfish"\n'
PAGE = 16384


def elf64(payload=b"synthetic-init"):
    ident = b"\x7fELF\x02\x01\x01" + bytes(9)
    header = ident + struct.pack("<HHIQQQIHHHHHH", 2, 183, 1, 0x400078,
                                64, 0, 0, 64, 56, 1, 0, 0, 0)
    length = 64 + 56 + len(payload)
    segment = struct.pack("<IIQQQQQQ", 1, 5, 0, 0x400000, 0x400000,
                          length, length, 4096)
    return header + segment + payload


def entry(name, body=b"", mode=stat.S_IFREG | 0o755):
    fields = [1, mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0,
              len(name.encode()) + 1, 0]
    return name, fields, body


def entries():
    return [entry("init", elf64(b"old-init")),
            entry("init.real", elf64(b"android-init")),
            entry("system/etc/fstab.bigfish_liveusb", FSTAB, stat.S_IFREG | 0o644),
            entry("TRAILER!!!", b"", 0)]


def ramdisk(records=None, config=CONFIG, gzip_body=None):
    body = gzip.compress(candidate.write_cpio(records or entries()), mtime=0)
    if gzip_body is not None:
        body = gzip_body
    body += bytes(candidate.align(len(body)) - len(body))
    return (body + config + struct.pack("<II", len(config), sum(config) & 0xffffffff)
            + candidate.BOOTCONFIG_MAGIC)


def boot(records=None, rd=None):
    kernel = b"FIP-preserved-synthetic-kernel\0" * 31
    rd = ramdisk(records) if rd is None else rd
    header = bytearray(PAGE)
    header[:8] = b"ANDROID!"
    struct.pack_into("<10I", header, 8, len(kernel), 0x07000000,
                     len(rd), 0x09800000, 0, 0, 0x100, PAGE, 0, 0)
    header[48:64] = b"ct1105-fixture".ljust(16, b"\0")
    header[64:80] = b"fixture-cmdline".ljust(16, b"\0")
    value = header + kernel + bytes(candidate.align(len(kernel), PAGE) - len(kernel)) + rd
    value += bytes(candidate.align(len(value), PAGE) - len(value))
    digest = hashlib.sha1()
    for part in (kernel, rd, b""):
        digest.update(part)
        digest.update(struct.pack("<I", len(part)))
    value[576:608] = digest.digest() + bytes(12)
    return bytes(value)


class CpioTests(unittest.TestCase):
    def test_preserves_metadata_binary_content_and_alignment(self):
        records = entries()
        records.insert(1, entry("odd-file", b"\0\xff123"))
        records[1][1][2:6] = [123, 456, 1, 1790000000]
        packed = candidate.write_cpio(records)
        self.assertEqual(len(packed) % 4, 0)
        self.assertEqual(candidate.read_cpio(packed), records)

    def test_rejects_truncated_header_name_body_and_missing_trailer(self):
        raw = candidate.write_cpio(entries())
        for cutoff in (0, 6, 109, 111, 120, len(raw) - 20):
            with self.subTest(cutoff=cutoff), self.assertRaises(ValueError):
                candidate.read_cpio(raw[:cutoff])
        with self.assertRaises(ValueError):
            candidate.read_cpio(candidate.write_cpio(entries()[:-1]))

    def test_rejects_duplicate_names(self):
        records = entries()
        records.insert(1, records[0])
        with self.assertRaises(ValueError):
            candidate.read_cpio(candidate.write_cpio(records))

    def test_rejects_absolute_and_parent_paths(self):
        for name in ("/init", "../init", "safe/../../init", "safe//init", "safe/./init", "init/", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                candidate.read_cpio(candidate.write_cpio([entry(name), entry("TRAILER!!!", mode=0)]))

    def test_rejects_nul_in_name(self):
        with self.assertRaises(ValueError):
            candidate.read_cpio(candidate.write_cpio([entry("init\0shadow"), entry("TRAILER!!!", mode=0)]))

    def test_rejects_normalized_alias_collision(self):
        records = entries()
        records.insert(-1, entry("./init", b"shadow-init"))
        with self.assertRaises(ValueError):
            candidate.read_cpio(candidate.write_cpio(records))

    def test_rejects_nonempty_trailer(self):
        with self.assertRaises(ValueError):
            candidate.read_cpio(candidate.write_cpio([entry("TRAILER!!!", b"unexpected", 0)]))

    def test_rejects_nonzero_data_after_trailer(self):
        with self.assertRaises(ValueError):
            candidate.read_cpio(candidate.write_cpio(entries()) + b"x")


class RamdiskTests(unittest.TestCase):
    def test_roundtrip_with_zero_gzip_padding_and_bootconfig(self):
        self.assertEqual(candidate.split_ramdisk(ramdisk()), (entries(), CONFIG))

    def test_rejects_missing_bootconfig_trailer(self):
        with self.assertRaises(ValueError):
            candidate.split_ramdisk(ramdisk()[:-1])

    def test_rejects_invalid_length_and_checksum(self):
        for offset, value in ((-20, 0), (-20, 0xffffffff), (-16, 1)):
            raw = bytearray(ramdisk())
            struct.pack_into("<I", raw, len(raw) + offset, value)
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                candidate.split_ramdisk(bytes(raw))

    def test_rejects_extra_gzip_member(self):
        gz = gzip.compress(candidate.write_cpio(entries()), mtime=0)
        with self.assertRaises(ValueError):
            candidate.split_ramdisk(ramdisk(gzip_body=gz + gzip.compress(b"second")))

    def test_rejects_truncated_gzip(self):
        gz = gzip.compress(candidate.write_cpio(entries()), mtime=0)
        with self.assertRaises(ValueError):
            candidate.split_ramdisk(ramdisk(gzip_body=gz[:-9]))

    def test_rejects_bootconfig_magic_without_length_fields(self):
        with self.assertRaises((ValueError, struct.error)):
            candidate.split_ramdisk(candidate.BOOTCONFIG_MAGIC)


class BootTests(unittest.TestCase):
    def test_repack_preserves_kernel_header_config_and_other_entries(self):
        original, new_init = boot(), elf64(b"new-init\0" * 6000)
        result = candidate.repack_boot(original, new_init)
        ksz = struct.unpack_from("<I", original, 8)[0]
        offset = PAGE + candidate.align(ksz, PAGE)
        rsz = struct.unpack_from("<I", result, 16)[0]
        self.assertEqual(result[PAGE:offset], original[PAGE:offset])
        for begin, end in ((0, 16), (20, 576), (608, PAGE)):
            self.assertEqual(result[begin:end], original[begin:end])
        records, config = candidate.split_ramdisk(result[offset:offset + rsz])
        self.assertEqual(config, CONFIG)
        self.assertEqual(records[0][2], new_init)
        self.assertEqual(records[1:], entries()[1:])
        self.assertEqual(len(result) % PAGE, 0)
        self.assertFalse(any(result[offset + rsz:]))

    def test_boot_id_uses_exact_unpadded_sections_and_sizes(self):
        original = boot()
        result = candidate.repack_boot(original, elf64(b"replacement"))
        ksz, rsz = struct.unpack_from("<I", result, 8)[0], struct.unpack_from("<I", result, 16)[0]
        offset = PAGE + candidate.align(ksz, PAGE)
        digest = hashlib.sha1()
        for part in (result[PAGE:PAGE + ksz], result[offset:offset + rsz], b""):
            digest.update(part)
            digest.update(struct.pack("<I", len(part)))
        self.assertEqual(result[576:608], digest.digest() + bytes(12))
        self.assertNotEqual(result[576:608], original[576:608])

    def test_repack_is_deterministic(self):
        self.assertEqual(candidate.repack_boot(boot(), elf64()), candidate.repack_boot(boot(), elf64()))

    def test_rejects_bad_magic_layout_truncation_and_signature(self):
        original = boot()
        samples = [b"not-an-image", original[:-PAGE], original + b"signature"]
        for field, value in ((24, 1), (36, 4096), (40, 1)):
            altered = bytearray(original)
            struct.pack_into("<I", altered, field, value)
            samples.append(bytes(altered))
        for sample in samples:
            with self.subTest(length=len(sample)), self.assertRaises(ValueError):
                candidate.repack_boot(sample, elf64())

    def test_rejects_magic_only_boot_header(self):
        with self.assertRaises((ValueError, struct.error)):
            candidate.repack_boot(b"ANDROID!", elf64())

    def test_rejects_missing_init_chain(self):
        with self.assertRaises(ValueError):
            candidate.repack_boot(boot(entries()[1:]), elf64())

    def test_rejects_internal_emmc_fstab(self):
        records = entries()
        records[2] = entry(records[2][0], FSTAB.replace(b"loop12", b"mmcblk0p19"))
        with self.assertRaises(ValueError):
            candidate.repack_boot(boot(records), elf64())

    def test_rejects_wrong_architecture(self):
        for data in (b"not ELF", elf64().replace(b"\x7fELF\x02", b"\x7fELF\x01", 1)):
            with self.subTest(data=data[:5]), self.assertRaises(ValueError):
                candidate.repack_boot(boot(), data)
        wrong = bytearray(elf64())
        struct.pack_into("<H", wrong, 18, 40)
        with self.assertRaises(ValueError):
            candidate.repack_boot(boot(), bytes(wrong))

    def test_rejects_truncated_elf_with_plausible_prefix(self):
        with self.assertRaises(ValueError):
            candidate.repack_boot(boot(), elf64()[:20])

    def test_rejects_symlink_init_entry(self):
        records = entries()
        records[0] = entry("init", b"init.real", stat.S_IFLNK | 0o777)
        with self.assertRaises(ValueError):
            candidate.repack_boot(boot(records), elf64())

    def test_rejects_nonregular_fstab_entry(self):
        records = entries()
        records[2] = entry(records[2][0], FSTAB, stat.S_IFLNK | 0o777)
        with self.assertRaises(ValueError):
            candidate.repack_boot(boot(records), elf64())

    def test_rejects_missing_fstab_before_repack(self):
        with self.assertRaises(ValueError):
            candidate.repack_boot(boot([e for e in entries() if "fstab" not in e[0]]), elf64())

    def test_real_preserved_boot_repack_in_memory(self):
        path = candidate.BUNDLE / "p1-fat32-root/recovery.img"
        if not path.is_file():
            self.skipTest("Preserved local hardware boot image unavailable")
        original = path.read_bytes()
        self.assertEqual(hashlib.sha256(original).hexdigest(), candidate.BOOT_SHA)
        ksz = struct.unpack_from("<I", original, 8)[0]
        offset = PAGE + candidate.align(ksz, PAGE)
        result = candidate.repack_boot(original, elf64(b"offline-test-only"))
        self.assertEqual(result[PAGE:offset], original[PAGE:offset])
        rsz = struct.unpack_from("<I", result, 16)[0]
        rd = result[offset:offset + rsz]
        digest = hashlib.sha1()
        for part in (result[PAGE:PAGE + ksz], rd, b""):
            digest.update(part)
            digest.update(struct.pack("<I", len(part)))
        self.assertEqual(result[576:608], digest.digest() + bytes(12))


class PreinitElfTests(unittest.TestCase):
    def test_valid_static_aarch64(self):
        candidate.verify_preinit(elf64())

    def test_rejects_header_and_segment_errors(self):
        # ELF type, machine, version, entry, table offset, header size, record
        # size/count, PT_INTERP/PT_DYNAMIC, segment bounds, executable mapping.
        changes = [
            ("<H", 16, 3), ("<H", 18, 40), ("<I", 20, 0),
            ("<Q", 24, 0x900000), ("<Q", 32, 1 << 40),
            ("<H", 52, 1), ("<H", 54, 1), ("<H", 56, 0),
            ("<H", 56, 2), ("<I", 64, 3), ("<I", 64, 2),
            ("<I", 68, 4), ("<Q", 72, 1 << 40),
            ("<Q", 96, 1 << 40), ("<Q", 104, 1),
        ]
        for fmt, offset, value in changes:
            raw = bytearray(elf64())
            struct.pack_into(fmt, raw, offset, value)
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                candidate.verify_preinit(bytes(raw))

    def test_rejects_big_endian_and_invalid_ident_version(self):
        for offset in (5, 6):
            raw = bytearray(elf64())
            raw[offset] = 2
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                candidate.verify_preinit(bytes(raw))

    def test_rejects_segment_truncated_after_header(self):
        with self.assertRaises(ValueError):
            candidate.verify_preinit(elf64()[:120])


class DestinationTests(unittest.TestCase):
    def test_existing_directory_and_file_are_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for kind in ("directory", "file"):
                out = root / kind
                if kind == "directory":
                    out.mkdir()
                    sentinel = out / "sentinel"
                else:
                    sentinel = out
                sentinel.write_bytes(b"do-not-overwrite")
                with mock.patch.object(candidate, "sha", side_effect=AssertionError("must reject before input reads")):
                    with self.assertRaises(ValueError):
                        candidate.build(out, root / "compiled")
                self.assertEqual(sentinel.read_bytes(), b"do-not-overwrite")

    def test_build_rejects_dangling_output_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "link"
            out.symlink_to(root / "target")
            with self.assertRaises(ValueError):
                candidate.build(out, root / "compiled")
            self.assertFalse((root / "target").exists())

    def test_cli_rejects_dangling_output_symlink_before_input_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "link"
            out.symlink_to(root / "target")
            argv = ["build_liveusb_candidate.py", "--out", str(out), "--compiled", str(root)]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(candidate, "sha", side_effect=AssertionError("symlink was resolved before validation")), \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(ValueError):
                    candidate.main()
            self.assertFalse((root / "target").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
