"""Runs the installer's own install code for both boards on ordinary files, with made-up contents."""
from hashlib import sha256
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

import verify_114

MIB = 1 << 20
LAYOUT = ("bootargs1 1 bootargs2 1 deviceinfo 2 baseparam 8 pqparam 8 logo 20 securestore 20 fastplay 40 fastplaybak 40 "
          "misc 20 qbboot 1 qbdata 300 trustedcore 40 tmpdata 80 system 800 recovery 40 kernel 40 cache 256").split()
WIFI = b"lib/firmware/ath10k/QCA6174/hw3.0/board-ct1105-bw.bin\0"
MAC = b"00:00:5E:00:53:2A"
BL31_AT, BL31_ON_TV, WIFI_ON_TV = 16520, 1421 * MIB + 24712, 1461 * MIB + 108687360


def sha(data):
    return sha256(data).hexdigest()


def random_bytes(seed, size):
    return random.Random(seed).randbytes(size)


def bw_image():
    """The shape of boot-bw.img: an Android header, a kernel section and a cpio archive with the Wi-Fi file."""
    kernel = bytearray(random_bytes("kernel", 70000))
    kernel[136:136 + 36904] = bytes(36904)
    entry = b"070701" + b"0" * 104 + WIFI
    ramdisk = random_bytes("ramdisk", 4000) + entry
    ramdisk += bytes(-len(ramdisk) % 4)
    wifi = len(ramdisk)
    ramdisk += bytes(8124) + random_bytes("end", 1000)
    page = struct.pack("<8s4I", b"ANDROID!", len(kernel), 0, len(ramdisk), 0).ljust(16384, b"\0")
    kernel = bytes(kernel).ljust(5 * 16384, b"\0")
    return (page + kernel + ramdisk).ljust(4 * MIB + 100, b"\0"), 6 * 16384 + wifi


@unittest.skipUnless(shutil.which("cc"), "requires a C compiler")
class InstallBoardTest(unittest.TestCase):
    bl31, wifi = random_bytes("bl31", 36904), random_bytes("wifi", 8124)
    signed = random_bytes("p1", 131072)
    bw_env, sb_env = random_bytes("bw env", 65536), random_bytes("sb env", 65536)
    system, boot = random_bytes("system", 5 * MIB), b"ANDROID!" + random_bytes("boot", 4 * MIB)
    image, wifi_at = bw_image()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stick = self.root / "ct1105"
        self.stick.mkdir()
        files = (("system.img", "system", self.system), ("boot.img", "fastplay", self.boot),
                 ("boot-bw.img", "fastplay-bw", self.image), ("env.bin", "bootargs2", self.sb_env))
        for name, _, data in files:
            (self.stick / name).write_bytes(data)
        manifest = "# sha256, bytes, file, partition\n" + "".join(
            f"{sha(data)} {len(data)} {name} {target}\n" for name, target, data in files)
        (self.stick / "manifest.txt").write_bytes(manifest.encode())
        layout, at = {}, 0
        for name, size in zip(LAYOUT[::2], LAYOUT[1::2]):
            layout[name] = at * MIB, int(size) * MIB
            at += int(size)
        layout["userdata"] = at * MIB, 6017777664
        source = (verify_114.HERE / "installer.c").read_text(encoding="utf-8")
        pins = [line.split('"')[1] for line in source.splitlines()
                if line.startswith(("#define BW_P1_SHA256", "#define BW_ENV_SHA256", "#define CT1105_MANIFEST_SHA256"))]
        verify_114.harness(self.root, layout, (
            (pins[0], sha(self.signed)), (pins[1], sha(self.bw_env)), (pins[2], sha(manifest.encode())),
            ("b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d", sha(self.bl31)),
            ("859b59c501fae66eb8d904b5d68e19d8c4d87970a87919daddd17e58ce615b44", sha(self.wifi))))
        for n in (1, 2, 8, 9, 10, 14, 15, 18, 19):
            self.part(n).write_bytes(b"before" + bytes(8 * MIB if n in (8, 15) else 131072))
        userdata = bytearray(4096)
        userdata[1080:1082], userdata[1144:1151] = b"\x53\xef", b"CT1105_"
        for n in (14, 19):
            self.part(n).write_bytes(userdata)

    def part(self, n):
        return self.root / f"mmcblk0p{n}"

    def bw(self):
        """A CT1105-BW as button 3 leaves it, still with its stock system."""
        self.part(1).write_bytes(self.signed)
        self.part(2).write_bytes(self.bw_env)
        self.storage({BL31_ON_TV: self.bl31, WIFI_ON_TV: self.wifi})
        self.folder = self.root / ("ct1105-stock-" + sha(MAC.lower())[:12])
        self.folder.mkdir(exist_ok=True)

    def storage(self, contents):
        with (self.root / "mmcblk0").open("wb") as f:
            f.truncate(2000 * MIB)
            f.seek(2 * MIB)
            f.write(MAC)
            for at, data in contents.items():
                f.seek(at)
                f.write(data)

    def run_install(self, model, ok=True):
        before = {n: self.part(n).read_bytes() for n in (1, 2, 8, 9, 10, 14, 15, 18, 19)}
        done = subprocess.run(["./verify", f"Kaonmedia {model} (Hi3798CV200)", "ok" if ok else "refuse"],
                              cwd=self.root, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        if not ok:
            self.assertEqual(done.stdout, "")
            self.assertEqual(before, {n: self.part(n).read_bytes() for n in before})
        return done.stdout.split(), done.stderr, before

    def expected(self, wifi):
        image = bytearray(self.image)
        image[BL31_AT:BL31_AT + len(self.bl31)] = self.bl31
        image[self.wifi_at:self.wifi_at + len(wifi)] = wifi
        return bytes(image)

    def check_bw(self, wifi):
        written, _, before = self.run_install("CT1105-BW")
        self.assertEqual(written, ["system", "fastplay"])
        self.assertEqual(self.part(15).read_bytes()[:len(self.system)], self.system)
        self.assertEqual(self.part(8).read_bytes()[:len(self.image)], self.expected(wifi))
        for n in (1, 2, 9, 10, 14, 18, 19):
            self.assertEqual(self.part(n).read_bytes(), before[n], n)

    def test_sb_ignores_the_bw_image(self):
        (self.stick / "boot-bw.img").write_bytes(b"not read on this board")
        for model in ("CT1105-SB", "CT1105-LW", "CT1105"):
            with self.subTest(model=model):
                self.part(10).write_bytes(bytes(131072))        # the bootloader took the command and cleared it
                written, _, _ = self.run_install(model)
                self.assertEqual(written, ["system", "fastplay", "bootargs2", "misc"])
                self.assertEqual(self.part(8).read_bytes()[:len(self.boot)], self.boot)
                self.assertEqual(self.part(2).read_bytes()[:65536], self.sb_env)

    def test_no_command_waits_while_the_system_is_written(self):
        """After an undo the bootloader has the command to go back to stock. It has to be gone before the first write."""
        stock, command = random_bytes("stock env", 65536), b"boot-kernel".ljust(32, b"\0") + b"install-success-1".ljust(32, b"\0")
        self.part(2).write_bytes(stock + bytes(65536))
        self.part(10).write_bytes(command + bytes(131072))
        good = (self.root / "verify").read_bytes()
        cut = (self.root / "host.c").read_text(encoding="utf-8").replace(
            "if (write_file(item_for(\"system\"))) {", "if (write_file(item_for(\"system\")) || (fflush(stdout), _exit(0), 0)) {")
        (self.root / "host.c").write_text(cut, encoding="utf-8")
        subprocess.run(["cc", "-std=gnu11", "-O2", "-I", verify_114.HERE, "host.c", "-o", "verify"], cwd=self.root, check=True)
        self.assertEqual(self.run_install("CT1105-SB")[0], ["misc", "system"])      # the power goes here
        self.assertEqual(self.part(15).read_bytes()[:len(self.system)], self.system)
        self.assertEqual(self.part(2).read_bytes()[:65536], stock)
        self.assertEqual(self.part(10).read_bytes()[:64], bytes(64))
        (self.root / "verify").write_bytes(good)
        self.part(10).write_bytes(command + bytes(131072))
        self.assertEqual(self.run_install("CT1105-SB")[0], ["misc", "system", "fastplay", "bootargs2", "misc"])
        self.assertEqual(self.part(10).read_bytes()[:64], b"boot-kernel".ljust(32, b"\0") + b"install-success-2".ljust(32, b"\0"))

    def test_bw_gets_its_own_two_files(self):
        self.bw()
        (self.stick / "boot.img").write_bytes(b"not read on this board")
        self.check_bw(self.wifi)
        # The stick keeps the Wi-Fi file: after the install the TV's stock system is gone. The image stays as it is.
        self.assertEqual((self.folder / "wifi.bin").read_bytes(), self.wifi)
        self.assertEqual((self.stick / "boot-bw.img").read_bytes(), self.image)
        self.storage({BL31_ON_TV: self.bl31})
        self.part(8).write_bytes(bytes(8 * MIB))
        self.check_bw(self.wifi)
        # Another stick: from the boot image that is installed. A damaged copy is not used.
        (self.folder / "wifi.bin").write_bytes(bytes(8124))
        self.check_bw(self.wifi)
        self.assertEqual((self.folder / "wifi.bin").read_bytes(), self.wifi)
        (self.folder / "wifi.bin").unlink()
        self.assertEqual(list(self.folder.iterdir()), [])
        self.folder.rmdir()
        self.check_bw(self.wifi)
        self.assertFalse(self.folder.exists())
        # A restore that was cut short has written its note over the header of that image.
        with self.part(8).open("r+b") as f:
            f.write(b"CT1105 stock restore not finished".ljust(4096, b"\0"))
        self.check_bw(self.wifi)

    def test_wifi_file_cut_short_is_written_again(self):
        self.bw()
        (self.folder / "wifi.bin").write_bytes(self.wifi[:4096])
        self.check_bw(self.wifi)
        self.assertEqual((self.folder / "wifi.bin").read_bytes(), self.wifi)

    def test_bw_without_wifi_data_still_installs(self):
        self.bw()
        self.storage({BL31_ON_TV: self.bl31})
        self.check_bw(bytes(8124))

    def test_bw_image_filled_on_a_pc(self):
        self.bw()
        (self.stick / "boot-bw.img").write_bytes(self.expected(self.wifi))
        self.check_bw(self.wifi)

    def test_wrong_board_is_refused(self):
        self.assertIn("기판", self.run_install("CT1105-BW", ok=False)[1])   # an SB TV started the BW image
        self.bw()
        self.assertIn("기판", self.run_install("CT1105-SB", ok=False)[1])   # and the other way round
        for model in ("CT1105-BB", "CT1105_BW", "CT1105-BW2"):
            self.assertIn("기판", self.run_install(model, ok=False)[1])
        self.storage({WIFI_ON_TV: self.wifi})
        self.assertIn("기판", self.run_install("CT1105-BW", ok=False)[1])   # the stock BL31 is not there

    def test_bw_needs_its_own_boot_settings(self):
        self.bw()
        self.part(2).write_bytes(self.sb_env)
        self.assertIn("부팅 설정", self.run_install("CT1105-BW", ok=False)[1])

    def test_damaged_bw_image_is_refused(self):
        self.bw()
        good = (self.stick / "boot-bw.img").read_bytes()
        for at in (3, 20000, BL31_AT + 5, self.wifi_at + 9, len(good) - 1):
            with self.subTest(at=at):
                bad = bytearray(good)
                bad[at] ^= 1
                (self.stick / "boot-bw.img").write_bytes(bad)
                self.assertIn("손상", self.run_install("CT1105-BW", ok=False)[1])


if __name__ == "__main__":
    unittest.main()
