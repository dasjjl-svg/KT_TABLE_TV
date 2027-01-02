"""Stock backup and restore of the USB installer, on image files. No connected device is used."""
from hashlib import sha256
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = Path(__file__).resolve().parent
MIB = 1 << 20
SIZE = 2049 * MIB + 3 * 512
MAC = b"00:00:5E:00:53:2A"
ID = sha256(MAC.lower()).hexdigest()[:12]
ADVCA = b"Hisilicon_ADVCA_ImgHead_MagicNum"
CONVERTER = HERE.parent / "usb-installer/make_stock_backup.py"
STARTS = (0, 1, 2, 4, 12, 20, 40, 60, 100, 140, 160, 161, 461, 501, 541, 581, 1381, 1421, 1461, 1717, 1900, 2000)
GUARD = ((0, 1), (461, 501), (1421, 1461))
CC = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")


def environment(slot, command="mmc read 0 0x1FFBFC0 0x2C6800 0x5000; bootm 0x1FFBFC0", signed=True):
    body = b"\0".join([b"bootdelay=0", f"bootcmd={command}".encode(), f"bootid={slot}".encode()]) + b"\0\0"
    body = body.ljust(0x10000 - 4, b"\0")
    env = struct.pack("<I", zlib.crc32(body)) + body
    tail = bytearray(0x10000)
    if signed:
        tail[:32] = ADVCA
        tail[0x50:0x70] = sha256(env).digest()
        tail[0x74:0x174] = random.Random(slot).randbytes(256)
    return env + bytes(tail)


USB_ENV = environment(1, "usb start;fatload usb 0:1 0x01000000 ct1105.img;bootm 0x01000000", signed=False)


class TV:
    """A stock TV's storage and SPI flash, and the stick with what button 3 writes."""

    def __init__(self, root, slot=2, mac=MAC):
        self.slot, self.mac = slot, mac
        self.id = sha256(mac.lower()).hexdigest()[:12]
        self.emmc, self.stick = root / "emmc.img", root / "stick"
        self.folder = self.stick / f"ct1105-stock-{self.id}"
        self.stick.mkdir(exist_ok=True)
        rng = random.Random(7)
        self.env = {1: environment(1), 2: environment(2)}
        with self.emmc.open("wb") as f:
            f.truncate(SIZE)
            for mib, data in {
                0: self.env[1], 1: self.env[2], 2: mac + b"\0" * 20 + rng.randbytes(4000), 4: rng.randbytes(9000),
                20: rng.randbytes(3 * MIB + 77), 161: b"\xff" * (20 * MIB), 461: ADVCA + rng.randbytes(5 * MIB),
                541: ADVCA + rng.randbytes(2 * MIB), 581: rng.randbytes(3 * MIB), 1381: ADVCA + rng.randbytes(MIB),
                1421: ADVCA + rng.randbytes(8 * MIB + 5), 1461: rng.randbytes(6 * MIB + 1), 1717: rng.randbytes(MIB),
                1900: rng.randbytes(100), 2000: rng.randbytes(20 * MIB)}.items():
                f.seek(mib * MIB)
                f.write(data)
            f.seek(160 * MIB - 20)
            f.write(b"misc tail")
            f.seek(SIZE - 300)
            f.write(b"last bytes of userdata")
        self.stock = self.digest()

    def digest(self):
        """Covers every byte; holes and zeros count as the same and are not read twice."""
        h, at = sha256(str(self.emmc.stat().st_size).encode()), 0
        with self.emmc.open("rb") as f:
            while True:
                try:
                    at = os.lseek(f.fileno(), at, os.SEEK_DATA) // MIB * MIB
                except OSError:             # ENXIO: only a hole is left
                    return h.hexdigest()
                f.seek(at)
                data = f.read(MIB)
                if data.count(0) != len(data):
                    h.update(b"%d:" % at + data)
                at += MIB

    def read(self, at, size):
        with self.emmc.open("rb") as f:
            f.seek(at)
            return f.read(size)

    def write(self, at, data):
        with self.emmc.open("r+b") as f:
            f.seek(at)
            f.write(data)

    def arm(self):
        """Button 3 of the helper, then the bootloader's part of the next start."""
        self.folder.mkdir()
        head, bcb = self.read(MIB, 0x20000), self.read(140 * MIB, 64)
        spi = bytearray(b"\xff" * (4 * MIB))
        spi[MIB:MIB + 0x20000] = self.env[self.slot]
        (self.folder / "bootargs2.bin").write_bytes(head)
        (self.folder / "misc.bin").write_bytes(bcb)
        (self.folder / "spi-nor.bin").write_bytes(spi)
        (self.folder / "stock-boot.txt").write_text(
            f"ct1105-stock-boot 1\nprofile sb\nid {self.id}\nslot {self.slot}\nmodel CT1105_SB\nfirmware 1.0.2430\n"
            f"bootargs2 {sha256(head).hexdigest()}\nmisc {sha256(bcb).hexdigest()}\n")
        self.write(MIB, USB_ENV)

    def install(self, full=True):
        rng = random.Random(99)
        self.write(581 * MIB, b"\0" * 4096 + b"gDla" + rng.randbytes(9 * MIB))
        if full:
            label = b"\0" * 1080 + b"\x53\xef" + b"\0" * 62 + b"CT1105_DATA"
            for mib in (501, 1461, 1717):
                self.write(mib * MIB, label + rng.randbytes(2 * MIB))
            self.write(1950 * MIB, rng.randbytes(5 * MIB))
            self.write(60 * MIB, b"ANDROID!" + rng.randbytes(30 * MIB))

    def bootloader(self):
        """Takes the command in misc, as the stock bootloader does on the next start."""
        command = self.read(140 * MIB, 64)
        if not command.startswith(b"boot-kernel\0"):
            return None
        self.write(140 * MIB, b"\0" * 64)
        slot = int(command[32 + len("install-success-"):].split(b"\0")[0])
        return self.read((slot - 1) * MIB, 0x20000)

    def guards(self):
        return [sha256(self.read(a * MIB, (b - a) * MIB)).hexdigest() for a, b in GUARD]


@unittest.skipUnless(CC and os.name == "posix", "requires a C compiler")
class StockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.build.cleanup)
        cls.tool = Path(cls.build.name) / "stock_host"
        subprocess.run([CC, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        HERE / "stock_host.c", "-o", cls.tool], check=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def run_tool(self, what, tv, **env):
        done = subprocess.run([self.tool, what, tv.emmc, tv.stick], capture_output=True, text=True,
                              env={**os.environ, **{k: str(v) for k, v in env.items()}})
        return done.returncode, done.stdout

    def ok(self, what, tv, **env):
        code, out = self.run_tool(what, tv, **env)
        self.assertEqual(code, 0, out)
        return out

    def refused(self, what, tv, text, **env):
        before = tv.digest()
        code, out = self.run_tool(what, tv, **env)
        self.assertEqual(code, 1, out)
        self.assertIn(text, out)
        self.assertIn("touched 0", out)
        self.assertEqual(tv.digest(), before)

    def test_round_trip_in_both_slots(self):
        for slot in (1, 2):
            with self.subTest(slot=slot):
                root = self.root / str(slot)
                root.mkdir()
                tv = TV(root, slot)
                tv.arm()
                self.ok("backup", tv)
                files = {p.name for p in tv.folder.iterdir()}
                self.assertIn("stock.txt", files)
                self.assertNotIn("emmc.100", files)      # all zero, recorded only
                # The chunks hold the stock contents, not what button 3 wrote over them.
                self.assertEqual((tv.folder / "emmc.000").read_bytes()[MIB:MIB + 0x20000], tv.env[2])
                tv.install()
                self.ok("restore", tv)
                self.assertEqual(tv.bootloader(), tv.env[slot])
                self.assertEqual(tv.digest(), tv.stock)
                self.assertEqual(files, {p.name for p in tv.folder.iterdir()})

    def test_backup_continues_after_power_cuts(self):
        tv = TV(self.root)
        tv.arm()
        for cut in (0, 5 * MIB, 40 * MIB + 3, 90 * MIB):
            code, _ = self.run_tool("backup", tv, STOCK_CUT=cut)
            self.assertEqual(code, 9)
            self.assertFalse((tv.folder / "stock.txt").exists())
            code, out = self.run_tool("restore", tv)
            self.assertEqual(code, 1)
            self.assertIn("완성된 순정 백업이 없습니다", out)
        (tv.folder / "emmc.120").write_bytes(b"left over")
        self.ok("backup", tv)
        self.assertFalse((tv.folder / "emmc.120").exists())
        tv.install()
        self.ok("restore", tv)
        tv.bootloader()
        self.assertEqual(tv.digest(), tv.stock)

    def test_restore_continues_after_power_cuts(self):
        tv = TV(self.root)
        tv.arm()
        self.ok("backup", tv)
        tv.install()
        guards, cuts = tv.guards(), 0
        for cut in (10, 3 * MIB, 10 * MIB + 5, 10 * MIB + 7, 25 * MIB, 60 * MIB):
            code, out = self.run_tool("restore", tv, STOCK_CUT=cut)
            cuts += code == 9
            if code != 9:
                break
            # The TV must still start from the stick, and say so.
            self.assertEqual(tv.read(MIB, 0x20000), USB_ENV)
            self.assertEqual(tv.read(140 * MIB, 64), b"\0" * 64)
            self.assertEqual(tv.guards(), guards)
            self.assertEqual(self.run_tool("state", tv)[0], 1)
        self.assertGreaterEqual(cuts, 4)
        self.ok("restore", tv)
        self.assertEqual(tv.bootloader(), tv.env[2])
        self.assertEqual(tv.digest(), tv.stock)

    def test_power_cut_between_the_last_two_writes(self):
        tv = TV(self.root)
        tv.arm()
        self.ok("backup", tv)
        tv.write(700 * MIB, b"x")
        tv.write(60 * MIB, b"ANDROID!")
        # The note, one MiB, no note, no command, the environment; the new command is cut short.
        code, _ = self.run_tool("restore", tv, STOCK_CUT=4096 + MIB + 4096 + 64 + 0x20000 + 5)
        self.assertEqual(code, 9)
        self.assertEqual(tv.read(MIB, 0x20000), tv.env[2])
        self.assertIsNone(tv.bootloader())
        self.ok("state", tv)     # everything was read back before this, so the boot settings are all that is missing
        self.ok("undo", tv)
        self.assertEqual(tv.bootloader(), tv.env[2])
        self.assertEqual(tv.digest(), tv.stock)

    def test_replaced_folder_does_not_hide_a_cut_restore(self):
        """An install that stopped early leaves the boot image area empty. The TV itself has to show that the restore after
        it was cut short: the next stick may hold another copy, or only the record of button 3."""
        tv = TV(self.root)
        tv.arm()
        self.ok("backup", tv)
        copy = self.root / "copy"
        shutil.copytree(tv.folder, copy)
        tv.install(full=False)
        tv.write(1717 * MIB, b"\0" * MIB)
        tv.write(1900 * MIB, b"x")
        half = self.root / "half.img"
        shutil.copyfile(tv.emmc, half)
        cut, cuts = 0, 0
        while True:
            shutil.copyfile(half, tv.emmc)
            code, out = self.run_tool("restore", tv, STOCK_CUT=4096 + cut * MIB)
            if code == 0:
                break
            self.assertEqual(code, 9, out)
            for path in [tv.folder / "stock.txt", *tv.folder.glob("emmc.*")]:
                path.unlink()                       # down to the record of button 3
            self.assertEqual(self.run_tool("state", tv)[0], 1)
            self.refused("undo", tv, "되돌릴 수 없습니다")
            self.refused("backup", tv, "끝나지 않은 순정 복원")
            shutil.copytree(copy, tv.folder, dirs_exist_ok=True)
            self.assertEqual(self.run_tool("state", tv)[0], 1)
            cut, cuts = 2 * cut or 1, cuts + 1
        self.assertGreater(cuts, 3)
        shutil.copyfile(half, tv.emmc)
        self.assertEqual(self.run_tool("restore", tv, STOCK_CUT=4096 + MIB)[0], 9)
        # A second try that stops in its check has written nothing, but the TV is not what it was before the first.
        last = sorted(tv.folder.glob("emmc.*"))[-1]
        last.write_bytes(b"short")
        code, out = self.run_tool("restore", tv)
        self.assertEqual((code, "touched 1" in out, "읽지 못했습니다" in out), (1, True, True), out)
        shutil.copyfile(copy / last.name, last)
        self.ok("restore", tv)
        self.assertEqual(tv.bootloader(), tv.env[2])
        self.assertEqual(tv.digest(), tv.stock)

    def test_note_stays_until_everything_was_read_back(self):
        tv = TV(self.root)
        tv.arm()
        self.ok("backup", tv)
        tv.install()
        # The power goes while the last step only reads; then one byte arrives wrong.
        for what, text in (({"STOCK_STOP": 3}, "step 3/3"), ({"STOCK_FLIP": 583 * MIB + 12345}, "백업과 다릅니다")):
            with self.subTest(what=what):
                code, out = self.run_tool("restore", tv, **what)
                self.assertEqual(code, 9 if "STOCK_STOP" in what else 1, out)
                self.assertEqual((text in out, "touched 0" in out), (True, False), out)
                self.assertTrue(tv.read(60 * MIB, 4096).startswith(b"CT1105 stock restore not finished\0"))
                self.assertEqual(tv.read(MIB, 0x20000), USB_ENV)
                self.assertEqual(tv.read(140 * MIB, 64), bytes(64))
                self.assertEqual(self.run_tool("state", tv)[0], 1)
                self.refused("undo", tv, "되돌릴 수 없습니다")
                tv.write(583 * MIB, b"x")       # so that the next one has to write here
        # An older backup of this TV does not fit any more: the text may not say that the TV is as it was.
        spare = tv.read(1421 * MIB, 64)
        tv.write(1421 * MIB, spare[:40] + b"another" + spare[47:])
        code, out = self.run_tool("restore", tv)
        self.assertEqual((code, "touched 1" in out, "시작할 때 쓴 백업 폴더" in out), (1, True, True), out)
        tv.write(1421 * MIB, spare)
        self.ok("restore", tv)
        self.assertEqual(tv.bootloader(), tv.env[2])
        self.assertEqual(tv.digest(), tv.stock)

    def test_undo_needs_no_backup(self):
        tv = TV(self.root)
        tv.arm()
        self.ok("state", tv)
        self.ok("undo", tv)
        self.assertEqual(tv.bootloader(), tv.env[2])
        self.assertEqual(tv.digest(), tv.stock)

    def test_undo_leaves_no_older_command_behind(self):
        """Whatever is cut, the bootloader gets the settings of this slot or nothing."""
        tv = TV(self.root, slot=1)
        tv.arm()
        tv.write(140 * MIB, b"boot-kernel".ljust(32, b"\0") + b"install-success-2".ljust(32, b"\0"))
        code, _ = self.run_tool("undo", tv, STOCK_CUT=64 + 0x20000)
        self.assertEqual(code, 9)
        self.assertEqual(tv.read(MIB, 0x20000), tv.env[2])
        self.assertIsNone(tv.bootloader())
        self.ok("undo", tv)
        self.assertEqual(tv.bootloader(), tv.env[1])
        self.assertEqual(tv.digest(), tv.stock)

    def test_undo_refuses_a_changed_tv(self):
        tv = TV(self.root)
        tv.arm()
        tv.install(full=False)
        self.refused("undo", tv, "되돌릴 수 없습니다")

    def test_damaged_backup_is_found_before_any_write(self):
        tv = TV(self.root)
        tv.arm()
        self.ok("backup", tv)
        tv.install()
        last = sorted(tv.folder.glob("emmc.*"))[-1]
        good = last.read_bytes()
        last.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
        self.refused("restore", tv, "손상됐습니다")
        last.write_bytes(good[:-1])
        self.refused("restore", tv, "읽지 못했습니다")
        last.write_bytes(good)
        listing = tv.folder / "stock.txt"
        text = listing.read_text()
        for bad in (text[:-10], text.replace("slot 2", "slot 1"), text + "x\n", text.replace("bytes 2", "bytes 3")):
            listing.write_text(bad)
            self.refused("restore", tv, "stock.txt")

    def test_another_tv_is_refused(self):
        tv = TV(self.root)
        tv.arm()
        self.ok("backup", tv)
        tv.install()
        tv.write(2 * MIB, b"00:00:5E:00:53:2B")
        self.refused("restore", tv, "이 TV의 완성된 순정 백업이 없습니다")
        other = sha256(b"00:00:5e:00:53:2b").hexdigest()[:12]
        shutil.copytree(tv.folder, tv.stick / f"ct1105-stock-{other}")
        self.refused("restore", tv, "손상됐습니다")

    def test_boot_areas_are_compared_and_never_written(self):
        for mib in (0, 470, 1425):
            with self.subTest(mib=mib):
                root = self.root / str(mib)
                root.mkdir()
                tv = TV(root)
                tv.arm()
                self.ok("backup", tv)
                tv.install()
                tv.write(mib * MIB + 0x30000, b"changed")
                self.refused("restore", tv, "백업과 다릅니다")

    def test_only_a_stock_tv_is_backed_up(self):
        for name, at, data in (("p8", 60 * MIB, b"ANDROID!"), ("system", 581 * MIB + 4096, b"gDla"),
                               ("erofs", 581 * MIB + 1024, b"\xe2\xe1\xf5\xe0"),
                               ("data", 1717 * MIB + 1080, b"\x53\xef" + b"\0" * 62 + b"CT1105_DATA"),
                               ("kernel", 1421 * MIB, b"\0" * 32)):
            with self.subTest(name=name):
                root = self.root / name
                root.mkdir()
                tv = TV(root)
                tv.arm()
                tv.write(at, data)
                self.refused("backup", tv, "순정 상태가 아니어서")
                self.assertFalse((tv.folder / "stock.txt").exists())

    def test_finished_backup_is_never_written_again(self):
        tv = TV(self.root)
        tv.arm()
        self.ok("backup", tv)
        before = {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in tv.folder.iterdir()}
        tv.write(2040 * MIB, b"newer")
        self.refused("backup", tv, "덮어쓰지 않습니다")
        self.assertEqual(before, {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in tv.folder.iterdir()})

    def test_check_finds_what_the_restore_would_refuse(self):
        for slot in (1, 2):
            with self.subTest(slot=slot):
                root = self.root / str(slot)
                root.mkdir()
                tv = TV(root, slot=slot)
                tv.arm()
                self.refused("check", tv, "stock.txt")
                self.ok("backup", tv)
                self.ok("check", tv)
                files = {p.name: p.stat().st_mtime_ns for p in tv.folder.iterdir()}
                tv.write(20 * MIB, b"the restore writes this")
                self.ok("check", tv)
                for mib in (0, 470, 1425):      # an update by KT after the backup
                    old = tv.read(mib * MIB + 0x30000, 7)
                    tv.write(mib * MIB + 0x30000, b"changed")
                    self.refused("check", tv, "백업과 다릅니다")
                    tv.write(mib * MIB + 0x30000, old)
                chunk = tv.folder / "emmc.125"
                good = chunk.read_bytes()
                chunk.write_bytes(good[:-1])
                self.refused("check", tv, "emmc.125이 없거나")
                chunk.unlink()
                self.refused("check", tv, "emmc.125이 없거나")
                chunk.write_bytes(good)
                kernel = tv.folder / ("emmc.033" if slot == 1 else "emmc.088")
                good = kernel.read_bytes()
                kernel.write_bytes(bytes([good[0] ^ 1]) + good[1:])
                self.refused("check", tv, "손상됐습니다")
                kernel.write_bytes(good)
                self.ok("check", tv)
                self.assertEqual(files.keys(), {p.name for p in tv.folder.iterdir()})

    def test_only_the_environment_in_use_is_compared(self):
        """A flash chip can hold something else behind the environment that the TV was running from."""
        tv = TV(self.root)
        tv.arm()
        spi = tv.folder / "spi-nor.bin"
        data = bytearray(spi.read_bytes())
        data[MIB + 0x10000:MIB + 0x20000] = b"\xff" * 0x10000
        spi.write_bytes(data)
        self.ok("state", tv)
        data[MIB + 0xfff0] ^= 1
        spi.write_bytes(data)
        self.refused("backup", tv, "부팅 설정을 확인할 수 없습니다")

    def test_boot_record_has_to_match_the_tv(self):
        tv = TV(self.root)
        self.refused("backup", tv, "③")
        tv.arm()
        for name, change in (
                ("stock-boot.txt", lambda b: b.replace(b"slot 2", b"slot 1")),
                ("stock-boot.txt", lambda b: b.replace(b"slot 2", b"slot 3")),
                ("stock-boot.txt", lambda b: b.replace(b"profile sb", b"profile xx")),
                ("stock-boot.txt", lambda b: b + b"more\n"),
                ("bootargs2.bin", lambda b: USB_ENV),
                ("bootargs2.bin", lambda b: b[:-1]),
                ("misc.bin", lambda b: b"x" * 64),
                ("spi-nor.bin", lambda b: b"\xff" * len(b))):
            with self.subTest(name=name):
                path = tv.folder / name
                good = path.read_bytes()
                path.write_bytes(change(good))
                self.refused("backup", tv, "순정")
                path.write_bytes(good)
        # Button 3 pressed again on a TV that already starts from a stick: its SPI copy is the one for the stick.
        spi = bytearray((tv.folder / "spi-nor.bin").read_bytes())
        spi[MIB:MIB + 0x20000] = USB_ENV
        (tv.folder / "spi-nor.bin").write_bytes(spi)
        self.ok("backup", tv)

    def test_converter_makes_the_same_backup(self):
        """A dump taken from the stock TV earlier gives the folder that the installer itself writes."""
        tv = TV(self.root)
        starts = [s * MIB for s in STARTS] + [SIZE]
        parts = self.root / "parts"
        parts.mkdir()
        for n, (a, b) in enumerate(zip(starts, starts[1:]), 1):
            (parts / f"mmcblk0p{n}.img").write_bytes(tv.read(a, b - a))
        tv.arm()
        made = self.root / "made"
        run = [sys.executable, "-B", "-c", f"import sys; sys.path.insert(0, {str(CONVERTER.parent)!r})\n"
               f"import make_stock_backup as m; m.STARTS = {STARTS}; m.main()"]
        common = ["--spi", tv.folder / "spi-nor.bin", "--profile", "sb", "--firmware", "1.0.2430", made]
        subprocess.run([*run, "--partitions", parts, *common], check=True, capture_output=True)
        self.ok("backup", tv)
        folder = made / tv.folder.name
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()},
                         {p.name: p.read_bytes() for p in tv.folder.iterdir()})
        subprocess.run([*run, "--check", folder], check=True, capture_output=True)
        (folder / "emmc.000").write_bytes(b"x")
        self.assertNotEqual(subprocess.run([*run, "--check", folder], capture_output=True).returncode, 0)
        # Names that the installer would take for a damaged record are refused here.
        self.assertIn("--firmware", subprocess.run([*run, "--partitions", parts, *common[:5], "1.0 (KT)", self.root / "x"],
                                                   capture_output=True, text=True).stderr)
        # Only the environment itself has to be the same in the flash, as for the installer.
        spi = bytearray((tv.folder / "spi-nor.bin").read_bytes())
        spi[MIB + 0x10000:MIB + 0x20000] = b"\xff" * 0x10000
        (self.root / "spi.bin").write_bytes(spi)
        common[1] = self.root / "spi.bin"
        shutil.rmtree(made)
        subprocess.run([*run, "--partitions", parts, *common], check=True, capture_output=True)
        # A CT1105-BW also needs its own BL31, for the images of a stick.
        common[3] = "bw"
        shutil.rmtree(made)
        done = subprocess.run([*run, "--partitions", parts, *common], capture_output=True, text=True)
        self.assertIn("BL31", done.stderr)
        self.assertFalse(made.exists())
        bl31 = tv.read(1421 * MIB + 24712, 36904)
        run[3] = run[3].replace("m.main()", f"m.BL31 = *m.BL31[:2], {sha256(bl31).hexdigest()!r}; m.main()")
        subprocess.run([*run, "--partitions", parts, *common], check=True, capture_output=True)
        self.assertEqual((folder / "bl31.bin").read_bytes(), bl31)
        spi[MIB + 0xfff0] ^= 1
        common[1].write_bytes(spi)
        shutil.rmtree(made)
        self.assertNotEqual(subprocess.run([*run, "--partitions", parts, *common], capture_output=True).returncode, 0)

    def test_full_stick_is_reported_before_copying(self):
        tv = TV(self.root)
        tv.arm()
        self.refused("backup", tv, "여유 공간이 부족합니다", STOCK_FREE=50 * MIB)
        self.assertEqual(list(tv.folder.glob("emmc.*")), [])


if __name__ == "__main__":
    unittest.main()
