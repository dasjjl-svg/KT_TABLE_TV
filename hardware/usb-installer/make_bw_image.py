#!/usr/bin/env python3
"""Build, check and complete the two boot images for the CT1105-BW board.

  make_bw_image.py SB_BOOT.img IMAGE BW.dtb INSTALLER OUTPUT_DIR
      writes OUTPUT_DIR/boot-bw.img (the system, file ct1105/boot-bw.img on the stick) and
      OUTPUT_DIR/kttvboot.img (the installer, stick root)
  make_bw_image.py --check IMAGE.img [IMAGE.img ...]
  make_bw_image.py --fill STOCK_FILE IMAGE.img
      for a stick prepared on a PC: copies the stock file of the TV into the range kept for it

SB_BOOT.img is ct1105/boot.img of the release. Its ramdisk and bootconfig are used as they are.
IMAGE and BW.dtb come from hardware/lineage-port/targets/android-16-tv/kernel/ct1105-bw. INSTALLER is a
finished ct1105.img, whose ramdisk is used as it is, or only the installer program.

Two files of the stock system belong to KT and are not in our images. Their ranges are zero until the
installer, the helper or --fill writes the copy that comes from the same TV:
  - BL31, needed to boot. Same place in both images.
  - the Wi-Fi radio data (fakeboar.bin), only in boot-bw.img. It is the last file of the ramdisk, in an
    uncompressed cpio archive, so that it can be written without packing anything again.
A range must be zero or hold exactly the expected file. The hash of an image is taken with both ranges
zero. This covers the SHA-1 id in the Android header too.
"""
import hashlib
import os
import struct
import sys
import zlib
from pathlib import Path

from make_boot_image import BOOTCONFIG_MAGIC, PAGE, cpio, installer_ramdisk, pad

LIMIT = 32 << 20            # the boot command reads four times 0x4000 sectors
BL31_AT, BL31_SIZE = 136, 36904     # inside the kernel section
BL33_AT = BL31_AT + BL31_SIZE
KERNEL_ADDRESS, RAMDISK_ADDRESS = 0x7000000, 0x9800000
LOAD_ADDRESS = 0x4000000    # BL31 copies the Image to this address
MODEL = b"Kaonmedia CT1105-BW (Hi3798CV200)\0"
SB_IMAGE = "ec28c08a1b309117877bd32b7129d38cf1be755c361a9a3cca99fbe9dd42ae54"
WIFI_NAME = "lib/firmware/ath10k/QCA6174/hw3.0/board-ct1105-bw.bin"
# What may be written into the empty ranges: size and SHA-256.
STOCK = {
    "bl31": (BL31_SIZE, "b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d"),
    "wifi": (8124, "859b59c501fae66eb8d904b5d68e19d8c4d87970a87919daddd17e58ce615b44"),
}


class BadImage(Exception):
    pass


def need(ok, text):
    if not ok:
        raise BadImage(text)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def sections(image):
    """Return (kernel offset, kernel size, ramdisk offset, ramdisk size) of an Android boot image."""
    need(image[:8] == b"ANDROID!", "not an Android boot image")
    ksize, kaddr, rsize, raddr, ssize = struct.unpack_from("<5I", image, 8)
    page, version = struct.unpack_from("<2I", image, 36)
    need((page, version, ssize) == (PAGE, 0, 0), "unexpected boot image layout")
    need((kaddr, raddr) == (KERNEL_ADDRESS, RAMDISK_ADDRESS), "unexpected load addresses")
    ramdisk = PAGE + pad(ksize, PAGE)
    need(ramdisk + rsize <= len(image), "the image is cut short")
    return PAGE, ksize, ramdisk, rsize


def split_bootconfig(ramdisk):
    """Split a ramdisk into its archives and the bootconfig block at the end."""
    need(ramdisk.endswith(BOOTCONFIG_MAGIC), "the ramdisk has no bootconfig block")
    size, total = struct.unpack_from("<II", ramdisk, len(ramdisk) - 20)
    start = len(ramdisk) - 20 - size
    need(start >= 0 and sum(ramdisk[start:-20]) & 0xFFFFFFFF == total, "bootconfig checksum mismatch")
    return ramdisk[:start], ramdisk[start:]


def property_at(tree, name):
    """Return (offset, size) of the only property with this name in a device tree."""
    magic, _, structure, strings = struct.unpack_from(">4I", tree)
    need(magic == 0xD00DFEED, "no device tree after the kernel")
    found, at = [], structure
    while True:
        token, = struct.unpack_from(">I", tree, at)
        at += 4
        if token == 1:
            at = pad(tree.index(b"\0", at) + 1, 4)
        elif token == 3:
            size, label = struct.unpack_from(">2I", tree, at)
            label += strings
            if tree[label:tree.index(b"\0", label)] == name:
                found.append((at + 8, size))
            at = pad(at + 8 + size, 4)
        elif token == 9:
            break
        else:
            need(token in (2, 4), "damaged device tree")
    need(len(found) == 1, f"{name.decode()} is not in the device tree exactly once")
    return found[0]


def kernel_section(image, tree, ramdisk_size):
    """FIP container with an empty BL31, then a legacy uImage of the kernel with the device tree after it."""
    tree = bytearray(tree)
    for name, value in ((b"linux,initrd-start", RAMDISK_ADDRESS), (b"linux,initrd-end", RAMDISK_ADDRESS + ramdisk_size)):
        at, size = property_at(tree, name)
        need(size == 4, f"{name.decode()} is not one cell")
        struct.pack_into(">I", tree, at, value)
    head = bytearray(struct.pack(">7I4B32s", 0x27051956, 0, 0, len(image), LOAD_ADDRESS, LOAD_ADDRESS,
                                 zlib.crc32(image), 5, 22, 2, 0, b"Linux-6.12-ct1105-bw"))
    struct.pack_into(">I", head, 4, zlib.crc32(head))
    payload = bytes(head) + image + bytes(tree)
    entry = struct.Struct("<16s3Q")
    toc = struct.pack("<2IQ", 0xAA640001, 0x12345678, 0)
    toc += entry.pack(bytes.fromhex("47d4086d4cfe98469b952950cbbd5a00"), BL31_AT, BL31_SIZE, 0)
    toc += entry.pack(bytes.fromhex("d6d0eea7fcead54b97829934f234b6e4"), BL33_AT, len(payload), 0)
    toc += entry.pack(bytes(16), BL33_AT + len(payload), 0, 0)
    return toc + bytes(BL31_SIZE) + payload


def header_id(kernel, ramdisk):
    digest = hashlib.sha1()
    for part in (kernel, ramdisk, b""):
        digest.update(part)
        digest.update(struct.pack("<I", len(part)))
    return digest.digest().ljust(32, b"\0")


def boot_image(name, image, tree, ramdisk):
    kernel = kernel_section(image, tree, len(ramdisk))
    header = bytearray(PAGE)
    struct.pack_into("<8s10I16s", header, 0, b"ANDROID!", len(kernel), KERNEL_ADDRESS, len(ramdisk),
                     RAMDISK_ADDRESS, 0, 0x9700000, 0x10100, PAGE, 0, 0, name)
    header[576:608] = header_id(kernel, ramdisk)
    return bytes(header) + kernel.ljust(pad(len(kernel), PAGE), b"\0") + ramdisk.ljust(pad(len(ramdisk), PAGE), b"\0")


def system_ramdisk(sb_ramdisk):
    """The ramdisk of the SB image plus one archive with the empty Wi-Fi file."""
    archives, bootconfig = split_bootconfig(sb_ramdisk)
    need(len(archives) % 4 == 0, "the SB ramdisk is not aligned")
    return archives + cpio([(WIFI_NAME, 0o100644, bytes(STOCK["wifi"][0]), (0, 0))]) + bootconfig


def ramdisk_of(image):
    _, _, start, size = sections(image)
    return image[start:start + size]


def stock_ranges(image):
    """Return {"bl31": offset, "wifi": offset}. Only the system image has the second one."""
    _, _, start, size = sections(image)
    ranges = {"bl31": PAGE + BL31_AT}
    member = WIFI_NAME.encode() + b"\0"
    at = image.find(member, start, start + size)
    if at >= 0:
        need(image.find(member, at + 1, start + size) < 0, "the Wi-Fi file is there twice")
        head = image[at - 110:at]
        need(head[:6] == b"070701" and int(head[54:62], 16) == STOCK["wifi"][0], "damaged Wi-Fi file entry")
        offset = start + pad(at + len(member) - start, 4)
        need(offset + STOCK["wifi"][0] <= start + size, "damaged Wi-Fi file entry")
        ranges["wifi"] = offset
    return ranges


def check(image):
    """Parse a finished image again. Return (image with empty ranges, {name: (offset, state)})."""
    kstart, ksize, rstart, rsize = sections(image)
    used = rstart + pad(rsize, PAGE)
    need(len(image) <= LIMIT, "larger than the 32 MiB that the boot command reads")
    need(len(image) >= used and not any(image[used:]), "unexpected data after the ramdisk")
    states, empty = {}, bytearray(image)
    for name, offset in stock_ranges(image).items():
        size, want = STOCK[name]
        data = image[offset:offset + size]
        need(not any(data) or sha256(data) == want, f"the {name} range holds something else")
        states[name] = offset, "filled" if any(data) else "empty"
        empty[offset:offset + size] = bytes(size)
    kernel, ramdisk = bytes(empty[kstart:kstart + ksize]), bytes(empty[rstart:rstart + rsize])
    need(header_id(kernel, ramdisk) == image[576:608], "the id in the Android header does not match")

    need(struct.unpack_from("<2I", kernel) == (0xAA640001, 0x12345678), "no FIP container")
    need(struct.unpack_from("<2Q", kernel, 32) == (BL31_AT, BL31_SIZE), "BL31 is not where it must be")
    need(struct.unpack_from("<2Q", kernel, 72) == (BL33_AT, ksize - BL33_AT), "wrong kernel size in the FIP")
    need(struct.unpack_from("<2Q", kernel, 112) == (ksize, 0) and not any(kernel[96:112]), "the FIP does not end")
    head = bytearray(kernel[BL33_AT:BL33_AT + 64])
    magic, crc, _, size, load, entry, data_crc = struct.unpack_from(">7I", head)
    struct.pack_into(">I", head, 4, 0)
    need(magic == 0x27051956 and crc == zlib.crc32(head), "wrong uImage header checksum")
    need((load, entry) == (LOAD_ADDRESS, LOAD_ADDRESS) and head[28:32] == bytes((5, 22, 2, 0)), "wrong uImage type")
    at = BL33_AT + 64
    linux, tree = kernel[at:at + size], kernel[at + size:]
    need(len(linux) == size and zlib.crc32(linux) == data_crc, "wrong kernel checksum")
    need(linux[56:60] == b"ARMd", "not an arm64 kernel")
    need(LOAD_ADDRESS + struct.unpack_from("<Q", linux, 16)[0] <= KERNEL_ADDRESS, "the kernel needs too much memory")
    need(len(tree) >= 40 and struct.unpack_from(">2I", tree) == (0xD00DFEED, len(tree)), "no device tree at the end")
    need(len(tree) <= 128 << 10, "the device tree is too large")
    at, size = property_at(tree, b"model")
    need(tree[at:at + size] == MODEL, "not an image for CT1105-BW")
    for name, want in ((b"linux,initrd-start", RAMDISK_ADDRESS), (b"linux,initrd-end", RAMDISK_ADDRESS + rsize)):
        at, _ = property_at(tree, name)
        need(struct.unpack_from(">I", tree, at)[0] == want, f"wrong {name.decode()}")
    split_bootconfig(ramdisk)
    return bytes(empty), states


def report(path, image):
    empty, states = check(image)
    print(f"{path}: {len(image)} bytes")
    print(f"  sha256 with empty ranges: {sha256(empty)}")
    for name, (offset, state) in states.items():
        size, want = STOCK[name]
        print(f"  {name}: offset {offset} length {size} {state}, zero or sha256 {want}")


def fill(source, path):
    data, image = Path(source).read_bytes(), Path(path).read_bytes()
    names = [n for n, (size, want) in STOCK.items() if len(data) == size and sha256(data) == want]
    need(names, f"{source} is not a stock file of CT1105-BW that this tool knows")
    _, states = check(image)
    need(names[0] in states, f"{path} has no place for this file")
    offset, state = states[names[0]]
    if state == "empty":
        with open(path, "r+b") as out:
            out.seek(offset)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        need(Path(path).read_bytes() == image[:offset] + data + image[offset + len(data):], "writing failed")
    report(path, Path(path).read_bytes())


def build(sb_boot, linux, tree, installer, output):
    base, linux, tree = (Path(p).read_bytes() for p in (sb_boot, linux, tree))
    need(linux[56:60] == b"ARMd" and sha256(linux) != SB_IMAGE, "this is not the CT1105-BW kernel")
    sb_ramdisk, installer = ramdisk_of(base), Path(installer).read_bytes()
    setup = ramdisk_of(installer) if installer[:8] == b"ANDROID!" else installer_ramdisk(sb_ramdisk, installer)
    system = boot_image(b"ct1105-bw-emmc", linux, tree, system_ramdisk(sb_ramdisk))
    need(len(system) <= LIMIT, "the system image is larger than 32 MiB")
    images = {
        # Same size as boot.img: everything that the boot command reads is then defined.
        "boot-bw.img": system.ljust(LIMIT, b"\0"),
        "kttvboot.img": boot_image(b"ct1105-bw-inst", linux, tree, setup),
    }
    need("wifi" in check(images["boot-bw.img"])[1] and "wifi" not in check(images["kttvboot.img"])[1],
         "the Wi-Fi file is not where it must be")
    for name, data in images.items():
        path = Path(output) / name
        path.write_bytes(data)
        report(path, data)


def main():
    args = sys.argv[1:]
    try:
        if len(args) >= 2 and args[0] == "--check":
            for path in args[1:]:
                report(path, Path(path).read_bytes())
        elif len(args) == 3 and args[0] == "--fill":
            fill(*args[1:])
        elif len(args) == 5 and not args[0].startswith("-"):
            build(*args)
        else:
            sys.exit(__doc__)
    except (AssertionError, BadImage, OSError, struct.error, ValueError) as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
