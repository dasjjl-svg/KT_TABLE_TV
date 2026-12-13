import os
import importlib.util
import json
import pathlib
import tempfile
import tarfile
import hashlib
import copy
import subprocess
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location("dumpvars", pathlib.Path(__file__).with_name("dumpvars.py"))
DUMPVARS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DUMPVARS)


class DumpvarsOutputTests(unittest.TestCase):
    OUTPUT = "\n".join([
        "Starting configuration", "TARGET_ARCH='arm'", "PRODUCT_NAME='lineage_ct1105_sb_tv'",
        "PLATFORM_SDK_VERSION='36'", "TARGET_RELEASE=''", "PRODUCT_PACKAGES='Settings HomePanelTV HomeBrowserTV RemoteHangulIME Catapult'",
    ])

    def test_expected_product_values(self):
        self.assertEqual(DUMPVARS.validate_dumpvars(self.OUTPUT)["TARGET_ARCH"], "arm")

    def test_wrong_architecture_is_not_success(self):
        with self.assertRaises(ValueError):
            DUMPVARS.validate_dumpvars(self.OUTPUT.replace("'arm'", "'arm64'"))

    def test_missing_sdk_is_not_success(self):
        with self.assertRaises(ValueError):
            DUMPVARS.validate_dumpvars(self.OUTPUT.replace("PLATFORM_SDK_VERSION='36'", ""))

    def test_wrong_release_is_not_success(self):
        with self.assertRaises(ValueError):
            DUMPVARS.validate_dumpvars(self.OUTPUT.replace("TARGET_RELEASE=''", "TARGET_RELEASE='trunk_staging'"))

    def test_home_panel_not_in_package_graph_is_not_success(self):
        with self.assertRaises(ValueError):
            DUMPVARS.validate_dumpvars(self.OUTPUT.replace(" HomePanelTV ", " "))

    def test_browser_not_in_package_graph_is_not_success(self):
        with self.assertRaises(ValueError):
            DUMPVARS.validate_dumpvars(self.OUTPUT.replace(" HomeBrowserTV ", " "))

    def test_korean_ime_not_in_package_graph_is_not_success(self):
        with self.assertRaises(ValueError):
            DUMPVARS.validate_dumpvars(self.OUTPUT.replace(" RemoteHangulIME ", " "))

    def test_duplicate_configuration_value_is_not_success(self):
        with self.assertRaises(ValueError):
            DUMPVARS.validate_dumpvars(self.OUTPUT + "\nTARGET_ARCH='arm'")


class ReleaseConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.evidence = {
            "arguments": "--product lineage_ct1105_sb_tv --release bp4a --variant userdebug --maps-file /out/soong/release-config/maps_list-lineage_ct1105_sb_tv.txt",
            "flags_header": "# TARGET_RELEASE=bp4a", "flags_sha256": "a" * 64,
        }

    def test_generated_release_flags_verify_selected_release(self):
        self.assertEqual(DUMPVARS.validate_release_configuration(self.evidence)["release"], "bp4a")

    def test_wrong_release_arguments_rejected(self):
        self.evidence["arguments"] = self.evidence["arguments"].replace("bp4a", "bp2a")
        with self.assertRaises(ValueError): DUMPVARS.validate_release_configuration(self.evidence)

    def test_stale_release_flags_rejected(self):
        self.evidence["flags_header"] = "# TARGET_RELEASE=trunk_staging"
        with self.assertRaises(ValueError): DUMPVARS.validate_release_configuration(self.evidence)

    def test_missing_flags_rejected(self):
        self.evidence.pop("flags_sha256")
        with self.assertRaises(ValueError): DUMPVARS.validate_release_configuration(self.evidence)

class SourceGateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = pathlib.Path(self.temporary.name)
        self.source = self.root / "android"
        self.source.mkdir()
        self.control = self.root / "control"
        self.control.mkdir()
        self.lock = self.root / "lock.json"
        self.selected = ["project-" + str(i) for i in range(1158)]
        self.excluded = ["excluded-" + str(i) for i in range(8)]
        self.write(self.lock, {"projects": {name: {} for name in self.selected + self.excluded}})
        self.lock_hash = DUMPVARS.digest(self.lock)
        self.patch = mock.patch.object(DUMPVARS, "LOCK_SHA256", self.lock_hash)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.write(self.control / "selected-projects.json", {"selected": self.selected, "excluded": self.excluded})
        self.write(self.control / "lfs-verification.json", {"final_verified_project_count": 1158, "final_verification_failures": []})
        self.progress = {
            "phase": "selected_sources_verified", "full_source_synced": True,
            "all_lfs_files_verified": True, "verified_project_count": 1158,
            "selected_project_count": 1158, "manifest_project_count": 1166,
            "excluded_project_count": 8, "source_root": str(self.source),
            "source_lock_sha256": self.lock_hash,
            "selected_projects_sha256": DUMPVARS.digest(self.control / "selected-projects.json"),
            "lfs_verification_sha256": DUMPVARS.digest(self.control / "lfs-verification.json"),
        }
        for name in ("build/soong/soong_ui.bash", "build/make/core/main.mk",
                     "prebuilts/go/linux-x86/bin/go", "prebuilts/jdk/jdk21/linux-x86/bin/java",
                     "prebuilts/clang/host/linux-x86/clang-r563880c/bin/clang",
                     "prebuilts/build-tools/linux-x86/bin/ckati"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("materialized fixture")

    def write(self, path, value):
        path.write_text(json.dumps(value))

    def check(self):
        self.write(self.control / "sync-progress.json", self.progress)
        return DUMPVARS.source_gate(self.control, self.source, self.lock)

    def test_complete_selected_manifest(self):
        self.assertEqual(self.check()["selected_project_count"], 1158)

    def test_sync_in_progress_does_not_execute(self):
        self.progress["phase"] = "syncing"
        self.progress["full_source_synced"] = False
        with self.assertRaises(DUMPVARS.WaitingForSource):
            self.check()

    def test_lfs_not_materialized_does_not_execute(self):
        self.progress["all_lfs_files_verified"] = False
        with self.assertRaises(DUMPVARS.WaitingForSource):
            self.check()

    def test_changed_receipt_rejected(self):
        (self.control / "lfs-verification.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_source_path_rejected(self):
        self.selected[-1] = self.selected[0]
        self.write(self.control / "selected-projects.json", {"selected": self.selected, "excluded": self.excluded})
        self.progress["selected_projects_sha256"] = DUMPVARS.digest(self.control / "selected-projects.json")
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_compiler_waits(self):
        (self.source / "prebuilts/go/linux-x86/bin/go").unlink()
        with self.assertRaises(DUMPVARS.WaitingForSource):
            self.check()

    def test_post_lfs_checkout_failure_rejected(self):
        self.write(self.control / "lfs-verification.json", {"final_verified_project_count": 1158, "final_verification_failures": ["dirty"]})
        self.progress["lfs_verification_sha256"] = DUMPVARS.digest(self.control / "lfs-verification.json")
        with self.assertRaises(ValueError):
            self.check()

    def test_overlay_archive_hashes_match_packaged_bytes(self):
        archive = self.root / "inputs.tar"
        expected = DUMPVARS.package_inputs(archive)
        with tarfile.open(archive) as handle:
            actual = {member.name: hashlib.sha256(handle.extractfile(member).read()).hexdigest()
                      for member in handle.getmembers()}
        self.assertEqual(actual, expected)
        self.assertIn("packages/apps/HomeBrowserTV/Android.bp", actual)
        self.assertIn("packages/apps/TvSettingsDietOverlay/Android.bp", actual)
        self.assertIn("packages/apps/TvSettingsDietOverlay/res/xml/privacy.xml", actual)
        self.assertIn("packages/apps/TvSettingsDietOverlay/res/xml/privacy_x.xml", actual)
        self.assertIn("packages/apps/Ct1105RemoteKeyOverlay/Android.bp", actual)
        self.assertIn("packages/apps/Ct1105RemoteKeyOverlay/res/xml/global_keys.xml", actual)
        self.assertIn("packages/apps/HomePanelTV/Android.bp", actual)
        self.assertIn("packages/apps/RemoteHangulIME/Android.bp", actual)
        self.assertIn("packages/apps/RemoteHangulIME/assets/licenses/Apache-2.0.txt", actual)
        self.assertIn("packages/apps/RemoteHangulIME/src/org/ct1105/input/tv/RemoteHangulService.java", actual)
        ime = [name for name in actual if name.startswith("packages/apps/RemoteHangulIME/")]
        self.assertFalse(any('/out/' in name or name.endswith(('.apk', '.p12')) for name in ime))


class SourceGraftTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.source = pathlib.Path(self.temporary.name)
        for name in [".repo", "build/soong", "external/demo", "frameworks/native", "prebuilts/go",
                     "device/google", "device/kaon/other", "packages/apps/Settings", "packages/modules/Other"]:
            (self.source / name).mkdir(parents=True)
        (self.source / "root-file").write_text("root overlay file")

    def test_subtrees_are_read_only_and_local_input_parents_stay_visible(self):
        plan = DUMPVARS.source_mount_plan(self.source)
        self.assertEqual(plan["read_only_subtrees"], [".repo", "build", "device/google", "device/kaon/other",
                         "external", "frameworks", "packages/apps/Settings", "packages/modules", "prebuilts"])
        args = DUMPVARS.source_bind_args(plan)
        self.assertTrue(all(arg.endswith(":ro") for arg in args[1::2]))
        self.assertFalse(any(arg.endswith("/device:ro") or arg.endswith("/packages:ro") for arg in args))

    def test_source_symlink_is_not_followed_by_plan(self):
        (self.source / "linked-frameworks").symlink_to("frameworks", target_is_directory=True)
        self.assertNotIn("linked-frameworks", DUMPVARS.source_mount_plan(self.source)["read_only_subtrees"])

    def test_local_parent_symlink_rejected(self):
        (self.source / "device/kaon/other").rmdir()
        (self.source / "device/kaon").rmdir()
        (self.source / "device/kaon").symlink_to("google", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            DUMPVARS.source_mount_plan(self.source)

    def test_existing_local_product_rejected(self):
        (self.source / "packages/apps/HomePanelTV").mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            DUMPVARS.source_mount_plan(self.source)

    def test_existing_local_browser_rejected(self):
        (self.source / "packages/apps/HomeBrowserTV").mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            DUMPVARS.source_mount_plan(self.source)

    def test_existing_local_korean_ime_rejected(self):
        (self.source / "packages/apps/RemoteHangulIME").mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            DUMPVARS.source_mount_plan(self.source)

    def test_tampered_plan_and_parent_mask_rejected(self):
        plan = DUMPVARS.source_mount_plan(self.source)
        plan["read_only_subtrees"].append("zzz")
        with self.assertRaises(ValueError):
            DUMPVARS.source_bind_args(plan)
        plan = {"layout": DUMPVARS.SOURCE_LAYOUT, "read_only_subtrees": ["packages"]}
        plan["sha256"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
        with self.assertRaisesRegex(ValueError, "hide local"):
            DUMPVARS.source_bind_args(plan)


@unittest.skipUnless(DUMPVARS.LOCK.is_file(), "Requires local LineageOS 23.2 source checkout")
class BootstrapReceiptTests(unittest.TestCase):
    def setUp(self):
        self.verification = {"source_lock_sha256": DUMPVARS.LOCK_SHA256,
                             "selected_projects_sha256": "b" * 64, "lfs_verification_sha256": "c" * 64}
        self.previous = {"image": DUMPVARS.IMAGE, "overlay_unmounted": True, "build_started": True,
                         "status": "dumpvars_failed", "exit_code": 2,
                         "source_verification": copy.deepcopy(self.verification),
                         "guest_artifacts": "/work/android16-config/dumpvars-20261114T032113Z-780b0b"}

    def test_failed_product_configuration_can_reuse_only_host_tools(self):
        base, identity = DUMPVARS.validate_bootstrap_receipt(self.previous, self.verification)
        self.assertEqual(base, self.previous["guest_artifacts"])
        self.assertEqual(identity["pins"], DUMPVARS.smoke_compilers.PINS)
        self.assertNotIn("overlay_input_sha256", identity)

    def test_changed_source_or_image_or_active_output_rejected(self):
        for key, value in [("image", "other"), ("overlay_unmounted", False), ("status", "compiling"),
                           ("exit_code", None), ("guest_artifacts", "/work/other")]:
            previous = copy.deepcopy(self.previous)
            previous[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                DUMPVARS.validate_bootstrap_receipt(previous, self.verification)
        self.previous["source_verification"]["lfs_verification_sha256"] = "d" * 64
        with self.assertRaises(ValueError):
            DUMPVARS.validate_bootstrap_receipt(self.previous, self.verification)

    def test_pins_must_match_locked_projects(self):
        with mock.patch.dict(DUMPVARS.smoke_compilers.PINS, {"prebuilts/go/linux-x86": "0" * 40}):
            with self.assertRaisesRegex(ValueError, "pins differ"):
                DUMPVARS.bootstrap_identity(self.verification)

    def test_live_source_container_is_not_imported(self):
        with tempfile.TemporaryDirectory() as temporary:
            receipt = pathlib.Path(temporary) / "result.json"
            receipt.write_text(json.dumps(self.previous))
            name = "ct1105-a16-dumpvars-20261114T032113Z-780b0b"
            with mock.patch.object(DUMPVARS, "guest", return_value=subprocess.CompletedProcess([], 0, name + "\n")) as guest:
                with self.assertRaisesRegex(RuntimeError, "absence"):
                    DUMPVARS.import_bootstrap(receipt, self.verification, "/work/android16-config/dumpvars-20261114T050000Z-abcdef")
                self.assertEqual(guest.call_count, 1)


if __name__ == "__main__":
    unittest.main()
