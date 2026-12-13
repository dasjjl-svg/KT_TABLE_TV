#!/usr/bin/env python3
"""Finish and verify only the pinned Android 16 public Git LFS objects."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import sync_android16_sources as sync

LFS = sync.PROJECT / 'hardware/tooling/git-lfs/v3.8.1/git-lfs'
LFS_SHA256 = '74af139fc6f9b039e50e5b860597881e19a2901c126a2ba301173cf784459269'
MAX_OBJECT = 1024 ** 3
MAX_TOTAL = 2 * 1024 ** 3
require = sync.require


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def lfs_command(arguments, directory, timeout=180):
    directory = sync.safe_path(directory)
    require(sync.SOURCE in directory.parents, 'LFS command outside source workspace')
    env = sync.environment()
    env['PATH'] = str(LFS.parent) + os.pathsep + env.get('PATH', '')
    result = subprocess.run([str(arg) for arg in arguments], cwd=directory, env=env,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    require(result.returncode == 0, 'LFS command failed: ' + result.stderr.decode(errors='replace')[-1500:])
    return result.stdout


def validate_ready(status, selection, lock, lock_sha256, identity):
    require(isinstance(status, dict), 'Invalid source verification receipt')
    require(identity == {'schema': 1, 'profile': 'lineage-23.2', 'manifest_commit': sync.PROFILE['manifest_commit'],
                         'lock_sha256': lock_sha256, 'source': str(sync.SOURCE)}, 'Workspace identity mismatch')
    require(isinstance(selection, dict) and set(selection) == {'selected', 'excluded'}
            and isinstance(selection['selected'], list) and isinstance(selection['excluded'], list), 'Invalid source selection')
    paths = sync.validate_selection(selection['selected'], lock)
    require(selection['excluded'] == sorted(set(lock['projects']) - set(paths)), 'Excluded project set mismatch')
    require(status.get('phase') == 'git_sources_verified_lfs_pending'
            and status.get('source_lock_sha256') == lock_sha256 and status.get('source_root') == str(sync.SOURCE)
            and type(status.get('manifest_project_count')) is int and status['manifest_project_count'] == len(lock['projects'])
            and type(status.get('selected_project_count')) is int and status['selected_project_count'] == len(paths)
            and type(status.get('verified_project_count')) is int and status['verified_project_count'] == len(paths)
            and status.get('verification_failures') == [] and status.get('full_source_synced') is False
            and status.get('all_lfs_files_verified') is False, 'Verified Git source receipt required before LFS completion')
    margin = status.get('min_free_bytes')
    require(type(margin) is int and 25 * 1024**3 <= margin <= 64 * 1024**3, 'Invalid disk safety margin')
    return paths


def validate_files(value):
    require(isinstance(value, dict) and 'files' in value, 'Invalid LFS inventory')
    # git-lfs 3.8.1 serializes a known-empty result as {"files":null}; an
    # absent field or another type is not evidence of an empty inventory.
    rows = [] if value['files'] is None else value['files']
    require(isinstance(rows, list) and len(rows) <= 1024, 'Invalid LFS inventory')
    files = []; seen = set()
    for item in rows:
        require(isinstance(item, dict) and isinstance(item.get('name'), str), 'Invalid LFS row')
        name = sync.source.safe_relative(item['name'])
        require(name not in seen and not name.startswith('.repo/') and name != '.repo', 'Duplicate or metadata LFS path')
        seen.add(name)
        require(item.get('oid_type') == 'sha256' and isinstance(item.get('oid'), str)
                and re.fullmatch('[0-9a-f]{64}', item['oid']) is not None
                and type(item.get('size')) is int and 0 < item['size'] <= MAX_OBJECT, 'Invalid LFS object identity')
        files.append({'name': name, 'oid_type': 'sha256', 'oid': item['oid'], 'size': item['size']})
    return files


def expected_endpoint(row):
    require(isinstance(row.get('url'), str) and isinstance(row.get('name'), str)
            and re.fullmatch(r'LineageOS/[A-Za-z0-9_.-]+', row['name']) is not None
            and row['url'] == 'https://github.com/' + row['name'] + '.git', 'Unexpected public LFS origin')
    return 'https://review.lineageos.org/' + row['name'] + '.git/info/lfs'


def validate_materialized(directory, item):
    target = sync.safe_path(directory / item['name'])
    require(directory in target.parents and target.is_file() and target.stat().st_size == item['size']
            and digest(target) == item['oid'], 'Materialized LFS object checksum mismatch')


def validate_checkout_paths(directory, files):
    # Refuse a redirected or absent tracked pointer before git-lfs may replace
    # its working copy. This does not turn a pointer into a verified payload.
    directory = sync.safe_path(directory)
    for item in files:
        target = sync.safe_path(directory / item['name'])
        require(directory in target.parents and target.is_file(), 'Unsafe LFS checkout target')


def classify_candidates(directory, commit, candidates):
    if not candidates:
        return [], []
    override = lfs_command(['git', 'rev-parse', '--git-path', 'info/attributes'], directory).decode().strip()
    override_path = Path(override)
    if not override_path.is_absolute():
        override_path = directory / override_path
    override_path = override_path.resolve()
    require(sync.SOURCE in override_path.parents and not override_path.exists(),
            'Local attribute overrides are not permitted')
    raw_attributes = lfs_command(['git', 'check-attr', '--source=' + commit, '-z', 'filter', '--']
                                 + [item['name'] for item in candidates], directory)
    fields = raw_attributes.split(b'\0')
    require(fields[-1] == b'' and len(fields) == 3 * len(candidates) + 1,
            'Malformed pinned attribute response')
    actual, preserved = [], []
    for index, item in enumerate(candidates):
        name, attribute, value = fields[index * 3:index * 3 + 3]
        require(name == item['name'].encode() and attribute == b'filter'
                and value in (b'lfs', b'unspecified', b'unset'), 'Unexpected pinned filter attribute')
        if value == b'lfs':
            actual.append(item)
            continue
        reference = commit + ':' + item['name']
        size = lfs_command(['git', 'cat-file', '-s', reference], directory).decode().strip()
        require(size.isdecimal() and 0 < int(size) <= 1024, 'Non-LFS pointer blob exceeds its bound')
        original = lfs_command(['git', 'show', reference], directory)
        expected = ('version https://git-lfs.github.com/spec/v1\noid sha256:' + item['oid']
                    + '\nsize ' + str(item['size']) + '\n').encode()
        require(original == expected and len(original) == int(size), 'Non-LFS pointer blob identity mismatch')
        target = sync.safe_path(directory / item['name'])
        require(directory in target.parents and target.is_file() and target.stat().st_size == len(original)
                and target.read_bytes() == original, 'Non-LFS source blob differs from pinned commit')
        preserved.append({'name': item['name'], 'filter_attribute': value.decode(),
                          'reason': 'pointer_syntax_without_lfs_filter_in_pinned_commit',
                          'git_blob_sha256': hashlib.sha256(original).hexdigest(),
                          'git_blob_bytes': len(original), 'unchanged_from_pinned_commit': True,
                          'declared_payload_oid': item['oid'], 'declared_payload_size': item['size']})
    return actual, preserved


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock-sha256', required=True)
    args = parser.parse_args()
    lock, _ = sync.load_inputs(args.lock_sha256)
    sync.safe_path(sync.CONTROL)
    require(sync.CONTROL.is_dir() and sync.safe_path(LFS).is_file() and digest(LFS) == LFS_SHA256,
            'LFS tool or prepared workspace missing')
    descriptor = os.open(sync.CONTROL / '.controller.lock', os.O_RDWR | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        status_path = sync.CONTROL / 'sync-progress.json'
        status = sync.read_json(status_path)
        selection_path = sync.CONTROL / 'selected-projects.json'
        selection = sync.read_json(selection_path)
        identity = sync.read_json(sync.CONTROL / 'workspace-identity.json')
        paths = validate_ready(status, selection, lock, args.lock_sha256, identity)
        report = {'schema': 1, 'phase': 'inventory', 'source_lock_sha256': args.lock_sha256,
                  'selected_projects_sha256': digest(selection_path), 'selected_project_count': len(paths),
                  'tool_version': '3.8.1', 'tool_sha256': LFS_SHA256, 'projects_scanned': 0, 'projects': [],
                  'all_lfs_files_verified': False, 'global_git_config_modified': False,
                  'non_lfs_pointer_blobs': []}
        report_path = sync.CONTROL / 'lfs-verification.json'; total = 0
        for path in paths:
            directory = sync.SOURCE / path
            require(lfs_command(['git', 'rev-parse', 'HEAD'], directory).decode().strip() == lock['projects'][path]['commit'],
                    'Project HEAD changed before LFS inventory')
            inventory = json.loads(lfs_command(['git', 'lfs', 'ls-files', '--json', lock['projects'][path]['commit']], directory, 60))
            files, preserved = classify_candidates(directory, lock['projects'][path]['commit'],
                                                   validate_files(inventory))
            if preserved:
                report['non_lfs_pointer_blobs'].append({'path': path, 'commit': lock['projects'][path]['commit'],
                                                       'files': preserved})
            report['projects_scanned'] += 1
            total += sum(item['size'] for item in files)
            require(total <= MAX_TOTAL, 'Public LFS objects exceed the 2 GiB bound; no automatic expansion')
            if files:
                report['projects'].append({'path': path, 'commit': lock['projects'][path]['commit'], 'files': files, 'verified': False})
            if report['projects_scanned'] % 25 == 0: sync.atomic_json(report_path, report)
        require(sync.free_bytes() >= status['min_free_bytes'] + total * 3, 'Insufficient free space for verified LFS objects')
        report.update(phase='fetching', total_object_bytes=total, lfs_project_count=len(report['projects']))
        sync.atomic_json(report_path, report)
        for item in report['projects']:
            path = item['path']; row = lock['projects'][path]; directory = sync.SOURCE / path
            validate_checkout_paths(directory, item['files'])
            endpoint = expected_endpoint(row)
            pinned = lfs_command(['git', 'config', '--blob', item['commit'] + ':.lfsconfig', '--get', 'lfs.url'], directory).decode().strip()
            require(pinned == endpoint, 'Pinned LFS URL differs from official Lineage endpoint')
            remote = lfs_command(['git', 'remote', 'get-url', 'github'], directory).decode().strip()
            require(remote in (row['url'], row['url'][:-4]), 'Configured LFS Git remote changed')
            for key, value in [('filter.lfs.clean', 'git-lfs clean -- %f'), ('filter.lfs.smudge', 'git-lfs smudge -- %f'),
                               ('filter.lfs.process', 'git-lfs filter-process'), ('filter.lfs.required', 'true'),
                               ('lfs.url', endpoint), ('lfs.concurrenttransfers', '4'), ('lfs.basictransfersonly', 'true')]:
                lfs_command(['git', 'config', '--local', key, value], directory)
            require(sync.free_bytes() >= status['min_free_bytes'] + sum(f['size'] for f in item['files']) * 3,
                    'LFS free-space guard')
            lfs_command(['git', 'lfs', 'fetch', 'github', item['commit']], directory, 600)
            lfs_command(['git', 'lfs', 'checkout', '--'] + [f['name'] for f in item['files']], directory, 120)
            lfs_command(['git', 'lfs', 'fsck', '--objects', '--pointers', item['commit']], directory, 120)
            for file in item['files']:
                validate_materialized(directory, file)
                file.update(materialized_sha256=file['oid'], materialized_size=file['size'], materialized_verified=True)
            item.update(verified=True, download_endpoint=endpoint); sync.atomic_json(report_path, report)
        # LFS clean filters require the pinned executable on PATH for the final
        # tracked-diff check. No shell or downloaded project program is run.
        report.update(phase='final_git_verification', verification_workers=4)
        sync.atomic_json(report_path, report)
        def verification_progress(verified, failures, scanned):
            report.update(final_verification_scanned_project_count=scanned,
                          final_verified_project_count=len(verified), final_verification_failures=failures)
            sync.atomic_json(report_path, report)
        verified, failures = sync.verify_checkouts(paths, lock, progress=verification_progress,
                                                 command_runner=lfs_command)
        report.update(phase='verified' if not failures else 'final_git_verification_failed',
                      all_lfs_files_verified=not failures, final_verified_project_count=len(verified),
                      final_verification_failures=failures, finished_at=sync.now())
        sync.atomic_json(report_path, report)
        require(not failures, 'Final source verification failed; completion not recorded')
        status.update(phase='selected_sources_verified', full_source_synced=True, all_lfs_files_verified=True,
                      selected_projects_sha256=report['selected_projects_sha256'],
                      lfs_project_count=len(report['projects']), lfs_object_bytes=total,
                      lfs_verification=str(report_path), lfs_verification_sha256=digest(report_path), finished_at=sync.now())
        sync.atomic_json(status_path, status)
        print(json.dumps({'phase': status['phase'], 'verified_project_count': len(paths),
                          'lfs_project_count': len(report['projects']), 'lfs_object_bytes': total}))
    finally: os.close(descriptor)


if __name__ == '__main__':
    try: main()
    except (sync.source.WorkspaceError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        raise SystemExit('Isolated Android 16 LFS completion refused: ' + str(error))
