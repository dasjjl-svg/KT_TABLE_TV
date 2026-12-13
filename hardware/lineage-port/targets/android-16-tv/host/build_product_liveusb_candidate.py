#!/usr/bin/env python3
"""Assemble a verified strict_mbr CT1105-SB Live-USB candidate from a product directory.

Reads a verified product directory (containing VERIFICATION.json, kernel/*,
default.ramdisk-bootconfig.cpio.gz, panfrost.ramdisk-bootconfig.cpio.gz,
system.raw.img and userdata.ext4.img) and produces a complete offline candidate
directory with p1-fat32-root/{recovery.img, recovery-panfrost.img, fastboot.bin,
boot.bin, bootargs.bin, SHA256SUMS}, LAUNCH_MANIFEST.json,
LAUNCH_MANIFEST_PANFROST.json, CANDIDATE_MANIFEST.json, STORAGE_VERIFICATION.json
and ct1105-lineage-23.2-candidate.img. Never accesses physical drives or devices.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zlib

HERE = Path(__file__).resolve().parent
TARGET = HERE.parent
ROOT = HERE.parents[4]
MAX_USB_RECOVERY_BYTES = 32 * 1024 * 1024  # 33,554,432 B SelfBoot limit


def load_mod(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_launch_dict(fastboot_path: Path, boot_name: str, boot_bytes: bytes) -> dict:
    ksz = struct.unpack_from("<I", boot_bytes, 8)[0]
    page = struct.unpack_from("<I", boot_bytes, 36)[0]
    fip = boot_bytes[page:page + ksz]
    _, bl33_off, bl33_sz, _ = struct.unpack_from("<16sQQQ", fip, 56)
    bl33 = fip[bl33_off:bl33_off + bl33_sz]
    uimage_size = struct.unpack_from(">I", bl33, 12)[0]
    dtb_offset = page + bl33_off + 64 + uimage_size
    if boot_bytes[dtb_offset:dtb_offset + 4] != b"\xd0\x0d\xfe\xed":
        raise ValueError(f"Missing FDT magic at offset {dtb_offset} in {boot_name}")
    rsz, raddr = struct.unpack_from("<II", boot_bytes, 16)
    return {
        "schema": 1,
        "fastboot": {
            "path": "p1-fat32-root/fastboot.bin",
            "bytes": fastboot_path.stat().st_size,
            "sha256": sha(fastboot_path),
        },
        "boot_image": {
            "path": f"p1-fat32-root/{boot_name}",
            "usb_name": boot_name,
            "bytes": len(boot_bytes),
            "sha256": hashlib.sha256(boot_bytes).hexdigest(),
            "usb_crc32": f"{zlib.crc32(boot_bytes) & 0xffffffff:08x}",
            "dtb_offset": dtb_offset,
            "initrd_start": raddr,
            "initrd_end": raddr + rsz,
        },
    }


def require_ramdisk_preinit(variant_name: str, rd_bytes: bytes, preinit_sha256: str, split_ramdisk) -> None:
    """The boot images carry the product ramdisks, so the preinit the manifest records must be their /init
    (0.17 shipped its parents' v2 /init while recording v3)."""
    inits = [body for name, _, body in split_ramdisk(rd_bytes)[0] if name == "init"]
    if len(inits) != 1 or hashlib.sha256(inits[0]).hexdigest() != preinit_sha256:
        raise ValueError(f"Product {variant_name} ramdisk /init is not the recorded preinit {preinit_sha256[:12]}")


def build_candidate(product_dir: Path, out_dir: Path, workspace: Path) -> Path:
    product_dir = product_dir.resolve()
    out_dir = out_dir.resolve()
    workspace = workspace.resolve()
    if out_dir.exists():
        raise ValueError(f"Output directory already exists: {out_dir}")
    if not product_dir.is_dir() or product_dir in out_dir.parents:
        raise ValueError("Choose a valid product directory and separate output path")

    bringup = workspace / "runtime/lineage-23.2/boot-ct1105-sb-bringup"
    bundle = bringup / "live-usb-bundle"
    compiled_v3 = bringup / "bootopt-20261204-compiled-v3"
    compiled_v2 = compiled_v3 if compiled_v3.is_dir() else bringup / "bootopt-20261130-compiled-v2"
    sb_k = TARGET / "kernel/ct1105-sb"

    hw_mod = load_mod(sb_k / "prepare_hw_boot.py", "prepare_hw_boot")
    bc_mod = load_mod(HERE / "build_liveusb_candidate.py", "build_liveusb_candidate")
    vs_mod = load_mod(HERE / "verify_candidate_storage.py", "verify_candidate_storage")
    legacy = bc_mod.load_module(bringup / "usb-selfboot/build_flashable_usb_img.py", "usb_image_tools")

    receipt = json.loads((product_dir / "VERIFICATION.json").read_text())
    for key, digest in receipt["kernel"].items():
        if sha(product_dir / key) != digest:
            raise ValueError(f"Product kernel digest mismatch: {key}")
    system_img = product_dir / receipt["verified_system_image"]["path"]
    userdata_img = product_dir / receipt["userdata_image"]["file"]
    if sha(system_img) != receipt["verified_system_image"]["sha256"]:
        raise ValueError("Product system EROFS digest mismatch")
    if sha(userdata_img) != receipt["userdata_image"]["sha256"]:
        raise ValueError("Product userdata ext4 digest mismatch")
    variants = {v["variant"]: v for v in receipt["variants"]}
    for vname in ("default", "panfrost"):
        rd_file = product_dir / variants[vname]["output_file"]
        if sha(rd_file) != variants[vname]["output_ramdisk_sha256"]:
            raise ValueError(f"Product {vname} ramdisk digest mismatch")

    kernel_img = product_dir / "kernel/Image"
    kernel_cfg = product_dir / "kernel/config"
    dtb_main = product_dir / "kernel/hi3798cv200-ct1105-sb-v7-usb2hs.dtb"
    dtb_panfrost = product_dir / "kernel/hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dtb"
    rd_main = (product_dir / variants["default"]["output_file"]).read_bytes()
    rd_panfrost = (product_dir / variants["panfrost"]["output_file"]).read_bytes()
    preinit_bin = compiled_v2 / "liveusb_preinit"
    for vname, rd in (("default", rd_main), ("panfrost", rd_panfrost)):
        require_ramdisk_preinit(vname, rd, sha(preinit_bin), bc_mod.split_ramdisk)

    out_dir.mkdir(parents=True)
    (out_dir / "logs").mkdir()

    def build_verified_boot(variant_name: str, dtb_path: Path, rd_bytes: bytes) -> bytes:
        tmp_boot = out_dir / f"_boot_{variant_name}"
        subprocess.run([
            sys.executable, "-B", str(sb_k / "prepare_hw_boot.py"),
            "--kernel", str(kernel_img),
            "--kernel-config", str(kernel_cfg),
            "--dtb", str(dtb_path),
            "--preinit", str(preinit_bin),
            "--mode", "liveusb",
            "--unlock-ns-peripherals",
            "--out", str(tmp_boot),
        ], check=True, stdout=subprocess.DEVNULL)
        boot_bytes = (tmp_boot / "boot-unsigned.img").read_bytes()
        ksz, _, _, _, _, _, _, page, _, _ = struct.unpack_from("<10I", boot_bytes, 8)
        offset = page + bc_mod.align(ksz, page)
        out = bytearray(boot_bytes[:offset])
        struct.pack_into("<I", out, 16, len(rd_bytes))
        d = hashlib.sha1()
        for data in (boot_bytes[page:page + ksz], rd_bytes, b""):
            d.update(data)
            d.update(struct.pack("<I", len(data)))
        out[576:608] = d.digest() + b"\0" * 12
        out.extend(rd_bytes)
        out.extend(b"\0" * (bc_mod.align(len(out), page) - len(out)))
        final_boot = bytes(out)
        if len(final_boot) > MAX_USB_RECOVERY_BYTES:
            raise ValueError(f"{variant_name} boot image ({len(final_boot)} B) exceeds 32 MiB SelfBoot limit")
        hw_mod.self_verify(final_boot, dtb_path.read_bytes(), "liveusb", unlock_ns_peripherals=True)
        shutil.rmtree(tmp_boot)
        return final_boot

    boot_main = build_verified_boot("default", dtb_main, rd_main)
    boot_panfrost = build_verified_boot("panfrost", dtb_panfrost, rd_panfrost)

    p1 = out_dir / "p1-fat32-root"
    p1.mkdir()
    (p1 / "recovery.img").write_bytes(boot_main)
    (p1 / "recovery-panfrost.img").write_bytes(boot_panfrost)
    for n in ("fastboot.bin", "boot.bin", "bootargs.bin"):
        shutil.copyfile(bundle / "p1-fat32-root" / n, p1 / n)
    (p1 / "SHA256SUMS").write_text("".join(f"{sha(p)}  {p.name}\n" for p in sorted(p1.iterdir())))

    for n in ("uart_usb_coldboot.py", "mac-coldboot.command", "START_UART_COLDBOOT.bat"):
        shutil.copyfile(bundle / n, out_dir / n)
    if (bundle / "mac-coldboot-panfrost.command").is_file():
        shutil.copyfile(bundle / "mac-coldboot-panfrost.command", out_dir / "mac-coldboot-panfrost.command")
        (out_dir / "mac-coldboot-panfrost.command").chmod(0o755)
    shutil.copyfile(TARGET / "launcher/uart_usb_coldboot_usb2hs.py", out_dir / "uart_usb_coldboot_usb2hs.py")
    (out_dir / "mac-coldboot.command").chmod(0o755)
    (out_dir / "uart_usb_coldboot_usb2hs.py").chmod(0o755)

    launch_main = make_launch_dict(p1 / "fastboot.bin", "recovery.img", boot_main)
    launch_panfrost = make_launch_dict(p1 / "fastboot.bin", "recovery-panfrost.img", boot_panfrost)
    (out_dir / "LAUNCH_MANIFEST.json").write_text(json.dumps(launch_main, indent=2) + "\n")
    (out_dir / "LAUNCH_MANIFEST_PANFROST.json").write_text(json.dumps(launch_panfrost, indent=2) + "\n")

    selftest_main = bc_mod.run([sys.executable, "-B", str(out_dir / "uart_usb_coldboot_usb2hs.py"), "--selftest"])
    if launch_main["boot_image"]["usb_crc32"] not in str(selftest_main):
        raise ValueError("usb2hs launcher selftest did not validate recovery.img")
    selftest_pf = bc_mod.run([
        sys.executable, "-B", str(out_dir / "uart_usb_coldboot_usb2hs.py"),
        "--selftest", "--image", "recovery-panfrost.img",
    ])
    if launch_panfrost["boot_image"]["usb_crc32"] not in str(selftest_pf):
        raise ValueError("usb2hs launcher selftest did not validate recovery-panfrost.img")

    metadata = out_dir / "metadata.ext4.img"
    metadata_fsck = bc_mod.make_ext4(metadata, 64, "CT1105_META_V6")
    metadata_bytes = metadata.stat().st_size
    metadata_sha = sha(metadata)

    files = [(p.name, p.read_bytes()) for p in sorted(p1.iterdir())]
    fat = legacy.build_fat32_partition(262144, 2048, "CT1105BOOT", files)
    partitions = [(True, 12, 2048, 262144), (False, 131, 264192, 1638400),
                  (False, 131, 1902592, 131072), (False, 131, 2033664, 4194304)]
    image = out_dir / "ct1105-lineage-23.2-candidate.img"
    with image.open("xb") as f:
        f.truncate((2033664 + 4194304) * 512)
        f.write(legacy.build_dos_mbr(0xC1105A16, partitions))
        f.seek(2048 * 512)
        f.write(fat)
        for start, src in [(264192, system_img), (1902592, metadata), (2033664, userdata_img)]:
            f.seek(start * 512)
            with src.open("rb") as sf:
                shutil.copyfileobj(sf, f, 4 << 20)

    fat_readback = legacy.verify_fat32_in_disk_image(
        image, 2048, 262144, {n: hashlib.sha256(b).hexdigest() for n, b in files}
    )
    with image.open("rb") as f:
        for start, src, expected in [
            (264192, system_img, sha(system_img)),
            (1902592, metadata, metadata_sha),
            (2033664, userdata_img, sha(userdata_img)),
        ]:
            f.seek(start * 512)
            remain, h = src.stat().st_size, hashlib.sha256()
            while remain:
                blk = f.read(min(remain, 4 << 20))
                if not blk:
                    raise ValueError("Truncated disk partition")
                h.update(blk)
                remain -= len(blk)
            if h.hexdigest() != expected:
                raise ValueError(f"Disk slice differs from {src.name}")
    metadata.unlink()

    img_sha = sha(image)
    compiled_report = json.loads((compiled_v2 / "build-report.json").read_text())
    manifest = {
        "schema": 1,
        "status": "offline_verified_device_test_pending",
        "product_dir": product_dir.name,
        "product_receipt_sha256": sha(product_dir / "VERIFICATION.json"),
        "version_code": receipt["version_code"],
        "version_name": receipt["version_name"],
        "device_accessed": False,
        "build_wrote_to_physical_drives": False,
        "storage_contract": {"mode": "strict_mbr", "disk_id": "c1105a16", "partitions": [list(p) for p in partitions]},
        "kernel_sha256": sha(kernel_img),
        "dtb_sha256": sha(dtb_main),
        "dtb_panfrost_sha256": sha(dtb_panfrost),
        "system_sha256": sha(system_img),
        "system_patch": {"image": {"bytes": system_img.stat().st_size, "sha256": sha(system_img)}},
        "preinit_sha256": sha(preinit_bin),
        "compiled_build_report": compiled_report,
        "launcher_sha256": sha(out_dir / "uart_usb_coldboot.py"),
        "ext4_slices": {
            "metadata.ext4.img": {"bytes": metadata_bytes, "sha256": metadata_sha},
            "userdata.ext4.img": {"bytes": userdata_img.stat().st_size, "sha256": sha(userdata_img)},
        },
        "checks": {
            "metadata_fsck": metadata_fsck,
            "fat_readback": fat_readback,
            "launcher_selftest": selftest_main.strip(),
            "launcher_panfrost_selftest": selftest_pf.strip(),
        },
        "image": {"path": image.name, "bytes": image.stat().st_size, "sha256": img_sha},
        "launch_manifest": launch_main,
        "launch_manifest_panfrost": launch_panfrost,
    }
    manifest_path = out_dir / "CANDIDATE_MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    storage_verdict = vs_mod.verify(image, manifest_path)
    (out_dir / "STORAGE_VERIFICATION.json").write_text(json.dumps(storage_verdict, indent=2) + "\n")
    print(f"[READY] {image} (sha256={img_sha}, storage={storage_verdict['status']})")
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", type=Path, required=True, help="Verified product directory")
    parser.add_argument("--output", type=Path, required=True, help="New candidate output directory")
    parser.add_argument("--workspace", type=Path, default=ROOT)
    args = parser.parse_args()
    build_candidate(args.product, args.output, args.workspace)


if __name__ == "__main__":
    main()
