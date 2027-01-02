# SPDX-License-Identifier: MIT
"""Linux side of vm_test.py: the QEMU agent of ../../vm with a network card in it.

Runs as root in a network namespace of its own (unshare -nm), so nothing here can reach the house or the
internet. QEMU's user network is the router (DHCP 10.0.2.15, name server, gateway 10.0.2.2); the name and
time servers that answer behind it are the two small ones below.
"""
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, sys.argv[1])
import qemu_agent  # noqa: E402

net = json.load(open(sys.argv[1] + "/net.json"))
subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
open("/tmp/ct1105-runha-resolv", "w").write("nameserver 127.0.0.1\n")
subprocess.run(["mount", "--bind", "/tmp/ct1105-runha-resolv", "/etc/resolv.conf"], check=True)


def serve(port, answer):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", port))

    def run():
        while True:
            data, client = s.recvfrom(2048)
            reply = answer(data)
            if reply:
                s.sendto(reply, client)
    threading.Thread(target=run, daemon=True).start()


def dns(q):     # every name is the gateway
    return q[:2] + b"\x81\x80" + q[4:6] + b"\0\1\0\0\0\0" + q[12:] + b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4\x0a\0\2\2"


def ntp(q):
    now = net["time"] + time.monotonic() - started + 2208988800
    stamp = struct.pack(">II", int(now) & 0xFFFFFFFF, int(now % 1 * 2**32))
    return b"\x24\2\6\xec" + bytes(20) + q[40:48] + stamp + stamp


started = time.monotonic()
if net["servers"]:
    serve(53, dns)
    serve(123, ntp)

popen = subprocess.Popen


class WithNetwork(popen):
    def __init__(self, command, **options):
        command = list(command)
        if command[0].endswith("/qemu") and "-kernel" in command:
            at = command.index("-nic")
            command[at:at + 2] = []
            # This QEMU has no eMMC; the kernel treats an SD card at the same host alike.
            command[:] = ["sd-card,id=emmc0,drive=emmc,bus=sd-bus" if a.startswith("emmc,") else a for a in command]
            command[command.index("qemu-xhci,id=xhci")] += ",p2=8,p3=8"
            command += ["-device", "usb-kbd,bus=xhci.0"]
            if net["card"]:
                command += ["-netdev", "user,id=n0,hostfwd=tcp:127.0.0.1:18123-:8123",
                            "-device", "usb-net,id=net0,netdev=n0,bus=xhci.0,mac=00:00:5e:00:53:01"]
            if net["radio"]:
                command += ["-chardev", "null,id=radio", "-device", "usb-serial,id=radio0,chardev=radio,bus=xhci.0,always-plugged=on"]
        super().__init__(command, **options)


subprocess.Popen = WithNetwork
# This QEMU has one serial port, so keys come from a USB keyboard and not from ../../vm/keyboard_init.c.
KEYS = {103: "up", 108: "down", 105: "left", 106: "right", 28: "ret", 158: "esc", 116: "power"}


class Agent(qemu_agent.Agent):
    def handle(self, request):
        if request["do"] == "key":
            self.command("send-key", keys=[{"type": "qcode", "data": KEYS[request["code"]]}])
            qemu_agent.send(pressed=request["code"])
        elif request["do"] == "http":
            threading.Thread(target=self.http, args=(request,), daemon=True).start()
        elif request["do"] == "qmp":
            self.command(request["name"], **request["arguments"])
        else:
            super().handle(request)

    def http(self, request):
        try:
            with urllib.request.urlopen("http://127.0.0.1:18123" + request["path"], timeout=request["seconds"]) as r:
                text = r.read().decode()
        except (OSError, ValueError) as error:
            text = f"error={error}\n"
        with open(f"{self.run}/{request['file']}.part", "w") as f:
            f.write(text)
        os.rename(f"{self.run}/{request['file']}.part", f"{self.run}/{request['file']}")


qemu_agent.Agent = Agent
signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
qemu_agent.main()
