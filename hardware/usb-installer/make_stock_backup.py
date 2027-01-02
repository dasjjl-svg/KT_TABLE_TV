#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Turn a stock dump made earlier into the folder the USB installer restores from.

  make_stock_backup.py --spi SPI.bin (--emmc EMMC.img | --partitions DIRECTORY) OUTPUT_DIRECTORY
  make_stock_backup.py --check ct1105-stock-XXXXXXXXXXXX

SPI.bin      the whole 4 MiB SPI flash of the same TV, read while it was still stock
EMMC.img     the whole internal storage, or
DIRECTORY    mmcblk0p1.img ... mmcblk0p22.img of a stock TV
The result is OUTPUT_DIRECTORY/ct1105-stock-<id>/. Copy that folder to the top of the installer stick.

The dump has to come from the very TV it is restored to: it holds that TV's accounts, keys and
addresses. Keep it private. Images taken while Android was running can hold a user data area that
needs a factory reset after the restore.
"""
import argparse
import hashlib
from pathlib import Path
import re
import struct
import sys
import zlib

MIB = 1 << 20
CHUNK = 16 * MIB
HEAD = 0x20000
ADVCA = b"Hisilicon_ADVCA_ImgHead_MagicNum"
FASTBOOT = {"sb": (300032, "c4461947bdeebe3d81dfb0c0162e4d257397c93866518486bd178f8cd139cf26"),
            "bw": (299520, "67809ec6734468a7b3c0b0e6c76809dbe88f7ceab3f6a4d8f20d545bb91ccd6e")}
# Start of each stock partition in MiB; the last one goes to the end.
STARTS = (0, 1, 2, 4, 12, 20, 40, 60, 100, 140, 160, 161, 461, 501, 541, 581, 1381, 1421, 1461, 2261, 3061, 3093)
BL31 = 1421 * 1048576 + 24712, 36904, "b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d"
FILES = ("stock-boot.txt", "bootargs2.bin", "misc.bin", "spi-nor.bin")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Storage:
    """Reads the internal storage from one image or from the images of its partitions."""

    def __init__(self, emmc, folder):
        if emmc:
            self.parts = [(0, Path(emmc))]
        else:
            self.parts = [(start * MIB, Path(folder) / f"mmcblk0p{n}.img") for n, start in enumerate(STARTS, 1)]
        at = 0
        for start, path in self.parts:
            if start != at:
                sys.exit(f"{path.name}: the partition before it does not end at {start // MIB} MiB")
            at = start + path.stat().st_size
        self.size = at
        if at % 512 or not 2048 * MIB <= at <= 16000 * MIB:
            sys.exit(f"unexpected storage size {at}")

    def read(self, at, size):
        out = bytearray()
        for start, path in self.parts:
            end = start + path.stat().st_size
            if start < at + size and at < end:
                with path.open("rb") as f:
                    f.seek(max(at - start, 0))
                    out += f.read(min(end, at + size) - max(at, start))
        if len(out) != size:
            sys.exit(f"cannot read {size} bytes at {at}")
        return bytes(out)


def signed_environment(data):
    """Returns the slot of a stock boot environment (128 KiB) or stops."""
    env, tail = data[:0x10000], data[0x10000:]
    if struct.unpack("<I", env[:4])[0] != zlib.crc32(env[4:]) or tail[:32] != ADVCA \
            or tail[0x50:0x70] != hashlib.sha256(env).digest():
        sys.exit("the boot settings in the dump are not intact stock settings")
    values = dict(v.split(b"=", 1) for v in env[4:].split(b"\0\0", 1)[0].split(b"\0") if b"=" in v)
    if b"usb" in values[b"bootcmd"]:
        sys.exit("the dump was taken after the boot settings were changed for the USB installer")
    slots = set(re.findall(rb"[\0 ]bootid=([^\0 ]*)", b"\0" + env[4:]))
    if slots not in ({b"1"}, {b"2"}):
        sys.exit("the boot settings do not name one slot")
    return int(slots.pop())


def listing(boot, size, hashes, files):
    lines = ["ct1105-stock 1", f"id {boot['id']}", f"profile {boot['profile']}", f"slot {boot['slot']}",
             f"bytes {size}", f"chunk {CHUNK}"]
    lines += [f"file {h} {name}" for h, name in zip(files, FILES)]
    lines += [f"{n:03d} {h or 'zero'}" for n, h in enumerate(hashes)]
    text = "\n".join(lines) + "\n"
    return text + f"end {sha(text.encode())}\n"


def make(args):
    storage = Storage(args.emmc, args.partitions)
    spi = Path(args.spi).read_bytes()
    if len(spi) != 4 * MIB:
        sys.exit("the SPI dump must be exactly 4 MiB")
    profile = next((p for p, (n, h) in FASTBOOT.items() if sha(spi[:n]) == h), args.profile)
    if not profile:
        sys.exit("unknown bootloader in the SPI dump; give --profile sb or bw only if you know which board it is")
    # The flash may hold something else behind the environment, as stock.h says; the slot's own copy is complete.
    active = spi[MIB:MIB + 0x10000]
    slot = next((n for n in (1, 2) if storage.read((n - 1) * MIB, 0x10000) == active), 0)
    if not slot or signed_environment(storage.read((slot - 1) * MIB, HEAD)) != slot:
        sys.exit("the SPI dump and the storage do not have the same intact stock boot settings")
    for mib in (461, 541 if slot == 1 else 1421):
        if storage.read(mib * MIB, 32) != ADVCA:
            sys.exit(f"no stock image at {mib} MiB")
    if any(storage.read(60 * MIB, 4096)) or storage.read(581 * MIB + 4096, 4) == b"gDla":
        sys.exit("the dump was taken after another system was installed")
    args.model = args.model or ("CT1105_BW" if profile == "bw" else "CT1105_SB")
    if not re.fullmatch("[A-Za-z0-9_-]{1,31}", args.model) or not re.fullmatch("[A-Za-z0-9._-]{1,63}", args.firmware):
        sys.exit("--model and --firmware take letters, digits, '-' and '_', the firmware '.' as well")
    mac = storage.read(2 * MIB, 17).lower()
    if not all(c in b"0123456789abcdef" if i % 3 != 2 else c == 58 for i, c in enumerate(mac)):
        sys.exit("no device address in the deviceinfo partition")
    boot = dict(id=sha(mac)[:12], profile=profile, slot=slot)
    head, misc = storage.read(MIB, HEAD), storage.read(140 * MIB, 64)

    bl31 = storage.read(*BL31[:2]) if profile == "bw" else b""
    if bl31 and sha(bl31) != BL31[2]:
        sys.exit("the dump does not hold the BL31 of a CT1105-BW")

    out = Path(args.output) / f"ct1105-stock-{boot['id']}"
    if (out / "stock.txt").exists():
        sys.exit(f"{out} already holds a finished backup")
    out.mkdir(parents=True, exist_ok=True)
    texts = [f"ct1105-stock-boot 1\nprofile {profile}\nid {boot['id']}\nslot {slot}\nmodel {args.model}\n"
             f"firmware {args.firmware}\nbootargs2 {sha(head)}\nmisc {sha(misc)}\n".encode(), head, misc, spi]
    for name, data in zip(FILES, texts):
        (out / name).write_bytes(data)
    if bl31:        # the PC tool puts it into the images of a new stick
        (out / "bl31.bin").write_bytes(bl31)
    hashes, stored = [], 0
    for at in range(0, storage.size, CHUNK):
        data = storage.read(at, min(CHUNK, storage.size - at))
        if data.count(0) == len(data):
            hashes.append(None)
            continue
        hashes.append(sha(data))
        (out / f"emmc.{at // CHUNK:03d}").write_bytes(data)
        stored += len(data)
        print(f"\r{at * 100 // storage.size:3d}%", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)
    (out / "stock.txt").write_bytes(listing(boot, storage.size, hashes, [sha(t) for t in texts]).encode())
    check(out)
    print(f"{out}: {stored / 1e9:.2f} GB, slot {slot}, {profile}")


def check(folder):
    """Reads a finished folder back and compares everything with its list."""
    folder = Path(folder)
    text = (folder / "stock.txt").read_bytes().decode()
    lines = text.splitlines()
    if lines[0] != "ct1105-stock 1" or lines[-1] != "end " + sha(text[:text.rindex("end ")].encode()):
        sys.exit("stock.txt is damaged")
    size = int(lines[4].split()[1])
    if folder.name != "ct1105-stock-" + lines[1].split()[1]:
        sys.exit("the folder name does not belong to this backup")
    for line in lines[6:10]:
        _, want, name = line.split()
        if sha((folder / name).read_bytes()) != want:
            sys.exit(f"{name} is damaged")
    chunks = lines[10:-1]
    if len(chunks) != -(-size // CHUNK):
        sys.exit("stock.txt is incomplete")
    for n, line in enumerate(chunks):
        number, want = line.split()
        path = folder / f"emmc.{n:03d}"
        if int(number) != n or (want == "zero") == path.exists() or (want != "zero" and sha(path.read_bytes()) != want):
            sys.exit(f"{path.name} is damaged")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", metavar="FOLDER")
    parser.add_argument("--spi")
    parser.add_argument("--emmc")
    parser.add_argument("--partitions")
    parser.add_argument("--profile", choices=("sb", "bw"))
    parser.add_argument("--model", help="as the stock system names itself; CT1105_SB or CT1105_BW by the bootloader when left out")
    parser.add_argument("--firmware", default="unknown")
    parser.add_argument("output", nargs="?")
    args = parser.parse_args()
    if args.check:
        check(args.check)
        print("ok")
        return
    if not args.spi or not args.output or bool(args.emmc) == bool(args.partitions):
        parser.error("give --spi, one of --emmc and --partitions, and the output directory")
    make(args)


if __name__ == "__main__":
    main()
