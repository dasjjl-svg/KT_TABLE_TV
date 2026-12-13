#!/usr/bin/env python3
import argparse
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import re
import struct


HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


STAGE = load('audit_stage_vendor', 'stage_vendor.py')
ELF = load('audit_elf_abi', 'elf_abi.py')
ICU_LINK = load('audit_icu_link', '../compatibility/shims/icu53-to56/link_target.py')
ICU_CONSUMER = 'stock:/system/bin/android_ir_user'
ICU_MAPPING = '/system/bin/android_ir_user|libct1105_icu53compat.so'
ICU_OBJECT_SHA256 = '40e78992597e6fd65fa4cc1e3d91dd039b1f2df078e680ef6060aa42a60df150'
ICU_MAPPING_SHA256 = '53574e49224497a1e4abb4c0913b57a3bd66894a3eededaddfad045300be2acf'


def checked_json(root, name, expected):
    raw = STAGE.read_regular(root / name, STAGE.MAX_MANIFEST)
    STAGE.require(STAGE.digest(raw) == expected, 'manifest_hash_mismatch: ' + name)
    return json.loads(raw)


def checked_elf(root, path, checksum, size):
    raw = STAGE.read_regular(root / STAGE.relative(path), 64 * 1024 * 1024)
    STAGE.require(STAGE.digest(raw) == checksum and len(raw) == size, 'ELF_hash_or_size_mismatch')
    return ELF.parse(raw)


def dependency_closure(consumer, providers):
    closure, missing, seen = [consumer], [], set()
    queue = list(consumer['elf']['needed'])
    while queue:
        name = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        provider = providers.get(name)
        if provider is None:
            missing.append(name)
        else:
            if provider['id'] != consumer['id']:
                closure.append(provider)
            queue.extend(provider['elf']['needed'])
    return closure, sorted(missing)


def compare_consumer(consumer, providers):
    closure, missing = dependency_closure(consumer, providers)
    by_name = {}
    for library in closure:
        for symbol in library['elf']['exports']:
            by_name.setdefault(symbol['name'], []).append((library['id'], symbol))
    results = []
    for imported in consumer['elf']['imports']:
        candidates, rejected = [], []
        for provider, exported in by_name.get(imported['name'], []):
            match = ELF.match(imported, exported)
            detail = {'provider': provider, 'match': match, 'binding': exported['binding'],
                      'version': exported['version'], 'type': exported['type']}
            if match in ('hidden_nondefault_version', 'version_mismatch'):
                rejected.append(detail)
            else:
                detail['type_difference'] = (imported['type'] not in (0, exported['type']) and
                                             not (imported['type'] == 2 and exported['type'] == 10))
                candidates.append(detail)
        if candidates:
            status = 'symbol_candidate_found_runtime_abi_unverified'
        elif imported['binding'] == 'WEAK':
            status = 'weak_undefined_optional_not_found'
        elif rejected:
            status = 'strong_version_or_default_visibility_mismatch'
        elif re.fullmatch(r'(?:ucnv_|UCNV_).+_53', imported['name']) and \
                imported['name'][:-3] + '_56' in by_name:
            status = 'icu53_vs56_symbol_name_mismatch'
        else:
            status = 'strong_symbol_not_found_in_supplied_dependency_closure'
        results.append({'import': imported, 'status': status,
                        'candidates': candidates, 'rejected_same_name': rejected})
    return {'consumer': consumer['id'], 'missing_libraries': missing,
            'supplied_dependency_closure_complete': not missing,
            'assessment_scope': ('dependency_inputs_incomplete_no_abi_failure_conclusion' if missing
                                 else 'supplied_dt_needed_symbols_only_runtime_abi_unverified'),
            'symbol_results': results, 'status_counts': dict(sorted(Counter(
                row['status'] for row in results).items()))}


def select_providers(targets, stocks, stock_libion_overlay=False):
    providers = {}
    for item in targets:
        name = item['elf']['soname'] or item['name']
        STAGE.require(name not in providers, 'duplicate_target_soname')
        providers[name] = item
    for item in stocks:
        if not item['name'].endswith('.so'):
            continue
        name = item['elf']['soname'] or item['name']
        if name == 'libion.so' and not stock_libion_overlay:
            continue
        STAGE.require(name not in providers or name == 'libion.so' and stock_libion_overlay,
                      'unapproved_platform_provider_collision: ' + name)
        providers[name] = item
    if stock_libion_overlay:
        STAGE.require(providers.get('libion.so', {}).get('origin') == 'stock',
                      'stock_libion_overlay_missing')
    return providers


def analysis_extra(root, expected_hash):
    manifest = checked_json(root, 'analysis.json', expected_hash)
    STAGE.require(manifest.get('source') == '/system/lib/libteec.so' and
                  manifest.get('status') == 'private_analysis_only_not_staged' and
                  manifest.get('source_image_sha256') == STAGE.EXTRACT.SYSTEM_SHA256 and
                  manifest.get('sha256') == 'cbdfa5ba87918468dee30c50fc16a34d3579ed4f4a3f423591d721e73c28b3bb' and
                  manifest.get('bytes') == 21616, 'unapproved_analysis_extra')
    parsed = checked_elf(root, 'system/lib/libteec.so', manifest['sha256'], manifest['bytes'])
    STAGE.require(parsed['type'] == 3 and parsed['dynamic_symbols_present'], 'invalid_analysis_extra_elf')
    return {'id': 'analysis-extra:/system/lib/libteec.so', 'origin': 'analysis_extra',
            'name': 'libteec.so', 'elf': parsed}


def icu_analysis_extra(root, expected_hash, target, target_hash, targets):
    manifest = checked_json(root, 'result.json', expected_hash)
    STAGE.require(manifest.get('status') == 'direct_arm32_reference_link_passed_runtime_unverified'
                  and manifest.get('linker_sha256') == ICU_LINK.LINKER_SHA256
                  and manifest.get('object_sha256') == ICU_OBJECT_SHA256,
                  'unapproved_icu_link_identity')
    for field in ('android_module_build_verified', 'full_rom_built', 'candidate_enabled',
                  'device_modified', 'arm_code_executed', 'actual_conversion_tested'):
        STAGE.require(manifest.get(field) is False, 'unexpected_icu_runtime_claim: ' + field)
    STAGE.require(manifest.get('crt_objects_used') == [], 'unexpected_icu_crt_inputs')
    STAGE.require(manifest.get('closure_manifest_sha256') == target_hash,
                  'icu_closure_manifest_mismatch')
    STAGE.require(target.get('supplied_dependency_closure_complete') is True and
                  target.get('unresolved_dependency_inputs') == [], 'icu_requires_complete_target_closure')
    STAGE.require(manifest.get('seed_manifest_sha256') == target.get('seed_manifest_sha256') and
                  isinstance(target.get('seed_manifest_sha256'), str), 'icu_seed_manifest_mismatch')
    checked_json(root, 'inputs/abi-libraries.json', target_hash)
    checked_json(root, 'inputs/seed-abi-libraries.json', target['seed_manifest_sha256'])
    raw_object = STAGE.read_regular(root / 'inputs/forwarder.o', 1024 * 1024)
    STAGE.require(STAGE.digest(raw_object) == ICU_OBJECT_SHA256, 'icu_object_hash_mismatch')
    ICU_LINK.object_symbols(raw_object)
    metadata = json.loads(STAGE.read_regular(ICU_LINK.HERE / 'metadata.json', STAGE.MAX_MANIFEST))
    expected_sources = {name: metadata['sourceSha256'][name] for name in ('icu53_to56.c', 'icu53_to56.h')}
    STAGE.require(manifest.get('candidate_source_sha256') == expected_sources,
                  'icu_candidate_source_hash_mismatch')
    for name, checksum in expected_sources.items():
        STAGE.require(STAGE.digest(STAGE.read_regular(ICU_LINK.HERE / name, 65536)) == checksum,
                      'icu_candidate_source_modified')
    STAGE.require(metadata.get('loaderConfigurationCandidate', {}).get('mapping') == ICU_MAPPING and
                  STAGE.digest(STAGE.read_regular(ICU_LINK.HERE / 'linker-opt-in.mk.disabled', 65536)) ==
                  ICU_MAPPING_SHA256, 'icu_loader_mapping_mismatch')
    providers = {item['name']: item for item in targets}
    rows = {row['module'] + '.so': row for row in target['libraries']}
    queue, libraries = ['libicuuc.so', 'libc.so'], {}
    while queue:
        name = queue.pop(0)
        if name in libraries:
            continue
        STAGE.require(name in providers, 'icu_required_dependency_missing: ' + name)
        item, row = providers[name], rows[name]
        raw = STAGE.read_regular(root / 'inputs/lib' / name, 64 * 1024 * 1024)
        STAGE.require(STAGE.digest(raw) == row['sha256'] and len(raw) == row['bytes'],
                      'icu_dependency_snapshot_mismatch: ' + name)
        libraries[name] = {'elf': item['elf']}
        queue.extend(item['elf']['needed'])
    STAGE.require(manifest.get('supplied_libraries') == [rows[name] for name in sorted(libraries)],
                  'icu_supplied_libraries_mismatch')
    raw = STAGE.read_regular(root / ICU_LINK.SONAME, 1024 * 1024)
    STAGE.require(STAGE.digest(raw) == manifest.get('output_sha256') and
                  len(raw) == manifest.get('output_bytes'), 'icu_output_hash_or_size_mismatch')
    ICU_LINK.reject_embedded_search_paths(raw)
    validated = ICU_LINK.validate_output(raw, {'libraries': libraries})
    STAGE.require(all(manifest.get(key) == value for key, value in validated.items()),
                  'icu_output_metadata_mismatch')
    return {'id': 'analysis-extra:' + ICU_LINK.SONAME, 'origin': 'scoped_analysis_extra',
            'name': ICU_LINK.SONAME, 'elf': validated['elf']}


def compare_scoped_icu(consumer, providers, shim):
    if consumer['id'] != ICU_CONSUMER:
        return compare_consumer(consumer, providers)
    STAGE.require(shim['name'] not in providers, 'icu_shim_global_provider_collision')
    STAGE.require(ICU_LINK.EXPORTS <= {row['name'] for row in consumer['elf']['imports']},
                  'icu_consumer_does_not_import_expected_symbols')
    scoped = dict(consumer, elf=dict(consumer['elf'], needed=[*consumer['elf']['needed'], shim['name']]))
    scoped_providers = dict(providers, **{shim['name']: shim})
    result = compare_consumer(scoped, scoped_providers)
    result.update(loader_mapping_assumed_for_analysis=ICU_MAPPING,
                  original_dt_needed=list(consumer['elf']['needed']),
                  stock_binary_modified=False, loader_mapping_activated=False,
                  assessment_scope=('consumer_scoped_forced_shim_dependency_inputs_incomplete' if
                                    result['missing_libraries'] else
                                    'consumer_scoped_forced_shim_candidate_runtime_abi_unverified'))
    return result


def audit(stage_root, target_root, stage_hash, target_hash, stock_libion_overlay=False,
          extra_root=None, extra_hash=None, icu_root=None, icu_hash=None):
    stage = checked_json(stage_root, 'stage-manifest.json', stage_hash)
    target = checked_json(target_root, 'abi-libraries.json', target_hash)
    STAGE.require(stage.get('device') == 'CT1105-SB' and stage.get('build_enabled') is False,
                  'unexpected_stock_stage')
    STAGE.require(target.get('status') == 'generic_arm32_reference_libraries_built' and
                  target.get('runtime_abi_verified') is False, 'unexpected_target_build_manifest')
    STAGE.require(isinstance(target.get('libraries'), list) and 1 <= len(target['libraries']) <= 64,
                  'invalid_target_library_count')
    STAGE.require(isinstance(stage.get('files'), list) and 1 <= len(stage['files']) <= 32,
                  'invalid_stock_file_count')
    targets, stocks, skipped = [], [], []
    for row in target['libraries']:
        name = row.get('module', '')
        STAGE.require(re.fullmatch(r'lib[A-Za-z0-9_+.-]+', name), 'invalid_target_module_name')
        STAGE.require(row.get('path') == 'target/product/generic/system/lib/' + name + '.so',
                      'unexpected_target_library_path')
        elf = checked_elf(target_root, row['path'], row['sha256'], row['bytes'])
        STAGE.require(elf['type'] == 3 and elf['dynamic_symbols_present'], 'target_is_not_dynamic_library')
        STAGE.require(elf['soname'] in (None, name + '.so'), 'target_soname_mismatch')
        targets.append({'id': 'target:' + name + '.so', 'origin': 'target', 'name': name + '.so', 'elf': elf})
    ion_metadata = json.loads(STAGE.read_regular(STAGE.PORT / 'patches/cm-14.1-stock-libion/metadata.json',
                                                STAGE.MAX_MANIFEST))
    seen = set()
    for row in stage['files']:
        source = row.get('source')
        STAGE.require(source in STAGE.ALLOWED or source == STAGE.ION, 'unreviewed_stock_file')
        STAGE.require(source not in seen, 'duplicate_stock_file')
        seen.add(source)
        STAGE.require(row.get('staged') == STAGE.PREFIX + source[1:], 'stock_staged_path_mismatch')
        if not row.get('elf') or row['elf'].get('type') != 3:
            skipped.append({'source': source, 'reason': 'firmware_or_kernel_module_not_userspace_dynamic_ABI'})
            continue
        if source == STAGE.ION:
            if not stock_libion_overlay:
                skipped.append({'source': source, 'reason': 'AOSP_libion_baseline_selected'})
                continue
            STAGE.require(stage.get('experimental_stock_libion') is True and
                          row['sha256'] == ion_metadata['blob']['sha256'], 'unapproved_stock_libion_overlay')
        elf = checked_elf(stage_root, row['staged'], row['sha256'], row['bytes'])
        STAGE.require(elf['type'] == 3 and elf['dynamic_symbols_present'], 'stock_dynamic_symbols_missing')
        stocks.append({'id': 'stock:' + source, 'origin': 'stock', 'name': Path(source).name, 'elf': elf})
    STAGE.require(bool(extra_root) == bool(extra_hash), 'analysis_extra_requires_root_and_manifest_hash')
    extras = [analysis_extra(extra_root, extra_hash)] if extra_root else []
    providers = select_providers(targets + extras, stocks, stock_libion_overlay)
    STAGE.require(bool(icu_root) == bool(icu_hash), 'icu_analysis_requires_root_and_manifest_hash')
    shim = icu_analysis_extra(icu_root, icu_hash, target, target_hash, targets) if icu_root else None
    if shim:
        STAGE.require(any(item['id'] == ICU_CONSUMER for item in stocks), 'icu_target_consumer_missing')
        comparisons = [compare_scoped_icu(consumer, providers, shim) for consumer in stocks + extras]
        comparisons.append(compare_consumer(shim, providers))
    else:
        comparisons = [compare_consumer(consumer, providers) for consumer in stocks + extras]
    counts = Counter()
    for result in comparisons:
        counts.update(result['status_counts'])
    report = {'schema': 1, 'mode': 'stock_libion_overlay' if stock_libion_overlay else 'AOSP_libion_baseline',
            'stage_manifest_sha256': stage_hash, 'target_manifest_sha256': target_hash,
            'consumer_count': len(stocks), 'target_library_count': len(targets),
            'analysis_extra_count': len(extras), 'analysis_extra_manifest_sha256': extra_hash,
            'consumers_with_missing_dependency_inputs': sum(bool(row['missing_libraries']) for row in comparisons),
            'all_supplied_dependency_closures_complete': all(not row['missing_libraries'] for row in comparisons),
            'abi_compatibility_conclusion': 'not_determined',
            'status_counts': dict(sorted(counts.items())), 'comparisons': comparisons, 'skipped': skipped,
            'runtime_abi_verified': False, 'device_modified': False,
            'limitations': ['Only supplied dependency closures are inspected; global preload/interposition and dlopen scope are not reproduced.',
                           'Weak undefined symbols are optional lookup failures, distinct from strong missing imports.',
                           'Version/default visibility is checked; cm14 can also consider unversioned providers for versioned requests, reported as candidates.',
                           'A matching name/version does not verify C++ object layout, vtables, Binder transactions, gralloc buffers, kernel ioctls or hardware behavior.',
                           'Libraries not included in the target build manifest remain unresolved inputs, not proof they are absent from a complete system.']}
    if shim:
        report.update(icu_analysis_manifest_sha256=icu_hash, scoped_icu_consumer=ICU_CONSUMER,
                      icu_loader_mapping_assumed=ICU_MAPPING, icu_loader_mapping_activated=False,
                      scoped_icu_shim_count=1, comparison_count=len(comparisons))
        report['limitations'].append('The ICU shim is considered only for android_ir_user using the inactive exact forced-shim mapping; this does not activate that mapping or prove conversion or process runtime behavior.')
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage-root', required=True, type=Path)
    parser.add_argument('--target-root', required=True, type=Path)
    parser.add_argument('--stage-manifest-sha256', required=True)
    parser.add_argument('--target-manifest-sha256', required=True)
    parser.add_argument('--stock-libion-overlay', action='store_true')
    parser.add_argument('--teec-analysis-extra', type=Path)
    parser.add_argument('--teec-analysis-manifest-sha256')
    parser.add_argument('--icu-analysis-extra', type=Path)
    parser.add_argument('--icu-analysis-manifest-sha256')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = STAGE.no_symlinks(args.output)
    STAGE.require(output.parent.is_dir() and not output.exists(), 'fresh_output_file_required')
    result = audit(args.stage_root, args.target_root, args.stage_manifest_sha256,
                   args.target_manifest_sha256, args.stock_libion_overlay,
                   args.teec_analysis_extra, args.teec_analysis_manifest_sha256,
                   args.icu_analysis_extra, args.icu_analysis_manifest_sha256)
    with output.open('xb') as stream:
        stream.write(STAGE.json_bytes(result))
    os.chmod(output, 0o600)
    print(json.dumps({'output': str(output), 'mode': result['mode'], 'status_counts': result['status_counts'],
                      'runtime_abi_verified': False}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, UnicodeError, KeyError, TypeError, struct.error,
            ELF.EXTRACT.ExtractionError, ICU_LINK.ELF.EXTRACT.ExtractionError) as error:
        raise SystemExit('ABI audit refused: ' + str(error))
