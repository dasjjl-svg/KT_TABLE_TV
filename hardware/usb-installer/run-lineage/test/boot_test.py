#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Starts LineageOS from a USB stick image in QEMU: the release's kernel, ramdisk and system.img, no eMMC.

  boot_test.py stick RELEASE/ct1105 CT1105_USB_FOLDER STICK.img      make the stick image (sparse, 16 GB)
  boot_test.py kernel RELEASE/ct1105/boot.img IMAGE                  the kernel out of the boot image
  boot_test.py initrd RELEASE/ct1105/boot.img RUN_LINEAGE HAND_OVER INITRD [probe]
                         the release's ramdisk with hand_over.c as /init; with "probe" as /init.real too
  boot_test.py run FOLDER [SCENARIO ...]                             without a name: all but "far"

FOLDER holds Image, initrd, initrd.probe and stick.img. Each scenario works on its own copy of the stick, which
stays when it fails. Logs and pictures go to FOLDER/out.
"""
import json
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

from guest import HERE, Guest

from images import EMMC_BYTES, MIB, Stick, mke2fs  # noqa: E402  (guest.py sets the path)
from make_boot_image import PAGE, installer_ramdisk, pad  # noqa: E402

LAYOUT = json.loads((HERE.parents[1] / "roles/layout.json").read_text())
ORDER = ("system", "vendor", "product", "system_ext", "system_app", "system_priv")     # of the ramdisk's fstab
DATA = ("userdata", "metadata", "cache")
PART = 4290772992


def boot_parts(path):
    base = Path(path).read_bytes()
    ksize, _, rsize = struct.unpack_from("<3I", base, 8)
    return base[PAGE:PAGE + ksize], base[PAGE + pad(ksize, PAGE):][:rsize]


def kernel(boot, out):
    """The Image in the kernel section: from its own header up to the device tree that was appended to it."""
    section = boot_parts(boot)[0]
    at, end = section.index(b"ARM\x64") - 56, section.rindex(b"\xd0\x0d\xfe\xed")
    assert end + struct.unpack_from(">I", section, end + 4)[0] == len(section), "no device tree at the end"
    Path(out).write_bytes(section[at:end])


def initrd(boot, runner, hand_over, out, probe=""):
    stub = Path(hand_over).read_bytes()
    extra = [("/ct1105/run-lineage", Path(runner).read_bytes())]
    if probe:
        extra += [("/init.real", stub), ("/probe", b"")]
    Path(out).write_bytes(installer_ramdisk(boot_parts(boot)[1], stub, extra))


def stick(release, folder, out):
    files = {"ct1105/system.img": Path(release, "system.img")}
    files |= {f"ct1105-usb/{f.name}": f for f in sorted(Path(folder).iterdir())}
    Stick.create(out, 16 * 10 ** 9, files)


def in_use(image):
    """The mark that makes Windows offer to repair a stick."""
    with open(image.path, "rb") as f:
        f.seek(image.START + 65)
        return f.read(1)[0] & 1


def patch(image, name, offset, data):
    with open(image.path, "r+b") as f:
        for where, take in image._spans(name, offset, len(data)):
            f.seek(where)
            f.write(data[:take])
            data = data[take:]


def resize(image, name, size):
    """Changes only the length in the directory entry."""
    short = name.rsplit("/", 1)[1].upper().replace(".", " ")
    stem, kind = short.split()
    with open(image.path, "r+b") as f:
        folder = image._scan()[name.rsplit("/", 1)[0]][1]
        for cluster in folder:
            at = image._data + (cluster - 2) * image._cluster
            f.seek(at)
            blob = f.read(image._cluster)
            for entry in range(0, len(blob), 32):
                if blob[entry + 11] == 0x20 and blob[entry + 28:entry + 32] == struct.pack("<I", image.files()[name]):
                    f.seek(at + entry + 28)
                    f.write(struct.pack("<I", size))
                    return
    raise KeyError((stem, kind))


class Run:
    def __init__(self, folder):
        self.folder, self.out = Path(folder), Path(folder, "out")
        self.out.mkdir(exist_ok=True)
        self.master = Stick(self.folder / "stick.img")

    def guest(self, name, image, initrd_name="initrd", **more):
        more.setdefault("kernel", self.folder / "Image")
        return Guest(initrd=self.folder / initrd_name, disks=[image.path], log=self.out / f"{name}.log", **more)

    def copy(self, name, source=None):
        return (source or self.master).clone(self.out / f"{name}.img")

    def check_files(self, image, *names):
        """e2fsck of the file systems on the stick, which nobody repairs first. Returns what it said."""
        said = {}
        for name in names or DATA:
            flat = self.out / f"{name}.ext4"
            with open(image.path, "rb") as source, open(flat, "wb") as out:
                for file in sorted(f for f in image.files() if f.startswith(f"ct1105-usb/{name}.")):
                    base = out.tell()
                    at = 0
                    for where, take in image._spans(file, 0, None):
                        source.seek(where)
                        for step in range(0, take, MIB):
                            data = source.read(min(MIB, take - step))
                            if data.count(0) != len(data):
                                out.seek(base + at + step)
                                out.write(data)
                        at += take
                    out.truncate(base + at)
                    out.seek(base + at)
            done = subprocess.run([str(Path(mke2fs()).with_name("e2fsck")), "-f", "-n", str(flat)], capture_output=True, text=True)
            said[name] = done.returncode, done.stdout
        return said

    def debugfs(self, command, name="userdata"):
        tool = str(Path(mke2fs()).with_name("debugfs"))
        return subprocess.run([tool, "-R", command, str(self.out / f"{name}.ext4")], capture_output=True, text=True).stdout

    # ---- what can go wrong before Android ----
    def refused(self, name, harm, want, log="", **more):
        """harm(stick) spoils the stick. The installer must be called back, with nothing left behind."""
        image = self.copy(name)
        harm(image)
        with self.guest(name, image, **more) as g:
            g.wait("TEST hand-over", 300)
            line = g.wait("TEST run-failed: ", 300)
            g.wait("TEST end", 60)
            text = "\n".join(g.lines)
        tail = text[text.index("TEST run-failed"):]
        assert want in line, line
        assert re.search(log, text), f"no {log!r} in the log"
        assert "TEST left" not in tail, tail
        mounts = [m.split()[1] for m in tail.split("/proc/mounts:\n")[1].splitlines() if re.match(r"\S+ /\S* \S+ r[ow]", m)]
        assert sorted(mounts) == ["/", "/proc", "/sys"], mounts
        assert not in_use(image)
        image.path.unlink()
        print(f"  {name}: {line.strip()}")

    def refusals(self):
        again, data = "USB를 다시 만드세요", "ct1105-usb/"
        lp = 12288
        self.refused("list-missing", lambda s: patch(s, data + "usb.txt", 0, b"ct1105-usb 0"), again, "usb.txt: first line")
        self.refused("part-short", lambda s: resize(s, data + "userdata.001", 1727004672 - 4096), again, "userdata.001 has")
        self.refused("no-ext4", lambda s: patch(s, data + "metadata.000", 1024, bytes(1024)), again, "metadata: no ext4")
        self.refused("bad-geometry", lambda s: [patch(s, "ct1105/system.img", at, b"x") for at in (4096, 8192)], again,
                     "system.img: geometry")
        self.refused("bad-metadata", lambda s: [patch(s, "ct1105/system.img", lp + 65536 * i + 200, b"x") for i in (0, 2)],
                     again, "system.img: metadata table checksum")
        self.refused("bad-vendor", lambda s: patch(s, "ct1105/system.img", LAYOUT["layout"]["extents"]["vendor"]["offset"],
                                                   bytes(64 * 1024)), again, "mount vendor")
        self.refused("system-short", lambda s: resize(s, "ct1105/system.img", 4096), again, "system.img: too short")

    def emmc(self):
        """An eMMC that was not unbound. This needs the kernel of the virtual TV, which has a driver for QEMU's."""
        from virtual_tv import Tools
        disk = self.out / "emmc.raw"
        with open(disk, "wb") as f:
            f.truncate(EMMC_BYTES // (4 * MIB) * 4 * MIB)
        self.refused("emmc", lambda s: None, "내장 저장소가 분리되지 않아", "mmcblk0", kernel=Tools().kernel, emmc=disk)
        assert not any(disk.read_bytes()[:MIB])
        disk.unlink()

    # ---- what Android gets ----
    def probe(self):
        image = self.copy("probe")
        before = {name: image.sha256(name) for name in ("ct1105/system.img", "ct1105-usb/usb.txt")}
        self.probed(image, "probe", ORDER)
        want = bytes((k // 4096 + k * 7) & 255 for k in range(MIB))
        assert image.read("ct1105-usb/userdata.000", PART - MIB // 2) == want[:MIB // 2], "end of the first part"
        assert image.read("ct1105-usb/userdata.001", 0, MIB // 2) == want[MIB // 2:], "start of the second part"
        assert before == {name: image.sha256(name) for name in before}
        assert not in_use(image)
        image.path.unlink()

    def probed(self, image, name, order):
        with self.guest(name, image, "initrd.probe") as g:
            g.wait("TEST hand-over", 300)
            g.wait("TEST end", 900, fail="Kernel panic|run-failed")
            text = "\n".join(g.lines)
        assert "mmcblk" not in text
        assert len(re.findall("direct I/O", text)) == 5, "a loop device without direct I/O"
        # Only the small /odm is left mounted, for Android's first stage to move.
        mounts = re.findall(r"^(\S+ /\S* \S+ r[ow])", text.split("/proc/mounts:\n")[1].split("TEST")[0], re.M)
        assert [m.split()[1] for m in mounts if not m.startswith(("rootfs", "none"))] == ["/odm", "/proc", "/sys"] or \
            sorted(m.split()[1] for m in mounts) == ["/", "/odm", "/proc", "/sys"], mounts
        for number, part in enumerate(order):
            line = re.search(rf"TEST dm-{number} (\d+) ro (\w+) (\w+)", text)
            assert line and line[3] == "locked" and int(line[1]) == LAYOUT["logical"][part]["bytes"], (part, line)
            assert line[2] == LAYOUT["logical"][part]["sha256"], f"{part} differs from layout.json"
        assert re.search(r"TEST dm-6 6017777664 rw seam", text)
        print(f"  {name}: all six logical partitions have the SHA-256 of roles/layout.json")
        return text

    def marked(self):
        """The stick was already marked as in use, by a PC that lost it. Only a PC can repair it: the mark stays."""
        image = self.copy("marked")
        with open(image.path, "r+b") as f:
            f.seek(image.START + 65)
            f.write(b"\1")
        self.probed(image, "marked", ORDER)
        assert in_use(image)
        image.path.unlink()

    def trimmed(self):
        """system.img without the zeros at its end, cut inside the last logical partition."""
        image = self.copy("trimmed")
        extent = LAYOUT["layout"]["extents"]["system_priv"]
        body = image.read("ct1105/system.img", extent["offset"], extent["bytes"]).rstrip(b"\0")
        end = pad(extent["offset"] + len(body), 4096)
        assert end < extent["offset"] + extent["bytes"], "the last partition has no zeros at its end"
        resize(image, "ct1105/system.img", end)
        text = self.probed(image, "trimmed", ORDER)
        assert re.search(r"system_priv, 26624 sectors in 2 pieces", text) and "zeros read-only" in text
        image.path.unlink()

    # ---- Android itself ----
    def android(self):
        """To /data, then a clean restart; then a power cut in the middle of writing, and the start after it."""
        image = self.copy("android")
        with self.guest("android", image) as g:
            g.wait("starting Android from sda1", 300, fail="run-failed")
            time.sleep(3)
            g.screenshot(self.out / "splash.png")
            self.up(g)
            assert not g.shell("ls /dev/block /sys/class/block | grep mmcblk"), "an eMMC"
            self.tell(g, "ls -lZd /odm /odm/etc /odm/etc/fstab.bigfish /odm/etc/build.prop /odm/lib",
                      "su 0 cat /sys/block/loop16/loop/dio /sys/block/loop17/loop/dio")
            g.shell("echo before-restart > /data/local/tmp/ct1105-test")      # not synced: that is up to the restart
            g.type("reboot")
            g.wait("reboot: Restarting system|Restarting system", 400)
            g.wait_end(60)
            log = "\n".join(g.lines)
        for device in ("dm-6:/data ", "dm-7:/metadata ", "dm-8:/data/cache "):
            line = re.search(rf"init: Umounted /dev/block/{device}", log)
            assert line, f"{device} was not unmounted"
            print("  " + line[0])
        self.sound(image, "after the restart", clean=True)
        assert "before-restart" in self.debugfs("cat /local/tmp/ct1105-test")
        assert "Kernel panic" not in log

        with self.guest("powercut", image) as g:
            self.up(g)
            g.shell("echo synced > /data/local/tmp/ct1105-test2; sync")
            g.type("while true; do cat /system/lib/libc++.so > /data/local/tmp/ct1105-junk; done")
            time.sleep(20)
        self.sound(image, "after the power cut", clean=False)
        assert "needs_recovery" in self.debugfs("features"), "nothing was being written"

        with self.guest("recovered", image) as g:
            self.up(g)
            said = g.shell("cd /data/local/tmp; cat ct1105-test ct1105-test2; ls -l ct1105-junk")
            print("  " + said[-1])
            assert any("before-restart" in s for s in said) and any("synced" in s for s in said), said
            g.type("reboot")
            g.wait("Restarting system", 400)
        self.sound(image, "after the next clean restart", clean=True)
        image.path.unlink()

    def tell(self, g, *commands):
        for command in commands:
            print(f"  $ {command}", *g.shell(command + " 2>&1"), sep="\n      ")

    def up(self, g):
        """Until /data is mounted by the second stage. Checks which device each mount uses."""
        g.wait("init second stage started", 600, fail="Kernel panic|run-failed")
        g.wait(r"__mount\(source=/dev/block/dm-8,target=/cache,type=ext4\)=0", 1200)
        seen = dict(re.findall(r"__mount\(source=(\S+?),target=(\S+?),type=\S+?\)=0", "\n".join(g.lines)))
        seen = {where: device for device, where in seen.items()}
        want = {where: f"/dev/block/dm-{n}" for n, where in enumerate(
            ("/system", "/vendor", "/product", "/system_ext", "/system/app", "/system/priv-app", "/data", "/metadata", "/cache"))}
        assert seen == want, seen

    def sound(self, image, when, clean):
        """The stick as it lies there after QEMU has ended."""
        assert not in_use(image), "FAT mark"
        assert image.files() == self.master.files(), "files on the stick"
        said = self.check_files(image)
        for name, (code, text) in said.items():
            print(f"  {when}: e2fsck -fn {name}: {code}, {text.strip().splitlines()[-1]}")
            if clean:
                assert code == 0 and "journal" not in text.replace("has_journal", ""), text

    def far(self):
        """Until Android has started completely, then a restart with all its services running. About 15 minutes."""
        image = self.copy("far")
        with self.guest("far", image) as g:
            self.up(g)
            for what in ("starting service 'ct1105-display'", "ct1105-run: splash", "starting service 'zygote'", "starting service 'bootanim'"):
                print("  " + g.wait(what, 2400, fail="Kernel panic"))
            end = time.monotonic() + 2400
            while time.monotonic() < end:
                state = g.shell("echo boot_completed=$(getprop sys.boot_completed) system_server=$(pidof system_server) "
                                "restarts=$(getprop sys.system_server.start_count)", 300)
                if "boot_completed=1" in str(state):
                    break
                time.sleep(60)
            print("  " + state[-1])
            g.screenshot(self.out / "far.png")
            self.tell(g, "mount | grep -E '^/dev/block/dm-|sda'", "df /data /metadata")
            g.type("reboot")
            g.wait("Restarting system", 900)
            for line in re.findall(r"init: (?:Umount|Shutdown /data|sync|Invoking).*", "\n".join(g.lines)):
                print("  " + line)
        self.sound(image, "after the restart", clean=True)
        image.path.unlink()

    def unplug(self):
        """The stick is pulled out while Android runs: the kernel must restart instead of hanging."""
        image = self.copy("unplug")
        with self.guest("unplug", image) as g:
            self.up(g)
            g.type("while true; do echo x >> /data/local/tmp/ct1105-junk; sync; done")
            time.sleep(10)
            g.unplug()
            print("  " + g.wait("Kernel panic.*", 300, fail=None))
            g.wait_end(60)
        image.path.unlink()


def main():
    command, *args = sys.argv[1:] or [""]
    if command in ("stick", "initrd", "kernel"):
        return globals()[command](*args)
    if command != "run" or not args:
        sys.exit(__doc__)
    run = Run(args[0])
    for name in args[1:] or ("refusals", "emmc", "probe", "marked", "trimmed", "android", "unplug"):
        print(name, flush=True)
        started = time.monotonic()
        getattr(run, name)()
        print(f"{name}: PASS in {time.monotonic() - started:.0f} s", flush=True)


if __name__ == "__main__":
    main()
