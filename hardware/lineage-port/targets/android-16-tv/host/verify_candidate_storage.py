#!/usr/bin/env python3
"""Read-only storage-header verification for a freshly built V6 USB candidate.

Checks regular image files, never disks, mounts or serial devices. This is a
bounded header/contract check, not a replacement for filesystem fsck, full image
hash verification, signed payload verification, or physical boot acceptance.
Clean ext4 state is required for distribution; runtime preinit deliberately lets
Android recover its own dirty journal after a subsequent power interruption.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys

ROOT = Path(__file__).resolve().parents[5]
PREINIT_RELATIVE = "hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/liveusb_preinit.c"
PREINIT_SOURCE = ROOT / PREINIT_RELATIVE
DISK_ID = 0xC1105A16
PARTITIONS = ((True, 0x0c, 2048, 262144), (False, 0x83, 264192, 1638400),
              (False, 0x83, 1902592, 131072), (False, 0x83, 2033664, 4194304))
IMAGE_BYTES = (PARTITIONS[-1][2] + PARTITIONS[-1][3]) * 512
LABELS = {3: "CT1105_META_V6", 4: "CT1105_DATA_V6"}


def require(value, message):
    if not value:
        raise ValueError(message)


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def regular_file(path):
    """Reject symlinks and special files before opening, then recheck the fd."""
    path = Path(path)
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode), f"Not a regular file: {path}")
    stream = path.open("rb")
    after = os.fstat(stream.fileno())
    if not stat.S_ISREG(after.st_mode) or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
        stream.close()
        raise ValueError("Input changed while opening")
    return stream


def expected_mbr():
    def chs(lba):
        cylinder, remainder = divmod(lba, 255 * 63)
        if cylinder >= 1024:
            return b"\xfe\xff\xff"
        head, sector0 = divmod(remainder, 63)
        return bytes((head, sector0 + 1 | (cylinder >> 2 & 0xc0), cylinder & 255))
    data = bytearray(512)
    struct.pack_into("<I", data, 440, DISK_ID)
    for index, (bootable, kind, start, sectors) in enumerate(PARTITIONS):
        offset = 446 + index * 16
        data[offset:offset + 8] = bytes((0x80 if bootable else 0,)) + chs(start) + bytes((kind,)) + chs(start + sectors - 1)
        struct.pack_into("<II", data, offset + 8, start, sectors)
    data[510:512] = b"\x55\xaa"
    return bytes(data)


def verify_mbr(data, image_bytes):
    require(image_bytes == IMAGE_BYTES, f"Candidate image size must be exactly {IMAGE_BYTES} bytes")
    require(data == expected_mbr(), "MBR differs from exact V6 disk ID, partition geometry, flags or CHS")
    return {"disk_id": f"{DISK_ID:08x}", "partitions": [list(p) for p in PARTITIONS],
            "exact_sector_verified": True, "image_bytes": image_bytes}


def verify_erofs(sb, partition_bytes, expected_bytes):
    require(len(sb) == 1024, "Truncated EROFS superblock")
    require(u32(sb, 0) == 0xe0f5e1e2, "Wrong EROFS magic")
    require(9 <= sb[12] <= 14, "Invalid EROFS block-size shift")
    used = u32(sb, 36) << sb[12]
    require(type(expected_bytes) is int and 1024 < expected_bytes <= partition_bytes,
            "Invalid declared system image size")
    require(used == expected_bytes, "EROFS used size differs from system patch receipt")
    # Only init/fstab bytes change in this generation's preserved EROFS image.
    require(u32(sb, 8) == 7 and u32(sb, 80) == 1,
            "EROFS feature flags differ from the preserved system image")
    require(struct.unpack_from("<H", sb, 86)[0] == 0, "EROFS references external devices")
    return {"partition_bytes": partition_bytes, "used_bytes": used, "block_size": 1 << sb[12],
            "blocks": u32(sb, 36), "feature_compat": u32(sb, 8), "feature_incompat": u32(sb, 80)}


def verify_ext4(sb, partition_bytes, label):
    require(len(sb) == 1024, "Truncated ext4 superblock")
    require(sb[56:58] == b"\x53\xef", "Wrong ext4 magic")
    shift, blocks = u32(sb, 24), u32(sb, 4)
    require(shift <= 6 and u32(sb, 0x150) == 0, "Invalid ext4 block shift or high block count")
    require(blocks << (10 + shift) == partition_bytes, "ext4 block count differs from partition size")
    require(sb[120:136] == label.encode("ascii").ljust(16, b"\0"), "Wrong ext4 generation label")
    compat, incompat, ro_compat = (u32(sb, offset) for offset in (92, 96, 100))
    # Current e2fsprogs profile: journal/ext_attr/resize_inode/dir_index/orphan_file;
    # filetype/extents/64bit/flex_bg. In particular RECOVER, JOURNAL_DEV and
    # metadata_csum_seed must not slip into a newly distributed candidate.
    require(compat & 4 and not compat & ~0x103c, "Unexpected ext4 compatible feature flags")
    require(incompat & 0x42 == 0x42 and not incompat & ~0x2c2,
            "Unexpected ext4 incompatible flags or journal recovery required")
    require(not ro_compat & ~0x46b, "Unexpected ext4 read-only-compatible feature flags")
    state = struct.unpack_from("<H", sb, 58)[0]
    require(state == 1, "New ext4 image is not clean or reports filesystem errors")
    require(u32(sb, 0xe4) == 0 and not any(sb[0xd0:0xe0]), "ext4 uses an external journal")
    require(u32(sb, 0xe0) != 0 and u32(sb, 0xe8) == 0, "Invalid journal inode or pending orphan list")
    return {"partition_bytes": partition_bytes, "block_size": 1 << (10 + shift), "blocks": blocks,
            "label": label, "state": state, "feature_compat": compat,
            "feature_incompat": incompat, "feature_ro_compat": ro_compat}


def verify_preinit_contract(source, compiled):
    """Check source constants and pin them to the candidate compiler receipt."""
    with regular_file(source) as stream:
        raw = stream.read()
    text = raw.decode("utf-8")
    require(compiled.get("display_mode") == "android_init", "Compiled preinit is not strict init-managed mode")
    digest = hashlib.sha256(raw).hexdigest()
    require(compiled.get("source_inputs", {}).get(PREINIT_RELATIVE) == digest,
            "Preinit source differs from the candidate compiler receipt")
    def define(name):
        matches = re.findall(r"(?m)^#define\s+" + name + r"\s+([^\r\n]+)$", text)
        require(len(matches) == 1, f"Missing or ambiguous preinit constant: {name}")
        return matches[0].strip()
    require(int(define("CT1105_CANDIDATE_DISK_ID").rstrip("uUlL"), 0) == DISK_ID,
            "Preinit disk ID differs from storage contract")
    for name, label in (("CT1105_METADATA_LABEL", LABELS[3]), ("CT1105_USERDATA_LABEL", LABELS[4])):
        require(define(name) == json.dumps(label), "Preinit label differs from storage contract")
    for name, expected in (("starts", [p[2] for p in PARTITIONS]), ("sectors", [p[3] for p in PARTITIONS])):
        values = re.findall(r"\b" + name + r"\[4\]\s*=\s*\{([^}]+)\}", text)
        require(len(values) == 1, f"Missing preinit partition {name}")
        require([int(v.strip(), 0) for v in values[0].split(",")] == expected,
                f"Preinit partition {name} differ from image contract")
    sizes = re.findall(r"sizes\[3\]\s*=\s*\{([^}]+)\}", text)
    require(len(sizes) == 1, "Missing preinit filesystem sizes")
    terms = re.fullmatch(r"\s*(\d+)ULL\s*<<\s*20\s*,\s*(\d+)ULL\s*<<\s*20\s*,\s*(\d+)ULL\s*<<\s*20\s*", sizes[0])
    require(terms and [int(v) << 20 for v in terms.groups()] == [p[3] * 512 for p in PARTITIONS[1:]],
            "Preinit filesystem sizes differ from image contract")
    return {"source_sha256": digest, "compiled_source_matches": True,
            "disk_id_labels_geometry_match": True}


def verify(image, manifest=None, preinit_source=PREINIT_SOURCE):
    """Return a JSON-compatible header report; raise ValueError on mismatch."""
    image = Path(image)
    if manifest is None:
        manifest = image.parent / "CANDIDATE_MANIFEST.json"
    if not isinstance(manifest, dict):
        with regular_file(manifest) as stream:
            manifest = json.load(stream)
    require(manifest.get("schema") == 1, "Unsupported candidate manifest schema")
    contract = manifest["storage_contract"]
    require(contract.get("mode") == "strict_mbr" and contract.get("disk_id") == f"{DISK_ID:08x}",
            "Not a strict V6 storage contract")
    require(contract.get("partitions") == [list(p) for p in PARTITIONS], "Manifest partition geometry differs")
    require(manifest["image"]["bytes"] == IMAGE_BYTES and manifest["image"]["path"] == image.name,
            "Manifest image identity/size differs")
    compiled = manifest["compiled_build_report"]
    preinit = verify_preinit_contract(preinit_source, compiled)
    for digest in (manifest["preinit_sha256"], manifest["system_sha256"], manifest["image"]["sha256"]):
        require(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest), "Invalid receipt SHA256")
    require(compiled["liveusb_preinit"]["sha256"] == manifest["preinit_sha256"], "Preinit receipt hash differs")
    system = manifest["system_patch"]["image"]
    require(system["sha256"] == manifest["system_sha256"], "System patch receipt hash differs")
    checks = {}
    with regular_file(image) as stream:
        before = os.fstat(stream.fileno())
        checks["mbr"] = verify_mbr(stream.read(512), before.st_size)
        for index, (_, _, start, sectors) in enumerate(PARTITIONS[1:], 2):
            stream.seek(start * 512 + 1024)
            sb = stream.read(1024)
            if index == 2:
                checks["system_erofs"] = verify_erofs(sb, sectors * 512, system["bytes"])
            else:
                slice_name = "metadata.ext4.img" if index == 3 else "userdata.ext4.img"
                require(manifest["ext4_slices"][slice_name]["bytes"] == sectors * 512,
                        "Manifest ext4 slice size differs")
                checks[slice_name] = verify_ext4(sb, sectors * 512, LABELS[index])
        after = os.fstat(stream.fileno())
        require((before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                (after.st_size, after.st_mtime_ns, after.st_ctime_ns), "Image changed during verification")
    return {"schema": 1, "status": "storage_headers_verified", "image": str(image),
            "image_bytes_read": 512 + 3 * 1024, "preinit": preinit, "checks": checks,
            "device_accessed": False, "image_modified": False,
            "scope": "Fresh distribution image only; runtime dirty-journal recovery remains allowed",
            "limitations": ["Header checks do not replace full filesystem fsck or full image SHA256",
                            "Source receipt matching does not execute the compiled preinit",
                            "Physical USB ancestry and device boot are not tested"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Regular candidate disk-image file")
    parser.add_argument("--manifest", type=Path, help="Default: adjacent CANDIDATE_MANIFEST.json")
    parser.add_argument("--preinit-source", type=Path, default=PREINIT_SOURCE)
    args = parser.parse_args()
    try:
        report = verify(args.image, args.manifest, args.preinit_source)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Storage verification failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
