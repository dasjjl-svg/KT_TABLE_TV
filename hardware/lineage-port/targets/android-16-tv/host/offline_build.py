import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid

import dumpvars
import graph_memory
import native_graph
import smoke_compilers
from build_runtime import BuildInterrupted, StopRequest, VzMetadataGuard, reap_process_group, stop_container


ROOT = dumpvars.ROOT
RUNTIME = ROOT / "runtime/lineage-23.2/platform"
GUEST_BASE = r"/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}"


def resource_limits(memory_gib):
    if type(memory_gib) is not int or memory_gib not in (6, 7):
        raise ValueError("Platform memory must be 6 or 7 GiB")
    return {"memory_bytes": memory_gib * 1024**3,
            "memory_plus_swap_bytes": 12 * 1024**3,
            "swap_bytes": (12 - memory_gib) * 1024**3,
            "cpus": 2, "cpuset_cpus": "0-1"}


def validate_guest_memory(limits, memory):
    for key in ("MemTotal", "MemAvailable"):
        if type(memory.get(key)) is not int or memory[key] <= 0:
            raise ValueError("Missing positive guest " + key)
    reserve = 512 * 1024**2
    if memory["MemTotal"] < limits["memory_bytes"] + reserve:
        raise ValueError("Guest RAM must leave 512MiB outside the build container")
    if memory["MemAvailable"] < limits["memory_bytes"] - reserve:
        raise ValueError("Guest available RAM is too low to start this build")


OVERLAY_STATE = r'''
import json,os,pathlib,re,stat,subprocess,sys
base=pathlib.Path(sys.argv[1])
if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}',str(base)):
    raise RuntimeError('Unexpected overlay directory')
def mounted():
    return any(line.split()[4] == str(base/'view') for line in pathlib.Path('/proc/self/mountinfo').read_text().splitlines())
def owner():
    try: fd=os.open(base/'.overlay-owner',os.O_RDONLY|os.O_NOFOLLOW)
    except FileNotFoundError: return None
    try:
        node=os.fstat(fd)
        if not stat.S_ISREG(node.st_mode) or node.st_size != 32:
            raise RuntimeError('Invalid overlay owner file')
        value=os.read(fd,33).decode('ascii')
        if not re.fullmatch(r'[0-9a-f]{32}',value): raise RuntimeError('Invalid overlay owner token')
        return value
    finally: os.close(fd)
'''
CHECK_OVERLAY = OVERLAY_STATE + "\nprint(json.dumps({'mounted':mounted(),'owner':owner()}))\n"
CLEANUP_OVERLAY = OVERLAY_STATE + r'''
token=sys.argv[2]
if not re.fullmatch(r'[0-9a-f]{32}',token): raise RuntimeError('Invalid cleanup owner token')
if owner() != token:
    print(json.dumps({'overlay_unmounted':False,'cleanup_reason':'overlay_not_owned'}))
else:
    if mounted(): subprocess.run(['umount',str(base/'view')],check=True)
    if mounted(): raise RuntimeError('Overlay remains mounted')
    if owner() != token: raise RuntimeError('Overlay owner changed during cleanup')
    (base/'.overlay-owner').unlink()
    print(json.dumps({'overlay_unmounted':True,'cleanup_reason':'owned_overlay_released'}))
'''


def container_name(guest_base):
    if not re.fullmatch(GUEST_BASE, guest_base):
        raise ValueError("Unexpected platform directory")
    return "ct1105-a16-platform-" + guest_base.rsplit("/", 1)[1]


def acquire_output_lock(guest_base, directory=None):
    container_name(guest_base)
    directory = RUNTIME / "locks" if directory is None else directory
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (guest_base.rsplit("/", 1)[1] + ".lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return os.fdopen(fd, "r+")
    except BlockingIOError:
        os.close(fd)
        raise RuntimeError("This output directory is already in use") from None
    except BaseException:
        os.close(fd)
        raise


def container_absent(container):
    result = dumpvars.guest("sudo", "-n", "nerdctl", "ps", "-a", "--format", "{{.Names}}", check=False, timeout=30)
    if result.returncode != 0:
        raise RuntimeError("Cannot verify container absence")
    names = result.stdout.splitlines()
    if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) for name in names):
        raise RuntimeError("Unexpected container listing")
    return container not in names


def require_unused_guest_directory(guest_base, container):
    if not container_absent(container):
        raise RuntimeError("An existing container is using this build identity")
    result = dumpvars.guest("sudo", "-n", "python3", "-c", CHECK_OVERLAY, guest_base)
    state = json.loads(result.stdout)
    if state != {"mounted": False, "owner": None}:
        raise RuntimeError("Existing mount or owner marker must be preserved")


def stop_and_verify_container(container, process, attempted):
    return stop_container(dumpvars.guest, container, process, attempted,
                          reap=reap_process_group, absent=container_absent)


def cleanup_owned_overlay(guest_base, token):
    result = dumpvars.guest("sudo", "-n", "python3", "-c", CLEANUP_OVERLAY, guest_base, token)
    cleanup = json.loads(result.stdout)
    if cleanup not in ({"overlay_unmounted": True, "cleanup_reason": "owned_overlay_released"},
                       {"overlay_unmounted": False, "cleanup_reason": "overlay_not_owned"}):
        raise RuntimeError("Invalid overlay cleanup result")
    return cleanup


def validate_prerequisites(configuration, smoke, expected_inputs):
    if (configuration.get("status") != "dumpvars_passed"
            or configuration.get("configuration_evaluated_and_values_verified") is not True
            or configuration.get("image") != dumpvars.IMAGE
            or configuration.get("source_verification", {}).get("source_lock_sha256") != dumpvars.LOCK_SHA256
            or configuration.get("overlay_input_sha256") != expected_inputs):
        raise ValueError("A successful configuration evaluation of these exact local inputs is required")
    values = configuration.get("configuration_values", {})
    if any(values.get(key) != expected for key, expected in
           {"TARGET_ARCH": "arm", "PRODUCT_NAME": "lineage_ct1105_sb_tv", "PLATFORM_SDK_VERSION": "36",
            "TARGET_RELEASE": ""}.items()):
        raise ValueError("Unexpected evaluated product values")
    dumpvars.validate_release_configuration(configuration.get("release_configuration", {}))
    if not set(dumpvars.REQUIRED_APPS) <= set(values.get("PRODUCT_PACKAGES", "").split()):
        raise ValueError("The evaluated product must include " + ", ".join(dumpvars.REQUIRED_APPS))
    if (smoke.get("result") != "passed" or smoke.get("image") != dumpvars.IMAGE
            or smoke.get("pins") != smoke_compilers.PINS
            or "android16-clang21-ok" not in smoke.get("checks", {}).get("compilers", "")):
        raise ValueError("Pinned Java, Go and Clang compiler smoke must pass before platform compilation")


def save(path, data):
    temporary = path.with_suffix(".temporary")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)


def reusable_guest_directory(previous, inputs, layout_sha256=None, host_overlay_sha256=None,
                             native_frontend_sha256=None):
    graph_memory.validate_receipt(previous.get('host_tool_overlay'), previous.get('host_tool_overlay_sha256'))
    native_graph.validate_identity(previous.get('native_graph_frontend'), previous.get('native_graph_frontend_sha256'))
    previous_execution = native_graph.execution_fingerprint(previous.get('host_tool_overlay_sha256'),
                                                          previous.get('native_graph_frontend_sha256'))
    expected_execution = native_graph.execution_fingerprint(host_overlay_sha256, native_frontend_sha256)
    if previous.get('host_execution_sha256', previous_execution) != previous_execution or previous_execution != expected_execution:
        raise ValueError('Output reuse requires identical host execution overlays')
    if layout_sha256 is None:
        layout_sha256 = dumpvars.source_mount_plan()["sha256"]
    if (previous.get("image") != dumpvars.IMAGE
            or previous.get("source_verification", {}).get("source_lock_sha256") != dumpvars.LOCK_SHA256
            or previous.get("overlay_input_sha256") != inputs
            or previous.get("platform_compilation_started") is not True
            or previous.get("overlay_unmounted") is not True
            or previous.get("container_absent") is not True
            or previous.get("termination_verified") is not True
            or previous.get("source_layout_sha256") != layout_sha256
            or previous.get('host_tool_overlay_sha256') != host_overlay_sha256
            or previous.get("status") not in ("failed", "compilation_failed", "compiled_unverified_candidate")):
        raise ValueError("Output reuse needs a stopped build with identical source, image and local inputs")
    output = previous.get("output_directory", "")
    if not re.fullmatch(GUEST_BASE + r"/out", output):
        raise ValueError("Unexpected output reuse directory")
    return output[:-4]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--configuration-receipt", type=Path, required=True)
    parser.add_argument("--compiler-receipt", type=Path,
                        default=ROOT / "runtime/lineage-23.2/host/compiler-smoke.json")
    parser.add_argument("--target", choices=("HomePanelTV", "systemimage"), default="HomePanelTV")
    parser.add_argument("--resume-receipt", type=Path)
    parser.add_argument("--bootstrap-receipt", type=Path)
    parser.add_argument('--reuse-source-index', action='store_true')
    parser.add_argument('--memory-constrained-graph', action='store_true')
    parser.add_argument('--native-frontend-receipt', type=Path)
    parser.add_argument('--memory-gib', type=int, choices=(6, 7), default=6)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=21600)
    args = parser.parse_args()
    if args.reuse_source_index and not args.bootstrap_receipt:
        parser.error('--reuse-source-index requires --bootstrap-receipt')
    if not 60 <= args.timeout_seconds <= 86400:
        parser.error("timeout must be between 60 and 86400 seconds")
    if args.resume_receipt and args.bootstrap_receipt:
        parser.error("bootstrap import requires a fresh output; do not combine with --resume-receipt")
    if args.memory_constrained_graph and args.bootstrap_receipt:
        parser.error('Memory-constrained graph requires a fresh bootstrap or a matching memory-mode resume')
    if args.native_frontend_receipt and args.bootstrap_receipt:
        parser.error('Native frontend dispatch requires a fresh bootstrap or a matching native-mode resume')
    os.umask(0o077)
    RUNTIME.mkdir(parents=True, exist_ok=True)
    name = "run-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    local = RUNTIME / name
    local.mkdir()
    guest_base = "/work/android16-platform/" + name
    container = container_name(guest_base)
    owner_token = uuid.uuid4().hex
    receipt = local / "result.json"
    record = {"started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "target": args.target, "scope": "Offline Android16 platform candidate; no kernel, boot, recovery, OTA or device writer",
              "image": dumpvars.IMAGE, "status": "checking", "platform_compilation_started": False,
              "firmware_written": False, "device_boot_verified": False, "flash_ready": False,
              "output_directory": guest_base + "/out", "jobs": 2,
              "resource_limits": resource_limits(args.memory_gib),
              "container_nofile_limit": 65536,
              'host_tool_overlay': None, 'host_tool_overlay_sha256': None,
              'native_graph_frontend': None, 'native_graph_frontend_sha256': None,
              "container_absent": False, "termination_verified": False, "overlay_unmounted": False}
    prepared = False
    container_attempted = False
    output_lock = None
    process = None
    metadata_guard = None
    returncode = 1
    stop = StopRequest()
    stop.install()
    try:
        record["source_verification"] = dumpvars.source_gate()
        stop.check()
        if args.memory_constrained_graph:
            profile, profile_sha = graph_memory.prepare(local / 'host-tool-overlay', dumpvars.SOURCE, dumpvars.LOCK)
            record.update(host_tool_overlay=profile, host_tool_overlay_sha256=profile_sha)
        if args.native_frontend_receipt:
            profile, profile_sha = native_graph.prepare(local / 'native-graph', args.native_frontend_receipt, dumpvars.SOURCE)
            record.update(native_graph_frontend=profile, native_graph_frontend_sha256=profile_sha)
        record['host_execution_sha256'] = native_graph.execution_fingerprint(
            record['host_tool_overlay_sha256'], record['native_graph_frontend_sha256'])
        inputs = dumpvars.package_inputs(local / "overlay-inputs.tar")
        mounts = dumpvars.source_mount_plan()
        record["source_grafts"] = mounts
        record["source_layout_sha256"] = mounts["sha256"]
        configuration = json.loads(args.configuration_receipt.read_text())
        smoke = json.loads(args.compiler_receipt.read_text())
        validate_prerequisites(configuration, smoke, inputs)
        stop.check()
        record["overlay_input_sha256"] = inputs
        if args.resume_receipt:
            previous = json.loads(args.resume_receipt.read_text())
            guest_base = reusable_guest_directory(previous, inputs, mounts["sha256"], record['host_tool_overlay_sha256'],
                                                  record['native_graph_frontend_sha256'])
            record["resumed_receipt_sha256"] = dumpvars.digest(args.resume_receipt)
            record["output_directory"] = guest_base + "/out"
        container = container_name(guest_base)
        record["container"] = container
        record["configuration_receipt_sha256"] = dumpvars.digest(args.configuration_receipt)
        record["compiler_receipt_sha256"] = dumpvars.digest(args.compiler_receipt)
        if args.bootstrap_receipt:
            dumpvars.validate_bootstrap_receipt(json.loads(args.bootstrap_receipt.read_text()), record["source_verification"])
        if not args.execute:
            record["status"] = "ready_for_offline_compilation"
            returncode = 0
        else:
            output_lock = acquire_output_lock(guest_base)
            require_unused_guest_directory(guest_base, container)
            stop.check()
            metadata_guard = VzMetadataGuard(dumpvars.guest, max_evictions=2048, container=container)
            record['metadata_guard'] = metadata_guard.check(force=True)
            physical = shutil.disk_usage(ROOT).free
            guest_free = int(dumpvars.guest("python3", "-c", "import shutil; print(shutil.disk_usage('/work').free)").stdout.strip())
            if physical < 45 * 1024**3 or guest_free < 40 * 1024**3:
                raise ValueError("Offline compilation needs 45GiB physical SSD and 40GiB guest output headroom")
            memory = json.loads(dumpvars.guest("python3", "-c",
                "import json,pathlib; print(json.dumps({x.split(':')[0]:int(x.split()[1])*1024 "
                "for x in pathlib.Path('/proc/meminfo').read_text().splitlines() "
                "if x.startswith(('MemTotal:', 'MemAvailable:'))}))").stdout)
            record["guest_memory_before"] = memory
            validate_guest_memory(record["resource_limits"], memory)
            record["free_before"] = {"physical_ssd": physical, "guest": guest_free}
            stop.check()
            dumpvars.guest("sudo", "-n", "install", "-d", "-m", "0755", "-o", "501", "-g", "1000", guest_base)
            dumpvars.command([sys.executable, dumpvars.LIMA, "copy", local / "overlay-inputs.tar", "ctpie:" + guest_base + "/overlay-inputs.tar"])
            stop.check()
            prepared = True
            dumpvars.guest("sudo", "-n", "python3", "-c", dumpvars.PREPARE, guest_base, owner_token)
            stop.check()
            if args.memory_constrained_graph:
                dumpvars.guest('sudo', '-n', 'install', '-d', '-m', '0755', '-o', '501', '-g', '1000', guest_base + '/host-tool-overlay')
                dumpvars.guest('python3', '-c', graph_memory.STAGE_CHECK, guest_base, graph_memory.DERIVED_SHA256)
                dumpvars.command([sys.executable, dumpvars.LIMA, 'copy', local / 'host-tool-overlay/soong.go',
                                  'ctpie:' + graph_memory.guest_file(guest_base)])
                dumpvars.guest('python3', '-c', graph_memory.STAGE_CHECK, guest_base, graph_memory.DERIVED_SHA256, 'required')
                stop.check()
            if args.native_frontend_receipt:
                directory = native_graph.guest_directory(guest_base)
                binary_sha = record['native_graph_frontend']['binary_sha256']
                dumpvars.guest('sudo', '-n', 'install', '-d', '-m', '0755', '-o', '501', '-g', '1000', directory)
                observed = dumpvars.guest('python3', '-c', native_graph.STAGE_CHECK, guest_base, native_graph.DERIVED_SHA256, binary_sha)
                staged = json.loads(observed.stdout)
                if staged.get('verified') is not True or not set(staged.get('present', [])) <= {'bootstrap.go', 'soong_build'}:
                    raise ValueError('Invalid native staging result')
                for filename in ('bootstrap.go', 'soong_build'):
                    if filename not in staged['present']:
                        dumpvars.command([sys.executable, dumpvars.LIMA, 'copy', local / 'native-graph' / filename,
                                          'ctpie:' + directory + '/' + filename])
                dumpvars.guest('chmod', '0555', directory + '/soong_build')
                dumpvars.guest('python3', '-c', native_graph.STAGE_CHECK, guest_base,
                               native_graph.DERIVED_SHA256, binary_sha, 'required')
                stop.check()
            if args.bootstrap_receipt:
                record["bootstrap_cache"] = dumpvars.import_bootstrap(args.bootstrap_receipt, record["source_verification"], guest_base,
                    include_finder_cache=args.reuse_source_index, inputs=inputs, layout_sha256=mounts['sha256'])
            stop.check()
            environment = {"OUT_DIR": "/out", "DIST_DIR": "/out/dist", "TMPDIR": "/tmp",
                           "GOMAXPROCS": "2", "BUILD_USERNAME": "builder", "BUILD_HOSTNAME": "ct1105-android16",
                           "CT1105_SB_ANDROID16_OFFLINE_BUILD": "true", "TARGET_PRODUCT": "lineage_ct1105_sb_tv",
                           "TARGET_RELEASE": "bp4a", "TARGET_BUILD_VARIANT": "userdebug"}
            argv = [sys.executable, str(dumpvars.LIMA), "shell", "ctpie", "sudo", "nerdctl", "run",
                    "--rm", "--name", container, "--platform", "linux/amd64", "--network", "none",
                    "--hostname", "ct1105-android16",
                    "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                    "--user", "501:1000", "--cpus", "2", "--cpuset-cpus", "0-1",
                    "--memory", str(args.memory_gib) + "g", "--memory-swap", "12g", "--pids-limit", "2048",
                    "--ulimit", "nofile=65536:65536",
                    "--tmpfs", "/tmp:rw,exec,size=1g", "-v", guest_base + "/view:/source:rw",
                    "-v", guest_base + "/out:/out:rw", "-v", guest_base + "/out/home:/home/user/:rw",
                    *dumpvars.source_bind_args(mounts),
                    *graph_memory.bind_args(guest_base, record['host_tool_overlay'], record['host_tool_overlay_sha256']),
                    *native_graph.bind_args(guest_base, record['native_graph_frontend'], record['native_graph_frontend_sha256']),
                    "--workdir", "/source"]
            for key, value in environment.items():
                argv.extend(["--env", key + "=" + value])
            argv.extend([dumpvars.IMAGE, "bash", "build/soong/soong_ui.bash", "--make-mode", "-j2", args.target])
            record["environment"] = environment
            record["status"] = "compiling"
            record["platform_compilation_started"] = True
            save(receipt, record)
            started = time.monotonic()
            with (local / "build.log").open("wb") as log:
                container_attempted = True
                process = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                next_guest_check = 0
                next_graph_check = 0
                next_native_check = 0
                while process.poll() is None:
                    stop.check()
                    record['metadata_guard'] = metadata_guard.check()
                    elapsed = time.monotonic() - started
                    if (args.memory_constrained_graph and elapsed >= next_graph_check
                            and not record.get('graph_memory_runtime', {}).get('verified')):
                        observed = dumpvars.guest('python3', '-c', graph_memory.NINJA_CHECK, guest_base, timeout=20)
                        record['graph_memory_runtime'] = json.loads(observed.stdout)
                        next_graph_check = elapsed + 20
                    if (args.native_frontend_receipt and elapsed >= next_native_check
                            and not record.get('native_graph_runtime', {}).get('verified')):
                        observed = dumpvars.guest('python3', '-c', native_graph.NINJA_CHECK, guest_base, timeout=20)
                        record['native_graph_runtime'] = json.loads(observed.stdout)
                        next_native_check = elapsed + 20
                    physical = shutil.disk_usage(ROOT).free
                    if elapsed >= next_guest_check:
                        guest_free = int(dumpvars.guest("python3", "-c", "import shutil; print(shutil.disk_usage('/work').free)").stdout.strip())
                        next_guest_check = elapsed + 60
                    stop.check()
                    record.update(elapsed_seconds=round(elapsed, 1), free_now={"physical_ssd": physical, "guest": guest_free})
                    save(receipt, record)
                    if physical < 20 * 1024**3 or guest_free < 15 * 1024**3:
                        raise ValueError("Output reserve reached; preserving partial compilation")
                    if elapsed > args.timeout_seconds:
                        raise TimeoutError("Offline compilation time bound reached; preserving partial output")
                    time.sleep(1)
                stop.check()
                returncode = process.returncode
            record["exit_code"] = returncode
            record["status"] = "compiled_unverified_candidate" if returncode == 0 else "compilation_failed"
            record["elapsed_seconds"] = round(time.monotonic() - started, 1)
            if returncode == 0:
                if args.memory_constrained_graph:
                    observed = dumpvars.guest('python3', '-c', graph_memory.NINJA_CHECK, guest_base, 'required', timeout=20)
                    record['graph_memory_runtime'] = json.loads(observed.stdout)
                    if record['graph_memory_runtime'].get('verified') is not True:
                        raise RuntimeError('Successful build did not verify graph memory environment')
                if args.native_frontend_receipt:
                    observed = dumpvars.guest('python3', '-c', native_graph.NINJA_CHECK, guest_base, 'required', timeout=20)
                    record['native_graph_runtime'] = json.loads(observed.stdout)
                    if record['native_graph_runtime'].get('verified') is not True:
                        raise RuntimeError('Successful build did not verify native graph dispatch')
                artifact = "/out/target/product/ct1105_sb_android16/system.img" if args.target == "systemimage" else None
                record["expected_system_image"] = artifact
                record["artifact_validation_pending"] = True
    except dumpvars.WaitingForSource as error:
        record.update(status="waiting_for_verified_source", reason=str(error))
        returncode = 3
    except BuildInterrupted as error:
        record.update(status="failed", reason=str(error), interrupted_signal=error.signum)
        returncode = 128 + error.signum
    except Exception as error:
        record.update(status="failed", reason=str(error))
        returncode = 1
    finally:
        if metadata_guard is not None:
            record['metadata_guard'] = metadata_guard.state
        if prepared:
            try:
                record.update(stop_and_verify_container(container, process, container_attempted))
                if record["termination_verified"]:
                    record.update(cleanup_owned_overlay(guest_base, owner_token))
                else:
                    raise RuntimeError("Container termination is unverified; preserving overlay")
            except Exception as error:
                record["cleanup_error"] = str(error)
            if not record["termination_verified"] or not record["overlay_unmounted"]:
                record["status"] = "failed"
                returncode = 1
        try:
            record["finished_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            save(receipt, record)
        finally:
            if output_lock is not None:
                output_lock.close()
            stop.restore()
    print(json.dumps({"status": record["status"], "receipt": str(receipt), "reason": record.get("reason")}))
    return returncode


if __name__ == "__main__":
    raise SystemExit(main())
