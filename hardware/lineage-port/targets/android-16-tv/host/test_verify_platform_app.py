import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

import dumpvars
import graph_memory
import offline_build
import smoke_compilers
import verify_platform_app as verify
import native_graph
from test_native_graph import valid_profile


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.source = {"source_lock_sha256": dumpvars.LOCK_SHA256,
                       "selected_projects_sha256": "a" * 64, "lfs_verification_sha256": "b" * 64}
        self.inputs = {"packages/apps/HomePanelTV/Android.bp": "c" * 64}
        self.layout = "d" * 64
        self.config_sha = "e" * 64
        self.compiler_sha = "f" * 64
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
            "status": "compiled_unverified_candidate", "target": "HomePanelTV", "exit_code": 0,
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

    def test_successful_matching_build_allowed(self):
        self.assertEqual(self.check(), self.base)

    def test_native_profile_and_composite_identity_preserved(self):
        profile = valid_profile(); sha = native_graph.fingerprint(profile)
        self.record.update(native_graph_frontend=profile, native_graph_frontend_sha256=sha,
                           host_execution_sha256=native_graph.execution_fingerprint(None, sha))
        self.assertEqual(self.check(), self.base)
        self.record['host_execution_sha256'] = '0' * 64
        with self.assertRaises(ValueError): self.check()

    def test_guest_native_dispatch_rechecked_at_collection(self):
        profile = valid_profile()
        self.record.update(native_graph_frontend=profile, native_graph_frontend_sha256=native_graph.fingerprint(profile),
                           native_graph_runtime={'verified': True, 'builder': native_graph.NATIVE_PATH,
                                                 'native_frontend_declared_dependency': True})
        replies = [subprocess.CompletedProcess([], 0, json.dumps({'verified': True, 'present': ['bootstrap.go', 'soong_build']})),
                   subprocess.CompletedProcess([], 0, json.dumps(self.record['native_graph_runtime']))]
        with mock.patch.object(dumpvars, 'guest', side_effect=replies):
            self.assertTrue(verify.verify_guest_native_overlay(self.base, self.record)['ninja']['verified'])
        replies[1] = subprocess.CompletedProcess([], 0, json.dumps({'verified': True, 'builder': 'different'}))
        with mock.patch.object(dumpvars, 'guest', side_effect=replies), self.assertRaises(ValueError):
            verify.verify_guest_native_overlay(self.base, self.record)

    def test_failed_active_prepared_and_different_target_receipts_refused(self):
        for key, values in {"status": ["failed", "compilation_failed", "compiling", "ready_for_offline_compilation"],
                            "target": ["systemimage", "HomeBrowserTV"], "exit_code": [1, None, False, "0"]}.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    old = self.record[key]
                    self.record[key] = value
                    with self.assertRaises(ValueError): self.check()
                    self.record[key] = old

    def test_all_cleanup_fields_require_literal_true(self):
        for key in ("platform_compilation_started", "termination_verified", "container_absent", "overlay_unmounted"):
            for value in (False, None, "true", 1):
                with self.subTest(key=key, value=value):
                    self.record[key] = value
                    with self.assertRaises(ValueError): self.check()
                    self.record[key] = True

    def test_changed_source_image_local_inputs_or_evidence_refused(self):
        for key, value in {
            "image": "wrong", "source_verification": {}, "overlay_input_sha256": {"unexpected": "a" * 64},
            "source_layout_sha256": "0" * 64, "configuration_receipt_sha256": "0" * 64,
            "compiler_receipt_sha256": "0" * 64, "container": "another-container",
        }.items():
            with self.subTest(key=key):
                old = self.record[key]
                self.record[key] = value
                with self.assertRaises(ValueError): self.check()
                self.record[key] = old

    def test_unbounded_guest_output_refused(self):
        for path in ("/work/pie/out", self.base + "/out/..", self.base + "/out-link"):
            self.record["output_directory"] = path
            with self.assertRaises(ValueError): self.check()

    def test_failed_config_or_compiler_refused(self):
        self.configuration["status"] = "dumpvars_failed"
        with self.assertRaises(ValueError): self.check()
        self.configuration["status"] = "dumpvars_passed"
        self.compiler["result"] = "failed"
        with self.assertRaises(ValueError): self.check()

    def test_pinned_host_overlay_allowed_and_modified_overlay_refused(self):
        profile = graph_memory.identity(graph_memory.DERIVED_SHA256)
        self.record.update(host_tool_overlay=profile, host_tool_overlay_sha256=graph_memory.fingerprint(profile))
        self.check()
        self.record["host_tool_overlay_sha256"] = "0" * 64
        with self.assertRaises(ValueError): self.check()
        profile["environment"]["GOGC"] = "100"
        self.record["host_tool_overlay_sha256"] = graph_memory.fingerprint(profile)
        with self.assertRaises(ValueError): self.check()

    def test_plain_host_overlay_allowed_and_incomplete_identity_refused(self):
        self.record.update(host_tool_overlay=None, host_tool_overlay_sha256=None)
        self.check()
        self.record["host_tool_overlay_sha256"] = "a" * 64
        with self.assertRaises(ValueError): self.check()

    def test_failed_receipt_cli_never_queries_guest_or_collects(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp).resolve()
            run = runtime / "run-20261114T020000Z-abcdef"
            run.mkdir()
            build_path = run / "result.json"
            self.record.update(status="failed")
            build_path.write_text(json.dumps(self.record))
            config_path = runtime / "config.json"
            compiler_path = runtime / "compiler.json"
            config_path.write_text(json.dumps(self.configuration))
            compiler_path.write_text(json.dumps(self.compiler))
            with mock.patch.object(verify, "RUNTIME", runtime), \
                    mock.patch.object(dumpvars, "source_gate", return_value=self.source), \
                    mock.patch.object(dumpvars, "source_mount_plan", return_value={"sha256": self.layout}), \
                    mock.patch.object(dumpvars, "package_inputs", return_value=self.inputs), \
                    mock.patch.object(dumpvars, "guest") as guest, \
                    mock.patch.object(verify, "collect_apk") as collect, \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                code = verify.main(["--build-receipt", str(build_path), "--configuration-receipt", str(config_path),
                                    "--compiler-receipt", str(compiler_path), "--collect"])
            self.assertEqual(code, 1)
            guest.assert_not_called()
            collect.assert_not_called()
            evidence = list((run / "artifacts").glob("verification-*.json"))
            self.assertEqual(len(evidence), 1)
            self.assertEqual(json.loads(evidence[0].read_text())["status"], "verification_failed")

    def test_successful_collection_checks_live_state_and_preserves_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp).resolve()
            run = runtime / "run-20261114T020000Z-abcdef"
            run.mkdir()
            config_path, compiler_path = runtime / "config.json", runtime / "compiler.json"
            config_path.write_text(json.dumps(self.configuration))
            compiler_path.write_text(json.dumps(self.compiler))
            self.record["configuration_receipt_sha256"] = hashlib.sha256(config_path.read_bytes()).hexdigest()
            self.record["compiler_receipt_sha256"] = hashlib.sha256(compiler_path.read_bytes()).hexdigest()
            build_path = run / "result.json"
            build_path.write_text(json.dumps(self.record))
            original = build_path.read_bytes()
            payload = b"synthetic signed APK"
            selected = {"path": verify.APK_PATHS[0], "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
            def export(base, destination, item):
                self.assertEqual(base, self.base)
                self.assertEqual(item, selected)
                destination.write_bytes(payload)
            lock = mock.Mock()
            with mock.patch.object(verify, "RUNTIME", runtime), \
                    mock.patch.object(dumpvars, "source_gate", return_value=self.source), \
                    mock.patch.object(dumpvars, "source_mount_plan", return_value={"sha256": self.layout}), \
                    mock.patch.object(dumpvars, "package_inputs", return_value=self.inputs), \
                    mock.patch.object(dumpvars, "guest", return_value=subprocess.CompletedProcess([], 0, json.dumps({"candidates": [selected]}))), \
                    mock.patch.object(offline_build, "acquire_output_lock", return_value=lock) as acquire, \
                    mock.patch.object(offline_build, "require_unused_guest_directory") as live, \
                    mock.patch.object(verify, "collect_apk", side_effect=export), \
                    mock.patch.object(verify, "verify_apk", return_value={key: selected[key] for key in ("bytes", "sha256")}), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                code = verify.main(["--build-receipt", str(build_path), "--configuration-receipt", str(config_path),
                                    "--compiler-receipt", str(compiler_path), "--collect"])
            self.assertEqual(code, 0)
            acquire.assert_called_once_with(self.base)
            live.assert_called_once_with(self.base, self.record["container"])
            lock.close.assert_called_once()
            self.assertEqual(build_path.read_bytes(), original)
            self.assertEqual((run / "artifacts/HomePanelTV.apk").read_bytes(), payload)
            evidence = json.loads(next((run / "artifacts").glob("verification-*.json")).read_text())
            self.assertEqual(evidence["status"], "platform_apk_verified")
            self.assertFalse(evidence["installed_on_device"])
            self.assertFalse(evidence["runtime_verified"])


class FileCollectionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        namespace = {}
        exec(verify.GUEST_FILES, namespace)
        self.guest_open = namespace["open_regular"]
        self.apk = self.base / "product/app/HomePanelTV/HomePanelTV.apk"
        self.apk.parent.mkdir(parents=True)
        self.apk.write_bytes(b"synthetic apk bytes")

    def test_regular_guest_apk_read_with_hash(self):
        raw, info = self.guest_open(str(self.base), "product/app/HomePanelTV/HomePanelTV.apk", 1024)
        self.assertEqual(raw, self.apk.read_bytes())
        self.assertEqual(info["sha256"], hashlib.sha256(raw).hexdigest())

    def test_apk_symlink_and_parent_symlink_not_followed(self):
        (self.base / "link.apk").symlink_to(self.apk)
        (self.base / "linked-product").symlink_to(self.base / "product", target_is_directory=True)
        for relative in ("link.apk", "linked-product/app/HomePanelTV/HomePanelTV.apk"):
            with self.assertRaises(OSError): self.guest_open(str(self.base), relative, 1024)

    def test_fifo_directory_empty_and_oversized_rejected(self):
        os.mkfifo(self.base / "fifo")
        (self.base / "empty").write_bytes(b"")
        for relative in ("fifo", "product", "empty"):
            with self.assertRaises(ValueError): self.guest_open(str(self.base), relative, 1024)
        with self.assertRaises(ValueError):
            self.guest_open(str(self.base), "product/app/HomePanelTV/HomePanelTV.apk", 2)

    def test_absolute_and_traversal_relative_paths_refused(self):
        for relative in (str(self.apk), "../outside", "product/../../outside"):
            with self.assertRaises(ValueError): self.guest_open(str(self.base), relative, 1024)

    def test_regular_export_is_published_without_overwriting(self):
        candidate = self.base / "candidate.apk"
        target = self.base / "HomePanelTV.apk"
        candidate.write_bytes(b"first")
        verify.publish_candidate(candidate, target)
        self.assertEqual(target.read_bytes(), b"first")
        self.assertFalse(candidate.exists())
        candidate.write_bytes(b"different")
        with self.assertRaises(ValueError): verify.publish_candidate(candidate, target)
        self.assertEqual(target.read_bytes(), b"first")
        self.assertEqual(candidate.read_bytes(), b"different")

    def test_existing_identical_export_is_reused(self):
        candidate = self.base / "candidate.apk"
        target = self.base / "HomePanelTV.apk"
        candidate.write_bytes(b"same")
        target.write_bytes(b"same")
        verify.publish_candidate(candidate, target)
        self.assertEqual(target.read_bytes(), b"same")
        self.assertFalse(candidate.exists())

    def test_existing_target_symlink_is_not_followed(self):
        candidate = self.base / "candidate.apk"
        target = self.base / "HomePanelTV.apk"
        candidate.write_bytes(b"new")
        target.symlink_to(self.apk)
        with self.assertRaises(OSError): verify.publish_candidate(candidate, target)
        self.assertEqual(self.apk.read_bytes(), b"synthetic apk bytes")

    def test_probe_candidates_are_bounded_and_unambiguous(self):
        item = {"path": verify.APK_PATHS[0], "bytes": 4, "sha256": "a" * 64}
        self.assertEqual(verify.choose_candidate({"candidates": [item]}), item)
        other = dict(item, path=verify.APK_PATHS[1])
        self.assertEqual(verify.choose_candidate({"candidates": [other, item]}), item)
        for found in ([], [dict(item, path="../../other.apk")], [dict(item, bytes=True)],
                      [dict(item, bytes=verify.MAX_APK_BYTES + 1)], [item, item],
                      [item, dict(other, sha256="b" * 64)]):
            with self.assertRaises(ValueError): verify.choose_candidate({"candidates": found})

    def test_build_receipt_path_cannot_escape_runtime(self):
        with mock.patch.object(verify, "RUNTIME", self.base):
            for relative in ("result.json", "arbitrary/result.json", "run-20261114T020000Z-abcdef/other.json"):
                with self.assertRaises(ValueError): verify.run_directory(self.base / relative)
            actual = self.base / "run-20261114T020000Z-abcdef"
            actual.mkdir()
            (actual / "result.json").write_text("{}")
            self.assertEqual(verify.run_directory(actual / "result.json"), actual)
            (actual / "result.json").unlink()
            (actual / "result.json").symlink_to(self.apk)
            with self.assertRaises(ValueError): verify.run_directory(actual / "result.json")

    def test_export_checksum_mismatch_is_rejected(self):
        destination = self.base / "candidate.apk"
        selected = {"path": verify.APK_PATHS[0], "bytes": 4, "sha256": hashlib.sha256(b"good").hexdigest()}
        def run(argv, **kwargs):
            kwargs["stdout"].write(b"bad!")
            return subprocess.CompletedProcess(argv, 0, stderr=b"")
        with mock.patch.object(subprocess, "run", side_effect=run):
            with self.assertRaisesRegex(ValueError, "differs"):
                verify.collect_apk("/work/android16-platform/run-20261114T020000Z-abcdef", destination, selected)
        self.assertEqual(destination.read_bytes(), b"bad!")


class HostOverlayFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name).resolve()
        self.original = b"fixture\n" + graph_memory.ANCHOR + b"remaining\n"
        self.derived = self.original.replace(graph_memory.ANCHOR, graph_memory.ANCHOR + graph_memory.ADDED_LINES, 1)
        self.path = self.source / graph_memory.SOURCE_FILE
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(self.original)
        for patch in (mock.patch.object(dumpvars, "SOURCE", self.source),
                      mock.patch.object(graph_memory, "SOURCE_SHA256", hashlib.sha256(self.original).hexdigest()),
                      mock.patch.object(graph_memory, "DERIVED_SHA256", hashlib.sha256(self.derived).hexdigest())):
            patch.start()
            self.addCleanup(patch.stop)
        profile = graph_memory.identity(graph_memory.DERIVED_SHA256)
        self.record = {"host_tool_overlay": profile, "host_tool_overlay_sha256": graph_memory.fingerprint(profile)}

    def test_actual_local_original_and_derived_bytes_are_hashed(self):
        result = verify.verify_host_overlay_inputs(self.record)
        self.assertEqual(result["original"]["sha256"], hashlib.sha256(self.original).hexdigest())
        self.assertEqual(result["derived_sha256"], hashlib.sha256(self.derived).hexdigest())
        self.assertTrue(result["original_and_derivation_recomputed"])

    def test_changed_original_is_rejected_despite_valid_profile_receipt(self):
        self.path.write_bytes(self.original + b"changed")
        with self.assertRaisesRegex(ValueError, "Actual original"):
            verify.verify_host_overlay_inputs(self.record)

    def test_guest_check_requires_existing_derived_file(self):
        base = "/work/android16-platform/run-20261114T020000Z-abcdef"
        with mock.patch.object(dumpvars, "guest", return_value=subprocess.CompletedProcess([], 0, "host-tool-overlay-verified\n")) as guest:
            result = verify.verify_guest_host_overlay(base, self.record)
            guest.assert_called_once_with("python3", "-c", graph_memory.STAGE_CHECK, base,
                                          graph_memory.DERIVED_SHA256, "required", timeout=30)
        self.assertTrue(result["actual_regular_file_digest_checked"])
        with mock.patch.object(dumpvars, "guest", side_effect=RuntimeError("missing or mismatched file")):
            with self.assertRaises(RuntimeError): verify.verify_guest_host_overlay(base, self.record)

    def test_plain_build_does_not_query_guest_overlay(self):
        with mock.patch.object(dumpvars, "guest") as guest:
            self.assertIsNone(verify.verify_guest_host_overlay("unused", {}))
            guest.assert_not_called()


class ApkValidationTests(unittest.TestCase):
    badging = "package: name='org.ct1105.homepanel.tv' versionCode='1'\nminSdkVersion:'28'\ntargetSdkVersion:'36'\n"

    def test_exact_identity_and_sdk_required(self):
        self.assertEqual(verify.verify_badging(self.badging)["min_sdk"], 28)
        self.assertEqual(verify.verify_badging(self.badging.replace("minSdkVersion", "sdkVersion"))["target_sdk"], 36)
        for changed in (self.badging.replace("homepanel", "other"), self.badging.replace("'28'", "'22'"),
                        self.badging.replace("'36'", "'35'"), self.badging + "targetSdkVersion:'36'\n"):
            with self.assertRaises(ValueError): verify.verify_badging(changed)

    def test_certificate_is_recorded_without_standalone_key_assumption(self):
        output = "Verifies\nNumber of signers: 1\nSigner #1 certificate SHA-256 digest: " + "b" * 64 + "\n"
        self.assertEqual(verify.signer_fingerprints(output), [{"signer": 1, "certificate_sha256": "b" * 64}])
        for invalid in ("Verifies", output.replace("signers: 1", "signers: 0"), output.replace("#1", "#2")):
            with self.assertRaises(ValueError): verify.signer_fingerprints(invalid)

    def test_failed_signature_or_alignment_never_passes(self):
        with tempfile.TemporaryDirectory() as temp:
            apk = Path(temp) / "HomePanelTV.apk"
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("AndroidManifest.xml", "manifest")
                archive.writestr("classes.dex", "dex")
            def file_record(path, maximum=verify.MAX_APK_BYTES):
                if Path(path).name in verify.TOOL_HASHES:
                    return {"bytes": 123, "sha256": verify.TOOL_HASHES[Path(path).name]}
                return original(path, maximum)
            original = verify.file_record
            signing = "Number of signers: 1\nSigner #1 certificate SHA-256 digest: " + "a" * 64 + "\n"
            for failure in ("apksigner.jar", "zipalign"):
                def command(argv, **kwargs):
                    if any(Path(str(arg)).name == failure for arg in argv):
                        raise RuntimeError("verification failed")
                    text = self.badging if Path(argv[0]).name == "aapt2" else signing
                    return subprocess.CompletedProcess(argv, 0, text)
                with mock.patch.object(verify, "file_record", side_effect=file_record), \
                        mock.patch.object(dumpvars, "command", side_effect=command):
                    with self.assertRaises(RuntimeError): verify.verify_apk(apk)


if __name__ == "__main__":
    unittest.main()
