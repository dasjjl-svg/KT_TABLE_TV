import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile

import dumpvars
import graph_memory
import native_graph
import offline_build


ROOT = dumpvars.ROOT
RUNTIME = ROOT / "runtime/lineage-23.2/platform"
TOOLS = ROOT / "hardware/tooling/android/build36"
JAVA = Path("/opt/homebrew/opt/openjdk/bin/java")
MAX_APK_BYTES = 64 * 1024**2
PACKAGE = "org.ct1105.homepanel.tv"
PRODUCT = "target/product/ct1105_sb_android16/"
APK_PATHS = tuple(PRODUCT + part + "/HomePanelTV/HomePanelTV.apk" for part in (
    "product/app", "system/product/app", "system/app", "system/priv-app",
    "product/priv-app", "system_ext/app"))
TOOL_HASHES = {
    "aapt2": "a8844d4089b442b034aed8953deee1893253053c900e03141ae7173e3edd8157",
    "zipalign": "0427144f4a3fd242c5a159e7088637082539ae556bc1d2bbc2032bb775d47cea",
    "apksigner.jar": "3716d9311e55d2b0918a2fd9d54ba9e406c5f6abeea700b287f11259bc163dec",
}


GUEST_FILES = r'''
import errno,hashlib,json,os,pathlib,re,stat,sys
def open_regular(base, relative, maximum):
    relative_path = pathlib.PurePosixPath(relative)
    if relative_path.is_absolute() or '..' in relative_path.parts or str(relative_path) != relative:
        raise ValueError('Invalid relative APK path')
    path = pathlib.PurePosixPath(base) / relative
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Invalid APK path')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        file_fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)
    try:
        info = os.fstat(file_fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise ValueError('APK must be a bounded regular file')
        with os.fdopen(file_fd, 'rb') as stream:
            file_fd = None
            raw = stream.read(maximum + 1)
            after = os.fstat(stream.fileno())
        if (len(raw) != info.st_size or len(raw) > maximum
                or (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
                   != (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)):
            raise ValueError('APK changed while reading')
        return raw, {'path':relative,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
    finally:
        if file_fd is not None:
            os.close(file_fd)
'''
GUEST_MAIN = r'''
base, mode = sys.argv[1:3]
if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}/out', base):
    raise ValueError('Unexpected guest output')
if mode == 'probe':
    found, skipped = [], []
    for relative in APK_PATHS:
        try:
            raw, info = open_regular(base, relative, MAX_APK_BYTES)
        except FileNotFoundError:
            continue
        except OSError as error:
            if error.errno not in (errno.ELOOP, errno.ENOTDIR):
                raise
            skipped.append({'path':relative,'reason':'symlink_or_non_directory_not_followed'})
            continue
        found.append(info)
    print(json.dumps({'candidates':found,'skipped':skipped}))
elif mode == 'export':
    relative, expected_sha, expected_size = sys.argv[3:6]
    if relative not in APK_PATHS or not re.fullmatch('[0-9a-f]{64}', expected_sha):
        raise ValueError('Unexpected export request')
    raw, info = open_regular(base, relative, MAX_APK_BYTES)
    if info['sha256'] != expected_sha or info['bytes'] != int(expected_size):
        raise ValueError('APK changed after probe')
    sys.stdout.buffer.write(raw)
else:
    raise ValueError('Unknown operation')
'''
GUEST_PROGRAM = GUEST_FILES + "\nAPK_PATHS = " + repr(APK_PATHS) + "\nMAX_APK_BYTES = " + str(MAX_APK_BYTES) + "\n" + GUEST_MAIN


def file_record(path, maximum=MAX_APK_BYTES):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise ValueError("Expected a bounded regular file: " + str(path))
        digest = hashlib.sha256()
        total = 0
        with os.fdopen(fd, "rb") as stream:
            fd = None
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                total += len(chunk)
                if total > maximum:
                    raise ValueError("File grew past its bound")
                digest.update(chunk)
            after = os.fstat(stream.fileno())
        if (total != info.st_size or info.st_size != after.st_size
                or info.st_mtime_ns != after.st_mtime_ns or info.st_ctime_ns != after.st_ctime_ns):
            raise ValueError("File changed while reading")
        return {"bytes": total, "sha256": digest.hexdigest()}
    finally:
        if fd is not None:
            os.close(fd)


def load_json(path):
    evidence = file_record(path, 4 * 1024**2)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != evidence["sha256"]:
        raise ValueError("Receipt changed while reading")
    return json.loads(raw), evidence["sha256"]


def run_directory(receipt):
    receipt = receipt.absolute()
    if (receipt.resolve() != receipt or receipt.name != "result.json"
            or receipt.parent.parent != RUNTIME.resolve()
            or not re.fullmatch(r"run-\d{8}T\d{6}Z-[0-9a-f]{6}", receipt.parent.name)):
        raise ValueError("Build receipt must be the regular result.json of a platform run")
    return receipt.parent


def validate_host_tool_overlay(record):
    graph_memory.validate_receipt(record.get("host_tool_overlay"), record.get("host_tool_overlay_sha256"))


def verify_host_overlay_inputs(record):
    validate_host_tool_overlay(record)
    profile = record.get("host_tool_overlay")
    if profile is None:
        return None
    path = dumpvars.SOURCE / graph_memory.SOURCE_FILE
    original = file_record(path, 1024**2)
    raw = path.read_bytes()
    if original["sha256"] != profile["original_sha256"] or hashlib.sha256(raw).hexdigest() != original["sha256"]:
        raise ValueError("Actual original Soong file differs from the host overlay identity")
    derived = graph_memory.derive(raw)
    derived_sha = hashlib.sha256(derived).hexdigest()
    if derived_sha != profile["derived_sha256"]:
        raise ValueError("Actual derived Soong bytes differ from the host overlay identity")
    return {"original_source": str(path), "original": original,
            "derived_bytes": len(derived), "derived_sha256": derived_sha,
            "original_and_derivation_recomputed": True}


def verify_guest_host_overlay(base, record):
    validate_host_tool_overlay(record)
    profile = record.get("host_tool_overlay")
    if profile is None:
        return None
    checked = dumpvars.guest("python3", "-c", graph_memory.STAGE_CHECK, base,
                            profile["derived_sha256"], "required", timeout=30)
    if checked.stdout.strip() != "host-tool-overlay-verified":
        raise ValueError("Actual guest host overlay file was not verified")
    return {"guest_file": graph_memory.guest_file(base), "sha256": profile["derived_sha256"],
            "actual_regular_file_digest_checked": True}


def verify_guest_native_overlay(base, record):
    profile = record.get('native_graph_frontend')
    native_graph.validate_identity(profile, record.get('native_graph_frontend_sha256'))
    if profile is None:
        return None
    checked = dumpvars.guest('python3', '-c', native_graph.STAGE_CHECK, base,
                            profile['derived_sha256'], profile['binary_sha256'], 'required', timeout=30)
    files = json.loads(checked.stdout)
    if files != {'verified': True, 'present': ['bootstrap.go', 'soong_build']}:
        raise ValueError('Actual guest native dispatch files were not verified')
    observed = json.loads(dumpvars.guest('python3', '-c', native_graph.NINJA_CHECK,
                                       base, 'required', timeout=30).stdout)
    if observed != record.get('native_graph_runtime') or observed.get('verified') is not True:
        raise ValueError('Actual completed native Ninja dispatch differs')
    return {'files': files, 'ninja': observed}


def validate_build(record, source, inputs, layout_sha, configuration, compiler,
                   configuration_sha, compiler_sha):
    if (record.get("status") != "compiled_unverified_candidate"
            or record.get("target") != "HomePanelTV"
            or type(record.get("exit_code")) is not int or record["exit_code"] != 0):
        raise ValueError("Only a successful HomePanelTV platform compilation can be collected")
    for key in ("platform_compilation_started", "termination_verified", "container_absent", "overlay_unmounted"):
        if record.get(key) is not True:
            raise ValueError("Build must be completed and released: " + key)
    if (record.get("image") != dumpvars.IMAGE or record.get("source_verification") != source
            or source.get("source_lock_sha256") != dumpvars.LOCK_SHA256
            or record.get("overlay_input_sha256") != inputs or not inputs
            or record.get("source_layout_sha256") != layout_sha):
        raise ValueError("Source, image, layout or local input fingerprints changed")
    if (record.get("configuration_receipt_sha256") != configuration_sha
            or record.get("compiler_receipt_sha256") != compiler_sha
            or configuration.get("source_verification") != source):
        raise ValueError("Configuration or compiler evidence does not match the build")
    offline_build.validate_prerequisites(configuration, compiler, inputs)
    validate_host_tool_overlay(record)
    base = offline_build.reusable_guest_directory(record, inputs, layout_sha,
                                                  record.get("host_tool_overlay_sha256"),
                                                  record.get('native_graph_frontend_sha256'))
    if record.get("container") != offline_build.container_name(base):
        raise ValueError("Unexpected build container identity")
    if record.get("firmware_written") is not False or record.get("flash_ready") is not False:
        raise ValueError("Expected an offline, non-flashable candidate receipt")
    return base


def choose_candidate(probe):
    found = probe.get("candidates")
    if not isinstance(found, list) or not found or len(found) > len(APK_PATHS):
        raise ValueError("No bounded installed HomePanelTV APK found")
    seen = set()
    for item in found:
        if (not isinstance(item, dict) or item.get("path") not in APK_PATHS
                or item["path"] in seen or type(item.get("bytes")) is not int
                or not 0 < item["bytes"] <= MAX_APK_BYTES
                or not re.fullmatch(r"[0-9a-f]{64}", item.get("sha256", ""))):
            raise ValueError("Unexpected APK probe result")
        seen.add(item["path"])
    if len({(item["bytes"], item["sha256"]) for item in found}) != 1:
        raise ValueError("Different APKs exist at multiple installed locations")
    return min(found, key=lambda item: APK_PATHS.index(item["path"]))


def verify_badging(text):
    packages = re.findall(r"^package: name='([^']+)'", text, re.M)
    minimum = re.findall(r"^(?:minSdkVersion|sdkVersion):'([0-9]+)'$", text, re.M)
    target = re.findall(r"^targetSdkVersion:'([0-9]+)'$", text, re.M)
    if packages != [PACKAGE] or minimum != ["28"] or target != ["36"]:
        raise ValueError("APK package or SDK levels do not match HomePanelTV")
    return {"package": PACKAGE, "min_sdk": 28, "target_sdk": 36}


def signer_fingerprints(text):
    counts = re.findall(r"^Number of signers: ([0-9]+)$", text, re.M)
    certs = re.findall(r"^Signer #([0-9]+) certificate SHA-256 digest: ([0-9a-fA-F]{64})$", text, re.M)
    if (len(counts) != 1 or not 1 <= int(counts[0]) <= 16 or len(certs) != int(counts[0])
            or {int(number) for number, _ in certs} != set(range(1, int(counts[0]) + 1))):
        raise ValueError("Signature verification did not report all signer certificates")
    return [{"signer": int(number), "certificate_sha256": digest.lower()} for number, digest in certs]


def verify_zip(path):
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        names = [entry.filename for entry in infos]
        if (not 1 <= len(infos) <= 4096 or len(set(names)) != len(names)
                or not {"AndroidManifest.xml", "classes.dex"} <= set(names)
                or sum(entry.file_size for entry in infos) > 256 * 1024**2
                or any(entry.flag_bits & 1 for entry in infos)):
            raise ValueError("APK archive structure is unexpected or oversized")
        return {"entry_count": len(infos), "uncompressed_bytes": sum(entry.file_size for entry in infos)}


def verify_apk(path):
    before = file_record(path)
    tools = {}
    for name, expected in TOOL_HASHES.items():
        tools[name] = file_record(TOOLS / name)
        if tools[name]["sha256"] != expected:
            raise ValueError("SDK36 verification tool changed: " + name)
    archive = verify_zip(path)
    badging = dumpvars.command([TOOLS / "aapt2", "dump", "badging", path]).stdout
    identity = verify_badging(badging)
    signature = dumpvars.command([JAVA, "-jar", TOOLS / "apksigner.jar", "verify", "--verbose",
                                  "--print-certs", "--min-sdk-version", "28", "--max-sdk-version", "36", path]).stdout
    signers = signer_fingerprints(signature)
    alignment = dumpvars.command([TOOLS / "zipalign", "-c", "-P", "16", "4", path]).stdout
    if file_record(path) != before:
        raise ValueError("APK changed during validation")
    return {**identity, **before, "zip": archive, "tool_files": tools,
            "manifest_badging": badging, "signature_verification": signature,
            "signers": signers, "signature_valid_for_sdk_range": [28, 36],
            "signing_identity_policy": "Observed platform build certificate; no equality to standalone SDK signing key assumed",
            "zipalign_output": alignment, "zipalign_verified": True,
            "zipalign_native_page_kib": 16, "zipalign_other_alignment_bytes": 4}


def collect_apk(base, destination, selected):
    with destination.open("xb") as output:
        result = subprocess.run([sys.executable, str(dumpvars.LIMA), "shell", "ctpie", "python3", "-c",
                                 GUEST_PROGRAM, base + "/out", "export", selected["path"],
                                 selected["sha256"], str(selected["bytes"])],
                                stdout=output, stderr=subprocess.PIPE, timeout=180)
    if result.returncode:
        raise RuntimeError("Guest APK export failed: " + result.stderr.decode(errors="replace")[-3000:])
    if file_record(destination) != {key: selected[key] for key in ("bytes", "sha256")}:
        raise ValueError("Exported APK differs from the guest APK")


def publish_candidate(candidate, target):
    expected = file_record(candidate)
    try:
        os.link(candidate, target)
    except FileExistsError:
        if file_record(target) != expected:
            raise ValueError("Existing collected APK differs; preserving both artifacts") from None
    if file_record(target) != expected:
        raise ValueError("Published APK checksum mismatch")
    candidate.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-receipt", type=Path, required=True)
    parser.add_argument("--configuration-receipt", type=Path, required=True)
    parser.add_argument("--compiler-receipt", type=Path, default=ROOT / "runtime/lineage-23.2/host/compiler-smoke.json")
    parser.add_argument("--collect", action="store_true")
    args = parser.parse_args(argv)
    os.umask(0o077)
    run = run_directory(args.build_receipt)
    artifacts = run / "artifacts"
    artifacts.mkdir(mode=0o700, exist_ok=True)
    if artifacts.resolve() != artifacts or artifacts.is_symlink():
        raise ValueError("Artifacts directory must not be a symlink")
    name = "verification-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    receipt = artifacts / (name + ".json")
    record = {"status": "checking", "scope": "Offline platform APK export and validation only",
              "installed_on_device": False, "device_access": False, "runtime_verified": False,
              "firmware_written": False, "flash_ready": False}
    output_lock = None
    returncode = 1
    try:
        build, build_sha = load_json(args.build_receipt)
        configuration, configuration_sha = load_json(args.configuration_receipt)
        compiler, compiler_sha = load_json(args.compiler_receipt)
        with tempfile.TemporaryDirectory(prefix=".verify-inputs-", dir=run) as temporary:
            inputs = dumpvars.package_inputs(Path(temporary) / "overlay-inputs.tar")
        source = dumpvars.source_gate()
        layout = dumpvars.source_mount_plan()
        base = validate_build(build, source, inputs, layout["sha256"], configuration, compiler,
                              configuration_sha, compiler_sha)
        record.update(build_receipt=str(args.build_receipt.absolute()), build_receipt_sha256=build_sha,
                      configuration_receipt_sha256=configuration_sha, compiler_receipt_sha256=compiler_sha,
                      source_verification=source, image=build["image"], overlay_input_sha256=inputs,
                      source_layout_sha256=layout["sha256"], guest_output=base + "/out",
                      host_tool_overlay=build.get("host_tool_overlay"),
                      host_tool_overlay_sha256=build.get("host_tool_overlay_sha256"),
                      native_graph_frontend=build.get('native_graph_frontend'),
                      native_graph_frontend_sha256=build.get('native_graph_frontend_sha256'),
                      host_execution_sha256=build.get('host_execution_sha256'),
                      native_overlay_local_verification=native_graph.verify_local_execution(run, build, dumpvars.SOURCE),
                      host_overlay_local_verification=verify_host_overlay_inputs(build))
        if not args.collect:
            record["status"] = "ready_for_collection"
            returncode = 0
        else:
            output_lock = offline_build.acquire_output_lock(base)
            offline_build.require_unused_guest_directory(base, build["container"])
            record["live_container_absence_and_unmounted_output_verified"] = True
            record["host_overlay_guest_verification"] = verify_guest_host_overlay(base, build)
            record['native_overlay_guest_verification'] = verify_guest_native_overlay(base, build)
            probe = json.loads(dumpvars.guest("python3", "-c", GUEST_PROGRAM, base + "/out", "probe").stdout)
            selected = choose_candidate(probe)
            record.update(guest_probe=probe, selected_guest_apk=selected)
            candidate = artifacts / (name + ".candidate.apk")
            record["candidate"] = str(candidate)
            collect_apk(base, candidate, selected)
            record["apk_verification"] = verify_apk(candidate)
            if any(record["apk_verification"][key] != selected[key] for key in ("bytes", "sha256")):
                raise ValueError("Validated APK differs from the selected guest artifact")
            if load_json(args.build_receipt)[1] != build_sha:
                raise ValueError("Build receipt changed during collection")
            final = artifacts / "HomePanelTV.apk"
            publish_candidate(candidate, final)
            record.update(status="platform_apk_verified", apk=str(final), candidate=None)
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
