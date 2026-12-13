import copy
import json
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import dumpvars
import offline_build
import smoke_compilers
import native_graph
from test_native_graph import valid_profile


class ResourceLimitTests(unittest.TestCase):
    def test_both_profiles_keep_total_memory_and_swap_bounded(self):
        for gib in (6, 7):
            limits = offline_build.resource_limits(gib)
            self.assertEqual(limits['memory_bytes'] + limits['swap_bytes'], 12 * 1024**3)
            self.assertEqual(limits['memory_plus_swap_bytes'], 12 * 1024**3)
            offline_build.validate_guest_memory(limits, {
                'MemTotal': 7922 * 1024**2, 'MemAvailable': 7000 * 1024**2})

    def test_unbounded_and_non_integer_profiles_rejected(self):
        for value in (-1, 0, 5, 8, 64, True, '7', 7.0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                offline_build.resource_limits(value)

    def test_insufficient_guest_reserve_rejected(self):
        limits = offline_build.resource_limits(7)
        with self.assertRaisesRegex(ValueError, '512MiB'):
            offline_build.validate_guest_memory(limits, {
                'MemTotal': 7499 * 1024**2, 'MemAvailable': 7000 * 1024**2})

    def test_competing_workload_rejected_before_container_creation(self):
        with self.assertRaisesRegex(ValueError, 'available RAM'):
            offline_build.validate_guest_memory(offline_build.resource_limits(7), {
                'MemTotal': 7922 * 1024**2, 'MemAvailable': 1024 * 1024**2})

    def test_missing_or_malformed_guest_reading_rejected(self):
        for memory in ({}, {'MemTotal': '8GiB', 'MemAvailable': 7 * 1024**3},
                       {'MemTotal': 8 * 1024**3, 'MemAvailable': 0}):
            with self.assertRaises(ValueError):
                offline_build.validate_guest_memory(offline_build.resource_limits(6), memory)


class OfflineBuildPrerequisiteTests(unittest.TestCase):
    def setUp(self):
        self.inputs = {"device/kaon/ct1105_sb_android16/device.mk": "a" * 64}
        self.configuration = {
            "status": "dumpvars_passed", "configuration_evaluated_and_values_verified": True,
            "image": dumpvars.IMAGE, "source_verification": {"source_lock_sha256": dumpvars.LOCK_SHA256},
            "overlay_input_sha256": copy.deepcopy(self.inputs),
            "configuration_values": {"TARGET_ARCH": "arm", "PRODUCT_NAME": "lineage_ct1105_sb_tv",
                                     "PLATFORM_SDK_VERSION": "36", "TARGET_RELEASE": "",
                                     "PRODUCT_PACKAGES": "HomePanelTV HomeBrowserTV RemoteHangulIME Settings"},
            "release_configuration": {
                "arguments": "--product lineage_ct1105_sb_tv --release bp4a --variant userdebug --maps-file /out/soong/release-config/maps_list-lineage_ct1105_sb_tv.txt",
                "flags_header": "# TARGET_RELEASE=bp4a", "flags_sha256": "a" * 64,
            },
        }
        self.smoke = {"result": "passed", "image": dumpvars.IMAGE, "pins": copy.deepcopy(smoke_compilers.PINS),
                      "checks": {"compilers": "android16-clang21-ok"}}

    def check(self):
        offline_build.validate_prerequisites(self.configuration, self.smoke, self.inputs)

    def test_verified_matching_inputs_allowed(self):
        self.check()

    def test_changed_product_requires_new_configuration(self):
        self.inputs[next(iter(self.inputs))] = "b" * 64
        with self.assertRaises(ValueError): self.check()

    def test_returncode_without_value_verification_rejected(self):
        self.configuration["configuration_evaluated_and_values_verified"] = False
        with self.assertRaises(ValueError): self.check()

    def test_other_android_version_rejected(self):
        self.configuration["configuration_values"]["PLATFORM_SDK_VERSION"] = "28"
        with self.assertRaises(ValueError): self.check()

    def test_missing_required_app_rejected(self):
        self.configuration["configuration_values"]["PRODUCT_PACKAGES"] = "Settings"
        with self.assertRaises(ValueError): self.check()

    def test_browser_without_korean_ime_rejected(self):
        self.configuration["configuration_values"]["PRODUCT_PACKAGES"] = "HomePanelTV HomeBrowserTV Settings"
        with self.assertRaises(ValueError): self.check()

    def test_java_go_only_smoke_rejected(self):
        self.smoke["pins"].pop("prebuilts/clang/host/linux-x86")
        with self.assertRaises(ValueError): self.check()

    def test_wrong_clang_commit_rejected(self):
        self.smoke["pins"]["prebuilts/clang/host/linux-x86"] = "0" * 40
        with self.assertRaises(ValueError): self.check()

    def test_different_container_receipt_rejected(self):
        self.smoke["image"] = "other"
        with self.assertRaises(ValueError): self.check()


class OfflineBuildReuseTests(unittest.TestCase):
    def setUp(self):
        if not dumpvars.SOURCE.is_dir():
            tmp_src = tempfile.TemporaryDirectory()
            self.addCleanup(tmp_src.cleanup)
            mock_root = Path(tmp_src.name) / "android"
            for sub in ("build", "device", "packages/apps", "system"):
                (mock_root / sub).mkdir(parents=True, exist_ok=True)
            orig_source = dumpvars.SOURCE
            dumpvars.SOURCE = mock_root
            self.addCleanup(setattr, dumpvars, "SOURCE", orig_source)
        self.inputs = {"a": "b"}
        self.previous = {
            "image": dumpvars.IMAGE,
            "source_verification": {"source_lock_sha256": dumpvars.LOCK_SHA256},
            "overlay_input_sha256": self.inputs,
            "platform_compilation_started": True, "overlay_unmounted": True,
            "container_absent": True, "termination_verified": True,
            "source_layout_sha256": dumpvars.source_mount_plan()["sha256"],
            "status": "compilation_failed",
            "output_directory": "/work/android16-platform/run-20261114T020000Z-abcdef/out",
        }

    def test_finished_build_output_can_be_reused(self):
        self.assertEqual(offline_build.reusable_guest_directory(self.previous, self.inputs),
                         "/work/android16-platform/run-20261114T020000Z-abcdef")

    def test_active_or_mounted_build_cannot_be_reused(self):
        self.previous["overlay_unmounted"] = False
        with self.assertRaises(ValueError):
            offline_build.reusable_guest_directory(self.previous, self.inputs)
        self.previous.update(overlay_unmounted=True, status="compiling")
        with self.assertRaises(ValueError):
            offline_build.reusable_guest_directory(self.previous, self.inputs)

    def test_changed_inputs_cannot_reuse_output(self):
        with self.assertRaises(ValueError):
            offline_build.reusable_guest_directory(self.previous, {"a": "c"})

    def test_changed_source_layout_cannot_reuse_output(self):
        self.previous["source_layout_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            offline_build.reusable_guest_directory(self.previous, self.inputs)

    def test_unrelated_or_traversal_output_rejected(self):
        for output in ("/work/pie-integration/out", "/work/android16-platform/../out"):
            self.previous["output_directory"] = output
            with self.assertRaises(ValueError):
                offline_build.reusable_guest_directory(self.previous, self.inputs)

    def test_unverified_termination_receipt_rejected(self):
        for key in ("container_absent", "termination_verified"):
            for value in (None, False, "true", 1):
                previous = copy.deepcopy(self.previous)
                previous[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    offline_build.reusable_guest_directory(previous, self.inputs)

    def test_container_identity_follows_reused_output(self):
        base = offline_build.reusable_guest_directory(self.previous, self.inputs)
        self.assertEqual(offline_build.container_name(base),
                         "ct1105-a16-platform-run-20261114T020000Z-abcdef")

    def test_native_and_plain_outputs_are_not_interchangeable(self):
        profile = valid_profile(); sha = native_graph.fingerprint(profile)
        with self.assertRaisesRegex(ValueError, 'execution overlays'):
            offline_build.reusable_guest_directory(self.previous, self.inputs, native_frontend_sha256=sha)
        self.previous.update(native_graph_frontend=profile, native_graph_frontend_sha256=sha,
                             host_execution_sha256=native_graph.execution_fingerprint(None, sha))
        with self.assertRaisesRegex(ValueError, 'execution overlays'):
            offline_build.reusable_guest_directory(self.previous, self.inputs)
        self.assertEqual(offline_build.reusable_guest_directory(self.previous, self.inputs, native_frontend_sha256=sha),
                         self.previous['output_directory'][:-4])

    def test_rehashed_changed_native_profile_rejected(self):
        profile = valid_profile(); profile['native_executable'] = '/different/frontend'
        sha = native_graph.fingerprint(profile)
        self.previous.update(native_graph_frontend=profile, native_graph_frontend_sha256=sha)
        with self.assertRaises(ValueError):
            offline_build.reusable_guest_directory(self.previous, self.inputs, native_frontend_sha256=sha)

    def test_forged_composite_execution_digest_rejected(self):
        self.previous['host_execution_sha256'] = 'b' * 64
        with self.assertRaisesRegex(ValueError, 'execution overlays'):
            offline_build.reusable_guest_directory(self.previous, self.inputs)


class OutputOwnershipTests(unittest.TestCase):
    base = "/work/android16-platform/run-20261114T020000Z-abcdef"
    token = "a" * 32

    def test_second_process_cannot_lock_same_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            first = offline_build.acquire_output_lock(self.base, directory)
            path = directory / "run-20261114T020000Z-abcdef.lock"
            script = """import fcntl,sys
with open(sys.argv[1], 'r+') as handle:
    try: fcntl.flock(handle, fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: sys.exit(9)
"""
            try:
                blocked = subprocess.run([sys.executable, "-c", script, str(path)], check=False)
                self.assertEqual(blocked.returncode, 9)
                with self.assertRaisesRegex(RuntimeError, "already in use"):
                    offline_build.acquire_output_lock(self.base, directory)
            finally:
                first.close()
            allowed = subprocess.run([sys.executable, "-c", script, str(path)], check=False)
            self.assertEqual(allowed.returncode, 0)
            self.assertTrue(path.is_file())

    def test_distinct_outputs_have_distinct_locks(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with offline_build.acquire_output_lock(self.base, directory), \
                    offline_build.acquire_output_lock(self.base[:-6] + "123456", directory):
                self.assertEqual(len(list(directory.glob("*.lock"))), 2)

    def test_symlink_lock_is_not_followed(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            target = directory / "untouched"
            target.write_text("preserve")
            (directory / "run-20261114T020000Z-abcdef.lock").symlink_to(target)
            with self.assertRaises(OSError):
                offline_build.acquire_output_lock(self.base, directory)
            self.assertEqual(target.read_text(), "preserve")

    def execute_cleanup_branch(self, owner_value, initially_mounted=True, failed_unmount=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        marker = base / ".overlay-owner"
        if owner_value is not None:
            marker.write_text(owner_value)
        state = {"mounted": initially_mounted}
        output = []
        def run(*args, **kwargs):
            if failed_unmount:
                raise subprocess.CalledProcessError(1, args[0])
            state["mounted"] = False
        runner = mock.Mock(side_effect=run)
        namespace = {"sys": types.SimpleNamespace(argv=["cleanup", str(base), self.token]),
                     "base": base, "re": re, "json": json, "print": output.append,
                     "owner": lambda: marker.read_text() if marker.exists() else None,
                     "mounted": lambda: state["mounted"],
                     "subprocess": types.SimpleNamespace(run=runner)}
        code = offline_build.CLEANUP_OVERLAY[len(offline_build.OVERLAY_STATE):]
        return code, namespace, runner, marker, output

    def test_other_owner_mount_is_preserved(self):
        code, namespace, runner, marker, output = self.execute_cleanup_branch("b" * 32)
        exec(code, namespace)
        runner.assert_not_called()
        self.assertEqual(marker.read_text(), "b" * 32)
        self.assertEqual(json.loads(output[0]), {"overlay_unmounted": False, "cleanup_reason": "overlay_not_owned"})

    def test_unowned_mount_is_preserved(self):
        code, namespace, runner, marker, output = self.execute_cleanup_branch(None)
        exec(code, namespace)
        runner.assert_not_called()
        self.assertFalse(marker.exists())
        self.assertFalse(json.loads(output[0])["overlay_unmounted"])

    def test_owned_mount_is_unmounted_then_owner_removed(self):
        code, namespace, runner, marker, output = self.execute_cleanup_branch(self.token)
        exec(code, namespace)
        runner.assert_called_once_with(["umount", str(marker.parent / "view")], check=True)
        self.assertFalse(marker.exists())
        self.assertTrue(json.loads(output[0])["overlay_unmounted"])

    def test_failed_unmount_retains_owner_marker(self):
        code, namespace, runner, marker, output = self.execute_cleanup_branch(self.token, failed_unmount=True)
        with self.assertRaises(subprocess.CalledProcessError):
            exec(code, namespace)
        self.assertEqual(marker.read_text(), self.token)
        self.assertEqual(output, [])


class ContainerTerminationTests(unittest.TestCase):
    container = "ct1105-a16-platform-run-20261114T020000Z-abcdef"
    base = "/work/android16-platform/run-20261114T020000Z-abcdef"

    def completed(self, code=0, stdout=""):
        return subprocess.CompletedProcess([], code, stdout)

    def test_failed_listing_is_not_absence(self):
        with mock.patch.object(dumpvars, "guest", return_value=self.completed(1)):
            with self.assertRaisesRegex(RuntimeError, "Cannot verify"):
                offline_build.container_absent(self.container)

    def test_malformed_listing_is_not_absence(self):
        with mock.patch.object(dumpvars, "guest", return_value=self.completed(stdout="FATA connection failed\n")):
            with self.assertRaisesRegex(RuntimeError, "Unexpected"):
                offline_build.container_absent(self.container)

    def test_successful_remove_does_not_prove_termination(self):
        replies = [self.completed(), self.completed(stdout=self.container + "\n")]
        with mock.patch.object(dumpvars, "guest", side_effect=replies):
            state = offline_build.stop_and_verify_container(self.container, None, True)
        self.assertFalse(state["container_absent"])
        self.assertFalse(state["termination_verified"])

    def test_auto_removed_container_still_verified_by_listing(self):
        replies = [self.completed(1), self.completed(stdout="unrelated-container\n")]
        with mock.patch.object(dumpvars, "guest", side_effect=replies) as guest:
            state = offline_build.stop_and_verify_container(self.container, None, True)
        self.assertTrue(state["container_absent"])
        self.assertTrue(state["termination_verified"])
        self.assertIn("ps", guest.call_args.args)
        self.assertIn("-a", guest.call_args.args)

    def test_remove_timeout_still_reaps_wrapper_and_checks_absence(self):
        replies = [subprocess.TimeoutExpired(["nerdctl", "rm"], 30), self.completed()]
        with mock.patch.object(dumpvars, "guest", side_effect=replies) as guest, \
                mock.patch.object(offline_build, "reap_process_group", return_value=True) as reap:
            process = mock.Mock()
            state = offline_build.stop_and_verify_container(self.container, process, True)
        reap.assert_called_once_with(process)
        self.assertTrue(state["termination_verified"])
        self.assertIn("ps", guest.call_args.args)
        self.assertEqual(len(state["termination_errors"]), 1)

    def test_failed_absence_query_retries_once(self):
        replies = [self.completed(), self.completed(1), self.completed(), self.completed()]
        with mock.patch.object(dumpvars, "guest", side_effect=replies) as guest:
            state = offline_build.stop_and_verify_container(self.container, None, True)
        self.assertTrue(state["termination_verified"])
        self.assertEqual(guest.call_count, 4)

    def test_repeated_remove_timeouts_keep_termination_unverified(self):
        replies = [subprocess.TimeoutExpired([], 30), self.completed(stdout=self.container + "\n")] * 2
        with mock.patch.object(dumpvars, "guest", side_effect=replies) as guest:
            state = offline_build.stop_and_verify_container(self.container, None, True)
        self.assertFalse(state["termination_verified"])
        self.assertEqual(guest.call_count, 4)

    def test_running_wrapper_escalates_to_process_group_kill(self):
        process = mock.Mock(pid=12345)
        process.poll.side_effect = [None, 0]
        process.wait.side_effect = [subprocess.TimeoutExpired([], 15), subprocess.TimeoutExpired([], 10), 0]
        with mock.patch.object(offline_build.os, "killpg") as killpg:
            self.assertTrue(offline_build.reap_process_group(process))
        self.assertEqual(killpg.call_args_list, [mock.call(12345, signal.SIGTERM), mock.call(12345, signal.SIGKILL)])

    def test_nonterminating_wrapper_keeps_result_unverified(self):
        process = mock.Mock(pid=12345)
        process.poll.return_value = None
        process.wait.side_effect = subprocess.TimeoutExpired([], 10)
        with mock.patch.object(offline_build.os, "killpg") as killpg:
            self.assertFalse(offline_build.reap_process_group(process))
        self.assertEqual(process.wait.call_count, 3)
        self.assertEqual(killpg.call_count, 2)

    def test_before_launch_cleanup_does_not_remove_container(self):
        with mock.patch.object(dumpvars, "guest", return_value=self.completed()) as guest:
            state = offline_build.stop_and_verify_container(self.container, None, False)
        self.assertTrue(state["termination_verified"])
        self.assertEqual(guest.call_count, 1)
        self.assertNotIn("rm", guest.call_args.args)

    def test_live_container_preflight_does_not_query_or_modify_mount(self):
        with mock.patch.object(dumpvars, "guest", return_value=self.completed(stdout=self.container + "\n")) as guest:
            with self.assertRaisesRegex(RuntimeError, "existing container"):
                offline_build.require_unused_guest_directory(self.base, self.container)
        self.assertEqual(guest.call_count, 1)

    def test_existing_mount_or_owner_preflight_is_rejected(self):
        for state in ({"mounted": True, "owner": None}, {"mounted": False, "owner": "b" * 32}):
            replies = [self.completed(), self.completed(stdout=json.dumps(state))]
            with mock.patch.object(dumpvars, "guest", side_effect=replies), self.assertRaisesRegex(RuntimeError, "preserved"):
                offline_build.require_unused_guest_directory(self.base, self.container)

    def test_unmounted_unowned_and_container_free_preflight(self):
        replies = [self.completed(), self.completed(stdout='{"mounted":false,"owner":null}')]
        with mock.patch.object(dumpvars, "guest", side_effect=replies):
            offline_build.require_unused_guest_directory(self.base, self.container)


class StopRequestTests(unittest.TestCase):
    def test_signal_is_deferred_until_safe_checkpoint_and_first_signal_wins(self):
        stop = offline_build.StopRequest()
        stop.receive(signal.SIGTERM, None)
        stop.receive(signal.SIGINT, None)
        with self.assertRaises(offline_build.BuildInterrupted) as raised:
            stop.check()
        self.assertEqual(raised.exception.signum, signal.SIGTERM)

    def test_actual_term_and_int_allow_finally_cleanup(self):
        script = """import json,sys,time
sys.path.insert(0,sys.argv[1])
from offline_build import StopRequest,BuildInterrupted
stop=StopRequest(); stop.install()
print('ready',flush=True)
try:
    while True:
        stop.check()
        time.sleep(.01)
except BuildInterrupted as error:
    print('interrupted='+str(error.signum),flush=True)
finally:
    print('cleanup',flush=True)
    stop.restore()
"""
        for signum in (signal.SIGTERM, signal.SIGINT):
            process = subprocess.Popen([sys.executable, "-c", script, str(Path(offline_build.__file__).parent)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
            try:
                self.assertEqual(process.stdout.readline().strip(), "ready")
                process.send_signal(signum)
                stdout, stderr = process.communicate(timeout=3)
                self.assertEqual(process.returncode, 0, stderr)
                self.assertEqual(stdout.splitlines(), ["interrupted=" + str(int(signum)), "cleanup"])
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=3)


if __name__ == "__main__":
    unittest.main()
