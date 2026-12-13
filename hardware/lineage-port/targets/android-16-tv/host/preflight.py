#!/usr/bin/env python3
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[5]
TARGET = Path('hardware/lineage-port/targets/android-16-tv')
RUNTIME = Path('runtime/lineage-23.2')
REQUIRED = {'home_panel', 'laftel', 'coupang_play', 'netflix', 'youtube',
            'youtube_music', 'web_browser', 'speech_recognition'}
SOURCE_SPEC = importlib.util.spec_from_file_location(
    'tv16_source_workspace', ROOT / 'hardware/lineage-port/tools/source_workspace.py')
SOURCE = importlib.util.module_from_spec(SOURCE_SPEC)
SOURCE_SPEC.loader.exec_module(SOURCE)


def local_file(root, relative):
    path = Path(relative)
    if path.is_absolute() or '..' in path.parts:
        raise ValueError('Expected a project-relative evidence path')
    candidate = root / path
    if candidate.resolve() != candidate or not candidate.is_file():
        raise ValueError('Missing or redirected evidence: ' + str(relative))
    return candidate


def load(root, relative):
    return json.loads(local_file(root, relative).read_text())


def verified_file(root, row):
    path = local_file(root, row.get('local_path', row.get('path')))
    raw = path.read_bytes()
    if len(raw) != row['bytes'] or hashlib.sha256(raw).hexdigest() != row['sha256']:
        raise ValueError('Source reference changed: ' + str(path.relative_to(root)))


def review_manifest(root, plan):
    pins = SOURCE.profile_config('lineage-23.2')
    if (plan['source_profile'] != 'lineage-23.2' or plan['branch'] != 'lineage-23.2'
            or plan['manifest_commit'] != pins['manifest_commit']
            or plan['manifest_sha256'] != pins['manifest_sha256']):
        raise ValueError('Source plan does not match pinned Android16 manifest')
    rows = plan['manifest_documents']
    by_name = {row['path']: row for row in rows}
    if len(by_name) != len(rows) or set(by_name) != set(pins['documents']):
        raise ValueError('Pinned manifest document set mismatch')
    raw_documents = {}
    for name, row in by_name.items():
        if row['sha256'] != pins['documents'][name]:
            raise ValueError('Pinned manifest document hash mismatch: ' + name)
        verified_file(root, row)
        raw_documents[name] = local_file(root, row['local_path']).read_bytes()
    if plan['manifest_snapshot'] != by_name['default.xml']['local_path']:
        raise ValueError('Root manifest snapshot mismatch')
    projects, documents = SOURCE.manifest_projects(
        raw_documents['default.xml'], lambda name: raw_documents[name])
    if len(projects) != plan['manifest_project_count']:
        raise ValueError('Original manifest project count mismatch')
    expected = {path: {
        'path': path, 'name': row['name'], 'revision': row['revision'],
        'url': SOURCE.public_url(row['fetch'], row['name']),
    } for path, row in projects.items()}
    return {'projects': expected, 'documents': documents}


def review_lock(lock, plan, manifest):
    if lock['manifest_commit'] != plan['manifest_commit']:
        raise ValueError('Manifest lock belongs to another release')
    if lock['manifest_documents'] != manifest['documents']:
        raise ValueError('Manifest lock document provenance mismatch')
    rows = lock['projects']
    if len(rows) != plan['manifest_project_count'] or set(rows) != set(manifest['projects']):
        raise ValueError('Manifest project set mismatch')
    resolved = 0
    for path, row in rows.items():
        if any(row.get(key) != value for key, value in manifest['projects'][path].items()):
            raise ValueError('Original manifest project identity mismatch: ' + path)
        if row['status'] not in ('resolved', 'pending', 'failed', 'unsupported_remote'):
            raise ValueError('Unknown manifest resolution status: ' + path)
        if row['status'] == 'resolved':
            if not re.fullmatch('[0-9a-f]{40}', row.get('commit', '')):
                raise ValueError('Invalid project commit')
            resolved += 1
    for project in plan['selected_projects']:
        row = rows.get(project['path'], {})
        if any(row.get(key) != project[key] for key in ('path', 'name', 'url', 'revision')):
            raise ValueError('Selected project repository mismatch')
        if row.get('status') == 'resolved' and row['commit'] != project['commit']:
            raise ValueError('Selected reference no longer matches locked source: ' + project['path'])
    complete = resolved == len(rows) and bool(rows)
    if bool(lock['full_source_locked']) != complete:
        raise ValueError('Manifest completion flag disagrees with project records')
    return {'resolved': resolved, 'total': len(rows), 'complete': complete}


def review_reference_contract(index, plan, contract):
    if (index['manifest_commit'] != plan['manifest_commit'] or index['branch'] != plan['branch']
            or index['android'] != plan['android_baseline']):
        raise ValueError('Reference index belongs to another source version')
    document_keys = ('path', 'local_path', 'sha256', 'bytes')
    documents = lambda rows: [{key: row[key] for key in document_keys} for row in rows]
    if documents(index['manifest_documents']) != documents(plan['manifest_documents']):
        raise ValueError('Reference index manifest provenance mismatch')
    selected = {row['path']: row for row in plan['selected_projects']}
    indexed = {row['path']: row for row in index['selected_projects']}
    if (len(selected) != len(plan['selected_projects']) or len(indexed) != len(index['selected_projects'])
            or set(selected) != set(indexed)):
        raise ValueError('Reference selected project set mismatch')
    for path, row in selected.items():
        if any(indexed[path].get(key) != row[key] for key in ('path', 'name', 'url', 'revision', 'commit')):
            raise ValueError('Reference index selected commit mismatch: ' + path)
    files = index['files']
    paths = [row['path'] for row in files]
    if (len(paths) != len(set(paths)) or len(paths) != plan['selected_reference_file_count']
            or len(plan['source_reference_paths']) != len(paths)
            or set(paths) != set(plan['source_reference_paths'])):
        raise ValueError('Source reference file set mismatch')
    for row in files:
        project = selected.get(row['project_path'])
        if (project is None or row['repository'] != project['name']
                or row['commit'] != project['commit']):
            raise ValueError('Reference file source commit mismatch: ' + row['path'])
        expected_url = 'https://github.com/{}/blob/{}/{}'.format(
            project['name'], project['commit'], row['repository_path'])
        if row['url'] != expected_url:
            raise ValueError('Reference file source URL mismatch: ' + row['path'])
    by_repository = {row['name']: row['commit'] for row in selected.values()}
    for repository, commit in contract['source_commits'].items():
        if by_repository.get(repository) != commit:
            raise ValueError('Product contract source commit mismatch: ' + repository)
    if contract['lineage_branch'] != plan['branch'] or str(contract['android_version']) != plan['android_baseline']:
        raise ValueError('Product contract source version mismatch')


def review_requirements(profile, contract, plan):
    ids = [item['id'] for item in profile['user_required_experiences']]
    if len(ids) != len(set(ids)) or set(ids) != REQUIRED:
        raise ValueError('Required user experiences changed')
    if not REQUIRED <= set(profile['acceptance']['required_workloads']):
        raise ValueError('A required experience has no acceptance workload')
    if profile['android_version'] != '16' or plan['android_baseline'] != '16':
        raise ValueError('Android version mismatch')
    if plan['build_selection']['product'] != contract['product']:
        raise ValueError('Build selection does not match product definition')
    if plan['build_selection']['release'] != contract['target_release_candidate']:
        raise ValueError('Release configuration mismatch')
    if profile['image_budget_bytes'] != contract['layout']['system_partition_bytes']:
        raise ValueError('System partition budget mismatch')
    return ids


def host_snapshot(root):
    memory = None
    if platform.system() == 'Darwin':
        result = subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True,
                                text=True, timeout=5, check=True)
        memory = int(result.stdout)
    elif Path('/proc/meminfo').is_file():
        match = re.search(r'^MemTotal:\s+(\d+)\s+kB$', Path('/proc/meminfo').read_text(), re.M)
        if match:
            memory = int(match.group(1)) * 1024
    free = shutil.disk_usage(root).free
    return {
        'os': platform.system(), 'architecture': platform.machine(),
        'ram_bytes': memory, 'project_filesystem_free_bytes': free,
        'native_supported_build_host': platform.system() == 'Linux' and platform.machine() in ('x86_64', 'amd64'),
        'isolated_android16_build_host_verified': False,
        'source_and_output_budget_verified': False,
        'generic_upstream_workstation_guidance': {
            'source': 'https://source.android.com/docs/setup/start/requirements',
            'checked_on': '2026-11-14',
            'scope': 'current_AOSP_workstation_guidance_not_measured_CT1105_slim_build_minimum',
            'free_disk_bytes': 400_000_000_000, 'ram_bytes': 64_000_000_000,
            'free_disk_meets_guidance': free >= 400_000_000_000,
            'ram_meets_guidance': memory >= 64_000_000_000 if memory is not None else None,
        },
        'sparse_volume_reported_free_space_is_not_added_to_physical_SSD_capacity': True,
    }


def run(root):
    plan = load(root, TARGET / 'source-plan.json')
    profile = load(root, TARGET / 'slim-profile.json')
    contract = load(root, TARGET / 'device/kaon/ct1105_sb_android16/build-contract.json')
    ids = review_requirements(profile, contract, plan)
    manifest = review_manifest(root, plan)
    index_path = local_file(root, plan['source_reference_index'])
    if hashlib.sha256(index_path.read_bytes()).hexdigest() != plan['source_reference_index_sha256']:
        raise ValueError('Source reference index changed')
    index = json.loads(index_path.read_text())
    review_reference_contract(index, plan, contract)
    for row in index['manifest_documents'] + index['files']:
        verified_file(root, row)
    if len(index['files']) != plan['selected_reference_file_count']:
        raise ValueError('Source reference count mismatch')
    lock = review_lock(load(root, plan['full_source_lock']), plan, manifest)
    release_path = plan['build_selection']['release_verified_in']
    if release_path not in plan['source_reference_paths']:
        raise ValueError('Release selection has no pinned source reference')
    release = re.search(r'^aosp_target_release=([a-zA-Z0-9_]+)$',
                        local_file(root, release_path).read_text(), re.M)
    if not release or release.group(1) != plan['build_selection']['release']:
        raise ValueError('Release selection differs from pinned Lineage source')
    evidence_path = RUNTIME / 'compatibility/run01/analysis.json'
    compatibility = {'available': (root / evidence_path).is_file(), 'path': str(evidence_path)}
    if compatibility['available']:
        compatibility['sha256'] = hashlib.sha256(local_file(root, evidence_path).read_bytes()).hexdigest()
    return {
        'schema': 1, 'checked_at': datetime.now(timezone.utc).isoformat(),
        'status': 'preparation_consistent_full_build_not_ready',
        'required_experiences': ids,
        'source_manifest_lock': lock,
        'pinned_source_files_rehashed': len(index['manifest_documents']) + len(index['files']),
        'host': host_snapshot(root),
        'compatibility_evidence': compatibility,
        'remaining': [
            'full_source_checkout_and_branch_matched_build_environment',
            'modern_64bit_board_kernel_Binder_and_HISilicon_drivers',
            'Android16_graphics_audio_microphone_codec_network_and_DRM_integration',
            'system_image_fits_existing_800MiB_partition',
            'manufacturer_boot_acceptance_and_independent_restore',
            'requested_apps_login_playback_remote_and_Korean_voice_tests',
        ],
        'full_product_graph_verified': False,
        'build_ready': False, 'firmware_written': False, 'flash_ready': False,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = run(ROOT)
    raw = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        destination = args.output.absolute()
        if ROOT / RUNTIME not in destination.parents or destination.resolve() != destination:
            raise ValueError('Output must remain in the Android16 runtime workspace')
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(raw)
    print(raw, end='')


if __name__ == '__main__':
    main()
