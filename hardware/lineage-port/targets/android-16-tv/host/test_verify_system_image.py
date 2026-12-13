import copy
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock
import zlib

import dumpvars
import graph_memory
import offline_build
import smoke_compilers
import verify_platform_app as app
import verify_system_image as verify


def sparse_header(total_blocks, total_chunks, block_size=4, crc=0, **changes):
    values = dict(magic=verify.SPARSE_MAGIC, major=1, minor=0, header_size=28, chunk_header=12,
                  block_size=block_size, blocks=total_blocks, chunks=total_chunks, crc=crc)
    values.update(changes)
    return struct.pack("<IHHHHIIII", *values.values())


def sparse_chunk(kind, blocks, payload=b"", **changes):
    values = dict(kind=kind, reserved=0, blocks=blocks, size=12 + len(payload))
    values.update(changes)
    return struct.pack("<HHII", *values.values()) + payload


class SparseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()

    def expand(self, raw):
        source = self.directory / "system.img"
        target = self.directory / "system.raw.img"
        source.write_bytes(raw)
        return verify.expand_sparse(source, target), target

    def test_raw_fill_holes_crc_and_header_checksum(self):
        expected = b"ABCD" + b"1234" * 2 + bytes(12)
        crc = zlib.crc32(expected)
        raw = sparse_header(6, 4, crc=crc)
        raw += sparse_chunk(verify.CHUNK_RAW, 1, b"ABCD")
        raw += sparse_chunk(verify.CHUNK_FILL, 2, b"1234")
        raw += sparse_chunk(verify.CHUNK_SKIP, 3)
        raw += sparse_chunk(verify.CHUNK_CRC, 0, struct.pack("<I", crc))
        result, target = self.expand(raw)
        self.assertEqual(target.read_bytes(), expected)
        self.assertEqual(result["raw"]["sha256"], hashlib.sha256(expected).hexdigest())
        self.assertEqual(result["verified_crc_chunks"], 1)
        self.assertTrue(result["header_crc_present"])

    def test_extended_headers_and_minor_version(self):
        raw = sparse_header(1, 1, minor=5, header_size=32, chunk_header=16) + bytes(4)
        raw += struct.pack("<HHII", verify.CHUNK_RAW, 0, 1, 20) + bytes(4) + b"data"
        result, target = self.expand(raw)
        self.assertEqual(target.read_bytes(), b"data")
        self.assertEqual(result["minor"], 5)

    def test_sparse_header_rejects_oversized_or_invalid_geometry_before_output(self):
        for change in ({"major": 2}, {"header_size": 27}, {"chunk_header": 11}, {"block_size": 3},
                       {"blocks": verify.MAX_IMAGE_BYTES // 4 + 1}, {"chunks": 1000001}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.expand(sparse_header(1, 1, **change) + sparse_chunk(verify.CHUNK_RAW, 1, b"data"))
            self.assertFalse((self.directory / "system.raw.img").exists())

    def test_bad_crc_truncation_trailing_unknown_and_chunk_bounds_rejected(self):
        cases = [
            sparse_header(1, 1, crc=123) + sparse_chunk(verify.CHUNK_RAW, 1, b"data"),
            sparse_header(1, 2) + sparse_chunk(verify.CHUNK_RAW, 1, b"data") + sparse_chunk(verify.CHUNK_CRC, 0, bytes(4)),
            sparse_header(1, 1) + sparse_chunk(verify.CHUNK_RAW, 1, b"dat", size=16),
            sparse_header(1, 1) + sparse_chunk(verify.CHUNK_RAW, 1, b"data") + b"extra",
            sparse_header(1, 1) + sparse_chunk(0xFFFF, 1),
            sparse_header(1, 1) + sparse_chunk(verify.CHUNK_SKIP, 2),
            sparse_header(2, 1) + sparse_chunk(verify.CHUNK_SKIP, 1),
            sparse_header(1, 1) + sparse_chunk(verify.CHUNK_FILL, 1, b"too long"),
            sparse_header(1, 1) + sparse_chunk(verify.CHUNK_RAW, 1, b"data", reserved=1),
        ]
        for index, raw in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(ValueError): self.expand(raw)
            (self.directory / "system.raw.img").unlink(missing_ok=True)

    def test_preexisting_raw_output_is_preserved(self):
        target = self.directory / "system.raw.img"
        target.write_bytes(b"preserve")
        with self.assertRaises(FileExistsError):
            self.expand(sparse_header(1, 1) + sparse_chunk(verify.CHUNK_RAW, 1, b"data"))
        self.assertEqual(target.read_bytes(), b"preserve")


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.source = {"source_lock_sha256": dumpvars.LOCK_SHA256,
                       "selected_projects_sha256": "a" * 64, "lfs_verification_sha256": "b" * 64}
        self.inputs = {"device/kaon/ct1105_sb_android16/BoardConfig.mk": "c" * 64}
        self.layout, self.config_sha, self.compiler_sha = "d" * 64, "e" * 64, "f" * 64
        self.base = "/work/android16-platform/run-20261114T020000Z-abcdef"
        self.configuration = {
            "status": "dumpvars_passed", "configuration_evaluated_and_values_verified": True,
            "image": dumpvars.IMAGE, "source_verification": copy.deepcopy(self.source),
            "overlay_input_sha256": copy.deepcopy(self.inputs),
            "configuration_values": {"TARGET_ARCH": "arm", "PRODUCT_NAME": "lineage_ct1105_sb_tv",
                                     "PLATFORM_SDK_VERSION": "36", "TARGET_RELEASE": "",
                                     "PRODUCT_PACKAGES": "HomePanelTV HomeBrowserTV RemoteHangulIME Settings"},
            "release_configuration": {
                "arguments": "--product lineage_ct1105_sb_tv --release bp4a --variant userdebug --maps-file /out/soong/release-config/maps_list-lineage_ct1105_sb_tv.txt",
                "flags_header": "# TARGET_RELEASE=bp4a", "flags_sha256": "a" * 64,
            },
        }
        self.compiler = {"result": "passed", "image": dumpvars.IMAGE, "pins": copy.deepcopy(smoke_compilers.PINS),
                         "checks": {"compilers": "android16-clang21-ok"}}
        self.record = {
            "status": "compiled_unverified_candidate", "target": "systemimage", "exit_code": 0,
            "expected_system_image": "/out/" + verify.RELATIVE_IMAGE,
            "platform_compilation_started": True, "termination_verified": True,
            "container_absent": True, "overlay_unmounted": True, "image": dumpvars.IMAGE,
            "source_verification": copy.deepcopy(self.source), "overlay_input_sha256": copy.deepcopy(self.inputs),
            "source_layout_sha256": self.layout, "configuration_receipt_sha256": self.config_sha,
            "compiler_receipt_sha256": self.compiler_sha, "output_directory": self.base + "/out",
            "container": offline_build.container_name(self.base), "firmware_written": False, "flash_ready": False,
        }

    def check(self):
        return verify.validate_build(self.record, self.source, self.inputs, self.layout,
                                     self.configuration, self.compiler, self.config_sha, self.compiler_sha)

    def test_matching_stopped_systemimage_build_allowed(self):
        self.assertEqual(self.check(), self.base)

    def test_native_execution_identity_is_not_ignored(self):
        from test_native_graph import valid_profile
        import native_graph
        profile = valid_profile(); sha = native_graph.fingerprint(profile)
        self.record.update(native_graph_frontend=profile, native_graph_frontend_sha256=sha,
                           host_execution_sha256=native_graph.execution_fingerprint(None, sha))
        self.assertEqual(self.check(), self.base)
        self.record['host_execution_sha256'] = '0' * 64
        with self.assertRaises(ValueError): self.check()

    def test_failed_wrong_target_and_incomplete_cleanup_rejected(self):
        alterations = {"status": ["failed", "compiling", "compilation_failed"],
                       "target": ["HomePanelTV", "bootimage"], "exit_code": [1, False, "0"],
                       "expected_system_image": ["/out/system.img", "/dev/block/mmcblk0p19"],
                       "termination_verified": [False, 1], "container_absent": [False, 1],
                       "overlay_unmounted": [False, 1], "platform_compilation_started": [False]}
        for key, values in alterations.items():
            for value in values:
                old = self.record[key]
                self.record[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError): self.check()
                self.record[key] = old

    def test_changed_source_image_config_or_inputs_rejected(self):
        for key, value in {"source_verification": {}, "image": "other", "overlay_input_sha256": {},
                           "source_layout_sha256": "0" * 64, "configuration_receipt_sha256": "0" * 64,
                           "compiler_receipt_sha256": "0" * 64, "container": "other",
                           "output_directory": "/work/unrelated/out", "firmware_written": True}.items():
            old = self.record[key]
            self.record[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.check()
            self.record[key] = old

    def test_failed_receipt_cli_never_touches_vm(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp).resolve()
            run = runtime / "run-20261114T020000Z-abcdef"
            run.mkdir()
            self.record["status"] = "compilation_failed"
            files = [run / "result.json", runtime / "config.json", runtime / "compiler.json"]
            for path, value in zip(files, [self.record, self.configuration, self.compiler]):
                path.write_text(json.dumps(value))
            with mock.patch.object(app, "RUNTIME", runtime), \
                    mock.patch.object(dumpvars, "source_gate", return_value=self.source), \
                    mock.patch.object(dumpvars, "source_mount_plan", return_value={"sha256": self.layout}), \
                    mock.patch.object(dumpvars, "package_inputs", return_value=self.inputs), \
                    mock.patch.object(dumpvars, "guest") as guest, \
                    mock.patch.object(verify, "collect_image") as collect, \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                code = verify.main(["--build-receipt", str(files[0]), "--configuration-receipt", str(files[1]),
                                    "--compiler-receipt", str(files[2]), "--collect"])
            self.assertEqual(code, 1)
            guest.assert_not_called()
            collect.assert_not_called()
            result = json.loads(next((run / "artifacts").glob("system-verification-*.json")).read_text())
            self.assertEqual(result["status"], "verification_failed")

    def test_optional_host_overlay_calls_exact_profile_validator(self):
        profile = graph_memory.identity(graph_memory.DERIVED_SHA256)
        checksum = graph_memory.fingerprint(profile)
        self.record.update(host_tool_overlay=profile, host_tool_overlay_sha256=checksum)
        self.check()
        self.record["host_tool_overlay_sha256"] = "0" * 64
        with self.assertRaises(ValueError): self.check()
        self.record["host_tool_overlay"]["environment"]["GOGC"] = "100"
        self.record["host_tool_overlay_sha256"] = graph_memory.fingerprint(self.record["host_tool_overlay"])
        with self.assertRaises(ValueError): self.check()

    def test_legacy_or_explicit_plain_host_tool_profile_needs_no_overlay(self):
        self.check()
        self.record.update(host_tool_overlay=None, host_tool_overlay_sha256=None)
        self.check()


class FileBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        namespace = {}
        exec(verify.GUEST_FILES, namespace)
        self.open_image = namespace["open_image"]
        self.image = self.directory / "system.img"
        self.image.write_bytes(bytes(4096))

    def test_probe_requires_single_deterministic_path_and_size(self):
        item = {"path": verify.RELATIVE_IMAGE, "bytes": 4096, "sha256": "a" * 64}
        self.assertEqual(verify.validate_probe(item)["bytes"], 4096)
        for changed in (dict(item, path="boot.img"), dict(item, bytes=verify.MAX_IMAGE_BYTES + 1),
                        dict(item, bytes=True), dict(item, sha256="invalid")):
            with self.assertRaises(ValueError): verify.validate_probe(changed)

    def test_guest_symlink_fifo_directory_or_oversized_file_rejected(self):
        (self.directory / "linked.img").symlink_to(self.image)
        (self.directory / "dir").mkdir()
        os.mkfifo(self.directory / "fifo")
        with self.assertRaises(OSError): self.open_image(str(self.directory), "linked.img", verify.MAX_IMAGE_BYTES)
        for relative in ("dir", "fifo"):
            with self.assertRaises(ValueError): self.open_image(str(self.directory), relative, verify.MAX_IMAGE_BYTES)
        with self.assertRaises(ValueError): self.open_image(str(self.directory), "system.img", 2048)

    def test_export_mismatched_sha_refused_and_no_existing_overwrite(self):
        target = self.directory / "copied.img"
        item = {"path": verify.RELATIVE_IMAGE, "bytes": 4096, "sha256": "a" * 64}
        def run(argv, **kwargs):
            kwargs["stdout"].write(bytes(4096))
            return subprocess.CompletedProcess(argv, 0, stderr=b"")
        with mock.patch.object(subprocess, "run", side_effect=run):
            with self.assertRaises(ValueError): verify.collect_image("base", target, item)
        self.assertEqual(target.read_bytes(), bytes(4096))
        with self.assertRaises(FileExistsError): verify.collect_image("base", target, item)

    def test_existing_image_preserved_when_different(self):
        candidate = self.directory / "candidate.img"
        candidate.write_bytes(b"different")
        with self.assertRaises(ValueError): verify.publish(candidate, self.image)
        self.assertTrue(candidate.exists())
        self.assertEqual(self.image.read_bytes(), bytes(4096))


E2FSCK = shutil.which("e2fsck") or "/opt/homebrew/opt/e2fsprogs/sbin/e2fsck"
MKE2FS = shutil.which("mke2fs") or "/opt/homebrew/opt/e2fsprogs/sbin/mke2fs"


@unittest.skipUnless(Path(E2FSCK).is_file() and Path(MKE2FS).is_file(), "local e2fsprogs fixture tools required")
class RealFilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="android16-ext4-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.image = self.directory / "system.img"
        subprocess.run([MKE2FS, "-q", "-F", "-t", "ext4", "-b", "1024", str(self.image), "8192"],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_real_raw_ext4_fsck_succeeds_without_modifying_image(self):
        before = app.file_record(self.image, verify.MAX_IMAGE_BYTES)
        result = verify.validate_image(self.image, self.directory / "expanded.img", self.directory / "fsck.txt", E2FSCK)
        self.assertEqual(result["original"], before)
        self.assertEqual(app.file_record(self.image, verify.MAX_IMAGE_BYTES), before)
        self.assertEqual(result["readonly_e2fsck_exit_code"], 0)
        self.assertEqual(result["encoding"]["format"], "raw_ext4")
        self.assertFalse(result["bootable_image_claimed"])
        self.assertFalse(result["system_payload_inventory_verified"])
        self.assertFalse((self.directory / "expanded.img").exists())

    def test_real_sparse_ext4_expands_and_checks_without_modifying_source(self):
        raw = self.image.read_bytes()
        sparse = self.directory / "sparse.img"
        sparse.write_bytes(sparse_header(len(raw) // 4096, 1, block_size=4096, crc=zlib.crc32(raw))
                           + sparse_chunk(verify.CHUNK_RAW, len(raw) // 4096, raw))
        before = app.file_record(sparse, verify.MAX_IMAGE_BYTES)
        result = verify.validate_image(sparse, self.directory / "expanded.img", self.directory / "fsck.txt", E2FSCK)
        self.assertEqual(result["encoding"]["format"], "android_sparse")
        self.assertEqual((self.directory / "expanded.img").read_bytes(), raw)
        self.assertEqual(app.file_record(sparse, verify.MAX_IMAGE_BYTES), before)

    def test_corrupt_inode_bitmap_is_rejected_by_actual_readonly_fsck(self):
        with self.image.open("r+b") as stream:
            stream.seek(2048 + 4)
            inode_bitmap = struct.unpack("<I", stream.read(4))[0]
            stream.seek(inode_bitmap * 1024)
            value = stream.read(1)[0]
            stream.seek(inode_bitmap * 1024)
            stream.write(bytes([value ^ 2]))
        before = app.file_record(self.image, verify.MAX_IMAGE_BYTES)
        with self.assertRaisesRegex(ValueError, "e2fsck rejected"):
            verify.verify_raw_ext4(self.image, self.directory / "fsck.txt", E2FSCK)
        self.assertEqual(app.file_record(self.image, verify.MAX_IMAGE_BYTES), before)

    def test_external_journal_and_invalid_geometry_refused_before_fsck(self):
        original = self.image.read_bytes()
        for offset, payload in ((1024 + 228, struct.pack("<I", 1)),
                                (1024 + 208, b"X" * 16),
                                (1024 + 4, struct.pack("<I", verify.MAX_IMAGE_BYTES // 1024 + 1))):
            changed = bytearray(original)
            changed[offset:offset + len(payload)] = payload
            self.image.write_bytes(changed)
            with self.assertRaises(ValueError): verify.ext4_identity(self.image)

    def test_nonzero_fsck_status_is_failure_even_without_error_text(self):
        def run(argv, **kwargs):
            if "-V" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout="e2fsck fixture")
            self.assertIn("-n", argv)
            self.assertIn("-f", argv)
            self.assertNotIn("-y", argv)
            return subprocess.CompletedProcess(argv, 4)
        with mock.patch.object(subprocess, "run", side_effect=run):
            with self.assertRaisesRegex(ValueError, "exit 4"):
                verify.verify_raw_ext4(self.image, self.directory / "fsck.txt", E2FSCK)


if __name__ == "__main__":
    unittest.main()
