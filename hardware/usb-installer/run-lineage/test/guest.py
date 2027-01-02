#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Starts the TV's own kernel in QEMU (inside the project's Lima VM) with USB disks and no eMMC at all.

Used by boot_test.py. The QEMU build and the VM are the ones vm/virtual_tv.py uses; this file differs from it in
three points: the shipped kernel Image instead of a rebuilt one, 2 GiB of memory, and a console that takes input.
An eMMC can be attached for one test, but then the rebuilt kernel is needed: the shipped one has no driver for it.
When this process ends, or its connection breaks, the QEMU ends too.
"""
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "vm"))
sys.path.insert(0, str(HERE.parents[1]))
from virtual_tv import Tools, VirtualTVError  # noqa: E402

# What runs in the VM: one QEMU, its console on standard input and output.
AGENT = r'''
import json, os, socket, subprocess, sys, tempfile, threading, time
run, tmp = sys.argv[1], tempfile.mkdtemp()
spec = json.load(open(run + "/spec.json"))
env = dict(os.environ, LD_LIBRARY_PATH=run + "/lib")
os.chmod(run + "/qemu", 0o755)
machine = "virt,gic-version=2,virtualization=on"
emu = [run + "/qemu", "-no-user-config", "-nodefaults", "-accel", "tcg,thread=multi,tb-size=%d" % spec["tb"], "-cpu", "cortex-a53",
       "-smp", str(spec["cpus"]), "-m", "3072M", "-display", "none", "-nic", "none", "-no-reboot",
       "-chardev", "stdio,id=console,signal=off", "-serial", "chardev:console",
       "-qmp", "unix:" + tmp + "/qmp,server=on,wait=off"]
dtb = tmp + "/virt.dtb"
subprocess.run(emu + ["-machine", machine + ",dumpdtb=" + dtb], env=env, check=True, stdin=subprocess.DEVNULL,
               stdout=subprocess.DEVNULL)
def put(*args):
    subprocess.run(["fdtput", *args], check=True)
put("-t", "s", dtb, "/", "model", spec["model"])
put("-cp", dtb, "/reserved-memory")
for name, value in (("#address-cells", "2"), ("#size-cells", "2")):
    put("-t", "x", dtb, "/reserved-memory", name, value)
put(dtb, "/reserved-memory", "ranges")
# The shipped kernel writes early messages to the board's UART at f8b00000 and its drivers look at a few more fixed
# addresses up there. RAM that Linux may not use stands in for all of them, and leaves the 2 GiB a TV has.
put("-cp", dtb, "/reserved-memory/board@c0000000")
put("-t", "x", dtb, "/reserved-memory/board@c0000000", "reg", "0", "c0000000", "0", "40000000")
put(dtb, "/reserved-memory/board@c0000000", "no-map")
# A 1920x1080 screen for the simpledrm driver, in the same memory.
put("-t", "x", dtb, "/chosen", "#address-cells", "2")
put("-t", "x", dtb, "/chosen", "#size-cells", "2")
put(dtb, "/chosen", "ranges")
screen = "/chosen/framebuffer@c0000000"
put("-cp", dtb, screen)
put("-t", "s", dtb, screen, "compatible", "simple-framebuffer")
put("-t", "x", dtb, screen, "reg", "0", "c0000000", "0", "7e9000")
for name, value in (("width", "1920"), ("height", "1080"), ("stride", "7680")):
    put("-t", "u", dtb, screen, name, value)
put("-t", "s", dtb, screen, "format", "x8r8g8b8")
emu += ["-device", "qemu-xhci,id=xhci,p2=8,p3=8"]
if spec["emmc"]:
    emu += ["-blockdev", json.dumps({"driver": "raw", "node-name": "emmc", "file": {"driver": "file", "filename": run + "/emmc.img"}}),
            "-device", "sdhci-pci,id=host", "-device", "emmc,drive=emmc,bus=sd-bus"]
for number, disk in enumerate(spec["disks"]):
    emu += ["-blockdev", json.dumps({"driver": "raw", "node-name": "d%d" % number, "discard": "unmap", "detect-zeroes": "unmap",
                                     "cache": {"direct": False, "no-flush": True},
                                     "file": {"driver": "file", "filename": run + "/" + disk, "discard": "unmap",
                                              "cache": {"direct": False, "no-flush": True}}}),
            "-device", "usb-storage,id=u%d,drive=d%d,bus=xhci.0,port=%d" % (number, number, number + 1)]
emu += ["-machine", machine, "-dtb", dtb, "-kernel", run + "/Image", "-initrd", run + "/initrd", "-append", spec["cmdline"]]
qemu = subprocess.Popen(emu, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
def feed():
    """One JSON value per line: a string is typed on the console, an object is a QMP command."""
    for _ in range(200):
        try:
            qmp = socket.socket(socket.AF_UNIX)
            qmp.connect(tmp + "/qmp")
            break
        except OSError:
            time.sleep(0.05)
    answers = qmp.makefile("rb")
    def command(value):
        qmp.sendall(json.dumps(value).encode() + b"\n")
        while "event" in (answer := json.loads(answers.readline())):
            pass
        return json.dumps(answer).encode()
    answers.readline()
    command({"execute": "qmp_capabilities"})
    for line in sys.stdin:
        value = json.loads(line)
        if isinstance(value, str):
            qemu.stdin.write(value.encode())
            qemu.stdin.flush()
        else:
            os.write(1, b"\n[qmp %s]\n" % command(value))
    qemu.kill()
threading.Thread(target=feed, daemon=True).start()
while True:
    data = os.read(qemu.stdout.fileno(), 65536)
    if not data:
        break
    os.write(1, data)
os.write(1, b"\n[qemu exit %d]\n" % qemu.wait())
os._exit(0)
'''

# The command line of the shipped device tree without the eMMC partition table and the serial number.
CMDLINE = ("console=ttyAMA0,115200n8 loglevel=7 ignore_loglevel printk.devkmsg=on rdinit=/init clk_ignore_unused "
           "stack_depot_disable=on cgroup_disable=pressure kasan.stacktrace=off audit=0 bootconfig "
           "androidboot.selinux=permissive panic=5")


class Guest:
    """with Guest(image, initrd, [disk, ...], log) as g: g.wait(pattern, seconds); g.type("id")"""
    def __init__(self, kernel, initrd, disks, log, cpus=4, cmdline="", tb=512, emmc=None,
                 model="Kaonmedia CT1105-SB (Hi3798CV200)"):
        tools = Tools()
        self.log = Path(log)
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.run = tools.work / f"ct1105-runlineage-{os.getpid()}-{secrets.token_hex(4)}"
        (self.run / "lib").mkdir(parents=True)
        self.lines, self.seen, self.ended = [], 0, False
        self.news = threading.Condition()
        try:
            for source, name in ((tools.qemu / "qemu-system-aarch64", "qemu"), (kernel, "Image"), (initrd, "initrd"),
                                 *((lib, f"lib/{lib.name}") for lib in (tools.qemu / "lib").iterdir())):
                subprocess.run(["cp", "-c", str(source), str(self.run / name)], check=True)
            for number, disk in enumerate(disks):
                os.link(Path(disk).resolve(), self.run / f"disk{number}.img")     # the same file: writes stay in it
            if emmc:
                os.link(Path(emmc).resolve(), self.run / "emmc.img")
            (self.run / "agent.py").write_text(AGENT)
            (self.run / "spec.json").write_text(json.dumps(dict(
                emmc=bool(emmc), cpus=cpus, tb=tb, model=model, disks=[f"disk{n}.img" for n in range(len(disks))],
                cmdline=f"{CMDLINE} {cmdline}".strip())))
            where = f"/work/{self.run.name}"
            command, options = tools.shell("python3", "-u", f"{where}/agent.py", where)
            self.agent = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=open(str(self.log) + ".err", "wb"), start_new_session=True, **options)
        except BaseException:
            shutil.rmtree(self.run, ignore_errors=True)
            raise
        self.started = time.monotonic()
        threading.Thread(target=self._listen, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _listen(self):
        rest = b""
        with open(self.log, "wb") as log:
            while True:
                data = os.read(self.agent.stdout.fileno(), 65536)
                if not data:
                    break
                log.write(data)
                log.flush()
                *lines, rest = (rest + data).split(b"\n")
                with self.news:
                    self.lines += [line.rstrip(b"\r").decode("utf-8", "replace") for line in lines]
                    self.news.notify_all()
        with self.news:
            self.ended = True
            self.news.notify_all()

    def wait(self, pattern, seconds, fail=r"Kernel panic"):
        """The next console line that matches pattern. Raises when a line matches fail, at the end and at the time limit."""
        deadline = time.monotonic() + seconds
        with self.news:
            while True:
                while self.seen < len(self.lines):
                    line = self.lines[self.seen]
                    self.seen += 1
                    if re.search(pattern, line):
                        return line
                    if fail and re.search(fail, line):
                        raise VirtualTVError(f"{line}\n(log: {self.log})")
                if self.ended:
                    raise VirtualTVError(f"the guest ended while waiting for {pattern!r} (log: {self.log})")
                left = deadline - time.monotonic()
                if left <= 0:
                    raise VirtualTVError(f"no {pattern!r} within {seconds} s (log: {self.log})")
                self.news.wait(left)

    def wait_end(self, seconds):
        deadline = time.monotonic() + seconds
        with self.news:
            while not self.ended:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise VirtualTVError(f"the guest still runs after {seconds} s (log: {self.log})")
                self.news.wait(left)
        return self.lines[-1] if self.lines else ""

    def _send(self, value):
        self.agent.stdin.write(json.dumps(value).encode() + b"\n")
        self.agent.stdin.flush()

    def type(self, text):
        self._send(text + "\n")

    def screenshot(self, path):
        """The screen as PNG, as the kernel has it in memory."""
        name, width, height = "screen.raw", 1920, 1080
        before, self.seen = self.seen, len(self.lines)
        self._send({"execute": "pmemsave", "arguments": {"val": 0xC0000000, "size": width * height * 4,
                                                         "filename": f"/work/{self.run.name}/{name}"}})
        self.wait(r"^\[qmp ", 60, fail=None)
        self.seen = before                  # the console lines that came meanwhile are still to be waited for
        raw = (self.run / name).read_bytes()
        rgb = bytearray(width * height * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = raw[2::4], raw[1::4], raw[0::4]
        rows = b"".join(b"\0" + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
                               chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))

    def unplug(self, disk=0):
        """Pulls a USB disk out."""
        self._send({"execute": "device_del", "arguments": {"id": f"u{disk}"}})

    def shell(self, command, seconds=60):
        """Runs a command on the serial root shell and returns its output lines, without the kernel's in between."""
        mark = secrets.token_hex(4)
        self.type(f"echo ST''ART-{mark}; {command}; echo E''ND-{mark}")
        self.wait(f"START-{mark}", seconds, fail=None)
        start = self.seen
        self.wait(f"END-{mark}", seconds, fail=None)
        return [line for line in self.lines[start:self.seen - 1] if not re.match(r"\[ *\d+\.\d+\]", line)]

    def close(self):
        if self.agent.poll() is None:
            try:
                self.agent.stdin.close()
                self.agent.wait(20)
            except (OSError, subprocess.TimeoutExpired):
                self.agent.kill()
        shutil.rmtree(self.run, ignore_errors=True)


if __name__ == "__main__":
    # guest.py KERNEL INITRD LOG SECONDS DISK...
    with Guest(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[5:], sys.argv[3]) as g:
        print(g.wait_end(float(sys.argv[4])))
