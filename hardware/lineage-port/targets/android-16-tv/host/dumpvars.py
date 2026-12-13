#!/usr/bin/env python3
import argparse
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import shlex
import subprocess
import sys
import tarfile
import time
import uuid

import smoke_compilers
from build_runtime import BuildInterrupted, StopRequest, VzMetadataGuard, stop_container


ROOT = pathlib.Path(__file__).resolve().parents[5]
TARGET = ROOT / "hardware/lineage-port/targets/android-16-tv"
LIMA = ROOT / "hardware/lineage-port/targets/lineage-16.0/host/lima.py"
LOCK = ROOT / "runtime/lineage-23.2/source-metadata/full-manifest-lock.json"
SOURCE = pathlib.Path(os.environ.get("LINEAGE_SOURCE_ROOT", "/mnt/android16-source")) / "android"
CONTROL = SOURCE.parent / "control"
RUNTIME = ROOT / "runtime/lineage-23.2/host"
IMAGE = "ct1105-android16-host@sha256:d5140fd318439f7892c656060bb063bceddbcd3e83d71b4c7e106687a156c9c6"
LOCK_SHA256 = "6fd2534dd95bafbe6c32c155fadc89ec74d69dee110cb7252ae942cd5b689313"
LOCAL_PATHS = ("device/kaon/ct1105_sb_android16", "packages/apps/HomePanelTV", "packages/apps/HomeBrowserTV",
               "packages/apps/RemoteHangulIME", "packages/apps/TvSettingsDietOverlay", "packages/apps/Ct1105RemoteKeyOverlay")
REQUIRED_APPS = ("HomePanelTV", "HomeBrowserTV", "RemoteHangulIME")
SOURCE_GUEST = "/mnt/android16-source/android"
SOURCE_LAYOUT = "container-ro-subtree-grafts-v1"


class WaitingForSource(Exception):
    pass


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_gate(control=CONTROL, source=SOURCE, lock=LOCK):
    if digest(lock) != LOCK_SHA256:
        raise ValueError("Pinned full manifest lock changed")
    progress_path = control / "sync-progress.json"
    if not progress_path.is_file():
        raise WaitingForSource("Source sync receipt is not present")
    progress = json.loads(progress_path.read_text())
    if (progress.get("phase") != "selected_sources_verified"
            or progress.get("full_source_synced") is not True
            or progress.get("all_lfs_files_verified") is not True):
        raise WaitingForSource("Source is not verified: " + str(progress.get("phase")))
    if progress.get("source_lock_sha256") != LOCK_SHA256 or progress.get("source_root") != str(source):
        raise ValueError("Source receipt identity mismatch")
    counts = {"verified_project_count": 1158, "selected_project_count": 1158,
              "manifest_project_count": 1166, "excluded_project_count": 8}
    if any(progress.get(key) != expected for key, expected in counts.items()):
        raise ValueError("Source project counts do not match the selected Linux manifest")
    selected_path = control / "selected-projects.json"
    lfs_path = control / "lfs-verification.json"
    for path, key in ((selected_path, "selected_projects_sha256"), (lfs_path, "lfs_verification_sha256")):
        if not path.is_file() or digest(path) != progress.get(key):
            raise ValueError("Missing or changed source verification evidence: " + path.name)
    selected = json.loads(selected_path.read_text())
    a, b = selected["selected"], selected["excluded"]
    manifest = json.loads(lock.read_text())["projects"]
    if (len(a) != 1158 or len(set(a)) != 1158 or len(b) != 8 or len(set(b)) != 8
            or set(a) & set(b) or set(a) | set(b) != set(manifest)):
        raise ValueError("Selected and excluded source projects do not partition the locked manifest")
    lfs = json.loads(lfs_path.read_text())
    if lfs.get("final_verified_project_count") != 1158 or lfs.get("final_verification_failures") != []:
        raise ValueError("Source post-LFS verification is incomplete")
    required = ["build/soong/soong_ui.bash", "build/make/core/main.mk",
                "prebuilts/go/linux-x86/bin/go", "prebuilts/jdk/jdk21/linux-x86/bin/java",
                "prebuilts/clang/host/linux-x86/clang-r563880c/bin/clang",
                "prebuilts/build-tools/linux-x86/bin/ckati"]
    missing = [path for path in required if not (source / path).is_file()]
    if missing:
        raise WaitingForSource("Required source files are not materialized: " + ", ".join(missing))
    return {"progress_sha256": digest(progress_path), "selected_projects_sha256": digest(selected_path),
            "lfs_verification_sha256": digest(lfs_path), "source_lock_sha256": LOCK_SHA256,
            "selected_project_count": 1158, "excluded_project_count": 8}


def command(args, timeout=120, check=True):
    result = subprocess.run([str(arg) for arg in args], text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"exit={result.returncode}: {args!r}\n{result.stdout}")
    return result


def guest(*args, **kwargs):
    return command([sys.executable, LIMA, "shell", "ctpie", *args], **kwargs)


def source_mount_plan(source=None):
    if source is None:
        source = SOURCE
    paths = []

    def visit(directory):
        for path in sorted(directory.iterdir()):
            relative = path.relative_to(source).as_posix()
            if any(relative == local for local in LOCAL_PATHS):
                raise ValueError("Local product already exists in source lower: " + relative)
            ancestor = any(local.startswith(relative + "/") for local in LOCAL_PATHS)
            if path.is_symlink():
                if ancestor:
                    raise ValueError("Local product parent must not be a source symlink: " + relative)
                continue
            if path.is_dir():
                if ancestor:
                    visit(path)
                else:
                    paths.append(relative)

    visit(source)
    plan = {"layout": SOURCE_LAYOUT, "read_only_subtrees": sorted(paths)}
    plan["sha256"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    source_bind_args(plan)
    return plan


def source_bind_args(plan):
    paths = plan.get("read_only_subtrees")
    if plan.get("layout") != SOURCE_LAYOUT or not isinstance(paths, list) or paths != sorted(set(paths)):
        raise ValueError("Invalid source graft plan")
    expected = hashlib.sha256(json.dumps({"layout": SOURCE_LAYOUT, "read_only_subtrees": paths}, sort_keys=True).encode()).hexdigest()
    if plan.get("sha256") != expected:
        raise ValueError("Source graft fingerprint changed")
    args = []
    for relative in paths:
        path = pathlib.PurePosixPath(relative)
        if (not relative or path.is_absolute() or str(path) != relative or ".." in path.parts
                or any(char in relative for char in ":\n\r\0")
                or any(local == relative or local.startswith(relative + "/") for local in LOCAL_PATHS)):
            raise ValueError("Source graft would hide local inputs or escape its source: " + relative)
        args.extend(["-v", SOURCE_GUEST + "/" + relative + ":/source/" + relative + ":ro"])
    return args


def bootstrap_identity(verification):
    keys = ("source_lock_sha256", "selected_projects_sha256", "lfs_verification_sha256")
    if any(not re.fullmatch(r"[0-9a-f]{64}", verification.get(key, "")) for key in keys):
        raise ValueError("Bootstrap cache needs complete source verification fingerprints")
    if verification["source_lock_sha256"] != LOCK_SHA256 or digest(LOCK) != LOCK_SHA256:
        raise ValueError("Bootstrap source lock is not the pinned manifest")
    projects = json.loads(LOCK.read_text())["projects"]
    if any(projects.get(name, {}).get("commit") != revision for name, revision in smoke_compilers.PINS.items()):
        raise ValueError("Bootstrap toolchain pins differ from the locked source")
    return {"schema": 1, "image": IMAGE, "source": {key: verification[key] for key in keys},
            "pins": smoke_compilers.PINS, "container_source": "/source", "container_output": "/out"}


def validate_bootstrap_receipt(previous, verification):
    identity = bootstrap_identity(verification)
    if (previous.get("image") != IMAGE or previous.get("overlay_unmounted") is not True
            or previous.get("build_started") is not True
            or previous.get("status") not in ("dumpvars_passed", "dumpvars_failed")
            or type(previous.get("exit_code")) is not int
            or bootstrap_identity(previous.get("source_verification", {})) != identity):
        raise ValueError("Bootstrap import needs a finished dumpvars run with identical source, image and toolchain pins")
    base = previous.get("guest_artifacts", "")
    if not re.fullmatch(r"/work/android16-config/dumpvars-\d{8}T\d{6}Z-[0-9a-f]{6}", base):
        raise ValueError("Unexpected bootstrap source directory")
    return base, identity


BOOTSTRAP_COPY = r'''
import hashlib,json,os,pathlib,re,shutil,stat,struct,sys,uuid
source=pathlib.Path(sys.argv[1]); target=pathlib.Path(sys.argv[2]); identity=json.loads(sys.argv[3])
if not re.fullmatch(r'/work/android16-config/dumpvars-\d{8}T\d{6}Z-[0-9a-f]{6}',str(source)):
    raise RuntimeError('Unexpected bootstrap source directory')
if not re.fullmatch(r'/work/android16-(?:config/dumpvars|platform/run)-\d{8}T\d{6}Z-[0-9a-f]{6}',str(target)) or source==target:
    raise RuntimeError('Unexpected bootstrap target directory')
for directory in (source,source/'out',target,target/'out'):
    if directory.is_symlink() or directory.resolve()!=directory or not directory.is_dir():
        raise RuntimeError('Bootstrap directory must be a real existing directory')
if (source/'.overlay-owner').exists() or (source/'.overlay-owner').is_symlink():
    raise RuntimeError('Bootstrap source still has an active overlay owner')
if any(line.split()[4]==str(source/'view') for line in pathlib.Path('/proc/self/mountinfo').read_text().splitlines()):
    raise RuntimeError('Bootstrap source view remains mounted')
tools=('microfactory_Linux','soong_ui','mk2rbc','rbcrun','release-config')
names=['.microfactory_Linux_version']
for tool in tools:
    names.extend((tool,'.'+tool+'_hash','.'+tool+'_intermediates'))
files={}; total=0
def add(path):
    global total
    node=path.lstat()
    if not stat.S_ISREG(node.st_mode) or path.is_symlink(): raise RuntimeError('Nonregular bootstrap cache file')
    if node.st_size>128*1024**2: raise RuntimeError('Bootstrap file exceeds 128MiB')
    total+=node.st_size
    if total>1024**3 or len(files)>=20000: raise RuntimeError('Bootstrap cache exceeds copy bounds')
    files[str(path.relative_to(source/'out'))]={'size':node.st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
for name in names:
    src=source/'out'/name; dst=target/'out'/name
    if dst.exists() or dst.is_symlink(): raise RuntimeError('Preserving existing bootstrap output')
    if src.is_symlink(): raise RuntimeError('Bootstrap top-level symlink')
    if name.endswith('_intermediates'):
        if not src.is_dir(): raise RuntimeError('Missing bootstrap intermediates: '+name)
        for directory,subdirs,children in os.walk(src,followlinks=False):
            for child in subdirs:
                if (pathlib.Path(directory)/child).is_symlink(): raise RuntimeError('Bootstrap directory symlink')
            for child in children: add(pathlib.Path(directory)/child)
    else: add(src)
for tool in tools:
    raw=(source/'out'/tool).read_bytes()
    if raw[:7]!=b'\x7fELF\x02\x01\x01' or struct.unpack_from('<H',raw,18)[0]!=62:
        raise RuntimeError('Bootstrap executable is not ELF64 x86_64: '+tool)
    if len((source/'out'/('.'+tool+'_hash')).read_bytes())!=20:
        raise RuntimeError('Invalid microfactory content hash')
if (source/'out'/'.microfactory_Linux_version').read_text().strip()!='3':
    raise RuntimeError('Unsupported microfactory bootstrap version')
stage=target/('bootstrap-stage-'+uuid.uuid4().hex)
stage.mkdir(mode=0o700)
try:
    for relative,entry in files.items():
        dst=stage/relative; dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source/'out'/relative,dst)
        if hashlib.sha256(dst.read_bytes()).hexdigest()!=entry['sha256']:
            raise RuntimeError('Bootstrap copy digest mismatch')
    for directory,subdirs,children in os.walk(stage):
        os.chown(directory,501,1000)
        for child in children: os.chown(pathlib.Path(directory)/child,501,1000)
    for name in names: (stage/name).rename(target/'out'/name)
finally:
    shutil.rmtree(stage)
manifest={'identity':identity,'source':str(source),'files':files,'total_bytes':total}
raw=(json.dumps(manifest,sort_keys=True,indent=2)+'\n').encode()
(target/'bootstrap-import.json').write_bytes(raw)
print(json.dumps({'imported':True,'source':str(source),'files':len(files),'bytes':total,
                  'manifest_sha256':hashlib.sha256(raw).hexdigest(),
                  'identity_sha256':hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest(),
                  'product_configuration_copied':False}))
'''


FINDER_PARAMS = {
    'WorkingDirectory': '/source', 'RootDirs': ['.'], 'FollowSymlinks': False,
    'ExcludeDirs': ['.git', '.repo'], 'PruneFiles': ['.out-dir', '.find-ignore'],
    'IncludeFiles': ['Android.mk', 'AndroidProducts.mk', 'Android.bp', 'CleanSpec.mk', 'OWNERS',
                     'TEST_MAPPING', 'METADATA', 'release_config_map.textproto', 'duplicate_allowlist.txt'],
    'IncludeSuffixes': ['.mk', '.pk8', '.pem', '.avbpubkey'],
    'FilesystemView': 'builder@ct1105-android16',
}


def finder_cache_eligibility(previous, verification, inputs, layout_sha256):
    validate_bootstrap_receipt(previous, verification)
    if (previous.get('status') != 'dumpvars_passed' or previous.get('exit_code') != 0
            or previous.get('configuration_evaluated_and_values_verified') is not True
            or previous.get('container_absent') is not True or previous.get('termination_verified') is not True):
        return {'copied': False, 'reason': 'source_configuration_not_successfully_finished'}
    if not inputs or previous.get('overlay_input_sha256') != inputs:
        return {'copied': False, 'reason': 'local_inputs_differ'}
    if not re.fullmatch(r'[0-9a-f]{64}', layout_sha256 or '') or previous.get('source_layout_sha256') != layout_sha256:
        return {'copied': False, 'reason': 'source_layout_differs'}
    return {'eligible': True}


FINDER_COPY_BODY = r'''
def copy_database():
    srcdir=source/'out/.module_paths'; dstdir=target/'out/.module_paths'
    if dstdir.exists() or dstdir.is_symlink(): raise RuntimeError('Preserving existing target module paths')
    if not srcdir.exists(): return {'copied':False,'reason':'source_index_missing'}
    if srcdir.is_symlink() or srcdir.resolve()!=srcdir or not srcdir.is_dir():
        raise RuntimeError('Source index parent must be a real directory')
    db=srcdir/'files.db'
    try: fd=os.open(db,os.O_RDONLY|os.O_NOFOLLOW)
    except FileNotFoundError: return {'copied':False,'reason':'source_index_missing'}
    with os.fdopen(fd,'rb') as reader:
        before=os.fstat(reader.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0<before.st_size<=256*1024**2:
            raise RuntimeError('Finder database must be regular and at most 256MiB')
        version=reader.readline(65536); params=reader.readline(65536)
        if version!=b'Android finder version 1\n' or not params.endswith(b'\n'):
            return {'copied':False,'reason':'finder_header_differs'}
        try: actual=json.loads(params)
        except (ValueError,UnicodeDecodeError): return {'copied':False,'reason':'finder_header_invalid'}
        if json.dumps(actual,sort_keys=True)!=json.dumps(expected,sort_keys=True):
            return {'copied':False,'reason':'finder_parameters_differ'}
        def hash_reader(handle):
            digest=hashlib.sha256(); count=0
            while True:
                part=handle.read(1024*1024)
                if not part: return digest.hexdigest()
                count+=len(part)
                if count>before.st_size: raise RuntimeError('Source index exceeds initial size')
                digest.update(part)
        reader.seek(0); source_sha=hash_reader(reader); reader.seek(0)
        dstdir.mkdir(mode=0o755); os.chown(dstdir,501,1000)
        temporary=dstdir/('.files.db-'+uuid.uuid4().hex)
        try:
            with temporary.open('xb') as writer:
                remaining=before.st_size
                while remaining:
                    part=reader.read(min(remaining,1024*1024))
                    if not part: raise RuntimeError('Source index became shorter during copy')
                    writer.write(part); remaining-=len(part)
                if reader.read(1): raise RuntimeError('Source index grew during copy')
                writer.flush(); os.fsync(writer.fileno())
            after=os.fstat(reader.fileno())
            fields=lambda value:(value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns)
            if fields(before)!=fields(after): raise RuntimeError('Source index changed during copy')
            with temporary.open('rb') as copied: copied_sha=hash_reader(copied)
            if copied_sha!=source_sha or temporary.stat().st_size!=before.st_size:
                raise RuntimeError('Copied source index digest differs')
            os.chown(temporary,501,1000)
            os.link(temporary,dstdir/'files.db')
            return {'copied':True,'path':'.module_paths/files.db','bytes':before.st_size,
                    'source_sha256':source_sha,'copied_sha256':copied_sha,
                    'header_parameters':actual,'product_configuration_copied':False,'file_lists_copied':False}
        finally:
            if temporary.exists(): temporary.unlink()
print(json.dumps(copy_database()))
'''

FINDER_COPY = r'''
import hashlib,json,os,pathlib,re,shutil,stat,sys,uuid
source=pathlib.Path(sys.argv[1]); target=pathlib.Path(sys.argv[2]); expected=json.loads(sys.argv[3])
if not re.fullmatch(r'/work/android16-config/dumpvars-\d{8}T\d{6}Z-[0-9a-f]{6}',str(source)):
    raise RuntimeError('Unexpected finder source directory')
if not re.fullmatch(r'/work/android16-(?:config/dumpvars|platform/run)-\d{8}T\d{6}Z-[0-9a-f]{6}',str(target)) or source==target:
    raise RuntimeError('Unexpected finder target directory')
for directory in (source,source/'out',target,target/'out'):
    if directory.is_symlink() or directory.resolve()!=directory or not directory.is_dir():
        raise RuntimeError('Finder directory must be a real existing directory')
if (source/'.overlay-owner').exists() or (source/'.overlay-owner').is_symlink():
    raise RuntimeError('Finder source has an active owner')
if any(line.split()[4]==str(source/'view') for line in pathlib.Path('/proc/self/mountinfo').read_text().splitlines()):
    raise RuntimeError('Finder source view remains mounted')
''' + FINDER_COPY_BODY


def import_bootstrap(receipt, verification, guest_base, *, include_finder_cache=False, inputs=None, layout_sha256=None):
    previous = json.loads(receipt.read_text())
    source, identity = validate_bootstrap_receipt(previous, verification)
    container = "ct1105-a16-" + source.rsplit("/", 1)[1]
    listing = guest("sudo", "-n", "nerdctl", "ps", "-a", "--format", "{{.Names}}", check=False)
    if (listing.returncode != 0 or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name)
                                      for name in listing.stdout.splitlines())
            or container in listing.stdout.splitlines()):
        raise RuntimeError("Bootstrap source container absence could not be confirmed")
    result = guest("sudo", "-n", "python3", "-c", BOOTSTRAP_COPY,
                   source, guest_base, json.dumps(identity, sort_keys=True), timeout=180)
    record = json.loads(result.stdout)
    record["receipt_sha256"] = digest(receipt)
    record['finder_cache'] = {'copied': False, 'reason': 'not_requested'}
    if include_finder_cache:
        decision = finder_cache_eligibility(previous, verification, inputs, layout_sha256)
        if decision.get('eligible'):
            result = guest('sudo', '-n', 'python3', '-c', FINDER_COPY, source, guest_base,
                           json.dumps(FINDER_PARAMS, sort_keys=True), timeout=180)
            decision = json.loads(result.stdout)
            if decision.get('copied'):
                if (decision.get('path') != '.module_paths/files.db'
                        or decision.get('source_sha256') != decision.get('copied_sha256')
                        or not re.fullmatch(r'[0-9a-f]{64}', decision.get('source_sha256', ''))
                        or type(decision.get('bytes')) is not int or not 0 < decision['bytes'] <= 256*1024**2
                        or decision.get('header_parameters') != FINDER_PARAMS
                        or decision.get('product_configuration_copied') is not False
                        or decision.get('file_lists_copied') is not False):
                    raise RuntimeError('Unexpected source index copy receipt')
        record['finder_cache'] = decision
    return record


def validate_dumpvars(output):
    expected = {"TARGET_ARCH": "arm", "PRODUCT_NAME": "lineage_ct1105_sb_tv",
                "PLATFORM_SDK_VERSION": "36", "TARGET_RELEASE": ""}
    names = set(expected) | {"PRODUCT_PACKAGES"}
    actual = {}
    for line in output.splitlines():
        name, separator, value = line.partition("=")
        if not separator or name not in names:
            continue
        if name in actual:
            raise ValueError("Duplicate configuration output: " + name)
        tokens = shlex.split(line)
        if len(tokens) != 1 or not tokens[0].startswith(name + "="):
            raise ValueError("Malformed configuration output: " + name)
        actual[name] = tokens[0].split("=", 1)[1]
    for name, value in expected.items():
        if actual.get(name) != value:
            raise ValueError(f"Unexpected {name}: {actual.get(name)!r}; expected {value!r}")
    for app in REQUIRED_APPS:
        if app not in actual.get("PRODUCT_PACKAGES", "").split():
            raise ValueError(app + " is absent from evaluated PRODUCT_PACKAGES")
    return actual


def validate_release_configuration(evidence):
    expected = ["--product", "lineage_ct1105_sb_tv", "--release", "bp4a",
                "--variant", "userdebug", "--maps-file",
                "/out/soong/release-config/maps_list-lineage_ct1105_sb_tv.txt"]
    if (shlex.split(evidence.get("arguments", "")) != expected
            or evidence.get("flags_header") != "# TARGET_RELEASE=bp4a"
            or not re.fullmatch(r"[0-9a-f]{64}", evidence.get("flags_sha256", ""))):
        raise ValueError("Generated product release configuration is not bp4a userdebug")
    return dict(evidence, verified=True, release="bp4a", variant="userdebug")


RELEASE_EVIDENCE = r'''
import hashlib,json,pathlib,sys
base=pathlib.Path(sys.argv[1])/'out/soong/release-config'
args=(base/'args-lineage_ct1105_sb_tv.txt').read_text()
raw=(base/'release_config-lineage_ct1105_sb_tv-bp4a.vars').read_bytes()
print(json.dumps({'arguments':args,'flags_header':raw.decode().splitlines()[0],
                  'flags_sha256':hashlib.sha256(raw).hexdigest()}))
'''


def package_inputs(destination):
    device = TARGET / "device/kaon/ct1105_sb_android16"
    board = (device / "BoardConfig.mk").read_text()
    if "CT1105_SB_ANDROID16_CONFIG_ONLY" not in board or "dumpvars dump-many-vars dumpvar-%" not in board:
        raise ValueError("Configuration-only product guards are missing")
    if "$(error CT1105-SB Android16:" not in (device / "Android.mk").read_text():
        raise ValueError("Full-module guard is missing")
    files = {}
    with tarfile.open(destination, "w") as archive:
        for prefix in LOCAL_PATHS:
            directory = TARGET / (prefix.removeprefix("packages/") if prefix.startswith("packages/") else prefix)
            if not directory.is_dir():
                raise ValueError("Missing local overlay directory: " + prefix)
            for path in sorted(directory.rglob("*")):
                if "__pycache__" in path.parts:
                    continue
                if path.is_symlink():
                    raise ValueError("Build overlay inputs must not contain symlinks")
                if not path.is_file():
                    continue
                relative = prefix + "/" + str(path.relative_to(directory))
                raw = path.read_bytes()
                info = archive.gettarinfo(str(path), arcname=relative)
                info.size = len(raw)
                info.uid = 501
                info.gid = 1000
                info.uname = ""
                info.gname = ""
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(raw))
                files[relative] = hashlib.sha256(raw).hexdigest()
    return files


PREPARE = r'''
import os,pathlib,re,subprocess,sys,tarfile
base=pathlib.Path(sys.argv[1])
owner=sys.argv[2] if len(sys.argv)>2 else None
if owner is not None:
    if not re.fullmatch(r'[0-9a-f]{32}',owner): raise RuntimeError('Invalid overlay owner token')
    if (base/'.overlay-owner').exists() or (base/'.overlay-owner').is_symlink():
        raise RuntimeError('Existing overlay owner must be preserved')
    if any(line.split()[4] == str(base/'view') for line in pathlib.Path('/proc/self/mountinfo').read_text().splitlines()):
        raise RuntimeError('Existing overlay mount must be preserved')
source=pathlib.Path('/mnt/android16-source/android')
options=subprocess.check_output(['findmnt','-n','-o','OPTIONS','/mnt/android16-source'],text=True).strip().split(',')
if 'ro' not in options: raise RuntimeError('Source lower mount must be read-only')
for path in ('upper','work','view','out','out/home'):
    directory=base/path
    directory.mkdir(parents=True,exist_ok=True)
    os.chown(directory,501,1000)
for path in ('device/kaon/ct1105_sb_android16','packages/apps/HomePanelTV','packages/apps/HomeBrowserTV','packages/apps/RemoteHangulIME',
             'packages/apps/TvSettingsDietOverlay','packages/apps/Ct1105RemoteKeyOverlay'):
    if (source/path).exists(): raise RuntimeError('Local product already exists in source lower: '+path)
subprocess.run(['mount','-t','overlay','overlay','-o',
    'lowerdir='+str(source)+',upperdir='+str(base/'upper')+',workdir='+str(base/'work'),str(base/'view')],check=True)
if owner is not None:
    fd=os.open(base/'.overlay-owner',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        if os.write(fd,owner.encode('ascii')) != 32: raise RuntimeError('Incomplete overlay owner marker')
        os.fsync(fd)
    finally: os.close(fd)
os.chown(base/'view',501,1000)
with tarfile.open(base/'overlay-inputs.tar') as archive:
    for member in archive.getmembers():
        path=pathlib.PurePosixPath(member.name)
        if not member.isfile() or path.is_absolute() or '..' in path.parts:
            raise RuntimeError('Unexpected overlay archive entry')
    archive.extractall(base/'view',filter='data')
for prefix in ('device/kaon/ct1105_sb_android16','packages/apps/HomePanelTV','packages/apps/HomeBrowserTV','packages/apps/RemoteHangulIME',
             'packages/apps/TvSettingsDietOverlay','packages/apps/Ct1105RemoteKeyOverlay'):
    for path in (base/'view'/prefix).rglob('*'):
        os.chown(path,501,1000)
    os.chown(base/'view'/prefix,501,1000)
subprocess.run(['findmnt',str(base/'view')],check=True)
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--bootstrap-receipt", type=pathlib.Path)
    parser.add_argument('--reuse-source-index', action='store_true')
    args = parser.parse_args()
    if args.reuse_source_index and not args.bootstrap_receipt:
        parser.error('--reuse-source-index requires --bootstrap-receipt')
    if not 60 <= args.timeout <= 3600:
        parser.error("timeout must be between 60 and 3600 seconds")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    name = "dumpvars-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    local = RUNTIME / name
    local.mkdir()
    record = {"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "requested_mode": "execute" if args.execute else "check",
              "scope": "Configuration-only Soong dumpvars; image/module/OTA/flash guards retained",
              "image": IMAGE, "build_started": False, "image_or_module_build_started": False,
              "container_nofile_limit": 65536,
              "configuration_evaluated_and_values_verified": False,
              "source_lower_writes": False, "device_modified": False}
    guest_base = "/work/android16-config/" + name
    container = "ct1105-a16-" + name
    prepared = False
    process = None
    container_attempted = False
    metadata_guard = None
    stop = StopRequest()
    stop.install()
    try:
        record["source_verification"] = source_gate()
        stop.check()
        record["overlay_input_sha256"] = package_inputs(local / "overlay-inputs.tar")
        mounts = source_mount_plan()
        record["source_grafts"] = mounts
        record["source_layout_sha256"] = mounts["sha256"]
        if args.bootstrap_receipt:
            validate_bootstrap_receipt(json.loads(args.bootstrap_receipt.read_text()), record["source_verification"])
        if not args.execute:
            record["status"] = "ready_for_coordinated_dumpvars_execution"
            return_code = 0
        else:
            metadata_guard = VzMetadataGuard(guest, max_evictions=128, container=container)
            record['metadata_guard'] = metadata_guard.check(force=True)
            record["physical_SSD_free_bytes"] = shutil.disk_usage(ROOT).free
            available = guest("python3", "-c", "import shutil; print(shutil.disk_usage('/work').free)").stdout
            record["guest_output_free_bytes"] = int(available.strip())
            if record["physical_SSD_free_bytes"] < 15 * 1024 ** 3 or record["guest_output_free_bytes"] < 8 * 1024 ** 3:
                raise RuntimeError("Configuration bootstrap needs at least 15 GiB physical SSD and 8 GiB guest output headroom")
            guest("sudo", "-n", "install", "-d", "-m", "0755", "-o", "501", "-g", "1000", guest_base)
            command([sys.executable, LIMA, "copy", local / "overlay-inputs.tar", "ctpie:" + guest_base + "/overlay-inputs.tar"])
            stop.check()
            prepared = True
            record["mount_setup"] = guest("sudo", "-n", "python3", "-c", PREPARE, guest_base).stdout
            stop.check()
            if args.bootstrap_receipt:
                record["bootstrap_cache"] = import_bootstrap(args.bootstrap_receipt, record["source_verification"], guest_base,
                    include_finder_cache=args.reuse_source_index, inputs=record['overlay_input_sha256'], layout_sha256=mounts['sha256'])
            stop.check()
            environment = {
                "OUT_DIR": "/out", "DIST_DIR": "/out/dist",
                "TMPDIR": "/tmp", "GOMAXPROCS": "1", "SOONG_UI_NINJA_ARGS": "-j1",
                "BUILD_USERNAME": "builder", "BUILD_HOSTNAME": "ct1105-android16",
                "CT1105_SB_ANDROID16_CONFIG_ONLY": "true", "TARGET_PRODUCT": "lineage_ct1105_sb_tv",
                "TARGET_RELEASE": "bp4a", "TARGET_BUILD_VARIANT": "userdebug",
            }
            argv = ["sudo", "nerdctl", "run", "--rm", "--name", container,
                    "--hostname", "ct1105-android16",
                    "--platform", "linux/amd64", "--network", "none", "--read-only",
                    "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                    "--user", "501:1000", "--cpus", "1", "--cpuset-cpus", "0", "--memory", "4g",
                    "--ulimit", "nofile=65536:65536",
                    "--pids-limit", "1024", "--tmpfs", "/tmp:rw,exec,size=2g",
                    "-v", guest_base + "/view:/source:rw", "-v", guest_base + "/out:/out:rw",
                    "-v", guest_base + "/out/home:/home/user/:rw",
                    *source_bind_args(mounts),
                    "--workdir", "/source"]
            for key, value in environment.items():
                argv.extend(["--env", key + "=" + value])
            argv.extend([IMAGE, "bash", "build/soong/soong_ui.bash", "--dumpvars-mode",
                         "--vars=TARGET_ARCH PRODUCT_NAME PLATFORM_SDK_VERSION TARGET_RELEASE PRODUCT_PACKAGES"])
            record["environment"] = environment
            record["guest_artifacts"] = guest_base
            record["build_started"] = True
            record["status"] = "configuring"
            started = time.monotonic()
            with (local / 'dumpvars.log').open('wb') as log:
                container_attempted = True
                process = subprocess.Popen([sys.executable, str(LIMA), 'shell', 'ctpie', *argv],
                                           stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                while process.poll() is None:
                    stop.check()
                    record['metadata_guard'] = metadata_guard.check()
                    stop.check()
                    elapsed = time.monotonic() - started
                    record['elapsed_seconds'] = round(elapsed, 1)
                    (local / 'result.json').write_text(json.dumps(record, indent=2) + '\n')
                    if elapsed >= args.timeout:
                        raise TimeoutError('Configuration time bound reached')
                    time.sleep(1)
                stop.check()
            record["exit_code"] = process.returncode
            record["log_sha256"] = digest(local / "dumpvars.log")
            if process.returncode == 0:
                record["configuration_values"] = validate_dumpvars((local / 'dumpvars.log').read_text(errors='replace'))
                evidence = guest("python3", "-c", RELEASE_EVIDENCE, guest_base).stdout
                record["release_configuration"] = validate_release_configuration(json.loads(evidence))
                record["configuration_evaluated_and_values_verified"] = True
            record["status"] = "dumpvars_passed" if process.returncode == 0 else "dumpvars_failed"
            return_code = process.returncode
    except WaitingForSource as error:
        record["status"] = "waiting_for_verified_source"
        record["reason"] = str(error)
        return_code = 3
    except BuildInterrupted as error:
        record.update(status='failed', reason=str(error), interrupted_signal=error.signum)
        return_code = 128 + error.signum
    except (subprocess.TimeoutExpired, TimeoutError) as error:
        output = getattr(error, 'stdout', None)
        if isinstance(output, bytes):
            output = output.decode("utf-8", "replace")
        if output is not None and not (local / 'dumpvars.log').exists():
            (local / "dumpvars.log").write_text(output)
        record["status"] = "timed_out"
        record["reason"] = str(error)
        return_code = 124
    except Exception as error:
        record["status"] = "failed"
        record["reason"] = str(error)
        return_code = 1
    finally:
        if metadata_guard is not None:
            record['metadata_guard'] = metadata_guard.state
        if prepared:
            try:
                record.update(stop_container(guest, container, process, container_attempted))
                if record['termination_verified']:
                    cleanup = guest("sudo", "-n", "umount", guest_base + "/view", check=False)
                    record["overlay_unmounted"] = cleanup.returncode == 0
                else:
                    raise RuntimeError('Container termination unverified; preserving overlay')
            except Exception as error:
                record["cleanup_error"] = str(error)
            if not record.get('termination_verified') or not record.get('overlay_unmounted'):
                record['status'] = 'failed'
                return_code = 1
        try:
            if (local / 'dumpvars.log').exists():
                record['log_sha256'] = digest(local / 'dumpvars.log')
            record['finished_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            (local / "result.json").write_text(json.dumps(record, indent=2) + "\n")
        finally:
            stop.restore()
    print(json.dumps({"status": record["status"], "receipt": str(local / "result.json"),
                      "reason": record.get("reason")}, indent=2))
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
