#!/usr/bin/env python3
"""Compile freestanding AArch64 liveusb_preinit (+ preinit-v2-overlay.bin) and drm_prime_crtc.

Works natively on:
  - macOS (Mac mini): uses pinned Android NDK r30 clang + ld.lld + llvm-strip on ${WORKSPACE_ROOT}/...
  - Windows: uses WSL2 'ct1105' ACK clang + ld.lld + llvm-strip
  - Linux: uses clang/aarch64-linux-gnu-gcc

Modes:
  --verify-only (default): compiles into a temporary staging directory and verifies ELF64 AArch64
                           static linkage + 4B-aligned CPIO+BOOTCONFIG overlay without touching live files.
  --write                : writes compiled binaries into init_first_stage/liveusb_preinit,
                           live-usb-bundle/preinit-v2-overlay.bin, and display-patches/drm_prime_crtc.
  --out-dir NEW_DIRECTORY : saves a candidate and build-report.json without changing live artifacts.
  --display-via-init      : with --out-dir, delegates display work to patched Android init and
                           includes display_prepare.sh; the USB alias helper does not run display startup.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]

PREINIT_SRC = HERE / "liveusb_preinit.c"
DISPLAY_SCRIPT = HERE / "display_startup.sh"
DISPLAY_PREPARE = HERE / "display_prepare.sh"
BIND_RO_SRC = HERE / "bind_ro.c"
PREINIT_OUT = ROOT / "runtime/lineage-23.2/kernel/ct1105-sb-bringup/init_first_stage/liveusb_preinit"
OVERLAY_OUT = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/live-usb-bundle/preinit-v2-overlay.bin"

DRM_PRIME_SRC = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/live-usb-bundle/display-patches/drm_prime_crtc.c"
DRM_PRIME_OUT = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/live-usb-bundle/display-patches/drm_prime_crtc"
BIND_RO_OUT = DRM_PRIME_OUT.with_name("bind_ro")

MAC_NDK_BIN = ROOT / "hardware/tooling/android/android-ndk-r30/toolchains/llvm/prebuilt/darwin-x86_64/bin"
MAC_NDK_SYSROOT_INC = ROOT / "hardware/tooling/android/android-ndk-r30/toolchains/llvm/prebuilt/darwin-x86_64/sysroot/usr/include"
WSL_CLANG_BIN = "/home/user/ct1105/ack/prebuilts/clang/host/linux-x86/clang-r536225/bin"
WSL_ACK_UAPI = "/home/user/ct1105/ack/common/include/uapi"

BOOTCONFIG_MAGIC = b"#BOOTCONFIG\n"
LIVEUSB_BOOTCONFIG = (
    'androidboot.hardware = "bigfish"\n'
    'androidboot.fstab_suffix = "bigfish_liveusb"\n'
    'androidboot.boot_devices = "soc@f0000000/f9880000.usb,soc@f0000000/f9890000.usb,'
    'soc@f0000000/f98a0000.usb,soc@f0000000/f98b0000.usb"\n'
    'androidboot.selinux = "permissive"\n'
    'androidboot.verifiedbootstate = "orange"\n'
    'androidboot.serialno = "EXAMPLE0001"\n'
    'androidboot.audio.tinyalsa.ignore_output = "false"\n'
    'androidboot.audio.tinyalsa.simulate_input = "false"\n'
)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def win_to_wsl(p: Path) -> str:
    s = p.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def verify_static_aarch64(raw: bytes):
    if len(raw) < 64 or raw[:6] != b"\x7fELF\x02\x01":
        raise ValueError("expected little-endian ELF64")
    if struct.unpack_from("<HH", raw, 16) != (2, 183):
        raise ValueError("expected static ET_EXEC EM_AARCH64")
    phoff = struct.unpack_from("<Q", raw, 32)[0]
    phsize, phnum = struct.unpack_from("<HH", raw, 54)
    if phsize != 56 or phnum == 0 or phoff + phsize * phnum > len(raw):
        raise ValueError("invalid ELF program headers")
    for i in range(phnum):
        if struct.unpack_from("<I", raw, phoff + i * phsize)[0] in (2, 3):
            raise ValueError("freestanding binary contains PT_DYNAMIC or PT_INTERP")


def write_display_header(directory: Path, display_via_init: bool = False):
    script = DISPLAY_SCRIPT.read_text(encoding="utf-8")
    if "\r" in script:
        raise ValueError("display script must use LF")
    header = directory / "display_startup_embedded.h"
    header.write_text(f"#define CT1105_DISPLAY_VIA_INIT {int(display_via_init)}\n" +
                      "static const char ct1105_display_startup[] =\n" +
                      "\n".join(json.dumps(line) for line in script.splitlines(keepends=True)) +
                      ";\n", encoding="utf-8")
    return header


def compile_freestanding_aarch64(src: Path, dst: Path, need_uapi: bool = False, include_dir: Path | None = None):
    flags = [
        "-Oz", "-nostdlib", "-static", "-fno-PIE",
        "-fno-stack-protector", "-fno-asynchronous-unwind-tables",
        "-ffreestanding", "-Wl,--build-id=none,-e,_start",
    ]
    if sys.platform == "darwin":
        clang = MAC_NDK_BIN / "clang"
        strip = MAC_NDK_BIN / "llvm-strip"
        assert clang.is_file(), f"Missing Mac NDK clang: {clang}"
        cmd = [str(clang), "--target=aarch64-linux-android29", "-fuse-ld=lld", *flags]
        if include_dir:
            cmd.append(f"-I{include_dir}")
        if need_uapi:
            cmd.extend([f"-I{MAC_NDK_SYSROOT_INC}", f"-I{MAC_NDK_SYSROOT_INC / 'drm'}"])
        cmd.extend([str(src), "-o", str(dst)])
        subprocess.run(cmd, check=True)
        subprocess.run([str(strip), "--strip-all", str(dst)], check=True)
    elif os.name == "nt":
        src_w = win_to_wsl(src)
        dst_w = win_to_wsl(dst)
        inc = f"-I{WSL_ACK_UAPI}" if need_uapi else ""
        if include_dir:
            inc += " -I" + "'" + win_to_wsl(include_dir).replace("'", "'\\''") + "'"
        sh = (
            f"set -euo pipefail; "
            f"{WSL_CLANG_BIN}/clang --target=aarch64-linux-gnu -fuse-ld=lld {' '.join(flags)} {inc} "
            f"'{src_w}' -o '{dst_w}'; "
            f"{WSL_CLANG_BIN}/llvm-strip --strip-all '{dst_w}'"
        )
        subprocess.run(["wsl", "-d", "ct1105", "-e", "bash", "-lc", sh], check=True)
    else:
        clang = shutil.which("clang") or f"{WSL_CLANG_BIN}/clang"
        strip = shutil.which("llvm-strip") or f"{WSL_CLANG_BIN}/llvm-strip"
        cmd = [clang, "--target=aarch64-linux-gnu", "-fuse-ld=lld", *flags]
        if include_dir:
            cmd.append(f"-I{include_dir}")
        if need_uapi and Path(WSL_ACK_UAPI).is_dir():
            cmd.append(f"-I{WSL_ACK_UAPI}")
        cmd.extend([str(src), "-o", str(dst)])
        subprocess.run(cmd, check=True)
        subprocess.run([strip, "--strip-all", str(dst)], check=True)

    raw = dst.read_bytes()
    verify_static_aarch64(raw)
    return raw


def build_overlay_blob(preinit_bytes: bytes) -> bytes:
    """Build 4-byte-aligned CPIO.gz (/init = preinit_bytes) + #BOOTCONFIG trailer."""
    cpio = bytearray()
    name = b"init\x00"
    mode = stat.S_IFREG | 0o755
    cpio.extend(
        f"070701{1:08x}{mode:08x}{0:08x}{0:08x}{1:08x}{0:08x}"
        f"{len(preinit_bytes):08x}{0:08x}{0:08x}{0:08x}{0:08x}{len(name):08x}{0:08x}".encode("ascii")
    )
    cpio.extend(name)
    while len(cpio) % 4:
        cpio.append(0)
    cpio.extend(preinit_bytes)
    while len(cpio) % 4:
        cpio.append(0)
    tr = b"TRAILER!!!\x00"
    cpio.extend(
        f"070701{0:08x}{0:08x}{0:08x}{0:08x}{1:08x}{0:08x}"
        f"{0:08x}{0:08x}{0:08x}{0:08x}{0:08x}{len(tr):08x}{0:08x}".encode("ascii")
    )
    cpio.extend(tr)
    while len(cpio) % 4:
        cpio.append(0)

    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=9, mtime=0) as gz:
        gz.write(cpio)
    gz_bytes = buf.getvalue()
    gz_pad = gz_bytes + b"\x00" * ((4 - len(gz_bytes) % 4) % 4)

    bc = LIVEUSB_BOOTCONFIG.encode("utf-8")
    bc_pad_len = (len(bc) + 1 + 3) & ~3
    bc_padded = bc + b"\x00" * (bc_pad_len - len(bc))
    csum = sum(bc_padded) & 0xFFFFFFFF
    out = gz_pad + bc_padded + struct.pack("<II", len(bc_padded), csum) + BOOTCONFIG_MAGIC
    assert len(out) % 4 == 0

    # Self-verify gzip + bootconfig roundtrip
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    decomp = dec.decompress(out) + dec.flush()
    assert dec.eof and b"TRAILER!!!" in decomp and out.endswith(BOOTCONFIG_MAGIC)
    return out


def main():
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="Write compiled outputs to live bundle paths")
    mode.add_argument("--verify-only", action="store_true", help="Compile and verify in temporary storage (default)")
    mode.add_argument("--out-dir", type=Path, help="Write candidate outputs to a new directory")
    ap.add_argument("--display-via-init", action="store_true",
                    help="Delegate display preparation to the patched Android init rc; requires --out-dir")
    args = ap.parse_args()
    if args.display_via_init and not args.out_dir:
        ap.error("--display-via-init requires --out-dir; live artifacts are never replaced")
    if args.out_dir and (args.out_dir.exists() or args.out_dir.is_symlink()):
        ap.error("--out-dir must not already exist; existing evidence is never replaced")

    with tempfile.TemporaryDirectory(prefix="ct1105-preinit-") as tmp:
        t = Path(tmp)
        preinit_bin = t / "liveusb_preinit"
        drm_bin = t / "drm_prime_crtc"
        bind_bin = t / "bind_ro"
        write_display_header(t, args.display_via_init)
        preinit_bytes = compile_freestanding_aarch64(PREINIT_SRC, preinit_bin, need_uapi=False, include_dir=t)
        drm_bytes = compile_freestanding_aarch64(DRM_PRIME_SRC, drm_bin, need_uapi=True)
        bind_bytes = compile_freestanding_aarch64(BIND_RO_SRC, bind_bin)
        overlay_bytes = build_overlay_blob(preinit_bytes)

        if args.write:
            PREINIT_OUT.parent.mkdir(parents=True, exist_ok=True)
            PREINIT_OUT.write_bytes(preinit_bytes)
            PREINIT_OUT.chmod(0o755)
            OVERLAY_OUT.write_bytes(overlay_bytes)
            DRM_PRIME_OUT.write_bytes(drm_bytes)
            DRM_PRIME_OUT.chmod(0o755)
            BIND_RO_OUT.write_bytes(bind_bytes)
            BIND_RO_OUT.chmod(0o755)

        report = {
            "status": "candidate_written" if args.out_dir else ("written" if args.write else "verified_only"),
            "host_platform": sys.platform,
            "display_mode": "android_init" if args.display_via_init else "preinit_helper",
            "media_mode": "candidate_mbr_only" if args.display_via_init else "legacy_usb_fallback",
            "liveusb_preinit": {"bytes": len(preinit_bytes), "sha256": sha256_bytes(preinit_bytes)},
            "preinit_v2_overlay": {"bytes": len(overlay_bytes), "sha256": sha256_bytes(overlay_bytes), "aligned_4b": len(overlay_bytes) % 4 == 0},
            "drm_prime_crtc": {"bytes": len(drm_bytes), "sha256": sha256_bytes(drm_bytes)},
            "bind_ro": {"bytes": len(bind_bytes), "sha256": sha256_bytes(bind_bytes)},
            "source_inputs": {str(p.relative_to(ROOT)): sha256_bytes(p.read_bytes())
                              for p in (PREINIT_SRC, DISPLAY_SCRIPT, DISPLAY_PREPARE, BIND_RO_SRC, DRM_PRIME_SRC, Path(__file__))},
        }
        if args.display_via_init:
            prepare = DISPLAY_PREPARE.read_bytes()
            report["display_prepare"] = {"bytes": len(prepare), "sha256": sha256_bytes(prepare)}
        if args.out_dir:
            args.out_dir.mkdir(parents=True, exist_ok=False)
            for name, data in (("liveusb_preinit", preinit_bytes), ("preinit-v2-overlay.bin", overlay_bytes),
                               ("drm_prime_crtc", drm_bytes), ("bind_ro", bind_bytes)):
                p = args.out_dir / name
                p.write_bytes(data)
                p.chmod(0o755 if name != "preinit-v2-overlay.bin" else 0o644)
            if args.display_via_init:
                (args.out_dir / "display_prepare.sh").write_bytes(prepare)
                (args.out_dir / "display_prepare.sh").chmod(0o755)
            (args.out_dir / "build-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
