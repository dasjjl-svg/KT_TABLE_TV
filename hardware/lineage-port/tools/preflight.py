#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile


PORT = Path(__file__).resolve().parents[1]
PROJECT = PORT.parents[1]


def read_json(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError('missing_or_unsafe_json: ' + str(path))
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError('oversized_json')
    return json.loads(path.read_text())


def tool_version(name):
    executable = shutil.which(name)
    if not executable:
        return {'available': False, 'version': None}
    flag = '-version' if name in ('java', 'javac') else '--version'
    try:
        result = subprocess.run([executable, flag], capture_output=True, text=True, timeout=10)
        output = (result.stdout + result.stderr).strip()
        return {'available': result.returncode == 0, 'version': output.splitlines()[0][:240] if output else ''}
    except (OSError, subprocess.TimeoutExpired):
        return {'available': False, 'version': None}


def environment_errors(system, machine, versions, case_sensitive, source_has_spaces):
    errors = []
    if system != 'Linux':
        errors.append('linux_build_host_required')
    if machine not in ('x86_64', 'amd64'):
        errors.append('x86_64_host_required_for_legacy_prebuilts')
    for tool in ('java', 'javac'):
        data = versions.get(tool, {})
        if not data.get('available') or not re.search(r'\b1\.8\.', data.get('version') or ''):
            errors.append('jdk8_' + tool + '_required')
    python = versions.get('python', {})
    if not python.get('available') or not re.search(r'\b2\.7\.', python.get('version') or ''):
        errors.append('legacy_build_python27_required')
    make = versions.get('make', {})
    match = re.search(r'GNU Make (\d+)\.(\d+)', make.get('version') or '')
    if not make.get('available') or not match or tuple(map(int, match.groups())) < (3, 81):
        errors.append('gnu_make_381_or_newer_required')
    if not versions.get('git', {}).get('available'):
        errors.append('git_required')
    if not case_sensitive:
        errors.append('case_sensitive_build_filesystem_required')
    if source_has_spaces:
        errors.append('source_path_without_whitespace_required_inside_build_host')
    return errors


def case_sensitive(directory):
    with tempfile.TemporaryDirectory(prefix='lineage-fs-', dir=directory) as temporary:
        probe = Path(temporary) / 'CaseProbe'
        probe.write_bytes(b'')
        return not (Path(temporary) / 'caseprobe').exists()


def validate_source_plan(plan, snapshot):
    if plan.get('manifest_commit') != '3053abb15b4427431b42505a13e7465e92fc2920':
        raise ValueError('unexpected_manifest_commit')
    if plan.get('manifest_repository') != 'https://github.com/LineageOS/android':
        raise ValueError('unexpected_manifest_repository')
    if plan.get('branch') != 'cm-14.1' or type(plan.get('full_source_locked')) is not bool:
        raise ValueError('invalid_research_source_plan')
    if hashlib.sha256(snapshot.read_bytes()).hexdigest() != plan.get('manifest_sha256'):
        raise ValueError('manifest_snapshot_hash_mismatch')
    if plan['full_source_locked']:
        relative = Path(plan.get('full_source_lock', ''))
        if relative.is_absolute() or '..' in relative.parts or not relative.parts:
            raise ValueError('invalid_complete_lock_path')
        path = PROJECT / relative
        lock = read_json(path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != plan.get('full_source_lock_sha256'):
            raise ValueError('complete_lock_hash_mismatch')
        validate_complete_lock(lock, plan)


def validate_complete_lock(lock, plan):
    projects = lock.get('projects', {})
    expected = plan.get('manifest_project_count')
    if (type(expected) is not int or expected < 1 or not isinstance(projects, dict)
            or len(projects) != expected or lock.get('manifest_project_count') != expected
            or lock.get('manifest_commit') != plan.get('manifest_commit')
            or lock.get('manifest_repository') != plan.get('manifest_repository')
            or lock.get('full_source_locked') is not True
            or lock.get('unresolved_project_count') != 0):
        raise ValueError('incomplete_source_lock')
    for path, project in projects.items():
        if (project.get('path') != path or project.get('status') != 'resolved'
                or not re.fullmatch(r'[0-9a-f]{40}', project.get('commit', ''))):
            raise ValueError('unresolved_source_project')


def inspect(source_tree=None):
    runtime = PROJECT / 'runtime/lineage-analysis'
    runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
    errors = []
    plan = read_json(PORT / 'source-plan.json')
    snapshot = runtime / 'reference/default-cm-14.1.xml'
    validate_source_plan(plan, snapshot)
    versions = {name: tool_version(name) for name in ('java', 'javac', 'python', 'make', 'git')}
    probe_root = source_tree if source_tree is not None and source_tree.is_dir() else runtime
    sensitive = case_sensitive(probe_root)
    errors.extend(environment_errors(platform.system(), platform.machine(), versions, sensitive,
                                     bool(source_tree and re.search(r'\s', str(source_tree.resolve())))))
    source_checks = {}
    if plan.get('full_source_synced') is not True:
        errors.append('full_lineage_source_sync_unverified')
    if source_tree is None:
        errors.append('full_lineage_source_not_prepared')
    else:
        for name in ('build/envsetup.sh', 'build/core/main.mk', 'vendor/cm/config/common.mk',
                     'frameworks/native/services/surfaceflinger/DisplayHardware/HWComposer_hwc1.cpp'):
            source_checks[name] = (source_tree / name).is_file()
        if not all(source_checks.values()):
            errors.append('incomplete_cm14_source_tree')
    profile_path = PORT / 'device/kaon/ct1105_sb/build-profile.json'
    profile = read_json(profile_path) if profile_path.exists() else None
    if profile is None:
        errors.append('device_profile_missing')
    elif profile.get('build', {}).get('enabled') is not True or profile.get('blockers'):
        errors.append('device_port_integration_incomplete')
    compat_path = runtime / 'compatibility/compatibility.json'
    return {
        'schema': 1, 'device': 'CT1105-SB', 'candidate': 'LineageOS 14.1 / Android 7.1.2',
        'scope': 'offline_port_preparation', 'image_built': False, 'device_modified': False,
        'ready_for_build': not errors, 'ready_for_flash': False,
        'host': {'system': platform.system(), 'machine': platform.machine(), 'tools': versions,
                 'case_sensitive_filesystem': sensitive,
                 'free_bytes': shutil.disk_usage(probe_root).free},
        'manifest_verified': True, 'full_source_locked': plan['full_source_locked'],
        'source_tree_checks': source_checks, 'device_profile_present': profile is not None,
        'compatibility_report_present': compat_path.is_file(),
        'blockers': errors,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source-tree', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = inspect(args.source_tree)
    raw = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor, temporary = tempfile.mkstemp(prefix='.preflight-', dir=args.output.parent)
        try:
            with os.fdopen(descriptor, 'w') as stream:
                stream.write(raw)
            os.replace(temporary, args.output)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    print(raw, end='')
    return 0 if report['ready_for_build'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
