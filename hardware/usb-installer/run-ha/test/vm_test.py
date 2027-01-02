#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""run-ha in the virtual TV: the real program on the TV's kernel in QEMU, with a FAT32 stick made by the PC
tool's own code, a router and a synthetic image whose "python3" is ha_stub.c.

  vm_test.py OUTPUT_DIRECTORY RUN_HA_BINARY [SCENARIO ...]         (on the Mac; see ../../vm/README.md)

Scenarios: first again update parts clock broken damaged pulled radio installer alone. Without a name all run, in this order.
"first", "again" and "update" go on with the same stick. "installer" needs INSTALLER=binary of ../../installer.c.
GO is the go program. CT1105_VTV_QEMU must name a QEMU with usb-net, usb-serial and user networking: Ubuntu's
8.2.2 was used, in a folder with qemu-system-aarch64 and its libraries in lib. Nothing here has a way to the internet or to a real TV.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "vm"))
import virtual_tv as vtv  # noqa: E402
from images import MIB, Emmc, Stick, stock_regions  # noqa: E402

GIB = 1 << 30
SAY = "ct1105-ha: "
TIME = 1830000000       # what the time server says: later than everything on the stick
E2FS = Path("/opt/homebrew/opt/e2fsprogs/sbin")
out = Path(sys.argv[1]).resolve()
run_ha = Path(sys.argv[2]).resolve()
results = {}


def expect(condition, what):
    if not condition:
        raise AssertionError(what)
    print(f"  ok   {what}", flush=True)


class Tools(vtv.Tools):
    """Replaces the start command of virtual_tv.py by one with a network namespace, and the ramdisk by ours."""
    tv = None

    def shell(self, *command, **options):
        run = self.tv.run
        (run / "initrd").write_bytes(vtv.cpio(self.tv.ramdisk()) + vtv._bootconfig())
        (run / "net.json").write_text(json.dumps(self.tv.net))
        (run / "net_agent.py").write_bytes((HERE / "net_agent.py").read_bytes())
        where = f"/work/{run.name}"
        return super().shell("sudo", "-n", "unshare", "-nm", "python3", "-u", f"{where}/net_agent.py", where, **options)


class TV(vtv.TV):
    def __init__(self, stick, name, emmc=None, direct=True, card=True, servers=True, radio=False, modules=None, clock=TIME):
        super().__init__(emmc, stick, run_ha, out / name)
        self.net = dict(card=card, servers=servers, radio=radio, time=clock)
        self.direct, self.modules = direct, modules
        self.tools = Tools()
        self.tools.tv = self
        self.asked = 0

    def ramdisk(self):
        folder, program = 0o040755, 0o100755
        files = [(n, folder, b"", (0, 0)) for n in ("dev", "proc", "sys", "usb", "ct1105", "ct1105/modules")]
        files += [("dev/console", 0o020600, b"", (5, 1)),
                  ("init", program, (out / "start").read_bytes(), (0, 0)),
                  ("keyboard_init", program, (self.out / "keyboard_init").read_bytes(), (0, 0)),
                  ("ct1105/run-ha", program, run_ha.read_bytes(), (0, 0))]
        if self.direct:
            files.append(("installer", program, (out / "start-direct").read_bytes(), (0, 0)))
        else:
            real = Path(os.environ["INSTALLER"]).read_bytes()
            files += [("installer", program, real, (0, 0)), ("real-installer", program, real, (0, 0))]
        for module in sorted(Path(self.modules).glob("*.ko")) if self.modules else ():
            files.append((f"ct1105/modules/{module.name}", 0o100644, module.read_bytes(), (0, 0)))
        return files

    def wait(self, text, timeout=180, fail=("Kernel panic", SAY + "failed: ")):
        return super().wait(text, timeout, fail)

    def ask(self, path, timeout):
        self.asked += 1
        self._do("http", path=path, file=f"http{self.asked}", seconds=timeout)
        return f"http{self.asked}"

    def http(self, path, timeout=120):
        name = self.ask(path, timeout)
        end = time.monotonic() + timeout + 10
        while not (self.run / name).exists():
            if self.off or time.monotonic() > end:
                raise vtv.VirtualTVError(f"no answer to {path}")
            time.sleep(0.1)
        report = {}
        for line in (self.run / name).read_text().splitlines():
            key, _, value = line.partition("=")
            report.setdefault(key, []).append(value)
        if "error" in report:
            raise vtv.VirtualTVError(f"{path}: {report['error']}")
        return {key: value[0] if len(value) == 1 else value for key, value in report.items()}

    def qmp(self, name, **arguments):
        self._do("qmp", name=name, arguments=arguments)

    def answers(self, timeout=300):
        return self.wait(f"{SAY}Home Assistant answers on port 8123", timeout)


def build():
    tools = vtv.Tools()
    tools.clang(HERE / "ha_stub.c", "-o", out / "python3")
    tools.clang(HERE / "start.c", "-o", out / "start")
    tools.clang("-DDIRECT", HERE / "start.c", "-o", out / "start-direct")
    for version in ("2026.12.4", "2027.1.0"):
        folder = out / f"stick-{version}"
        if (folder / "ct1105-ha/ha.txt").exists():
            continue
        folder.mkdir(exist_ok=True)
        subprocess.run([os.environ.get("GO", "go"), "test", "-count=1", "-run", "^TestStick$", "."], check=True,
                       cwd=HERE.parents[3] / "tools/usb-oneclick/hausb", stdout=subprocess.DEVNULL,
                       env=dict(os.environ, HAUSB_STICK=str(folder), HAUSB_PYTHON3=str(out / "python3"), HAUSB_VERSION=version,
                                CGO_ENABLED="0", GOTOOLCHAIN="local", GOPROXY="off"))


def files(version="2026.12.4", **other):
    folder = out / f"stick-{version}/ct1105-ha"
    return {f"ct1105-ha/{name}": other.get(name.replace(".", "_"), folder / name) for name in ("rootfs.img", "data.000", "ha.txt")}


def copy_data(stick, name="ct1105-ha/data.000"):
    """The data image as it is on the stick now."""
    path = out / "data.now"
    size = stick.files()[name]
    with open(path, "wb") as f:
        for at in range(0, size, 64 * MIB):
            piece = stick.read(name, at, min(64 * MIB, size - at))
            if piece.strip(b"\0"):
                f.seek(at)
                f.write(piece)
        f.truncate(size)
    return path


def fsck(path):
    """e2fsck's verdict without changing anything: 0 when the file system is whole."""
    done = subprocess.run([E2FS / "e2fsck", "-fn", path], capture_output=True, text=True)
    return done.returncode, done.stdout + done.stderr


def first():
    stick = Stick.create(out / "stick.img", 4 * GIB, files())
    with TV(stick, "first") as tv:
        tv.wait(SAY + "version 2026.12.4 is ready to start")
        tv.screenshot(out / "1-network.png")
        tv.wait(SAY + "DHCP: address received")
        tv.wait(SAY + "the clock is set")
        tv.wait(SAY + "Home Assistant started")
        time.sleep(1.5)
        tv.screenshot(out / "2-starting.png")
        tv.answers()
        time.sleep(1.5)
        tv.screenshot(out / "3-ready.png")
        r = tv.http("/report")
        (out / "report.json").write_text(json.dumps(r, indent=1))
        expect(r["arguments"].split() == ["python3", "-m", "homeassistant", "--config", "/config"], "started as the image does")
        expect(r["folder"] == "/config" and r["user"] == "0:0" and r["HOME"] == "/root", "folder, user and HOME")
        expect(r["LANG"] == "C.UTF-8" and r["UV_SYSTEM_PYTHON"] == "true" and r["PATH"].startswith("/usr/local/bin"), "environment of the image")
        expect(r["LD_PRELOAD"].endswith("libjemalloc.so.2") and "background_thread" in r["MALLOC_CONF"], "jemalloc is asked for")
        expect(0 <= int(r["time"]) - TIME < 600, "the clock follows the time server")
        expect(r["resolv"] == "nameserver 10.0.2.3|" and "ct1105-ha" in r["hosts"] and r["host"] == "ct1105-ha", "name server, hosts and host name")
        mounts = {m.split()[1]: m.split() for m in r["mount"]}
        expect(mounts["/"][2] == "overlay" and mounts["/config"][2] == "ext4" and mounts["/media"][2] == "ext4", "overlay root, ext4 for the data")
        expect(all(mounts[m][3].startswith("ro") for m in ("/sys", "/proc/sys", "/proc/sysrq-trigger", "/dev", "/etc/hosts")), "read-only system folders")
        expect(r["CapBnd"] == "00000000a00025fb" and r["CapEff"] == r["CapBnd"] and r["NoNewPrivs"] == "1", "only the rights of a container")
        expect("zram0" in r["swaps"], "compressed swap")
        expect("eth0" in r["inet6"] and all(a.startswith(("fe80", "0000")) for a in r["inet6"].strip("|").split("|")),
               "no IPv6 address that can be reached from outside")
        expect(not re.search(r"sd|mmc|loop|dm-|kmsg|ttyAMA|i2c|dri|input", r["dev"]), f"/dev holds only: {r['dev'].strip()}")
        expect(int(r["size"]) > 1.9e9, "size of the data image")
        e = tv.http("/escape")
        expect(all(e[k] not in ("possible", "good") for k in ("mknod", "mknod-dev", "remount", "chroot", "sysrq", "sysctl", "irq", "bus", "fs", "root", "init")),
               "no device nodes, mounts, chroot, sysrq, sysctl or look at run-ha")
        expect(e["null"] == e["random"] == e["pty"] == "good", "null, urandom and pseudo terminals work")

        tv.http("/install")
        tv.http("/orphan")
        try:
            tv.http("/exit/100")
        except vtv.VirtualTVError:
            pass
        tv.wait(re.compile(r"ended with code 100 .* next start in 0 s"))
        tv.answers()
        r = tv.http("/report")
        expect(r["starts"] == "2" and r["installed"] == "a package", "code 100: started again at once, changes to the image kept")
        try:
            tv.http("/crash")
        except vtv.VirtualTVError:
            pass
        tv.wait(re.compile(r"ended by signal 11 .* next start in 5 s"))
        time.sleep(1.5)
        tv.screenshot(out / "4-crashed.png")
        tv.answers()
        tv.http("/noise/5000", 300)
        tv.http("/owner")
        time.sleep(31)
        tv.screenshot(out / "5-owner.png")
        tv.key("ok")
        time.sleep(1.5)
        tv.screenshot(out / "6-menu.png")
        tv.key("right", "ok")
        tv.wait(SAY + "stopping Home Assistant")
        tv.wait(re.compile(r"ended with code 0 .* next start in 0 s"))
        tv.answers()
        expect(tv.http("/report")["clean"] == "yes", "restart from the menu: Home Assistant stopped cleanly")
        tv.key("ok", "left", "ok")
        tv.wait(SAY + "unmounting: all closed")
        tv.wait(SAY + "switching off")
        time.sleep(1)
        tv.screenshot(out / "7-off.png")
        expect(tv.wait_off(60) == "guest-shutdown", "switched off after a clean end")
    code, text = fsck(copy_data(stick))
    expect(code == 0 and "recovery" not in text, "data image is clean and unmounted")
    done = subprocess.run([E2FS / "debugfs", "-R", "ls -l /log", out / "data.now"], capture_output=True, text=True).stdout
    sizes = {line.split()[-1]: int(line.split()[5]) for line in done.splitlines() if "ha.log" in line}
    expect(len(sizes) == 2 and max(sizes.values()) <= 2 * MIB, f"log limited: {sizes}")
    return stick


def again():
    stick = Stick(out / "stick.img")
    with TV(stick, "again", clock=TIME + 86400) as tv:
        tv.wait(SAY + "DHCP: asking for the last address")
        tv.answers()
        r = tv.http("/report")
        expect(r["clean"] == "yes" and r["installed"] == "a package" and r["tmp"] == "(missing)", "data kept, /tmp emptied")
        starts = int(r["starts"])
        expect(tv.http("/write/48", 300)["write"] == "good", "48 MiB written and synced")
        tv.ask("/noise/200000", 300)
        time.sleep(6)
        expect(tv.cut_power() == "power cut", "power cut while writing")
    code, text = fsck(copy_data(stick))
    print("  e2fsck after the cut, without journal replay:", code, re.sub(r"\s+", " ", text)[:160])
    with TV(stick, "after-cut") as tv:
        tv.answers()
        expect(any("recovery complete" in line or "recovering journal" in line for _, line in tv.lines), "the journal was replayed")
        r = tv.http("/report")
        expect(int(r["starts"]) == starts + 1 and r["clean"] == "(missing)", "started again after the cut")
        expect(tv.http("/check", 300)["check"] == "48 of 48", "synced data is whole")
        expect(int(r["time"]) >= TIME, "time")
        tv.key("ok", "right", "right", "ok")
        tv.wait(SAY + "rebooting")
        expect(tv.wait_off(60) == "guest-reset", "rebooted from the menu")
    code, text = fsck(copy_data(stick))
    expect(code == 0 and "recovery" not in text, "data image is whole again")


def update():
    """The PC tool replaces rootfs.img and ha.txt and leaves the data."""
    old = Stick(out / "stick.img")
    data = copy_data(old)
    stick = Stick.create(out / "stick2.img", 4 * GIB, files("2027.1.0", data_000=data))
    with TV(stick, "update") as tv:
        tv.wait(SAY + "another image: removing the changes to the old one")
        tv.answers()
        r = tv.http("/report")
        expect(r["image"] == "2027.1.0" and r["installed"] == "(missing)" and int(r["starts"]) > 3, "new image, old data, no old changes")


def parts():
    """The data image in two files, joined by device mapper."""
    content, half = in_two()
    stick = Stick.create(out / "stick3.img", 4 * GIB, content)
    with TV(stick, "parts") as tv:
        tv.answers()
        r = tv.http("/report")
        expect(int(r["size"]) > 1.9e9 and any(m.startswith("/dev/dm-0 /config ") for m in r["mount"]), "two files, one file system")
        expect(tv.http("/write/300", 600)["write"] == "good" and tv.http("/check", 300)["check"] == "300 of 300", "300 MiB written and read")
        tv.key("ok", "left", "left", "ok")
        tv.wait(SAY + "unmounting: all closed")
        tv.wait_off(60)


def in_two():
    source = out / "stick-2026.12.4/ct1105-ha"
    half = [out / "half0", out / "half1"]
    with open(source / "data.000", "rb") as f:
        for path in half:
            with open(path, "wb") as g:
                for at in range(0, GIB, 64 * MIB):
                    piece = f.read(64 * MIB)
                    if piece.strip(b"\0"):
                        g.seek(at)
                        g.write(piece)
                g.truncate(GIB)
    text = (source / "ha.txt").read_text().replace("data.000 2147483648\n", f"data.000 {GIB}\ndata.001 {GIB}\n")
    return {"ct1105-ha/rootfs.img": source / "rootfs.img", "ct1105-ha/data.000": half[0], "ct1105-ha/data.001": half[1],
            "ct1105-ha/ha.txt": text.encode()}, half


def clock():
    """No time server answers: Home Assistant starts all the same after three minutes, and the screen says so."""
    stick = Stick.create(out / "stick4.img", 4 * GIB, files())
    with TV(stick, "clock", servers=False) as tv:
        tv.wait(SAY + "DHCP: address received")
        begun = time.monotonic()
        tv.wait(SAY + "no time server answers")
        tv.wait(SAY + "Home Assistant started", 400)
        expect(150 < time.monotonic() - begun < 260, f"started after {time.monotonic() - begun:.0f} s without a time server")
        tv.answers()
        time.sleep(1.5)
        tv.screenshot(out / "8-no-clock.png")
        made = int(re.search(r"^made (\d+)", (out / "stick-2026.12.4/ct1105-ha/ha.txt").read_text(), re.M)[1])
        expect(int(tv.http("/report")["time"]) >= made, "the clock is at least as late as the stick")
        time.sleep(max(0, 310 - (time.monotonic() - begun)))
        tv.screenshot(out / "9-dark.png")
        tv.key("ok")
        time.sleep(1)
        tv.screenshot(out / "10-awake.png")
        expect((out / "9-dark.png").stat().st_size < 20000 < (out / "10-awake.png").stat().st_size, "dark after five minutes, awake by a key")


def broken():
    """Everything wrong on the stick leads back to the installer with a reason; nothing stays mounted."""
    good = files()
    text = good["ct1105-ha/ha.txt"].read_text()
    image = bytearray(good["ct1105-ha/rootfs.img"].read_bytes())
    image[1024:1152] = bytes(128)
    cases = {
        "no-info": {**good, "ct1105-ha/ha.txt": b"ct1105-ha 1\n"},
        "size": {**good, "ct1105-ha/ha.txt": text.replace("data.000 2147483648", "data.000 2147483647").encode()},
        "image": {**good, "ct1105-ha/rootfs.img": bytes(image)},
        "data": {**good, "ct1105-ha/data.000": out / "zeros"},
        "data-in-two": {**in_two()[0], "ct1105-ha/data.000": out / "zeros1"},       # mounted over device mapper
        "second-missing": {name: path for name, path in in_two()[0].items() if name != "ct1105-ha/data.001"},
    }
    for name, size in (("zeros", 2 * GIB), ("zeros1", GIB)):
        with open(out / name, "wb") as f:
            f.truncate(size)
    for name, content in cases.items():
        stick = Stick.create(out / "stick5.img", 4 * GIB, content)
        with TV(stick, f"broken-{name}") as tv:
            line = tv.wait("test: --run-failed ", fail=("Kernel panic",))
            expect("USB" in line and not any("still in use" in l for _, l in tv.lines), f"{name}: {line.split('--run-failed ')[1]}")


def damaged():
    """An error in the data file system while Home Assistant runs: the screen has to say that nothing is saved any more."""
    image, junk = out / "data.damaged", out / "junk"
    subprocess.run(["cp", "-c", files()["ct1105-ha/data.000"], image], check=True)
    junk.write_bytes(os.urandom(40960))
    for command in ("mkdir config", "write junk config/rotten", "set_inode_field config/rotten block[0] 0"):
        # debugfs splits its command at spaces, so the folder may not be in it.
        subprocess.run([E2FS / "debugfs", "-w", "-R", command, image], check=True, capture_output=True, cwd=out)
    expect("corrupt extent header" in fsck(image)[1], "a file in the image is damaged")
    stick = Stick.create(out / "stick10.img", 4 * GIB, files(data_000=image))
    with TV(stick, "damaged") as tv:
        tv.answers()
        time.sleep(2)
        tv.screenshot(out / "14-before.png")
        expect(tv.http("/rotten")["read"] == "Structure needs cleaning", "the damaged file cannot be read")
        tv.wait(SAY + "the data file system has stopped after an error", 90)
        time.sleep(2)
        tv.screenshot(out / "15-damaged.png")
        tv.key("ok", "left", "left", "ok")
        expect(tv.wait_off(90) == "guest-reset", "the menu still reboots the TV")


def pulled():
    stick = Stick.create(out / "stick6.img", 4 * GIB, files())
    with TV(stick, "back") as tv:
        tv.answers()
        tv.unplug()
        tv.wait(SAY + "the USB stick is gone")
        time.sleep(20)
        expect(not tv.off, "without the stick the TV waits")
        tv.plug()
        expect(tv.wait_off(60) == "guest-reset", "the stick is back: the TV reboots by itself")
    with TV(stick, "pulled") as tv:
        tv.answers()
        tv.unplug()
        tv.wait(SAY + "the USB stick is gone")
        time.sleep(2)
        tv.screenshot(out / "11-pulled.png")
        tv.key("ok")
        expect(tv.wait_off(60) == "guest-reset", "stick pulled: message, then reboot by a key")


def radio():
    """A USB radio stick (QEMU's FTDI adapter). MODULES is a folder of modules for the kernel used here."""
    stick = Stick.create(out / "stick7.img", 4 * GIB, files())
    with TV(stick, "radio", radio=True, modules=os.environ.get("MODULES")) as tv:
        tv.wait(SAY + "serial device ttyUSB0")
        tv.answers()
        r = tv.http("/report")
        expect("ttyUSB0" in r["dev"].split() and r["serial"].startswith("usb-"), f"radio stick: {r['serial']}")
        tv.qmp("device_del", id="radio0")
        time.sleep(8)
        r = tv.http("/report")
        expect("ttyUSB0" not in r["dev"] and not r["serial"].strip(), "pulled out: gone from /dev")


def installer():
    """The whole way: the real installer starts run-ha by itself, and takes it back when it fails."""
    emmc = Emmc.create(out / "emmc.img", stock_regions(slot=2))
    os.truncate(out / "emmc.img", 8 * GIB)      # QEMU's SD card wants a power of two
    before = emmc.sha256(0, 64 * MIB)
    stick = Stick.create(out / "stick8.img", 4 * GIB, {**files(), "ct1105-run.txt": b"ha\n"})
    with TV(stick, "installer", emmc=emmc, direct=False) as tv:
        tv.wait("ct1105-install: starting ha from sda1")
        tv.answers()
        expect("mmcblk" not in tv.http("/report")["dev"], "handed over by the installer")
        tv.key("ok", "left", "ok")
        tv.wait_off(90)
    expect(emmc.sha256(0, 64 * MIB) == before, "first 64 MiB of the internal storage unchanged")
    stick = Stick.create(out / "stick8.img", 4 * GIB, {**files(), "ct1105-run.txt": b"ha\n", "ct1105-ha/rootfs.img": b"x"})
    with TV(stick, "installer-failed", emmc=emmc, direct=False) as tv:
        tv.wait("ct1105-install: starting ha from sda1")
        tv.wait(SAY + "failed: ", fail=("Kernel panic",))
        tv.wait("ct1105-install: failed: ", fail=("Kernel panic",))
        time.sleep(2)
        tv.screenshot(out / "12-failed.png")
        tv.key("ok")
        expect(tv.wait_off(60) == "guest-reset", "a failed start comes back to the installer, then reboots")


def alone():
    """No network card at all: Home Assistant starts after ten minutes, for radio sticks that need no network."""
    stick = Stick.create(out / "stick9.img", 4 * GIB, files())
    with TV(stick, "alone", card=False) as tv:
        tv.wait(SAY + "version 2026.12.4 is ready to start")
        time.sleep(3)
        tv.screenshot(out / "13-alone.png")
        begun = time.monotonic()
        tv.answers(800)
        expect(540 < time.monotonic() - begun < 700, f"started after {time.monotonic() - begun:.0f} s without a network")


def main():
    names = sys.argv[3:] or ["first", "again", "update", "parts", "clock", "broken", "damaged", "pulled", "radio", "installer", "alone"]
    out.mkdir(parents=True, exist_ok=True)
    build()
    for name in names:
        print(name, flush=True)
        begun = time.monotonic()
        globals()[name]()
        print(f"{name}: passed in {time.monotonic() - begun:.0f} s", flush=True)


if __name__ == "__main__":
    main()
