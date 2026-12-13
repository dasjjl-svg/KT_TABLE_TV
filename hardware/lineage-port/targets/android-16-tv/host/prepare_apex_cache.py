#!/usr/bin/env python3
"""Prepare a clean, verified CAPEX decompression cache from a preserved EROFS image.

Only original_apex ZIP members are copied. No package is repacked or signed, no
verification is disabled, and no existing device userdata is read. The final
filesystem owner and SELinux metadata must be applied by the image packager.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[5]
SOURCE = Path("${LINEAGE_SOURCE_ROOT}/android")
SYSTEM = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/system.raw.img"
SYSTEM_SHA = "0e9daa94d58ce7eca50c67a502902e1e018a7e2eae05d3e5fbdba49cd3b73486"
CACHE_DIR = "data/apex/decompressed"
FILE_CONTEXT = "u:object_r:staging_data_file:s0"
MAX_MEMBER = 512 * 1024 * 1024


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for data in iter(lambda: f.read(4 << 20), b""):
            h.update(data)
    return h.hexdigest()


def regular(path):
    require(stat.S_ISREG(path.lstat().st_mode), f"Not a regular file: {path}")


def varint(raw, pos):
    value = 0
    for shift in range(0, 70, 7):
        require(pos < len(raw), "Truncated protobuf varint")
        byte = raw[pos]
        pos += 1
        require(shift != 63 or byte < 2, "Protobuf varint overflow")
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("Protobuf varint overflow")


def fields(raw):
    """Read protobuf wire fields without substituting JSON versionName for version."""
    pos, result = 0, {}
    while pos < len(raw):
        tag, pos = varint(raw, pos)
        number, wire = tag >> 3, tag & 7
        require(number > 0, "Invalid protobuf field number")
        if wire == 0:
            value, pos = varint(raw, pos)
        elif wire in (1, 2, 5):
            if wire == 2:
                size, pos = varint(raw, pos)
            else:
                size = 8 if wire == 1 else 4
            require(pos + size <= len(raw), "Truncated protobuf field")
            value, pos = raw[pos:pos + size], pos + size
        else:
            raise ValueError(f"Unsupported protobuf wire type: {wire}")
        result.setdefault(number, []).append((wire, value))
    return result


def one(decoded, number, wire, required=True):
    values = decoded.get(number, [])
    if not values and not required:
        return None
    require(len(values) == 1 and values[0][0] == wire,
            f"Missing, duplicate or mistyped protobuf field {number}")
    return values[0][1]


def manifest(raw, compressed=False):
    decoded = fields(raw)
    name = one(decoded, 1, 2).decode("utf-8")
    version = one(decoded, 2, 0)
    require(re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", name), "Unsafe APEX name")
    require(0 < version < (1 << 63), "Invalid APEX int64 version")
    result = {"name": name, "version": version}
    if compressed:
        metadata = fields(one(decoded, 12, 2))
        digest = one(metadata, 1, 2).decode("ascii")
        require(re.fullmatch(r"(?:[0-9a-f]{64}|[0-9a-f]{128})", digest),
                "Invalid CAPEX originalApexDigest")
        result["root_digest"] = digest
    return result


def member(archive, name, limit=MAX_MEMBER):
    entries = [x for x in archive.infolist() if x.filename == name]
    require(len(entries) == 1, f"Missing or duplicate ZIP member: {name}")
    entry = entries[0]
    mode = entry.external_attr >> 16
    require(not entry.is_dir() and not stat.S_ISLNK(mode), f"Linked/directory ZIP member: {name}")
    require(0 < entry.file_size <= limit and not entry.flag_bits & 1,
            f"Oversized, empty or encrypted ZIP member: {name}")
    return entry


def copy_member(archive, name, destination):
    entry = member(archive, name)
    h, size = hashlib.sha256(), 0
    with archive.open(entry) as source, destination.open("xb") as output:
        for data in iter(lambda: source.read(1 << 20), b""):
            size += len(data)
            require(size <= entry.file_size, "ZIP member exceeds declared size")
            output.write(data)
            h.update(data)
    require(size == entry.file_size, "Truncated ZIP member")
    destination.chmod(0o644)
    return {"bytes": size, "sha256": h.hexdigest()}


def small_member(archive, name):
    return archive.read(member(archive, name, 1 << 20))


def load_avbtool(path):
    # Do not leave __pycache__ in the read-only source checkout.
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location("cache_avbtool", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.dont_write_bytecode = previous


def verify_payload(avb, payload, public_key, expected_digest):
    image = avb.ImageHandler(str(payload), read_only=True)
    try:
        return verify_open_payload(avb, image, public_key, expected_digest)
    finally:
        image._image.close()


def verify_open_payload(avb, image, public_key, expected_digest):
    footer, header, descriptors, _ = avb.Avb()._parse_image(image)
    require(footer is not None and header.algorithm_type != 0, "Unsigned APEX payload")
    require(header.flags == 0, "APEX vbmeta verification flags must be zero")
    image.seek(footer.vbmeta_offset)
    blob = image.read(header.SIZE + header.authentication_data_block_size + header.auxiliary_data_block_size)
    key_offset = header.SIZE + header.authentication_data_block_size + header.public_key_offset
    require(blob[key_offset:key_offset + header.public_key_size] == public_key,
            "Payload AVB key differs from APEX bundled public key")
    require(avb.verify_vbmeta_signature(header, blob), "APEX AVB signature mismatch")
    trees = [d for d in descriptors if isinstance(d, avb.AvbHashtreeDescriptor)]
    require(len(trees) == 1, "APEX must contain exactly one AVB hashtree descriptor")
    require(trees[0].root_digest.hex() == expected_digest, "CAPEX originalApexDigest mismatch")
    # Use avbtool's exact hash-tree generator on this payload file. Its CLI
    # descriptor verifier instead reopens <partition_name>.img, which need not
    # be the ZIP member's filename. Do not modify the signed descriptor.
    tree = trees[0]
    require(0 < tree.image_size <= image.image_size <= MAX_MEMBER, "Invalid APEX payload size")
    digest_size = tree._hashtree_digest_size()
    padding = avb.round_to_pow2(digest_size) - digest_size
    offsets, size = avb.calc_hash_level_offsets(tree.image_size, tree.data_block_size, digest_size + padding)
    digest, generated = avb.generate_hash_tree(image, tree.image_size, tree.data_block_size,
                                                tree.hash_algorithm, tree.salt, padding, offsets, size)
    require(digest == tree.root_digest, "APEX payload hash differs from signed root digest")
    image.seek(tree.tree_offset)
    require(image.read(tree.tree_size) == generated, "APEX on-disk hashtree mismatch")
    return "Successfully verified AVB RSA signature, bundled public key, CAPEX root digest, payload bytes and on-disk hashtree.\n"


def prepare_capex(capex, output, work, avb):
    regular(capex)
    with zipfile.ZipFile(capex) as outer:
        info = manifest(small_member(outer, "apex_manifest.pb"), compressed=True)
        key = small_member(outer, "apex_pubkey")
        name = f"{info['name']}@{info['version']}.decompressed.apex"
        destination = output / name
        extracted = copy_member(outer, "original_apex", destination)
    try:
        with zipfile.ZipFile(destination) as inner:
            nested = manifest(small_member(inner, "apex_manifest.pb"))
            require(nested == {k: info[k] for k in ("name", "version")}, "CAPEX/APEX manifest mismatch")
            require(key == small_member(inner, "apex_pubkey"), "CAPEX/APEX public key mismatch")
            payload = work / (name + ".payload.img")
            copy_member(inner, "apex_payload.img", payload)
        try:
            verification = verify_payload(avb, payload, key, info["root_digest"])
        finally:
            payload.unlink(missing_ok=True)
        require(sha(destination) == extracted["sha256"], "Extracted APEX changed during verification")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return name, {**extracted, "uid": 0, "gid": 0, "mode": "0644", "selinux": FILE_CONTEXT,
                  "source_capex": "/system/apex/" + capex.name, "source_capex_sha256": sha(capex),
                  "name": info["name"], "version": info["version"], "root_digest": info["root_digest"],
                  "public_key_sha256": hashlib.sha256(key).hexdigest(),
                  "avb_signature_and_hashtree_verified": True, "verification_log": verification}


def prepare(system, expected_sha, out, fsck, avbtool, source):
    regular(system)
    require(sha(system) == expected_sha, "Source image SHA256 mismatch")
    require(not out.exists() and not out.is_symlink(), "Output must be a new directory")
    require(not str(out.resolve()).startswith("/dev/"), "Output cannot be a device")
    out.mkdir(parents=True)
    cache = out / CACHE_DIR
    cache.mkdir(parents=True)
    avb = load_avbtool(avbtool)
    records = {}
    with tempfile.TemporaryDirectory(prefix="extract-", dir=out) as temporary:
        work = Path(temporary)
        extracted = work / "system-root"
        # Case-sensitive Android terminfo names collide on the Mac's volume.
        # --overwrite only operates inside this newly created temporary tree;
        # fsck.erofs opens regular files with O_NOFOLLOW. Cache names themselves
        # must be unique even on a case-insensitive filesystem.
        result = subprocess.run([str(fsck), "--no-preserve", "--overwrite", f"--extract={extracted}", str(system)],
                                capture_output=True, text=True)
        (out / "erofs-extraction.log").write_text(result.stdout + result.stderr)
        require(result.returncode == 0, f"EROFS extraction failed: {result.stderr[-2000:]}")
        apexdir = extracted / "system/apex"
        require(apexdir.is_dir() and apexdir.resolve() == apexdir, "Invalid extracted APEX directory")
        capexes = sorted(apexdir.glob("*.capex"))
        require(len(capexes) == 25, f"Expected 25 CAPEX packages, found {len(capexes)}")
        require(len({p.name.casefold() for p in capexes}) == 25, "Case-colliding CAPEX paths")
        for capex in capexes:
            name, record = prepare_capex(capex, cache, work, avb)
            records[f"{CACHE_DIR}/{name}"] = record
            print(f"Verified {name}: {record['bytes']} bytes", flush=True)
    require(sha(system) == expected_sha, "Source image changed during extraction")
    source_paths = ["system/apex/apexd/apexd.cpp", "system/apex/apexd/apex_file.cpp",
                    "system/apex/apexd/apex_manifest.cpp", "system/apex/proto/apex_manifest.proto",
                    "system/sepolicy/private/file_contexts", "system/core/rootdir/init.rc"]
    receipt = {"schema": 1, "status": "verified_cache_prepared",
               "source_image": str(system), "source_image_sha256": expected_sha,
               "source_helper": {"path": str(Path(__file__).resolve()), "sha256": sha(Path(__file__))},
               "source_contracts": {p: sha(source / p) for p in source_paths},
               "tools": {str(fsck): sha(fsck), str(avbtool): sha(avbtool)},
               "file_count": len(records), "total_bytes": sum(r["bytes"] for r in records.values()),
               "files": records,
               "directories": {"data/apex": {"uid": 0, "gid": 1000, "mode": "0755", "selinux": "u:object_r:apex_data_file:s0"},
                               CACHE_DIR: {"uid": 0, "gid": 1000, "mode": "0755", "selinux": "u:object_r:apex_data_file:s0"}},
               "device_verified": False,
               "packaging_requirement": "Apply declared owner/mode/security.selinux to the new userdata image and verify readback; host staging metadata is not Android metadata."}
    (out / "manifest.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", type=Path, default=SYSTEM)
    parser.add_argument("--expected-system-sha256", default=SYSTEM_SHA)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, default=SOURCE)
    parser.add_argument("--fsck-erofs", type=Path, default=ROOT / "hardware/tooling/erofs-utils-1.8.3-macos/fsck.erofs")
    parser.add_argument("--avbtool", type=Path)
    args = parser.parse_args()
    require(re.fullmatch(r"[0-9a-f]{64}", args.expected_system_sha256), "Expected image SHA256 is required")
    result = prepare(args.system.resolve(), args.expected_system_sha256, args.out_dir.absolute(),
                     args.fsck_erofs.resolve(), (args.avbtool or args.source_root / "external/avb/avbtool.py").resolve(),
                     args.source_root.resolve())
    print(json.dumps({"manifest": str(args.out_dir / "manifest.json"), "files": result["file_count"],
                      "bytes": result["total_bytes"]}, indent=2))


if __name__ == "__main__":
    main()
