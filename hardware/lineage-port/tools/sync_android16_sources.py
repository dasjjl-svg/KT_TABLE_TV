#!/usr/bin/env python3
"""Explicit, isolated public-source sync; never starts a build or changes a device.

Adapted from the isolated Android 9 controller, which remains unchanged. Git checkout
verification is deliberately not a claim that Git LFS objects are materialized.
"""
import argparse
import copy
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

import source_workspace as source

PROJECT = source.ROOT
VOLUME = Path('${WORKSPACE_ROOT}')
WORKSPACE = VOLUME / 'lineage-23.2'
CONTROL = WORKSPACE / 'control'
SOURCE = WORKSPACE / 'android'
METADATA = PROJECT / 'runtime/lineage-23.2/source-metadata'
LOCK = METADATA / 'full-manifest-lock.json'
LAUNCHER = PROJECT / 'hardware/tooling/repo/v2.54/repo'
REPO_COMMIT = '97dc5c1bd9527c2abe2183b16a4b7ef037dc34a7'
REPO_SHA256 = '6cba294d6218bbd4a1500598207b3979c752c7a122aef9429e4d7fef688833b5'
LFS = PROJECT / 'hardware/tooling/git-lfs/v3.8.1/git-lfs'
LFS_SHA256 = '74af139fc6f9b039e50e5b860597881e19a2901c126a2ba301173cf784459269'
PROFILE = source.PROFILES['lineage-23.2']
PROJECT_COUNT = 1166
GROUPS = 'default,linux,-darwin,-windows,-infra,-notdefault'
REQUIRED = {'build/make', 'build/soong', 'bionic', 'art', 'system/core', 'hardware/libhardware',
            'vendor/lineage', 'frameworks/base', 'frameworks/native',
            'build/release', 'device/google/atv', 'device/lineage/atv',
            'packages/modules/Connectivity', 'prebuilts/clang/host/linux-x86', 'prebuilts/jdk/jdk21'}
TOOLCHAINS = ['prebuilts/go/linux-x86', 'prebuilts/jdk/jdk21', 'prebuilts/clang/host/linux-x86']
require = source.require


def now():
    return datetime.now(timezone.utc).isoformat()


def safe_path(path):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path and not path.is_symlink()
            and all(not parent.is_symlink() for parent in path.parents), 'Symlink or noncanonical workspace path')
    return path


def read_json(path, maximum=4 * 1024 * 1024):
    safe_path(path)
    require(path.is_file() and path.stat().st_size <= maximum, 'Unsafe metadata file')
    return json.loads(path.read_bytes())


def atomic_json(path, data):
    safe_path(path)
    if path.exists():
        require(path.is_file(), 'Existing output is not a regular file')
    descriptor, temporary = tempfile.mkstemp(prefix='.source-status-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def environment():
    # No user Git configuration, credentials, hooks, or automatic LFS smudge.
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    # repo invokes `git-lfs filter-process --skip` during checkout even though
    # automatic payload downloads are disabled. Supply only the pinned binary.
    env['PATH'] = str(LFS.parent) + os.pathsep + env.get('PATH', '')
    config = [('protocol.file.allow', 'always'), ('protocol.ext.allow', 'never'),
              ('http.followRedirects', 'false'), ('http.lowSpeedLimit', '1'), ('http.lowSpeedTime', '300'),
              ('credential.helper', ''), ('core.hooksPath', os.devnull), ('core.attributesFile', os.devnull),
              ('user.name', 'CT1105 Offline Source'), ('user.email', 'offline-source@invalid')]
    env.update({'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0',
                'GIT_ASKPASS': '/usr/bin/false', 'GIT_LFS_SKIP_SMUDGE': '1', 'GIT_OPTIONAL_LOCKS': '0',
                'GIT_ATTR_NOSYSTEM': '1',
                'REPO_CONFIG_DIR': str(CONTROL), 'TMPDIR': str(CONTROL / 'tmp'), 'LC_ALL': 'C',
                'GIT_CONFIG_COUNT': str(len(config))})
    for number, (key, value) in enumerate(config):
        env['GIT_CONFIG_KEY_' + str(number)] = key
        env['GIT_CONFIG_VALUE_' + str(number)] = value
    return env


def validate_tools():
    for path, expected in ((LAUNCHER, REPO_SHA256), (LFS, LFS_SHA256)):
        safe_path(path)
        require(path.is_file() and path.stat().st_size <= 64 * 1024**2
                and hashlib.sha256(path.read_bytes()).hexdigest() == expected, 'Pinned source tool checksum mismatch')


def command(arguments, directory=CONTROL, timeout=180):
    safe_path(directory)
    require(directory == WORKSPACE or WORKSPACE in directory.parents, 'Command directory outside isolated workspace')
    result = subprocess.run([str(arg) for arg in arguments], cwd=directory, env=environment(),
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    require(result.returncode == 0, 'Command failed: ' + result.stderr.decode(errors='replace')[-1500:])
    return result.stdout


def load_inputs(lock_sha256):
    require(re.fullmatch('[0-9a-f]{64}', lock_sha256) is not None, 'Exact completed lock checksum required')
    safe_path(LOCK)
    require(LOCK.is_file() and LOCK.stat().st_size <= 4 * 1024 * 1024, 'Unsafe lock')
    raw = LOCK.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == lock_sha256, 'Completed source lock checksum mismatch')
    lock = json.loads(raw)
    raw_documents = {}
    for name, digest in PROFILE['documents'].items():
        path = safe_path(METADATA / 'manifests' / name)
        require(path.is_file() and path.stat().st_size <= source.MAX_XML, 'Unsafe pinned manifest')
        raw_documents[name] = path.read_bytes()
        require(hashlib.sha256(raw_documents[name]).hexdigest() == digest, 'Pinned XML checksum mismatch')
    projects, documents = source.manifest_projects(raw_documents['default.xml'], raw_documents.__getitem__)
    require(lock.get('schema') == 1 and lock.get('scope') == 'complete_manifest_metadata_only'
            and lock.get('manifest_repository') == 'https://github.com/LineageOS/android'
            and lock.get('manifest_commit') == PROFILE['manifest_commit']
            and lock.get('manifest_documents') == documents, 'Lock manifest provenance mismatch')
    require(len(projects) == PROJECT_COUNT and lock.get('manifest_project_count') == PROJECT_COUNT
            and lock.get('full_source_locked') is True and lock.get('unresolved_project_count') == 0
            and lock.get('counts') == {'pending': 0, 'resolved': PROJECT_COUNT, 'failed': 0, 'unsupported_remote': 0}
            and isinstance(lock.get('projects'), dict) and set(lock['projects']) == set(projects), 'Incomplete source lock')
    for path, expected in projects.items():
        row = lock['projects'][path]
        require(row.get('path') == path and row.get('name') == expected['name']
                and row.get('revision') == expected['revision']
                and row.get('url') == source.public_url(expected['fetch'], expected['name'])
                and row.get('status') == 'resolved'
                and isinstance(row.get('commit'), str) and re.fullmatch('[0-9a-f]{40}', row['commit']) is not None,
                'Project lock identity mismatch: ' + path)
    return lock, raw_documents


def flattened_manifest(lock, raw_documents):
    flattened = ET.Element('manifest'); paths = set(); destinations = set()
    for name in PROFILE['documents']:
        root = ET.fromstring(raw_documents[name])
        for original in root:
            if original.tag in ('include', 'repo-hooks', 'notice', 'contactinfo'): continue
            require(original.tag in ('remote', 'default', 'project'), 'Unsupported manifest action')
            element = copy.deepcopy(original)
            if element.tag == 'remote':
                if element.get('name') == 'private': continue
                if element.get('name') == 'github': element.set('fetch', 'https://github.com/')
                require(element.get('fetch') in ('https://github.com/', 'https://android.googlesource.com'), 'Non-public remote')
            if element.tag == 'project':
                path = source.safe_relative(element.get('path', element.attrib['name']))
                require(path not in paths and path in lock['projects'], 'Unexpected project path')
                paths.add(path); row = lock['projects'][path]
                require(row['name'] == element.attrib['name'] and re.fullmatch('[0-9a-f]{40}', row['commit']), 'Project mismatch')
                element.set('revision', row['commit']); element.set('clone-depth', '1')
                element.set('sync-c', 'true'); element.set('sync-tags', 'false')
                if row['revision'].startswith('refs/'): element.set('upstream', row['revision'])
                for child in element:
                    require(child.tag in ('copyfile', 'linkfile') and set(child.attrib) == {'src', 'dest'}, 'Unsupported checkout action')
                    source.safe_relative(child.attrib['src']); dest = source.safe_relative(child.attrib['dest'])
                    require(not dest.startswith('.repo/') and dest != '.repo' and dest not in destinations, 'Unsafe checkout destination')
                    destinations.add(dest)
            flattened.append(element)
    require(paths == set(lock['projects']), 'Generated project set mismatch')
    # Copy/link may create build/core, but may not overwrite any project checkout.
    require(not any(dest == path or dest.startswith(path + '/') for dest in destinations for path in paths),
            'Copy/link overlaps another project checkout')
    default = flattened.find('default'); require(default is not None, 'Missing default')
    default.set('sync-j', '2'); default.set('sync-tags', 'false')
    # ElementTree.indent is unavailable on Python 3.8; formatting is not semantic.
    return ET.tostring(flattened, encoding='utf-8', xml_declaration=True) + b'\n'


def prepare_workspace(lock_sha256):
    safe_path(VOLUME); require(VOLUME.is_dir() and VOLUME.is_mount(), 'Dedicated source volume is not mounted')
    safe_path(WORKSPACE)
    require(not WORKSPACE.exists() or WORKSPACE.is_dir(), 'Invalid isolated workspace')
    WORKSPACE.mkdir(exist_ok=True, mode=0o700)
    require(source.case_sensitive(WORKSPACE), 'Case-sensitive source filesystem required')
    safe_path(CONTROL); CONTROL.mkdir(exist_ok=True, mode=0o700)
    identity_path = CONTROL / 'workspace-identity.json'
    identity = {'schema': 1, 'profile': 'lineage-23.2', 'manifest_commit': PROFILE['manifest_commit'],
                'lock_sha256': lock_sha256, 'source': str(SOURCE)}
    if identity_path.exists(): require(read_json(identity_path) == identity, 'Existing workspace identity mismatch')
    else:
        require(not any(CONTROL.iterdir()), 'Existing control directory without identity requires inspection')
        for existing in WORKSPACE.iterdir():
            if existing == CONTROL:
                continue
            if existing.name == 'kernel-source':
                require(existing.is_dir() and not existing.is_symlink(), 'Invalid separate kernel source directory')
                continue
            require(re.fullmatch(r'build-references(?:-run0[234])?', existing.name) is not None
                    and existing.is_dir() and not existing.is_symlink(),
                    'Existing workspace without identity requires inspection')
            reference = read_json(existing / 'source-lock.json')
            require(reference.get('manifest_commit') == PROFILE['manifest_commit']
                    and reference.get('scope') == 'bounded_reference_subset',
                    'Existing reference checkout belongs to another manifest')
        atomic_json(identity_path, identity)
    safe_path(CONTROL / 'tmp'); (CONTROL / 'tmp').mkdir(exist_ok=True, mode=0o700)


def prepare_manifest(lock, raw_documents, lock_sha256):
    raw = flattened_manifest(lock, raw_documents)
    directory = safe_path(CONTROL / 'manifest'); receipt_path = CONTROL / 'manifest-provenance.json'
    if receipt_path.exists():
        receipt = read_json(receipt_path)
        require(receipt.get('source_lock_sha256') == lock_sha256
                and receipt.get('generated_manifest_sha256') == hashlib.sha256(raw).hexdigest()
                and safe_path(directory / 'default.xml').read_bytes() == raw, 'Existing generated manifest changed')
        require(command(['git', 'rev-parse', 'HEAD'], directory).decode().strip() == receipt['generated_commit'], 'Generated manifest HEAD changed')
        return directory
    require(not directory.exists(), 'Incomplete generated manifest requires inspection')
    directory.mkdir(mode=0o700); (directory / 'default.xml').write_bytes(raw)
    command(['git', 'init', '--quiet', '--template=', str(directory)])
    command(['git', 'add', 'default.xml'], directory)
    command(['git', 'commit', '--quiet', '-m', 'Pin isolated Android 16 TV public source commits'], directory)
    atomic_json(receipt_path, {'schema': 1, 'source_lock_sha256': lock_sha256,
                'upstream_manifest_commit': PROFILE['manifest_commit'], 'project_count': len(lock['projects']),
                'generated_manifest_sha256': hashlib.sha256(raw).hexdigest(),
                'generated_commit': command(['git', 'rev-parse', 'HEAD'], directory).decode().strip(),
                'groups': GROUPS, 'repo_commit': REPO_COMMIT, 'repo_hooks_removed': True})
    return directory


def validate_selection(paths, lock):
    require(paths and len(paths) == len(set(paths)) and set(paths) <= set(lock['projects']), 'Invalid selected project set')
    for path in paths: source.safe_relative(path)
    require(REQUIRED <= set(paths), 'Linux ARM32 source selection omitted a required project')
    require(not any('/darwin-' in path for path in paths), 'Excluded Darwin project remains')
    return paths


def validate_manifest_selector(marker, expected):
    # repo v2.54 writes a tiny include manifest instead of the older symlink.
    # Both representations must select only the pinned default.xml.
    if marker.is_symlink():
        require(marker.resolve() == expected, 'Unexpected repo manifest selector')
        return
    safe_path(marker)
    require(marker.is_file() and marker.stat().st_size <= 4096, 'Invalid repo manifest selector')
    raw = marker.read_bytes()
    require(b'<!DOCTYPE' not in raw.upper() and b'<!ENTITY' not in raw.upper(), 'Selector XML declarations refused')
    root = ET.fromstring(raw)
    require(root.tag == 'manifest' and not root.attrib and len(root) == 1
            and root[0].tag == 'include' and root[0].attrib == {'name': 'default.xml'}
            and len(root[0]) == 0, 'Unexpected repo manifest selector')


def init_workspace(manifest, lock):
    safe_path(SOURCE); SOURCE.mkdir(exist_ok=True)
    marker = SOURCE / '.repo/manifest.xml'
    if not marker.exists():
        require(not any(SOURCE.iterdir()), 'Incomplete repo initialization requires inspection')
        with (CONTROL / 'init.log').open('xb') as log:
            result = subprocess.run([sys.executable, str(LAUNCHER), 'init', '-u', manifest.as_uri(),
                '--repo-url=https://gerrit.googlesource.com/git-repo', '--repo-rev=' + REPO_COMMIT,
                '--depth=1', '--partial-clone', '--clone-filter=blob:none', '--no-clone-bundle', '--no-tags', '--groups=' + GROUPS, '--platform=linux', '--quiet'],
                cwd=SOURCE, env=environment(), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, timeout=240)
        require(result.returncode == 0, 'repo init failed; inspect isolated control/init.log')
    validate_manifest_selector(marker, SOURCE / '.repo/manifests/default.xml')
    require(not (SOURCE / '.repo/local_manifest.xml').exists(), 'Legacy local manifest is not permitted')
    local_manifests = SOURCE / '.repo/local_manifests'
    require(not local_manifests.exists() or (not local_manifests.is_symlink() and local_manifests.is_dir()
                                            and not any(local_manifests.iterdir())), 'Unpinned local manifests are not permitted')
    require(command(['git', 'rev-parse', 'HEAD'], SOURCE / '.repo/repo').decode().strip() == REPO_COMMIT, 'repo tool commit mismatch')
    origin = command(['git', 'config', '--get', 'remote.origin.url'], SOURCE / '.repo/manifests.git').decode().strip()
    require(origin == manifest.as_uri(), 'Repo manifest origin differs from isolated generated manifest')
    require(command(['git', 'rev-parse', 'HEAD'], SOURCE / '.repo/manifests').decode().strip()
            == read_json(CONTROL / 'manifest-provenance.json')['generated_commit'], 'Repo manifest revision changed')
    require(safe_path(SOURCE / '.repo/manifests/default.xml').read_bytes() == (manifest / 'default.xml').read_bytes(),
            'Repo working manifest differs from pinned generated manifest')
    require(command(['git', 'config', '--get', 'manifest.groups'], SOURCE / '.repo/manifests.git').decode().strip()
            == GROUPS + ',platform-linux', 'Repo source groups changed')
    paths = command([sys.executable, LAUNCHER, 'list', '--all', '-p'], SOURCE).decode().splitlines()
    return validate_selection(paths, lock)


def free_bytes():
    return min(free_space().values())


def free_space():
    spaces = {}
    for label, path in [('source_volume', VOLUME), ('physical_SSD', PROJECT)]:
        info = os.statvfs(path)
        spaces[label] = info.f_bavail * info.f_frsize
    return spaces


def stop_group(process):
    try:
        os.killpg(process.pid, signal.SIGTERM); process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL); process.wait(timeout=5)
    except ProcessLookupError: pass


def verify_checkouts(paths, lock, progress=None, workers=4, command_runner=None):
    require(type(workers) is int and 1 <= workers <= 4, 'Verification worker limit must be 1 through 4')
    run = command_runner or command
    def verify_one(path):
        try:
            directory = safe_path(SOURCE / path)
            require(run(['git', 'rev-parse', 'HEAD'], directory).decode().strip() == lock['projects'][path]['commit'], 'Checked out commit mismatch')
            require(not run(['git', 'diff', '--raw', '--exit-code', '--no-ext-diff', '--no-textconv', 'HEAD', '--'], directory), 'Tracked checkout changes')
            return path, None
        except Exception as error:
            return path, {'path': path, 'error': str(error)[:500]}
    outcomes = [None] * len(paths)
    def ordered_results():
        return ([row[0] for row in outcomes if row is not None and row[1] is None],
                [row[1] for row in outcomes if row is not None and row[1] is not None])
    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(paths)))) as pool:
        pending = {pool.submit(verify_one, path): index for index, path in enumerate(paths)}
        for scanned, completed in enumerate(as_completed(pending), 1):
            outcomes[pending[completed]] = completed.result()
            if progress is not None and (scanned % 25 == 0 or scanned == len(paths)):
                verified, failures = ordered_results()
                progress(verified, failures, scanned)
    return ordered_results()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock-sha256', required=True)
    parser.add_argument('--action', choices=('prepare', 'prefetch-tools', 'sync', 'verify'), default='prepare')
    parser.add_argument('--local-only', action='store_true')
    parser.add_argument('--min-free-gib', type=int, default=25)
    args = parser.parse_args()
    require(25 <= args.min_free_gib <= 64, 'Free-space margin out of range')
    lock, raw_documents = load_inputs(args.lock_sha256)
    validate_tools()
    prepare_workspace(args.lock_sha256)
    descriptor = os.open(CONTROL / '.controller.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = prepare_manifest(lock, raw_documents, args.lock_sha256)
        if args.action == 'prepare':
            print(json.dumps({'phase': 'manifest_prepared', 'source_code_fetched': False, 'build_ready': False,
                              'manifest': str(manifest), 'source_root': str(SOURCE)})); return 0
        require(free_bytes() >= args.min_free_gib * 1024**3, 'Source volume free-space guard')
        if args.action == 'verify':
            require((SOURCE / '.repo/manifest.xml').exists(), 'Verification requires an initialized source workspace')
        paths = init_workspace(manifest, lock)
        atomic_json(CONTROL / 'selected-projects.json', {'selected': paths, 'excluded': sorted(set(lock['projects']) - set(paths))})
        status = {'schema': 1, 'phase': 'syncing', 'started_at': now(), 'manifest_project_count': len(lock['projects']),
                  'selected_project_count': len(paths), 'excluded_project_count': len(lock['projects']) - len(paths),
                  'groups': GROUPS, 'repo_commit': REPO_COMMIT, 'source_lock_sha256': args.lock_sha256,
                  'source_root': str(SOURCE), 'source_code_executed': False, 'build_started': False,
                  'full_source_synced': False, 'min_free_bytes': args.min_free_gib * 1024**3}
        status_path = CONTROL / 'sync-progress.json'
        if args.action in ('sync', 'prefetch-tools'):
            argv = [sys.executable, str(LAUNCHER), 'sync', '-c', '-j2', '--jobs-network=2', '--jobs-checkout=2',
                    '--no-clone-bundle', '--no-tags', '--retry-fetches=2', '--no-manifest-update', '--optimized-fetch']
            if args.local_only: argv.append('--local-only')
            if args.action == 'prefetch-tools':
                require(set(TOOLCHAINS) <= set(paths), 'Host toolchain project missing from selected source set')
                argv.extend(TOOLCHAINS)
                status['scope'] = 'three_host_toolchains_only'
            safe_path(CONTROL / 'sync.log')
            with (CONTROL / 'sync.log').open('ab') as log:
                process = subprocess.Popen(argv, cwd=SOURCE, env=environment(), stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                status['pid'] = process.pid; atomic_json(status_path, status)
                try:
                    while process.poll() is None:
                        available = free_bytes()
                        if available < status['min_free_bytes']:
                            status['phase'] = 'stopped_free_space_guard'; stop_group(process); break
                        status.update(updated_at=now(), free_bytes=available, free_space=free_space()); atomic_json(status_path, status)
                        time.sleep(5)
                except BaseException:
                    status['phase'] = 'interrupted'; stop_group(process); raise
                finally:
                    status.update(updated_at=now(), repo_exit_code=process.poll()); atomic_json(status_path, status)
            if status['phase'] != 'syncing': return 2
            if process.returncode != 0:
                status['phase'] = 'sync_failed_partial_sources_preserved'; atomic_json(status_path, status); return 2
        status.update(phase='verifying_git_sources', verification_scanned_project_count=0,
                      verified_project_count=0, verification_failures=[], verification_workers=4, updated_at=now())
        atomic_json(status_path, status)
        def verification_progress(verified, failures, scanned):
            status.update(verification_scanned_project_count=scanned, verified_project_count=len(verified),
                          verification_failures=failures, updated_at=now(), free_space=free_space())
            atomic_json(status_path, status)
        verified, failures = verify_checkouts(TOOLCHAINS if args.action == 'prefetch-tools' else paths,
                                             lock, progress=verification_progress)
        if args.action == 'prefetch-tools':
            status.update(phase='toolchain_git_verified' if not failures else 'toolchain_verification_failed',
                          verified_project_count=len(verified), verification_failures=failures,
                          full_source_synced=False, finished_at=now())
            atomic_json(CONTROL / 'toolchain-prefetch.json', status)
            atomic_json(status_path, status)
            print(json.dumps({'phase': status['phase'], 'verified_projects': verified, 'failures': failures}))
            return 0 if not failures else 2
        status.update(phase='git_sources_verified_lfs_pending' if not failures else 'source_verification_failed',
                      verified_project_count=len(verified), verification_failures=failures,
                      synced_scope='selected_linux_default_groups', all_lfs_files_verified=False,
                      full_source_synced=False, finished_at=now())
        atomic_json(status_path, status)
        print(json.dumps({'phase': status['phase'], 'verified_project_count': len(verified),
                          'selected_project_count': len(paths), 'full_source_synced': False}))
        return 0 if not failures else 2
    finally: os.close(descriptor)


if __name__ == '__main__':
    try: raise SystemExit(main())
    except (source.WorkspaceError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        raise SystemExit('Isolated Android 16 source sync refused: ' + str(error))
