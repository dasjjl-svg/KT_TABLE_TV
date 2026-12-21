import gzip
import importlib.util
import io
from pathlib import Path
import stat
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("lineage_oneclick", ROOT / "scripts/lineage_oneclick.py")
ONECLICK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ONECLICK)

BC_SPEC = importlib.util.spec_from_file_location(
    "bc_mod_test", ROOT / "hardware/lineage-port/targets/android-16-tv/host/build_liveusb_candidate.py"
)
BC_MOD = importlib.util.module_from_spec(BC_SPEC)
BC_SPEC.loader.exec_module(BC_MOD)

HW_SPEC = importlib.util.spec_from_file_location(
    "hw_mod_test", ROOT / "hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/prepare_hw_boot.py"
)
HW_MOD = importlib.util.module_from_spec(HW_SPEC)
HW_SPEC.loader.exec_module(HW_MOD)


class LineageOneClickTests(unittest.TestCase):
    def test_parse_sha256_text(self):
        digest = "a" * 64
        self.assertEqual(ONECLICK.parse_sha256_text(f"{digest}  SmartFactory.apk\n"), digest)
        with self.assertRaises(ValueError):
            ONECLICK.parse_sha256_text("not-a-sha256")

    def test_inject_into_ramdisk_pure_python_gzip(self):
        base_entries = [
            ("dev", [1, stat.S_IFDIR | 0o755, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0], b""),
            ("init", [2, stat.S_IFREG | 0o750, 0, 0, 1, 0, 4, 0, 0, 0, 0, 0, 0], b"INIT"),
            ("TRAILER!!!", [0] * 13, b""),
        ]
        raw_cpio = BC_MOD.write_cpio(base_entries)
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6, mtime=0) as gz:
            gz.write(raw_cpio)
        base_rd = HW_MOD.append_bootconfig(buf.getvalue(), 'androidboot.hardware = "bigfish"\n')

        injected = ONECLICK.inject_into_ramdisk(
            base_rd,
            {
                "adb_keys": (0o640, b"ssh-rsa EXAMPLEKEY\n"),
                "lib/firmware/ath10k/QCA6174/hw3.0/board.bin": (0o644, b"\x55" * 8124),
            },
            BC_MOD,
        )
        self.assertEqual(injected[:2], b"\x1f\x8b")
        entries, cfg = BC_MOD.split_ramdisk(injected)
        by_name = {n: body for n, _, body in entries}
        self.assertIn('androidboot.hardware = "bigfish"', cfg.decode("utf-8"))
        self.assertEqual(by_name["init"], b"INIT")
        self.assertEqual(by_name["adb_keys"], b"ssh-rsa EXAMPLEKEY\n")
        self.assertEqual(len(by_name["lib/firmware/ath10k/QCA6174/hw3.0/board.bin"]), 8124)
        self.assertIn("lib/firmware/ath10k/QCA6174/hw3.0", by_name)

    def test_verify_and_import_stock_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "usb_drive" / "CT1105_STOCK_INPUTS"
            src.mkdir(parents=True)
            fb = b"Hisilicon_ADVCA_ImgHead_MagicNum" + b"\x00" * (300032 - 32)
            bl = b"\x11" * 36904
            (src / "fastboot.bin").write_bytes(fb)
            (src / "bl31.bin").write_bytes(bl)
            dst = Path(td) / "runtime" / "stock-inputs"
            info = ONECLICK.import_or_extract_stock_inputs(src.parent, dst)
            self.assertEqual(info["fastboot_bytes"], 300032)
            self.assertEqual(info["bl31_bytes"], 36904)
            self.assertTrue((dst / "boot.bin").is_file())
            self.assertEqual((dst / "bootargs.bin").stat().st_size, 65536)


if __name__ == "__main__":
    unittest.main()
