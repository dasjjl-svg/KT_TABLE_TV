#!/usr/bin/env python3
"""Small corrupt-header fixtures; no physical drives, mounts or serial ports."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location("storage_verifier_under_test", Path(__file__).with_name("verify_candidate_storage.py"))
V = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(V)

# Saved deterministic MBR tail from the independent existing USB-image builder.
MBR = bytes(440) + bytes.fromhex(
    "165a10c10000802021000c712110000800000000040000712210836d37760008040000"
    "001900006d38768396187e00081d00000002000096197e83ab688300081f000000400055aa")


def erofs():
    sb = bytearray(1024)
    struct.pack_into("<III", sb, 0, 0xe0f5e1e2, 0, 7)
    sb[12] = 12
    struct.pack_into("<I", sb, 36, 176052)
    struct.pack_into("<I", sb, 80, 1)
    return sb


def ext4(partition):
    sb = bytearray(1024)
    block_shift = 0 if partition == 3 else 2
    size = V.PARTITIONS[partition - 1][3] * 512
    struct.pack_into("<I", sb, 4, size >> (10 + block_shift))
    struct.pack_into("<I", sb, 24, block_shift)
    struct.pack_into("<HH", sb, 56, 0xef53, 1)
    struct.pack_into("<III", sb, 92, 0x103c, 0x2c2, 0x46b)
    sb[120:136] = V.LABELS[partition].encode().ljust(16, b"\0")
    struct.pack_into("<I", sb, 0xe0, 8)
    return sb


class HeaderTests(unittest.TestCase):
    def test_exact_mbr_matches_existing_builder_snapshot(self):
        self.assertEqual(len(MBR), 512)
        self.assertEqual(V.expected_mbr(), MBR)
        self.assertEqual(V.verify_mbr(MBR, 3188719616)["disk_id"], "c1105a16")

    def test_mbr_rejects_old_id_bootcode_flags_types_chs_and_geometry(self):
        for offset in (0, 440, 444, 446, 447, 450, 454, 458, 462, 478, 494, 510):
            damaged = bytearray(MBR)
            damaged[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                V.verify_mbr(damaged, V.IMAGE_BYTES)

    def test_mbr_rejects_truncated_header_and_image_trailing_bytes(self):
        for data, size in ((MBR[:-1], V.IMAGE_BYTES), (MBR, V.IMAGE_BYTES - 1), (MBR, V.IMAGE_BYTES + 512)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                V.verify_mbr(data, size)

    def test_erofs_size_and_preserved_flags(self):
        report = V.verify_erofs(erofs(), 800 << 20, 721108992)
        self.assertEqual(report["used_bytes"], 721108992)
        self.assertEqual(report["block_size"], 4096)

    def test_erofs_rejects_wrong_magic_shift_size_features_and_external_device(self):
        for offset, fmt, value in ((0, "<I", 0), (12, "<B", 15), (36, "<I", 999999),
                                   (8, "<I", 0), (80, "<I", 0x80000000), (86, "<H", 1)):
            bad = erofs()
            struct.pack_into(fmt, bad, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                V.verify_erofs(bad, 800 << 20, 721108992)
        with self.assertRaises(ValueError):
            V.verify_erofs(erofs(), 800 << 20, 721108991)
        with self.assertRaises(ValueError):
            V.verify_erofs(erofs()[:-1], 800 << 20, 721108992)

    def test_ext4_exact_labels_and_counts_for_both_slices(self):
        for partition in (3, 4):
            result = V.verify_ext4(ext4(partition), V.PARTITIONS[partition - 1][3] * 512, V.LABELS[partition])
            self.assertEqual(result["blocks"] * result["block_size"], result["partition_bytes"])

    def test_ext4_rejects_wrong_magic_count_high_word_shift_and_label_suffix(self):
        mutations = [(56, "<H", 0), (4, "<I", 1), (0x150, "<I", 1), (24, "<I", 7),
                     (120, "<B", ord('X')), (135, "<B", ord('X'))]
        for offset, fmt, value in mutations:
            bad = ext4(3)
            struct.pack_into(fmt, bad, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                V.verify_ext4(bad, 64 << 20, V.LABELS[3])

    def test_ext4_rejects_dirty_recovery_unknown_features_external_journal_and_orphans(self):
        mutations = [(58, "<H", 0), (58, "<H", 3), (96, "<I", 0x2c6),
                     (96, "<I", 0x22c2), (96, "<I", 0x800002c2), (92, "<I", 0),
                     (100, "<I", 0x8000046b), (0xe4, "<I", 1), (0xd0, "<B", 1),
                     (0xe0, "<I", 0), (0xe8, "<I", 99)]
        for offset, fmt, value in mutations:
            bad = ext4(3)
            struct.pack_into(fmt, bad, offset, value)
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                V.verify_ext4(bad, 64 << 20, V.LABELS[3])


class ContractAndImageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="candidate-storage-tests-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "liveusb_preinit.c"
        self.source.write_bytes(V.PREINIT_SOURCE.read_bytes())
        self.image = self.root / "candidate.img"
        self.manifest = {
            "schema": 1,
            "storage_contract": {"mode": "strict_mbr", "disk_id": "c1105a16", "partitions": [list(p) for p in V.PARTITIONS]},
            "image": {"path": self.image.name, "bytes": V.IMAGE_BYTES, "sha256": "a" * 64},
            "preinit_sha256": "b" * 64, "system_sha256": "c" * 64,
            "system_patch": {"image": {"bytes": 721108992, "sha256": "c" * 64}},
            "compiled_build_report": {"display_mode": "android_init", "liveusb_preinit": {"sha256": "b" * 64},
                                      "source_inputs": {V.PREINIT_RELATIVE: hashlib.sha256(self.source.read_bytes()).hexdigest()}},
            "ext4_slices": {"metadata.ext4.img": {"bytes": 64 << 20}, "userdata.ext4.img": {"bytes": 2048 << 20}},
        }

    def make_sparse_image(self):
        # 3 GiB logical geometry, only a few KiB of physical header fixture data.
        with self.image.open("xb") as stream:
            stream.truncate(V.IMAGE_BYTES)
            stream.write(MBR)
            for partition, sb in ((2, erofs()), (3, ext4(3)), (4, ext4(4))):
                stream.seek(V.PARTITIONS[partition - 1][2] * 512 + 1024)
                stream.write(sb)

    def test_preinit_source_constants_and_compiler_receipt_match(self):
        report = V.verify_preinit_contract(self.source, self.manifest["compiled_build_report"])
        self.assertTrue(report["disk_id_labels_geometry_match"])

    def test_changed_preinit_receipt_or_display_mode_rejected(self):
        compiled = self.manifest["compiled_build_report"]
        for mutation in ("hash", "mode"):
            bad = copy.deepcopy(compiled)
            if mutation == "hash": bad["source_inputs"][V.PREINIT_RELATIVE] = "0" * 64
            else: bad["display_mode"] = "legacy"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                V.verify_preinit_contract(self.source, bad)

    def test_preinit_contract_drift_rejected_even_with_updated_receipt(self):
        original = self.source.read_text()
        for old, new in (("0xC1105A16U", "0xC1105232U"), ("CT1105_META_V6", "metadata"),
                         ("CT1105_DATA_V6", "userdata"), ("2048, 264192", "4096, 264192"),
                         ("262144, 1638400", "262144, 1638401"), ("800ULL << 20", "799ULL << 20")):
            self.assertIn(old, original)
            raw = original.replace(old, new).encode()
            self.source.write_bytes(raw)
            compiled = copy.deepcopy(self.manifest["compiled_build_report"])
            compiled["source_inputs"][V.PREINIT_RELATIVE] = hashlib.sha256(raw).hexdigest()
            with self.subTest(old=old), self.assertRaises(ValueError):
                V.verify_preinit_contract(self.source, compiled)

    def test_readonly_sparse_image_verification_and_cli_report(self):
        self.make_sparse_image()
        before = self.image.stat()
        result = V.verify(self.image, self.manifest, self.source)
        self.assertEqual(result["status"], "storage_headers_verified")
        self.assertEqual(result["image_bytes_read"], 3584)
        self.assertFalse(result["device_accessed"])
        self.assertFalse(result["image_modified"])
        path = self.root / "CANDIDATE_MANIFEST.json"
        path.write_text(json.dumps(self.manifest))
        output = io.StringIO()
        with mock.patch.object(V.sys, "argv", ["verify", str(self.image), "--preinit-source", str(self.source)]), contextlib.redirect_stdout(output):
            self.assertEqual(V.main(), 0)
        self.assertEqual(json.loads(output.getvalue())["status"], "storage_headers_verified")
        after = self.image.stat()
        self.assertEqual((before.st_size, before.st_mtime_ns, before.st_ctime_ns), (after.st_size, after.st_mtime_ns, after.st_ctime_ns))

    def test_manifest_mismatch_rejected_before_opening_image(self):
        for name, mutate in (
            ("mode", lambda d: d["storage_contract"].update(mode="legacy")),
            ("disk", lambda d: d["storage_contract"].update(disk_id="c1105232")),
            ("partition", lambda d: d["storage_contract"]["partitions"][1].__setitem__(2, 264193)),
            ("size", lambda d: d["image"].update(bytes=123)),
            ("preinit", lambda d: d.update(preinit_sha256="d" * 64)),
            ("system", lambda d: d.update(system_sha256="d" * 64)),
        ):
            bad = copy.deepcopy(self.manifest)
            mutate(bad)
            with self.subTest(name=name), self.assertRaises(ValueError):
                V.verify(self.image, bad, self.source)

    def test_actual_image_header_corruption_is_rejected(self):
        self.make_sparse_image()
        with self.image.open("r+b") as stream:
            stream.seek(V.PARTITIONS[3][2] * 512 + 1024 + 120)
            stream.write(b"old-data")
        with self.assertRaisesRegex(ValueError, "generation label"):
            V.verify(self.image, self.manifest, self.source)

    def test_no_device_or_symlink_open(self):
        target = self.root / "regular"
        target.write_bytes(b"x")
        link = self.root / "symlink"
        link.symlink_to(target)
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        for path in (link, fifo, self.root):
            with self.subTest(path=path), self.assertRaises(ValueError):
                V.regular_file(path)

    def test_cli_failure_reports_error_and_nonzero_status(self):
        with mock.patch.object(V.sys, "argv", ["verify", str(self.image)]), contextlib.redirect_stderr(io.StringIO()) as output:
            self.assertEqual(V.main(), 2)
        self.assertIn("Storage verification failed:", output.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
