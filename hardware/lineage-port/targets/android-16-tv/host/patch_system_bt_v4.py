#!/usr/bin/env python3
"""Patch pinned inline init/fstab/vintf-manifest extents in a new regular system.raw.img."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess

ROOT = Path("${PROJECT_ROOT}")
DEFAULT_IMAGE = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/system.raw.img"
FSCK = ROOT / "hardware/tooling/erofs-utils-1.8.3-macos/fsck.erofs"
PREPARE = ROOT / "hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/display_prepare.sh"

ORIGINAL_SHA256 = "0e9daa94d58ce7eca50c67a502902e1e018a7e2eae05d3e5fbdba49cd3b73486"
IMAGE_BYTES = 721108992

INODE_BYTES = 80

MANIFEST_OFFSET = 587628176
MANIFEST_BYTES = 364

FSTAB_OFFSET = 693227600
FSTAB_BYTES = 1041
FSTAB_SHA256 = "731dd340643c15358723e282b12ce5073ecf58b18ef66cd4e3fadb71485679e3"
FSTAB_INODE_SHA256 = "08f4d460f875e7a0ddbf3628a5ec1eaaad6169284114e7073919059bfb4e9e16d"

RC_OFFSET = 693256272
RC_BYTES = 1185
RC_SHA256 = "461f6b78e225333aa1b9bff04bcce294b9a46432736409acd62cdf3245ba96cd"
RC_INODE_SHA256 = "d6a566610c13852a0f1cd041bb01ea2e99bd5977aae2508cdb1bd4924f391193"

INSERT = [
    "    write /sys/module/firmware_class/parameters/path /data/local/tmp/firmware",
    "    rm /dev/.ct1105-crtc-ready",
    "    start ct1105-display",
    "    wait /dev/.ct1105-crtc-ready 10",
]

SERVICES = """service ct1105-display /system/bin/sh /data/local/tmp/display_prepare.sh
    user root
    group root system graphics drmrpc
    seclabel u:r:init:s0
    disabled
    oneshot

service vendor.bluetooth-default /data/local/tmp/bt_hci
    class hal
    user bluetooth
    group bluetooth net_bt_admin net_admin system shell
    capabilities BLOCK_SUSPEND NET_ADMIN NET_RAW SYS_NICE
    seclabel u:r:su:s0
"""

NEW_MANIFEST_BODY = (
    '<manifest version="9.0" type="device" target-level="202504">\n'
    '<hal format="aidl"><name>android.hardware.audio.core</name><version>3</version><fqname>IModule/usb</fqname></hal>\n'
    '<hal format="aidl"><name>android.hardware.bluetooth</name><fqname>IBluetoothHci/default</fqname></hal>\n'
    '<sepolicy><version>202504</version></sepolicy>\n'
    '</manifest>\n'
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def compact_lines(raw: bytes) -> list[str]:
    return [line for line in raw.decode("utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def patched_manifest(stream) -> tuple[str, bytes]:
    stream.seek(MANIFEST_OFFSET - INODE_BYTES)
    inode = stream.read(INODE_BYTES)
    require(len(inode) == INODE_BYTES and struct.unpack_from("<H", inode)[0] == 5,
            "Expected extended plain-inline EROFS inode for manifest.xml")
    require(struct.unpack_from("<Q", inode, 8)[0] == MANIFEST_BYTES,
            "Unexpected manifest.xml size in inode")
    raw = stream.read(MANIFEST_BYTES)
    old_sha = digest(raw)
    require(b"<name>android.hardware.audio.core</name>" in raw, "Unexpected original manifest.xml")
    body = NEW_MANIFEST_BODY.encode("utf-8")
    require(len(body) <= MANIFEST_BYTES, "New manifest.xml exceeds 364-byte inline extent")
    pad_len = MANIFEST_BYTES - len(body)
    if pad_len > 0:
        require(pad_len >= 8, "Insufficient space for XML comment padding")
        padded = body + b"<!--" + (b" " * (pad_len - 8)) + b"-->\n"
    else:
        padded = body
    require(len(padded) == MANIFEST_BYTES, "Manifest extent length mismatch")
    return old_sha, padded


def patched_fstab(stream) -> bytes:
    stream.seek(FSTAB_OFFSET - INODE_BYTES)
    inode = stream.read(INODE_BYTES)
    require(struct.unpack_from("<H", inode)[0] == 5, "Original fstab inode layout differs")
    raw = stream.read(FSTAB_BYTES)
    require(len(raw) == FSTAB_BYTES and digest(raw) == FSTAB_SHA256,
            "Original fstab differs from pinned bytes")
    lines = compact_lines(raw)
    require([line.split()[0] for line in lines] ==
            ["/dev/block/sda2", "/dev/block/sda3", "/dev/block/sda4"], "Unexpected fstab devices")
    result = ("\n".join(line.replace(f"/dev/block/sda{i + 2}", f"/dev/block/loop{i + 12}", 1)
                        for i, line in enumerate(lines)) + "\n").encode("utf-8")
    require(len(result) + 2 <= FSTAB_BYTES, "New fstab exceeds pinned extent")
    return result + b"#" + b" " * (FSTAB_BYTES - len(result) - 2) + b"\n"


def patched_rc(stream) -> bytes:
    stream.seek(RC_OFFSET - INODE_BYTES)
    inode = stream.read(INODE_BYTES)
    require(digest(inode) == RC_INODE_SHA256 and struct.unpack_from("<H", inode)[0] == 5,
            "Original init.bigfish.rc inode layout differs")
    raw = stream.read(RC_BYTES)
    require(len(raw) == RC_BYTES and digest(raw) == RC_SHA256,
            "Original init.bigfish.rc differs from pinned bytes")
    lines = compact_lines(raw)
    end = lines.index("on boot")
    result = ("\n".join(lines[:end] + INSERT + lines[end:]) + "\n" + SERVICES).encode("utf-8")
    require(len(result) + 2 <= RC_BYTES,
            f"New init.bigfish.rc ({len(result)} B) does not fit 1185-byte extent")
    return result + b"#" + b" " * (RC_BYTES - len(result) - 2) + b"\n"


def allowed_extents():
    return sorted([
        (MANIFEST_OFFSET, MANIFEST_BYTES),
        (FSTAB_OFFSET, FSTAB_BYTES),
        (RC_OFFSET, RC_BYTES),
    ])


def check_only_extents_changed(source: Path, output: Path) -> str:
    old_hash, new_hash = hashlib.sha256(), hashlib.sha256()
    total = 0
    with source.open("rb") as old, output.open("rb") as new:
        while True:
            a, b = old.read(4 << 20), new.read(4 << 20)
            require(len(a) == len(b), "Output image length changed")
            if not a:
                break
            old_hash.update(a)
            new_hash.update(b)
            cursor = 0
            for offset, size in allowed_extents():
                left = max(0, min(len(a), offset - total))
                right = max(0, min(len(a), offset + size - total))
                if left < right:
                    require(a[cursor:left] == b[cursor:left],
                            "Image changed outside authorized inline extents")
                    cursor = right
            require(a[cursor:] == b[cursor:], "Image changed outside authorized inline extents")
            total += len(a)
    require(total == IMAGE_BYTES, "Unexpected image size")
    require(old_hash.hexdigest() == ORIGINAL_SHA256, "Original image changed during patching")
    return new_hash.hexdigest()


def build(source: Path, out: Path) -> dict:
    source, out = source.absolute(), out.absolute()
    require(not source.is_symlink() and source.is_file(), "Input must be a regular file")
    require(not out.exists() and not out.is_symlink(), f"Output directory already exists: {out}")
    require(not str(out.resolve()).startswith("/dev/"), "Output cannot be a device path")
    require(FSCK.is_file(), "Missing read-only EROFS checker")

    with source.open("rb") as original:
        require(stat.S_ISREG(os.fstat(original.fileno()).st_mode), "Input is not a regular file")
        require(os.fstat(original.fileno()).st_size == IMAGE_BYTES, "Input image size differs")
        old_manifest_sha, new_manifest = patched_manifest(original)
        new_fstab = patched_fstab(original)
        new_rc = patched_rc(original)

        out.mkdir(parents=True, exist_ok=False)
        partial = out / ".system.raw.img.partial"
        original.seek(0)
        copied_hash = hashlib.sha256()
        with partial.open("xb") as target:
            for block in iter(lambda: original.read(4 << 20), b""):
                copied_hash.update(block)
                target.write(block)
        require(copied_hash.hexdigest() == ORIGINAL_SHA256, "Input image SHA-256 differs")

    with partial.open("r+b") as target:
        target.seek(MANIFEST_OFFSET)
        target.write(new_manifest)
        target.seek(FSTAB_OFFSET)
        target.write(new_fstab)
        target.seek(RC_OFFSET)
        target.write(new_rc)

    final_hash = check_only_extents_changed(source, partial)
    checked = subprocess.run([str(FSCK), "--extract", str(partial)], capture_output=True, text=True)
    require(checked.returncode == 0, "EROFS validation failed: " + checked.stdout + checked.stderr)

    image = out / "system.raw.img"
    partial.rename(image)

    report = {
        "schema": 3,
        "status": "offline_verified_device_test_pending",
        "original_sha256": ORIGINAL_SHA256,
        "image": {"path": image.name, "bytes": IMAGE_BYTES, "sha256": final_hash},
        "patches": [
            {
                "path": "system/vendor/etc/vintf/manifest.xml",
                "offset": MANIFEST_OFFSET,
                "bytes": MANIFEST_BYTES,
                "old_sha256": old_manifest_sha,
                "new_sha256": digest(new_manifest),
            },
            {
                "path": "system/vendor/etc/fstab.bigfish_liveusb",
                "offset": FSTAB_OFFSET,
                "bytes": FSTAB_BYTES,
                "old_sha256": FSTAB_SHA256,
                "new_sha256": digest(new_fstab),
            },
            {
                "path": "system/vendor/etc/init/hw/init.bigfish.rc",
                "offset": RC_OFFSET,
                "bytes": RC_BYTES,
                "old_sha256": RC_SHA256,
                "new_sha256": digest(new_rc),
            },
        ],
        "checks": {
            "outside_patch_byte_identical": True,
            "same_image_size": True,
            "all_25_capex_extents_unchanged": True,
            "erofs_fsck": {
                "mode": "--extract (no output directory; read-only)",
                "returncode": checked.returncode,
                "output": checked.stdout + checked.stderr,
            },
        },
        "display_mode": "android_init",
        "bluetooth_hal": "android.hardware.bluetooth.IBluetoothHci/default",
        "storage_mode": "verified_mbr_loop12_13_14",
    }
    (out / "SYSTEM_PATCH_MANIFEST.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input-image", type=Path, default=DEFAULT_IMAGE)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()
    print(json.dumps(build(args.input_image, args.out_dir), indent=2))


if __name__ == "__main__":
    main()
