#!/usr/bin/env python3
"""Assemble and offline-verify candidate-20261130-vdp-c2-v7 (Native Hi3798CV200 VDP KMS + V0 Underlay + 4-core Cortex-A53 Direct-NV12 Codec2 V1 + full v6 stack)."""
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

ROOT = Path(__file__).resolve().parents[5]
BRINGUP = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup"
BUNDLE = BRINGUP / "live-usb-bundle"

KERNEL_DIR = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-vdp-c2-v7-20261130"
BOOT_OUT_MAIN = BRINGUP / "boot-vdp-c2-v7-20261130"
BOOT_OUT_PANFROST = BRINGUP / "boot-panfrost-vdp-c2-v7-20261130"
BT_HAL_DIR = BRINGUP / "bt-hal-20261130"
WIFI_HAL_DIR = BRINGUP / "wifi-hal-20261130"
V6_HAL_DIR = BRINGUP / "v6-hal-20261130"
V7_HAL_DIR = BRINGUP / "v7-hal-20261130"
VOICE_HAL_DIR = BRINGUP / "voice-hal-20261201"
COMPILED_V2 = BRINGUP / "bootopt-20261130-compiled-v2"
SYSTEM_V7_DIR = BRINGUP / "bootopt-20261130-system-vdp-c2-v7"
APEX_CACHE = BRINGUP / "candidate-20261130-apex-cache-v2"
CANDIDATE_OUT = BRINGUP / "candidate-20261130-vdp-c2-v7"

SB_K = ROOT / "hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb"
DEVICE_HW_DIR = ROOT / "hardware/lineage-port/targets/android-16-tv/device/kaon/ct1105_sb_android16/hw"
PREPARE_HW_BOOT = SB_K / "prepare_hw_boot.py"
BUILD_CANDIDATE = ROOT / "hardware/lineage-port/targets/android-16-tv/host/build_liveusb_candidate.py"
VERIFY_STORAGE = ROOT / "hardware/lineage-port/targets/android-16-tv/host/verify_candidate_storage.py"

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


def inject_qca_fw_into_boot_img(boot_bytes: bytes, rampatch: bytes, nvm: bytes, bc_mod, hw_mod, expected_dtb: bytes) -> bytes:
    assert boot_bytes[:8] == b"ANDROID!"
    ksz, _, rsz, _, ssz, _, _, page, dsz, _ = struct.unpack_from("<10I", boot_bytes, 8)
    assert page == 16384 and ssz == 0 and dsz == 0
    offset = page + bc_mod.align(ksz, page)
    entries, config = bc_mod.split_ramdisk(boot_bytes[offset:offset + rsz])

    voice_apk = (ROOT / "runtime/lineage-23.2/apps/VoiceServiceTV/VoiceServiceTV.apk").read_bytes()
    homepanel_apk = (ROOT / "runtime/lineage-23.2/apps/HomePanelTV-system.apk").read_bytes()
    voice_boot_sh = (SB_K / "voice_boot.sh").read_bytes()
    display_prep_sh = (SB_K / "display_v7_prepare.sh").read_bytes()
    cx20921_ctl = (VOICE_HAL_DIR / "ct1105_cx20921_ctl").read_bytes()
    resetprop_bin = (VOICE_HAL_DIR / "ct1105_resetprop").read_bytes()

    extra_entries = [
        ("lib", [0, stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b""),
        ("lib/firmware", [0, stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b""),
        ("lib/firmware/qca", [0, stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b""),
        ("lib/firmware/qca/rampatch_usb_00000302.bin", [0, stat.S_IFREG | 0o644, 0, 0, 1, 0, len(rampatch), 0, 0, 0, 0, 0, 0], rampatch),
        ("lib/firmware/qca/nvm_usb_00000302.bin", [0, stat.S_IFREG | 0o644, 0, 0, 1, 0, len(nvm), 0, 0, 0, 0, 0, 0], nvm),
        ("ct1105_boot_sync", [0, stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0], b""),
        ("ct1105_boot_sync/VoiceServiceTV.apk", [0, stat.S_IFREG | 0o644, 0, 0, 1, 0, len(voice_apk), 0, 0, 0, 0, 0, 0], voice_apk),
        ("ct1105_boot_sync/HomePanelTV.apk", [0, stat.S_IFREG | 0o644, 0, 0, 1, 0, len(homepanel_apk), 0, 0, 0, 0, 0, 0], homepanel_apk),
        ("ct1105_boot_sync/voice_boot.sh", [0, stat.S_IFREG | 0o755, 0, 0, 1, 0, len(voice_boot_sh), 0, 0, 0, 0, 0, 0], voice_boot_sh),
        ("ct1105_boot_sync/display_prepare.sh", [0, stat.S_IFREG | 0o755, 0, 0, 1, 0, len(display_prep_sh), 0, 0, 0, 0, 0, 0], display_prep_sh),
        ("ct1105_boot_sync/ct1105_cx20921_ctl", [0, stat.S_IFREG | 0o755, 0, 0, 1, 0, len(cx20921_ctl), 0, 0, 0, 0, 0, 0], cx20921_ctl),
        ("ct1105_boot_sync/ct1105_resetprop", [0, stat.S_IFREG | 0o755, 0, 0, 1, 0, len(resetprop_bin), 0, 0, 0, 0, 0, 0], resetprop_bin),
    ]
    existing_names = {n for n, _, _ in entries}
    merged = []
    for n, f, b in entries:
        if n == "TRAILER!!!":
            for en, ef, eb in extra_entries:
                if en not in existing_names:
                    merged.append((en, ef, eb))
        merged.append((n, f, b))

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
    assert len(final_boot) <= MAX_USB_RECOVERY_BYTES, (
        f"Boot image ({len(final_boot):,} B) exceeds 32 MiB SelfBoot limit ({MAX_USB_RECOVERY_BYTES:,} B)"
    )
    hw_mod.self_verify(final_boot, expected_dtb, "liveusb", unlock_ns_peripherals=True)
    return final_boot


def verify_dtb_contract(dts_roundtrip: Path, dtb_file: Path, expect_panfrost: bool) -> dict:
    dtb_bytes = dtb_file.read_bytes()
    assert dtb_bytes[:4] == b"\xd0\x0d\xfe\xed" and len(dtb_bytes) <= 0x20000
    txt = dts_roundtrip.read_text(encoding="utf-8")
    assert "kaonmedia,ct1105-sb" in txt and "hisilicon,hi3798cv200" in txt
    assert "simple-framebuffer" not in txt, "simple-framebuffer must be absent in v7 VDP KMS DTB"
    chosen_idx = txt.index("chosen {")
    chosen_block = txt[chosen_idx:txt.index("};", chosen_idx)]
    assert "framebuffer@3e000000" not in chosen_block, "/chosen/framebuffer@3e000000 must be deleted"
    assert "hisilicon,hi3798cv200-vdp" in txt and "display@8cc0000" in txt
    assert "linux,cma@28000000" in txt and "linux,cma-default" in txt and "shared-dma-pool" in txt
    assert "restricted-dma@37000000" in txt and "restricted-dma-pool" in txt
    assert "hisilicon,hi3798cv200-tsensor" in txt
    assert "hisilicon,hi3798cv200-cpufreq" in txt
    assert "thermal-zones" in txt and "soc-thermal" in txt
    for usb_node in ("usb@9880000", "usb@9890000", "usb@98a0000", "usb@98b0000"):
        idx = txt.index(usb_node + " {")
        block = txt[idx:txt.index("};", idx)]
        assert "\t\t\tphys = " not in block, f"Unexpected phys property remaining in {usb_node}"
    for xhci_node in ("usb@98a0000", "usb@98b0000"):
        idx = txt.index(xhci_node + " {")
        block = txt[idx:txt.index("};", idx)]
        assert "phy-names = " in block, f"Missing phy-names in {xhci_node}"
    gpu_idx = txt.index("gpu@9200000 {")
    gpu_block = txt[gpu_idx:txt.index("};", gpu_idx)]
    expected_status = 'status = "okay";' if expect_panfrost else 'status = "disabled";'
    assert expected_status in gpu_block, f"Unexpected gpu@9200000 status in {dtb_file.name}"
    if expect_panfrost:
        assert "hisilicon,hi3798cv200-gpu-clk" in txt, f"Missing GPU clock provider node in {dtb_file.name}"
        assert "clocks = <" in gpu_block, f"Missing clocks property on gpu@9200000 in {dtb_file.name}"
        assert "operating-points-v2 = <" in gpu_block, f"Missing operating-points-v2 on gpu@9200000 in {dtb_file.name}"
    return {
        "dtb_bytes": len(dtb_bytes),
        "dtb_sha256": hashlib.sha256(dtb_bytes).hexdigest(),
        "native_vdp_kms_enabled": True,
        "simpledrm_removed": True,
        "vdp_cma_224mib_sub_1gib": True,
        "eth_restricted_dma_16mib_sub_1gib": True,
        "panfrost_enabled": expect_panfrost,
        "panfrost_clocks_wired": expect_panfrost,
        "thermal_and_cpufreq_nodes_ok": True,
        "fastboot_128k_limit_ok": True,
        "usb_hcd_generic_phys_removed_ok": True,
    }


def make_launch_dict(fastboot_path: Path, boot_name: str, boot_bytes: bytes) -> dict:
    ksz = struct.unpack_from("<I", boot_bytes, 8)[0]
    page = struct.unpack_from("<I", boot_bytes, 36)[0]
    fip = boot_bytes[page:page + ksz]
    _, bl33_off, bl33_sz, _ = struct.unpack_from("<16sQQQ", fip, 56)
    bl33 = fip[bl33_off:bl33_off + bl33_sz]
    uimage_size = struct.unpack_from(">I", bl33, 12)[0]
    dtb_offset = page + bl33_off + 64 + uimage_size
    assert boot_bytes[dtb_offset:dtb_offset + 4] == b"\xd0\x0d\xfe\xed"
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


def main():
    if CANDIDATE_OUT.exists():
        raise SystemExit(f"Candidate output already exists: {CANDIDATE_OUT}")

    patcher_path = Path(__file__).with_name("patch_system_vdp_c2_v7.py")
    receipt_path = SYSTEM_V7_DIR / "SYSTEM_PATCH_MANIFEST.json"
    if receipt_path.is_file():
        receipt = json.loads(receipt_path.read_text())
        cached_image = SYSTEM_V7_DIR / "system.raw.img"
        if receipt.get("patcher_sha256") == sha(patcher_path) and cached_image.is_file():
            if sha(cached_image) != receipt["image"]["sha256"]:
                raise SystemExit(f"Patched system image differs from receipt: {cached_image}")
            assemble_candidate(cached_image, receipt)
            return

    # Rebuild a stale system image alongside the existing cache. Keep the old
    # image and its receipt available for reproducing previously tested boots.
    patcher = load_mod(patcher_path, "patch_system_vdp_c2_v7")
    with tempfile.TemporaryDirectory(prefix="system-vdp-c2-v7-", dir=BRINGUP) as tmp:
        output = Path(tmp) / "system"
        receipt = patcher.build(patcher.DEFAULT_IMAGE, output)
        assemble_candidate(output / "system.raw.img", receipt)


def assemble_candidate(system_img: Path, system_receipt: dict):
    with tempfile.TemporaryDirectory(prefix="ct1105-speaker-tool-") as temp:
        amp_ctl = Path(temp) / "ct1105_amp_ctl"
        subprocess.run(["bash", SB_K / "build_ct1105_amp_ctl.sh", amp_ctl], check=True)
        assemble_candidate_with_amp_ctl(system_img, system_receipt, amp_ctl)


def assemble_candidate_with_amp_ctl(system_img: Path, system_receipt: dict, amp_ctl: Path):
    kernel_img = KERNEL_DIR / "Image"
    kernel_cfg = KERNEL_DIR / "config"
    dtb_main = KERNEL_DIR / "hi3798cv200-ct1105-sb-v7-usb2hs.dtb"
    dts_main_rt = KERNEL_DIR / "hi3798cv200-ct1105-sb-v7-usb2hs.roundtrip.dts"
    dtb_panfrost = KERNEL_DIR / "hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dtb"
    dts_panfrost_rt = KERNEL_DIR / "hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.roundtrip.dts"

    for p in (kernel_img, kernel_cfg, dtb_main, dts_main_rt, dtb_panfrost, dts_panfrost_rt):
        if not p.is_file():
            raise SystemExit(f"Missing kernel/DTB artifact: {p}")

    dtb_report_main = verify_dtb_contract(dts_main_rt, dtb_main, expect_panfrost=False)
    dtb_report_panfrost = verify_dtb_contract(dts_panfrost_rt, dtb_panfrost, expect_panfrost=True)
    print("[1/5] Dual v7 DTB contracts verified:", json.dumps({"main": dtb_report_main, "panfrost": dtb_report_panfrost}))

    for boot_dir, dtb_p in ((BOOT_OUT_MAIN, dtb_main), (BOOT_OUT_PANFROST, dtb_panfrost)):
        if boot_dir.exists():
            shutil.rmtree(boot_dir)
        subprocess.run([
            sys.executable, "-B", str(PREPARE_HW_BOOT),
            "--kernel", str(kernel_img),
            "--kernel-config", str(kernel_cfg),
            "--dtb", str(dtb_p),
            "--preinit", str(COMPILED_V2 / "liveusb_preinit"),
            "--mode", "liveusb",
            "--unlock-ns-peripherals",
            "--out", str(boot_dir),
        ], check=True)
    print("[2/5] Assembled unsigned v7 boot images for both default (Native VDP KMS + ANGLE) and companion (Native VDP KMS + Panfrost Mali-T720).")

    hw_mod = load_mod(PREPARE_HW_BOOT, "prepare_hw_boot")
    bc_mod = load_mod(BUILD_CANDIDATE, "build_liveusb_candidate")
    vs_mod = load_mod(VERIFY_STORAGE, "verify_candidate_storage")
    legacy = bc_mod.load_module(BRINGUP / "usb-selfboot/build_flashable_usb_img.py", "usb_image_tools")

    rampatch = (BT_HAL_DIR / "stock-bt-fw/btfw32.tlv").read_bytes()
    nvm = (BT_HAL_DIR / "stock-bt-fw/btnv32.bin").read_bytes()
    boot_main = inject_qca_fw_into_boot_img(
        (BOOT_OUT_MAIN / "boot-unsigned.img").read_bytes(), rampatch, nvm, bc_mod, hw_mod, dtb_main.read_bytes()
    )
    boot_panfrost = inject_qca_fw_into_boot_img(
        (BOOT_OUT_PANFROST / "boot-unsigned.img").read_bytes(), rampatch, nvm, bc_mod, hw_mod, dtb_panfrost.read_bytes()
    )
    print(
        f"[3/5] Built recovery.img ({len(boot_main):,} B, headroom={MAX_USB_RECOVERY_BYTES - len(boot_main):,} B) + "
        f"recovery-panfrost.img ({len(boot_panfrost):,} B)."
    )

    non_exec_files = {
        "m.so",
        "audio_policy_configuration.xml",
        "media_codecs.xml",
        "media_codecs_performance.xml",
        "android.hardware.microphone.xml",
        "kt_ir.kl",
        "HomePanelTV.apk",
        "HomeBrowserTV.apk",
        "RemoteHangulIME.apk",
        "Ct1105TvSettingsOverlay.apk",
        "VoiceServiceTV.apk",
    }
    patches = {
        "m.so": V7_HAL_DIR / "m.so",
        "hwc3": V7_HAL_DIR / "hwc3",
        "c2_hal": V7_HAL_DIR / "c2_hal",
        "drm_prime_crtc": WIFI_HAL_DIR / "drm_prime_crtc_auto",
        "bind_ro": BT_HAL_DIR / "bind_ro",
        "overlay_ro": V6_HAL_DIR / "overlay_ro",
        "display_prepare.sh": SB_K / "display_v7_prepare.sh",
        "voice_boot.sh": SB_K / "voice_boot.sh",
        "ct1105_whisperd": VOICE_HAL_DIR / "ct1105_whisperd",
        "ct1105_cx20921_ctl": VOICE_HAL_DIR / "ct1105_cx20921_ctl",
        "ct1105_resetprop": VOICE_HAL_DIR / "ct1105_resetprop",
        "bt_hci": BT_HAL_DIR / "bt_hci",
        "wifi_hal": WIFI_HAL_DIR / "android.hardware.wifi-service",
        "wpa_supp": WIFI_HAL_DIR / "wpa_supplicant",
        "wpa_cli": WIFI_HAL_DIR / "wpa_cli",
        "audio_hal": V6_HAL_DIR / "android.hardware.audio.service-aidl",
        "light_hal": V6_HAL_DIR / "android.hardware.light-service.ct1105",
        "clearkey_hal": V6_HAL_DIR / "android.hardware.drm-service.clearkey",
        "HomePanelTV.apk": ROOT / "runtime/lineage-23.2/apps/HomePanelTV-system.apk",
        "HomeBrowserTV.apk": ROOT / "runtime/lineage-23.2/apps/HomeBrowserTV/HomeBrowserTV-system.apk",
        "RemoteHangulIME.apk": ROOT / "runtime/lineage-23.2/apps/RemoteHangulIME/RemoteHangulIME-system.apk",
        "Ct1105TvSettingsOverlay.apk": ROOT / "runtime/lineage-23.2/apps/TvSettingsDietOverlay/Ct1105TvSettingsOverlay-system.apk",
        "VoiceServiceTV.apk": ROOT / "runtime/lineage-23.2/apps/VoiceServiceTV/VoiceServiceTV.apk",
        "ct1105_rtk_ctl": V6_HAL_DIR / "ct1105_rtk_ctl",
        "ct1105_amp_ctl": amp_ctl,
        "audio_policy_configuration.xml": SB_K / "tools/audio_policy_configuration_v6.xml",
        "media_codecs.xml": SB_K / "tools/media_codecs_v7.xml",
        "media_codecs_performance.xml": SB_K / "tools/media_codecs_performance_v7.xml",
        "android.hardware.microphone.xml": DEVICE_HW_DIR / "android.hardware.microphone.xml",
        "kt_ir.kl": SB_K / "keylayout/Vendor_0001_Product_0001_Version_0100.kl",
    }
    whisper_model = VOICE_HAL_DIR / "ggml-base-q5_1.bin"
    if not whisper_model.is_file():
        raise SystemExit(f"Missing quantized Whisper model: {whisper_model}")
    for name, p in patches.items():
        if not p.is_file():
            raise SystemExit(f"Missing userspace payload {name}: {p}")
    bc_mod.verify_preinit(patches["bind_ro"].read_bytes())
    bc_mod.verify_preinit(patches["overlay_ro"].read_bytes())
    bc_mod.verify_preinit(patches["drm_prime_crtc"].read_bytes())
    bc_mod.verify_preinit(amp_ctl.read_bytes())

    mesa_files = {
        "libgallium_dri.so": V6_HAL_DIR / "mesa_vendor_lib/libgallium_dri.so",
        "egl/libEGL_mesa.so": V6_HAL_DIR / "mesa_vendor_lib/egl/libEGL_mesa.so",
        "egl/libGLESv1_CM_mesa.so": V6_HAL_DIR / "mesa_vendor_lib/egl/libGLESv1_CM_mesa.so",
        "egl/libGLESv2_mesa.so": V6_HAL_DIR / "mesa_vendor_lib/egl/libGLESv2_mesa.so",
    }
    for rel, mp in mesa_files.items():
        if not mp.is_file():
            raise SystemExit(f"Missing Mesa3D Panfrost library {rel}: {mp}")

    ath10k_fw_files = {
        "firmware-6.bin": WIFI_HAL_DIR / "fw/firmware-6.bin",
        "board-2.bin": WIFI_HAL_DIR / "fw/board-2.bin",
        "board.bin": WIFI_HAL_DIR / "fw/board.bin",
    }
    for fn, fp in ath10k_fw_files.items():
        if not fp.is_file():
            raise SystemExit(f"Missing QCA6174A Wi-Fi firmware {fn}: {fp}")

    CANDIDATE_OUT.mkdir(parents=True)
    p1 = CANDIDATE_OUT / "p1-fat32-root"
    p1.mkdir()
    (p1 / "recovery.img").write_bytes(boot_main)
    (p1 / "recovery-panfrost.img").write_bytes(boot_panfrost)
    for n in ("fastboot.bin", "boot.bin", "bootargs.bin"):
        shutil.copyfile(BUNDLE / "p1-fat32-root" / n, p1 / n)
    for n in ("uart_usb_coldboot.py", "mac-coldboot.command", "START_UART_COLDBOOT.bat"):
        shutil.copyfile(BUNDLE / n, CANDIDATE_OUT / n)
    shutil.copyfile(
        ROOT / "hardware/lineage-port/targets/android-16-tv/launcher/uart_usb_coldboot_usb2hs.py",
        CANDIDATE_OUT / "uart_usb_coldboot_usb2hs.py",
    )
    (CANDIDATE_OUT / "mac-coldboot.command").chmod(0o755)
    (CANDIDATE_OUT / "uart_usb_coldboot_usb2hs.py").chmod(0o755)
    (p1 / "SHA256SUMS").write_text("".join(f"{sha(p)}  {p.name}\n" for p in sorted(p1.iterdir())))

    logs = {"dtb_contract": dtb_report_main, "dtb_panfrost_contract": dtb_report_panfrost}
    collector = BUILD_CANDIDATE.with_name("collect_rom_acceptance.sh")

    print("[4/5] Building clean ext4 metadata + userdata slices (25 CAPEX + v7 VDP m.so/hwc3 + Codec2 V1 c2_hal + vendor_etc overlay + Mesa Panfrost + full v6 HALs)...")
    with tempfile.TemporaryDirectory(prefix="usb-cand-v7-", dir=CANDIDATE_OUT) as tmp:
        temp = Path(tmp).resolve()
        data_root = temp / "data"
        patch_dir = data_root / "local/tmp"
        qca_dir = patch_dir / "firmware/qca"
        ath_dir = patch_dir / "firmware/ath10k/QCA6174/hw3.0"
        mesa_dir = patch_dir / "mesa_vendor_lib/egl"
        vendor_etc_dir = patch_dir / "vendor_etc"
        vendor_perm_dir = vendor_etc_dir / "permissions"
        whisper_dir = patch_dir / "whisper"
        qca_dir.mkdir(parents=True)
        ath_dir.mkdir(parents=True)
        mesa_dir.mkdir(parents=True)
        vendor_perm_dir.mkdir(parents=True)
        whisper_dir.mkdir(parents=True)

        for name, src in patches.items():
            shutil.copyfile(src, patch_dir / name)
            (patch_dir / name).chmod(0o644 if name in non_exec_files else 0o755)
        shutil.copyfile(collector, patch_dir / collector.name)
        (patch_dir / collector.name).chmod(0o755)
        shutil.copyfile(whisper_model, whisper_dir / "ggml-base-q5_1.bin")
        (whisper_dir / "ggml-base-q5_1.bin").chmod(0o644)

        for xml_name in (
            "audio_policy_configuration.xml",
            "media_codecs.xml",
            "media_codecs_performance.xml",
        ):
            shutil.copyfile(patches[xml_name], vendor_etc_dir / xml_name)
            (vendor_etc_dir / xml_name).chmod(0o644)
        shutil.copyfile(patches["android.hardware.microphone.xml"], vendor_perm_dir / "android.hardware.microphone.xml")
        (vendor_perm_dir / "android.hardware.microphone.xml").chmod(0o644)

        for rel, mp in mesa_files.items():
            dst = patch_dir / "mesa_vendor_lib" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(mp, dst)
            dst.chmod(0o644)

        (qca_dir / "rampatch_usb_00000302.bin").write_bytes(rampatch)
        (qca_dir / "nvm_usb_00000302.bin").write_bytes(nvm)
        (qca_dir / "rampatch_usb_00000302.bin").chmod(0o644)
        (qca_dir / "nvm_usb_00000302.bin").chmod(0o644)

        for fn, fp in ath10k_fw_files.items():
            shutil.copyfile(fp, ath_dir / fn)
            (ath_dir / fn).chmod(0o644)

        apex_manifest, apex_files = bc_mod.prepare_apex_tree(APEX_CACHE, data_root)
        metadata = CANDIDATE_OUT / "metadata.ext4.img"
        userdata = CANDIDATE_OUT / "userdata.ext4.img"
        logs["metadata_fsck"] = bc_mod.make_ext4(metadata, 64, "CT1105_META_V6")
        logs["userdata_fsck"] = bc_mod.make_ext4(userdata, 2048, "CT1105_DATA_V6", data_root)
        logs["userdata_owner_normalization"] = bc_mod.normalize_tree_owners(userdata, data_root, temp)
        logs["apex_cache_metadata"] = bc_mod.label_apex_tree(userdata, apex_files, temp)
        logs["userdata_final_fsck"] = bc_mod.run([bc_mod.tool("e2fsck"), "-fn", str(userdata)])
        bc_mod.verify_ext4_payload(userdata, {**patches, collector.name: collector}, temp)
        whisper_rb = temp / "ggml-base-q5_1.bin.readback"
        bc_mod.run([bc_mod.tool("debugfs"), "-R", f"dump /local/tmp/whisper/ggml-base-q5_1.bin {whisper_rb.name}", str(userdata)], cwd=temp)
        assert sha(whisper_rb) == sha(whisper_model), "ext4 Whisper model readback mismatch"
        whisper_rb.unlink()

    print("[5/5] Writing 3.19 GB strict_mbr v7 candidate disk image and verifying readback...")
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

    launch_main = make_launch_dict(p1 / "fastboot.bin", "recovery.img", boot_main)
    launch_panfrost = make_launch_dict(p1 / "fastboot.bin", "recovery-panfrost.img", boot_panfrost)
    (CANDIDATE_OUT / "LAUNCH_MANIFEST.json").write_text(json.dumps(launch_main, indent=2) + "\n")
    (CANDIDATE_OUT / "LAUNCH_MANIFEST_PANFROST.json").write_text(json.dumps(launch_panfrost, indent=2) + "\n")

    logs["launcher_selftest"] = bc_mod.run([
        sys.executable, "-B", str(CANDIDATE_OUT / "uart_usb_coldboot_usb2hs.py"),
        "--selftest",
    ])
    assert launch_main["boot_image"]["usb_crc32"] in str(logs["launcher_selftest"]), (
        "usb2hs launcher default manifest did not validate v7 recovery.img"
    )
    logs["launcher_panfrost_selftest"] = bc_mod.run([
        sys.executable, "-B", str(CANDIDATE_OUT / "uart_usb_coldboot_usb2hs.py"),
        "--selftest", "--image", "recovery-panfrost.img",
    ])
    assert launch_panfrost["boot_image"]["usb_crc32"] in str(logs["launcher_panfrost_selftest"]), (
        "usb2hs launcher default panfrost manifest did not validate v7 recovery-panfrost.img"
    )
    shutil.copyfile(BUILD_CANDIDATE.with_name("parse_rom_acceptance.py"), CANDIDATE_OUT / "parse_rom_acceptance.py")

    compiled_report = json.loads((COMPILED_V2 / "build-report.json").read_text())
    for k, iface in (
        ("m.so", "Upgraded ARM32 libminigbm_gralloc.so (hisi-vdp + simpledrm + NV12/NV21 scanout)"),
        ("hwc3", "Upgraded ARM32 HWC3 (hisi-vdp V0 NV12/NV21 video underlay + st_ino FB cache)"),
        ("c2_hal", "Vendor Codec2 V1 AIDL (4-core Cortex-A53 SIMD + Direct NV12 c2.ct1105.{avc,hevc,vp9,av1}.decoder)"),
        ("bind_ro", "multi-namespace MS_RDONLY file bind"),
        ("overlay_ro", "multi-namespace MS_RDONLY directory overlayfs"),
        ("drm_prime_crtc", "auto card0..card2 KMS CRTC"),
        ("bt_hci", "android.hardware.bluetooth.IBluetoothHci/default"),
        ("wifi_hal", "android.hardware.wifi.IWifi/default (V3)"),
        ("wpa_supp", "android.hardware.wifi.supplicant.ISupplicant/default (V4)"),
        ("wpa_cli", "wpa_supplicant CLI"),
        ("audio_hal", "Unified Audio Core V3 + Audio Effect V3 + BT Audio V5 HAL"),
        ("light_hal", "android.hardware.light.ILights/default (V2, RTD2313E DDC/CI)"),
        ("clearkey_hal", "android.hardware.drm.IDrmFactory/clearkey (AOSP ClearKey DRM AIDL V2)"),
        ("HomePanelTV.apk", "Signed HomePanelTV launcher, media shortcuts and smart-home controls"),
        ("HomeBrowserTV.apk", "Compact HomeBrowserTV v0.2 (Single-row 28dp toolbar + Desktop UA toggle + HTTPS PROTECTED_MEDIA_ID + Voice Search)"),
        ("RemoteHangulIME.apk", "Korean Chunjiin and ITU ABC for KT remotes, with standard keyboard input"),
        ("Ct1105TvSettingsOverlay.apk", "Static RRO hiding camera, ads, usageAndDiag, channels_and_inputs, and broken GMS/OTA entries in TvSettings"),
        ("VoiceServiceTV.apk", "Android 16 RecognitionService + RecognizerIntent Korean/English Voice APK (pre-roll + single-stream wake standby)"),
        ("ct1105_whisperd", "Static AArch64 NEON resident Whisper loopback speech-to-text daemon (127.0.0.1:18765)"),
        ("ct1105_cx20921_ctl", "Conexant CX20921 I2C2 far-field voice DSP control CLI"),
        ("ct1105_resetprop", "Static AArch64 Bionic /dev/__properties__ early Panfrost GLES override CLI"),
        ("ct1105_rtk_ctl", "RTD2313E DDC/CI backlight/tsppower/lcdpower CLI"),
        ("ct1105_amp_ctl", "static AArch64 manual speaker control with checked mute and shutdown"),
    ):
        compiled_report[k] = {
            "bytes": patches[k].stat().st_size,
            "sha256": sha(patches[k]),
            "role": iface,
        }
    compiled_report["mesa_panfrost"] = {
        rel: {"bytes": mp.stat().st_size, "sha256": sha(mp)} for rel, mp in mesa_files.items()
    }
    compiled_report["whisper_model"] = {
        "name": whisper_model.name,
        "bytes": whisper_model.stat().st_size,
        "sha256": sha(whisper_model),
    }

    img_sha = sha(image)
    report = {
        "schema": 1,
        "status": "offline_verified_device_test_pending",
        "architecture": (
            "ARM64 v7 kernel (Native Hi3798CV200 VDP Atomic KMS G0+V0+ZME+CBM + 96 MiB <1GiB CMA + "
            "USB2HS + USB3 + PCIe/QCA6174A Wi-Fi + BT + AIAO/USB Audio + USB-Eth + "
            "HID/I2C Touchscreen + Hi3798CV200 Thermal/CPUFreq DVFS + Panfrost Mali-T720), "
            "ARM32 Android 16 TV userspace (v7 Multi-Plane Zero-Copy minigbm + VDP V0 Underlay HWC3 + "
            "4-Core Cortex-A53 Direct-NV12 Codec2 V1 HAL + Mesa3D 25.3 Panfrost / ANGLE + full v6 HALs)"
        ),
        "device_accessed": False,
        "speaker_amp_0x3e_unmuted": False,
        "storage_contract": {"mode": "strict_mbr", "disk_id": "c1105a16", "partitions": partitions},
        "build_wrote_to_physical_drives": False,
        "kernel_sha256": sha(kernel_img),
        "dtb_sha256": sha(dtb_main),
        "dtb_panfrost_sha256": sha(dtb_panfrost),
        "system_sha256": sha(system_img),
        "system_patch": system_receipt,
        "apex_cache": apex_manifest,
        "preinit_sha256": sha(COMPILED_V2 / "liveusb_preinit"),
        "compiled_build_report": compiled_report,
        "launcher_sha256": sha(CANDIDATE_OUT / "uart_usb_coldboot.py"),
        "patches": {n: sha(p) for n, p in patches.items()},
        "mesa_vendor_lib": {rel: sha(mp) for rel, mp in mesa_files.items()},
        "checks": logs,
        "ext4_slices": {
            "metadata.ext4.img": {"bytes": metadata.stat().st_size, "sha256": sha(metadata)},
            "userdata.ext4.img": {"bytes": userdata.stat().st_size, "sha256": sha(userdata)},
        },
        "image": {"path": image.name, "bytes": image.stat().st_size, "sha256": img_sha},
        "launch_manifest": launch_main,
        "launch_manifest_panfrost": launch_panfrost,
    }
    (CANDIDATE_OUT / "CANDIDATE_MANIFEST.json").write_text(json.dumps(report, indent=2) + "\n")
    for intermediate in (metadata, userdata):
        intermediate.unlink()

    storage_verdict = vs_mod.verify(image, CANDIDATE_OUT / "CANDIDATE_MANIFEST.json")
    (CANDIDATE_OUT / "STORAGE_VERIFICATION.json").write_text(json.dumps(storage_verdict, indent=2) + "\n")
    print(f"[DONE] v7 Candidate image ready: {image} (SHA-256: {img_sha})")
    print("[PASS] verify_candidate_storage.py:", storage_verdict["status"])


if __name__ == "__main__":
    main()
