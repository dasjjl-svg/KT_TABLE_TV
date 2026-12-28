#!/usr/bin/env python3
"""Offline integrity and ext4 metadata tests for boot optimization packaging.

Only fresh temporary files are modified. The ext4 tests use unmounted 16 MiB
regular images and e2fsprogs; no root privileges, device access, or real APEX
signing claims are involved. Sparse system fixtures retain the production patch
offset so outside-range checks exercise the real streaming comparison.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location(
    "boot_optimization_candidate_under_test", Path(__file__).with_name("build_liveusb_candidate.py"))
candidate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(candidate)

PATCH_OFFSET = 693256272
PATCH_BYTES = 1185
CACHE_FILE = "data/apex/decompressed/com.android.example@123.decompressed.apex"
DUMMY_APEX = b"synthetic-test-apex-not-a-signed-package\x00\xff" * 17


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


class TemporaryFiles(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="boot optimization tests ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def cache_fixture(self):
        cache = self.root / "cache"
        source = cache / CACHE_FILE
        source.parent.mkdir(parents=True)
        source.write_bytes(DUMMY_APEX)
        # Host metadata deliberately differs: Android metadata must be assigned
        # inside the ext4 image, not inferred from the developer's host owner.
        source.chmod(0o600)
        manifest = {
            "schema": 1, "status": "verified_cache_prepared",
            "source_image_sha256": candidate.SYSTEM_SHA,
            "file_count": 1, "total_bytes": len(DUMMY_APEX),
            "files": {CACHE_FILE: {
                "bytes": len(DUMMY_APEX), "sha256": digest(DUMMY_APEX),
                "uid": 0, "gid": 0, "mode": "0644",
                "selinux": "u:object_r:staging_data_file:s0",
                # This fixture does not exercise AVB verification; that belongs
                # to prepare_apex_cache.py and its separately tested boundary.
                "avb_signature_and_hashtree_verified": True,
            }},
            "directories": {
                relative: {"uid": 0, "gid": 1000, "mode": "0755",
                           "selinux": "u:object_r:apex_data_file:s0"}
                for relative in ("data/apex", "data/apex/decompressed")
            },
        }
        write_json(cache / "manifest.json", manifest)
        (cache / "erofs-extraction.log").write_text("synthetic extraction log\n")
        return cache, source, manifest

    def system_fixture(self):
        original, image = self.root / "system-original.img", self.root / "system-patched.img"
        old, new = b"a" * PATCH_BYTES, b"b" * PATCH_BYTES
        size = PATCH_OFFSET + PATCH_BYTES + 128
        for path, body in ((original, old), (image, new)):
            with path.open("xb") as output:
                output.truncate(size)
                output.seek(PATCH_OFFSET)
                output.write(body)
        receipt = {
            "schema": 1, "original_sha256": candidate.SYSTEM_SHA,
            "image": {"path": image.name, "bytes": size, "sha256": candidate.sha(image)},
            "patch": {"offset": PATCH_OFFSET, "bytes": PATCH_BYTES,
                      "old_sha256": digest(old), "new_sha256": digest(new)},
        }
        receipt_path = self.root / "system-patch.json"
        write_json(receipt_path, receipt)
        return original, image, receipt_path, receipt


class SystemVariantTests(TemporaryFiles):
    def test_no_variant_returns_original_without_reading(self):
        original = self.root / "not-read.img"
        self.assertEqual(candidate.validate_system_variant(original, None, None), (original, None))

    def test_requires_image_and_receipt_together(self):
        original = self.root / "not-read.img"
        for image, receipt in ((self.root / "candidate.img", None), (None, self.root / "receipt.json")):
            with self.subTest(image=image, receipt=receipt), self.assertRaises(ValueError):
                candidate.validate_system_variant(original, image, receipt)

    def test_accepts_only_the_authorized_extent(self):
        original, image, path, receipt = self.system_fixture()
        self.assertEqual(candidate.validate_system_variant(original, image, path), (image, receipt))

    def test_rejects_wrong_source_and_patch_range(self):
        original, image, path, receipt = self.system_fixture()
        for field, value in (("source", "0" * 64), ("offset", PATCH_OFFSET + 1), ("bytes", PATCH_BYTES - 1)):
            bad = copy.deepcopy(receipt)
            if field == "source":
                bad["original_sha256"] = value
            else:
                bad["patch"][field] = value
            write_json(path, bad)
            with self.subTest(field=field), self.assertRaises(ValueError):
                candidate.validate_system_variant(original, image, path)

    def test_rejects_changes_immediately_before_and_after_patch(self):
        original, image, path, receipt = self.system_fixture()
        for offset in (PATCH_OFFSET - 1, PATCH_OFFSET + PATCH_BYTES):
            with image.open("r+b") as output:
                output.seek(offset)
                output.write(b"x")
            receipt["image"]["sha256"] = candidate.sha(image)
            write_json(path, receipt)
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "outside"):
                candidate.validate_system_variant(original, image, path)
            with image.open("r+b") as output:
                output.seek(offset)
                output.write(b"\0")

    def test_rejects_corrupt_image_even_inside_authorized_extent(self):
        original, image, path, _ = self.system_fixture()
        with image.open("r+b") as output:
            output.seek(PATCH_OFFSET)
            output.write(b"x")
        with self.assertRaisesRegex(ValueError, "receipt hash mismatch"):
            candidate.validate_system_variant(original, image, path)

    def test_rejects_incorrect_old_and_new_extent_digests(self):
        original, image, path, receipt = self.system_fixture()
        for field in ("old_sha256", "new_sha256"):
            bad = copy.deepcopy(receipt)
            bad["patch"][field] = "0" * 64
            write_json(path, bad)
            with self.subTest(field=field), self.assertRaises(ValueError):
                candidate.validate_system_variant(original, image, path)

    def test_rejects_symlink_and_size_mismatch(self):
        original, image, path, _ = self.system_fixture()
        link = self.root / "linked.img"
        link.symlink_to(image)
        with self.assertRaisesRegex(ValueError, "regular file"):
            candidate.validate_system_variant(original, link, path)
        with image.open("ab") as output:
            output.write(b"extra")
        with self.assertRaisesRegex(ValueError, "size changed"):
            candidate.validate_system_variant(original, image, path)

    def test_rejects_patch_extent_that_never_occurs_in_image(self):
        original, image = self.root / "tiny-original.img", self.root / "tiny-patched.img"
        original.write_bytes(b"tiny")
        image.write_bytes(b"tiny")
        path = self.root / "receipt.json"
        write_json(path, {"schema": 1, "original_sha256": candidate.SYSTEM_SHA,
                         "image": {"bytes": 4, "sha256": digest(b"tiny")},
                         "patch": {"offset": PATCH_OFFSET, "bytes": PATCH_BYTES,
                                   "old_sha256": "0" * 64, "new_sha256": "1" * 64}})
        with self.assertRaises(ValueError):
            candidate.validate_system_variant(original, image, path)


class SystemVariantSchema2Tests(TemporaryFiles):
    FSTAB_OFFSET = 693227600
    FSTAB_BYTES = 1041

    @staticmethod
    def fstab(loop):
        devices = [f"/dev/block/loop{i}" for i in (12, 13, 14)] if loop else [
            f"/dev/block/sda{i}" for i in (2, 3, 4)]
        rows = [f"{devices[0]} /system erofs ro wait,first_stage_mount",
                f"{devices[1]} /metadata ext4 noatime,nosuid,nodev wait,check,formattable",
                f"{devices[2]} /data ext4 noatime,nosuid,nodev,errors=panic wait,check,formattable"]
        raw = ("\n".join(rows) + "\n").encode()
        return raw + b"#" + b" " * (1041 - len(raw) - 2) + b"\n"

    def setUp(self):
        super().setUp()
        self.original, self.image, self.path, self.receipt = self.system_fixture()
        self.old_fstab, self.new_fstab = self.fstab(False), self.fstab(True)
        for path, data in ((self.original, self.old_fstab), (self.image, self.new_fstab)):
            with path.open("r+b") as stream:
                stream.seek(self.FSTAB_OFFSET)
                stream.write(data)
        self.receipt.update(schema=2, storage_mode="verified_mbr_loop12_13_14")
        self.receipt["patches"] = [self.receipt["patch"],
            {"path": "system/vendor/etc/fstab.bigfish_liveusb", "offset": self.FSTAB_OFFSET,
             "bytes": self.FSTAB_BYTES, "old_sha256": digest(self.old_fstab), "new_sha256": digest(self.new_fstab)}]
        self.refresh_receipt()

    def refresh_receipt(self):
        self.receipt["image"]["sha256"] = candidate.sha(self.image)
        write_json(self.path, self.receipt)

    def validate(self):
        return candidate.validate_system_variant(self.original, self.image, self.path)

    def test_accepts_rc_and_fstab_ranges_in_either_receipt_order(self):
        self.assertEqual(self.validate(), (self.image, self.receipt))
        self.receipt["patches"].reverse()
        write_json(self.path, self.receipt)
        self.assertEqual(self.validate(), (self.image, self.receipt))

    def test_missing_fstab_range_is_rejected(self):
        self.receipt["patches"] = self.receipt["patches"][:1]
        write_json(self.path, self.receipt)
        with self.assertRaisesRegex(ValueError, "range"):
            self.validate()

    def test_duplicate_or_extra_range_is_rejected(self):
        patches = copy.deepcopy(self.receipt["patches"])
        for extra in (patches[1], {**patches[1], "offset": self.FSTAB_OFFSET + self.FSTAB_BYTES}):
            self.receipt["patches"] = patches + [extra]
            write_json(self.path, self.receipt)
            with self.subTest(extra=extra["offset"]), self.assertRaisesRegex(ValueError, "range"):
                self.validate()

    def test_changes_outside_either_extent_rejected_even_with_updated_image_hash(self):
        for offset in (self.FSTAB_OFFSET - 1, self.FSTAB_OFFSET + self.FSTAB_BYTES,
                       PATCH_OFFSET - 1, PATCH_OFFSET + PATCH_BYTES):
            with self.image.open("r+b") as stream:
                stream.seek(offset)
                stream.write(b"x")
            self.refresh_receipt()
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "outside"):
                self.validate()
            with self.image.open("r+b") as stream:
                stream.seek(offset)
                stream.write(b"\0")

    def test_declared_but_unmodified_fstab_is_rejected(self):
        with self.image.open("r+b") as stream:
            stream.seek(self.FSTAB_OFFSET)
            stream.write(self.old_fstab)
        self.receipt["patches"][1]["new_sha256"] = digest(self.old_fstab)
        self.refresh_receipt()
        with self.assertRaises(ValueError):
            self.validate()

    def test_fstab_mount_options_cannot_change_with_valid_hashes(self):
        changed = self.new_fstab.replace(b"errors=panic", b"errors=other")
        self.assertEqual(len(changed), self.FSTAB_BYTES)
        with self.image.open("r+b") as stream:
            stream.seek(self.FSTAB_OFFSET)
            stream.write(changed)
        self.receipt["patches"][1]["new_sha256"] = digest(changed)
        self.refresh_receipt()
        with self.assertRaises(ValueError):
            self.validate()

    def test_fstab_extent_old_and_new_digests_are_checked(self):
        for field in ("old_sha256", "new_sha256"):
            saved = self.receipt["patches"][1][field]
            self.receipt["patches"][1][field] = "0" * 64
            write_json(self.path, self.receipt)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate()
            self.receipt["patches"][1][field] = saved


class ApexCacheTests(TemporaryFiles):
    def test_optional_cache_does_not_create_destination(self):
        data_root = self.root / "data"
        self.assertEqual(candidate.prepare_apex_tree(None, data_root), (None, {}))
        self.assertFalse(data_root.exists())

    def test_copies_only_verified_bytes_with_host_staging_modes(self):
        cache, source, manifest = self.cache_fixture()
        data_root = self.root / "data"
        got, payloads = candidate.prepare_apex_tree(cache, data_root)
        self.assertEqual(got, manifest)
        self.assertEqual(payloads, {"/" + CACHE_FILE[len("data/"):]: source})
        staged = data_root / CACHE_FILE[len("data/"):]
        self.assertEqual(staged.read_bytes(), DUMMY_APEX)
        self.assertEqual(stat.S_IMODE(staged.stat().st_mode), 0o644)
        for relative in ("apex", "apex/decompressed"):
            self.assertEqual(stat.S_IMODE((data_root / relative).stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(source.stat().st_mode), 0o600)
        self.assertFalse((data_root / "erofs-extraction.log").exists())

    def test_rejects_corrupt_bytes_and_wrong_length(self):
        cache, source, _ = self.cache_fixture()
        for raw in (b"x" + DUMMY_APEX[1:], DUMMY_APEX[:-1]):
            source.write_bytes(raw)
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                candidate.prepare_apex_tree(cache, self.root / "data")

    def test_rejects_foreign_source_and_unknown_schema(self):
        cache, _, manifest = self.cache_fixture()
        for key, value in (("source_image_sha256", "f" * 64), ("schema", 2)):
            bad = copy.deepcopy(manifest)
            bad[key] = value
            write_json(cache / "manifest.json", bad)
            with self.subTest(key=key), self.assertRaises(ValueError):
                candidate.prepare_apex_tree(cache, self.root / "data")

    def test_rejects_empty_or_missing_payload(self):
        cache, source, manifest = self.cache_fixture()
        source.unlink()
        with self.assertRaises(ValueError):
            candidate.prepare_apex_tree(cache, self.root / "data")
        manifest["files"] = {}
        write_json(cache / "manifest.json", manifest)
        with self.assertRaises(ValueError):
            candidate.prepare_apex_tree(cache, self.root / "data")

    def test_rejects_traversal_absolute_paths_and_command_characters(self):
        cache, _, manifest = self.cache_fixture()
        record = manifest["files"][CACHE_FILE]
        unsafe = ("../outside.decompressed.apex", "/tmp/outside.decompressed.apex",
                  "data/apex/decompressed/../outside.decompressed.apex",
                  "data/apex/decompressed/a;quit.decompressed.apex",
                  "data/apex/decompressed/a\nquit.decompressed.apex",
                  "data/apex/decompressed/a\\b.decompressed.apex")
        for relative in unsafe:
            bad = copy.deepcopy(manifest)
            bad["files"] = {relative: record}
            write_json(cache / "manifest.json", bad)
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                candidate.prepare_apex_tree(cache, self.root / "data")

    def test_rejects_unlisted_files_even_when_manifest_entries_match(self):
        cache, _, _ = self.cache_fixture()
        for relative in ("data/apex/decompressed/extra@1.decompressed.apex", "data/unlisted.txt"):
            extra = cache / relative
            extra.parent.mkdir(parents=True, exist_ok=True)
            extra.write_bytes(b"not-in-manifest")
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                candidate.prepare_apex_tree(cache, self.root / "data")
            extra.unlink()

    def test_rejects_symlink_payload_and_symlink_directory(self):
        cache, source, _ = self.cache_fixture()
        outside = self.root / "outside.apex"
        outside.write_bytes(DUMMY_APEX)
        source.unlink()
        source.symlink_to(outside)
        with self.assertRaises(ValueError):
            candidate.prepare_apex_tree(cache, self.root / "data")
        source.unlink()
        decompressed = source.parent
        outside_directory = self.root / "outside-directory"
        decompressed.rename(outside_directory)
        (outside_directory / source.name).write_bytes(DUMMY_APEX)
        decompressed.symlink_to(outside_directory, target_is_directory=True)
        with self.assertRaises(ValueError):
            candidate.prepare_apex_tree(cache, self.root / "data")


class ApexExt4MetadataTests(TemporaryFiles):
    def setUp(self):
        super().setUp()
        try:
            self.debugfs = candidate.tool("debugfs")
            self.fsck = candidate.tool("e2fsck")
            candidate.tool("mke2fs")
        except ValueError as error:
            self.skipTest(str(error))

    def debug(self, image, command):
        result = subprocess.run([self.debugfs, "-R", command, str(image)], cwd=self.root,
                                capture_output=True, text=True, check=True)
        return result.stdout + result.stderr

    def make_fixture(self):
        cache, source, _ = self.cache_fixture()
        data_root = self.root / "staged-data"
        _, files = candidate.prepare_apex_tree(cache, data_root)
        image = self.root / "tiny userdata.ext4.img"
        candidate.make_ext4(image, 16, "test-userdata", data_root)
        self.assertTrue(image.is_file() and not image.is_symlink())
        self.assertEqual(image.stat().st_size, 16 * 1024 * 1024)
        return image, files, source

    def test_actual_ext4_ownership_modes_nul_selinux_and_payload_readback(self):
        image, files, _ = self.make_fixture()
        report = candidate.label_apex_tree(image, files, self.root)
        self.assertTrue(report["ownership_modes_contexts_verified"])
        self.assertTrue(report["signed_apex_bytes_readback_verified"])
        self.assertEqual(report["files"], 1)
        cases = [("/apex", 0, 1000, 0o755, "directory", b"u:object_r:apex_data_file:s0\0"),
                 ("/apex/decompressed", 0, 1000, 0o755, "directory", b"u:object_r:apex_data_file:s0\0"),
                 (next(iter(files)), 0, 0, 0o644, "regular", b"u:object_r:staging_data_file:s0\0")]
        for index, (name, uid, gid, mode, kind, expected) in enumerate(cases):
            with self.subTest(name=name):
                info = self.debug(image, f"stat {name}")
                self.assertRegex(info, rf"User:\s+{uid}\s+Group:\s+{gid}(?:\s|$)")
                self.assertRegex(info, rf"Mode:\s+0{mode:o}(?:\s|$)")
                self.assertRegex(info, rf"Type:\s+{re.escape(kind)}\b")
                output = self.root / f"independent-xattr-{index}"
                self.debug(image, f"ea_get -f {output.name} {name} security.selinux")
                self.assertEqual(output.read_bytes(), expected)
                self.assertEqual(output.read_bytes().count(b"\0"), 1)
        extracted = self.root / "independent-payload.apex"
        self.debug(image, f"dump {next(iter(files))} {extracted.name}")
        self.assertEqual(extracted.read_bytes(), DUMMY_APEX)
        checked = subprocess.run([self.fsck, "-fn", str(image)], capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_ext4_readback_rejects_source_bytes_that_differ_from_image(self):
        image, files, source = self.make_fixture()
        source.write_bytes(b"x" + DUMMY_APEX[1:])
        with self.assertRaisesRegex(ValueError, "APEX readback differs"):
            candidate.label_apex_tree(image, files, self.root)

    def test_no_files_requires_no_image_access(self):
        self.assertIsNone(candidate.label_apex_tree(self.root / "not-opened.img", {}, self.root))

    def test_normalizer_removes_simulated_host_owners_preserving_execution_modes(self):
        # All image/payload work stays on the SSD; the existing base fixture's
        # empty temporary directory is unused for this test.
        with tempfile.TemporaryDirectory(prefix="owner-normalizer-test-", dir=candidate.BRINGUP if candidate.BRINGUP.is_dir() else None) as temporary:
            self.root = Path(temporary).resolve()
            data_root = self.root / "data"
            payload = data_root / "local/tmp"
            payload.mkdir(parents=True)
            # Set the fixture modes explicitly, independently of the host umask.
            payload.parent.chmod(0o755)
            payload.chmod(0o755)
            (payload / "helper").write_bytes(b"#!/system/bin/sh\nexit 0\n")
            (payload / "helper").chmod(0o750)
            (payload / "module.so").write_bytes(b"synthetic library bytes")
            (payload / "module.so").chmod(0o644)
            image = self.root / "userdata.ext4.img"
            candidate.make_ext4(image, 16, "owner-test", data_root)
            expected_modes = {"/local": 0o755, "/local/tmp": 0o755,
                              "/local/tmp/helper": 0o750, "/local/tmp/module.so": 0o644}
            commands = self.root / "simulate-host-owners.txt"
            commands.write_text("".join(f"set_inode_field {name} uid 501\nset_inode_field {name} gid 20\n"
                                        for name in expected_modes))
            subprocess.run([self.debugfs, "-w", "-f", str(commands), str(image)],
                           check=True, capture_output=True)
            for name in expected_modes:
                self.assertRegex(self.debug(image, "stat " + name), r"User:\s+501\s+Group:\s+20(?:\s|$)")
            report = candidate.normalize_tree_owners(image, data_root, self.root)
            self.assertEqual(report["paths"], 4)
            self.assertTrue(report["root_owners_verified_before_apex_specific_metadata"])
            for name, mode in expected_modes.items():
                info = self.debug(image, "stat " + name)
                self.assertRegex(info, r"User:\s+0\s+Group:\s+0(?:\s|$)")
                self.assertRegex(info, rf"Mode:\s+0{mode:o}(?:\s|$)")
            for name in ("helper", "module.so"):
                self.debug(image, f"dump /local/tmp/{name} {name}.readback")
                self.assertEqual((self.root / f"{name}.readback").read_bytes(), (payload / name).read_bytes())
            checked = subprocess.run([self.fsck, "-fn", str(image)], capture_output=True, text=True)
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
