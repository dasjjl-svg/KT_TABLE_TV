#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""DHCP and clock of run-ha against busybox's DHCP server, over a virtual cable (Linux, as root).

  unshare -nm python3 net_test.py NET_TEST_PROGRAM

The namespaces belong to this run: nothing reaches the real network, log or clock. Takes two minutes.
"""
import os
import re
import signal
import subprocess
import sys
import time

TOP = "/tmp/ct1105-runha-net"           # the same as in build.sh's command for net_test.c
NTP = '''
import socket, struct, threading
def serve(port, answer):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("0.0.0.0", port))
    while True:
        q, who = s.recvfrom(2048); s.sendto(answer(q), who)
t = struct.pack(">II", 1830000000 + 2208988800, 0)
threading.Thread(target=serve, args=(53, lambda q: q[:2] + b"\\x81\\x80" + q[4:6] + b"\\0\\1\\0\\0\\0\\0" + q[12:]
                 + b"\\xc0\\x0c\\0\\1\\0\\1\\0\\0\\0\\x3c\\0\\4" + socket.inet_aton(ADDRESS))).start()
serve(123, lambda q: b"\\x24\\2\\6\\xec" + bytes(20) + q[40:48] + t + t)
'''
program = sys.argv[1]


def run(*command, **options):
    return subprocess.run(command, check=True, text=True, capture_output=True, **options).stdout


def expect(condition, what):
    if not condition:
        print(open(f"{TOP}/out").read(), open("/dev/kmsg").read())
        sys.exit(f"  FAILED {what}")
    print(f"  ok   {what}", flush=True)


class Router:
    """A router: address, DHCP server with short leases, name and time server. The other end of the cable."""
    def __init__(self, net, pool, lease, options=""):
        self.net = net
        run("ip", "-n", "router", "addr", "flush", "dev", "port")
        run("ip", "-n", "router", "addr", "add", f"{net}.1/24", "dev", "port")
        open(f"{TOP}/udhcpd.conf", "w").write(
            f"start {net}.{pool}\nend {net}.{pool + 5}\ninterface port\nlease_file {TOP}/leases\npidfile {TOP}/pid\nmin_lease 10\n"
            f"opt subnet 255.255.255.0\nopt router {net}.1\nopt dns {net}.1\nopt lease {lease}\n{options}")
        open(f"{TOP}/leases", "w")
        self.parts = [subprocess.Popen(["ip", "netns", "exec", "router", *command], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                      for command in (["busybox", "udhcpd", "-f", f"{TOP}/udhcpd.conf"],
                                      ["python3", "-c", NTP.replace("ADDRESS", repr(net + ".1"))])]

    def off(self):
        for part in self.parts:
            part.kill()
            part.wait()


def text():
    return open(f"{TOP}/out").read()


def log():
    return open("/dev/kmsg").read()


def wait(read, pattern, seconds, since=0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = re.search(pattern, read()[since:], re.S)
        if found:
            return found
        time.sleep(0.2)
    return None


def start():
    return subprocess.Popen([program], stdout=open(f"{TOP}/out", "a"), stderr=subprocess.STDOUT)


def address():
    return re.findall(r"inet (\S+)", run("ip", "-4", "addr", "show", "eth0"))


os.makedirs(TOP, exist_ok=True)
run("mount", "--make-rprivate", "/")
run("mount", "-t", "tmpfs", "tmpfs", TOP)
run("mount", "-t", "tmpfs", "tmpfs", "/run")
run("mount", "-t", "sysfs", "sysfs", "/sys")
os.makedirs(f"{TOP}/data/state")
os.makedirs(f"{TOP}/etc")
for name in ("log", "out", "etc/resolv.conf"):
    open(f"{TOP}/{name}", "w")
run("mount", "--bind", f"{TOP}/log", "/dev/kmsg")
run("ip", "netns", "add", "router")
run("ip", "link", "set", "lo", "up")
run("ip", "-n", "router", "link", "set", "lo", "up")
run("ip", "link", "add", "eth0", "type", "veth", "peer", "name", "port", "netns", "router")
children = []
try:
    client = start()
    children.append(client)
    expect(wait(log, "network port eth0", 10) and not address(), "no cable: no address, no error")
    router = Router("192.168.77", 50, 24, "opt ntpsrv 192.168.77.1\n")
    run("ip", "-n", "router", "link", "set", "port", "up")
    expect(wait(text, r"address 192\.168\.77\.5\d router 192\.168\.77\.1 lease 24", 25), "cable in: address, router and lease")
    first = address()
    expect(len(first) == 1 and first[0].endswith("/24"), "address with its mask")
    expect("default via 192.168.77.1" in run("ip", "route"), "default route")
    expect(open(f"{TOP}/etc/resolv.conf").read() == "nameserver 192.168.77.1\n", "resolv.conf")
    mac = re.search(r"ether (\S+)", run("ip", "link", "show", "eth0"))[1]
    expect(mac.startswith("02:11:05:") and open(f"{TOP}/data/state/mac").read().strip() == mac, "an address of our own, kept")
    expect(wait(text, r"clock 18300000\d\d", 10), "time from the server that DHCP names")

    mark = len(log())
    expect(wait(log, r"renewing\n.*address received.*renewing\n.*address received", 60, mark), "renewed twice, by the server alone")
    expect(address() == first and "any server" not in log()[mark:] and text().count("address ") == 2, "the address stayed the whole time")

    router.off()
    mark = len(log())
    expect(wait(log, r"renewing\n.*renewing with any server.*the address ran out.*looking for a server", 60, mark), "no server: renew, ask all, give up")
    expect(not address(), "an address that ran out is not used any more")
    router = Router("192.168.77", 50, 3600)
    expect(wait(text, r"address 192\.168\.77\.5\d router \S+ lease 3600", 60, text().rindex("address 0.0.0.0")), "server back: address again")
    mark = len(text())
    expect(wait(text, "clock", 10) and "nameserver" in open(f"{TOP}/etc/resolv.conf").read(), "time by name when DHCP names no server")

    mark = len(log())
    run("ip", "-n", "router", "link", "set", "port", "down")
    expect(wait(log, "cable disconnected", 10, mark), "cable out is seen")
    run("ip", "-n", "router", "link", "set", "port", "up")
    expect(wait(log, "cable connected.*asking for the last address.*address received", 15, mark), "cable in again: same address asked for")

    mark = len(log())
    run("ip", "-n", "router", "link", "set", "port", "down")
    router.off()
    router = Router("10.9.8", 20, 3600)
    time.sleep(2)
    run("ip", "-n", "router", "link", "set", "port", "up")
    expect(wait(text, r"address 10\.9\.8\.2\d router 10\.9\.8\.1", 30), "another router: new address")
    expect(len(address()) == 1 and "default via 10.9.8.1" in run("ip", "route") and "77" not in run("ip", "route"), "nothing left of the old one")
    print("       (" + ("refused by the server" if "refuses" in log()[mark:] else "no answer to the old address") + ")")

    last = address()
    client.send_signal(signal.SIGKILL)
    client.wait()
    run("ip", "link", "del", "eth0")
    run("ip", "link", "add", "eth0", "type", "veth", "peer", "name", "port", "netns", "router")
    run("ip", "-n", "router", "addr", "add", "10.9.8.1/24", "dev", "port")
    router.off()
    router = Router("10.9.8", 20, 3600)
    run("ip", "-n", "router", "link", "set", "port", "up")
    mark = len(log())
    client = start()
    children.append(client)
    expect(wait(log, "asking for the last address.*address received", 30, mark), "after a restart: the last address is asked for")
    now = re.search(r"ether (\S+)", run("ip", "link", "show", "eth0"))[1]
    expect(address() == last and now == mac, "same address and same hardware address as before")
    expect(not re.search(r"\d+\.\d+\.\d+\.\d+|([0-9a-f]{2}:){5}", log()), "no addresses in the log")
    print("network tests passed")
finally:
    for child in children:
        child.kill()
    router.off()
