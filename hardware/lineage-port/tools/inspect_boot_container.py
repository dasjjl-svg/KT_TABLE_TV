#!/usr/bin/env python3
"""Inspect the pinned private CT1105-SB stock boot backup; never extract or write it."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import struct
import zlib


PROJECT = Path(__file__).resolve().parents[3]
STOCK = PROJECT / "runtime/system-backup/captures/63f058d0ba694a329f06ebe378a6f9cd/images/mmcblk0p18.img"
STOCK_SHA256 = "11c0cf2e580905697f1d089d07385bd6b15a3b5db8ba7b01f019d35bb52e182c"
STOCK_BYTES = 41943040
MAGIC = b"Hisilicon_ADVCA_ImgHead_MagicNum"
UUID_ROLES = {
    "47d4086d4cfe98469b952950cbbd5a00": "BL31",
    "d6d0eea7fcead54b97829934f234b6e4": "BL33_uImage",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def region(data, offset, size):
    require(isinstance(offset, int) and isinstance(size, int) and offset >= 0
            and size >= 0 and offset <= len(data) and size <= len(data) - offset, "range_outside_image")
    return data[offset:offset + size]


def aligned(value, alignment):
    return (value + alignment - 1) // alignment * alignment


def parse_android(data, offset):
    header = region(data, offset, 608)
    require(header[:8] == b"ANDROID!", "android_magic")
    values = struct.unpack_from("<10I", header, 8)
    keys = ("kernel_bytes", "kernel_address", "ramdisk_bytes", "ramdisk_address",
            "second_bytes", "second_address", "tags_address", "page_bytes", "dt_bytes", "os_version_or_unused")
    result = dict(zip(keys, values))
    page = result["page_bytes"]
    require(page in (2048, 4096, 8192, 16384, 32768, 65536, 131072), "android_page_size")
    require(result["kernel_bytes"] > 0 and result["ramdisk_bytes"] > 0, "android_empty_component")
    require(result["dt_bytes"] == 0 and result["second_bytes"] == 0, "unreviewed_android_extra_component")
    cursor = offset + page
    digest = hashlib.sha1()
    for kind in ("kernel", "ramdisk", "second"):
        size = result[kind + "_bytes"]
        payload = region(data, cursor, size)
        result[kind + "_offset"] = cursor
        result[kind + "_sha256"] = sha(payload)
        digest.update(payload)
        digest.update(struct.pack("<I", size))
        padding = region(data, cursor + size, aligned(size, page) - size)
        require(not any(padding), "android_nonzero_component_padding")
        cursor += aligned(size, page)
    require(digest.digest() == header[576:596] and not any(header[596:608]), "android_legacy_id_mismatch")
    result.update(header_offset=offset, end_offset=cursor, legacy_three_component_sha1_matches=True,
                  cm14_four_component_sha1_matches=(hashlib.sha1(digest_input(data, result) + struct.pack("<I", 0)).digest() == header[576:596]),
                  cmdline_empty=not any(header[64:576]))
    return result


def digest_input(data, android):
    output = bytearray()
    for kind in ("kernel", "ramdisk", "second"):
        output += region(data, android[kind + "_offset"], android[kind + "_bytes"])
        output += struct.pack("<I", android[kind + "_bytes"])
    return bytes(output)


def parse_fip(payload):
    require(len(payload) >= 16, "fip_short")
    magic, serial, flags = struct.unpack_from("<IIQ", payload)
    require(magic == 0xaa640001 and flags == 0, "fip_header")
    entries = []
    for index in range(16):
        entry = region(payload, 16 + index * 40, 40)
        uuid, offset, size, entry_flags = struct.unpack("<16sQQQ", entry)
        if uuid == bytes(16):
            require(size == 0 and entry_flags == 0 and offset == len(payload), "fip_terminator")
            table_end = 16 + (index + 1) * 40
            break
        require(size > 0 and entry_flags == 0, "fip_entry")
        body = region(payload, offset, size)
        entries.append({"uuid": uuid.hex(), "role": UUID_ROLES.get(uuid.hex(), "unknown"),
                        "offset": offset, "bytes": size, "sha256": sha(body)})
    else:
        raise ValueError("fip_no_terminator")
    require(entries, "fip_no_entries")
    end = table_end
    for item in sorted(entries, key=lambda item: item["offset"]):
        require(item["offset"] >= end, "fip_overlapping_ranges")
        end = item["offset"] + item["bytes"]
    return {"serial": serial, "entries": entries, "table_end": table_end}


def parse_uimage(data):
    header = region(data, 0, 64)
    v = struct.unpack(">7I4B32s", header)
    require(v[0] == 0x27051956, "uimage_magic")
    require(zlib.crc32(header[:4] + bytes(4) + header[8:]) & 0xffffffff == v[1], "uimage_header_crc")
    body = region(data, 64, v[3])
    require(len(data) == 64 + v[3], "uimage_trailing_data")
    require(zlib.crc32(body) & 0xffffffff == v[6], "uimage_data_crc")
    require(v[7:11] == (5, 2, 2, 0), "uimage_unreviewed_type")
    require(struct.unpack_from("<I", region(body, 36, 12))[0] == 0x016f2818, "zimage_magic")
    start, end = struct.unpack_from("<II", body, 40)
    require(start == 0 and 48 <= end <= len(body), "zimage_extent")
    return {"payload_bytes": len(body), "payload_sha256": sha(body), "load_address": v[4],
            "entry_address": v[5], "header_crc_matches": True, "data_crc_matches": True,
            "zimage_bytes": end, "appended_bytes": len(body) - end}


def inflate_ramdisk(data, maximum=16 * 1024 * 1024):
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    result = decompressor.decompress(data, maximum + 1)
    require(len(result) <= maximum and not decompressor.unconsumed_tail, "ramdisk_inflate_limit")
    require(decompressor.eof and not decompressor.unused_data, "ramdisk_gzip_extent")
    return result


def parse_cpio(data):
    cursor = 0
    entries = []
    names = set()
    for _ in range(8192):
        header = region(data, cursor, 110)
        require(header[:6] == b"070701", "cpio_magic")
        try:
            values = [int(header[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        except ValueError:
            raise ValueError("cpio_header_hex")
        mode, uid, gid, size, namesize = values[1], values[2], values[3], values[6], values[11]
        require(1 <= namesize <= 4096 and values[12] == 0, "cpio_name_or_check")
        name_bytes = region(data, cursor + 110, namesize)
        require(name_bytes[-1] == 0 and b"\0" not in name_bytes[:-1], "cpio_name_termination")
        name = name_bytes[:-1].decode("utf-8", "strict")
        body_start = aligned(cursor + 110 + namesize, 4)
        payload = region(data, body_start, size)
        cursor = aligned(body_start + size, 4)
        region(data, body_start + size, cursor - body_start - size)
        if name == "TRAILER!!!":
            require(size == 0 and not any(data[cursor:]), "cpio_trailer")
            return {"bytes": len(data), "sha256": sha(data), "entry_count": len(entries), "entries": entries}
        path = PurePosixPath(name)
        require(name and not path.is_absolute() and ".." not in path.parts and name not in names, "cpio_unsafe_or_duplicate_path")
        require(stat.S_IFMT(mode) in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK), "cpio_unreviewed_type")
        names.add(name)
        entries.append({"path": name, "mode": mode, "uid": uid, "gid": gid, "bytes": size,
                        "sha256": sha(payload), "symlink": stat.S_ISLNK(mode)})
    raise ValueError("cpio_entry_limit")


def inspect(data):
    require(len(data) == STOCK_BYTES and sha(data) == STOCK_SHA256, "unrecognized_stock_backup")
    require(data[:32].rstrip(b"\0") == MAGIC, "vendor_magic")
    android = parse_android(data, 0x2000)
    require(android["page_bytes"] == 0x4000 and android["kernel_offset"] == 0x6000
            and android["ramdisk_offset"] == 0x802000 and android["end_offset"] == 0x8a2000, "stock_layout")
    kernel = region(data, android["kernel_offset"], android["kernel_bytes"])
    fip = parse_fip(kernel)
    require([item["role"] for item in fip["entries"]] == ["BL31", "BL33_uImage"], "stock_fip_roles")
    bl33 = fip["entries"][1]
    uimage = parse_uimage(region(kernel, bl33["offset"], bl33["bytes"]))
    dtb_offset = android["kernel_offset"] + bl33["offset"] + 64 + uimage["zimage_bytes"]
    dtb_header = struct.unpack(">10I", region(data, dtb_offset, 40))
    require(dtb_header[0] == 0xd00dfeed and dtb_header[1] == 8382 and dtb_header[5] == 17, "stock_dtb_header")
    require(dtb_header[1] <= uimage["appended_bytes"], "dtb_outside_uimage")
    compressed = region(data, android["ramdisk_offset"], android["ramdisk_bytes"])
    ramdisk = parse_cpio(inflate_ramdisk(compressed))
    return {"schema": 1, "status": "pinned_stock_layout_verified_not_repacked", "stock_sha256": STOCK_SHA256,
            "stock_bytes": len(data), "android": android, "fip": fip, "uimage": uimage,
            "dtb": {"offset": dtb_offset, "bytes": dtb_header[1], "sha256": sha(region(data, dtb_offset, dtb_header[1]))},
            "ramdisk": ramdisk,
            "vendor_authentication": {"magic_present": True, "prefix_bytes": 8192,
                "prefix_sha256": sha(data[:8192]),
                "raw_u32_fields": {hex(o): struct.unpack_from("<I", data, o)[0] for o in range(40, 80, 4)},
                "candidate_signature_region": {"offset": 0x8a2000, "bytes": 256, "nonzero_bytes": sum(bool(x) for x in data[0x8a2000:0x8a2100])},
                "following_padding_zero": not any(data[0x8a2100:]),
                "signed_region_schema_verified": False, "signature_verified": False,
                "warning": "Prefix fields and 256-byte trailer are observed; the signed interval and signer validity are not established by this inspector. Do not reuse authentication bytes to claim an altered image is signed."},
            "offline_candidate": {"kernel_blob_can_be_preserved_byte_exact": True,
                "new_ramdisk_requires_complete_cm14_rootfs": True,
                "stock_id_uses_three_components_cm14_mkbootimg_adds_dt_length": True,
                "repacker_implemented": False, "bootable_claimed": False,
                "required_before_live_use": ["complete rootfs/import/SELinux policy integration", "kernel/userspace and hardware runtime validation", "vendor authentication format and accepted packaging", "independently usable recovery path"]},
            "device_accessed": False, "source_modified": False, "image_written": False}


def read_stock(path):
    path = Path(path)
    expected = path.lstat()
    require(not stat.S_ISLNK(expected.st_mode), "source_symlink")
    require(stat.S_ISREG(expected.st_mode) and expected.st_size == STOCK_BYTES,
            "source_file_type_or_size")
    identity = lambda value: (value.st_dev, value.st_ino, value.st_mode, value.st_size,
                              value.st_mtime_ns, value.st_ctime_ns)
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        require(identity(expected) == identity(before), "source_changed_before_open")
        chunks = []
        remaining = STOCK_BYTES + 1
        while remaining:
            chunk = os.read(fd, min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        after = os.fstat(fd)
        require(identity(before) == identity(after) == identity(path.lstat()), "source_changed")
        result = b"".join(chunks)
        require(len(result) == STOCK_BYTES, "source_file_size_changed")
        return result
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, default=STOCK)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.absolute()
    allowed = (PROJECT / "runtime/lineage-analysis/boot-container").resolve()
    require(output.parent.resolve() == allowed and not output.is_symlink(), "output_must_be_private_boot_container_directory")
    result = inspect(read_stock(args.image))
    require(sha(read_stock(args.image)) == STOCK_SHA256, "source_changed_after_inspection")
    allowed.mkdir(parents=True, exist_ok=True)
    result["source_path"] = str(args.image.resolve())
    result["inspector_sha256"] = sha(Path(__file__).read_bytes())
    with output.open("x", encoding="utf-8") as handle:
        os.chmod(output, 0o600)
        json.dump(result, handle, indent=2)
        handle.write("\n")
    print(json.dumps({"status": result["status"], "output": str(output), "sha256": sha(output.read_bytes())}))


if __name__ == "__main__":
    main()
