# SPDX-License-Identifier: MIT
"""Linux side of virtual_tv.py: starts one QEMU, passes its console on and carries out commands.

Runs inside the Lima VM as "python3 qemu_agent.py RUN_DIRECTORY". virtual_tv.py puts the files there.
Standard input and output carry one JSON object per line. When standard input closes (the Mac side is
gone) QEMU is killed, so nothing keeps running.
"""
import json
import os
import selectors
import shutil
import socket
import subprocess
import sys
import tempfile
import time

FB_BASE, FB_WIDTH, FB_HEIGHT = 0x7F000000, 1920, 1080


def send(**message):
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


class Lines:
    """Splits a byte stream into lines."""
    def __init__(self):
        self.rest = b""

    def feed(self, data):
        *lines, self.rest = (self.rest + data).split(b"\n")
        return [line.rstrip(b"\r").decode("utf-8", "replace") for line in lines]


def connect(path, process):
    for _ in range(200):
        if process.poll() is not None:
            raise RuntimeError("QEMU did not start")
        try:
            s = socket.socket(socket.AF_UNIX)
            s.connect(path)
            return s
        except OSError:
            s.close()
            time.sleep(0.05)
    raise RuntimeError("no QEMU socket")


class Agent:
    def __init__(self, run, tmp):
        self.spec = spec = json.load(open(run + "/spec.json"))
        self.run = run
        self.cut_text = self.cut_bytes = self.reason = None
        self.written = {"emmc": 0, "stick": 0}
        self.ask_at = 0
        env = dict(os.environ, LD_LIBRARY_PATH=run + "/lib")
        os.chmod(run + "/qemu", 0o755)
        machine = "virt,gic-version=2,virtualization=on"    # this kernel makes SMC calls while it starts
        emu = [run + "/qemu", "-no-user-config", "-nodefaults", "-accel", "tcg,thread=multi",
               "-cpu", "cortex-a53", "-smp", str(spec["cpus"]), "-m", "1024M", "-display", "none",
               "-nic", "none", "-no-reboot", "-chardev", "stdio,id=console,signal=off", "-serial", "chardev:console",
               "-chardev", f"socket,id=keys,path={tmp}/keys,server=on,wait=off", "-serial", "chardev:keys",
               "-qmp", f"unix:{tmp}/qmp,server=on,wait=off"]
        subprocess.run(emu + ["-machine", f"{machine},dumpdtb={tmp}/virt.dtb"], env=env, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=sys.stderr)
        self.device_tree(tmp + "/virt.dtb")
        for name in ("emmc", "stick"):
            if spec[name]:
                # Zeros become holes, so a multi-gigabyte image stays small. A killed QEMU loses nothing it
                # has already taken from the guest, hence no flushes to the Mac's disk.
                emu += ["-blockdev", json.dumps({
                    "driver": "raw", "node-name": name, "discard": "unmap", "detect-zeroes": "unmap",
                    "cache": {"direct": False, "no-flush": True},
                    "file": {"driver": "file", "filename": f"{run}/{name}.img", "discard": "unmap",
                             "cache": {"direct": False, "no-flush": True}}})]
        if spec["emmc"]:
            emu += ["-device", "sdhci-pci,id=host", "-device",
                    f"emmc,id=emmc0,drive=emmc,bus=sd-bus,boot-partition-size={spec['boot_partition']}"]
        emu += ["-device", "qemu-xhci,id=xhci"]
        if spec["stick"] and spec["plugged"]:
            emu += ["-device", "usb-storage,id=stick0,drive=stick,bus=xhci.0,removable=on"]
        emu += ["-machine", machine, "-dtb", tmp + "/virt.dtb", "-kernel", run + "/Image",
                "-initrd", run + "/initrd", "-append", spec["cmdline"]]
        self.started = time.monotonic()
        self.qemu = subprocess.Popen(emu, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        self.qmp = connect(tmp + "/qmp", self.qemu)
        self.qmp_lines, self.answers = Lines(), []
        self.command("qmp_capabilities")
        self.keys = connect(tmp + "/keys", self.qemu)

    def device_tree(self, path):
        def put(*args):
            subprocess.run(["fdtput", *args], check=True)

        put("-t", "s", path, "/", "model", self.spec["model"])
        put("-cp", path, "/reserved-memory")
        for node in ("/reserved-memory", "/chosen"):
            put("-t", "x", path, node, "#address-cells", "2")
            put("-t", "x", path, node, "#size-cells", "2")
            put(path, node, "ranges")
        # The board's drivers look at a few fixed addresses. They hold nothing here.
        size = FB_WIDTH * FB_HEIGHT * 4
        for name, base, length in (("early-uart", 0xF8B00000, 0x1000), ("screen", FB_BASE, size)):
            node = f"/reserved-memory/{name}@{base:x}"
            put("-cp", path, node)
            put("-t", "x", path, node, "reg", "0", f"{base:x}", "0", f"{length:x}")
            put(path, node, "no-map")
        if self.spec["screen"]:
            node = f"/chosen/framebuffer@{FB_BASE:x}"
            put("-cp", path, node)
            put("-t", "s", path, node, "compatible", "simple-framebuffer")
            put("-t", "x", path, node, "reg", "0", f"{FB_BASE:x}", "0", f"{size:x}")
            put("-t", "u", path, node, "width", str(FB_WIDTH))
            put("-t", "u", path, node, "height", str(FB_HEIGHT))
            put("-t", "u", path, node, "stride", str(FB_WIDTH * 4))
            put("-t", "s", path, node, "format", "x8r8g8b8")

    def command(self, name, **arguments):
        self.qmp.sendall(json.dumps({"execute": name, "arguments": arguments}).encode() + b"\n")
        while not self.answers:
            if not self.read_qmp():
                raise RuntimeError("QEMU is gone")
        answer = self.answers.pop(0)
        if "error" in answer:
            raise RuntimeError(f"{name}: {answer['error']['desc']}")

    def read_qmp(self):
        """Takes what QEMU has sent; false when it is gone."""
        try:
            data = self.qmp.recv(65536)
        except OSError:
            data = b""
        for line in self.qmp_lines.feed(data):
            message = json.loads(line)
            if "return" in message or "error" in message:
                self.answers.append(message)
            elif message.get("event") == "SHUTDOWN":
                self.reason = message["data"]["reason"]
        return bool(data)

    def cut(self, why):
        if self.qemu.poll() is None:
            self.qemu.kill()
            self.reason = why

    def handle(self, request):
        kind = request["do"]
        if kind == "key":
            self.keys.sendall(b"k%d\n" % request["code"])
        elif kind == "screen":
            self.command("pmemsave", val=FB_BASE, size=FB_WIDTH * FB_HEIGHT * 4, filename=f"{self.run}/{request['file']}")
        elif kind == "unplug":
            self.command("device_del", id="stick0")
        elif kind == "plug":
            self.command("device_add", driver="usb-storage", id="stick0", drive="stick", bus="xhci.0", removable=True)
        elif kind == "cut":
            self.cut("power cut")
        elif kind == "cut_text":
            self.cut_text = request["text"]
        elif kind == "cut_bytes":
            self.cut_bytes = (request["disk"], self.written[request["disk"]] + request["bytes"]
                              if request["more"] else request["bytes"])
        elif kind == "written":
            self.keys.sendall(b"s\n")

    def loop(self):
        select = selectors.DefaultSelector()
        console, orders, keys = Lines(), Lines(), Lines()
        os.set_blocking(self.qemu.stdout.fileno(), False)
        select.register(self.qemu.stdout, selectors.EVENT_READ, "console")
        select.register(0, selectors.EVENT_READ, "orders")
        select.register(self.keys, selectors.EVENT_READ, "keys")
        select.register(self.qmp, selectors.EVENT_READ, "qmp")
        running = True
        while running:
            # Without an answer ask again after a second: the keyboard process may not be listening yet.
            if self.cut_bytes and time.monotonic() > self.ask_at:
                self.keys.sendall(b"s\n")
                self.ask_at = time.monotonic() + 1
            for key, _ in select.select(0.003 if self.cut_bytes else 0.5):
                if key.data == "console":
                    data = os.read(key.fd, 65536)
                    if not data:
                        running = False
                        break
                    for line in console.feed(data):
                        send(log=line, at=round(time.monotonic() - self.started, 3))
                        if self.cut_text and self.cut_text in line:
                            self.cut("power cut")
                elif key.data == "orders":
                    data = os.read(0, 65536)
                    if not data:
                        self.cut("closed")
                        select.unregister(0)
                        continue
                    for line in orders.feed(data):
                        request = json.loads(line)
                        try:
                            self.handle(request)
                            send(reply=request["id"])
                        except (RuntimeError, OSError) as error:
                            send(reply=request["id"], error=str(error))
                elif key.data == "keys":
                    try:
                        data = self.keys.recv(4096)
                    except OSError:
                        data = b""
                    if not data:
                        select.unregister(self.keys)
                        self.cut_bytes = None
                        continue
                    for line in keys.feed(data):
                        if line.startswith("k"):
                            send(pressed=int(line[1:]))
                        elif line.startswith("s "):
                            self.ask_at = time.monotonic() + 0.003
                            self.written = dict(zip(("emmc", "stick"), map(int, line.split()[1:])))
                            if self.cut_bytes and self.written[self.cut_bytes[0]] >= self.cut_bytes[1]:
                                self.cut("power cut")
                                self.cut_bytes = None
                            send(written=self.written)
                elif key.data == "qmp" and not self.read_qmp():
                    select.unregister(self.qmp)
        if console.rest:
            send(log=console.rest.decode("utf-8", "replace"), at=round(time.monotonic() - self.started, 3))
        code = self.qemu.wait()
        while self.read_qmp():  # the reason of a guest reset arrives last
            pass
        send(off=self.reason or f"QEMU exit {code}", written=self.written)


def main():
    tmp = tempfile.mkdtemp(prefix="ct1105-vtv-", dir="/tmp")
    agent = None
    try:
        agent = Agent(sys.argv[1], tmp)
        agent.loop()
    except (RuntimeError, subprocess.CalledProcessError, OSError) as error:
        send(off=f"error: {error}", written={"emmc": 0, "stick": 0})
    finally:
        if agent:
            agent.qemu.kill()
            agent.qemu.wait()
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
