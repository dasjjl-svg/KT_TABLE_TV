import hashlib
import json
import os
import ctypes
import sys
from pathlib import Path
import re
import stat
import struct

import graph_memory


SOURCE_FILE = 'build/blueprint/bootstrap/bootstrap.go'
SOURCE_SHA256 = 'ad5166967f368aac362eb6708822ef423da2f7ca80f644bdb0ae6b74e129ad00'
NATIVE_PATH = '/ct1105-native/soong_build'
BUILDER_ANCHOR = b'\t\tprimaryBuilderFile = primaryBuilders[0]\n'
DEPENDENCY_ANCHOR = b'\t\t\tImplicits: i.Implicits,\n'
MAX_BINARY_BYTES = 100 * 1024**2
LOCK_SHA256 = '6fd2534dd95bafbe6c32c155fadc89ec74d69dee110cb7252ae942cd5b689313'
DERIVED_SHA256 = '9873ead9fbdfb7c9ed60eadc0d4a30e06fcfed71c68e806fab5be245f2aea6c7'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def derive(original):
    if digest(original) != SOURCE_SHA256:
        raise ValueError('Native graph dispatch requires the pinned bootstrap source')
    if original.count(BUILDER_ANCHOR) != 1 or original.count(DEPENDENCY_ANCHOR) != 1:
        raise ValueError('Bootstrap primary builder anchors changed')
    derived = original.replace(BUILDER_ANCHOR,
        b'\t\tprimaryBuilderFile = "' + NATIVE_PATH.encode() + b'"\n', 1)
    return derived.replace(DEPENDENCY_ANCHOR,
        b'\t\t\tImplicits: append(append([]string(nil), i.Implicits...), primaryBuilderFile),\n', 1)


def regular_bytes(path, maximum):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Expected a bounded regular input file')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= maximum:
            raise ValueError('Expected a bounded regular input file')
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            raw = stream.read(maximum + 1)
        after = os.fstat(descriptor)
        identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if identity(before) != identity(after) or len(raw) != before.st_size:
            raise ValueError('Input changed during bounded read')
        return raw
    finally:
        os.close(descriptor)


def verify_arm64_binary(path, expected_sha256):
    raw = regular_bytes(path, MAX_BINARY_BYTES)
    if digest(raw) != expected_sha256:
        raise ValueError('Native frontend hash differs from the verified artifact')
    if len(raw) < 64 or raw[:7] != b'\x7fELF\x02\x01\x01':
        raise ValueError('Native frontend must be ELF64 little endian')
    kind, machine, version = struct.unpack_from('<HHI', raw, 16)
    if kind not in (2, 3) or machine != 183 or version != 1:
        raise ValueError('Native frontend must execute as Linux AArch64')
    entry, offset = struct.unpack_from('<QQ', raw, 24)
    header_size, stride, count = struct.unpack_from('<HHH', raw, 52)
    if header_size != 64 or stride != 56 or not 0 < count <= 256 or offset + count * stride > len(raw):
        raise ValueError('Native frontend has invalid ELF program headers')
    executable_entry = False
    for index in range(count):
        p = struct.unpack_from('<II6Q', raw, offset + index * stride)
        if p[0] == 3:
            raise ValueError('Native frontend must be statically linked; no ELF interpreter')
        if p[0] == 1:
            if p[5] > p[6] or p[2] + p[5] > len(raw) or p[3] + p[6] > 2**64:
                raise ValueError('Native frontend has invalid PT_LOAD bounds')
            if p[1] & 1 and p[3] <= entry < p[3] + p[5]:
                executable_entry = True
    if not executable_entry:
        raise ValueError('Native frontend entry is not in a file-backed executable segment')
    return {'sha256': digest(raw), 'bytes': len(raw), 'elf_machine': machine,
            'static_elf_entry_verified': True}


def clone_binary(source, destination):
    if sys.platform != 'darwin':
        return False
    library = ctypes.CDLL(None, use_errno=True)
    function = getattr(library, 'clonefile', None)
    if function is None:
        return False
    function.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int)
    function.restype = ctypes.c_int
    if function(os.fsencode(source), os.fsencode(destination), 0) == 0:
        return True
    if Path(destination).exists() or Path(destination).is_symlink():
        raise ValueError('Failed native binary clone left an unexpected destination')
    return False


def copy_verified_binary(source, destination, expected_sha):
    verify_arm64_binary(source, expected_sha)
    if Path(destination).exists() or Path(destination).is_symlink():
        raise ValueError('Native binary destination already exists')
    cloned = clone_binary(source, destination)
    if not cloned:
        with Path(destination).open('xb') as output:
            output.write(regular_bytes(source, MAX_BINARY_BYTES))
    verified = verify_arm64_binary(destination, expected_sha)
    return {'method': 'clonefile' if cloned else 'bounded_copy', 'verified': verified}


def fingerprint(profile):
    return digest(json.dumps(profile, sort_keys=True).encode())


def execution_fingerprint(memory_sha256, native_sha256):
    for value in (memory_sha256, native_sha256):
        if value is not None and not re.fullmatch(r'[0-9a-f]{64}', value):
            raise ValueError('Invalid host execution component digest')
    return fingerprint({'schema': 1, 'source_lock_sha256': LOCK_SHA256,
                        'original_bootstrap_sha256': SOURCE_SHA256,
                        'memory_overlay_sha256': memory_sha256,
                        'native_dispatch_sha256': native_sha256})


def guest_directory(base):
    if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}', base):
        raise ValueError('Unexpected native dispatch guest directory')
    return base + '/native-graph'


def bind_args(base, profile, profile_sha256):
    validate_identity(profile, profile_sha256)
    if profile is None:
        return []
    directory = guest_directory(base)
    return ['-v', directory + '/bootstrap.go:/source/' + SOURCE_FILE + ':ro',
            '-v', directory + '/soong_build:' + NATIVE_PATH + ':ro']


def validate_identity(profile, profile_sha256):
    if profile is None and profile_sha256 is None:
        return
    if not isinstance(profile, dict) or fingerprint(profile) != profile_sha256:
        raise ValueError('Native dispatch identity digest mismatch')
    expected = {'schema': 1, 'name': 'native-arm64-frontend-x86-host-targets',
                'source_file': SOURCE_FILE, 'source_lock_sha256': LOCK_SHA256,
                'original_sha256': SOURCE_SHA256, 'derived_sha256': DERIVED_SHA256,
                'native_executable': NATIVE_PATH, 'tiny_graph_equivalent': True,
                'full_graph_verified': False}
    for key, value in expected.items():
        if profile.get(key) != value or type(profile.get(key)) is not type(value):
            raise ValueError('Native dispatch fixed identity mismatch: ' + key)
    extra = {'verification_sha256', 'inputs_sha256', 'compile_sha256', 'selection_sha256',
             'comparison_sha256', 'binary_sha256', 'binary_bytes'}
    if set(profile) != set(expected) | extra:
        raise ValueError('Unexpected native dispatch fields')
    if any(not re.fullmatch(r'[0-9a-f]{64}', profile.get(k, '')) for k in extra - {'binary_bytes'}):
        raise ValueError('Invalid native frontend evidence digest')
    if type(profile['binary_bytes']) is not int or not 64 < profile['binary_bytes'] <= MAX_BINARY_BYTES:
        raise ValueError('Invalid native frontend size')


INPUTS_SHA256 = '60ecdc7e509f7737a448ce5f9e6b2c6348b950b4c7a6a0d82160ade2e60b41e6'
BOOTSTRAP_SHA256 = '9fab1a1733ca9b65365f8a0f95c2e97d1486ec1ce24c50533989a0c48a5332ae'
PLUGIN_SHA256 = 'f3ebc02672b8331bd445b60caad749f8e471f78c2b64cf4a0458167237071fe0'


def bounded_path(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise ValueError('Unexpected native evidence relative path')
    root = Path(root).resolve()
    path = root / relative
    if path.resolve() != path:
        raise ValueError('Native evidence path traverses a symbolic link')
    return path


def read_receipt(path, expected=None):
    raw = regular_bytes(path, 4 * 1024**2)
    sha = digest(raw)
    if expected is not None and sha != expected:
        raise ValueError('Native evidence receipt digest mismatch: ' + Path(path).name)
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('Native evidence must be a JSON object')
    return value, sha


def validate_receipts(verification, inputs, compiled, selected, compared):
    if (verification.get('status') != 'native_frontend_tiny_graph_verified'
            or verification.get('tiny_graph_equivalent') is not True
            or verification.get('full_graph_verified') is not False):
        raise ValueError('Native frontend tiny graph verification has not passed')
    if (compiled.get('status') != 'both_frontends_compiled_not_graph_verified'
            or type(compiled.get('exit_code')) is not int or compiled['exit_code'] != 0
            or compiled.get('container_absent') is not True
            or compiled.get('inputs_sha256') != INPUTS_SHA256):
        raise ValueError('Native frontend compilation receipt is not valid')
    checks = [{'arch': arch, 'embedded_files': 5, 'matches': True, 'packages': 134,
               'selected_go_files': 750} for arch in ('amd64', 'arm64')]
    if (selected.get('status') != 'exact_source_selection_passed'
            or selected.get('container_absent') is not True
            or selected.get('original_source_and_compiler_hashes_match') is not True
            or selected.get('inputs_sha256') != INPUTS_SHA256
            or selected.get('checks') != checks):
        raise ValueError('Exact native source selection has not passed')
    if (compared.get('status') != 'tiny_graph_commands_and_dependencies_match'
            or compared.get('original_amd64_vs_derived_amd64') is not True
            or compared.get('derived_amd64_vs_arm64') is not True
            or type(compared.get('probe_dependency_errors')) is not int
            or compared['probe_dependency_errors'] != 0
            or compared.get('full_graph_verified') is not False):
        raise ValueError('Native graph commands and dependencies have not matched')
    if (inputs.get('bootstrap_sha256') != BOOTSTRAP_SHA256
            or inputs.get('plugin_sha256') != PLUGIN_SHA256
            or inputs.get('declared_host') != {'os': 'linux', 'arch': 'amd64', 'HostMusl': False}
            or inputs.get('original_source_changed') is not False
            or inputs.get('product_inputs_changed') is not False
            or len(inputs.get('source_files', [])) != 750
            or len(inputs.get('embedded_files', [])) != 5
            or len(inputs.get('packages', [])) != 134
            or len(inputs.get('patches', [])) != 3):
        raise ValueError('Native frontend exact input closure differs')
    binary = verification.get('binaries', {}).get('arm64')
    if (not isinstance(binary, dict) or binary != compiled.get('binaries', {}).get('arm64')
            or binary.get('elf_machine') != 183):
        raise ValueError('Native frontend binary receipts differ')


def verify_inputs(directory, source_root, inputs):
    for name, expected in (('bootstrap.ninja', BOOTSTRAP_SHA256), ('plugin.go', PLUGIN_SHA256)):
        if digest(regular_bytes(bounded_path(directory, name), 32 * 1024**2)) != expected:
            raise ValueError('Pinned native bootstrap or plugin changed')
    for item in inputs['source_files']:
        if item['source'] == '/out/host/linux-x86/bin/go/soong_build/gen/plugin.go':
            original = bounded_path(directory, 'plugin.go')
        else:
            original = bounded_path(source_root, item['source'])
        if digest(regular_bytes(original, 4 * 1024**2)) != item['source_sha256']:
            raise ValueError('Original native frontend source changed: ' + item['source'])
        derived = regular_bytes(bounded_path(directory / 'stage', item['destination']), 4 * 1024**2)
        if digest(derived) != item['derived_sha256'] or len(derived) != item['bytes']:
            raise ValueError('Derived native frontend source changed: ' + item['source'])
    for item in inputs['embedded_files']:
        for path in (bounded_path(source_root, item['source']),
                     bounded_path(directory / 'stage', item['destination'])):
            raw = regular_bytes(path, 4 * 1024**2)
            if digest(raw) != item['sha256'] or len(raw) != item['bytes']:
                raise ValueError('Native frontend embedded source changed')
    for relative, expected in inputs['compiler'].items():
        raw = regular_bytes(bounded_path(Path(source_root) / 'prebuilts/go/linux-x86', relative), 64 * 1024**2)
        if digest(raw) != expected['sha256'] or len(raw) != expected['bytes']:
            raise ValueError('Native frontend compiler changed')


def prepare(directory, verification_path, source_root):
    verification_path = Path(verification_path)
    evidence = verification_path.parent.resolve()
    verification, verification_sha = read_receipt(verification_path)
    if verification.get('inputs_sha256') != INPUTS_SHA256:
        raise ValueError('Native frontend exact input receipt is not pinned')
    records = {}
    for name in ('inputs', 'compile', 'selection', 'comparison'):
        expected = verification.get(name + '_sha256')
        if not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError('Missing native evidence digest: ' + name)
        records[name], unused = read_receipt(bounded_path(evidence, name + '.json'), expected)
    validate_receipts(verification, records['inputs'], records['compile'], records['selection'], records['comparison'])
    verify_inputs(evidence, Path(source_root), records['inputs'])
    binary = verification['binaries']['arm64']
    path = bounded_path(evidence, 'soong_build.arm64')
    verified = verify_arm64_binary(path, binary['sha256'])
    if verified['bytes'] != binary['bytes']:
        raise ValueError('Native frontend size differs')
    dispatch = derive(regular_bytes(Path(source_root) / SOURCE_FILE, 1024**2))
    if digest(dispatch) != DERIVED_SHA256:
        raise ValueError('Native dispatch derivation differs')
    profile = {'schema': 1, 'name': 'native-arm64-frontend-x86-host-targets',
               'source_file': SOURCE_FILE, 'source_lock_sha256': LOCK_SHA256,
               'original_sha256': SOURCE_SHA256, 'derived_sha256': DERIVED_SHA256,
               'native_executable': NATIVE_PATH, 'tiny_graph_equivalent': True,
               'full_graph_verified': False, 'verification_sha256': verification_sha,
               'binary_sha256': binary['sha256'], 'binary_bytes': binary['bytes']}
    for name in ('inputs', 'compile', 'selection', 'comparison'):
        profile[name + '_sha256'] = verification[name + '_sha256']
    profile_sha = fingerprint(profile)
    validate_identity(profile, profile_sha)
    directory = Path(directory)
    directory.mkdir()
    (directory / 'bootstrap.go').write_bytes(dispatch)
    copied = copy_verified_binary(path, directory / 'soong_build', binary['sha256'])
    (directory / 'soong_build').chmod(0o555)
    (directory / 'profile.json').write_text(json.dumps(profile, indent=2) + '\n')
    (directory / 'binary-copy.json').write_text(json.dumps(copied, indent=2) + '\n')
    for name in ('verification', 'inputs', 'compile', 'selection', 'comparison'):
        source_path = verification_path if name == 'verification' else bounded_path(evidence, name + '.json')
        raw = regular_bytes(source_path, 4 * 1024**2)
        if digest(raw) != profile[name + '_sha256']:
            raise ValueError('Native evidence changed before snapshot')
        (directory / (name + '.json')).write_bytes(raw)
    return profile, profile_sha


def verify_local_execution(build_directory, record, source_root):
    profile = record.get('native_graph_frontend')
    sha = record.get('native_graph_frontend_sha256')
    validate_identity(profile, sha)
    composite = execution_fingerprint(record.get('host_tool_overlay_sha256'), sha)
    if record.get('host_execution_sha256', composite if profile is None else None) != composite:
        raise ValueError('Host execution composite identity mismatch')
    if profile is None:
        return
    directory = bounded_path(build_directory, 'native-graph')
    snapshot, unused = read_receipt(directory / 'profile.json')
    if snapshot != profile:
        raise ValueError('Native profile snapshot differs')
    records = {}
    for name in ('verification', 'inputs', 'compile', 'selection', 'comparison'):
        records[name], unused = read_receipt(directory / (name + '.json'), profile[name + '_sha256'])
    validate_receipts(records['verification'], records['inputs'], records['compile'],
                      records['selection'], records['comparison'])
    if (records['verification']['binaries']['arm64']['sha256'] != profile['binary_sha256']
            or records['verification']['binaries']['arm64']['bytes'] != profile['binary_bytes']):
        raise ValueError('Native profile binary differs from evidence')
    for name in ('inputs', 'compile', 'selection', 'comparison'):
        if records['verification'].get(name + '_sha256') != profile[name + '_sha256']:
            raise ValueError('Native evidence chain differs')
    if profile['inputs_sha256'] != INPUTS_SHA256:
        raise ValueError('Native exact source closure is not pinned')
    dispatch = regular_bytes(directory / 'bootstrap.go', 1024**2)
    original = regular_bytes(Path(source_root) / SOURCE_FILE, 1024**2)
    if dispatch != derive(original) or digest(dispatch) != profile['derived_sha256']:
        raise ValueError('Actual native dispatch file differs')
    binary = verify_arm64_binary(directory / 'soong_build', profile['binary_sha256'])
    if binary['bytes'] != profile['binary_bytes']:
        raise ValueError('Actual native binary size differs')
    runtime = record.get('native_graph_runtime', {})
    if (runtime.get('verified') is not True or runtime.get('builder') != NATIVE_PATH
            or runtime.get('native_frontend_declared_dependency') is not True):
        raise ValueError('Actual native dispatch was not verified at build completion')
    return {'source_and_dispatch_recomputed': True, 'local_binary_verified': binary,
            'tiny_verification_receipt_chain_checked': True, 'host_execution_sha256': composite}


def prepare_dispatch(directory, source_root):
    original = regular_bytes(Path(source_root) / SOURCE_FILE, 1024**2)
    derived = derive(original)
    directory = Path(directory)
    directory.mkdir()
    (directory / 'bootstrap.go').write_bytes(derived)
    result = {
        'schema': 1,
        'status': 'dispatch_overlay_prepared_not_activated',
        'source_file': SOURCE_FILE,
        'original_sha256': digest(original),
        'derived_sha256': digest(derived),
        'native_executable': NATIVE_PATH,
        'native_executable_declared_as_graph_dependency': True,
        'bootstrap_tool_compilation_unchanged': True,
        'original_source_changed': False,
        'native_frontend_verification_required': True,
        'full_graph_verified': False,
        'runner_integrated': False,
    }
    (directory / 'dispatch.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


STAGE_CHECK = r'''
import hashlib,json,os,pathlib,re,stat,sys
base=pathlib.Path(sys.argv[1]); hashes=sys.argv[2:4]
if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}',str(base)):
    raise RuntimeError('Unexpected native dispatch directory')
if len(hashes)!=2 or any(not re.fullmatch(r'[0-9a-f]{64}',x) for x in hashes):
    raise RuntimeError('Invalid native dispatch digests')
directory=base/'native-graph'
for path in (base,directory):
    if path.is_symlink() or path.resolve()!=path or not path.is_dir():
        raise RuntimeError('Native dispatch directories must be real')
present=[]
for name,expected,maximum in zip(('bootstrap.go','soong_build'),hashes,(1024**2,100*1024**2)):
    path=directory/name
    try: fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        if len(sys.argv)>4: raise RuntimeError('Native dispatch file is missing')
        continue
    with os.fdopen(fd,'rb') as stream:
        first=os.fstat(stream.fileno())
        if not stat.S_ISREG(first.st_mode) or not 0<first.st_size<=maximum:
            raise RuntimeError('Invalid native dispatch file')
        raw=stream.read(maximum+1);last=os.fstat(stream.fileno())
    if (first.st_dev,first.st_ino,first.st_size,first.st_mtime_ns,first.st_ctime_ns)!=(last.st_dev,last.st_ino,last.st_size,last.st_mtime_ns,last.st_ctime_ns):
        raise RuntimeError('Native dispatch changed during verification')
    if hashlib.sha256(raw).hexdigest()!=expected:
        raise RuntimeError('Native dispatch digest mismatch')
    if len(sys.argv)>4 and name=='soong_build' and not first.st_mode&0o111:
        raise RuntimeError('Native frontend file is not executable')
    present.append(name)
print(json.dumps({'verified':True,'present':present}))
'''

NINJA_PARSE = r'''
def parse_ninja_environment(raw):
    lines=raw.decode().replace('$\n','').splitlines()
    target='/out/soong/build.lineage_ct1105_sb_tv.ninja'
    starts=[i for i,line in enumerate(lines) if line.startswith('build '+target+':')]
    if len(starts)!=1: raise RuntimeError('Expected one primary graph edge')
    edge=lines[starts[0]].split()
    if '/ct1105-native/soong_build' not in edge:
        raise RuntimeError('Native frontend is not a declared Ninja dependency')
    builders=[]
    for line in lines[starts[0]+1:]:
        if line and not line[0].isspace(): break
        if line.strip().startswith('builder = '): builders.append(line.strip()[len('builder = '):])
    if builders!=['/ct1105-native/soong_build']:
        raise RuntimeError('Graph edge does not dispatch the verified native frontend')
    return {'present':True,'verified':True,'target':target,'builder':builders[0],
            'native_frontend_declared_dependency':True,
            'bootstrap_ninja_sha256':hashlib.sha256(raw).hexdigest()}
'''
NINJA_CHECK = r'''
import hashlib,json,os,pathlib,re,stat,sys,time
''' + NINJA_PARSE + graph_memory.NINJA_READER + r'''
if len(sys.argv) not in (2,3) or (len(sys.argv)==3 and sys.argv[2]!='required'):
    raise RuntimeError('Unexpected native graph check arguments')
base=pathlib.Path(sys.argv[1])
if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}',str(base)):
    raise RuntimeError('Unexpected graph output directory')
print(json.dumps(check_ninja_file(base/'out/soong/bootstrap.ninja',required=len(sys.argv)==3)))
'''
