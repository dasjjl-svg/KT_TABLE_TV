"""The installer's choice of the folder for 'USB에 백업': a finished backup is never used again."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1]
HOST = r"""
#include <stdio.h>
#include <unistd.h>
#define USB_DIR "usb"
static char backup_dir[128];
static int fail(const char *text) { printf("%s", text); return -1; }
"""
MAIN = r"""
int main(void) { return backup_folder("1234ABCD") ? 1 : (printf("%s", backup_dir), 0); }
"""


@unittest.skipUnless(shutil.which("cc"), "requires a C compiler")
class BackupFolderTest(unittest.TestCase):
    def test_folder(self):
        source = (HERE / "installer.c").read_text(encoding="utf-8")
        start = source.index("static int backup_folder(")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "host.c").write_text(HOST + source[start:source.index("static int backup_run(", start)] + MAIN, encoding="utf-8")
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "host.c", "-o", "host"], cwd=tmp, check=True)

            def folder(code=0):
                done = subprocess.run(["./host"], cwd=tmp, capture_output=True, text=True)
                self.assertEqual(done.returncode, code)
                return done.stdout

            first = tmp / "usb/ct1105-backup-1234ABCD"
            self.assertEqual(folder(), "usb/ct1105-backup-1234ABCD")
            first.mkdir(parents=True)
            (first / "manifest.new").write_text("interrupted")
            self.assertEqual(folder(), "usb/ct1105-backup-1234ABCD")
            (first / "manifest.txt").write_text("finished")
            for n in range(2, 100):
                self.assertEqual(folder(), f"usb/ct1105-backup-1234ABCD-{n}")
                (tmp / f"usb/ct1105-backup-1234ABCD-{n}").mkdir()
                (tmp / f"usb/ct1105-backup-1234ABCD-{n}/manifest.txt").write_text("finished")
            self.assertIn("너무 많습니다", folder(1))


if __name__ == "__main__":
    unittest.main()
