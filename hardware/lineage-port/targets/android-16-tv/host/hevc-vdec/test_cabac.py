"""Offline configuration checks. No board data is included."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from cabac import make_header


class CabacBuildInput(unittest.TestCase):
    def test_default_software_only(self):
        header = make_header("", "")
        self.assertIn("#define CT1105_HAS_HEVC_MN 0", header)
        self.assertNotIn("cabac_mn[]", header)

    def test_incomplete_input(self):
        for name, checksum in (("missing", ""), ("", "a" * 64), ("missing", "invalid")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                make_header(name, checksum)

    def test_reject_invalid_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid"
            for data in (bytes(1023), bytes(1024), bytes(1025), bytes([1]) * 1024):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    make_header(path, hashlib.sha256(data).hexdigest())
            with self.assertRaisesRegex(ValueError, "checksum"):
                make_header(path, "a" * 64)


if __name__ == "__main__":
    unittest.main()
