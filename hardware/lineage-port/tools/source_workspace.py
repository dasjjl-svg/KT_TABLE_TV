#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import urllib.request
import xml.etree.ElementTree as ET


MANIFEST_COMMIT = '3053abb15b4427431b42505a13e7465e92fc2920'
MANIFEST_SHA256 = '1211d1d93b8b515e8e159284e9648ebe600febe06d1efcbae522e5eeec8ac9b7'
SELECTION = {
    'system/core': ['init', 'rootdir', 'libion', 'include'],
    'hardware/libhardware': ['include', 'modules'],
    'build': ['core', 'target'],
    'vendor/cm': ['config', 'build'],
}
ROOT = Path(__file__).resolve().parents[3]
PROFILES = {
    'cm-14.1': {
        'manifest_commit': MANIFEST_COMMIT, 'manifest_sha256': MANIFEST_SHA256,
        'selection': SELECTION,
        'repositories': {path: 'LineageOS/android_' + path.replace('/', '_') for path in SELECTION},
    },
    'lineage-16.0': {
        'manifest_commit': 'e56f933c20b428410d1c53f41e6c0986880cb362',
        'manifest_sha256': '8526b3b2302448be6eefa3cd4a8d3699ae7470dafaba82c61cfe0f620b81b559',
        'documents': {
            'default.xml': '8526b3b2302448be6eefa3cd4a8d3699ae7470dafaba82c61cfe0f620b81b559',
            'snippets/lineage.xml': 'd5b2643db949adc3d0611a6481894487e7e28feee22d71aec129cf23422ac68e',
        },
        'selection': {
            'system/core': ['init', 'rootdir', 'libion', 'include'],
            'hardware/libhardware': ['include', 'modules'],
            'build/make': ['core', 'target'],
            'vendor/lineage': ['config', 'build'],
        },
        'repositories': {
            'system/core': 'LineageOS/android_system_core',
            'hardware/libhardware': 'LineageOS/android_hardware_libhardware',
            'build/make': 'LineageOS/android_build',
            'vendor/lineage': 'LineageOS/android_vendor_lineage',
        },
        'output_roots': [ROOT / 'runtime/lineage-16.0', Path('${WORKSPACE_ROOT}/lineage-16.0')],
    },
    'lineage-23.2': {
        'manifest_commit': '84e40f4b7f32360505019b1fc468392766e5003c',
        'manifest_sha256': 'b75ab6b222c8cbd3be48484b11355852a9db87c8dd1097a3a8af0851055529a6',
        'documents': {
            'default.xml': 'b75ab6b222c8cbd3be48484b11355852a9db87c8dd1097a3a8af0851055529a6',
            'snippets/lineage.xml': '3a5317743730f0c18c7cdaf06a0c5e4f7f9b8c927c8e331cb59e1bdc1e9fbcb3',
        },
        'selection': {
            'build/make': ['core', 'target'],
            'build/soong': ['ui', 'java/config'],
            'build/release': ['build_config', 'flag_declarations', 'flag_values', 'release_configs'],
            'vendor/lineage': ['config', 'build', 'vars'],
            'device/google/atv': ['products'],
            'device/lineage/atv': ['permissions'],
        },
        'repositories': {
            'build/make': 'LineageOS/android_build',
            'build/soong': 'LineageOS/android_build_soong',
            'build/release': 'LineageOS/android_build_release',
            'vendor/lineage': 'LineageOS/android_vendor_lineage',
            'device/google/atv': 'LineageOS/android_device_google_atv',
            'device/lineage/atv': 'LineageOS/android_device_lineage_atv',
        },
        'output_roots': [ROOT / 'runtime/lineage-23.2', Path('${LINEAGE_SOURCE_ROOT}')],
        'allow_internal_reference_symlinks': True,
    },
}
MAX_XML = 2 * 1024 * 1024
MAX_FILES = 10000
MAX_CHECKOUT_BYTES = 128 * 1024 * 1024


class WorkspaceError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise WorkspaceError(message)


def profile_config(profile='cm-14.1'):
    require(profile in PROFILES, 'Unsupported source profile')
    return PROFILES[profile]


def require_profile_output(path, profile='cm-14.1'):
    config = profile_config(profile)
    path = Path(os.path.abspath(path))
    if 'output_roots' not in config:
        return path
    require(any(root in path.parents for root in config['output_roots']),
            'Profile output must stay in the isolated ' + profile + ' workspace')
    require(path.resolve() == path and all(not parent.is_symlink() for parent in path.parents),
            'Profile output ancestors cannot be symbolic links')
    return path


def safe_relative(value):
    require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.+=/-]+', value) is not None, 'Unsafe relative path')
    require(not value.startswith('/') and all(part not in ('', '.', '..', '.git') for part in value.split('/')), 'Path traversal or Git metadata path')
    require(str(PurePosixPath(value)) == value, 'Noncanonical relative path')
    return value


def public_url(fetch, name):
    safe_relative(name)
    if fetch == '..':
        require(name.startswith('LineageOS/') and name.count('/') == 1, 'Unexpected GitHub project owner')
        return 'https://github.com/' + name + '.git'
    if fetch == 'https://android.googlesource.com':
        return fetch + '/' + name
    raise WorkspaceError('Only public LineageOS and AOSP remotes are supported')


def canonical_revision(value):
    require(isinstance(value, str), 'Missing revision')
    if re.fullmatch('[0-9a-f]{40}', value):
        return value
    if value.startswith('refs/heads/') or value.startswith('refs/tags/'):
        suffix = value.split('/', 2)[2]
        safe_relative(suffix)
        require(not suffix.endswith('.lock') and not suffix.endswith('.'), 'Unsafe ref')
        return value
    safe_relative(value)
    return 'refs/heads/' + value


def git(arguments, cwd=None, timeout=180):
    environment = {**{key: value for key, value in os.environ.items() if not key.startswith('GIT_')},
                   'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
                   'GIT_TERMINAL_PROMPT': '0', 'GIT_ASKPASS': '/usr/bin/false', 'LC_ALL': 'C'}
    result = subprocess.run(['git', '-c', 'core.hooksPath=' + os.devnull, '-c', 'protocol.file.allow=never',
                             '-c', 'protocol.ext.allow=never', '-c', 'http.followRedirects=false', *arguments],
                            cwd=cwd, env=environment, capture_output=True, timeout=timeout)
    require(result.returncode == 0, 'Git operation failed: ' + result.stderr.decode(errors='replace')[:2000])
    return result.stdout


def download_manifest(path, profile='cm-14.1'):
    config = profile_config(profile)
    safe_relative(path)
    require(path.endswith('.xml'), 'Manifest includes must be XML')
    if 'documents' in config:
        require(path in config['documents'], 'Unpinned manifest include')
    url = 'https://raw.githubusercontent.com/LineageOS/android/' + config['manifest_commit'] + '/' + path
    with urllib.request.urlopen(url, timeout=30) as response:
        require(response.geturl() == url, 'Manifest download redirect refused')
        raw = response.read(MAX_XML + 1)
    require(len(raw) <= MAX_XML, 'Oversized manifest')
    if 'documents' in config:
        require(hashlib.sha256(raw).hexdigest() == config['documents'][path], 'Manifest document checksum mismatch')
    return raw


def manifest_projects(root_bytes, include_loader):
    documents, roots, active = [], [], set()
    def visit(name, raw):
        safe_relative(name)
        require(len(documents) < 16 and len(raw) <= MAX_XML, 'Manifest include limits exceeded')
        require(name not in active and name not in {item['path'] for item in documents}, 'Repeated or recursive include')
        require(b'<!DOCTYPE' not in raw.upper() and b'<!ENTITY' not in raw.upper(), 'XML declarations are not supported')
        root = ET.fromstring(raw)
        require(root.tag == 'manifest', 'Invalid manifest root')
        active.add(name)
        document = {'path': name, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
        documents.append(document)
        roots.append(root)
        for element in root:
            require(element.tag in ('remote', 'default', 'project', 'include', 'notice', 'repo-hooks', 'contactinfo'), 'Unsupported manifest instruction: ' + element.tag)
            if element.tag == 'contactinfo':
                require(not list(element) and set(element.attrib) == {'bugurl'}
                        and bool(element.attrib['bugurl']) and len(element.attrib['bugurl']) <= 4096,
                        'Unsupported contactinfo metadata')
                document['contactinfo_ignored_for_reference_and_metadata'] = True
            if element.tag == 'repo-hooks':
                require(not list(element) and set(element.attrib) == {'in-project', 'enabled-list'}, 'Unsupported repo-hooks metadata')
                safe_relative(element.attrib['in-project'])
                require(element.attrib['enabled-list'] == 'pre-upload', 'Unsupported repo-hooks event')
                document['repo_hooks_ignored_for_reference_and_metadata'] = True
            if element.tag == 'include':
                child = safe_relative(element.attrib['name'])
                require(child.endswith('.xml'), 'Invalid include name')
                visit(child, include_loader(child))
        active.remove(name)
    visit('default.xml', root_bytes)
    remotes, defaults, projects = {}, [], {}
    for root in roots:
        for remote in root.findall('remote'):
            name = remote.attrib['name']
            require(name not in remotes, 'Duplicate remote definition')
            remotes[name] = remote.attrib
        defaults.extend(element.attrib for element in root.findall('default'))
    require(len(defaults) == 1, 'Exactly one default is supported')
    default = defaults[0]
    for root in roots:
        for project in root.findall('project'):
            require(not project.findall('project'), 'Nested projects are unsupported')
            name = safe_relative(project.attrib['name'])
            path = safe_relative(project.get('path', name))
            require(path not in projects, 'Duplicate project path')
            remote = remotes[project.get('remote', default['remote'])]
            projects[path] = {'path': path, 'name': name, 'fetch': remote['fetch'],
                              'revision': canonical_revision(project.get('revision', remote.get('revision', default.get('revision')))),
                              'copy_link_files_ignored_for_reference_checkout': bool(project.findall('copyfile') or project.findall('linkfile'))}
    return projects, documents


def resolved_commit(revision, listing):
    if re.fullmatch('[0-9a-f]{40}', revision):
        return revision
    entries = {}
    for line in listing.decode('ascii').splitlines():
        fields = line.split('\t')
        require(len(fields) == 2 and re.fullmatch('[0-9a-f]{40}', fields[0]), 'Invalid ls-remote response')
        require(fields[1] in (revision, revision + '^{}') and fields[1] not in entries, 'Ambiguous remote ref')
        entries[fields[1]] = fields[0]
    require(revision in entries, 'Requested ref is not advertised')
    return entries.get(revision + '^{}', entries[revision])


def resolve(manifest, selected, profile='cm-14.1'):
    config = profile_config(profile)
    selection = config['selection']
    manifest = Path(manifest)
    require(manifest.is_file() and not manifest.is_symlink() and manifest.stat().st_size <= MAX_XML, 'Unsafe manifest file')
    raw = manifest.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == config['manifest_sha256'], 'Pinned default manifest checksum mismatch')
    projects, documents = manifest_projects(raw, lambda path: download_manifest(path, profile))
    require(selected and len(set(selected)) == len(selected) and set(selected) <= set(selection), 'Only the bounded reference subset is supported')
    locked = []
    for path in selected:
        project = projects[path]
        require(project['name'] == config['repositories'][path], 'Unexpected reference repository')
        url = public_url(project['fetch'], project['name'])
        revision = project['revision']
        listing = b'' if re.fullmatch('[0-9a-f]{40}', revision) else git(['ls-remote', '--exit-code', url, revision, revision + '^{}'], timeout=45)
        locked.append({'path': path, 'name': project['name'], 'url': url, 'revision': revision,
                       'commit': resolved_commit(revision, listing), 'sparse_directories': selection[path],
                       'copy_link_files_ignored_for_reference_checkout': project['copy_link_files_ignored_for_reference_checkout']})
    return {'schema': 1, 'scope': 'bounded_reference_subset', 'manifest_repository': 'https://github.com/LineageOS/android',
            'manifest_commit': config['manifest_commit'], 'manifest_documents': documents, 'manifest_project_count_with_includes': len(projects),
            'projects': locked, 'selected_project_count': len(locked), 'full_source_synced': False,
            'full_source_locked': False, 'build_ready': False,
            'limitations': ['Sparse source references do not constitute a build tree',
                            'Manifest copyfile/linkfile actions and repo hooks are not executed',
                            'All other manifest projects remain unresolved and unfetched']}


def validate_lock(lock, profile='cm-14.1'):
    config = profile_config(profile)
    selection = config['selection']
    require(lock.get('schema') == 1 and lock.get('scope') == 'bounded_reference_subset', 'Unexpected lock format')
    require(lock.get('manifest_repository') == 'https://github.com/LineageOS/android' and lock.get('manifest_commit') == config['manifest_commit'], 'Unexpected manifest provenance')
    require(lock.get('full_source_synced') is False and lock.get('build_ready') is False, 'Reference-only lock required')
    projects = lock.get('projects', [])
    require(1 <= len(projects) <= len(selection), 'Project count exceeds bounded subset')
    paths = []
    for project in projects:
        path = safe_relative(project['path'])
        require(path in selection and path not in paths, 'Unexpected or duplicate project')
        paths.append(path)
        expected_name = config['repositories'][path]
        require(project['name'] == expected_name, 'Project repository does not match selected path')
        require(project['url'] == public_url('..', expected_name), 'Unexpected repository URL')
        require(re.fullmatch('[0-9a-f]{40}', project['commit']) is not None, 'Commit must be exact')
        require(project['sparse_directories'] == selection[path], 'Unexpected sparse selection')
    return projects


def case_sensitive(parent):
    with tempfile.TemporaryDirectory(prefix='.case-probe-', dir=parent) as temporary:
        path = Path(temporary)
        (path / 'CaseProbe').write_bytes(b'')
        return not (path / 'caseprobe').exists()


def selected_tree(raw, directories, allow_internal_symlinks=False):
    entries = []
    ancestor_directories = {str(parent) for directory in directories
                            for parent in PurePosixPath(directory).parents if str(parent) != '.'}
    for entry in raw.split(b'\x00'):
        if not entry:
            continue
        metadata, path = entry.split(b'\t', 1)
        mode, kind, object_id = metadata.decode('ascii').split(' ')
        path = path.decode('utf-8')
        if ('/' in path and str(PurePosixPath(path).parent) not in ancestor_directories
                and not any(path.startswith(directory + '/') for directory in directories)):
            continue
        safe_relative(path)
        modes = ('100644', '100755', '120000') if allow_internal_symlinks else ('100644', '100755')
        require(mode in modes and kind == 'blob', 'Selected symlink or submodule refused')
        require(re.fullmatch('[0-9a-f]{40}', object_id) is not None, 'Invalid tree object')
        entries.append({'path': path, 'git_blob': object_id, 'mode': mode})
    require(0 < len(entries) <= MAX_FILES, 'Unexpected selected file count')
    return entries


def reference_symlink_target(link, raw):
    require(0 < len(raw) <= 4096, 'Invalid reference symlink length')
    try:
        target = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise WorkspaceError('Non-text reference symlink')
    require(re.fullmatch(r'[A-Za-z0-9_.+=/-]+', target) is not None and not target.startswith('/'),
            'Unsafe reference symlink target')
    parts = list(PurePosixPath(link).parent.parts)
    for part in target.split('/'):
        require(part not in ('', '.git'), 'Unsafe reference symlink component')
        if part == '..':
            require(bool(parts), 'Reference symlink escapes repository')
            parts.pop()
        elif part != '.':
            parts.append(part)
    require(bool(parts), 'Reference symlink resolves to repository root')
    return '/'.join(parts)


def checkout(lock, destination, profile='cm-14.1'):
    projects = validate_lock(lock, profile)
    allow_links = profile_config(profile).get('allow_internal_reference_symlinks', False)
    destination = require_profile_output(destination, profile)
    require(not destination.exists() and not destination.is_symlink(), 'Refusing existing workspace')
    require(destination.parent.is_dir() and not destination.parent.is_symlink(), 'Workspace parent must exist')
    require(case_sensitive(destination.parent), 'Case-sensitive workspace filesystem required')
    destination.mkdir(mode=0o700)
    report = {'schema': 1, 'scope': 'bounded_reference_subset', 'status': 'fetching', 'projects': [],
              'build_ready': False, 'full_source_synced': False, 'executed_source_code': False}
    report_path = destination / 'checkout-report.json'
    (destination / 'source-lock.json').write_text(json.dumps(lock, indent=2) + '\n')
    try:
        for project in projects:
            repository = destination / project['path']
            repository.mkdir(parents=True)
            git(['init', '--quiet', '--template=', str(repository)])
            git(['remote', 'add', 'origin', project['url']], repository)
            git(['config', 'remote.origin.promisor', 'true'], repository)
            git(['config', 'remote.origin.partialclonefilter', 'blob:none'], repository)
            git(['-c', 'protocol.version=2', 'fetch', '--no-tags', '--depth=1', '--filter=blob:none', 'origin', project['commit']], repository)
            require(git(['cat-file', '-t', project['commit']], repository).strip() == b'commit', 'Pinned object is not a commit')
            tree = selected_tree(git(['ls-tree', '-r', '-z', project['commit']], repository),
                                 project['sparse_directories'], allow_links)
            selected = {entry['path']: entry for entry in tree}
            links = {}
            for entry in tree:
                if entry['mode'] != '120000':
                    continue
                raw = git(['cat-file', 'blob', entry['git_blob']], repository)
                target = reference_symlink_target(entry['path'], raw)
                require(target in selected and selected[target]['mode'] in ('100644', '100755'),
                        'Reference symlink target must be a selected regular file')
                links[entry['path']] = raw
            git(['sparse-checkout', 'init', '--cone'], repository)
            git(['sparse-checkout', 'set', '--cone', '--', *project['sparse_directories']], repository)
            git(['checkout', '--quiet', '--detach', project['commit']], repository)
            require(git(['rev-parse', 'HEAD'], repository).decode().strip() == project['commit'], 'Checked out commit mismatch')
            total = 0
            for entry in tree:
                path = repository / entry['path']
                if entry['mode'] == '120000':
                    require(path.is_symlink(), 'Missing reference symlink')
                    raw = os.readlink(path).encode('utf-8')
                    require(raw == links[entry['path']], 'Reference symlink target changed')
                    require(path.resolve() == repository / reference_symlink_target(entry['path'], raw),
                            'Reference symlink resolution mismatch')
                    size = len(raw)
                else:
                    require(path.is_file() and not path.is_symlink(), 'Missing or unsafe checkout file')
                    size = path.stat().st_size
                total += size
                require(size <= 32 * 1024 * 1024 and total <= MAX_CHECKOUT_BYTES, 'Reference checkout size limit exceeded')
                if entry['mode'] != '120000':
                    raw = path.read_bytes()
                require(hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\x00' + raw).hexdigest() == entry['git_blob'], 'Checkout blob checksum mismatch')
            require(not git(['status', '--porcelain', '--untracked-files=all'], repository).strip(), 'Checkout is not clean')
            report['projects'].append({'path': project['path'], 'commit': project['commit'], 'files_verified': len(tree),
                                       'checkout_bytes_verified': total, 'internal_symlinks_verified': len(links),
                                       'sparse_directories': project['sparse_directories']})
            report_path.write_text(json.dumps(report, indent=2) + '\n')
        report['status'] = 'reference_subset_verified'
    except Exception as error:
        report['status'] = 'incomplete_reference_subset'
        report['error'] = str(error)
        raise
    finally:
        report_path.write_text(json.dumps(report, indent=2) + '\n')
    return report_path


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    resolver = commands.add_parser('resolve')
    resolver.add_argument('--profile', choices=sorted(PROFILES), default='cm-14.1')
    resolver.add_argument('--manifest', type=Path, required=True)
    resolver.add_argument('--project', action='append')
    resolver.add_argument('--output', type=Path, required=True)
    fetcher = commands.add_parser('checkout')
    fetcher.add_argument('--profile', choices=sorted(PROFILES), default='cm-14.1')
    fetcher.add_argument('--lock', type=Path, required=True)
    fetcher.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'resolve':
        require_profile_output(args.output, args.profile)
        require(not args.output.exists() and not args.output.is_symlink(), 'Refusing lock overwrite')
        lock = resolve(args.manifest, args.project or list(profile_config(args.profile)['selection']), args.profile)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(lock, indent=2) + '\n')
        print(args.output)
    else:
        require(args.lock.is_file() and not args.lock.is_symlink() and args.lock.stat().st_size <= MAX_XML, 'Unsafe lock file')
        print(checkout(json.loads(args.lock.read_text()), args.destination, args.profile))


if __name__ == '__main__':
    try:
        main()
    except (WorkspaceError, ValueError, KeyError, OSError, subprocess.TimeoutExpired, ET.ParseError) as error:
        raise SystemExit('Source preparation refused: ' + str(error))
