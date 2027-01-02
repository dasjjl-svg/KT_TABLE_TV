#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The files of a release on the virtual TV: release_check.py STICK_FOLDER OUTPUT_DIRECTORY

Takes the installer out of ct1105.img, puts the files of STICK_FOLDER on a virtual stick and erases and installs a
stock TV of the real size. Then every byte that the files hold is compared with the storage. The kernel is the one of
the virtual TV, not that of ct1105.img. CT1105-BW is not covered: its installer needs KT's own files. About two minutes.
"""
import struct
import sys
import time
from pathlib import Path

import virtual_tv as vtv
from virtual_tv import MIB, SAY

AT = {name: (start * MIB, size * MIB) for name, start, size in vtv.LINEAGE_LAYOUT}


def check(good, what):
    if not good:
        raise AssertionError(what)
    print(f"  ok: {what}", flush=True)


def pieces(path):
    """(offset in the partition, data) of a plain file or of a CT1105PACK1 file."""
    with open(path, "rb") as f:
        if f.read(16) != b"CT1105PACK1".ljust(16, b"\0"):
            f.seek(0)
            for at, data in enumerate(iter(lambda: f.read(4 * MIB), b"")):
                yield at * 4 * MIB, data
            return
        _, block, count = struct.unpack("<QII", f.read(16))
        for n in struct.unpack(f"<{count}I", f.read(4 * count)):
            yield n * block, f.read(block)


def main():
    usb, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    emmc = vtv.Emmc.create(out / "emmc.img", vtv.stock_regions(fill_mib=4))
    folder = vtv.helper_folder(emmc)
    emmc.write(MIB, vtv.usb_env())
    files = {str(p.relative_to(usb)): p for p in sorted(usb.rglob("*")) if p.is_file() and not p.name.startswith(".")}
    stick = vtv.Stick.create(out / "stick.img", 8 << 30, {**files, **folder})
    installer = vtv.installer_from_image(usb / "ct1105.img", out / "installer")
    installer.chmod(0o755)
    with vtv.TV(emmc, stick, installer, out / "run") as tv:
        tv.ready()
        tv.wait(SAY + "순정 백업: 아직 없습니다")
        tv.screenshot(out / "main.png")
        tv.key("right", "right", "ok")
        time.sleep(3)
        tv.key("right", "right", "ok")              # 백업 없이 설치
        time.sleep(3)
        tv.key("right", "ok")                       # 초기화하고 설치
        tv.wait(SAY + "install complete", 3000)
    lines = [line.split() for line in (usb / "ct1105/manifest.txt").read_text().splitlines() if line[:1] not in ("", "#")]
    for _, _, name, target in lines:
        if target == "fastplay-bw":
            continue
        start, size = AT[target]
        good = total = 0
        for at, data in pieces(usb / "ct1105" / name):
            total += len(data)
            good += len(data) if emmc.read(start + at, len(data)) == data else 0
            assert not size or at + len(data) <= size, name
        check(total and good == total, f"{name}: {total} bytes are in {target}")
    print(f"released files: pass, {time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    main()
