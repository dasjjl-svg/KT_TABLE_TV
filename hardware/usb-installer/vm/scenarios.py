#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The installer of this folder on the virtual TV: scenarios.py OUTPUT_DIRECTORY [SCENARIO ...]

../installer.c is built for a small made-up payload. release_check.py runs the files of a release.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import images
import virtual_tv as vtv
from virtual_tv import MIB, SAY

# The real size takes an emulated CPU most of an hour per scenario. Nothing in the code depends on it.
images.EMMC_BYTES = 3157 * MIB

BACKUP, INSTALL, RESTORE, RUN = ("right", "ok"), ("right",) * 2 + ("ok",), ("right",) * 3 + ("ok",), ("right",) * 4 + ("ok",)
YES = ("right", "ok")

RUNNER = r'''
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
int main(int argc, char **argv)
{
	FILE *log;
	struct stat a, b;
	int usb = stat("/usb", &a) || stat("/", &b) || a.st_dev != b.st_dev, proc = !access("/proc/self", F_OK);

	mknod("/dev/kmsg", S_IFCHR | 0600, makedev(1, 11));
	log = fopen("/dev/kmsg", "w");
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	fprintf(log, "runner: pid %d argc %d %s %s usb %d proc %d emmc %d stick %d\n", getpid(), argc, argv[0], argv[1], usb,
		proc, !access("/sys/class/block/mmcblk0", F_OK), !access("/sys/class/block/sda1", F_OK));
	fclose(log);
	umount("/sys");
	if (FAILS)
		execl("/installer", "/init", "--run-failed", "시험용 실패 메시지", (char *)NULL);
	sync();
	reboot(RB_AUTOBOOT);
	return 1;
}
'''


def check(condition, what):
    if not condition:
        raise AssertionError(what)
    print(f"  ok: {what}", flush=True)


def has(tv, text):
    return any(text in message for message in tv.messages)


def shot(tv, path):
    """A picture of a page that does not change any more; an emulated CPU can be seconds behind the keys."""
    last = b""
    for _ in range(20):
        time.sleep(1)
        now = tv.screenshot(path).read_bytes()
        if now == last and len(now) > 20000:
            return
        last = now
    raise AssertionError(f"{path.name}: the screen does not come to rest")


def first_page(tv):
    """Waits for the last line of the report."""
    tv.ready()
    tv.wait(SAY + "순정 백업: ")


def payload():
    system = bytes(4096) + b"gDla" + vtv.noise("system", 24 * MIB) + bytes(8 * MIB)
    return {
        "system.img": ("system", system), "boot.img": ("fastplay", b"ANDROID!" + vtv.noise("boot", 8 * MIB - 8)),
        "env.bin": ("bootargs2", vtv.usb_env()),
        "userdata.pack": ("userdata", vtv.pack(vtv.filesystem(128 * MIB, "CT1105_DATA", {"a": b"b"}))),
        "cache.pack": ("cache", vtv.pack(vtv.filesystem(64 * MIB, "cache", {}))),
        "tmpdata.pack": ("tmpdata", vtv.pack(vtv.filesystem(32 * MIB, "metadata", {})))}


def armed_tv(out, extra=None, slot=2):
    """A stock TV after button 3 and the restart, and its stick."""
    emmc = vtv.Emmc.create(out / "emmc.img", vtv.stock_regions(slot=slot, fill_mib=4))
    stock = emmc.clone(out / "stock.img")
    files, manifest = vtv.payload(payload())
    installer = vtv.build_installer(out / "build", manifest_sha256=manifest)
    folder = vtv.helper_folder(emmc, slot=slot)
    emmc.write(MIB, vtv.usb_env())
    stick = vtv.Stick.create(out / "stick.img", 4 << 30, {"ct1105.img": b"x", **files, **folder, **(extra or {})})
    return emmc, stock, stick, installer


def bootloader(emmc):
    """What the stock bootloader does with the command in misc. Returns the settings it would start with."""
    command = emmc.read(140 * MIB, 64)
    if not command.startswith(b"boot-kernel\0"):
        return None
    emmc.write(140 * MIB, bytes(64))
    return emmc.read((int(command[48:49]) - 1) * MIB, 0x20000)


def same(emmc, stock):
    return emmc.sha256(0, images.EMMC_BYTES) == stock.sha256(0, images.EMMC_BYTES)


def backup(out):
    """The stock backup with a power cut in the middle, and the second run that finishes it."""
    emmc, before, stick, installer = armed_tv(out)
    with vtv.TV(emmc, stick, installer, out / "1-cut") as tv:
        tv.ready()
        tv.wait(SAY + "순정 백업: 아직 없습니다")
        tv.key(*BACKUP)
        shot(tv, out / "backup-ask.png")
        tv.key("right")
        tv.cut_when(stick_bytes=30 * MIB)
        tv.key("ok")
        check(tv.wait_off(900) == "power cut", "power cut during the backup")
    check(not any(n.endswith("/stock.txt") for n in stick.files()), "the cut backup is not taken for a finished one")
    with vtv.TV(emmc, stick, installer, out / "2-again") as tv:
        tv.ready()
        tv.key(*BACKUP, *YES)
        tv.wait(SAY + "stock backup complete", 1200)
        check(tv.count_written()["emmc"] == 0, "the backup writes nothing to the TV")
    check(any(n.endswith("/stock.txt") for n in stick.files()), "the second run finishes the backup")


def stock(out):
    """Stock backup, installation and restore in one life, with a power cut in the restore."""
    emmc, before, stick, installer = armed_tv(out)
    with vtv.TV(emmc, stick, installer, out / "1-install") as tv:
        tv.ready()
        tv.wait(SAY + "순정 백업: 아직 없습니다")
        tv.wait(SAY + "USB 없이 켜기: 지금은 USB가 있어야 켜집니다")
        shot(tv, out / "main-stock.png")
        tv.key(*INSTALL)
        shot(tv, out / "install-stock.png")
        tv.key(*YES, *YES)
        tv.wait("3/3  USB에 저장된 내용 확인", 1200)
        tv.screenshot(out / "backup-running.png")
        tv.wait(SAY + "stock backup complete", 1200)
        time.sleep(2)
        shot(tv, out / "backup-done.png")
        check(tv.count_written()["emmc"] == 0, "the backup writes nothing to the TV")
        tv.key("ok")
        shot(tv, out / "install-ask.png")
        tv.key(*YES)
        tv.wait(SAY + "install complete", 1200)
    check(emmc.read(581 * MIB + 4096, 4) == b"gDla", "the system is installed")
    check(bootloader(emmc) == emmc.read(MIB, 0x20000), "and the bootloader takes its settings")
    with vtv.TV(emmc, stick, installer, out / "2-restore-cut") as tv:
        tv.ready()
        tv.wait(SAY + "순정 백업: 이 USB에 이 TV의 순정 백업이 있습니다 (복원할 수 있음)")
        tv.key(*RESTORE)
        shot(tv, out / "restore-ask.png")
        tv.key("right")
        tv.cut_when(emmc_bytes=20 * MIB)
        tv.key("ok")
        check(tv.wait_off(1200) == "power cut", "power cut during the restore")
    check(emmc.read(MIB, 0x10000) == vtv.usb_env(), "the TV still starts from the stick")
    with vtv.TV(emmc, stick, installer, out / "3-restore") as tv:
        tv.ready()
        tv.key("right", "ok")
        time.sleep(1)
        shot(tv, out / "backup-after-cut.png")
        tv.key("ok")
        time.sleep(1)
        check(tv.count_written() == {"emmc": 0, "stick": 0}, "no backup of a half restored system")
        tv.key("left")                      # the menu stays on the button that was used last
        tv.key(*RESTORE, *YES)
        tv.wait(SAY + "stock restore complete, slot 2", 1800)
        time.sleep(2)
        shot(tv, out / "restore-done.png")
    check(bootloader(emmc) == before.read(MIB, 0x20000), "the bootloader gets the signed stock settings back")
    check(same(emmc, before), "every byte of the storage is as before")


def bw(out):
    """A CT1105-BW: backup, installation and restore. Only its own boot image is used, its boot settings stay."""
    sys.path.insert(0, str(Path(vtv.INSTALLER_SOURCE, "upgrade")))
    from test_install_boards import BL31_AT, BL31_ON_TV, WIFI_ON_TV, bw_image
    bl31_size, wifi_size = 36904, 8124
    emmc = vtv.Emmc.create(out / "emmc.img", vtv.stock_regions(fill_mib=4))
    emmc.write(WIFI_ON_TV, vtv.noise("wifi", wifi_size))
    before = emmc.clone(out / "stock.img")
    folder = vtv.helper_folder(emmc, profile="bw", model="CT1105_BW")
    emmc.write(MIB, vtv.env([("bootcmd", "made up for this test"), ("bootargs", f"blkdevparts={images.blkdevparts(images.LINEAGE_LAYOUT)}")]))
    armed = emmc.read(MIB, 0x20000)
    image, wifi_at = bw_image()
    files, manifest = vtv.payload({**payload(), "boot-bw.img": ("fastplay-bw", image)})
    files["ct1105/boot.img"] = b"not read on this board"
    bl31, wifi = emmc.read(BL31_ON_TV, bl31_size), emmc.read(WIFI_ON_TV, wifi_size)

    # The hashes of KT's files and of the two boot settings in the source are replaced by those of the made-up ones.
    source = out / "source"
    shutil.copytree(vtv.INSTALLER_SOURCE, source, dirs_exist_ok=True, ignore=shutil.ignore_patterns("vm", "upgrade", "__pycache__"))
    text = (source / "installer.c").read_text()
    pin = {name: text.split(f'#define {name} "')[1][:64] for name in ("BW_P1_SHA256", "BW_ENV_SHA256")}
    for old, data in ((pin["BW_P1_SHA256"], emmc.read(0, 0x20000)), (pin["BW_ENV_SHA256"], armed[:images.ENV_BYTES]),
                      (text.split("[BW_BL31] = {")[1].split('"')[1], bl31), (text.split("[BW_WIFI] = {")[1].split('"')[1], wifi)):
        assert text.count(old) == 1
        text = text.replace(old, hashlib.sha256(data).hexdigest())
    (source / "installer.c").write_text(text)
    installer = vtv.build_installer(out / "build", source=source, manifest_sha256=manifest)
    stick = vtv.Stick.create(out / "stick.img", 4 << 30, {"kttvboot.img": b"x", **files, **folder})

    with vtv.TV(emmc, stick, installer, out / "0-other", model=vtv.MODEL_SB) as tv:
        first_page(tv)
        tv.key(*INSTALL)
        tv.key("right", "right", "ok", *YES)
        tv.wait(SAY + "failed: 이 부팅 이미지와 TV의 기판이 맞지 않습니다", fail=())
        check(tv.count_written()["emmc"] == 0, "the image for the other board writes nothing")
    with vtv.TV(emmc, stick, installer, out / "1-install", model=vtv.MODEL_BW) as tv:
        first_page(tv)
        check(not has(tv, "USB 없이 켜기"), "this board starts without the stick")
        shot(tv, out / "main-bw.png")
        tv.key(*INSTALL, *YES, *YES)
        tv.wait(SAY + "stock backup complete", 1800)
        check(tv.count_written()["emmc"] == 0, "the backup writes nothing to the TV")
        time.sleep(2)                       # a page takes no key that was pressed before it was there
        shot(tv, out / "backup-done.png")
        tv.key("ok")
        shot(tv, out / "install-ask.png")
        tv.key(*YES)
        tv.wait(SAY + "install complete", 1200)
        time.sleep(1)
        shot(tv, out / "install-done.png")
    filled = bytearray(image)
    filled[BL31_AT:BL31_AT + bl31_size], filled[wifi_at:wifi_at + wifi_size] = bl31, wifi
    check(emmc.read(60 * MIB, len(filled)) == filled, "the boot image holds the TV's own two files")
    check(emmc.read(581 * MIB + 4096, 4) == b"gDla", "the system is installed")
    check(emmc.read(MIB, 0x20000) == armed and bootloader(emmc) is None, "the boot settings are untouched")
    with vtv.TV(emmc, stick, installer, out / "2-restore", model=vtv.MODEL_BW) as tv:
        first_page(tv)
        tv.key(*RESTORE, *YES)
        tv.wait(SAY + "stock restore complete, slot 2", 1800)
    check(bootloader(emmc) == before.read(MIB, 0x20000), "the bootloader gets the signed stock settings back")
    check(same(emmc, before), "every byte of the storage is as before")


def undo(out):
    """A TV that only went through button 3 gets its boot settings back, without a backup; also in slot 1."""
    for slot in (2, 1):
        folder = out / str(slot)
        folder.mkdir(exist_ok=True)
        emmc, before, stick, installer = armed_tv(folder, slot=slot)
        with vtv.TV(emmc, stick, installer, folder / "run") as tv:
            first_page(tv)
            tv.wait(SAY + "USB 없이 켜기")
            tv.key(*RESTORE)
            shot(tv, out / "undo-ask.png")
            tv.key(*YES)
            tv.wait(SAY + f"stock boot settings put back, slot {slot}")
            time.sleep(1)
            shot(tv, out / "undo-done.png")
            check(tv.count_written()["emmc"] < MIB, "only the boot settings were written")
        check(bootloader(emmc) == before.read((slot - 1) * MIB, 0x20000), f"slot {slot}: stock settings again")
        check(same(emmc, before), "every byte of the storage is as before")
        for image in folder.glob("*.img"):
            image.unlink()


def run(out):
    """A system that runs from the stick: countdown, menu, hand-over without internal storage, and a failed start."""
    extra = {"ct1105-run.txt": b"lineage\r\n", "ct1105-usb/usb.txt": b"x", "ct1105-ha/ha.txt": b"x"}
    emmc, _, stick, installer = armed_tv(out, extra)
    before = emmc.clone(out / "before.img")
    (out / "runner.c").write_text(RUNNER)
    plain = vtv.cpio
    for fails in (0, 1):
        vtv.Tools().clang(f"-DFAILS={fails}", out / "runner.c", "-o", out / f"runner-{fails}")
    files = [(f"ct1105/{name}", 0o100755, (out / f"runner-{fails}").read_bytes(), (0, 0))
             for fails, name in enumerate(("run-lineage", "run-ha"))]
    vtv.cpio = lambda entries: plain([("ct1105", 0o040755, b"", (0, 0)), *files, *entries])
    try:
        with vtv.TV(emmc, stick, installer, out / "countdown") as tv:
            first_page(tv)
            time.sleep(4)
            tv.screenshot(out / "countdown.png")
            line = tv.wait("runner: ")
            check(line.endswith("pid 1 argc 2 run-lineage sda1 usb 0 proc 0 emmc 0 stick 1"), f"hand-over: {line}")
            check(tv.wait_off(60) == "guest-reset", "the system that runs from the stick can restart the TV")
        with vtv.TV(emmc, stick, installer, out / "menu") as tv:
            first_page(tv)
            tv.key("right")
            shot(tv, out / "menu.png")
            tv.key(*RUN[:-1], "right", "ok")
            line = tv.wait("runner: ")
            check("run-ha sda1" in line and "emmc 0" in line, f"from the menu: {line}")
            tv.wait(SAY + "failed: 시험용 실패 메시지", fail=())
            shot(tv, out / "run-failed.png")
            tv.key("ok")
            check(tv.wait_off(60) == "guest-reset", "a failed start ends in a restart")
    finally:
        vtv.cpio = plain
    check(emmc.changed(before) == [], "the internal storage is unchanged")


SCENARIOS = {"backup": backup, "stock": stock, "bw": bw, "undo": undo, "run": run}


def main():
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    out, failed, result = Path(sys.argv[1]), False, {}
    source = Path(vtv.INSTALLER_SOURCE, "installer.c").read_bytes()
    result["installer.c"] = hashlib.sha256(source).hexdigest()
    for name in sys.argv[2:] or SCENARIOS:
        folder = out / name
        folder.mkdir(parents=True, exist_ok=True)
        print(f"{name}: {SCENARIOS[name].__doc__.splitlines()[0]}", flush=True)
        started = time.monotonic()
        try:
            SCENARIOS[name](folder)
            result[name] = f"pass, {time.monotonic() - started:.0f} s"
            for image in folder.glob("*.img"):
                image.unlink()
        except (AssertionError, vtv.VirtualTVError, subprocess.CalledProcessError, OSError) as error:
            failed = True
            result[name] = f"FAIL: {error}"
        print(f"{name}: {result[name]}", flush=True)
        (out / f"result-{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    sys.exit(failed)


if __name__ == "__main__":
    main()
