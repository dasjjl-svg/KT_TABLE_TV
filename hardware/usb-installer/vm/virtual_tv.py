#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""A virtual TV that runs the real USB installer: QEMU with an emulated eMMC, a USB stick and a screen.

Library:
    import virtual_tv as vtv
    emmc = vtv.Emmc.create("emmc.img", vtv.stock_regions(slot=2))
    stick = vtv.Stick.create("stick.img", 8 << 30, {"ct1105.img": b"x", **vtv.helper_folder(emmc)})
    emmc.write(vtv.MIB, vtv.usb_env())
    with vtv.TV(emmc, stick, vtv.build_installer("build"), "run1") as tv:
        tv.ready()
        tv.key("right", "ok", "right")
        tv.screenshot("run1/backup.png")
        tv.cut_when(stick_bytes=30 << 20)
        tv.key("ok")
        tv.wait_off()

Command line: virtual_tv.py emmc|stick|ls|installer|run --help

Runs on the Mac. QEMU itself runs in the project's Lima VM; see README.md for the files it needs.
"""
import argparse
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from images import *  # noqa: E402,F403  (one import for the scenarios)
from images import LINEAGE_LAYOUT, MIB, Emmc, Stick, blkdevparts, lineage_regions, stock_regions  # noqa: E402

HERE = Path(__file__).resolve().parent
INSTALLER_SOURCE = HERE.parent
sys.path.insert(0, str(INSTALLER_SOURCE))
from make_boot_image import BOOTCONFIG_MAGIC, PAGE, cpio, pad  # noqa: E402

MODEL_SB = "Kaonmedia CT1105-SB (Hi3798CV200)"
MODEL_BW = "Kaonmedia CT1105-BW (Hi3798CV200)"
KEYS = {"up": 103, "down": 108, "left": 105, "right": 106, "ok": 28, "volumeup": 115, "volumedown": 114, "back": 158}
SAY = "ct1105-install: "

# The command line of the shipped device tree (boot.img and ct1105.img, v1.1.7), with three changes for
# the VM: no board earlycon, every kernel message on the console and no rate limit on the installer's log.
CMDLINE = ("console=ttyAMA0,115200n8 loglevel=5 printk.devkmsg=on rdinit=/init clk_ignore_unused "
           "stack_depot_disable=on cgroup_disable=pressure kasan.stacktrace=off audit=0 bootconfig "
           "androidboot.selinux=permissive mtdparts=hi_sfc:1M(fastboot),1M(bootenv),1M(bootargs) "
           f"blkdevparts={blkdevparts(LINEAGE_LAYOUT)} androidboot.hardware=bigfish "
           "androidboot.fstab_suffix=bigfish androidboot.verifiedbootstate=orange ignore_loglevel panic=1")


class VirtualTVError(Exception):
    pass


def _project():
    for folder in HERE.parents:
        if (folder / "hardware/tooling/lima/bin/limactl").exists():
            return folder
    return Path("/nonexistent")


class Tools:
    """Where the parts outside the repository are. Every path can be set in the environment."""
    def __init__(self):
        project = _project()
        runtime = project / "runtime"

        def path(name, default):
            value = Path(os.environ.get(name, default))
            if not value.exists():
                raise VirtualTVError(f"{value} is missing; set {name}")
            return value

        self.limactl = path("CT1105_VTV_LIMACTL", project / "hardware/tooling/lima/bin/limactl")
        self.lima_home = path("LIMA_HOME", runtime / "abi-linux/l")
        self.vm = os.environ.get("CT1105_VTV_VM", "abi")
        # The folder of the Mac that the VM sees as /work. Images must be on the same volume.
        self.work = path("CT1105_VTV_WORK", runtime / "lineage-23.2/host/abi-linux-run02/work")
        # qemu-system-aarch64 11.2 and its lib folder: build_qemu.sh, or an unpatched one that is 20 times slower.
        fast = runtime / "ct1105-v118-bw-restore/vm/qemu"
        self.qemu = path("CT1105_VTV_QEMU", fast if fast.exists() else runtime / "ct1105-v113-tee/sdk-qemu/baseline")
        # The TV's kernel, rebuilt with a PCI SD host controller for QEMU.
        self.kernel = path("CT1105_VTV_KERNEL", runtime / "ct1105-init-bl31-20270101/linux/Image")
        self.ndk = path("ANDROID_NDK_HOME", project / "hardware/tooling/android/android-ndk-r30")

    def clang(self, *arguments):
        found = list(self.ndk.glob("toolchains/llvm/prebuilt/*/bin/aarch64-linux-android31-clang"))
        if not found:
            raise VirtualTVError(f"no AArch64 clang in {self.ndk}")
        subprocess.run([str(found[0]), "-static", "-Os", "-s", "-Wall", "-Wextra", *map(str, arguments)], check=True)

    def shell(self, *command, **options):
        return [str(self.limactl), "shell", "--workdir", "/", self.vm, "--", *command], dict(
            options, env=dict(os.environ, LIMA_HOME=str(self.lima_home)))


# ---- the installer binary ----

def installer_from_image(image, output):
    """Takes the installer out of ct1105.img: /init of the gzip archive that make_boot_image.py puts into the ramdisk."""
    data = Path(image).read_bytes()
    kernel, _, ramdisk = struct.unpack_from("<3I", data, 8)
    at = PAGE + pad(kernel, PAGE)
    ramdisk = data[at:at + ramdisk]
    for match in re.finditer(rb"\x1f\x8b\x08\0\0\0\0\0", ramdisk):
        try:
            files = zlib.decompressobj(31).decompress(ramdisk[match.start():])
        except zlib.error:
            continue                                # these bytes were part of another archive
        at = 0
        while files[at:at + 6] == b"070701":
            fields = [int(files[at + 6 + 8 * i:at + 14 + 8 * i], 16) for i in range(13)]
            name = files[at + 110:at + 110 + fields[11] - 1].decode()
            start = pad(at + 110 + fields[11], 4)
            if name == "init":
                Path(output).write_bytes(files[start:start + fields[6]])
                return Path(output)
            at = pad(start + fields[6], 4)
    raise VirtualTVError(f"{image} holds no /init")


def build_installer(out, source=INSTALLER_SOURCE, manifest_sha256=None, defines=None):
    """Builds source/installer.c unchanged into the folder out, as build.sh does, and returns the binary.

    manifest_sha256 pins another (synthetic) payload; defines is {macro: C text} for further macros that
    installer.c lets the compiler set. FONT and PYTHON are the variables of build.sh.
    """
    tools, source, out = Tools(), Path(source), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    python = os.environ.get("PYTHON", str(_project() / "runtime/ct1105-v115-local/venv/bin/python3"))
    font = os.environ.get("FONT", str(_project() / "runtime/usb-emmc-20261226/in/system/system/fonts/NotoSansCJK-Regular.ttc"))
    subprocess.run([python, str(source / "gen_font.py"), font, str(out / "font_data.h"),
                    *(str(path) for name in ("installer.c", "stock.h", "run-lineage/*.[ch]", "run-ha/*.[ch]")
                      for path in sorted(source.glob(name)))],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run([python, str(source / "gen_logo.py"), str(source / "logo.png"), str(out / "logo_data.h")],
                   check=True, stdout=subprocess.DEVNULL)
    macros = dict(defines or {})
    if manifest_sha256:
        macros["CT1105_MANIFEST_SHA256"] = f'"{manifest_sha256}"'
    tools.clang(f"-I{out}", *(f"-D{name}={value}" for name, value in macros.items()), source / "installer.c",
                "-o", out / "installer")
    return out / "installer"


def _bootconfig():
    """The block the shipped ramdisks end with; the command line asks for one."""
    text = (b'androidboot.hardware = "bigfish"\nandroidboot.fstab_suffix = "bigfish"\n'
            b'androidboot.selinux = "permissive"\nandroidboot.verifiedbootstate = "orange"\n')
    text = text.ljust(pad(len(text), 4), b"\0")
    return text + struct.pack("<II", len(text), sum(text)) + BOOTCONFIG_MAGIC


# ---- the virtual TV ----

class TV:
    """One power-on. The images keep what was written; start another TV on them for the next boot.

    emmc, stick  Emmc and Stick, or None for a TV without one
    installer    path of the installer binary (static AArch64)
    out          folder for kernel.log, run.json and the small keyboard program
    model        model string of the device tree
    plugged      False starts with the stick not inserted; see plug()
    screen       False runs without a screen, as the installer also allows
    cmdline      added to the end of the kernel command line
    """
    def __init__(self, emmc, stick, installer, out, model=MODEL_SB, plugged=True, screen=True, cpus=2, cmdline=""):
        self.tools = Tools()
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.emmc, self.stick, self.installer = emmc, stick, Path(installer)
        self.spec = dict(model=model, plugged=plugged, screen=screen, cpus=cpus, emmc=bool(emmc), stick=bool(stick),
                         boot_partition=emmc.boot_bytes if emmc else 0, cmdline=f"{CMDLINE} {cmdline}".strip())
        self.lines = []             # (seconds since power-on, text)
        self.off = None             # why the TV is off: "power cut", "guest-reset", ...
        self.written = {"emmc": 0, "stick": 0}      # bytes the kernel has sent to each disk this boot
        self._seen = 0              # wait() looks at the lines after this one
        self._pressed = self._counts = 0
        self._replies = {}
        self._number = 0
        self._news = threading.Condition()
        self._agent = None

    def __enter__(self):
        self.power_on()
        return self

    def __exit__(self, kind, *_):
        self.close()

    def power_on(self):
        keyboard = self.out / "keyboard_init"
        source = HERE / "keyboard_init.c"
        if not keyboard.exists() or keyboard.stat().st_mtime < source.stat().st_mtime:
            self.tools.clang(source, "-o", keyboard)
        self._clean()
        self.run = self.tools.work / f"ct1105-vtv-{os.getpid()}-{secrets.token_hex(4)}"
        (self.run / "lib").mkdir(parents=True)
        try:
            for name, image in (("emmc.img", self.emmc), ("stick.img", self.stick)):
                if image:
                    os.link(image.path, self.run / name)        # same file, so writes stay in the image
            for name, source in (("qemu", self.tools.qemu / "qemu-system-aarch64"), ("Image", self.tools.kernel),
                                 *((f"lib/{lib.name}", lib) for lib in (self.tools.qemu / "lib").iterdir())):
                subprocess.run(["cp", "-c", str(source), str(self.run / name)], check=True)
            folders = [(name, 0o040755, b"", (0, 0)) for name in ("dev", "proc", "sys", "usb")]
            (self.run / "initrd").write_bytes(cpio(folders + [
                ("dev/console", 0o020600, b"", (5, 1)), ("init", 0o100755, keyboard.read_bytes(), (0, 0)),
                ("installer", 0o100755, self.installer.read_bytes(), (0, 0))]) + _bootconfig())
            shutil.copy(HERE / "qemu_agent.py", self.run)
            (self.run / "spec.json").write_text(json.dumps(self.spec))
            where = f"/work/{self.run.name}"
            command, options = self.tools.shell("python3", "-u", f"{where}/qemu_agent.py", where)
            self._errors = open(self.out / "qemu.err", "wb")
            self._agent = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._errors,
                                           start_new_session=True, **options)
        except BaseException:
            shutil.rmtree(self.run, ignore_errors=True)
            raise
        threading.Thread(target=self._listen, daemon=True).start()

    def _clean(self):
        """Removes what a killed run left in the VM's folder: links and copies, never the images."""
        for folder in self.tools.work.glob("ct1105-vtv-*-????????"):
            try:
                os.kill(int(folder.name.split("-")[2]), 0)
            except ProcessLookupError:
                shutil.rmtree(folder, ignore_errors=True)
            except (PermissionError, ValueError):
                pass

    def _listen(self):
        with open(self.out / "kernel.log", "w", encoding="utf-8") as log:
            for raw in self._agent.stdout:
                message = json.loads(raw)
                with self._news:
                    if "log" in message:
                        self.lines.append((message["at"], message["log"]))
                        log.write(message["log"] + "\n")
                        log.flush()
                    elif "reply" in message:
                        self._replies[message["reply"]] = message
                    elif "pressed" in message:
                        self._pressed += 1
                    if "written" in message:
                        self.written = message["written"]
                        self._counts += 1
                    if "off" in message:
                        self.off = message["off"]
                    self._news.notify_all()
        with self._news:
            self.off = self.off or "the connection to the VM ended"
            self._news.notify_all()

    def _until(self, condition, timeout, what):
        deadline = time.monotonic() + timeout
        with self._news:
            while True:
                result = condition()
                if result:
                    return result
                if self.off:
                    raise VirtualTVError(f"the TV went off ({self.off}) while waiting for {what}{self._tail()}")
                left = deadline - time.monotonic()
                if left <= 0:
                    raise VirtualTVError(f"no {what} within {timeout} s{self._tail()}")
                self._news.wait(left)

    def _tail(self):
        return "\n  " + "\n  ".join(text for _, text in self.lines[-8:]) + f"\n  (all in {self.out / 'kernel.log'})"

    def _do(self, kind, timeout=20, **arguments):
        with self._news:
            self._number += 1
            number = self._number
        try:
            self._agent.stdin.write(json.dumps(dict(arguments, do=kind, id=number)).encode() + b"\n")
            self._agent.stdin.flush()
        except OSError:
            raise VirtualTVError(f"{kind}: the TV is off ({self.off})") from None
        reply = self._until(lambda: self._replies.pop(number, None), timeout, f"answer to {kind}")
        if "error" in reply:
            raise VirtualTVError(f"{kind}: {reply['error']}")

    # -- what a scenario uses --

    @property
    def log(self):
        """The whole kernel log so far."""
        return "\n".join(text for _, text in self.lines)

    @property
    def messages(self):
        """Only the installer's own messages, without time and prefix."""
        return [text.split(SAY, 1)[1] for _, text in list(self.lines) if SAY in text]

    def wait(self, text, timeout=120, fail=(SAY + "failed: ", "Kernel panic")):
        """Waits for a log line that contains text (or matches a compiled pattern) and returns it.

        Only lines after the one the last wait() returned count. A line with one of the fail texts
        raises at once; pass fail=() when a failure message is what the scenario expects.
        """
        def look():
            while self._seen < len(self.lines):
                line = self.lines[self._seen][1]
                self._seen += 1
                if text.search(line) if isinstance(text, re.Pattern) else text in line:
                    return line
                if any(word in line for word in fail):
                    raise VirtualTVError(f"the installer reported: {line}")
            return None
        return self._until(look, timeout, f"log line {text!r}")

    def ready(self, timeout=120):
        """Waits until the first page is up with the stick found (or its absence reported)."""
        line = self.wait(SAY + "USB: ", timeout)
        if self.stick and self.spec["plugged"] and "sda" not in line:
            line = self.wait(re.compile(re.escape(SAY) + "USB: sd"), timeout)
        time.sleep(0.5)         # the page is drawn after its lines are logged
        return line

    def key(self, *names, pause=0.3):
        """Presses remote keys: up down left right ok volumeup volumedown back, or Linux key codes."""
        for name in names:
            before = self._pressed
            self._do("key", code=KEYS[name] if isinstance(name, str) else name)
            self._until(lambda: self._pressed > before, 20, f"key {name}")
            time.sleep(pause)       # let the page be drawn, as a person would

    def screenshot(self, path):
        """Writes what the screen shows as a PNG file. A progress page is redrawn every 0.25 s."""
        self._do("screen", file="screen.raw")
        raw = (self.run / "screen.raw").read_bytes()
        rows = bytearray()
        for y in range(1080):
            row = raw[y * 7680:(y + 1) * 7680]
            rgb = bytearray(5760)
            rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
            rows += b"\0" + rgb

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1920, 1080, 8, 2, 0, 0, 0)) +
                               chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))
        return Path(path)

    def count_written(self):
        """Asks the kernel now: {"emmc": bytes, "stick": bytes} written since power-on."""
        before = self._counts
        self._do("written")
        self._until(lambda: self._counts > before, 20, "disk counters")
        return dict(self.written)

    def unplug(self):
        """Pulls the USB stick out."""
        self._do("unplug")

    def plug(self):
        """Inserts the stick (again)."""
        self._do("plug")

    def cut_power(self):
        """Pulls the plug now."""
        self._do("cut")
        return self.wait_off(20)

    def cut_when(self, text=None, emmc_bytes=None, stick_bytes=None, more=False):
        """Arms a power cut for when a log line contains text, or a disk has been sent that many bytes.

        Bytes count from power-on, or from now with more=True. The cut comes up to a few MiB late;
        written holds the count at the cut. Follow with wait_off().
        """
        if text is not None:
            self._do("cut_text", text=text)
        elif (emmc_bytes is None) == (stick_bytes is None):
            raise ValueError("give exactly one of text, emmc_bytes and stick_bytes")
        else:
            if more:
                self.count_written()
            disk, count = ("emmc", emmc_bytes) if stick_bytes is None else ("stick", stick_bytes)
            self._do("cut_bytes", disk=disk, bytes=count, more=more)

    def wait_off(self, timeout=600):
        """Waits until the TV is off and returns why: "power cut", "guest-reset" (rebooted) ..."""
        deadline = time.monotonic() + timeout
        with self._news:
            while not self.off:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise VirtualTVError(f"still on after {timeout} s{self._tail()}")
                self._news.wait(left)
        return self.off

    def close(self):
        """Switches off if needed and removes the temporary links. The images and the log stay."""
        if not self._agent:
            return
        try:
            self._agent.stdin.close()
        except OSError:
            pass
        try:
            self._agent.wait(30)
        except subprocess.TimeoutExpired:
            self._agent.kill()
        self.wait_off(10)
        self._errors.close()
        shutil.rmtree(self.run, ignore_errors=True)
        (self.out / "run.json").write_text(json.dumps(dict(
            self.spec, off=self.off, written=self.written, seconds=self.lines[-1][0] if self.lines else 0,
            messages=self.messages), ensure_ascii=False, indent=2) + "\n")
        self._agent = None


def run_steps(tv, steps):
    """Plays a list of texts: key:NAME  wait:TEXT[@SECONDS]  sleep:SECONDS  shot:NAME  ready  plug  unplug
    cut  cut-at:TEXT  cut-emmc:BYTES  cut-stick:BYTES  off[:SECONDS]"""
    for step in steps:
        kind, _, value = step.partition(":")
        print(f"- {step}", flush=True)
        if kind == "key":
            tv.key(*value.split(","))
        elif kind == "wait":
            text, _, seconds = value.partition("@")
            print("  " + tv.wait(text, float(seconds or 120)))
        elif kind == "sleep":
            time.sleep(float(value))
        elif kind == "shot":
            print(f"  {tv.screenshot(tv.out / (value + '.png'))}")
        elif kind in ("ready", "plug", "unplug"):
            getattr(tv, kind)()
        elif kind == "cut":
            tv.cut_power()
        elif kind == "cut-at":
            tv.cut_when(text=value)
        elif kind in ("cut-emmc", "cut-stick"):
            tv.cut_when(**{kind[4:] + "_bytes": int(value)})
        elif kind == "off":
            print(f"  {tv.wait_off(float(value or 600))}, written {tv.written}")
        else:
            raise VirtualTVError(f"unknown step {step}\n{run_steps.__doc__}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    a = commands.add_parser("emmc", help="make a synthetic eMMC image")
    a.add_argument("image")
    a.add_argument("--layout", choices=("stock", "lineage", "empty"), default="stock")
    a.add_argument("--slot", type=int, choices=(1, 2), default=2)
    a.add_argument("--fill-mib", type=int, default=8, help="random data per file system")
    a.add_argument("--boot-partitions", action="store_true", help="add empty boot0 and boot1 in front")
    a = commands.add_parser("stick", help="make a FAT32 stick image")
    a.add_argument("image")
    a.add_argument("files", nargs="*", metavar="FILE[=NAME]", help="a folder adds everything in it")
    a.add_argument("--size-mib", type=int, default=8192)
    a = commands.add_parser("ls", help="list or copy files of a stick image")
    a.add_argument("image")
    a.add_argument("--extract", nargs=2, metavar=("NAME", "TO"))
    a = commands.add_parser("installer", help="take the installer binary out of ct1105.img")
    a.add_argument("image")
    a.add_argument("output")
    a = commands.add_parser("run", help="boot and play steps", description=run_steps.__doc__)
    a.add_argument("--emmc")
    a.add_argument("--stick")
    a.add_argument("--installer", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--model", default=MODEL_SB)
    a.add_argument("--no-screen", action="store_true")
    a.add_argument("steps", nargs="*", default=["ready", "shot:main"])
    args = parser.parse_args()
    if args.command == "emmc":
        regions = {"stock": lambda: stock_regions(args.slot, fill_mib=args.fill_mib),
                   "lineage": lambda: lineage_regions(fill_mib=args.fill_mib), "empty": list}[args.layout]()
        Emmc.create(args.image, regions, args.boot_partitions)
    elif args.command == "stick":
        files = {}
        for item in args.files:
            source, _, name = item.partition("=")
            source = Path(source)
            if source.is_dir():
                files.update({f"{name}/{f.relative_to(source)}" if name else str(f.relative_to(source)): f
                              for f in sorted(source.rglob("*")) if f.is_file() and f.name != ".DS_Store"})
            else:
                files[name or source.name] = source
        Stick.create(args.image, args.size_mib * MIB, files)
    elif args.command == "ls":
        stick = Stick(args.image)
        if args.extract:
            Path(args.extract[1]).write_bytes(stick.read(args.extract[0]))
        else:
            for name, size in sorted(stick.files().items()):
                print(f"{size:>12} {name}")
    elif args.command == "installer":
        print(installer_from_image(args.image, args.output))
    else:
        with TV(args.emmc and Emmc(args.emmc), args.stick and Stick(args.stick), args.installer, args.out,
                model=args.model, screen=not args.no_screen) as tv:
            run_steps(tv, args.steps)


if __name__ == "__main__":
    try:
        main()
    except VirtualTVError as error:
        sys.exit(f"virtual_tv: {error}")
