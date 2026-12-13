import hashlib
import json
from pathlib import Path
import re


SOURCE_FILE = 'build/soong/ui/build/soong.go'
SOURCE_COMMIT = '9aa045a2aef10b8089e32e847fed26d9aa3d61be'
SOURCE_SHA256 = '4a195bcd352e6e529a83479420cf27c1a030a31286d855e22d641487f3f4f5f6'
DERIVED_SHA256 = '1e53323a290a12a71adb499b2de82dda810c1d77793542deb7af2caee808b931'
LOCK_SHA256 = '6fd2534dd95bafbe6c32c155fadc89ec74d69dee110cb7252ae942cd5b689313'
ANCHOR = b'\tinvocationEnv := make(map[string]string)\n'
ADDED_LINES = b'\tinvocationEnv["GOMEMLIMIT"] = "5GiB"\n\tinvocationEnv["GOGC"] = "50"\n'
ENVIRONMENT = {'GOMEMLIMIT': '5GiB', 'GOGC': '50'}


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def derive(original):
    if sha256(original) != SOURCE_SHA256 or original.count(ANCHOR) != 1:
        raise ValueError('Go memory overlay requires the exact pinned Soong source')
    return original.replace(ANCHOR, ANCHOR + ADDED_LINES, 1)


def identity(derived_sha256):
    return {'schema': 1, 'name': 'go-memory-5g-gc50', 'source_project': 'build/soong',
            'source_file': SOURCE_FILE, 'source_commit': SOURCE_COMMIT,
            'original_sha256': SOURCE_SHA256, 'derived_sha256': derived_sha256,
            'source_lock_sha256': LOCK_SHA256, 'environment': dict(ENVIRONMENT)}


def fingerprint(profile):
    return sha256(json.dumps(profile, sort_keys=True).encode())


def validate_receipt(profile, digest):
    if profile is None and digest is None:
        return
    if not isinstance(profile, dict) or not re.fullmatch(r'[0-9a-f]{64}', digest or ''):
        raise ValueError('Invalid host tool overlay identity')
    expected = identity(DERIVED_SHA256)
    if json.dumps(profile, sort_keys=True) != json.dumps(expected, sort_keys=True) or fingerprint(profile) != digest:
        raise ValueError('Host tool overlay differs from the pinned memory-only derivation')


def prepare(directory, source_root, lock_file):
    lock = Path(lock_file).read_bytes()
    if sha256(lock) != LOCK_SHA256 or json.loads(lock)['projects']['build/soong']['commit'] != SOURCE_COMMIT:
        raise ValueError('Soong source commit differs from the locked manifest')
    derived = derive((Path(source_root) / SOURCE_FILE).read_bytes())
    profile = identity(sha256(derived))
    digest = fingerprint(profile)
    validate_receipt(profile, digest)
    directory = Path(directory)
    directory.mkdir()
    with (directory / 'soong.go').open('xb') as handle:
        handle.write(derived)
    if sha256((directory / 'soong.go').read_bytes()) != DERIVED_SHA256:
        raise RuntimeError('Staged Go memory source digest changed')
    (directory / 'identity.json').write_text(json.dumps({'profile': profile, 'sha256': digest}, indent=2) + '\n')
    return profile, digest


def guest_file(base):
    if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}', base):
        raise ValueError('Unexpected host overlay directory')
    return base + '/host-tool-overlay/soong.go'


def bind_args(base, profile, digest):
    validate_receipt(profile, digest)
    return [] if profile is None else ['-v', guest_file(base) + ':/source/' + SOURCE_FILE + ':ro']


STAGE_CHECK = r'''
import hashlib,pathlib,re,stat,sys
base=pathlib.Path(sys.argv[1]); expected=sys.argv[2]
if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}',str(base)):
    raise RuntimeError('Unexpected host overlay directory')
for path in (base,base/'host-tool-overlay'):
    if path.is_symlink() or path.resolve()!=path or not path.is_dir():
        raise RuntimeError('Host overlay must be a real directory')
path=base/'host-tool-overlay/soong.go'
if path.is_symlink(): raise RuntimeError('Host overlay file is a symlink')
if path.exists():
    if not stat.S_ISREG(path.stat().st_mode) or path.stat().st_size>1024**2:
        raise RuntimeError('Invalid host overlay file')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
        raise RuntimeError('Existing host overlay has a different digest')
elif len(sys.argv)>3:
    raise RuntimeError('Host overlay copy is missing')
print('host-tool-overlay-verified')
'''


NINJA_PARSE = r'''
def parse_ninja_environment(raw):
    lines=raw.decode().replace('$\n','').splitlines()
    target='/out/soong/build.lineage_ct1105_sb_tv.ninja'
    starts=[i for i,line in enumerate(lines) if line.startswith('build '+target+':')]
    if len(starts)!=1: raise RuntimeError('Expected one primary graph builder in bootstrap.ninja')
    assignments=[]
    for line in lines[starts[0]+1:]:
        if line and not line[0].isspace(): break
        value=line.strip()
        if value.startswith('env = '): assignments.append(value[len('env = '):])
    if len(assignments)!=1: raise RuntimeError('Expected explicit graph memory environment')
    entries=shlex.split(assignments[0]); env=dict(entry.split('=',1) for entry in entries)
    if len(entries)!=2 or env!={'GOMEMLIMIT':'5GiB','GOGC':'50'}:
        raise RuntimeError('Generated graph memory environment differs from the declared overlay')
    return {'present':True,'verified':True,'target':target,'environment':env,
            'bootstrap_ninja_sha256':hashlib.sha256(raw).hexdigest()}
'''
NINJA_CHECK_BODY = NINJA_PARSE + "\nprint(json.dumps(parse_ninja_environment(raw)))\n"

NINJA_READER = r'''
NINJA_MAX_BYTES=32*1024**2
NINJA_WRITE_GRACE_SECONDS=30

def ninja_file_identity(info):
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)

def check_ninja_file(path, required=False, sample_delay=0.05, now=None):
    if not 0 <= sample_delay <= 0.25:
        raise ValueError('Invalid metadata sampling bound')
    def pending(reason, present=True, **details):
        if required:
            raise RuntimeError('Final bootstrap.ninja verification requires a complete stable file: '+reason)
        return dict(present=present,verified=False,pending=True,pending_reason=reason,**details)
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        return pending('not_created',present=False)
    with os.fdopen(fd,'rb') as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size>NINJA_MAX_BYTES:
            raise RuntimeError('Unexpected generated bootstrap.ninja')
        raw=stream.read(NINJA_MAX_BYTES+1)
        after=os.fstat(stream.fileno())
        if len(raw)>NINJA_MAX_BYTES or after.st_size>NINJA_MAX_BYTES:
            raise RuntimeError('Generated bootstrap.ninja exceeds its size bound')
        time.sleep(sample_delay)
        settled=os.fstat(stream.fileno())
        if settled.st_size>NINJA_MAX_BYTES:
            raise RuntimeError('Generated bootstrap.ninja exceeds its size bound')
        try:
            current=path.lstat()
        except FileNotFoundError:
            return pending('removed_during_read',present=False)
        if not stat.S_ISREG(current.st_mode) or current.st_size>NINJA_MAX_BYTES:
            raise RuntimeError('Generated bootstrap.ninja was replaced by an invalid file')
        identities=[ninja_file_identity(info) for info in (before,after,settled,current)]
        if any(value!=identities[0] for value in identities[1:]) or len(raw)!=before.st_size:
            return pending('changed_during_read')
    observed_at=time.time() if now is None else now
    age=observed_at-current.st_mtime
    try:
        result=parse_ninja_environment(raw)
    except (RuntimeError,ValueError,UnicodeError):
        if not required and 0 <= age <= NINJA_WRITE_GRACE_SECONDS:
            return pending('recent_incomplete_write',file_age_seconds=round(age,3),
                           write_grace_seconds=NINJA_WRITE_GRACE_SECONDS,observed_bytes=len(raw))
        raise
    result.update(read_identity_stable=True,required_final_check=required)
    return result
'''

NINJA_CHECK = r'''
import hashlib,json,os,pathlib,re,shlex,stat,sys,time
''' + NINJA_PARSE + NINJA_READER + r'''
if len(sys.argv) not in (2,3) or (len(sys.argv)==3 and sys.argv[2]!='required'):
    raise RuntimeError('Unexpected graph check arguments')
base=pathlib.Path(sys.argv[1])
if not re.fullmatch(r'/work/android16-platform/run-\d{8}T\d{6}Z-[0-9a-f]{6}',str(base)):
    raise RuntimeError('Unexpected graph output directory')
print(json.dumps(check_ninja_file(base/'out/soong/bootstrap.ninja',required=len(sys.argv)==3)))
'''
