#!/usr/bin/env python3
"""Build the installer boot image (ct1105.img) from a working CT1105-SB boot image.

  make_boot_image.py BASE_BOOT.img INSTALLER_BINARY OUTPUT.img

BASE_BOOT.img is the boot image the TV already boots (kernel partition dump or release file). Its
kernel, device tree and BL31 are kept byte for byte; only the ramdisk is replaced by one that holds
the installer as /init. Three things have to follow the new ramdisk:
  - the bootconfig block at the end of the old ramdisk is copied over (the command line asks for one),
  - linux,initrd-end in the device tree is set to the new end address,
  - the Android header gets the new ramdisk size and image id.

The partition table (blkdevparts) and the rest of the kernel command line live in the device tree,
which is not touched apart from that one address.
"""
import hashlib
import struct
import sys
from pathlib import Path

PAGE = 16384
BOOTCONFIG_MAGIC = b"#BOOTCONFIG\n"


def pad(n, a):
    return (n + a - 1) // a * a


def cpio(entries):
    out = bytearray()
    for ino, (name, mode, data, rdev) in enumerate(entries + [("TRAILER!!!", 0, b"", (0, 0))], 1):
        path = name.encode() + b"\0"
        fields = (ino, mode, 0, 0, 1, 0, len(data), 0, 0, rdev[0], rdev[1], len(path), 0)
        out += b"070701" + b"".join(b"%08X" % f for f in fields) + path
        out += b"\0" * (pad(len(out), 4) - len(out))
        out += data
        out += b"\0" * (pad(len(out), 4) - len(out))
    return bytes(out)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    base = Path(sys.argv[1]).read_bytes()
    installer = Path(sys.argv[2]).read_bytes()
    assert base[:8] == b"ANDROID!", "not an Android boot image"
    ksize, kaddr, rsize, raddr, ssize = struct.unpack_from("<5I", base, 8)
    page, header_version = struct.unpack_from("<2I", base, 36)
    assert page == PAGE and header_version == 0 and ssize == 0, "unexpected boot image layout"
    assert installer[:4] == b"\x7fELF" and installer[18:20] == b"\xb7\x00", "installer is not an AArch64 ELF"
    kernel = bytearray(base[PAGE:PAGE + ksize])
    old_ramdisk = base[PAGE + pad(ksize, PAGE):PAGE + pad(ksize, PAGE) + rsize]

    assert old_ramdisk.endswith(BOOTCONFIG_MAGIC), "base ramdisk has no bootconfig block"
    bc_size, bc_sum = struct.unpack_from("<II", old_ramdisk, len(old_ramdisk) - 20)
    bootconfig = old_ramdisk[len(old_ramdisk) - 20 - bc_size:len(old_ramdisk) - 20]
    assert sum(bootconfig) & 0xFFFFFFFF == bc_sum, "bootconfig checksum mismatch in the base image"

    files = cpio([
        ("dev", 0o040755, b"", (0, 0)), ("proc", 0o040755, b"", (0, 0)), ("sys", 0o040755, b"", (0, 0)),
        ("usb", 0o040755, b"", (0, 0)), ("dev/console", 0o020600, b"", (5, 1)),
        ("init", 0o100755, installer, (0, 0)),
    ])
    ramdisk = files + bootconfig + struct.pack("<II", bc_size, bc_sum) + BOOTCONFIG_MAGIC

    old_end, new_end = struct.pack(">I", raddr + rsize), struct.pack(">I", raddr + len(ramdisk))
    assert kernel.count(old_end) == 1, "cannot find linux,initrd-end in the device tree"
    at = kernel.index(old_end)
    assert kernel[at - 16:at - 12] == struct.pack(">I", raddr), "linux,initrd-start is not where expected"
    kernel[at:at + 4] = new_end

    digest = hashlib.sha1()
    for part in (bytes(kernel), ramdisk):
        digest.update(part)
        digest.update(struct.pack("<I", len(part)))
    digest.update(struct.pack("<I", 0))
    header = bytearray(base[:PAGE])
    struct.pack_into("<I", header, 16, len(ramdisk))
    header[48:64] = b"ct1105-install".ljust(16, b"\0")
    header[576:608] = digest.digest().ljust(32, b"\0")

    out = bytes(header) + bytes(kernel).ljust(pad(ksize, PAGE), b"\0") + ramdisk.ljust(pad(len(ramdisk), PAGE), b"\0")
    Path(sys.argv[3]).write_bytes(out)
    print(f"{sys.argv[3]}: {len(out)} bytes, ramdisk {len(ramdisk)} bytes, sha256 {hashlib.sha256(out).hexdigest()}")


if __name__ == "__main__":
    main()
