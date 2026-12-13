#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('stage_extract_stock', HERE / 'extract_stock.py')
EXTRACT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXTRACT)
PORT = HERE.parent
MAX_MANIFEST = 4 * 1024 * 1024
PREFIX = 'vendor/kaon/ct1105_sb/proprietary/'
ION = '/system/lib/libion.so'
INTEGRATION_EXTRAS = {
    '/system/lib/libteec.so': ('cbdfa5ba87918468dee30c50fc16a34d3579ed4f4a3f423591d721e73c28b3bb', 21616),
    '/system/bin/amp_ctl': ('7cad2ffcc4bbd884c66b9da14b63366932f184530584b81537d5fa9fced447e9', 5288),
    '/system/lib/libampctl.so': ('163728f32c835ac692cdd813c85b922eea8dce4c3330257b083e60901a2cf515', 9432),
}
ALLOWED = {'/system' + name for name in EXTRACT.SEEDS} | {
    '/system/lib/' + name for name in ('libhi_common.so', 'libhi_gfx2d.so',
    'libhi_msp.so', 'libhidisplayclient.so', 'liboverlay.so', 'libwifinativeservice.so')} | set(INTEGRATION_EXTRAS)


class StageError(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise StageError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def relative(value):
    require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.+/-]+', value), 'invalid_relative_path')
    parts = value.split('/')
    require(all(p not in ('', '.', '..') for p in parts), 'path_traversal')
    require(not PurePosixPath(value).is_absolute(), 'absolute_path')
    return value


def no_symlinks(path):
    path = Path(os.path.abspath(path))
    for part in [*reversed(path.parents), path]:
        try:
            mode = part.lstat().st_mode
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(mode), 'symlink_path: ' + str(part))
    return path


def read_regular(path, limit):
    path = no_symlinks(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, 'not_single_regular_file')
        require(0 < before.st_size <= limit, 'input_size_limit')
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    require((before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), 'source_changed_during_read')
    require(len(data) == before.st_size, 'source_size_changed')
    no_symlinks(path)
    return data


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def load_manifest(inventory, expected_sha256):
    require(re.fullmatch(r'[0-9a-f]{64}', expected_sha256 or ''), 'manifest_hash_required')
    raw = read_regular(inventory / 'manifest.json', MAX_MANIFEST)
    require(digest(raw) == expected_sha256, 'manifest_hash_mismatch')
    data = json.loads(raw)
    require(data.get('device') == 'CT1105-SB' and data.get('format_version') == 1, 'wrong_manifest_device_or_version')
    require(data.get('source_sha256') == EXTRACT.SYSTEM_SHA256 and data.get('source_unchanged') is True,
            'unverified_stock_source')
    require(data.get('source_partition') == 'system_mmcblk0p19' and data.get('source_size') == 838860800,
            'wrong_stock_partition')
    require(data.get('public_blobs') is False, 'public_blob_manifest_rejected')
    require(isinstance(data.get('files'), list) and len(data['files']) <= 32, 'invalid_file_list')
    require(data.get('file_count') == len(data['files']), 'file_count_mismatch')
    return data


def inspect_integration_extras(root, expected_sha256, reserved_targets=()):
    root = no_symlinks(root)
    raw_manifest = read_regular(root / 'integration-extras.json', MAX_MANIFEST)
    require(re.fullmatch('[0-9a-f]{64}', expected_sha256 or '') and
            digest(raw_manifest) == expected_sha256, 'integration_extras_manifest_hash_mismatch')
    manifest = json.loads(raw_manifest)
    require(manifest.get('schema') == 1 and manifest.get('status') == 'private_verified_integration_extras'
            and manifest.get('source_image_sha256') == EXTRACT.SYSTEM_SHA256
            and manifest.get('public_blobs') is False and manifest.get('device_modified') is False,
            'unexpected_integration_extras_manifest')
    entries = manifest.get('files')
    require(isinstance(entries, list) and len(entries) in (1, 3), 'unexpected_integration_extras_count')
    rows, seen = [], set()
    reserved = {relative(name) for name in reserved_targets}
    for entry in entries:
        source = entry.get('source')
        require(source in INTEGRATION_EXTRAS and source not in seen, 'unapproved_or_duplicate_integration_extra')
        seen.add(source)
        target = relative(source[1:])
        require(target not in reserved, 'reserved_target_collision: ' + target)
        require(entry.get('output') == 'files/' + target, 'integration_extra_path_mismatch')
        raw = read_regular(root / entry['output'], EXTRACT.MAX_FILE)
        checksum, size = INTEGRATION_EXTRAS[source]
        require(digest(raw) == checksum == entry.get('sha256') and
                len(raw) == size == entry.get('bytes'), 'integration_extra_identity_mismatch')
        parsed = EXTRACT.elf32(raw)
        require(parsed['type'] == 3 and parsed['flags'] >> 24 == 5 and
                parsed['soname'] == (Path(source).name if source.endswith('.so') else None),
                'integration_extra_elf_identity_mismatch')
        rows.append({'source': source, 'target': target, 'staged': PREFIX + target,
                     'sha256': checksum, 'bytes': size, 'elf': parsed,
                     'integration': 'candidate_product_copy', 'explicit_integration_extra': True,
                     '_data': raw})
    require(seen == {'/system/lib/libteec.so'} or seen == set(INTEGRATION_EXTRAS),
            'amplifier_executable_and_library_must_be_selected_together')
    return rows


def inspect_inputs(inventory, expected_sha256, experimental_stock_libion=False, reserved_targets=()):
    inventory = no_symlinks(inventory)
    require(inventory.is_dir(), 'missing_inventory')
    manifest = load_manifest(inventory, expected_sha256)
    reserved = {relative(item) for item in reserved_targets}
    meta = json.loads(read_regular(PORT / 'patches/cm-14.1-stock-libion/metadata.json', MAX_MANIFEST))
    selected, excluded, seen, sonames, total = [], [], set(), {}, 0
    for row in sorted(manifest['files'], key=lambda item: item.get('source', '')):
        source = row.get('source')
        require(isinstance(source, str) and source.startswith('/system/'), 'invalid_system_path')
        require(source not in INTEGRATION_EXTRAS, 'integration_extras_require_explicit_manifest')
        target = relative(source[1:])
        require(source not in seen, 'duplicate_target')
        seen.add(source)
        require(not EXTRACT.SENSITIVE.search(source), 'sensitive_component_rejected')
        require(source in ALLOWED or source == ION, 'unreviewed_component_rejected')
        require(isinstance(row.get('analysis_only'), bool), 'analysis_classification_missing')
        if source == ION:
            require(row['analysis_only'] is True, 'ion_requires_analysis_only_origin')
            if not experimental_stock_libion:
                excluded.append({'source': source, 'reason': 'analysis_only_libion_requires_explicit_experimental_opt_in'})
                continue
            require(row.get('sha256') == meta['blob']['sha256'] and row.get('size') == meta['blob']['bytes'],
                    'unapproved_libion_identity')
            patch = PORT / 'patches/cm-14.1-stock-libion/0001-ct1105-sb-select-stock-libion.patch'
            require(digest(read_regular(patch, MAX_MANIFEST)) == meta['patch_sha256'], 'libion_patch_hash_mismatch')
        else:
            require(row['analysis_only'] is False, 'analysis_only_component_rejected')
        require(target not in reserved, 'reserved_target_collision: ' + target)
        basename = PurePosixPath(target).name
        if basename.endswith('.so'):
            require(basename not in EXTRACT.FRAMEWORK and
                    not basename.startswith('libstagefright'), 'platform_library_replacement_rejected')
            require(basename != 'libion.so' or source == ION and experimental_stock_libion,
                    'unapproved_platform_libion_replacement')
        expected_output = ('analysis-only/' if row['analysis_only'] else 'blobs/') + target
        require(row.get('output') == expected_output, 'inventory_output_path_mismatch')
        raw = read_regular(inventory / relative(expected_output), EXTRACT.MAX_FILE)
        require(len(raw) == row.get('size') and digest(raw) == row.get('sha256'), 'blob_hash_or_size_mismatch')
        total += len(raw)
        require(total <= EXTRACT.MAX_TOTAL, 'aggregate_size_limit')
        parsed = EXTRACT.elf32(raw) if raw.startswith(b'\x7fELF') else None
        require(parsed == row.get('elf'), 'elf_manifest_mismatch')
        if parsed:
            require(parsed['flags'] >> 24 == 5, 'non_eabi5_input')
            require(parsed['type'] == (1 if source.endswith('.ko') else 3), 'unexpected_elf_type')
            soname = parsed['soname']
            if soname:
                require(soname == basename, 'soname_filename_mismatch')
                require(soname not in sonames, 'duplicate_soname')
                sonames[soname] = source
        else:
            require(source in ('/system/lib/firmware/athwlan.bin', '/system/lib/firmware/btfw32.tlv'),
                    'unreviewed_non_elf_input')
        selected.append({'source': source, 'target': target, 'staged': PREFIX + target,
                         'sha256': digest(raw), 'bytes': len(raw), 'elf': parsed,
                         'integration': 'existing_libion_module_patch' if source == ION else 'candidate_product_copy',
                         '_data': raw})
    if experimental_stock_libion:
        require(any(row['source'] == ION for row in selected), 'experimental_libion_missing')
    providers = {row['elf']['soname'] or PurePosixPath(row['source']).name: row['source']
                 for row in selected if row['elf'] and row['source'].endswith('.so')}
    dependencies = []
    for row in selected:
        for name in (row['elf'] or {}).get('needed', []):
            dependencies.append({'from': row['source'], 'needed': name,
                                 'provider': providers.get(name),
                                 'status': 'staged_provider_runtime_abi_unverified' if name in providers
                                 else 'external_platform_or_missing_provider_unresolved'})
    return selected, excluded, dependencies, total


def stage(inventory, output, expected_sha256, experimental_stock_libion=False, reserved_targets=(),
          integration_extras=None, integration_extras_sha256=None):
    output = no_symlinks(output)
    require(not output.exists(), 'output_already_exists')
    require(output.parent.is_dir(), 'output_parent_must_exist')
    require(not any((part / '.git').exists() for part in [output, *output.parents]),
            'private_staging_inside_git_checkout_rejected')
    rows, excluded, dependencies, total = inspect_inputs(
        inventory, expected_sha256, experimental_stock_libion, reserved_targets)
    require(bool(integration_extras) == bool(integration_extras_sha256),
            'integration_extras_require_directory_and_hash')
    if integration_extras:
        extras = inspect_integration_extras(integration_extras, integration_extras_sha256, reserved_targets)
        require(not {row['source'] for row in rows} & {row['source'] for row in extras},
                'integration_extra_duplicates_base_inventory')
        rows.extend(extras)
        rows.sort(key=lambda row: row['source'])
        total += sum(row['bytes'] for row in extras)
        require(total <= EXTRACT.MAX_TOTAL, 'aggregate_size_limit')
        providers = {row['elf']['soname'] or Path(row['source']).name: row['source']
                     for row in rows if row['elf'] and row['source'].endswith('.so')}
        dependencies = [{'from': row['source'], 'needed': name, 'provider': providers.get(name),
                         'status': 'staged_provider_runtime_abi_unverified' if name in providers
                         else 'external_platform_or_missing_provider_unresolved'}
                        for row in rows for name in (row['elf'] or {}).get('needed', [])]
    output.mkdir(mode=0o700)
    for row in rows:
        target = output / row['staged']
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with target.open('xb') as stream:
            stream.write(row.pop('_data'))
        target.chmod(0o600)
        require(digest(read_regular(target, EXTRACT.MAX_FILE)) == row['sha256'], 'staged_readback_mismatch')
    copies = [row for row in rows if row['integration'] == 'candidate_product_copy']
    lines = ['ifeq ($(TARGET_PRODUCT):$(CT1105_SB_EXPERIMENTAL_VENDOR_FILES),lineage_ct1105_sb:true)']
    lines.extend('PRODUCT_COPY_FILES += ' + row['staged'] + ':' + row['target'] for row in copies)
    lines += ['endif', '']
    candidate = output / 'vendor/kaon/ct1105_sb/vendor-copy.candidate.mk'
    candidate.write_text('\n'.join(lines))
    candidate.chmod(0o600)
    report = {'schema': 1, 'status': 'private_staging_not_build_ready', 'device': 'CT1105-SB',
              'manifest_sha256': expected_sha256, 'stock_system_sha256': EXTRACT.SYSTEM_SHA256,
              'build_enabled': False, 'device_gate_modified': False, 'public_blobs': False,
              'experimental_stock_libion': experimental_stock_libion,
              'integration_extras_manifest_sha256': integration_extras_sha256,
              'explicit_integration_extras': bool(integration_extras),
              'files': rows, 'file_count': len(rows), 'total_bytes': total,
              'excluded': excluded, 'dependency_resolution': dependencies,
              'candidate_makefile_sha256': digest(candidate.read_bytes()),
              'limitations': ['Candidate makefile requires explicit product inheritance and its opt-in flag.',
                             'Staged library presence does not prove exported symbols, private ABI or runtime compatibility.',
                             'Platform and device-specific full-build output collisions remain to be checked using --reserved-targets.',
                             'No radio calibration, network settings, device keys or DRM files are staged.',
                             'Experimental libion is omitted from copy rules; its existing single-module patch is required.']}
    target = output / 'stage-manifest.json'
    target.write_bytes(json_bytes(report))
    target.chmod(0o600)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--inventory', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--experimental-stock-libion', action='store_true')
    parser.add_argument('--reserved-targets', type=Path)
    parser.add_argument('--integration-extras', type=Path)
    parser.add_argument('--integration-extras-manifest-sha256')
    args = parser.parse_args()
    reserved = json.loads(read_regular(args.reserved_targets, MAX_MANIFEST)) if args.reserved_targets else []
    require(isinstance(reserved, list) and all(isinstance(x, str) for x in reserved), 'invalid_reserved_targets')
    result = stage(args.inventory, args.output, args.manifest_sha256,
                   args.experimental_stock_libion, reserved,
                   args.integration_extras, args.integration_extras_manifest_sha256)
    print(json.dumps({'file_count': result['file_count'], 'build_enabled': False,
                      'manifest': str(args.output / 'stage-manifest.json')}))


if __name__ == '__main__':
    try:
        main()
    except (StageError, EXTRACT.ExtractionError, OSError, ValueError, UnicodeError) as error:
        raise SystemExit('Staging refused: ' + str(error))
