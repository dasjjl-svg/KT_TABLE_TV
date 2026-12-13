#!/usr/bin/env python3
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


STAGE = load('closure_stage_vendor', 'stage_vendor.py')
ELF = load('closure_elf_abi', 'elf_abi.py')
PREFIX = 'target/product/generic/system/lib/'
MAX_LIBRARY = 64 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
MAX_LIBRARIES = 64
SEEDS = ('libc', 'libutils', 'libbinder', 'libcutils', 'libion', 'libtinyalsa',
         'libicuuc', 'libhardware', 'libui', 'libsync', 'libEGL', 'libGLESv1_CM',
         'libGLESv2', 'libc++', 'libstdc++', 'liblog', 'libm', 'libdl',
         'libcrypto', 'libjpeg', 'libz')


def library_name(value):
    STAGE.require(isinstance(value, str) and
                  re.fullmatch(r'lib[A-Za-z0-9_+.-]+\.so', value), 'invalid_dependency_basename')
    STAGE.require('..' not in value, 'dependency_name_traversal')
    return value


def inspect(build_root, expected_manifest, extra_manifest_sha256=None):
    build_root = STAGE.no_symlinks(build_root)
    STAGE.require(build_root.is_dir(), 'build_root_missing')
    STAGE.require(re.fullmatch('[0-9a-f]{64}', expected_manifest or ''), 'seed_manifest_hash_required')
    original = STAGE.read_regular(build_root / 'abi-libraries.json', STAGE.MAX_MANIFEST)
    STAGE.require(STAGE.digest(original) == expected_manifest, 'seed_manifest_hash_mismatch')
    manifest = json.loads(original)
    STAGE.require(manifest.get('status') == 'generic_arm32_reference_libraries_built' and
                  manifest.get('runtime_abi_verified') is False and
                  manifest.get('ct_rom_built') is False and
                  manifest.get('device_modified') is False, 'unexpected_seed_build_manifest')
    rows = manifest.get('libraries')
    STAGE.require(isinstance(rows, list) and len(rows) == len(SEEDS), 'seed_library_count_mismatch')
    seeds = {}
    for row in rows:
        module = row.get('module')
        STAGE.require(module in SEEDS and module not in seeds, 'unexpected_or_duplicate_seed_module')
        STAGE.require(row.get('path') == PREFIX + module + '.so', 'unexpected_seed_path')
        STAGE.require(isinstance(row.get('bytes'), int) and 0 < row['bytes'] <= MAX_LIBRARY and
                      re.fullmatch('[0-9a-f]{64}', row.get('sha256', '')), 'invalid_seed_identity')
        seeds[module] = row
    STAGE.require(set(seeds) == set(SEEDS), 'seed_module_set_mismatch')
    extra_seeds = {}
    if extra_manifest_sha256 is not None:
        STAGE.require(re.fullmatch('[0-9a-f]{64}', extra_manifest_sha256), 'extra_manifest_hash_required')
        extra_raw = STAGE.read_regular(build_root / 'abi-extra-libraries.json', STAGE.MAX_MANIFEST)
        STAGE.require(STAGE.digest(extra_raw) == extra_manifest_sha256, 'extra_manifest_hash_mismatch')
        extra = json.loads(extra_raw)
        receipt = manifest.get('source_verification_receipt_sha256', '')
        STAGE.require(re.fullmatch('[0-9a-f]{64}', receipt) and
                      extra.get('source_verification_receipt_sha256') == receipt and
                      extra.get('seed_manifest_sha256') == expected_manifest,
                      'extra_build_source_or_seed_mismatch')
        STAGE.require(extra.get('status') == 'generic_arm32_extra_reference_libraries_built' and
                      extra.get('ct_rom_built') is False and extra.get('device_modified') is False and
                      extra.get('runtime_abi_verified') is False, 'unexpected_extra_build_manifest')
        extra_rows = extra.get('libraries')
        STAGE.require(isinstance(extra_rows, list) and len(extra_rows) == 1,
                      'extra_library_count_mismatch')
        row = extra_rows[0]
        STAGE.require(row.get('module') == 'libhardware_legacy' and
                      row.get('path') == PREFIX + 'libhardware_legacy.so' and
                      isinstance(row.get('bytes'), int) and 0 < row['bytes'] <= MAX_LIBRARY and
                      re.fullmatch('[0-9a-f]{64}', row.get('sha256', '')), 'unapproved_extra_library')
        extra_seeds[row['module']] = row
    queue = [name + '.so' for name in list(SEEDS) + list(extra_seeds)]
    observed, missing, data, edges, total = {}, set(), {}, [], 0
    while queue:
        name = library_name(queue.pop(0))
        if name in observed or name in missing:
            continue
        STAGE.require(len(observed) + len(missing) < MAX_LIBRARIES, 'dependency_closure_library_limit')
        relative = PREFIX + name
        source = STAGE.no_symlinks(build_root / relative)
        seed = seeds.get(name[:-3]) or extra_seeds.get(name[:-3])
        if not source.exists():
            STAGE.require(seed is None, 'seed_library_missing: ' + name)
            missing.add(name)
            continue
        raw = STAGE.read_regular(source, MAX_LIBRARY)
        checksum = STAGE.digest(raw)
        if seed:
            STAGE.require(checksum == seed['sha256'] and len(raw) == seed['bytes'],
                          'seed_hash_or_size_mismatch: ' + name)
        parsed = ELF.parse(raw)
        STAGE.require(parsed['type'] == 3 and parsed['dynamic_symbols_present'],
                      'dependency_is_not_dynamic_arm32_eabi5_library')
        STAGE.require(parsed['soname'] in (None, name), 'dependency_soname_mismatch')
        STAGE.require(len(parsed['needed']) <= MAX_LIBRARIES, 'dependency_list_limit')
        total += len(raw)
        STAGE.require(total <= MAX_TOTAL, 'dependency_closure_total_size_limit')
        observed[name] = {'module': name[:-3], 'path': relative, 'sha256': checksum,
                          'bytes': len(raw), 'collection_role': ('seed' if name[:-3] in seeds else
                              'explicit_extra_seed' if name[:-3] in extra_seeds else 'transitive_dependency'),
                          'source': 'same_build_root_installed_library', 'needed': parsed['needed']}
        data[name] = raw
        for needed in parsed['needed']:
            library_name(needed)
            edges.append({'consumer': name, 'needed': needed})
            queue.append(needed)
    for edge in edges:
        edge['status'] = ('supplied_same_build_output_runtime_abi_unverified' if edge['needed'] in observed
                          else 'unresolved_input_not_present_in_installed_build_outputs')
    result = {'schema': 1, 'status': 'generic_arm32_reference_libraries_built',
              'collection_scope': ('fixed_21_seeds_plus_reviewed_extras_and_installed_dt_needed_closure' if extra_seeds
                                   else 'fixed_21_seeds_and_their_installed_dt_needed_closure'),
              'seed_manifest_sha256': expected_manifest, 'seed_library_count': len(SEEDS),
              'extra_seed_library_count': len(extra_seeds), 'extra_manifest_sha256': extra_manifest_sha256,
              'source_verification_receipt_sha256': manifest.get('source_verification_receipt_sha256'),
              'transitive_library_count': len(observed) - len(SEEDS) - len(extra_seeds),
              'libraries': [observed[name] for name in sorted(observed)],
              'dependency_edges': edges, 'unresolved_dependency_inputs': sorted(missing),
              'supplied_dependency_closure_complete': not missing, 'total_library_bytes': total,
              'ct_rom_built': False, 'device_modified': False, 'runtime_abi_verified': False,
              'limitations': [
                  'Only fixed seed libraries, explicitly approved extra seeds and their same-build installed DT_NEEDED dependencies are collected.',
                  'Missing installed outputs are unresolved analysis inputs, not proof of system absence or ABI incompatibility.',
                  'Libraries loaded only via dlopen, global preload or other runtime namespaces are outside this collection.',
                  'A complete supplied dependency closure does not verify runtime, C++ layout or hardware ABI.']}
    return result, data, original


def collect(build_root, output, expected_manifest, extra_manifest_sha256=None):
    build_root, output = STAGE.no_symlinks(build_root), STAGE.no_symlinks(output)
    STAGE.require(not output.exists() and output.parent.is_dir(), 'fresh_output_directory_required')
    STAGE.require(output != build_root and build_root not in output.parents and output not in build_root.parents,
                  'output_must_be_separate_from_build_root')
    result, data, original = inspect(build_root, expected_manifest, extra_manifest_sha256)
    extra_raw = None
    if extra_manifest_sha256 is not None:
        extra_raw = STAGE.read_regular(build_root / 'abi-extra-libraries.json', STAGE.MAX_MANIFEST)
        STAGE.require(STAGE.digest(extra_raw) == extra_manifest_sha256, 'extra_manifest_changed')
    output.mkdir(mode=0o700)
    for row in result['libraries']:
        target = output / row['path']
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with target.open('xb') as stream:
            stream.write(data[row['module'] + '.so'])
        target.chmod(0o600)
        STAGE.require(STAGE.digest(STAGE.read_regular(target, MAX_LIBRARY)) == row['sha256'],
                      'collected_library_readback_mismatch')
    manifests = [('seed-abi-libraries.json', original), ('abi-libraries.json', STAGE.json_bytes(result))]
    if extra_raw is not None:
        manifests.append(('extra-abi-libraries.json', extra_raw))
    for name, raw in manifests:
        with (output / name).open('xb') as stream:
            stream.write(raw)
        os.chmod(output / name, 0o600)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build-root', required=True, type=Path)
    parser.add_argument('--seed-manifest-sha256', required=True)
    parser.add_argument('--extra-manifest-sha256')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = collect(args.build_root, args.output, args.seed_manifest_sha256, args.extra_manifest_sha256)
    print(json.dumps({'output': str(args.output), 'library_count': len(result['libraries']),
                      'supplied_dependency_closure_complete': result['supplied_dependency_closure_complete'],
                      'unresolved_dependency_inputs': result['unresolved_dependency_inputs'],
                      'manifest_sha256': STAGE.digest(STAGE.json_bytes(result)), 'runtime_abi_verified': False}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, UnicodeError, KeyError, TypeError, ELF.EXTRACT.ExtractionError) as error:
        raise SystemExit('ABI closure collection refused: ' + str(error))
