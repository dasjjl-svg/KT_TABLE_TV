#!/usr/bin/env python3
"""Build a separate, offline USB candidate from the preserved hardware boot image."""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[5]
BRINGUP = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup"
BUNDLE = BRINGUP / "live-usb-bundle"
BOOT_SHA = "422c2de84de03ea0bdb5e6f1e228bd3709597880fb2ebb6665de3a1fb051aa8e"
SYSTEM_SHA = "0e9daa94d58ce7eca50c67a502902e1e018a7e2eae05d3e5fbdba49cd3b73486"
DISPLAY_SHAS = {"m.so": "bac4d1c6b4207a90e999f6c9deb097f3cc1ee7d7c3775128ffc40ceb5c71a175",
                "hwc3": "cd2b5762798b8959ed211523f7086baff789d95f25f15e5bc663c47cc0e65618"}
BOOTCONFIG_MAGIC = b"#BOOTCONFIG\n"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(4 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def align(n, boundary=4):
    return (n + boundary - 1) // boundary * boundary


def read_cpio(raw):
    entries, pos, names = [], 0, set()
    while True:
        require(raw[pos:pos + 6] == b"070701", "Invalid newc header")
        fields = [int(raw[pos + 6 + i * 8:pos + 14 + i * 8], 16) for i in range(13)]
        require(fields[11] > 0, "Empty cpio name")
        name_end = pos + 110 + fields[11]
        require(name_end <= len(raw) and raw[name_end - 1] == 0, "Truncated cpio name")
        name = raw[pos + 110:name_end - 1].decode("utf-8")
        require(name not in names, "Duplicate cpio entry")
        require("\0" not in name and all(p not in ("", ".", "..") for p in name.split("/")),
                "Unsafe cpio path")
        names.add(name)
        pos = align(name_end)
        body = raw[pos:pos + fields[6]]
        require(len(body) == fields[6], "Truncated cpio data")
        pos = align(pos + fields[6])
        entries.append((name, fields, body))
        if name == "TRAILER!!!":
            require(fields[6] == 0, "Nonempty cpio trailer")
            require(not any(raw[pos:]), "Unexpected trailing cpio data")
            return entries


def write_cpio(entries):
    result = bytearray()
    for name, fields, body in entries:
        fields = list(fields)
        encoded = name.encode() + b"\0"
        fields[6], fields[11] = len(body), len(encoded)
        result.extend(b"070701" + "".join(f"{x:08x}" for x in fields).encode())
        result.extend(encoded)
        result.extend(b"\0" * (align(len(result)) - len(result)))
        result.extend(body)
        result.extend(b"\0" * (align(len(result)) - len(result)))
    return bytes(result)


ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_ZSTD_LIB = None


def _zstd_lib():
    global _ZSTD_LIB
    if _ZSTD_LIB is not None:
        return _ZSTD_LIB
    lib_path = "/opt/homebrew/lib/libzstd.dylib" if os.path.exists("/opt/homebrew/lib/libzstd.dylib") else (
        ctypes.util.find_library("zstd") or "libzstd.so.1"
    )
    lib = ctypes.CDLL(lib_path)
    lib.ZSTD_compressBound.argtypes = [ctypes.c_size_t]
    lib.ZSTD_compressBound.restype = ctypes.c_size_t
    lib.ZSTD_compress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    lib.ZSTD_compress.restype = ctypes.c_size_t
    lib.ZSTD_findFrameCompressedSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    lib.ZSTD_findFrameCompressedSize.restype = ctypes.c_size_t
    lib.ZSTD_getFrameContentSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    lib.ZSTD_getFrameContentSize.restype = ctypes.c_ulonglong
    lib.ZSTD_decompress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
    lib.ZSTD_decompress.restype = ctypes.c_size_t
    lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
    lib.ZSTD_isError.restype = ctypes.c_uint
    _ZSTD_LIB = lib
    return lib


def zstd_compress(data: bytes, level: int = 19) -> bytes:
    lib = _zstd_lib()
    bound = lib.ZSTD_compressBound(len(data))
    dst = ctypes.create_string_buffer(bound)
    csz = lib.ZSTD_compress(dst, bound, data, len(data), level)
    require(not lib.ZSTD_isError(csz), "ZSTD compression failed")
    return dst.raw[:csz]


def zstd_decompress_stream(stream: bytes) -> bytes:
    lib = _zstd_lib()
    fsz = lib.ZSTD_findFrameCompressedSize(stream, len(stream))
    require(not lib.ZSTD_isError(fsz) and fsz <= len(stream), "Truncated or invalid zstd initramfs frame")
    require(not any(stream[fsz:]), "Unexpected extra initramfs member")
    dsz = lib.ZSTD_getFrameContentSize(stream, fsz)
    require(0 < dsz < (256 << 20), "Invalid zstd initramfs content size")
    out = ctypes.create_string_buffer(dsz)
    res = lib.ZSTD_decompress(out, dsz, stream, fsz)
    require(not lib.ZSTD_isError(res) and res == dsz, "ZSTD initramfs decompression failed")
    return out.raw


def split_ramdisk(rd):
    require(rd.endswith(BOOTCONFIG_MAGIC), "Missing bootconfig trailer")
    n, checksum = struct.unpack_from("<II", rd, len(rd) - 20)
    require(0 < n <= len(rd) - 20, "Invalid bootconfig length")
    config = rd[-20 - n:-20]
    require(sum(config) & 0xFFFFFFFF == checksum, "Bootconfig checksum mismatch")
    stream = rd[:-20 - n]
    if stream[:4] == ZSTD_MAGIC:
        archive = zstd_decompress_stream(stream)
    else:
        dec = zlib.decompressobj(31)
        archive = dec.decompress(stream) + dec.flush()
        require(dec.eof and not any(dec.unused_data), "Unexpected extra initramfs member")
    return read_cpio(archive), config


def repack_boot(original, preinit):
    require(original[:8] == b"ANDROID!", "Invalid boot image")
    ksz, _, rsz, _, ssz, _, _, page, dsz, _ = struct.unpack_from("<10I", original, 8)
    require(page == 16384 and ssz == 0 and dsz == 0, "Unsupported boot layout")
    offset = page + align(ksz, page)
    require(offset + rsz <= len(original), "Truncated boot image")
    require(not any(original[offset + rsz:]), "Unexpected boot signature/trailing data")
    entries, config = split_ramdisk(original[offset:offset + rsz])
    entries_by_name = {name: (fields, body) for name, fields, body in entries}
    require("init" in entries_by_name and "init.real" in entries_by_name, "Missing init chain")
    for name in ("init", "init.real", "system/etc/fstab.bigfish_liveusb"):
        require(name in entries_by_name and stat.S_ISREG(entries_by_name[name][0][1]),
                f"Required cpio entry is not a regular file: {name}")
    verify_preinit(preinit)
    fstab = entries_by_name["system/etc/fstab.bigfish_liveusb"][1]
    devices = [line.split()[0] for line in fstab.splitlines() if line.strip() and not line.lstrip().startswith(b"#")]
    require(devices == [b"/dev/block/loop12", b"/dev/block/loop13", b"/dev/block/loop14"],
            "Unexpected live USB fstab")
    new_entries = [(n, f, preinit if n == "init" else b) for n, f, b in entries]
    compressed = gzip.compress(write_cpio(new_entries), compresslevel=9, mtime=0)
    compressed += b"\0" * (align(len(compressed)) - len(compressed))
    new_rd = compressed + config + struct.pack("<II", len(config), sum(config) & 0xFFFFFFFF) + BOOTCONFIG_MAGIC
    out = bytearray(original[:offset])
    struct.pack_into("<I", out, 16, len(new_rd))
    digest = hashlib.sha1()
    for data in (original[page:page + ksz], new_rd, b""):
        digest.update(data)
        digest.update(struct.pack("<I", len(data)))
    out[576:608] = digest.digest() + b"\0" * 12
    out.extend(new_rd)
    out.extend(b"\0" * (align(len(out), page) - len(out)))
    require(len(out) <= 32 * 1024 * 1024, "Boot payload exceeds USB limit")
    require(out[page:offset] == original[page:offset], "Kernel/FIP unexpectedly changed")
    verified, _ = split_ramdisk(new_rd)
    require(next(body for name, _, body in verified if name == "init") == preinit, "Init readback mismatch")
    return bytes(out)


def verify_preinit(raw):
    require(len(raw) >= 64 and raw[:7] == b"\x7fELF\x02\x01\x01", "Preinit must be ELF64 little-endian")
    etype, machine, version, entry, phoff = struct.unpack_from("<HHIQQ", raw, 16)
    ehsize, phsize, phnum = struct.unpack_from("<HHH", raw, 52)
    require(etype == 2 and machine == 183 and version == 1 and ehsize == 64 and phsize == 56 and phnum > 0,
            "Preinit must be a static AArch64 executable")
    require(phoff >= 64 and phoff + phnum * phsize <= len(raw), "Truncated preinit program headers")
    executable_entry = False
    for i in range(phnum):
        kind, flags, offset, vaddr, _, filesz, memsz, _ = struct.unpack_from("<IIQQQQQQ", raw, phoff + i * phsize)
        require(kind not in (2, 3), "Preinit has a dynamic linker dependency")
        require(offset + filesz <= len(raw), "Truncated preinit segment")
        if kind == 1:
            require(filesz <= memsz, "Invalid preinit segment size")
            executable_entry |= bool(flags & 1 and vaddr <= entry < vaddr + filesz)
    require(executable_entry, "Preinit entry is not executable")


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tool(name):
    homebrew = Path("/opt/homebrew/opt/e2fsprogs/sbin") / name
    found = str(homebrew) if homebrew.is_file() else shutil.which(name)
    require(found, f"Missing {name}")
    return found


def run(argv, cwd=None):
    p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    require(p.returncode == 0, f"Command failed: {argv[0]}\n{p.stdout}\n{p.stderr}")
    return p.stdout + p.stderr


def make_ext4(path, mib, label, populate=None):
    with path.open("xb") as f:
        f.truncate(mib * 1024 * 1024)
    argv = [tool("mke2fs"), "-q", "-t", "ext4", "-L", label, "-m", "1",
            "-O", "^metadata_csum_seed", "-E", "root_owner=0:0,lazy_itable_init=0,lazy_journal_init=0"]
    if populate:
        argv += ["-d", str(populate)]
    run(argv + [str(path)])
    return run([tool("e2fsck"), "-fn", str(path)])


def verify_ext4_payload(path, patches, temp):
    commands = []
    for name in patches:
        commands.append(f"dump /local/tmp/{name} {name}.readback")
    script = temp / "debugfs-readback.txt"
    script.write_text("\n".join(commands) + "\n")
    run([tool("debugfs"), "-f", str(script), str(path)], cwd=temp)
    for name, source in patches.items():
        require(sha(temp / f"{name}.readback") == sha(source), f"ext4 patch readback mismatch: {name}")


def validate_system_variant(original, image, receipt_path):
    require(bool(image) == bool(receipt_path), "System image and receipt must be supplied together")
    if image is None:
        return original, None
    receipt = json.loads(receipt_path.read_text())
    require(receipt["schema"] in (1, 2) and receipt["original_sha256"] == SYSTEM_SHA, "Unrecognized system parent")
    require(image.is_file() and not image.is_symlink(), "System candidate must be a regular file")
    require(image.stat().st_size == original.stat().st_size == receipt["image"]["bytes"], "System size changed")
    require(sha(image) == receipt["image"]["sha256"], "System receipt hash mismatch")
    patches = [receipt["patch"]] if receipt["schema"] == 1 else receipt["patches"]
    expected = [(693256272, 1185)]
    if receipt["schema"] == 2:
        expected += [(693227600, 1041)]
    patches = sorted(patches, key=lambda p: p["offset"])
    require([(p["offset"], p["bytes"]) for p in patches] == sorted(expected), "Unexpected system patch range")
    for patch in patches:
        require(patch["offset"] + patch["bytes"] <= original.stat().st_size, "System patch lies outside the image")
    if receipt["schema"] == 2:
        with original.open("rb") as a, image.open("rb") as b:
            a.seek(693227600)
            b.seek(693227600)
            old_rows = [row.split() for row in a.read(1041).splitlines()
                        if row.strip() and not row.lstrip().startswith(b"#")]
            new_rows = [row.split() for row in b.read(1041).splitlines()
                        if row.strip() and not row.lstrip().startswith(b"#")]
        require(len(old_rows) == len(new_rows) == 3 and
                [r[0] for r in new_rows] == [b"/dev/block/loop12", b"/dev/block/loop13", b"/dev/block/loop14"] and
                [r[1:] for r in old_rows] == [r[1:] for r in new_rows], "System fstab must preserve options and select loop12..14")
    with original.open("rb") as a, image.open("rb") as b:
        for patch in patches:
            a.seek(patch["offset"])
            b.seek(patch["offset"])
            require(hashlib.sha256(a.read(patch["bytes"])).hexdigest() == patch["old_sha256"], "Wrong original extent")
            require(hashlib.sha256(b.read(patch["bytes"])).hexdigest() == patch["new_sha256"], "Wrong patched extent")
        a.seek(0)
        b.seek(0)
        position = 0
        while True:
            old, new = a.read(4 << 20), b.read(4 << 20)
            require(len(old) == len(new), "System image length changed")
            if not old:
                break
            cursor = 0
            for patch in patches:
                left = max(0, min(len(old), patch["offset"] - position))
                right = max(0, min(len(old), patch["offset"] + patch["bytes"] - position))
                if left < right:
                    require(old[cursor:left] == new[cursor:left], "System changed outside authorized extents")
                    cursor = right
            require(old[cursor:] == new[cursor:], "System changed outside authorized extents")
            position += len(old)
    return image, receipt


def prepare_apex_tree(cache, data_root):
    if cache is None:
        return None, {}
    manifest = json.loads((cache / "manifest.json").read_text())
    require(manifest["schema"] == 1 and manifest["source_image_sha256"] == SYSTEM_SHA, "APEX cache parent mismatch")
    require(bool(manifest["files"]), "Empty APEX cache")
    inventory = list((cache / "data").rglob("*"))
    require(not (cache / "data").is_symlink() and not any(p.is_symlink() for p in inventory), "Symlink in cache tree")
    require({p.relative_to(cache).as_posix() for p in inventory if p.is_file()} == set(manifest["files"]),
            "APEX cache contains missing or unlisted files")
    payloads = {}
    for relative, info in manifest["files"].items():
        require(re.fullmatch(r"data/apex/decompressed/[A-Za-z0-9_.@+-]+\.decompressed\.apex", relative), "Unsafe cache filename")
        src = cache / relative
        require(src.is_file() and not src.is_symlink(), "Missing cache artifact")
        require(src.resolve().is_relative_to(cache.resolve()), "Cache artifact escapes directory")
        require(src.stat().st_size == info["bytes"] and sha(src) == info["sha256"], "APEX cache bytes changed")
        destination = data_root / relative[len("data/"):]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, destination)
        destination.chmod(0o644)
        payloads["/" + relative[len("data/"):]] = src
    require(sum(p.stat().st_size for p in payloads.values()) < 1400 * 1024 * 1024, "APEX cache leaves insufficient data space")
    for d in (data_root / "apex", data_root / "apex/decompressed"):
        d.chmod(0o755)
    return manifest, payloads


def normalize_tree_owners(image, data_root, temp):
    paths = sorted(data_root.rglob("*"))
    require(not any(p.is_symlink() for p in paths), "Cannot normalize a symlink in userdata tree")
    names = ["/" + p.relative_to(data_root).as_posix() for p in paths]
    require(all(re.fullmatch(r"/[A-Za-z0-9_./@+-]+", name) for name in names), "Unsafe userdata path")
    script = temp / "userdata-owners.txt"
    script.write_text("".join(f"set_inode_field {name} uid 0\nset_inode_field {name} gid 0\n" for name in names))
    run([tool("debugfs"), "-w", "-f", str(script), str(image)], cwd=temp)
    for name in names:
        info = run([tool("debugfs"), "-R", f"stat {name}", str(image)])
        require(re.search(r"User:\s+0\s+Group:\s+0(?:\s|$)", info), f"Userdata owner normalization failed: {name}")
    return {"paths": len(names), "root_owners_verified_before_apex_specific_metadata": True}


def label_apex_tree(image, files, temp):
    if not files:
        return None
    contexts = {"/apex": (0, 1000, 0o40755, "apex_data_file"),
                "/apex/decompressed": (0, 1000, 0o40755, "apex_data_file")}
    contexts.update({name: (0, 0, 0o100644, "staging_data_file") for name in files})
    for ctx in ("apex_data_file", "staging_data_file"):
        (temp / f"{ctx}.label").write_bytes(f"u:object_r:{ctx}:s0".encode() + b"\0")
    commands = []
    for name, (uid, gid, mode, ctx) in contexts.items():
        commands += [f"set_inode_field {name} uid {uid}", f"set_inode_field {name} gid {gid}",
                     f"set_inode_field {name} mode 0{mode:o}", f"ea_set -f {ctx}.label {name} security.selinux"]
    script = temp / "apex-metadata.txt"
    script.write_text("\n".join(commands) + "\n")
    run([tool("debugfs"), "-w", "-f", str(script), str(image)], cwd=temp)
    for index, (name, (uid, gid, mode, ctx)) in enumerate(contexts.items()):
        info = run([tool("debugfs"), "-R", f"stat {name}", str(image)])
        require(re.search(rf"User:\s+{uid}\s+Group:\s+{gid}(?:\s|$)", info), f"APEX ownership mismatch: {name}")
        require(re.search(rf"Mode:\s+0{mode & 0o7777:o}(?:\s|$)", info), f"APEX mode mismatch: {name}")
        label = temp / f"readback-label-{index}"
        run([tool("debugfs"), "-R", f"ea_get -f {label.name} {name} security.selinux", str(image)], cwd=temp)
        require(label.read_bytes() == (temp / f"{ctx}.label").read_bytes(), f"APEX SELinux label mismatch: {name}")
        if name in files:
            extracted = temp / f"readback-apex-{index}"
            run([tool("debugfs"), "-R", f"dump {name} {extracted.name}", str(image)], cwd=temp)
            require(sha(extracted) == sha(files[name]), f"APEX readback differs: {name}")
            extracted.unlink()
    return {"files": len(files), "ownership_modes_contexts_verified": True,
            "signed_apex_bytes_readback_verified": True,
            "fsck": run([tool("e2fsck"), "-fn", str(image)])}


def build(out, compiled, system_image=None, system_receipt=None, apex_cache=None):
    require(not out.exists() and not out.is_symlink(), "Output already exists; use a fresh candidate directory")
    require(not str(out.resolve()).startswith("/dev/"), "Output must be a regular directory")
    boot_path = BUNDLE / "p1-fat32-root/recovery.img"
    system = BRINGUP / "system.raw.img"
    require(sha(boot_path) == BOOT_SHA and sha(system) == SYSTEM_SHA, "Preserved inputs changed")
    system, system_changes = validate_system_variant(system, system_image, system_receipt)
    patches = {n: BUNDLE / "display-patches" / n for n in ("m.so", "hwc3")}
    patches["drm_prime_crtc"] = compiled / "drm_prime_crtc"
    for p in [compiled / "liveusb_preinit", *patches.values()]:
        require(p.is_file() and not p.is_symlink(), f"Missing/linked input: {p}")
    for name, expected in DISPLAY_SHAS.items():
        require(sha(patches[name]) == expected, f"Preserved display patch changed: {name}")
    receipt = json.loads((compiled / "build-report.json").read_text())
    via_init = receipt.get("display_mode") == "android_init"
    require(via_init == bool(system_changes), "Init display setup requires matching preinit and system variants")
    if "bind_ro" in receipt and (compiled / "bind_ro").is_file():
        patches["bind_ro"] = compiled / "bind_ro"
        verify_preinit(patches["bind_ro"].read_bytes())
        require(sha(patches["bind_ro"]) == receipt["bind_ro"]["sha256"], "Bind helper changed")
    if via_init:
        require(receipt.get("media_mode") == "candidate_mbr_only", "Init preinit must use verified MBR partitions")
        require(system_changes["schema"] == 2 and system_changes.get("storage_mode") == "verified_mbr_loop12_13_14", "Strict init mode requires loop-backed system fstab")
        require("bind_ro" in patches, "Init display mode requires bind_ro")
        patches["display_prepare.sh"] = compiled / "display_prepare.sh"
        require(sha(patches["display_prepare.sh"]) == receipt["display_prepare"]["sha256"], "Display preparation changed")
    for name in ("liveusb_preinit", "drm_prime_crtc"):
        require(sha(compiled / name) == receipt[name]["sha256"], f"Compiled artifact differs from receipt: {name}")
    for name, expected in receipt["source_inputs"].items():
        require(sha(ROOT / name) == expected, f"Source changed since compilation: {name}")
    legacy = load_module(BRINGUP / "usb-selfboot/build_flashable_usb_img.py", "usb_image_tools")
    out.mkdir(parents=True)
    p1 = out / "p1-fat32-root"
    p1.mkdir()
    new_boot = repack_boot(boot_path.read_bytes(), (compiled / "liveusb_preinit").read_bytes())
    (p1 / "recovery.img").write_bytes(new_boot)
    for n in ("fastboot.bin", "boot.bin", "bootargs.bin"):
        shutil.copyfile(BUNDLE / "p1-fat32-root" / n, p1 / n)
    for n in ("uart_usb_coldboot.py", "mac-coldboot.command", "START_UART_COLDBOOT.bat"):
        shutil.copyfile(BUNDLE / n, out / n)
    (out / "mac-coldboot.command").chmod(0o755)
    (p1 / "SHA256SUMS").write_text("".join(f"{sha(p)}  {p.name}\n" for p in sorted(p1.iterdir())))
    logs = {}
    with tempfile.TemporaryDirectory(prefix="usb-candidate-", dir=out) as tmp:
        temp = Path(tmp).resolve()
        data_root = temp / "data"
        patch_dir = data_root / "local/tmp"
        patch_dir.mkdir(parents=True)
        for name, source in patches.items():
            shutil.copyfile(source, patch_dir / name)
            (patch_dir / name).chmod(0o644 if name == "m.so" else 0o755)
        apex_manifest, apex_files = prepare_apex_tree(apex_cache, data_root)
        collector = Path(__file__).with_name("collect_rom_acceptance.sh")
        shutil.copyfile(collector, patch_dir / collector.name)
        (patch_dir / collector.name).chmod(0o755)
        metadata, userdata = out / "metadata.ext4.img", out / "userdata.ext4.img"
        logs["metadata_fsck"] = make_ext4(metadata, 64, "CT1105_META_V6" if via_init else "metadata")
        logs["userdata_fsck"] = make_ext4(userdata, 2048, "CT1105_DATA_V6" if via_init else "userdata", data_root)
        logs["userdata_owner_normalization"] = normalize_tree_owners(userdata, data_root, temp)
        logs["apex_cache_metadata"] = label_apex_tree(userdata, apex_files, temp)
        logs["userdata_final_fsck"] = run([tool("e2fsck"), "-fn", str(userdata)])
        verify_ext4_payload(userdata, {**patches, collector.name: collector}, temp)
    files = [(p.name, p.read_bytes()) for p in sorted(p1.iterdir())]
    fat = legacy.build_fat32_partition(262144, 2048, "CT1105BOOT", files)
    partitions = [(True, 12, 2048, 262144), (False, 131, 264192, 1638400),
                  (False, 131, 1902592, 131072), (False, 131, 2033664, 4194304)]
    image = out / "ct1105-lineage-23.2-candidate.img"
    with image.open("xb") as f:
        f.truncate((2033664 + 4194304) * 512)
        f.write(legacy.build_dos_mbr(0xC1105A16 if via_init else 0xC1105232, partitions))
        f.seek(2048 * 512)
        f.write(fat)
        for start, source in [(264192, system), (1902592, metadata), (2033664, userdata)]:
            f.seek(start * 512)
            with source.open("rb") as src:
                shutil.copyfileobj(src, f, 4 << 20)
    logs["fat_readback"] = legacy.verify_fat32_in_disk_image(image, 2048, 262144,
                                                           {n: hashlib.sha256(b).hexdigest() for n, b in files})
    with image.open("rb") as f:
        for start, source in [(264192, system), (1902592, metadata), (2033664, userdata)]:
            f.seek(start * 512)
            remain, h = source.stat().st_size, hashlib.sha256()
            while remain:
                block = f.read(min(remain, 4 << 20))
                require(block, "Truncated disk partition")
                h.update(block)
                remain -= len(block)
            require(h.hexdigest() == sha(source), f"Disk slice differs from {source.name}")
    ksz = struct.unpack_from("<I", new_boot, 8)[0]
    page = struct.unpack_from("<I", new_boot, 36)[0]
    fip = new_boot[page:page + ksz]
    _, offset, size, _ = struct.unpack_from("<16sQQQ", fip, 56)
    bl33 = fip[offset:offset + size]
    uimage_size = struct.unpack_from(">I", bl33, 12)[0]
    dtb_offset = page + offset + 64 + uimage_size
    require(new_boot[dtb_offset:dtb_offset + 4] == b"\xd0\x0d\xfe\xed", "Missing FIP-appended DTB")
    rsz, raddr = struct.unpack_from("<II", new_boot, 16)
    launch = {"schema": 1,
              "fastboot": {"path": "p1-fat32-root/fastboot.bin", "bytes": (p1 / "fastboot.bin").stat().st_size,
                           "sha256": sha(p1 / "fastboot.bin")},
              "boot_image": {"path": "p1-fat32-root/recovery.img", "usb_name": "recovery.img",
                             "bytes": len(new_boot), "sha256": sha(p1 / "recovery.img"),
                             "usb_crc32": f"{zlib.crc32(new_boot) & 0xffffffff:08x}",
                             "dtb_offset": dtb_offset, "initrd_start": raddr, "initrd_end": raddr + rsz}}
    (out / "LAUNCH_MANIFEST.json").write_text(json.dumps(launch, indent=2) + "\n")
    logs["launcher_selftest"] = run([sys.executable, "-B", str(out / "uart_usb_coldboot.py"),
                                    "--selftest", "--payload-manifest", str(out / "LAUNCH_MANIFEST.json")])
    shutil.copyfile(Path(__file__).with_name("parse_rom_acceptance.py"), out / "parse_rom_acceptance.py")
    sources = [Path(__file__).resolve(), Path(__file__).resolve().with_name("collect_rom_acceptance.sh"),
               Path(__file__).resolve().with_name("parse_rom_acceptance.py")]
    report = {"schema": 1, "status": "offline_verified_device_test_pending",
              "architecture": "ARM64 kernel, ARM32 Android userspace", "device_accessed": False,
              "storage_contract": {"mode": "strict_mbr" if via_init else "legacy",
                                   "disk_id": "c1105a16" if via_init else "c1105232",
                                   "partitions": partitions},
              "build_wrote_to_physical_drives": False, "parent_boot_sha256": BOOT_SHA,
              "system_sha256": sha(system), "system_patch": system_changes,
              "apex_cache": apex_manifest, "preinit_sha256": sha(compiled / "liveusb_preinit"),
              "source_inputs": {str(p.relative_to(ROOT)): sha(p) for p in sources},
              "compiled_build_report": json.loads((compiled / "build-report.json").read_text()),
              "launcher_sha256": sha(out / "uart_usb_coldboot.py"),
              "patches": {n: sha(p) for n, p in patches.items()}, "checks": logs,
              "ext4_slices": {p.name: {"bytes": p.stat().st_size, "sha256": sha(p)} for p in (metadata, userdata)},
              "image": {"path": image.name, "bytes": image.stat().st_size, "sha256": sha(image)},
              "launch_manifest": launch,
              "limitations": ["New candidate not boot-tested on hardware", "Internal-flash installation and recovery unverified",
                              "GPU acceleration, Wi-Fi, audible audio, voice and streaming DRM unverified"]}
    (out / "CANDIDATE_MANIFEST.json").write_text(json.dumps(report, indent=2) + "\n")
    for intermediate in (metadata, userdata):
        intermediate.unlink()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiled", type=Path, required=True)
    parser.add_argument("--system-image", type=Path)
    parser.add_argument("--system-receipt", type=Path)
    parser.add_argument("--apex-cache", type=Path)
    args = parser.parse_args()
    report = build(args.out.absolute(), args.compiled.resolve(), args.system_image, args.system_receipt, args.apex_cache)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
