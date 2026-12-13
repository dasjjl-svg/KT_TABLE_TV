import argparse
import datetime
import hashlib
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
import uuid
import zlib

import dumpvars
import offline_build
import verify_platform_app as app


MAX_IMAGE_BYTES = 800 * 1024**2
RELATIVE_IMAGE = "target/product/ct1105_sb_android16/system.img"
SPARSE_MAGIC = 0xED26FF3A
CHUNK_RAW, CHUNK_FILL, CHUNK_SKIP, CHUNK_CRC = 0xCAC1, 0xCAC2, 0xCAC3, 0xCAC4
BUFFER_BYTES = 1024 * 1024


GUEST_FILES = r'''
import hashlib,json,os,pathlib,re,stat,sys
def open_image(base, relative, maximum):
    path=pathlib.PurePosixPath(base)/relative
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Unexpected image path')
    fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd); fd=child
        image_fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
    finally:
        os.close(fd)
    info=os.fstat(image_fd)
    if not stat.S_ISREG(info.st_mode) or not 2048 <= info.st_size <= maximum:
        os.close(image_fd)
        raise ValueError('System image must be a bounded regular file')
    return os.fdopen(image_fd,'rb'),info
def identity(info):
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
def checksum(stream, expected_info, maximum, export=False):
    h=hashlib.sha256(); count=0
    for raw in iter(lambda:stream.read(1024*1024),b''):
        count+=len(raw)
        if count > maximum or count > expected_info.st_size:
            raise ValueError('System image grew during reading')
        h.update(raw)
        if export: sys.stdout.buffer.write(raw)
    if count != expected_info.st_size or identity(os.fstat(stream.fileno())) != identity(expected_info):
        raise ValueError('System image changed during reading')
    return {'bytes':count,'sha256':h.hexdigest()}
'''
GUEST_MAIN = r'''
base,mode=sys.argv[1:3]
if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}/out',base):
    raise ValueError('Unexpected output directory')
stream,info=open_image(base,RELATIVE_IMAGE,MAX_IMAGE_BYTES)
with stream:
    result=checksum(stream,info,MAX_IMAGE_BYTES)
    if mode == 'probe':
        print(json.dumps(dict(result,path=RELATIVE_IMAGE)))
    elif mode == 'export':
        if result != {'sha256':sys.argv[3],'bytes':int(sys.argv[4])}:
            raise ValueError('System image differs from probe')
        stream.seek(0)
        if checksum(stream,info,MAX_IMAGE_BYTES,export=True) != result:
            raise ValueError('System image changed during export')
    else:
        raise ValueError('Unknown image operation')
'''
GUEST_PROGRAM = GUEST_FILES + "\nRELATIVE_IMAGE=" + repr(RELATIVE_IMAGE) + "\nMAX_IMAGE_BYTES=" + str(MAX_IMAGE_BYTES) + "\n" + GUEST_MAIN


def validate_build(record, source, inputs, layout_sha, configuration, compiler, config_sha, compiler_sha):
    if (record.get("status") != "compiled_unverified_candidate" or record.get("target") != "systemimage"
            or type(record.get("exit_code")) is not int or record["exit_code"] != 0
            or record.get("expected_system_image") != "/out/" + RELATIVE_IMAGE):
        raise ValueError("A successful systemimage build with its exact expected image path is required")
    for key in ("platform_compilation_started", "termination_verified", "container_absent", "overlay_unmounted"):
        if record.get(key) is not True:
            raise ValueError("Build is not completed and released: " + key)
    if (record.get("image") != dumpvars.IMAGE or record.get("source_verification") != source
            or source.get("source_lock_sha256") != dumpvars.LOCK_SHA256
            or record.get("overlay_input_sha256") != inputs or not inputs
            or record.get("source_layout_sha256") != layout_sha
            or record.get("configuration_receipt_sha256") != config_sha
            or record.get("compiler_receipt_sha256") != compiler_sha
            or configuration.get("source_verification") != source):
        raise ValueError("Source, image, inputs or configuration/compiler fingerprints changed")
    offline_build.validate_prerequisites(configuration, compiler, inputs)
    app.validate_host_tool_overlay(record)
    base = offline_build.reusable_guest_directory(record, inputs, layout_sha,
                                                  record.get("host_tool_overlay_sha256"),
                                                  record.get('native_graph_frontend_sha256'))
    if (record.get("container") != offline_build.container_name(base)
            or record.get("firmware_written") is not False or record.get("flash_ready") is not False):
        raise ValueError("Unexpected offline build identity or policy")
    return base


def validate_probe(probe):
    if (not isinstance(probe, dict) or probe.get("path") != RELATIVE_IMAGE
            or type(probe.get("bytes")) is not int or not 2048 <= probe["bytes"] <= MAX_IMAGE_BYTES
            or not re.fullmatch(r"[0-9a-f]{64}", probe.get("sha256", ""))):
        raise ValueError("Unexpected system image probe")
    return {key: probe[key] for key in ("bytes", "sha256")}


def exact_read(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise ValueError("Truncated Android sparse image")
    return data


def expand_sparse(source, destination):
    before = app.file_record(source, MAX_IMAGE_BYTES)
    with source.open("rb") as stream:
        fields = struct.unpack("<IHHHHIIII", exact_read(stream, 28))
        magic, major, minor, header_size, chunk_header_size, block_size, blocks, chunks, image_crc = fields
        if (magic != SPARSE_MAGIC or major != 1 or not 28 <= header_size <= 4096
                or not 12 <= chunk_header_size <= 4096 or not 4 <= block_size <= 65536
                or block_size % 4 or not 0 < blocks * block_size <= MAX_IMAGE_BYTES
                or not 1 <= chunks <= min(1000000, before["bytes"] // chunk_header_size)):
            raise ValueError("Unsupported or oversized Android sparse header")
        exact_read(stream, header_size - 28)
        total_output, crc, crc_chunks = 0, 0, 0
        kinds = {"raw": 0, "fill": 0, "dont_care": 0, "crc32": 0}
        with destination.open("xb") as output:
            for _ in range(chunks):
                kind, reserved, chunk_blocks, total_size = struct.unpack("<HHII", exact_read(stream, 12))
                exact_read(stream, chunk_header_size - 12)
                length = chunk_blocks * block_size
                if reserved != 0 or total_size < chunk_header_size or total_output + length > blocks * block_size:
                    raise ValueError("Invalid Android sparse chunk bounds")
                if kind == CHUNK_CRC:
                    if chunk_blocks != 0 or total_size != chunk_header_size + 4:
                        raise ValueError("Invalid sparse CRC chunk")
                    if struct.unpack("<I", exact_read(stream, 4))[0] != crc:
                        raise ValueError("Sparse chunk CRC32 mismatch")
                    crc_chunks += 1
                    kinds["crc32"] += 1
                    continue
                if length == 0:
                    raise ValueError("Empty sparse data chunk")
                if kind == CHUNK_RAW:
                    if total_size != chunk_header_size + length:
                        raise ValueError("Sparse RAW chunk size mismatch")
                    kinds["raw"] += 1
                    left = length
                    while left:
                        raw = exact_read(stream, min(BUFFER_BYTES, left))
                        output.write(raw)
                        crc = zlib.crc32(raw, crc)
                        left -= len(raw)
                elif kind in (CHUNK_FILL, CHUNK_SKIP):
                    expected = chunk_header_size + (4 if kind == CHUNK_FILL else 0)
                    if total_size != expected:
                        raise ValueError("Sparse FILL/DONT_CARE chunk size mismatch")
                    pattern = exact_read(stream, 4) if kind == CHUNK_FILL else bytes(4)
                    kinds["fill" if kind == CHUNK_FILL else "dont_care"] += 1
                    repeated = pattern * (BUFFER_BYTES // 4)
                    left = length
                    while left:
                        raw = repeated[:min(len(repeated), left)]
                        if kind == CHUNK_SKIP:
                            output.seek(len(raw), os.SEEK_CUR)
                        else:
                            output.write(raw)
                        crc = zlib.crc32(raw, crc)
                        left -= len(raw)
                else:
                    raise ValueError("Unknown Android sparse chunk type")
                total_output += length
            if total_output != blocks * block_size or stream.read(1):
                raise ValueError("Sparse block count mismatch or trailing bytes")
            if image_crc and crc != image_crc:
                raise ValueError("Sparse header CRC32 mismatch")
            output.truncate(total_output)
    if app.file_record(source, MAX_IMAGE_BYTES) != before:
        raise ValueError("Sparse input changed during expansion")
    raw = app.file_record(destination, MAX_IMAGE_BYTES)
    return {"format": "android_sparse", "major": major, "minor": minor,
            "block_size": block_size, "block_count": blocks, "expanded_bytes": total_output,
            "chunk_counts": kinds, "crc32": f"{crc:08x}", "header_crc_present": image_crc != 0,
            "verified_crc_chunks": crc_chunks, "dont_care_materialized_as": "zero-filled file holes",
            "raw": raw}


def ext4_identity(path):
    image = app.file_record(path, MAX_IMAGE_BYTES)
    with path.open("rb") as stream:
        stream.seek(1024)
        block = exact_read(stream, 1024)
    if block[56:58] != b"\x53\xef":
        raise ValueError("ext4 superblock magic missing")
    count, log_size = struct.unpack_from("<I", block, 4)[0], struct.unpack_from("<I", block, 24)[0]
    compat, incompat, ro_compat = struct.unpack_from("<III", block, 92)
    state = struct.unpack_from("<H", block, 58)[0]
    if log_size not in (0, 1, 2) or not incompat & 0x40:
        raise ValueError("Expected ext4 extents and 1/2/4KiB blocks")
    if not state & 1 or state & 2 or incompat & 0x4:
        raise ValueError("Filesystem is not clean or requires journal recovery")
    if incompat & 0x80:
        count |= struct.unpack_from("<I", block, 336)[0] << 32
    size = (1024 << log_size) * count
    if not 2048 <= size <= image["bytes"] <= MAX_IMAGE_BYTES:
        raise ValueError("ext4 geometry exceeds image or 800MiB limit")
    journal_inode, journal_device = struct.unpack_from("<II", block, 224)
    if journal_device or any(block[208:224]) or incompat & 0x8 or (compat & 0x4 and not journal_inode):
        raise ValueError("External journal or journal-device images are not permitted")
    return {"block_size": 1024 << log_size, "block_count": count, "filesystem_bytes": size,
            "image_bytes": image["bytes"], "uninterpreted_trailing_bytes": image["bytes"] - size,
            "feature_compat": compat, "feature_incompat": incompat, "feature_ro_compat": ro_compat,
            "filesystem_state": state,
            "journal_inode": journal_inode, "external_journal": False,
            "uuid": str(uuid.UUID(bytes=block[104:120]))}


def e2fsck_path(requested=None):
    found = requested or shutil.which("e2fsck") or "/opt/homebrew/opt/e2fsprogs/sbin/e2fsck"
    path = Path(found).expanduser().resolve(strict=True)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("A local e2fsck executable is required; no installation is performed")
    return path


def verify_raw_ext4(image, log, e2fsck):
    before = app.file_record(image, MAX_IMAGE_BYTES)
    geometry = ext4_identity(image)
    tool = e2fsck_path(e2fsck)
    tool_before = app.file_record(tool)
    environment = dict(os.environ, LC_ALL="C", LANG="C", E2FSCK_CONFIG="/dev/null")
    version = subprocess.run([str(tool), "-V"], text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, env=environment, timeout=20)
    if version.returncode != 0:
        raise ValueError("Could not determine e2fsck version")
    with log.open("xb") as stream:
        result = subprocess.run([str(tool), "-f", "-n", "-E", "nodiscard,no_optimize_extents", str(image)],
                                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                env=environment, timeout=600)
    after = app.file_record(image, MAX_IMAGE_BYTES)
    if before != after:
        raise ValueError("Image changed during read-only filesystem verification")
    if app.file_record(tool) != tool_before:
        raise ValueError("e2fsck executable changed during verification")
    if result.returncode != 0:
        raise ValueError("Read-only e2fsck rejected the filesystem (exit " + str(result.returncode) + ")")
    return {"raw": before, "ext4": geometry, "readonly_e2fsck_exit_code": result.returncode,
            "e2fsck": {"path": str(tool), **tool_before, "version": version.stdout.strip()},
            "e2fsck_log": str(log), "image_unchanged_after_check": True}


def validate_image(image, raw_candidate, log, e2fsck):
    original = app.file_record(image, MAX_IMAGE_BYTES)
    with image.open("rb") as stream:
        magic = stream.read(4)
    if magic == struct.pack("<I", SPARSE_MAGIC):
        encoding = expand_sparse(image, raw_candidate)
        raw = raw_candidate
    else:
        encoding = {"format": "raw_ext4", "expanded_bytes": original["bytes"]}
        raw = image
    checked = verify_raw_ext4(raw, log, e2fsck)
    if encoding.get("raw", checked["raw"]) != checked["raw"]:
        raise ValueError("Expanded raw image changed before filesystem check")
    if app.file_record(image, MAX_IMAGE_BYTES) != original:
        raise ValueError("Original system image changed during validation")
    return {"original": original, "encoding": encoding, **checked,
            "partition_size_cap_bytes": MAX_IMAGE_BYTES,
            "filesystem_integrity_verified": True, "system_payload_inventory_verified": False,
            "AVB_or_manufacturer_signature_verified": False, "bootable_image_claimed": False}


def collect_image(base, destination, selected):
    expected = validate_probe(selected)
    with destination.open("xb") as output:
        result = subprocess.run([sys.executable, str(dumpvars.LIMA), "shell", "ctpie", "python3", "-c",
                                 GUEST_PROGRAM, base + "/out", "export", expected["sha256"], str(expected["bytes"])],
                                stdout=output, stderr=subprocess.PIPE, timeout=600)
    if result.returncode:
        raise RuntimeError("Guest image export failed: " + result.stderr.decode(errors="replace")[-3000:])
    if app.file_record(destination, MAX_IMAGE_BYTES) != expected:
        raise ValueError("Exported system image does not match guest SHA256")


def publish(candidate, target):
    expected = app.file_record(candidate, MAX_IMAGE_BYTES)
    try:
        os.link(candidate, target)
    except FileExistsError:
        if app.file_record(target, MAX_IMAGE_BYTES) != expected:
            raise ValueError("Existing system artifact differs; both files are preserved") from None
    if app.file_record(target, MAX_IMAGE_BYTES) != expected:
        raise ValueError("Published system artifact checksum mismatch")
    candidate.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-receipt", type=Path, required=True)
    parser.add_argument("--configuration-receipt", type=Path, required=True)
    parser.add_argument("--compiler-receipt", type=Path,
                        default=dumpvars.ROOT / "runtime/lineage-23.2/host/compiler-smoke.json")
    parser.add_argument("--e2fsck", type=Path)
    parser.add_argument("--collect", action="store_true")
    args = parser.parse_args(argv)
    os.umask(0o077)
    run = app.run_directory(args.build_receipt)
    artifacts = run / "artifacts"
    artifacts.mkdir(mode=0o700, exist_ok=True)
    if artifacts.resolve() != artifacts or artifacts.is_symlink():
        raise ValueError("Artifacts directory must not be a symlink")
    name = "system-verification-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    receipt = artifacts / (name + ".json")
    record = {"status": "checking", "scope": "Offline system.img format and filesystem verification only",
              "device_access": False, "firmware_written": False, "flash_ready": False,
              "device_boot_verified": False, "system_payload_inventory_verified": False}
    output_lock, returncode = None, 1
    try:
        build, build_sha = app.load_json(args.build_receipt)
        config, config_sha = app.load_json(args.configuration_receipt)
        compiler, compiler_sha = app.load_json(args.compiler_receipt)
        with tempfile.TemporaryDirectory(prefix=".verify-system-inputs-", dir=run) as temporary:
            inputs = dumpvars.package_inputs(Path(temporary) / "overlay-inputs.tar")
        source = dumpvars.source_gate()
        layout = dumpvars.source_mount_plan()
        base = validate_build(build, source, inputs, layout["sha256"], config, compiler, config_sha, compiler_sha)
        board = (dumpvars.TARGET / "device/kaon/ct1105_sb_android16/BoardConfig.mk").read_text()
        if re.findall(r"^BOARD_SYSTEMIMAGE_PARTITION_SIZE\s*:=\s*([0-9]+)\s*$", board, re.M) != [str(MAX_IMAGE_BYTES)]:
            raise ValueError("Product system partition size differs from the verifier's 800MiB bound")
        tool = e2fsck_path(args.e2fsck)
        record.update(build_receipt=str(args.build_receipt.absolute()), build_receipt_sha256=build_sha,
                      configuration_receipt_sha256=config_sha, compiler_receipt_sha256=compiler_sha,
                      source_verification=source, overlay_input_sha256=inputs, source_layout_sha256=layout["sha256"],
                      image=build["image"], guest_output=base + "/out", expected_relative_image=RELATIVE_IMAGE,
                      host_tool_overlay=build.get("host_tool_overlay"),
                      host_tool_overlay_sha256=build.get("host_tool_overlay_sha256"),
                      native_graph_frontend=build.get('native_graph_frontend'),
                      native_graph_frontend_sha256=build.get('native_graph_frontend_sha256'),
                      host_execution_sha256=build.get('host_execution_sha256'),
                      native_overlay_local_verification=app.native_graph.verify_local_execution(run, build, dumpvars.SOURCE),
                      host_overlay_local_verification=app.verify_host_overlay_inputs(build))
        if not args.collect:
            record["status"], returncode = "ready_for_collection", 0
        else:
            if shutil.disk_usage(artifacts).free < 2 * MAX_IMAGE_BYTES + 256 * 1024**2:
                raise ValueError("Insufficient room to preserve original and expanded system images")
            output_lock = offline_build.acquire_output_lock(base)
            offline_build.require_unused_guest_directory(base, build["container"])
            record["live_container_absence_and_unmounted_output_verified"] = True
            record["host_overlay_guest_verification"] = app.verify_guest_host_overlay(base, build)
            record['native_overlay_guest_verification'] = app.verify_guest_native_overlay(base, build)
            probe = json.loads(dumpvars.guest("python3", "-c", GUEST_PROGRAM, base + "/out", "probe", timeout=300).stdout)
            expected = validate_probe(probe)
            record["guest_image"] = probe
            candidate = artifacts / (name + ".candidate.img")
            raw_candidate = artifacts / (name + ".raw.img")
            record.update(candidate=str(candidate), expanded_candidate=str(raw_candidate))
            collect_image(base, candidate, probe)
            checked = validate_image(candidate, raw_candidate, artifacts / (name + ".e2fsck.txt"), tool)
            if checked["original"] != expected or app.load_json(args.build_receipt)[1] != build_sha:
                raise ValueError("Image or build receipt changed during collection")
            final = artifacts / "system.img"
            if checked["encoding"]["format"] == "android_sparse":
                publish(raw_candidate, artifacts / "system.raw.img")
                record["raw_image"] = str(artifacts / "system.raw.img")
            else:
                record["raw_image"] = str(final)
            publish(candidate, final)
            record.update(status="system_image_filesystem_verified", system_image=str(final),
                          image_verification=checked, candidate=None, expanded_candidate=None)
            returncode = 0
    except Exception as error:
        record.update(status="verification_failed", reason=str(error))
    finally:
        if output_lock is not None:
            output_lock.close()
        record["finished_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with receipt.open("x") as stream:
            json.dump(record, stream, indent=2)
            stream.write("\n")
    print(json.dumps({"status": record["status"], "receipt": str(receipt), "reason": record.get("reason")}))
    return returncode


if __name__ == "__main__":
    raise SystemExit(main())
