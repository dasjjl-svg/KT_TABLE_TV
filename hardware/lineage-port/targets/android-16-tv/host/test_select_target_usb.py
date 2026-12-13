#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for fail-closed USB selector, flash_*.command env handling, and usb2hs launcher paths."""

from __future__ import annotations

import importlib.util
import io
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
TARGET_ROOT = HERE.parent
LAUNCHER_PATH = TARGET_ROOT / "launcher/uart_usb_coldboot_usb2hs.py"


def load_selector():
    spec = importlib.util.spec_from_file_location("select_target_usb", HERE / "select_target_usb.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    import sys
    sys.modules["select_target_usb"] = mod
    spec.loader.exec_module(mod)
    return mod


class SelectTargetUsbTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sel = load_selector()

    def _personal_backup_32gb_usb(self, bsd: str = "disk4"):
        return self.sel.UsbDiskCandidate(
            bsd_name=bsd,
            device_node=f"/dev/{bsd}",
            total_size=31_500_000_000,
            bus_protocol="USB",
            internal=False,
            removable=True,
            virtual_or_image=False,
            media_name="ProductCode",
            whole_content="FDisk_partition_scheme",
            usb_vid=0x0781,
            usb_pid=0x5583,
            usb_vendor_name="SanDisk",
            usb_product_name="Ultra Backup",
            usb_serial="BACKUP0001",
            mbr_disk_id=0x12345678,
            partitions=[
                self.sel.PartitionSummary(
                    bsd_name=f"{bsd}s1",
                    content="Windows_NTFS",
                    volume_name="PersonalBackup",
                    size=31_490_000_000,
                    mount_point="/mnt/PersonalBackup",
                )
            ],
        )

    def _provisioned_ct1105_usb(self, bsd: str = "disk5"):
        return self.sel.UsbDiskCandidate(
            bsd_name=bsd,
            device_node=f"/dev/{bsd}",
            total_size=31_500_000_000,
            bus_protocol="USB",
            internal=False,
            removable=True,
            virtual_or_image=False,
            media_name="ProductCode",
            whole_content="FDisk_partition_scheme",
            usb_vid=0x090C,
            usb_pid=0x1000,
            usb_vendor_name="SMI",
            usb_product_name="USB DISK",
            usb_serial="CT1105LIVE01",
            mbr_disk_id=None,
            partitions=[
                self.sel.PartitionSummary(f"{bsd}s1", "DOS_FAT_32", "CT1105BOOT", 262144 * 512, ""),
                self.sel.PartitionSummary(f"{bsd}s2", "Linux", "", 1638400 * 512, ""),
                self.sel.PartitionSummary(f"{bsd}s3", "Linux", "", 131072 * 512, ""),
                self.sel.PartitionSummary(f"{bsd}s4", "Linux", "", 4194304 * 512, ""),
            ],
        )

    def test_rejects_personal_32gb_backup_usb_on_auto_select(self) -> None:
        backup_usb = self._personal_backup_32gb_usb("disk4")
        self.assertFalse(backup_usb.is_ct1105_liveusb)
        err = io.StringIO()
        with self.assertRaises(ValueError):
            self.sel.select_usb_disk(
                [backup_usb],
                interactive=True,
                prompt_fn=lambda _: "ERASE disk4",
                err_out=err,
            )
        self.assertIn("단순 용량(29~34GB)만으로는 절대 자동 선택하지 않습니다", err.getvalue())

    def test_rejects_personal_usb_even_with_explicit_disk_unless_allow_new_usb(self) -> None:
        backup_usb = self._personal_backup_32gb_usb("disk4")
        err = io.StringIO()
        with self.assertRaises(ValueError):
            self.sel.select_usb_disk(
                [backup_usb],
                requested_disk="/dev/disk4",
                allow_new_usb=False,
                interactive=True,
                prompt_fn=lambda _: "INITIALIZE disk4",
                err_out=err,
            )
        self.assertIn("--allow-new-usb", err.getvalue())

    def test_allows_new_usb_only_with_explicit_disk_flag_and_exact_initialize_prompt(self) -> None:
        blank_usb = self._personal_backup_32gb_usb("disk4")
        err = io.StringIO()
        # Wrong confirmation phrase must fail
        with self.assertRaises(ValueError):
            self.sel.select_usb_disk(
                [blank_usb],
                requested_disk="/dev/disk4",
                allow_new_usb=True,
                interactive=True,
                prompt_fn=lambda _: "ERASE disk4",
                err_out=err,
            )
        # Exact 'INITIALIZE disk4' succeeds
        chosen = self.sel.select_usb_disk(
            [blank_usb],
            requested_disk="/dev/disk4",
            allow_new_usb=True,
            interactive=True,
            prompt_fn=lambda _: "INITIALIZE disk4",
            err_out=err,
        )
        self.assertEqual(chosen.device_node, "/dev/disk4")

    def test_blocks_protected_workspace_and_apple_apfs_disks(self) -> None:
        apfs_usb = self._personal_backup_32gb_usb("disk6")
        apfs_usb.partitions[0].content = "Apple_APFS"
        err = io.StringIO()
        with self.assertRaises(ValueError):
            self.sel.select_usb_disk(
                [apfs_usb],
                requested_disk="/dev/disk6",
                allow_new_usb=True,
                allow_apple_fs=False,
                interactive=True,
                prompt_fn=lambda _: "INITIALIZE disk6",
                err_out=err,
            )
        self.assertIn("APFS/HFS+", err.getvalue())

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td).resolve()
            work_usb = self._provisioned_ct1105_usb("disk7")
            work_usb.partitions[0].mount_point = str(td_path)
            with self.assertRaises(ValueError):
                self.sel.select_usb_disk(
                    [work_usb],
                    requested_disk="/dev/disk7",
                    interactive=True,
                    prompt_fn=lambda _: "ERASE disk7",
                    protected_paths=[td_path / "subdir"],
                    err_out=err,
                )

    def test_provisioned_ct1105_usb_requires_interactive_or_explicit_confirm(self) -> None:
        live_usb = self._provisioned_ct1105_usb("disk5")
        backup_usb = self._personal_backup_32gb_usb("disk4")
        self.assertTrue(live_usb.is_ct1105_liveusb)
        err = io.StringIO()
        # Non-interactive without --confirm-erase must fail even for CT1105BOOT USB!
        with self.assertRaises(ValueError):
            self.sel.select_usb_disk([backup_usb, live_usb], interactive=False, err_out=err)
        # Interactive with both personal backup USB and CT1105 Live-USB picks ONLY CT1105 Live-USB after 'ERASE disk5'
        chosen = self.sel.select_usb_disk(
            [backup_usb, live_usb],
            interactive=True,
            prompt_fn=lambda _: "ERASE disk5",
            err_out=err,
        )
        self.assertEqual(chosen.device_node, "/dev/disk5")

    def test_discover_usb_candidates_parses_plist_and_ioreg(self) -> None:
        list_pl = {
            "WholeDisks": ["disk4"],
            "AllDisksAndPartitions": [
                {
                    "DeviceIdentifier": "disk4",
                    "Partitions": [
                        {
                            "DeviceIdentifier": "disk4s1",
                            "Content": "ExFAT",
                            "VolumeName": "Backup32G",
                            "Size": 31_000_000_000,
                            "MountPoint": "/mnt/Backup32G",
                        }
                    ],
                }
            ],
        }
        info_pl = {
            "Internal": False,
            "Removable": True,
            "BusProtocol": "USB",
            "TotalSize": 31_500_000_000,
            "MediaName": "ProductCode",
            "Content": "FDisk_partition_scheme",
        }
        ioreg_pl = [
            {
                "idVendor": 0x0781,
                "idProduct": 0x5583,
                "kUSBVendorString": "SanDisk",
                "kUSBProductString": "Ultra",
                "kUSBSerialNumberString": "SER123456",
                "IORegistryEntryChildren": [{"BSD Name": "disk4"}],
            }
        ]

        def fake_cmd(cmd: list[str]) -> bytes:
            if cmd[:2] == ["diskutil", "list"]:
                return plistlib.dumps(list_pl)
            if cmd[:2] == ["diskutil", "info"]:
                return plistlib.dumps(info_pl)
            if cmd[0] == "ioreg":
                return plistlib.dumps(ioreg_pl)
            raise AssertionError(f"Unexpected command: {cmd}")

        cands = self.sel.discover_usb_candidates(run_cmd=fake_cmd, mbr_reader=lambda _: None)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].vid_pid_str, "0781:5583")
        self.assertFalse(cands[0].is_ct1105_liveusb)

    def test_flash_command_scripts_work_without_project_root_env(self) -> None:
        clean_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/tmp"}
        for name in ("flash_full_v6_usb.command", "flash_vdp_c2_v7_usb.command"):
            script = HERE / name
            if not script.is_file():
                continue
            chk = subprocess.run(["/bin/bash", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stderr)
            # Run without PROJECT_ROOT against a nonexistent candidate dir: must NOT fail with 'PROJECT_ROOT: unbound variable'
            proc = subprocess.run(
                ["/bin/bash", str(script), "--candidate-dir", "/nonexistent/cand"],
                env=clean_env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn("unbound variable", proc.stderr)
            self.assertIn("후보 이미지 또는 매니페스트를 찾을 수 없습니다", proc.stderr)

    def test_usb2hs_launcher_resolves_colocated_base_and_manifest(self) -> None:
        if not LAUNCHER_PATH.is_file():
            self.skipTest("launcher/uart_usb_coldboot_usb2hs.py not present")
        txt = LAUNCHER_PATH.read_text(encoding="utf-8")
        # Verify helper functions in isolated namespace using temporary candidate layout
        with tempfile.TemporaryDirectory() as td:
            cand = Path(td) / "candidate-20261130-full-v6"
            cand.mkdir()
            (cand / "uart_usb_coldboot.py").write_text(
                "def validate_command(c): pass\n"
                "def prepare_usb_handoff(*a, **k): pass\n"
                "def main(): return 0\n",
                encoding="utf-8",
            )
            (cand / "LAUNCH_MANIFEST.json").write_text('{"schema": 1}\n', encoding="utf-8")
            (cand / "LAUNCH_MANIFEST_PANFROST.json").write_text('{"schema": 1}\n', encoding="utf-8")
            launcher_copy = cand / "uart_usb_coldboot_usb2hs.py"
            launcher_copy.write_text(txt, encoding="utf-8")

            spec = importlib.util.spec_from_file_location("usb2hs_cand_test", launcher_copy)
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            self.assertEqual(mod.BASE_DIR, cand.resolve())
            self.assertEqual(
                mod.resolve_default_manifest(["--selftest"], cand),
                (cand / "LAUNCH_MANIFEST.json").resolve(),
            )
            self.assertEqual(
                mod.resolve_default_manifest(["--selftest", "--image", "recovery-panfrost.img"], cand),
                (cand / "LAUNCH_MANIFEST_PANFROST.json").resolve(),
            )
            self.assertIsNone(
                mod.resolve_default_manifest(
                    ["--payload-manifest", "/tmp/custom.json"], cand
                )
            )


if __name__ == "__main__":
    unittest.main()
