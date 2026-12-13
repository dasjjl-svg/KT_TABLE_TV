#!/usr/bin/env python3
"""Assemble and offline-verify candidate-20261130-bt-usb2hs-v4."""
from __future__ import annotations

import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = Path("${PROJECT_ROOT}")
BRINGUP = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup"
BUNDLE = BRINGUP / "live-usb-bundle"

KERNEL_DIR = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-bt-usb2hs-20261130"
BOOT_OUT = BRINGUP / "boot-bt-usb2hs-20261130"
BT_HAL_DIR = BRINGUP / "bt-hal-20261130"
COMPILED_V2 = BRINGUP / "bootopt-20261130-compiled-v2"
SYSTEM_V4_DIR = BRINGUP / "bootopt-20261130-system-bt-v4"
APEX_CACHE = BRINGUP / "candidate-20261130-apex-cache-v2"
CANDIDATE_OUT = BRINGUP / "candidate-20261130-bt-usb2hs-v4"

PREPARE_HW_BOOT = ROOT / "hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/prepare_hw_boot.py"
BUILD_CANDIDATE = ROOT / "hardware/lineage-port/targets/android-16-tv/host/build_liveusb_candidate.py"
VERIFY_STORAGE = ROOT / "hardware/lineage-port/targets/android-16-tv/host/verify_candidate_storage.py"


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


def inject_qca_fw_into_boot_img(boot_bytes: bytes, rampatch: bytes, nvm: bytes, bc_mod, hw_mod, expected_dtb: bytes) -> bytes:
    assert boot_bytes[:8] == b"ANDROID!"
    ksz, _, rsz, _, ssz, _, _, page, dsz, _ = struct.unpack_from("<10I", boot_bytes, 8)
    assert page == 16384 and ssz == 0 and dsz == 0
    offset = page + bc_mod.align(ksz, page)
    entries, config = bc_mod.split_ramdisk(boot_bytes[offset:offset + rsz])

    extra_entries = [
        ("lib", [0, stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b""),
        ("lib/firmware", [0, stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b""),
        ("lib/firmware/qca", [0, stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b""),
        ("lib/firmware/qca/rampatch_usb_00000302.bin", [0, stat.S_IFREG | 0o644, 0, 0, 1, 0, len(rampatch), 0, 0, 0, 0, 0, 0], rampatch),
        ("lib/firmware/qca/nvm_usb_00000302.bin", [0, stat.S_IFREG | 0o644, 0, 0, 1, 0, len(nvm), 0, 0, 0, 0, 0, 0], nvm),
    ]
    existing_names = {n for n, _, _ in entries}
    merged = []
    for n, f, b in entries:
        if n == "TRAILER!!!":
            for en, ef, eb in extra_entries:
                if en not in existing_names:
                    merged.append((en, ef, eb))
        merged.append((n, f, b))

    # Assign monotonic inodes to non-trailer entries
    fixed = []
    for idx, (n, f, b) in enumerate(merged, 1):
        fl = list(f)
        fl[0] = 0 if n == "TRAILER!!!" else idx
        fixed.append((n, fl, b))

    compressed = gzip.compress(bc_mod.write_cpio(fixed), compresslevel=9, mtime=0)
    compressed += b"\0" * (bc_mod.align(len(compressed)) - len(compressed))
    new_rd = compressed + config + struct.pack("<II", len(config), sum(config) & 0xFFFFFFFF) + bc_mod.BOOTCONFIG_MAGIC

    out = bytearray(boot_bytes[:offset])
    struct.pack_into("<I", out, 16, len(new_rd))
    d = hashlib.sha1()
    for data in (boot_bytes[page:page + ksz], new_rd, b""):
        d.update(data)
        d.update(struct.pack("<I", len(data)))
    out[576:608] = d.digest() + b"\0" * 12
    out.extend(new_rd)
    out.extend(b"\0" * (bc_mod.align(len(out), page) - len(out)))
    final_boot = bytes(out)
    hw_mod.self_verify(final_boot, expected_dtb, "liveusb")
    return final_boot


def verify_dtb_contract(dts_roundtrip: Path, dtb_file: Path) -> dict:
    dtb_bytes = dtb_file.read_bytes()
    assert dtb_bytes[:4] == b"\xd0\x0d\xfe\xed" and len(dtb_bytes) <= 0x20000
    txt = dts_roundtrip.read_text(encoding="utf-8")
    assert "kaonmedia,ct1105-sb" in txt and "hisilicon,hi3798cv200" in txt
    assert "framebuffer@3e000000" in txt
    # Verify phys property was removed from USB HCD nodes so phy-hisi-inno-usb2 won't overwrite HS calibration
    for usb_node in ("usb@9880000", "usb@9890000", "usb@98a0000", "usb@98b0000"):
        idx = txt.index(usb_node + " {")
        block = txt[idx:txt.index("};", idx)]
        assert "\t\t\tphys = " not in block, f"Unexpected phys property remaining in {usb_node}"
    for xhci_node in ("usb@98a0000", "usb@98b0000"):
        idx = txt.index(xhci_node + " {")
        block = txt[idx:txt.index("};", idx)]
        assert "phy-names = " in block, f"Missing phy-names in {xhci_node}"
    return {
        "dtb_bytes": len(dtb_bytes),
        "dtb_sha256": hashlib.sha256(dtb_bytes).hexdigest(),
        "fastboot_128k_limit_ok": True,
        "usb_hcd_generic_phys_removed_ok": True,
        "xhci_phy_names_preserved_ok": True,
    }


def main():
    if CANDIDATE_OUT.exists():
        raise SystemExit(f"Candidate output already exists: {CANDIDATE_OUT}")

    kernel_img = KERNEL_DIR / "Image"
    kernel_cfg = KERNEL_DIR / "config"
    dtb_path = KERNEL_DIR / "hi3798cv200-ct1105-sb-bringup-usb2hs.dtb"
    dts_rt = KERNEL_DIR / "hi3798cv200-ct1105-sb-bringup-usb2hs.roundtrip.dts"
    for p in (kernel_img, kernel_cfg, dtb_path, dts_rt):
        if not p.is_file():
            raise SystemExit(f"Missing kernel/DTB artifact: {p}")

    dtb_report = verify_dtb_contract(dts_rt, dtb_path)
    print("[1/5] DTB structural contract verified:", json.dumps(dtb_report))

    if BOOT_OUT.exists():
        shutil.rmtree(BOOT_OUT)
    subprocess.run([
        sys.executable, "-B", str(PREPARE_HW_BOOT),
        "--kernel", str(kernel_img),
        "--kernel-config", str(kernel_cfg),
        "--dtb", str(dtb_path),
        "--preinit", str(COMPILED_V2 / "liveusb_preinit"),
        "--mode", "liveusb",
        "--out", str(BOOT_OUT),
    ], check=True)
    print("[2/5] Assembled unsigned boot-unsigned.img with new USB2HS+BT kernel & DTB.")

    hw_mod = load_mod(PREPARE_HW_BOOT, "prepare_hw_boot")
    bc_mod = load_mod(BUILD_CANDIDATE, "build_liveusb_candidate")
    vs_mod = load_mod(VERIFY_STORAGE, "verify_candidate_storage")
    legacy = bc_mod.load_module(BRINGUP / "usb-selfboot/build_flashable_usb_img.py", "usb_image_tools")

    rampatch = (BT_HAL_DIR / "stock-bt-fw/btfw32.tlv").read_bytes()
    nvm = (BT_HAL_DIR / "stock-bt-fw/btnv32.bin").read_bytes()
    new_boot = inject_qca_fw_into_boot_img(
        (BOOT_OUT / "boot-unsigned.img").read_bytes(),
        rampatch,
        nvm,
        bc_mod,
        hw_mod,
        dtb_path.read_bytes(),
    )
    print(f"[3/5] Injected stock QCA6174A Rome 3.2 firmware into initramfs (recovery.img = {len(new_boot):,} B, <= 32 MiB).")

    system_img = SYSTEM_V4_DIR / "system.raw.img"
    system_receipt = json.loads((SYSTEM_V4_DIR / "SYSTEM_PATCH_MANIFEST.json").read_text())
    assert sha(system_img) == system_receipt["image"]["sha256"]

    patches = {
        "m.so": BUNDLE / "display-patches/m.so",
        "hwc3": BUNDLE / "display-patches/hwc3",
        "drm_prime_crtc": COMPILED_V2 / "drm_prime_crtc",
        "bind_ro": BT_HAL_DIR / "bind_ro",
        "display_prepare.sh": COMPILED_V2 / "display_prepare.sh",
        "bt_hci": BT_HAL_DIR / "bt_hci",
    }
    bc_mod.verify_preinit(patches["bind_ro"].read_bytes())

    CANDIDATE_OUT.mkdir(parents=True)
    p1 = CANDIDATE_OUT / "p1-fat32-root"
    p1.mkdir()
    (p1 / "recovery.img").write_bytes(new_boot)
    for n in ("fastboot.bin", "boot.bin", "bootargs.bin"):
        shutil.copyfile(BUNDLE / "p1-fat32-root" / n, p1 / n)
    for n in ("uart_usb_coldboot.py", "mac-coldboot.command", "START_UART_COLDBOOT.bat"):
        shutil.copyfile(BUNDLE / n, CANDIDATE_OUT / n)
    (CANDIDATE_OUT / "mac-coldboot.command").chmod(0o755)
    (p1 / "SHA256SUMS").write_text("".join(f"{sha(p)}  {p.name}\n" for p in sorted(p1.iterdir())))

    logs = {"dtb_contract": dtb_report}
    collector = BUILD_CANDIDATE.with_name("collect_rom_acceptance.sh")

    print("[4/5] Building clean ext4 metadata + userdata slices (with 25 pre-decompressed CAPEX + bt_hci + bind_ro_allns + QCA fw)...")
    with tempfile.TemporaryDirectory(prefix="usb-cand-v4-", dir=CANDIDATE_OUT) as tmp:
        temp = Path(tmp).resolve()
        data_root = temp / "data"
        patch_dir = data_root / "local/tmp"
        qca_dir = patch_dir / "firmware/qca"
        qca_dir.mkdir(parents=True)

        for name, src in patches.items():
            shutil.copyfile(src, patch_dir / name)
            (patch_dir / name).chmod(0o644 if name == "m.so" else 0o755)
        shutil.copyfile(collector, patch_dir / collector.name)
        (patch_dir / collector.name).chmod(0o755)

        (qca_dir / "rampatch_usb_00000302.bin").write_bytes(rampatch)
        (qca_dir / "nvm_usb_00000302.bin").write_bytes(nvm)
        (qca_dir / "rampatch_usb_00000302.bin").chmod(0o644)
        (qca_dir / "nvm_usb_00000302.bin").chmod(0o644)

        apex_manifest, apex_files = bc_mod.prepare_apex_tree(APEX_CACHE, data_root)
        metadata = CANDIDATE_OUT / "metadata.ext4.img"
        userdata = CANDIDATE_OUT / "userdata.ext4.img"
        logs["metadata_fsck"] = bc_mod.make_ext4(metadata, 64, "CT1105_META_V6")
        logs["userdata_fsck"] = bc_mod.make_ext4(userdata, 2048, "CT1105_DATA_V6", data_root)
        logs["userdata_owner_normalization"] = bc_mod.normalize_tree_owners(userdata, data_root, temp)
        logs["apex_cache_metadata"] = bc_mod.label_apex_tree(userdata, apex_files, temp)
        logs["userdata_final_fsck"] = bc_mod.run([bc_mod.tool("e2fsck"), "-fn", str(userdata)])
        bc_mod.verify_ext4_payload(userdata, {**patches, collector.name: collector}, temp)

    print("[5/5] Writing 3.19 GB strict_mbr candidate disk image and verifying readback...")
    files = [(p.name, p.read_bytes()) for p in sorted(p1.iterdir())]
    fat = legacy.build_fat32_partition(262144, 2048, "CT1105BOOT", files)
    partitions = [(True, 12, 2048, 262144), (False, 131, 264192, 1638400),
                  (False, 131, 1902592, 131072), (False, 131, 2033664, 4194304)]
    image = CANDIDATE_OUT / "ct1105-lineage-23.2-candidate.img"
    with image.open("xb") as f:
        f.truncate((2033664 + 4194304) * 512)
        f.write(legacy.build_dos_mbr(0xC1105A16, partitions))
        f.seek(2048 * 512)
        f.write(fat)
        for start, src in [(264192, system_img), (1902592, metadata), (2033664, userdata)]:
            f.seek(start * 512)
            with src.open("rb") as sf:
                shutil.copyfileobj(sf, f, 4 << 20)

    logs["fat_readback"] = legacy.verify_fat32_in_disk_image(
        image, 2048, 262144, {n: hashlib.sha256(b).hexdigest() for n, b in files}
    )
    with image.open("rb") as f:
        for start, src in [(264192, system_img), (1902592, metadata), (2033664, userdata)]:
            f.seek(start * 512)
            remain, h = src.stat().st_size, hashlib.sha256()
            while remain:
                blk = f.read(min(remain, 4 << 20))
                assert blk, "Truncated disk partition"
                h.update(blk)
                remain -= len(blk)
            assert h.hexdigest() == sha(src), f"Disk slice differs from {src.name}"

    ksz = struct.unpack_from("<I", new_boot, 8)[0]
    page = struct.unpack_from("<I", new_boot, 36)[0]
    fip = new_boot[page:page + ksz]
    _, bl33_off, bl33_sz, _ = struct.unpack_from("<16sQQQ", fip, 56)
    bl33 = fip[bl33_off:bl33_off + bl33_sz]
    uimage_size = struct.unpack_from(">I", bl33, 12)[0]
    dtb_offset = page + bl33_off + 64 + uimage_size
    assert new_boot[dtb_offset:dtb_offset + 4] == b"\xd0\x0d\xfe\xed"
    rsz, raddr = struct.unpack_from("<II", new_boot, 16)

    launch = {
        "schema": 1,
        "fastboot": {
            "path": "p1-fat32-root/fastboot.bin",
            "bytes": (p1 / "fastboot.bin").stat().st_size,
            "sha256": sha(p1 / "fastboot.bin"),
        },
        "boot_image": {
            "path": "p1-fat32-root/recovery.img",
            "usb_name": "recovery.img",
            "bytes": len(new_boot),
            "sha256": sha(p1 / "recovery.img"),
            "usb_crc32": f"{zlib.crc32(new_boot) & 0xffffffff:08x}",
            "dtb_offset": dtb_offset,
            "initrd_start": raddr,
            "initrd_end": raddr + rsz,
        },
    }
    (CANDIDATE_OUT / "LAUNCH_MANIFEST.json").write_text(json.dumps(launch, indent=2) + "\n")
    logs["launcher_selftest"] = bc_mod.run([
        sys.executable, "-B", str(CANDIDATE_OUT / "uart_usb_coldboot.py"),
        "--selftest", "--payload-manifest", str(CANDIDATE_OUT / "LAUNCH_MANIFEST.json"),
    ])
    shutil.copyfile(BUILD_CANDIDATE.with_name("parse_rom_acceptance.py"), CANDIDATE_OUT / "parse_rom_acceptance.py")

    compiled_report = json.loads((COMPILED_V2 / "build-report.json").read_text())
    compiled_report["bind_ro"] = {
        "bytes": patches["bind_ro"].stat().st_size,
        "sha256": sha(patches["bind_ro"]),
        "source": "hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/bind_ro_allns.c",
    }
    compiled_report["bt_hci"] = {
        "bytes": patches["bt_hci"].stat().st_size,
        "sha256": sha(patches["bt_hci"]),
        "interface": "android.hardware.bluetooth.IBluetoothHci/default",
    }

    img_sha = sha(image)
    report = {
        "schema": 1,
        "status": "offline_verified_device_test_pending",
        "architecture": "ARM64 kernel (USB2HS 480M + USB3 Host + BT built-in), ARM32 Android userspace (IBluetoothHci AIDL)",
        "device_accessed": False,
        "storage_contract": {"mode": "strict_mbr", "disk_id": "c1105a16", "partitions": partitions},
        "build_wrote_to_physical_drives": False,
        "kernel_sha256": sha(kernel_img),
        "dtb_sha256": sha(dtb_path),
        "system_sha256": sha(system_img),
        "system_patch": system_receipt,
        "apex_cache": apex_manifest,
        "preinit_sha256": sha(COMPILED_V2 / "liveusb_preinit"),
        "compiled_build_report": compiled_report,
        "launcher_sha256": sha(CANDIDATE_OUT / "uart_usb_coldboot.py"),
        "patches": {n: sha(p) for n, p in patches.items()},
        "checks": logs,
        "ext4_slices": {
            "metadata.ext4.img": {"bytes": metadata.stat().st_size, "sha256": sha(metadata)},
            "userdata.ext4.img": {"bytes": userdata.stat().st_size, "sha256": sha(userdata)},
        },
        "image": {"path": image.name, "bytes": image.stat().st_size, "sha256": img_sha},
        "launch_manifest": launch,
    }
    (CANDIDATE_OUT / "CANDIDATE_MANIFEST.json").write_text(json.dumps(report, indent=2) + "\n")
    for intermediate in (metadata, userdata):
        intermediate.unlink()

    storage_verdict = vs_mod.verify(image, CANDIDATE_OUT / "CANDIDATE_MANIFEST.json")
    (CANDIDATE_OUT / "STORAGE_VERIFICATION.json").write_text(json.dumps(storage_verdict, indent=2) + "\n")
    print(f"[DONE] Candidate image ready: {image} (SHA-256: {img_sha})")
    print("[PASS] verify_candidate_storage.py:", storage_verdict["status"])


if __name__ == "__main__":
    main()
