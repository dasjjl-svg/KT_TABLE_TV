#!/usr/bin/env python3
"""Host unit tests for ct1105_rtk_ctl (RTD2313E DDC/CI scaler CLI) and KT IR keylayout."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
CTL_SRC = HERE / "tools" / "ct1105_rtk_ctl.c"
KL_FILE = HERE / "keylayout" / "Vendor_0001_Product_0001_Version_0100.kl"
RC_SRC = HERE / "drivers" / "rc-kt-ct1105.c"


class Ct1105RtkCtlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.bin_path = Path(cls._tmp.name) / "ct1105_rtk_ctl"
        subprocess.run(
            ["cc", "-O2", "-Wall", "-Wextra", "-Werror", str(CTL_SRC), "-o", str(cls.bin_path)],
            check=True,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def run_ctl(self, *args: str) -> tuple[subprocess.CompletedProcess[str], str]:
        log_path = Path(self._tmp.name) / "mock.log"
        log_path.unlink(missing_ok=True)
        res = subprocess.run(
            [str(self.bin_path), "--mock-log", str(log_path), *args],
            text=True,
            capture_output=True,
        )
        log = log_path.read_text() if log_path.exists() else ""
        return res, log

    def test_lcdpower_off_matches_stock_kernel_packet(self) -> None:
        # Stock LCD_BackLight_Off (@0xa05a6ed0) writes subaddr 0x51 + 84 03 e1 00 00,
        # and stock rtk_ctl (@0xe48) sets checksum = 0x87 ^ 0xe1 ^ 0x00 ^ 0x00 = 0x66.
        res, log = self.run_ctl("lcdpower", "0")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("WRITE bus=3 addr=0x37 pkt=51 84 03 e1 00 00 66", log)

    def test_tsppower_on_packet_and_checksum(self) -> None:
        # chk = 0x6e ^ 0x51 ^ 0x84 ^ 0x03 ^ 0xe0 ^ 0x00 ^ 0x01 = 0x66
        res, log = self.run_ctl("tsppower", "1")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("WRITE bus=3 addr=0x37 pkt=51 84 03 e0 00 01 66", log)

    def test_backlight_awake_minimum_clamped_fail_open(self) -> None:
        # Without --allow-zero, backlight 0 and backlight 5 clamp to 34 (0x22 -> 1% duty)
        for raw in ("0", "5", "33"):
            res, log = self.run_ctl("backlight", raw)
            self.assertEqual(res.returncode, 0, res.stderr)
            # chk = 0x87 ^ 0x10 ^ 0x00 ^ 0x22 = 0xb5
            self.assertIn("WRITE bus=3 addr=0x37 pkt=51 84 03 10 00 22 b5", log)
            self.assertIn("BACKLIGHT_PWM=34 PERCENT=1", res.stdout)

    def test_backlight_sleep_zero_requires_explicit_flag(self) -> None:
        res, log = self.run_ctl("--allow-zero", "backlight", "0")
        self.assertEqual(res.returncode, 0, res.stderr)
        # chk = 0x87 ^ 0x10 ^ 0x00 ^ 0x00 = 0x97
        self.assertIn("WRITE bus=3 addr=0x37 pkt=51 84 03 10 00 00 97", log)
        self.assertIn("BACKLIGHT_PWM=0 PERCENT=0", res.stdout)

    def test_backlight_stock_default_max_185(self) -> None:
        res, log = self.run_ctl("backlight", "185")
        self.assertEqual(res.returncode, 0, res.stderr)
        # 185 = 0xb9, chk = 0x87 ^ 0x10 ^ 0x00 ^ 0xb9 = 0x2e, lut[185] = 68%
        self.assertIn("WRITE bus=3 addr=0x37 pkt=51 84 03 10 00 b9 2e", log)
        self.assertIn("BACKLIGHT_PWM=185 PERCENT=68", res.stdout)

    def test_keylayout_covers_all_rc_kt_ct1105_linux_keys(self) -> None:
        # Linux input-event-codes.h values emitted by drivers/rc-kt-ct1105.c
        linux_codes = {
            "KEY_POWER": 116, "KEY_SLEEP": 142, "KEY_UP": 103, "KEY_DOWN": 108,
            "KEY_LEFT": 105, "KEY_RIGHT": 106, "KEY_OK": 352, "KEY_BACK": 158,
            "KEY_EXIT": 174, "KEY_HOME": 102, "KEY_MENU": 139, "KEY_MUTE": 113,
            "KEY_VOLUMEUP": 115, "KEY_VOLUMEDOWN": 114, "KEY_CHANNELUP": 402,
            "KEY_CHANNELDOWN": 403, "KEY_1": 2, "KEY_2": 3, "KEY_3": 4, "KEY_4": 5,
            "KEY_5": 6, "KEY_6": 7, "KEY_7": 8, "KEY_8": 9, "KEY_9": 10, "KEY_0": 11,
            "KEY_NUMERIC_STAR": 522, "KEY_NUMERIC_POUND": 523, "KEY_BACKSPACE": 14,
            "KEY_HANGEUL": 122, "KEY_PLAYPAUSE": 164, "KEY_STOPCD": 166,
            "KEY_FASTFORWARD": 208, "KEY_REWIND": 168, "KEY_RED": 398,
            "KEY_GREEN": 399, "KEY_YELLOW": 400, "KEY_BLUE": 401, "KEY_EPG": 365,
            "KEY_SEARCH": 217, "KEY_VOICECOMMAND": 582, "KEY_VOICEMAIL": 428,
            "KEY_BLUETOOTH": 237, "KEY_F2": 60, "KEY_F3": 61, "KEY_F4": 62,
            "KEY_F5": 63, "KEY_F6": 64, "KEY_F7": 65, "KEY_F8": 66, "KEY_F11": 87,
            "KEY_WWW": 150, "KEY_PHONE": 169, "KEY_MEDIA": 226,
            "BTN_0": 256, "BTN_1": 257, "BTN_2": 258, "BTN_3": 259,
            "BTN_4": 260, "BTN_9": 265, "BTN_TR": 311, "BTN_TR2": 313,
        }
        rc_syms = set(re.findall(r"\{\s*0x[0-9a-fA-F]+\s*,\s*([A-Z0-9_]+)\s*\}", RC_SRC.read_text()))
        self.assertEqual(rc_syms, set(linux_codes.keys()))

        kl_codes = {
            int(m.group(1))
            for m in re.finditer(r"^key\s+(\d+)\s+\S+", KL_FILE.read_text(), re.M)
        }
        missing = {sym: code for sym, code in linux_codes.items() if code not in kl_codes}
        self.assertEqual(missing, {})


if __name__ == "__main__":
    unittest.main()
