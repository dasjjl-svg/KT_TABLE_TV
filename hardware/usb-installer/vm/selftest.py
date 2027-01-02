#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Checks the virtual TV itself with the released v1.1.7 installer: selftest.py OUTPUT_DIRECTORY [SCENARIO ...]

CT1105_VTV_IMAGE  ct1105.img whose installer is used as it is (images, boot, backup)
CT1105_VTV_SOURCE hardware/usb-installer of the same release, built unchanged for a small payload (install)
Both default to the v1.1.7 release folder of the project.
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import virtual_tv as vtv
from virtual_tv import MIB, SAY

RELEASE = vtv._project() / "runtime/ct1105-v117-release"
IMAGE = Path(os.environ.get("CT1105_VTV_IMAGE", RELEASE / "usb/ct1105.img"))
SOURCE = Path(os.environ.get("CT1105_VTV_SOURCE", RELEASE / "source/hardware/usb-installer"))


def check(condition, what):
    if not condition:
        raise AssertionError(what)
    print(f"  ok: {what}", flush=True)


def has(messages, text):
    return any(text in message for message in messages)


def images(out, _):
    """The synthetic images are what they claim to be, checked by programs other than ours."""
    emmc = vtv.Emmc.create(out / "stock.img", vtv.stock_regions(slot=2))
    check(emmc.path.stat().st_size == 7818182656, "the eMMC has the real unit's size")
    for mib in (0, 1):
        env = emmc.read(mib * MIB, 0x10000)
        check(struct.unpack("<I", env[:4])[0] == zlib.crc32(env[4:]), f"environment CRC at {mib} MiB")
    for mib in (461, 501, 541, 1381, 1421):
        head = emmc.read(mib * MIB, 64)
        end, = struct.unpack_from("<I", head, 0x30)
        signature = emmc.read(mib * MIB + end, 256)
        n, _ = vtv.test_key()
        opened = pow(int.from_bytes(signature, "big"), 3, n).to_bytes(256, "big")
        check(head.startswith(vtv.ADVCA) and opened.endswith(hashlib.sha256(emmc.read(mib * MIB, end)).digest()),
              f"signed image at {mib} MiB")
    check(emmc.read(161 * MIB, 300 * MIB).count(0xFF) == 300 * MIB, "qbdata is all 0xFF")
    check(emmc.read(60 * MIB, 80 * MIB).count(0) == 80 * MIB, "fastplay and fastplaybak are zero")
    fsck = str(Path(vtv.mke2fs()).resolve().with_name("e2fsck"))
    for name, size in (("system 1", 581), ("system 2", 1461), ("cache", 2261), ("tmpdata", 3061), ("userdata", 3093)):
        result = subprocess.run([fsck, "-fn", f"{emmc.path}?offset={size * MIB}"], capture_output=True, text=True)
        check(result.returncode == 0, f"e2fsck accepts {name} at {size} MiB")
    folder = vtv.helper_folder(emmc)
    name = hashlib.sha256(vtv.MAC.lower().encode()).hexdigest()[:12]
    check({path.split("/")[0] for path in folder} == {f"ct1105-stock-{name}"} and
          [line.split()[0] for line in folder[f"ct1105-stock-{name}/stock-boot.txt"].decode().splitlines()] ==
          ["ct1105-stock-boot", "profile", "id", "slot", "model", "firmware", "bootargs2", "misc"], "the helper's folder")

    files = {"ct1105.img": b"not a boot image", "empty": b"", "깊은 폴더/한글 이름 파일.txt": "한글".encode(),
             **{f"many/file number {n}.bin": vtv.noise(n, 5000 + n) for n in range(300)},
             "large.bin": vtv.noise("large", 9 * MIB + 5)}
    tools = vtv.Tools()
    for size in (64 * MIB, 8 << 30, 32 << 30):
        stick = vtv.Stick.create(out / "stick.img", size, files)
        check({n: len(d) for n, d in files.items()} == stick.files() and
              all(stick.sha256(n) == hashlib.sha256(d).hexdigest() for n, d in files.items()),
              f"{size >> 20} MiB stick reads back")
        # fsck.vfat has no offset option, so it gets a link to the partition only: a copy from sector 2048 on.
        part = tools.work / f"ct1105-vtv-{os.getpid()}-00000000"
        part.mkdir()
        try:
            with open(stick.path, "rb") as source, open(part / "part.img", "wb") as target:
                target.truncate(size - vtv.Stick.START)
                source.seek(vtv.Stick.START)
                vtv.write_sparse(target, 0, source)
            command, options = tools.shell("/usr/sbin/fsck.vfat", "-nv", f"/work/{part.name}/part.img")
            result = subprocess.run(command, capture_output=True, text=True, **options)
        finally:
            shutil.rmtree(part)
        (out / f"fsck-{size >> 20}.log").write_text(result.stdout + result.stderr)
        check(result.returncode == 0, f"fsck.vfat accepts the {size >> 20} MiB stick")


def boot(out, installer):
    """Sees the storage, the partitions, a stick that arrives late, keys, the screen and the reboot."""
    emmc = vtv.Emmc.create(out / "emmc.img", vtv.stock_regions(slot=2), boot_partitions=True)
    before = emmc.clone(out / "before.img")
    stick = vtv.Stick.create(out / "stick.img", 8 << 30, {"ct1105.img": b"x"})
    with vtv.TV(emmc, stick, installer, out / "run", plugged=False) as tv:
        tv.wait(SAY + "USB: 아직 보이지 않습니다")
        check(has(tv.messages, "screen /dev/dri/card0 1920x1080"), "the installer draws on a 1920x1080 screen")
        check(has(tv.messages, "내장 저장소: 7.8 GB, 파티션 19개"), "7.8 GB eMMC with 19 partitions")
        check(has(tv.messages, "현재 부팅 설정: 내장 저장소로 부팅"), "the stock environment is valid and boots from eMMC")
        check("mmcblk0boot1" in tv.log, "boot partitions are there")
        tv.plug()
        tv.wait(SAY + "USB: sda1")
        time.sleep(0.5)
        check("ct1105.img 있음" in tv.messages[-1], "the stick is found after it is plugged in")
        print(f"  {tv.screenshot(out / 'main.png')}")
        first = (out / "main.png").read_bytes()
        tv.key("right")
        check(tv.screenshot(out / "main-2.png").read_bytes() != first, "a key moves the selection")
        tv.unplug()
        tv.wait("USB disconnect")
        tv.key("right", "right", "ok")
        check(tv.wait_off(30) == "guest-reset", "the reboot button restarts the TV")
    check(emmc.changed(before) == [], "the eMMC is unchanged")
    emmc = vtv.Emmc.create(out / "emmc.img", vtv.lineage_regions())
    with vtv.TV(emmc, stick, installer, out / "run-no-screen", model=vtv.MODEL_BW, screen=False) as tv:
        tv.ready()
        check(has(tv.messages, "현재 부팅 설정: USB 우선, 없으면 내장 저장소"), "a TV with our system starts from the stick first")
        check(has(tv.messages, "no screen; continuing"), "it also runs without a screen")
        check(has(tv.messages, "기기: Kaonmedia CT1105-BW (Hi3798CV200)"), "the model string is a parameter")
        check(tv.count_written() == {"emmc": 0, "stick": 0}, "nothing is written by looking")


def backup(out, installer):
    """The release's own backup at full size: cut once in the middle, then completed on a second start."""
    emmc = vtv.Emmc.create(out / "emmc.img", vtv.stock_regions(slot=2), boot_partitions=True)
    before = emmc.clone(out / "before.img")
    stick = vtv.Stick.create(out / "stick.img", 8 << 30, {"ct1105.img": b"x"})

    with vtv.TV(emmc, stick, installer, out / "cut") as tv:
        tv.ready()
        tv.key("right", "ok", "right")
        tv.cut_when(stick_bytes=300 * MIB)
        tv.key("ok")
        check(tv.wait_off(900) == "power cut", "power cut during the copy")
        check(tv.written["stick"] >= 300 * MIB, f"after {tv.written['stick'] >> 20} MiB on the stick")
    check(not any(name.endswith("manifest.txt") for name in stick.files()), "the cut backup has no manifest")
    with vtv.TV(emmc, stick, installer, out / "again") as tv:
        tv.ready()
        tv.key("right", "ok", "right", "ok")
        tv.wait("2/2  USB에 저장된 내용 확인 (", 1800)
        print(f"  {tv.screenshot(out / 'checking.png')}")
        tv.wait(SAY + "backup complete", 1800)
        print(f"  {tv.screenshot(out / 'done.png')}")
        check(tv.count_written()["emmc"] == 0, "the eMMC was not written")
    files = stick.files()
    folder = next(name for name in files if name.endswith("/manifest.txt")).rsplit("/", 1)[0]
    lines = [line.split() for line in stick.read(folder + "/manifest.txt").decode().splitlines() if line[0] != "#"]
    at = 0
    for digest, size, name in lines:
        if name.startswith("mmcblk0."):
            check(emmc.sha256(at, int(size)) == digest == stick.sha256(f"{folder}/{name}"), f"{name} equals the eMMC")
            at += int(size)
    check(at == 1717 * MIB, "everything up to userdata is in the backup")
    check({name for _, _, name in lines if "boot" in name} == {"mmcblk0boot0.000", "mmcblk0boot1.000"}, "boot partitions")
    check(emmc.changed(before) == [], "the eMMC is unchanged")


def install(out, _):
    """An installation from stock with a small synthetic payload, cut twice, then completed."""
    system = vtv.noise("system", 48 * MIB) + bytes(16 * MIB) + vtv.noise("system end", 5 * MIB + 4096)
    entries = {
        "system.img": ("system", system), "boot.img": ("fastplay", b"ANDROID!" + vtv.noise("boot", 12 * MIB - 8)),
        "env.bin": ("bootargs2", vtv.usb_env()),
        "userdata.pack": ("userdata", vtv.pack(vtv.filesystem(256 * MIB, "CT1105_DATA", {"a": b"b"}))),
        "cache.pack": ("cache", vtv.pack(vtv.filesystem(64 * MIB, "cache", {}))),
        "tmpdata.pack": ("tmpdata", vtv.pack(vtv.filesystem(32 * MIB, "metadata", {})))}
    files, manifest = vtv.payload(entries)
    installer = vtv.build_installer(out / "build", SOURCE, manifest)
    emmc = vtv.Emmc.create(out / "emmc.img", vtv.stock_regions(slot=2))
    before = emmc.clone(out / "before.img")
    stick = vtv.Stick.create(out / "stick.img", 8 << 30, {"ct1105.img": b"x", **files})
    start = ("right", "right", "ok", "right", "ok")

    with vtv.TV(emmc, stick, installer, out / "wrong-model", model=vtv.MODEL_BW) as tv:
        tv.ready()
        tv.key(*start)
        tv.wait("failed: CT1105-SB, CT1105-LW 또는 CT1105에서만", fail=())
        check(tv.count_written()["emmc"] == 0, "v1.1.7 refuses the BW board and writes nothing")
    with vtv.TV(emmc, stick, installer, out / "cut-1") as tv:
        tv.ready()
        tv.key(*start[:-1])
        tv.cut_when(emmc_bytes=20 * MIB)
        tv.key("ok")
        check(tv.wait_off() == "power cut", "power cut while the system is written")
        print(f"  {tv.written['emmc'] / MIB:.1f} MiB written at the cut")
    check(emmc.changed(before) == ["system"], "only the system area was touched so far")
    check(emmc.read(581 * MIB, len(system)) != system, "and it is incomplete")
    with vtv.TV(emmc, stick, installer, out / "cut-2") as tv:
        tv.ready()
        check(has(tv.messages, "현재 부팅 설정: 내장 저장소로 부팅"), "the second start still finds the stock environment")
        tv.key(*start[:-1])
        tv.cut_when(text="3/3  부팅 영역 쓰기 (")
        tv.key("ok")
        check(tv.wait_off() == "power cut", "power cut before the boot areas")
    check(emmc.read(581 * MIB, len(system)) == system, "the system is complete now")
    check(emmc.read(MIB, 0x10000) == before.read(MIB, 0x10000), "the boot environment is still the old one")
    with vtv.TV(emmc, stick, installer, out / "complete") as tv:
        tv.ready()
        tv.key(*start)
        tv.wait(SAY + "install complete", 900)
        time.sleep(1)
        print(f"  {tv.screenshot(out / 'installed.png')}")
    for target, offset in (("system", 581), ("fastplay", 60), ("bootargs2", 1)):
        data = next(data for name, data in entries.values() if name == target)
        check(emmc.read(offset * MIB, len(data)) == data, f"{target} holds the payload")
    check(emmc.read(140 * MIB, 64) == b"boot-kernel".ljust(32, b"\0") + b"install-success-2".ljust(32, b"\0"), "misc command")
    check(emmc.read(1717 * MIB + 1144, 11) == b"CT1105_DATA", "userdata is the new file system")
    check(emmc.changed(before) == ["bootargs2", "fastplay", "misc", "tmpdata", "system", "cache", "userdata"],
          "no other partition changed")
    with vtv.TV(emmc, stick, installer, out / "after") as tv:
        tv.ready()
        check(has(tv.messages, "현재 부팅 설정: USB 우선, 없으면 내장 저장소"), "the next start sees the new environment")
        check(has(tv.messages, "boot-kernel / install-success-2"), "and the bootloader command")


SCENARIOS = {"images": images, "boot": boot, "backup": backup, "install": install}


def main():
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    installer = vtv.installer_from_image(IMAGE, out / "installer")
    result = {"installer": hashlib.sha256(installer.read_bytes()).hexdigest()}
    failed = False
    for name in sys.argv[2:] or SCENARIOS:
        folder = out / name
        folder.mkdir(exist_ok=True)
        print(f"{name}: {SCENARIOS[name].__doc__.splitlines()[0]}", flush=True)
        started = time.monotonic()
        try:
            SCENARIOS[name](folder, installer)
            result[name] = f"pass, {time.monotonic() - started:.0f} s"
        except (AssertionError, vtv.VirtualTVError, subprocess.CalledProcessError, OSError) as error:
            failed = True
            result[name] = f"FAIL: {error}"
        print(f"{name}: {result[name]}", flush=True)
        if not failed:
            for image in folder.glob("*.img"):
                image.unlink()          # several hundred MiB each; a failed scenario keeps them
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    sys.exit(failed)


if __name__ == "__main__":
    main()
