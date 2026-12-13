#!/usr/bin/env python3
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.request

import source_workspace as source


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, data):
    path = Path(path)
    source.require(not path.is_symlink(), 'Progress path cannot be a symlink')
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.manifest-lock-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def verify_literal_commit(url, commit, timeout):
    if url.startswith('https://github.com/LineageOS/') and url.endswith('.git'):
        repository = url[len('https://github.com/'): -4]
        endpoint = 'https://api.github.com/repos/' + repository + '/git/commits/' + commit
        expected_key = 'sha'
    elif url.startswith('https://android.googlesource.com/'):
        endpoint = url + '/+/' + commit + '?format=JSON'
        expected_key = 'commit'
    else:
        raise source.WorkspaceError('Unsupported public commit metadata endpoint')
    request = urllib.request.Request(endpoint, headers={'User-Agent': 'CT1105-Source-Lock-Resolver', 'Accept': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        source.require(response.geturl() == endpoint, 'Commit metadata redirect refused')
        raw = response.read(1024 * 1024 + 1)
    source.require(len(raw) <= 1024 * 1024, 'Commit metadata is oversized')
    if raw.startswith(b")]}'\n"):
        raw = raw[5:]
    metadata = json.loads(raw)
    source.require(metadata.get(expected_key) == commit, 'Literal commit metadata mismatch')
    return commit


def lookup(url, revision, timeout):
    if re.fullmatch('[0-9a-f]{40}', revision):
        return verify_literal_commit(url, revision, timeout), 'public_commit_metadata'
    listing = source.git(['ls-remote', '--exit-code', url, revision, revision + '^{}'], timeout=timeout)
    return source.resolved_commit(revision, listing), 'advertised_ref_with_tag_peeling'


def initialize(projects, documents, profile='cm-14.1'):
    config = source.profile_config(profile)
    rows = {}
    for path, project in projects.items():
        row = {'path': path, 'name': project['name'], 'revision': project['revision'], 'status': 'pending', 'attempts': 0}
        try:
            row['url'] = source.public_url(project['fetch'], project['name'])
        except source.WorkspaceError as error:
            row.update({'status': 'unsupported_remote', 'error': str(error)})
        rows[path] = row
    return {'schema': 1, 'scope': 'complete_manifest_metadata_only', 'manifest_repository': 'https://github.com/LineageOS/android',
            'manifest_commit': config['manifest_commit'], 'manifest_documents': documents,
            'manifest_project_count': len(projects), 'created_at': utc_now(), 'projects': rows,
            'full_source_locked': False, 'full_source_synced': False, 'source_code_fetched': False,
            'build_ready': False, 'resume_count': 0,
            'limitations': ['Per-project refs may be resolved at different times; this is not an atomic multi-repository snapshot',
                            'Advertised tags are peeled; object content and repository checkout are not downloaded here',
                            'A complete commit lock does not establish a working or complete build workspace']}


def resume_state(previous, fresh):
    for key in ('schema', 'scope', 'manifest_repository', 'manifest_commit', 'manifest_documents', 'manifest_project_count'):
        source.require(previous.get(key) == fresh.get(key), 'Resume provenance mismatch: ' + key)
    source.require(set(previous.get('projects', {})) == set(fresh['projects']), 'Resume project set mismatch')
    for path, row in previous['projects'].items():
        template = fresh['projects'][path]
        for key in ('path', 'name', 'url', 'revision'):
            source.require(row.get(key) == template.get(key), 'Resume project mismatch: ' + path)
        source.require(row.get('status') in ('pending', 'resolved', 'failed', 'unsupported_remote'), 'Unexpected resume status')
        source.require(isinstance(row.get('attempts'), int) and row['attempts'] >= 0, 'Invalid attempt count')
        if row['status'] == 'resolved':
            source.require(re.fullmatch('[0-9a-f]{40}', row.get('commit', '')) is not None, 'Invalid locked commit')
    previous['resume_count'] = previous.get('resume_count', 0) + 1
    previous['full_source_synced'] = False
    previous['source_code_fetched'] = False
    previous['build_ready'] = False
    return previous


def summarize(state):
    statuses = [row['status'] for row in state['projects'].values()]
    counts = {status: statuses.count(status) for status in ('pending', 'resolved', 'failed', 'unsupported_remote')}
    state['counts'] = counts
    state['unresolved_project_count'] = len(statuses) - counts['resolved']
    state['full_source_locked'] = bool(statuses) and counts['resolved'] == len(statuses)
    state['status'] = 'all_project_revisions_locked' if state['full_source_locked'] else 'partial_manifest_lock'
    state['updated_at'] = utc_now()


def execute(state, output, concurrency=4, per_request=30, overall=300, lookup_fn=lookup):
    source.require(1 <= concurrency <= 4 and 0 < per_request <= 30 and 0 < overall <= 300, 'Query limits exceeded')
    groups = {}
    for path, row in state['projects'].items():
        if row['status'] in ('pending', 'failed'):
            groups.setdefault((row['url'], row['revision']), []).append(path)
    jobs = iter(groups.items())
    started, deadline = time.monotonic(), time.monotonic() + overall
    state['last_run'] = {'started_at': utc_now(), 'concurrency': concurrency, 'per_request_timeout_seconds': per_request,
                         'overall_limit_seconds': overall, 'unique_queries_available': len(groups), 'queries_completed': 0}
    summarize(state)
    atomic_json(output, state)
    in_flight = {}
    exhausted = False
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        while True:
            while len(in_flight) < concurrency and not exhausted and time.monotonic() < deadline:
                try:
                    (url, revision), paths = next(jobs)
                except StopIteration:
                    exhausted = True
                    break
                timeout = min(per_request, max(0.05, deadline - time.monotonic()))
                future = executor.submit(lookup_fn, url, revision, timeout)
                in_flight[future] = paths
            if not in_flight:
                break
            completed, _ = wait(in_flight, timeout=max(0.05, min(1, deadline - time.monotonic())), return_when=FIRST_COMPLETED)
            for future in completed:
                paths = in_flight.pop(future)
                try:
                    commit, method = future.result()
                    source.require(re.fullmatch('[0-9a-f]{40}', commit) is not None, 'Invalid resolved commit')
                    result = {'status': 'resolved', 'commit': commit, 'verification': method, 'resolved_at': utc_now()}
                except Exception as error:
                    result = {'status': 'failed', 'error': type(error).__name__ + ': ' + str(error)[:1500], 'failed_at': utc_now()}
                for path in paths:
                    row = state['projects'][path]
                    row['attempts'] += 1
                    for obsolete in ('error', 'failed_at', 'commit', 'verification', 'resolved_at'):
                        row.pop(obsolete, None)
                    row.update(result)
                state['last_run']['queries_completed'] += 1
                summarize(state)
                atomic_json(output, state)
    state['last_run'].update({'finished_at': utc_now(), 'elapsed_seconds': round(time.monotonic() - started, 3),
                              'deadline_reached': time.monotonic() >= deadline})
    summarize(state)
    atomic_json(output, state)
    return state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--profile', choices=sorted(source.PROFILES), default='cm-14.1')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--initialize-only', action='store_true', help='Write pinned manifest metadata without querying project refs or fetching source')
    parser.add_argument('--concurrency', type=int, default=4)
    parser.add_argument('--per-request', type=float, default=30)
    parser.add_argument('--overall', type=float, default=300)
    args = parser.parse_args()
    config = source.profile_config(args.profile)
    source.require_profile_output(args.output, args.profile)
    source.require(args.manifest.is_file() and not args.manifest.is_symlink() and args.manifest.stat().st_size <= source.MAX_XML, 'Unsafe manifest file')
    raw = args.manifest.read_bytes()
    source.require(hashlib.sha256(raw).hexdigest() == config['manifest_sha256'], 'Pinned root manifest mismatch')
    projects, documents = source.manifest_projects(raw, lambda path: source.download_manifest(path, args.profile))
    state = initialize(projects, documents, args.profile)
    if args.resume:
        source.require(args.output.is_file() and not args.output.is_symlink() and args.output.stat().st_size <= 4 * 1024 * 1024, 'Unsafe progress file')
        state = resume_state(json.loads(args.output.read_text()), state)
    else:
        source.require(not args.output.exists() and not args.output.is_symlink(), 'Existing progress file requires --resume')
    if args.initialize_only:
        source.require(not args.resume, 'Initialization cannot resume an existing lock')
        summarize(state)
        atomic_json(args.output, state)
        print(json.dumps({'output': str(args.output), 'status': state['status'], 'counts': state['counts'],
                          'full_source_locked': False, 'source_code_fetched': False}, indent=2))
        return 0
    result = execute(state, args.output, args.concurrency, args.per_request, args.overall)
    print(json.dumps({'output': str(args.output), 'status': result['status'], 'counts': result['counts'],
                      'full_source_locked': result['full_source_locked'], 'last_run': result['last_run']}, indent=2))
    return 0 if result['full_source_locked'] else 2


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (source.WorkspaceError, OSError, ValueError, KeyError) as error:
        raise SystemExit('Manifest resolution refused: ' + str(error))
