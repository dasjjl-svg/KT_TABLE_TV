"""The installer boot image keeps the base kernel and ramdisk and adds the installer behind them."""
import gzip
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import make_boot_image as boot  # noqa: E402

ELF = b"\x7fELF" + bytes(14) + b"\xb7\x00"


def entries(archive):
    found, at = {}, 0
    while True:
        field = [int(archive[at + 6 + 8 * i:at + 14 + 8 * i], 16) for i in range(13)]
        name = archive[at + 110:at + 109 + field[11]].decode()
        data = boot.pad(at + 110 + field[11], 4)
        if name == "TRAILER!!!":
            return found
        found[name] = field[1], archive[data:data + field[6]]
        at = boot.pad(data + field[6], 4)


class BootImageTest(unittest.TestCase):
    config = b'androidboot.hardware = "bigfish"\n\0\0\0'
    old = b"\x28\xb5\x2f\xfd" + b"the ramdisk of the system"

    def base(self, config_sum=None):
        ramdisk = self.old + self.config + struct.pack(
            "<II", len(self.config), sum(self.config) if config_sum is None else config_sum) + boot.BOOTCONFIG_MAGIC
        kernel = bytes(range(200)) + struct.pack(">I", 0x9800000) + bytes(12) + struct.pack(">I", 0x9800000 + len(ramdisk))
        header = struct.pack("<8s10I", b"ANDROID!", len(kernel), 0x7000000, len(ramdisk), 0x9800000, 0, 0, 0, boot.PAGE, 0, 0)
        return header.ljust(boot.PAGE, b"\0") + kernel.ljust(boot.PAGE, b"\0") + ramdisk.ljust(boot.PAGE, b"\0")

    def make(self, base, installer=ELF + b"installer", extra=()):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "base").write_bytes(base)
            (tmp / "init").write_bytes(installer)
            arguments = []
            for number, (path, data) in enumerate(extra):
                (tmp / str(number)).write_bytes(data)
                arguments.append(f"{path}={tmp / str(number)}")
            done = subprocess.run([sys.executable, "-B", HERE / "make_boot_image.py", tmp / "base", tmp / "init", tmp / "out",
                                   *arguments], capture_output=True, text=True)
            return (tmp / "out").read_bytes() if done.returncode == 0 else done.stderr

    def test_image(self):
        base = self.base()
        image = self.make(base, extra=[("/ct1105/run-lineage", ELF + b"1"), ("/ct1105/run-ha", ELF + b"2")])
        ksize, _, rsize, address = struct.unpack_from("<4I", image, 8)
        kernel, ramdisk = image[boot.PAGE:boot.PAGE + ksize], image[2 * boot.PAGE:2 * boot.PAGE + rsize]
        self.assertEqual(kernel[:-4], base[boot.PAGE:boot.PAGE + ksize - 4])
        self.assertEqual(struct.unpack(">I", kernel[-4:])[0], address + rsize)
        self.assertTrue(ramdisk.startswith(self.old))
        size, total = struct.unpack_from("<II", ramdisk, rsize - 20)
        self.assertEqual(ramdisk[rsize - 20 - size:rsize - 20], self.config)
        self.assertEqual((total, ramdisk[-12:]), (sum(self.config), boot.BOOTCONFIG_MAGIC))
        files = entries(gzip.decompress(ramdisk[len(self.old):rsize - 20 - size]))
        self.assertEqual(files["init"], (0o100755, ELF + b"installer"))
        self.assertEqual(files["ct1105/run-lineage"], (0o100755, ELF + b"1"))
        self.assertEqual(files["ct1105/run-ha"], (0o100755, ELF + b"2"))
        self.assertEqual({n for n, (mode, _) in files.items() if mode == 0o040755}, {"dev", "proc", "sys", "usb", "ct1105"})
        names = list(files)
        self.assertLess(names.index("ct1105"), names.index("ct1105/run-lineage"))
        digest = hashlib.sha1()
        for part in (kernel, ramdisk):
            digest.update(part + struct.pack("<I", len(part)))
        digest.update(bytes(4))
        self.assertEqual(image[576:596], digest.digest())
        self.assertEqual(image, self.make(base, extra=[("/ct1105/run-lineage", ELF + b"1"), ("/ct1105/run-ha", ELF + b"2")]))

    def test_bad_input(self):
        self.assertIn("bootconfig checksum", self.make(self.base(config_sum=1)))
        self.assertIn("not an AArch64 ELF", self.make(self.base(), installer=b"#!/bin/sh"))
        self.assertIn("bad path", self.make(self.base(), extra=[("/../init", b"x")]))
        self.assertIn("not an Android boot image", self.make(bytes(100)))


if __name__ == "__main__":
    unittest.main()
