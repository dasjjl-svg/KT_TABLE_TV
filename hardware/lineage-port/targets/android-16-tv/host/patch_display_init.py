#!/usr/bin/env python3
"""Patch pinned inline init/fstab extents in a new regular image file."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[5]
DEFAULT_IMAGE = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/system.raw.img"
FSCK = ROOT / "hardware/tooling/erofs-utils-1.8.3-macos/fsck.erofs"
PREPARE = ROOT / "hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/display_prepare.sh"
ORIGINAL_SHA256 = "0e9daa94d58ce7eca50c67a502902e1e018a7e2eae05d3e5fbdba49cd3b73486"
IMAGE_BYTES = 721108992
RC_OFFSET = 693256272
RC_BYTES = 1185
RC_SHA256 = "461f6b78e225333aa1b9bff04bcce294b9a46432736409acd62cdf3245ba96cd"
INODE_OFFSET = 693256192
INODE_BYTES = 80  # Extended inode (64 bytes) followed by its original xattrs (16).
INODE_SHA256 = "d6a566610c13852a0f1cd041bb01ea2e99bd5977aae2508cdb1bd4924f391193"
FSTAB_OFFSET = 693227600
FSTAB_BYTES = 1041
FSTAB_SHA256 = "731dd340643c15358723e282b12ce5073ecf58b18ef66cd4e3fadb71485679e3"
FSTAB_INODE_SHA256 = "08f4d460f875e7a0ddbf3628a5ec1eaaad6169284114e707919059bfb4e9e16d"
INSERT = ["    rm /dev/.ct1105-crtc-ready", "    start ct1105-display",
          "    wait /dev/.ct1105-crtc-ready 10"]
SERVICE = """service ct1105-display /system/bin/sh /data/local/tmp/display_prepare.sh
    user root
    group root system graphics drmrpc
    seclabel u:r:init:s0
    disabled
    oneshot
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def compact_lines(raw):
    return [line for line in raw.decode("utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def patched_rc(raw):
    require(len(raw) == RC_BYTES and digest(raw) == RC_SHA256, "Original init rc differs from pinned bytes")
    require(b"\r" not in raw and b"\0" not in raw, "Noncanonical init rc")
    lines = compact_lines(raw)
    require(lines.count("on post-fs-data") == 1 and lines.count("on boot") == 1,
            "Unexpected init action layout")
    # Insert at the end of the existing post-fs-data action. All original
    # commands, including their order and arguments, remain unchanged.
    end = lines.index("on boot")
    require(lines.index("on post-fs-data") < end and
            not any(line.startswith(("on ", "service "))
                    for line in lines[lines.index("on post-fs-data") + 1:end]),
            "Unexpected post-fs-data boundary")
    result = ("\n".join(lines[:end] + INSERT + lines[end:]) + "\n" + SERVICE).encode()
    require(len(result) + 2 <= RC_BYTES, "New init rc does not fit the original extent")
    return result + b"#" + b" " * (RC_BYTES - len(result) - 2) + b"\n"


def validate_extent(stream):
    stream.seek(INODE_OFFSET)
    inode = stream.read(INODE_BYTES)
    require(len(inode) == INODE_BYTES and digest(inode) == INODE_SHA256,
            "Original EROFS inode/xattr layout differs")
    require(struct.unpack_from("<H", inode)[0] == 5, "Expected extended, plain-inline EROFS inode")
    require(INODE_OFFSET + INODE_BYTES == RC_OFFSET, "Unexpected inline extent offset")
    stream.seek(RC_OFFSET)
    return patched_rc(stream.read(RC_BYTES))


def patched_fstab(raw):
    require(len(raw) == FSTAB_BYTES and digest(raw) == FSTAB_SHA256,
            "Original fstab differs from pinned bytes")
    lines = compact_lines(raw)
    require([line.split()[0] for line in lines] ==
            ["/dev/block/sda2", "/dev/block/sda3", "/dev/block/sda4"], "Unexpected fstab devices")
    result = ("\n".join(line.replace(f"/dev/block/sda{i + 2}", f"/dev/block/loop{i + 12}", 1)
                        for i, line in enumerate(lines)) + "\n").encode()
    require(len(result) + 2 <= FSTAB_BYTES, "New fstab exceeds pinned extent")
    return result + b"#" + b" " * (FSTAB_BYTES - len(result) - 2) + b"\n"


def validate_fstab_extent(stream):
    stream.seek(FSTAB_OFFSET - INODE_BYTES)
    inode = stream.read(INODE_BYTES)
    require(digest(inode) == FSTAB_INODE_SHA256 and struct.unpack_from("<H", inode)[0] == 5,
            "Original fstab inode/xattr layout differs")
    return patched_fstab(stream.read(FSTAB_BYTES))


def allowed_extents():
    return sorted([(RC_OFFSET, RC_BYTES), (FSTAB_OFFSET, FSTAB_BYTES)])


def check_only_extent_changed(source, output):
    """Compare actual bytes outside the allowed range and hash both snapshots."""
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
                    require(a[cursor:left] == b[cursor:left], "Image changed outside the allowed extents")
                    cursor = right
            require(a[cursor:] == b[cursor:], "Image changed outside the allowed extents")
            total += len(a)
    require(total == IMAGE_BYTES, "Unexpected image size")
    require(old_hash.hexdigest() == ORIGINAL_SHA256, "Original image changed during patching")
    return new_hash.hexdigest()


def build(source, out):
    source, out = Path(source).absolute(), Path(out).absolute()
    require(not source.is_symlink() and source.is_file(), "Input must be a regular, non-symlink file")
    require(not out.exists() and not out.is_symlink(), "Output directory already exists")
    require(not str(out.resolve()).startswith("/dev/"), "Output cannot be a device path")
    require(FSCK.is_file(), "Missing read-only EROFS checker")
    with source.open("rb") as original:
        require(stat.S_ISREG(os.fstat(original.fileno()).st_mode), "Input is not a regular file")
        require(os.fstat(original.fileno()).st_size == IMAGE_BYTES, "Input image size differs")
        replacement = validate_extent(original)
        fstab = validate_fstab_extent(original)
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
        target.seek(RC_OFFSET)
        target.write(replacement)
        target.seek(FSTAB_OFFSET)
        target.write(fstab)
    final_hash = check_only_extent_changed(source, partial)
    # --extract without an output directory checks every encoded file without
    # extracting or modifying anything. EROFS fsck has no '-n' option.
    checked = subprocess.run([str(FSCK), "--extract", str(partial)],
                             capture_output=True, text=True)
    require(checked.returncode == 0, "EROFS validation failed: " + checked.stdout + checked.stderr)
    image = out / "system.raw.img"
    require(not image.exists() and not image.is_symlink(), "Output image already exists")
    partial.rename(image)
    report = {
        "schema": 2, "status": "offline_verified_device_test_pending",
        "original_sha256": ORIGINAL_SHA256,
        "image": {"path": image.name, "bytes": IMAGE_BYTES, "sha256": final_hash},
        "patch": {"offset": RC_OFFSET, "bytes": RC_BYTES, "old_sha256": RC_SHA256,
                  "new_sha256": digest(replacement)},
        "patches": [{"path": "system/vendor/etc/init/hw/init.bigfish.rc",
                     "offset": RC_OFFSET, "bytes": RC_BYTES, "old_sha256": RC_SHA256,
                     "new_sha256": digest(replacement)},
                    {"path": "system/vendor/etc/fstab.bigfish_liveusb",
                     "offset": FSTAB_OFFSET, "bytes": FSTAB_BYTES, "old_sha256": FSTAB_SHA256,
                     "new_sha256": digest(fstab)}],
        "source_inputs": {str(p.relative_to(ROOT)): digest(p.read_bytes())
                          for p in (Path(__file__), PREPARE)},
        "checks": {"outside_patch_byte_identical": True, "same_image_size": True,
                   "erofs_fsck": {"mode": "--extract (no output directory; read-only)",
                                  "returncode": checked.returncode,
                                  "output": checked.stdout + checked.stderr}},
        "display_mode": "android_init",
        "storage_mode": "verified_mbr_loop12_13_14",
    }
    with (out / "SYSTEM_PATCH_MANIFEST.json").open("x", encoding="utf-8") as receipt:
        receipt.write(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-image", type=Path, default=DEFAULT_IMAGE)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.input_image, args.out_dir), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
