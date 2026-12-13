#!/usr/bin/env python3
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import stat


HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


STAGE = load('platform_archive_stage', 'stage_vendor.py')
ELF = load('platform_archive_elf', 'elf_abi.py')
CLOSURE = load('platform_archive_closure', 'collect_abi_closure.py')
PREFIX = 'target/product/generic/'
PATHS = {PREFIX + p for p in ('root/init', 'system/bin/linker', 'system/bin/surfaceflinger',
                              'system/bin/audioserver', 'system/lib/libaudioflinger.so')}
MAX_BINARY = 64 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
MAX_LOG_TAIL = 2 * 1024 * 1024
require = STAGE.require


def pinned(path, expected):
    require(isinstance(expected, str) and re.fullmatch('[0-9a-f]{64}', expected), 'sha256_required')
    raw = STAGE.read_regular(path, STAGE.MAX_MANIFEST)
    require(STAGE.digest(raw) == expected, 'manifest_or_receipt_hash_mismatch: ' + str(path))
    return raw, json.loads(raw)


def log_tail(path):
    path = STAGE.no_symlinks(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and
                0 < before.st_size <= 1024 * 1024 * 1024, 'invalid_build_log')
        start = max(0, before.st_size - MAX_LOG_TAIL)
        stream.seek(start)
        raw = stream.read(MAX_LOG_TAIL + 1)
        after = os.fstat(stream.fileno())
    require((before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), 'build_log_still_changing')
    require(len(raw) == before.st_size - start, 'log_tail_length_mismatch')
    return raw, {'source_bytes': before.st_size, 'start_offset': start,
                 'saved_bytes': len(raw), 'truncated': start != 0}


def collect(build, output, platform_hash, seed_hash, receipt, receipt_hash,
            container, container_hash, reference_manifest, reference_hash):
    build, output = STAGE.no_symlinks(build), STAGE.no_symlinks(output)
    require(not output.exists() and output.parent.is_dir(), 'fresh_output_directory_required')
    require(build != output and build not in output.parents and output not in build.parents,
            'output_must_be_separate_from_build')
    raw_platform, platform = pinned(build / 'platform-services.json', platform_hash)
    require(platform.get('status') == 'generic_arm32_platform_services_built' and
            platform.get('product') == 'aosp_arm-eng' and platform.get('seed_libraries_unchanged') is True,
            'completed_generic_platform_build_required')
    for field in ('ct_rom_built', 'device_modified', 'runtime_verified', 'audio_patch_applied'):
        require(platform.get(field) is False, 'unexpected_platform_claim: ' + field)
    require(platform.get('seed_manifest_sha256') == seed_hash and
            platform.get('source_verification_receipt_sha256') == receipt_hash,
            'platform_provenance_mismatch')
    raw_seed, seed = pinned(build / 'abi-libraries.json', seed_hash)
    require(seed.get('status') == 'generic_arm32_reference_libraries_built' and
            seed.get('source_verification_receipt_sha256') == receipt_hash and
            isinstance(seed.get('libraries'), list) and len(seed['libraries']) == 21,
            'matching_21_seed_manifest_required')
    raw_receipt, source_receipt = pinned(receipt, receipt_hash)
    require(source_receipt.get('phase') == 'verified' and
            source_receipt.get('full_source_verified') is True and
            source_receipt.get('source_and_original_index_writes_allowed') is False and
            source_receipt.get('verified_project_count') == 562, 'verified_readonly_source_receipt_required')
    raw_container, observed = pinned(container, container_hash)
    require(observed.get('readonlyRootfs') is True and observed.get('networkMode') == 'none' and
            observed.get('privileged') is False and observed.get('passedThroughDevices') in (None, []) and
            observed.get('doesNotProveSuccessfulExit') is True, 'restricted_container_observation_required')
    require(any(m.get('Destination') == '/src' and m.get('RW') is False
                for m in observed.get('mounts', [])), 'readonly_source_mount_evidence_required')
    require(observed.get('containerManifestDigest') in
            [r.split('@', 1)[-1] for r in observed.get('imageRepoDigests', [])],
            'container_image_digest_relation_mismatch')
    raw_reference, reference = pinned(reference_manifest, reference_hash)
    require(reference.get('status') == 'generic_arm32_reference_libraries_built' and
            reference.get('runtime_abi_verified') is False, 'reference_library_manifest_required')
    reference_names = {row['module'] + '.so' for row in reference['libraries']}
    seed_checks, modules = [], set()
    for row in seed['libraries']:
        module = row.get('module')
        require(module in CLOSURE.SEEDS and module not in modules and
                row.get('path') == CLOSURE.PREFIX + module + '.so', 'unexpected_seed_record')
        modules.add(module)
        raw = STAGE.read_regular(build / row['path'], MAX_BINARY)
        require(STAGE.digest(raw) == row['sha256'] and len(raw) == row['bytes'],
                'seed_library_changed: ' + module)
        parsed = ELF.parse(raw)
        require(parsed['type'] == 3, 'seed_not_shared_arm32_elf')
        seed_checks.append({'path': row['path'], 'sha256': STAGE.digest(raw),
                            'bytes': len(raw), 'copied': False})
    require(modules == set(CLOSURE.SEEDS), 'seed_module_set_mismatch')
    rows = platform.get('services')
    require(isinstance(rows, list) and len(rows) == 5 and
            {row.get('path') for row in rows} == PATHS, 'exact_five_platform_outputs_required')
    snapshots, artifacts, total = {}, [], 0
    for row in rows:
        raw = STAGE.read_regular(build / row['path'], MAX_BINARY)
        require(STAGE.digest(raw) == row['sha256'] and len(raw) == row['bytes'], 'platform_file_hash_or_size_mismatch')
        parsed = ELF.parse(raw)
        require(parsed['type'] in (2, 3) and parsed['type'] == row['elf_type'], 'platform_file_not_linked_arm32_elf')
        if row['path'].endswith('.so'):
            require(parsed['type'] == 3, 'platform_library_not_et_dyn')
        total += len(raw)
        require(total <= MAX_TOTAL, 'platform_total_size_limit')
        snapshots[row['path']] = raw
        artifacts.append(dict(row, elf=parsed, dependencies_copied=False,
            direct_needed_not_in_reference_bundle=sorted(set(parsed['needed']) - reference_names)))
    evidence = {'platform-services.json': raw_platform, 'abi-libraries.json': raw_seed,
                'source-verification-receipt.json': raw_receipt, 'container-observed.json': raw_container,
                'reference-abi-libraries.json': raw_reference}
    for name in ('abi-build-request.json', 'host-probe.json', 'native-source-verification.json'):
        evidence[name] = STAGE.read_regular(build / name, STAGE.MAX_MANIFEST)
    require(json.loads(evidence['native-source-verification.json']) == source_receipt,
            'copied_source_receipt_differs')
    tail, log_record = log_tail(build / 'abi-build.log')
    evidence['abi-build.tail.log'] = tail
    require(STAGE.digest(STAGE.read_regular(build / 'platform-services.json', STAGE.MAX_MANIFEST)) == platform_hash
            and STAGE.digest(STAGE.read_regular(build / 'abi-libraries.json', STAGE.MAX_MANIFEST)) == seed_hash,
            'completion_manifests_changed_during_collection')
    output.mkdir(mode=0o700)
    for name, raw in {**snapshots, **evidence}.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with target.open('xb') as stream:
            stream.write(raw)
        target.chmod(0o600)
        require(STAGE.digest(STAGE.read_regular(target, MAX_BINARY)) == STAGE.digest(raw), 'archive_readback_mismatch')
    report = {'status': 'generic_arm32_platform_services_archived', 'scope': 'five_direct_artifacts_only',
        'platform_manifest_sha256': platform_hash, 'seed_manifest_sha256': seed_hash,
        'source_receipt_sha256': receipt_hash, 'container_observation_sha256': container_hash,
        'reference_manifest_sha256': reference_hash, 'binary_count': 5, 'binary_bytes': total,
        'artifacts': artifacts, 'seed_readbacks': seed_checks, 'all_21_seeds_unchanged': True,
        'evidence_files': [{'path': name, 'sha256': STAGE.digest(raw), 'bytes': len(raw)}
                           for name, raw in evidence.items()],
        'log_tail': log_record, 'dependencies_collected': False, 'source_or_full_build_copied': False,
        'executables_launched': False, 'ct_rom_built': False, 'device_modified': False,
        'runtime_verified': False, 'audio_patch_applied': False,
        'limitations': ['These are unmodified generic aosp_arm-eng platform outputs, not a CT1105-SB ROM.',
                        'Only five direct binaries are archived; DT_NEEDED dependencies and a complete bootable root/system image are not collected.',
                        'Container configuration was observed while running and is not used as evidence of a successful exit. Completion is established by the pinned successful-build manifest and independent artifact checks.']}
    with (output / 'collection.json').open('xb') as stream:
        stream.write(STAGE.json_bytes(report))
    (output / 'collection.json').chmod(0o600)
    return report


def main():
    parser = argparse.ArgumentParser()
    for name in ('build-root', 'output', 'source-receipt', 'container-evidence', 'reference-manifest'):
        parser.add_argument('--' + name, required=True, type=Path)
    for name in ('platform-manifest-sha256', 'seed-manifest-sha256', 'source-receipt-sha256',
                 'container-evidence-sha256', 'reference-manifest-sha256'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    report = collect(args.build_root, args.output, args.platform_manifest_sha256,
        args.seed_manifest_sha256, args.source_receipt, args.source_receipt_sha256,
        args.container_evidence, args.container_evidence_sha256,
        args.reference_manifest, args.reference_manifest_sha256)
    print(json.dumps({key: report[key] for key in ('status', 'binary_count', 'binary_bytes',
                                                  'all_21_seeds_unchanged', 'runtime_verified')}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, UnicodeError, ELF.EXTRACT.ExtractionError) as error:
        raise SystemExit('Platform archive refused: ' + str(error))
