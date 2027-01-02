#!/usr/bin/env python3
"""Derive the CT1105-BW device tree from the one inside the released CT1105-SB boot image.

  build_dtb.py SB_BOOT.img OUTPUT.dtb

The SB tree is read from the image, edited, written again and compared with the original. The script
fails if anything but the changes listed in EXPECTED differs. Bootargs, memory, CPU clock and voltage
nodes are therefore the same as on CT1105-SB. linux,initrd-end is set later by make_bw_image.py.
"""
import hashlib
import struct
import sys
from pathlib import Path

MODEL = "Kaonmedia CT1105-BW (Hi3798CV200)"
COMPATIBLE = ("kaonmedia,ct1105-bw", "kaonmedia,ct1105-sb", "hisilicon,hi3798cv200")
SB_DTB = "7b9e7da6bc75ea4aec9997bb43b3c9f584eb9af68ab4a73efdb0e8005e6b4d00"
SOC = "/soc@f0000000"
ACTIVE_LOW, OPEN_DRAIN, EDGE_BOTH = 1, 6, 3

# Everything that may differ from the SB tree. A path that ends with / is a node.
CHANGED = {
    "/model", "/compatible",
    SOC + "/i2c@8b11000/clock-frequency",
}
REMOVED = {
    # These GPIO2 inputs work with the pin setting of the bootloader.
    SOC + "/gpio@8b22000/gpio-ranges",
    # CT1105-BW has no status LEDs on the back.
    *("/rear-status-leds/" + x for x in (
        "", "compatible", "led-green/", "led-green/label", "led-green/gpios", "led-green/default-state",
        "led-green/retain-state-suspended", "led-red/", "led-red/label", "led-red/gpios",
        "led-red/default-state", "led-red/retain-state-suspended")),
}
ADDED = {
    SOC + "/gpio@8004000/phandle", SOC + "/gpio@8b22000/phandle", SOC + "/gpu@9200000/resets",
    *("/reserved-memory/bootloader-framebuffer@7af80000/" + x for x in ("", "reg")),
    *(SOC + "/i2c@8b11000/touchscreen@38/" + x for x in (
        "", "compatible", "reg", "touchscreen-size-x", "touchscreen-size-y")),
    *("/i2c-front-panel/" + x for x in (
        "", "compatible", "scl-gpios", "sda-gpios", "i2c-gpio,delay-us", "#address-cells", "#size-cells",
        "keys@a/", "keys@a/compatible", "keys@a/reg", "keys@a/interrupt-parent", "keys@a/interrupts",
        "keys@a/mic-mute-gpios", "keys@a/bluetooth-gpios")),
}


class Node:
    def __init__(self, name):
        self.name, self.props, self.nodes = name, {}, {}


def parse(blob):
    """Return (root node, memory reservations, boot cpu) of a version 17 device tree."""
    magic, total, structure, strings, reserve, version = struct.unpack_from(">6I", blob)
    boot_cpu, = struct.unpack_from(">I", blob, 28)
    if magic != 0xD00DFEED or version != 17 or total > len(blob):
        raise ValueError("not a version 17 device tree")
    memory = []
    while True:
        entry = struct.unpack_from(">QQ", blob, reserve)
        reserve += 16
        if entry == (0, 0):
            break
        memory.append(entry)
    at, stack, root = structure, [], None
    while True:
        token, = struct.unpack_from(">I", blob, at)
        at += 4
        if token == 1:
            end = blob.index(b"\0", at)
            node = Node(blob[at:end].decode())
            at = (end + 4) & ~3
            if stack:
                stack[-1].nodes[node.name] = node
            else:
                root = node
            stack.append(node)
        elif token == 2:
            stack.pop()
        elif token == 3:
            size, name = struct.unpack_from(">2I", blob, at)
            start = strings + name
            stack[-1].props[blob[start:blob.index(b"\0", start)].decode()] = blob[at + 8:at + 8 + size]
            at = (at + 8 + size + 3) & ~3
        elif token == 9:
            return root, memory, boot_cpu
        elif token != 4:
            raise ValueError("damaged device tree")


def serialize(root, memory, boot_cpu):
    names, structure = bytearray(), bytearray()

    def name_offset(name):
        key = name.encode() + b"\0"
        at = (b"\0" + names).find(b"\0" + key)
        if at < 0:
            at = len(names)
            names.extend(key)
        return at

    def write(node):
        structure.extend(struct.pack(">I", 1) + node.name.encode() + b"\0")
        structure.extend(bytes(-len(structure) % 4))
        for name, value in node.props.items():
            structure.extend(struct.pack(">3I", 3, len(value), name_offset(name)) + value)
            structure.extend(bytes(-len(structure) % 4))
        for child in node.nodes.values():
            write(child)
        structure.extend(struct.pack(">I", 2))

    write(root)
    structure.extend(struct.pack(">I", 9))
    reserve = b"".join(struct.pack(">QQ", *entry) for entry in memory) + bytes(16)
    at = 40 + len(reserve)
    header = struct.pack(">10I", 0xD00DFEED, at + len(structure) + len(names), at, at + len(structure), 40,
                         17, 16, boot_cpu, len(names), len(structure))
    return header + reserve + bytes(structure) + bytes(names)


def flatten(node, path=""):
    """Return {path: value} with one entry for each node and each property."""
    table = {path + "/": None}
    for name, value in node.props.items():
        table[path + "/" + name] = value
    for name, child in node.nodes.items():
        table.update(flatten(child, path + "/" + name))
    return table


def cells(*values):
    return struct.pack(f">{len(values)}I", *values)


def text(*values):
    return b"".join(v.encode() + b"\0" for v in values)


def find(root, path):
    for part in path.strip("/").split("/"):
        root = root.nodes[part]
    return root


def add(parent, name, props):
    if name in parent.nodes:
        raise ValueError(f"{name} exists already")
    node = parent.nodes[name] = Node(name)
    node.props.update(props)
    return node


def convert(root):
    """Turn the SB tree into the BW tree."""
    used = {struct.unpack(">I", value)[0] for path, value in flatten(root).items() if path.endswith("/phandle")}
    soc = find(root, SOC)
    gpio5, gpio2 = soc.nodes["gpio@8004000"], soc.nodes["gpio@8b22000"]
    for number, gpio in enumerate((gpio5, gpio2), max(used) + 1):
        if "phandle" in gpio.props:
            raise ValueError("GPIO bank already has a phandle")
        gpio.props["phandle"] = cells(number)
    gpio5, gpio2_node = struct.unpack(">I", gpio5.props["phandle"])[0], gpio2
    gpio2, = struct.unpack(">I", gpio2.props["phandle"])
    crg, = struct.unpack(">I", soc.nodes["clock-reset-controller@8a22000"].props["phandle"])

    root.props["model"] = text(MODEL)
    root.props["compatible"] = text(*COMPATIBLE)
    del root.nodes["rear-status-leds"]
    del gpio2_node.props["gpio-ranges"]

    # The bootloader shows its picture from here until the display driver has copied it. Not no-map:
    # the driver reads it through the normal memory mapping.
    add(root.nodes["reserved-memory"], "bootloader-framebuffer@7af80000",
        {"reg": cells(0, 0x7AF80000, 0, 0x800000)})

    i2c1 = soc.nodes["i2c@8b11000"]
    i2c1.props["clock-frequency"] = cells(400000)
    # No interrupt here: the driver polls.
    add(i2c1, "touchscreen@38", {
        "compatible": text("focaltech,ft5426"), "reg": cells(0x38),
        "touchscreen-size-x": cells(1920), "touchscreen-size-y": cells(1080)})

    # PERI_CRG53 bit 4, used only when the GPU no longer answers its own reset commands.
    soc.nodes["gpu@9200000"].props["resets"] = cells(crg, 0xD4, 4)

    bus = add(root, "i2c-front-panel", {
        "compatible": text("i2c-gpio"),
        "scl-gpios": cells(gpio5, 0, OPEN_DRAIN), "sda-gpios": cells(gpio5, 1, OPEN_DRAIN),
        "i2c-gpio,delay-us": cells(10), "#address-cells": cells(1), "#size-cells": cells(0)})
    add(bus, "keys@a", {
        "compatible": text("kaonmedia,ct1105-bw-keys"), "reg": cells(0x0A),
        "interrupt-parent": cells(gpio5), "interrupts": cells(2, EDGE_BOTH),
        "mic-mute-gpios": cells(gpio2, 6, ACTIVE_LOW), "bluetooth-gpios": cells(gpio2, 7, ACTIVE_LOW)})


def differences(old, new):
    """Return the (changed, removed, added) paths between two device trees."""
    a, b = (flatten(parse(blob)[0]) for blob in (old, new))
    return ({p for p in a.keys() & b.keys() if a[p] != b[p]}, a.keys() - b.keys(), b.keys() - a.keys())


def build(blob):
    root, memory, boot_cpu = parse(blob)
    convert(root)
    result = serialize(root, memory, boot_cpu)
    found = differences(blob, result)
    if found != (CHANGED, REMOVED, ADDED):
        raise ValueError(f"unexpected differences: {found}")
    if parse(result)[1:] != (memory, boot_cpu):
        raise ValueError("memory reservations changed")
    return result


def device_tree_of(boot):
    """Return the device tree at the end of the kernel section of a boot image."""
    size, = struct.unpack_from("<I", boot, 8)
    kernel = boot[16384:16384 + size]
    if boot[:8] != b"ANDROID!" or len(kernel) != size:
        raise ValueError("not an Android boot image")
    at = kernel.rindex(b"\xd0\x0d\xfe\xed")
    return kernel[at:]


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sb = device_tree_of(Path(sys.argv[1]).read_bytes())
    if hashlib.sha256(sb).hexdigest() != SB_DTB:
        sys.exit("error: the device tree is not the one of the released CT1105-SB boot image")
    result = build(sb)
    Path(sys.argv[2]).write_bytes(result)
    print(f"{sys.argv[2]}: {len(result)} bytes, sha256 {hashlib.sha256(result).hexdigest()}")


if __name__ == "__main__":
    main()
