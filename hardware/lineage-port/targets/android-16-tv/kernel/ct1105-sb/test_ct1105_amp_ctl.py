#!/usr/bin/env python3
"""Unit tests for manual CT1105 amplifier control."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
CTL_C = HERE / "tools" / "ct1105_amp_ctl.c"
AMP_CORE_C = HERE.parent / "experimental-aiao-amp" / "amp_core.c"


class Ct1105AmpCtlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cc = shutil.which("clang") or shutil.which("cc") or shutil.which("gcc")
        if not cc or not AMP_CORE_C.is_file():
            raise unittest.SkipTest("C compiler or amp_core.c unavailable")
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.bin_path = Path(cls._tmpdir.name) / "ct1105_amp_ctl"
        subprocess.run(
            [cc, "-O2", "-Wall", "-Wextra", "-Werror", str(CTL_C), str(AMP_CORE_C), "-o", str(cls.bin_path)],
            check=True,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def run_ctl(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(self.bin_path), *args], capture_output=True, text=True)

    def test_probe_rx_reads_single_documented_status_register(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            trace = Path(td) / "trace.txt"
            res = self.run_ctl("probe-rx", "--mock-trace", str(trace), "--mock-rx-status", "0x14")
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["ready_bit4"])
            self.assertEqual(payload["value"], "0x14")
            self.assertEqual(trace.read_text().splitlines(), ["READ 0x10 0x01 -> 0x14"])

    def test_prepare_muted_analog_ends_with_soft_mute_0e_0f(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            trace = Path(td) / "trace.txt"
            res = self.run_ctl("prepare-muted", "--profile", "analog", "--mock-trace", str(trace))
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["successful_writes"], 18)
            self.assertEqual(payload["soft_mute_completed"], 1)
            lines = trace.read_text().splitlines()
            self.assertEqual(lines[0], "ROUTE 0")
            self.assertEqual(lines[-1], "WRITE 0x3e 0x0e 0x0f")

    def test_prepare_muted_digital_polls_receiver_and_fails_closed_if_unready(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            trace_ok = Path(td) / "ok.txt"
            res_ok = self.run_ctl(
                "prepare-muted", "--profile", "digital", "--mock-trace", str(trace_ok), "--mock-rx-status", "0x10"
            )
            self.assertEqual(res_ok.returncode, 0)
            p_ok = json.loads(res_ok.stdout)
            self.assertEqual(p_ok["successful_writes"], 35)
            self.assertEqual(p_ok["soft_mute_completed"], 1)
            self.assertEqual(trace_ok.read_text().splitlines()[-1], "WRITE 0x3e 0x0e 0x0f")

            trace_fail = Path(td) / "fail.txt"
            res_fail = self.run_ctl(
                "prepare-muted", "--profile", "digital", "--mock-trace", str(trace_fail), "--mock-rx-status", "0x00"
            )
            self.assertNotEqual(res_fail.returncode, 0)
            p_fail = json.loads(res_fail.stdout)
            self.assertFalse(p_fail["ok"])
            self.assertEqual(p_fail["successful_writes"], 0)
            self.assertEqual(p_fail["receiver_reads"], 11)

    def test_off_writes_four_power_down_commands_and_unmute_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            trace = Path(td) / "off.txt"
            res = self.run_ctl("off", "--mock-trace", str(trace))
            self.assertEqual(res.returncode, 0)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["successful_writes"], 4)
            self.assertEqual(payload["off_completed"], 1)
            self.assertEqual(
                trace.read_text().splitlines(),
                [
                    "ROUTE 0",
                    "WRITE 0x3e 0x0e 0xaf",
                    "WRITE 0x3e 0x10 0x00",
                    "WRITE 0x3e 0x00 0x00",
                    "WRITE 0x3e 0xa8 0x00",
                ],
            )
            bad = self.run_ctl("unmute")
            self.assertNotEqual(bad.returncode, 0)


    def test_speaker_lifecycle_checks_route_and_both_readbacks(self):
        with tempfile.TemporaryDirectory() as td:
            trace = Path(td) / "speaker.txt"
            res = self.run_ctl("speaker-on", "--seconds", "3", "--mock-trace", str(trace))
            self.assertEqual(res.returncode, 0, res.stderr)
            enabled, closed = map(json.loads, res.stdout.splitlines())
            self.assertEqual(enabled["state"], "enabled")
            self.assertTrue(closed["off_verified"])
            lines = trace.read_text().splitlines()
            self.assertEqual(lines[:6], [
                "ACQUIRE I2C3 GPIO7.6", "READ 0x3e 0x0e -> 0xaf", "READ 0x3e 0x10 -> 0x00",
                "WRITE 0x3e 0x0e 0x0f", "READ 0x3e 0x0e -> 0x0f", "ANALOG LOW VERIFIED",
            ])
            self.assertEqual(lines[23:28], [
                "WRITE 0x3e 0x0e 0x0f", "READ 0x3e 0x0e -> 0x0f", "READ 0x3e 0x10 -> 0x10",
                "WRITE 0x3e 0x0e 0x30", "READ 0x3e 0x0e -> 0x30",
            ])
            self.assertEqual(lines[-2:], ["READ 0x3e 0x0e -> 0xaf", "READ 0x3e 0x10 -> 0x00"])
            self.assertFalse(any(line.startswith(("READ 0x10", "WRITE 0x10")) for line in lines))

    def test_speaker_rollback_at_every_enable_io(self):
        with tempfile.TemporaryDirectory() as td:
            trace = Path(td) / "speaker.txt"
            for index in range(26):
                with self.subTest(io=index):
                    res = self.run_ctl("speaker-on", "--mock-trace", str(trace), "--mock-fail-at", str(index))
                    self.assertNotEqual(res.returncode, 0)
                    self.assertNotIn('"state":"enabled"', res.stdout)
                    if index < 2:
                        self.assertNotIn("WRITE", trace.read_text())
                    else:
                        self.assertTrue(json.loads(res.stdout)["off_verified"])
            failed = self.run_ctl("speaker-on", "--mock-trace", str(trace), "--mock-fail-after", "23")
            self.assertNotEqual(failed.returncode, 0)
            self.assertFalse(json.loads(failed.stdout)["off_verified"])

    def test_transient_shutdown_failures_return_to_verified_off(self):
        with tempfile.TemporaryDirectory() as td:
            trace = Path(td) / "off.txt"
            for index in range(8):
                with self.subTest(io=index):
                    res = self.run_ctl("speaker-off", "--mock-trace", str(trace), "--mock-fail-at", str(index))
                    self.assertEqual(res.returncode, 0, res.stderr)
                    self.assertTrue(json.loads(res.stdout)["off_verified"])

    def test_speaker_off_and_argument_limits(self):
        with tempfile.TemporaryDirectory() as td:
            trace = Path(td) / "speaker.txt"
            res = self.run_ctl("speaker-off", "--mock-trace", str(trace))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(json.loads(res.stdout)["off_verified"])
            self.assertNotIn("WRITE 0x3e 0x0e 0x30", trace.read_text())
            for options in (["--bus", "2"], ["--profile", "digital"], ["--seconds", "0"], ["--seconds", "abc"]):
                self.assertNotEqual(self.run_ctl("speaker-on", "--mock-trace", str(trace), *options).returncode, 0)

if __name__ == "__main__":
    unittest.main()
