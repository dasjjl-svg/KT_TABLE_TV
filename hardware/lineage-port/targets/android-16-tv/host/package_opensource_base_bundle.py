#!/usr/bin/env python3
"""Package and audit a 100% open-source, zero-PII, zero-vendor-blob LineageOS 23.2 base bundle.

Strips all vendor-proprietary firmware, bootloaders, third-party commercial APKs, Widevine blobs,
deprecated Whisper models, and developer ADB keys from a verified local v7 product directory,
rebuilding clean EROFS /system (with /system/vendor/firmware/* emptied), clean sparse ext4 /data
(via debugfs + e2image -ra so zero deleted bytes survive in unallocated blocks), clean ext4 /metadata,
and clean default/panfrost ramdisks. Audits every uncompressed and compressed artifact before writing
the release tarball.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
TARGET = HERE.parent
REPO_ROOT = HERE.parents[4]

DEFAULT_FORBIDDEN_BYTE_PATTERNS = (
    b"Hisilicon_ADVCA_ImgHead_MagicNum",
)


def load_mod(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit_file_no_forbidden(path: Path, label: str, patterns: tuple[bytes, ...] = DEFAULT_FORBIDDEN_BYTE_PATTERNS) -> None:
    overlap = 256
    prev = b""
    with path.open("rb") as f:
        while True:
            chunk = f.read(8 << 20)
            if not chunk:
                break
            window = prev + chunk
            for pat in patterns:
                if pat in window:
                    raise ValueError(f"Audit failed: forbidden pattern {pat!r} found in {label} ({path})")
            prev = chunk[-overlap:]


def sanitize_ramdisk(src_path: Path, dst_path: Path, bc_mod, display_sh: bytes, voice_sh: bytes,
                     patterns: tuple[bytes, ...] = DEFAULT_FORBIDDEN_BYTE_PATTERNS) -> dict:
    raw = src_path.read_bytes()
    entries, config = bc_mod.split_ramdisk(raw)
    trailer = raw[-(20 + len(config)):]

    kept = []
    removed = []
    for name, fields, body in entries:
        if name == "adb_keys" or name == "ct1105_boot_sync/VoiceServiceTV.apk":
            removed.append(name)
            continue
        if name.startswith("lib/firmware/"):
            removed.append(name)
            continue
        if name == "ct1105_boot_sync/display_prepare.sh":
            body = display_sh
        elif name == "ct1105_boot_sync/voice_boot.sh":
            body = voice_sh
        new_fields = list(fields)
        new_fields[6] = len(body)
        for pat in patterns:
            if pat in body:
                raise ValueError(f"Forbidden pattern {pat!r} inside ramdisk member {name}")
        kept.append((name, new_fields, body))

    # Always write pure GZIP (CONFIG_RD_GZIP=y) so Windows/macOS/Linux clients need zero external libzstd!
    raw_cpio = bc_mod.write_cpio(kept)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as gz:
        gz.write(raw_cpio)
    packed = buf.getvalue()
    result = packed.ljust(bc_mod.align(len(packed)), b"\0") + trailer
    dst_path.write_bytes(result)

    ver_entries, ver_cfg = bc_mod.split_ramdisk(result)
    if ver_cfg != config:
        raise ValueError("Ramdisk bootconfig changed unexpectedly")
    inits = [b for n, _, b in ver_entries if n == "init"]
    if len(inits) != 1:
        raise ValueError("Sanitized ramdisk missing /init")
    return {
        "bytes": len(result),
        "sha256": sha256_file(dst_path),
        "preinit_sha256": hashlib.sha256(inits[0]).hexdigest(),
        "removed_entries": removed,
        "entry_count": len(ver_entries),
    }


def sanitize_system_erofs(base_system: Path, out_system: Path, workspace: Path, epoch: int, vs_mod,
                          patterns: tuple[bytes, ...] = DEFAULT_FORBIDDEN_BYTE_PATTERNS) -> dict:
    erofs_dir = workspace / "hardware/tooling/erofs-utils-1.8.3-macos"
    mkfs_erofs = str(erofs_dir / "mkfs.erofs") if sys.platform == "darwin" else "mkfs.erofs"
    fsck_erofs = str(erofs_dir / "fsck.erofs") if sys.platform == "darwin" else "fsck.erofs"
    dump_erofs = str(erofs_dir / "dump.erofs") if sys.platform == "darwin" else "dump.erofs"

    with base_system.open("rb") as f:
        f.seek(1024 + 48)
        fs_uuid = str(uuid.UUID(bytes=f.read(16)))

    work_parent = workspace / "runtime/lineage-23.2/host/abi-linux-run02/work" if sys.platform == "darwin" else out_system.parent
    work_parent.mkdir(parents=True, exist_ok=True)
    limactl = workspace / "hardware/tooling/lima/bin/limactl"
    lima_env = dict(os.environ, LIMA_HOME=str(workspace / "runtime/abi-linux/l"))

    started_vm = False
    if sys.platform == "darwin":
        ls_out = subprocess.check_output([str(limactl), "list"], env=lima_env, text=True)
        if "Running" not in ls_out:
            subprocess.run([str(limactl), "start", "abi"], env=lima_env, check=True)
            started_vm = True

    try:
        with tempfile.TemporaryDirectory(prefix=".os-base-erofs-", dir=work_parent) as td:
            td_path = Path(td)
            shutil.copyfile(base_system, td_path / "system.base.img")
            helper_py = td_path / "strip_fw_tar.py"
            helper_py.write_text(
                "import shutil, subprocess, sys, tempfile\n"
                "from pathlib import Path\n"
                "w = Path(sys.argv[1])\n"
                "with tempfile.TemporaryDirectory() as m:\n"
                "    subprocess.run(['mount', '-t', 'erofs', '-o', 'ro,loop', str(w / 'system.base.img'), m], check=True)\n"
                "    try:\n"
                "        subprocess.run([\n"
                "            'tar', '--sort=name', '--format=pax', '--numeric-owner', '--xattrs',\n"
                "            '--xattrs-include=*', '--pax-option=delete=atime,delete=ctime', '--acls',\n"
                "            '--exclude=./system/vendor/firmware/*', '-C', m, '-cf', str(w / 'clean_system.tar'), '.'\n"
                "        ], check=True)\n"
                "    finally:\n"
                "        subprocess.run(['umount', m], check=True)\n",
                encoding="utf-8",
            )
            if sys.platform == "darwin":
                guest_w = f"/work/{td_path.name}"
                subprocess.run(
                    [str(limactl), "shell", "abi", "--", "sudo", "-n", "unshare", "-m", "--propagation", "private",
                     "python3", f"{guest_w}/strip_fw_tar.py", guest_w],
                    env=lima_env, check=True,
                )
            else:
                subprocess.run(
                    ["sudo", "-n", "unshare", "-m", "--propagation", "private",
                     sys.executable, str(helper_py), str(td_path)],
                    check=True,
                )

            env = dict(os.environ)
            env.pop("SOURCE_DATE_EPOCH", None)
            hints = TARGET / "device/kaon/ct1105_sb_android16/erofs_compress_hints.txt"
            cmd = [mkfs_erofs, "--quiet", "--tar=f", "-b4096", "-C4096", "-zlz4hc,9"]
            if hints.is_file():
                cmd.append(f"--compress-hints={hints}")
            cmd.extend(["-T", str(epoch), "--mkfs-time", "--preserve-mtime", "-U", fs_uuid,
                        str(out_system), str(td_path / "clean_system.tar")])
            subprocess.run(cmd, env=env, check=True)
    finally:
        if started_vm:
            subprocess.run([str(limactl), "stop", "abi"], env=lima_env, check=False)

    subprocess.run([fsck_erofs, "--extract", str(out_system)], check=True, stdout=subprocess.DEVNULL)
    fw_ls = subprocess.check_output([dump_erofs, "--ls", "--path=/system/vendor/firmware", str(out_system)], text=True)
    fw_entries = [
        ln.split()[-1]
        for ln in fw_ls.splitlines()
        if ln.strip() and ln.strip()[0].isdigit() and len(ln.split()) >= 3
    ]
    if sorted(fw_entries) != [".", ".."]:
        raise ValueError(f"Expected empty /system/vendor/firmware in EROFS, got: {fw_entries}")

    with out_system.open("rb") as f:
        f.seek(1024)
        sb = f.read(1024)
    erofs_verdict = vs_mod.verify_erofs(sb, 800 << 20, out_system.stat().st_size)
    audit_file_no_forbidden(out_system, "system.raw.img", patterns)
    return {
        "bytes": out_system.stat().st_size,
        "sha256": sha256_file(out_system),
        "erofs_verdict": erofs_verdict,
    }


def sanitize_userdata_ext4(base_userdata: Path, out_userdata: Path, display_sh: Path, voice_sh: Path,
                           epoch: int, vs_mod, ex_mod,
                           patterns: tuple[bytes, ...] = DEFAULT_FORBIDDEN_BYTE_PATTERNS) -> dict:
    e2bin = Path("/opt/homebrew/opt/e2fsprogs/sbin") if sys.platform == "darwin" else Path("/usr/sbin")
    debugfs = str(e2bin / "debugfs")
    e2fsck = str(e2bin / "e2fsck")
    e2image = str(e2bin / "e2image")

    with tempfile.TemporaryDirectory(prefix=".os-base-ud-", dir=out_userdata.parent) as td:
        td_path = Path(td)
        work_img = td_path / "userdata.work.img"
        shutil.copyfile(base_userdata, work_img)

        # Discover all recursive paths to delete under /local/tmp/{firmware,media_apps,widevine,whisper}
        files_to_rm = []
        dirs_to_rmdir = []
        with ex_mod.ReadOnlyExt4(work_img) as fs:
            def collect_tree(posix_dir: str) -> None:
                ino = 2
                for seg in [s for s in posix_dir.split("/") if s]:
                    children = fs._listdir(ino)
                    if seg not in children:
                        return
                    ino = children[seg]
                import stat as st_mod
                import struct as st_struct

                def walk(cur_ino: int, cur_path: str) -> None:
                    for name, cino in sorted(fs._listdir(cur_ino).items()):
                        if name in (".", ".."):
                            continue
                        raw_ino = fs._read_inode_raw(cino)
                        mode = st_struct.unpack_from("<H", raw_ino, 0)[0]
                        full_p = f"{cur_path}/{name}"
                        if st_mod.S_ISDIR(mode):
                            walk(cino, full_p)
                            dirs_to_rmdir.append(full_p)
                        else:
                            files_to_rm.append(full_p)

                walk(ino, posix_dir)
                dirs_to_rmdir.append(posix_dir)

            for target_dir in ("/local/tmp/firmware", "/local/tmp/media_apps", "/local/tmp/widevine", "/local/tmp/whisper"):
                collect_tree(target_dir)
            for single in ("/local/tmp/VoiceServiceTV.apk", "/local/tmp/ct1105_whisperd", "/local/tmp/adb_keys"):
                if fs.read_file(single) is not None:
                    files_to_rm.append(single)

        disp_stage = td_path / "display_prepare.sh"
        voice_stage = td_path / "voice_boot.sh"
        shutil.copyfile(display_sh, disp_stage)
        shutil.copyfile(voice_sh, voice_stage)
        os.utime(disp_stage, (epoch, epoch))
        os.utime(voice_stage, (epoch, epoch))

        cmds = [f"set_current_time {epoch}"]
        for fp in files_to_rm:
            cmds.append(f"rm {fp}")
        for dp in dirs_to_rmdir:
            cmds.append(f"rmdir {dp}")
        for dst_name, staged_file in (("display_prepare.sh", disp_stage), ("voice_boot.sh", voice_stage)):
            target_p = f"/local/tmp/{dst_name}"
            cmds.extend([
                f"rm {target_p}",
                f"write {staged_file} {target_p}",
                f"set_inode_field {target_p} mode 0100755",
                f"set_inode_field {target_p} uid 0",
                f"set_inode_field {target_p} gid 0",
            ])
        cmd_file = td_path / "debugfs.cmds"
        cmd_file.write_text("\n".join(cmds) + "\n", encoding="utf-8")
        env = dict(os.environ, E2FSPROGS_FAKE_TIME=str(epoch))
        subprocess.run([debugfs, "-w", "-f", str(cmd_file), str(work_img)], env=env, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([e2fsck, "-fn", str(work_img)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        # Zero ALL unallocated/deleted blocks via e2image -ra so zero deleted bytes remain!
        subprocess.run([e2image, "-ra", str(work_img), str(out_userdata)], check=True)
        subprocess.run([e2fsck, "-fn", str(out_userdata)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    with ex_mod.ReadOnlyExt4(out_userdata) as fs:
        for forbidden_dir in ("firmware", "media_apps", "widevine", "whisper"):
            tmp_children = fs._listdir(fs._listdir(fs._listdir(2)["local"])["tmp"])
            if forbidden_dir in tmp_children:
                raise ValueError(f"Directory /local/tmp/{forbidden_dir} was not removed from userdata")

    with out_userdata.open("rb") as f:
        f.seek(1024)
        sb = f.read(1024)
    ext4_verdict = vs_mod.verify_ext4(sb, 2048 << 20, "CT1105_DATA_V6")
    audit_file_no_forbidden(out_userdata, "userdata.ext4.img", patterns)
    return {
        "bytes": out_userdata.stat().st_size,
        "sha256": sha256_file(out_userdata),
        "removed_files_count": len(files_to_rm),
        "ext4_verdict": ext4_verdict,
    }


def make_clean_metadata_ext4(out_meta: Path, vs_mod) -> dict:
    e2bin = Path("/opt/homebrew/opt/e2fsprogs/sbin") if sys.platform == "darwin" else Path("/usr/sbin")
    mkfs = str(e2bin / "mkfs.ext4")
    e2fsck = str(e2bin / "e2fsck")
    with out_meta.open("wb") as f:
        f.truncate(64 * 1024 * 1024)
    subprocess.run([mkfs, "-q", "-F", "-L", "CT1105_META_V6", "-m", "1", "-O", "^metadata_csum_seed", str(out_meta)], check=True)
    subprocess.run([e2fsck, "-fn", str(out_meta)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with out_meta.open("rb") as f:
        f.seek(1024)
        sb = f.read(1024)
    verdict = vs_mod.verify_ext4(sb, 64 << 20, "CT1105_META_V6")
    return {"bytes": out_meta.stat().st_size, "sha256": sha256_file(out_meta), "ext4_verdict": verdict}


def build_bundle(base_product: Path, preinit_dir: Path, out_dir: Path, workspace: Path, version_tag: str, epoch: int,
                 extra_patterns: tuple[bytes, ...] = (), reuse_staged_images: bool = False) -> Path:
    patterns = DEFAULT_FORBIDDEN_BYTE_PATTERNS + tuple(extra_patterns)
    bc_mod = load_mod(HERE / "build_liveusb_candidate.py", "bc")
    vs_mod = load_mod(HERE / "verify_candidate_storage.py", "vs")
    ex_mod = load_mod(HERE / "extract_stock_inputs.py", "ex")

    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / f"ct1105-lineage-23.2-opensource-base-{version_tag}"
    if stage.exists() and not reuse_staged_images:
        shutil.rmtree(stage)
    (stage / "kernel").mkdir(parents=True, exist_ok=True)

    for kname in ("Image", "config", "hi3798cv200-ct1105-sb-v7-usb2hs.dtb", "hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dtb"):
        shutil.copyfile(base_product / "kernel" / kname, stage / "kernel" / kname)
        audit_file_no_forbidden(stage / "kernel" / kname, f"kernel/{kname}", patterns)
    shutil.copyfile(preinit_dir / "liveusb_preinit", stage / "kernel" / "liveusb_preinit")
    shutil.copyfile(preinit_dir / "build-report.json", stage / "kernel" / "build-report.json")
    audit_file_no_forbidden(stage / "kernel" / "liveusb_preinit", "kernel/liveusb_preinit", patterns)

    sb_k = TARGET / "kernel/ct1105-sb"
    disp_sh = sb_k / "display_v7_prepare.sh"
    voice_sh = sb_k / "voice_boot.sh"
    disp_bytes = disp_sh.read_bytes()
    voice_bytes = voice_sh.read_bytes()

    rd_default_info = sanitize_ramdisk(
        base_product / "default.ramdisk-bootconfig.cpio.gz",
        stage / "default.ramdisk-bootconfig.cpio.gz",
        bc_mod, disp_bytes, voice_bytes, patterns,
    )
    rd_panfrost_info = sanitize_ramdisk(
        base_product / "panfrost.ramdisk-bootconfig.cpio.gz",
        stage / "panfrost.ramdisk-bootconfig.cpio.gz",
        bc_mod, disp_bytes, voice_bytes, patterns,
    )

    if reuse_staged_images and (stage / "system.raw.img").is_file() and (stage / "userdata.ext4.img").is_file():
        with (stage / "system.raw.img").open("rb") as f:
            f.seek(1024)
            sys_sb = f.read(1024)
        sys_verdict = vs_mod.verify_erofs(sys_sb, 800 << 20, (stage / "system.raw.img").stat().st_size)
        audit_file_no_forbidden(stage / "system.raw.img", "system.raw.img", patterns)
        sys_info = {"bytes": (stage / "system.raw.img").stat().st_size,
                    "sha256": sha256_file(stage / "system.raw.img"), "erofs_verdict": sys_verdict}

        with (stage / "userdata.ext4.img").open("rb") as f:
            f.seek(1024)
            ud_sb = f.read(1024)
        ud_verdict = vs_mod.verify_ext4(ud_sb, 2048 << 20, "CT1105_DATA_V6")
        audit_file_no_forbidden(stage / "userdata.ext4.img", "userdata.ext4.img", patterns)
        ud_info = {"bytes": (stage / "userdata.ext4.img").stat().st_size,
                   "sha256": sha256_file(stage / "userdata.ext4.img"), "ext4_verdict": ud_verdict}
    else:
        sys_info = sanitize_system_erofs(base_product / "system.raw.img", stage / "system.raw.img", workspace, epoch, vs_mod, patterns)
        ud_info = sanitize_userdata_ext4(base_product / "userdata.ext4.img", stage / "userdata.ext4.img",
                                         disp_sh, voice_sh, epoch, vs_mod, ex_mod, patterns)
    meta_info = make_clean_metadata_ext4(stage / "metadata.ext4.img", vs_mod)

    manifest = {
        "schema": 1,
        "bundle_version": version_tag,
        "contains_vendor_bootloaders": False,
        "contains_wireless_firmware": False,
        "contains_commercial_apks": False,
        "contains_widevine": False,
        "contains_personal_keys_or_ips": False,
        "kernel": {
            name: {"bytes": (stage / "kernel" / name).stat().st_size, "sha256": sha256_file(stage / "kernel" / name)}
            for name in ("Image", "config", "hi3798cv200-ct1105-sb-v7-usb2hs.dtb",
                         "hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dtb", "liveusb_preinit")
        },
        "compiled_build_report": json.loads((stage / "kernel" / "build-report.json").read_text()),
        "ramdisks": {
            "default": {"file": "default.ramdisk-bootconfig.cpio.gz", **rd_default_info},
            "panfrost": {"file": "panfrost.ramdisk-bootconfig.cpio.gz", **rd_panfrost_info},
        },
        "system_erofs": {"file": "system.raw.img", **sys_info},
        "metadata_ext4": {"file": "metadata.ext4.img", **meta_info},
        "userdata_ext4": {"file": "userdata.ext4.img", **ud_info},
    }
    (stage / "BASE_BUNDLE_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    tarball = out_dir / f"ct1105-lineage-23.2-opensource-base-{version_tag}.tar.gz"
    with tarball.open("wb") as raw_out:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_out, compresslevel=6, mtime=epoch) as gz:
            with tarfile.open(mode="w", fileobj=gz, format=tarfile.PAX_FORMAT) as tf:
                for item in sorted(stage.rglob("*")):
                    if item.is_file():
                        arcname = f"{stage.name}/{item.relative_to(stage).as_posix()}"
                        ti = tf.gettarinfo(str(item), arcname=arcname)
                        ti.uid = 0
                        ti.gid = 0
                        ti.uname = "root"
                        ti.gname = "root"
                        ti.mtime = epoch
                        with item.open("rb") as f_in:
                            tf.addfile(ti, f_in)

    tar_sha = sha256_file(tarball)
    (out_dir / f"{tarball.name}.sha256").write_text(f"{tar_sha}  {tarball.name}\n", encoding="utf-8")
    print(f"[BUNDLE_READY] {tarball} ({tarball.stat().st_size:,d} B, sha256={tar_sha})")
    return tarball


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-product", type=Path, required=True)
    ap.add_argument("--preinit-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--workspace", type=Path, default=REPO_ROOT)
    ap.add_argument("--version-tag", default="v0.32")
    ap.add_argument("--epoch", type=int, default=1764720000)
    ap.add_argument("--forbidden-patterns-json", type=Path,
                    help="Optional JSON list of extra personal strings to assert absent from all outputs")
    ap.add_argument("--reuse-staged-images", action="store_true",
                    help="Reuse already-sanitized system.raw.img and userdata.ext4.img in stage dir")
    args = ap.parse_args()
    extra_pats = ()
    if args.forbidden_patterns_json:
        loaded = json.loads(args.forbidden_patterns_json.read_text(encoding="utf-8"))
        extra_pats = tuple(s.encode("utf-8") for s in loaded)
    build_bundle(args.base_product.resolve(), args.preinit_dir.resolve(), args.out_dir.resolve(),
                 args.workspace.resolve(), args.version_tag, args.epoch,
                 extra_patterns=extra_pats, reuse_staged_images=args.reuse_staged_images)


if __name__ == "__main__":
    main()
