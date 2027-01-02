"""Build small synthetic install files and release pins. No real image is needed."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
MAKE_PAYLOAD = ROOT / "hardware/usb-installer/make_payload.py"
SPEC = importlib.util.spec_from_file_location("make_pins", ROOT / "tools/usb-oneclick/make_pins.py")
PINS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PINS)
PAGE, BL31, BL31_BYTES, MIB = 16384, 16520, 36904, 1 << 20


def boot_image(kernel=60000, ramdisk=5000, page=PAGE, version=0, tail=0):
    """Android boot image v0 with data everywhere but in the BL31 range."""
    def part(size):
        return (b"\x5a" * size).ljust((size + page - 1) // page * page, b"\0")
    head = b"ANDROID!" + struct.pack("<9I", kernel, 0, ramdisk, 0, 0, 0, 0, page, version)
    image = bytearray(head.ljust(page, b"\0") + part(kernel) + part(ramdisk) + bytes(tail))
    image[BL31:BL31 + BL31_BYTES] = bytes(BL31_BYTES)
    return image


class UsbPayloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        system = bytearray(9 * MIB)
        struct.pack_into("<I", system, 1024, 0xE0F5E1E2)
        env = b"bootcmd=mmc read 0 0 0 0\0".ljust(0xFFFC, b"\0")
        self.files = {"system": system, "boot": boot_image(),
                      "env": struct.pack("<I", zlib.crc32(env)) + env, "pack": b"CT1105PACK1 cache"}

    def build(self, *extra, bw=None):
        for name, data in self.files.items():
            (self.root / name).write_bytes(data)
        if bw is not None:
            (self.root / "bw").write_bytes(bw)
        out = self.root / "out"
        (out / "manifest.txt").unlink(missing_ok=True)
        base = [str(self.root / n) for n in ("system", "boot", "env")]
        result = subprocess.run([sys.executable, str(MAKE_PAYLOAD), *base, str(out),
                                 *(e.replace("@", str(self.root) + "/") for e in extra)],
                                capture_output=True, text=True)
        if result.returncode:
            self.assertFalse((out / "manifest.txt").exists())
            raise ValueError(result.stderr)
        lines = (out / "manifest.txt").read_text().splitlines()
        self.assertEqual(lines[0], "# sha256, bytes, file, partition")
        for line in lines[1:]:
            sha, size, name, _ = line.split()
            data = (out / name).read_bytes()
            self.assertEqual((hashlib.sha256(data).hexdigest(), len(data)), (sha, int(size)))
        return out, [tuple(line.split()[2:]) for line in lines[1:]]

    def test_old_command_line(self):
        out, lines = self.build("cache=@pack")
        self.assertEqual(lines, [("system.img", "system"), ("boot.img", "fastplay"),
                                 ("env.bin", "bootargs2"), ("cache.pack", "cache")])
        self.assertEqual((out / "system.img").stat().st_size, 4 * MIB)
        with self.assertRaisesRegex(ValueError, "unexpected partition"):
            self.build("kernel=@pack")

    def test_logical_partitions_stay_whole(self):
        self.files["system"] = bytes(4096) + b"gDla" + bytes(9 * MIB)
        out, _ = self.build()
        self.assertEqual((out / "system.img").read_bytes(), self.files["system"])
        self.files["system"] = bytes(9 * MIB)
        with self.assertRaisesRegex(ValueError, "not an erofs image"):
            self.build()

    def test_bw_image(self):
        image = boot_image()
        out, lines = self.build("cache=@pack", "fastplay-bw=@bw", bw=image)
        self.assertEqual(lines, [("system.img", "system"), ("boot.img", "fastplay"), ("boot-bw.img", "fastplay-bw"),
                                 ("env.bin", "bootargs2"), ("cache.pack", "cache")])
        self.assertEqual((out / "boot-bw.img").read_bytes(), image)
        # make_bw_image.py fills up to what the boot command reads. That stays, and so does the hash.
        padded = image.ljust(32 * MIB, b"\0")
        out, _ = self.build("fastplay-bw=@bw", bw=padded)
        self.assertEqual((out / "boot-bw.img").read_bytes(), padded)

    def test_bw_image_refused(self):
        filled = boot_image()
        filled[BL31 + BL31_BYTES - 1] = 1
        largest = 32 * MIB - PAGE - 4 * PAGE
        self.build("fastplay-bw=@bw", bw=boot_image(ramdisk=largest))
        for name, image, reason in (
                ("BL31 inside", filled, "must be zero"),
                ("too large", boot_image(ramdisk=largest + 1), "larger than 32 MiB"),
                ("partition dump", boot_image().ljust(40 * MIB, b"\0"), "larger than 32 MiB"),
                ("cut off", boot_image()[:-1], "incomplete"),
                ("kernel too short for BL31", boot_image(kernel=BL31 + BL31_BYTES - PAGE - 1), "incomplete"),
                ("other page size", boot_image(page=2048), "layout"),
                ("other header", boot_image(version=2), "layout"),
                ("not a boot image", b"x" * 100000, "not an Android boot image")):
            with self.subTest(name), self.assertRaisesRegex(ValueError, reason):
                self.build("fastplay-bw=@bw", bw=image)

    def release(self, bw=True, change=None):
        """ZIP as it would be published, made from the files of make_payload.py."""
        extra = ["fastplay-bw=@bw"] if bw else []
        out, _ = self.build("cache=@pack", *extra, bw=boot_image())
        files = {"ct1105/" + f.name: f.read_bytes() for f in out.iterdir()}
        files.update({"ct1105.img": b"installer", "README.txt": b"manual"})
        if bw:
            files["kttvboot.img"] = bytes(boot_image(kernel=70000))
        if change:
            change(files)
        path = self.root / "CT1105-USB-Installer-v9.8.7.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        for f in out.iterdir():
            f.unlink()
        return path, files

    def test_pins(self):
        for bw in (False, True):
            path, files = self.release(bw)
            got = json.loads(subprocess.run([sys.executable, PINS.__file__, str(path)], check=True,
                                            capture_output=True, text=True).stdout)
            self.assertEqual(got["version"], "9.8.7")
            self.assertEqual(got["archive"], path.name)
            self.assertEqual(got["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(got["bytes"], path.stat().st_size)
            self.assertEqual("CT1105-BW" in got["models"], bw)
            self.assertEqual(got["files"], {n: {"bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()}
                                            for n, d in files.items()})

    def test_pins_refused(self):
        def filled(name):
            def change(files):
                data = bytearray(files[name])
                data[BL31] = 1
                files[name] = bytes(data)
            return change
        for name, change in (("installer with BL31", filled("kttvboot.img")),
                             ("system image with BL31", filled("ct1105/boot-bw.img")),
                             ("one BW image", lambda f: f.pop("kttvboot.img")),
                             ("manifest of another set", lambda f: f.update({"ct1105/env.bin": b"other"})),
                             ("file without a line", lambda f: f.update({"ct1105/extra": b"x"}))):
            path, _ = self.release(change=change)
            with self.subTest(name), self.assertRaises(ValueError):
                PINS.pins(path)
        with self.assertRaises(ValueError):
            PINS.pins(path.rename(self.root / "other.zip"))


if __name__ == "__main__":
    unittest.main()
