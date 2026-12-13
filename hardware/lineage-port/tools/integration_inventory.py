#!/usr/bin/env python3
import argparse
from collections import defaultdict
import importlib.util
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('integration_stage', HERE / 'stage_vendor.py')
STAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STAGE)
require = STAGE.require
SYSTEM_BYTES = 838860800
ICU_MODULE = 'libct1105_icu53compat'
ICU_MAPPING = '/system/bin/android_ir_user|libct1105_icu53compat.so'
FLAGS = ('CT1105_SB_EXPERIMENTAL_VENDOR_FILES', 'CT1105_SB_EXPERIMENTAL_STOCK_LIBION',
         'CT1105_SB_EXPERIMENTAL_ICU53_FORWARDER', 'CT1105_SB_EXPERIMENTAL_IR_ICU53_LOADER',
         'CT1105_SB_LEGACY_INPUT_NO_CAPTURE_POSITION', 'CT1105_SB_FRAMEBUFFER_ONLY')
PLATFORM_LIBRARIES = STAGE.EXTRACT.FRAMEWORK | {'libicuuc.so'}


def pinned(root, name, checksum):
    require(re.fullmatch('[0-9a-f]{64}', checksum or ''), 'manifest_hash_required')
    raw = STAGE.read_regular(root / name, STAGE.MAX_MANIFEST)
    require(STAGE.digest(raw) == checksum, 'manifest_hash_mismatch')
    return json.loads(raw)


def inspect_stage(root, checksum):
    root = STAGE.no_symlinks(root)
    manifest = pinned(root, 'stage-manifest.json', checksum)
    require(manifest.get('device') == 'CT1105-SB' and manifest.get('public_blobs') is False
            and manifest.get('stock_system_sha256') == STAGE.EXTRACT.SYSTEM_SHA256,
            'unapproved_private_stage')
    rows = manifest.get('files')
    require(isinstance(rows, list) and 1 <= len(rows) <= 32 and manifest.get('file_count') == len(rows),
            'invalid_stage_file_count')
    seen, result = set(), []
    for row in rows:
        source = row.get('source')
        require(source in STAGE.ALLOWED or source == STAGE.ION, 'unreviewed_proprietary_input')
        target = STAGE.relative(source[1:])
        require(target not in seen and row.get('target') == target and
                row.get('staged') == STAGE.PREFIX + target, 'duplicate_or_incorrect_stage_path')
        seen.add(target)
        raw = STAGE.read_regular(root / row['staged'], STAGE.EXTRACT.MAX_FILE)
        require(STAGE.digest(raw) == row.get('sha256') and len(raw) == row.get('bytes'),
                'stage_payload_changed')
        if source in STAGE.INTEGRATION_EXTRAS:
            require((row['sha256'], row['bytes']) == STAGE.INTEGRATION_EXTRAS[source],
                    'unapproved_integration_extra_identity')
        elf = STAGE.EXTRACT.elf32(raw) if raw.startswith(b'\x7fELF') else None
        require(elf == row.get('elf'), 'stage_elf_metadata_changed')
        result.append(dict(row, expected_mode='0755' if target.startswith('system/bin/') else '0644'))
    candidate = STAGE.read_regular(root / 'vendor/kaon/ct1105_sb/vendor-copy.candidate.mk', STAGE.MAX_MANIFEST)
    require(STAGE.digest(candidate) == manifest.get('candidate_makefile_sha256'), 'vendor_makefile_changed')
    expected = ['ifeq ($(TARGET_PRODUCT):$(CT1105_SB_EXPERIMENTAL_VENDOR_FILES),lineage_ct1105_sb:true)']
    expected += ['PRODUCT_COPY_FILES += ' + row['staged'] + ':' + row['target'] for row in rows
                 if row['integration'] == 'candidate_product_copy']
    expected += ['endif', '']
    require(candidate.decode() == '\n'.join(expected), 'vendor_makefile_copy_rules_mismatch')
    return manifest, result


def inspect_effective(config, rows, platform_modules):
    require(config.get('schema') == 1 and config.get('kind') == 'evaluated_android_product_configuration',
            'evaluated_product_configuration_required')
    for key, value in {'TARGET_PRODUCT': 'lineage_ct1105_sb', 'TARGET_DEVICE': 'ct1105_sb',
                       'TARGET_ARCH': 'arm', 'TARGET_BOARD_PLATFORM': 'bigfish'}.items():
        require(config.get(key) == value, 'unexpected_product_identity: ' + key)
    packages, copies, installed = config.get('PRODUCT_PACKAGES'), config.get('PRODUCT_COPY_FILES'), config.get('installed_modules')
    require(isinstance(packages, list) and all(isinstance(x, str) for x in packages)
            and isinstance(copies, list) and isinstance(installed, dict), 'invalid_effective_configuration')
    destinations, by_source = defaultdict(list), {}
    for spec in copies:
        require(isinstance(spec, str) and len(spec.split(':')) in (2, 3), 'invalid_product_copy_spec')
        source, target = spec.split(':')[:2]
        STAGE.relative(source); STAGE.relative(target)
        destinations[target].append('copy:' + source)
        by_source[(source, target)] = True
    for module, paths in installed.items():
        require(isinstance(module, str) and isinstance(paths, list), 'invalid_installed_module')
        for path in paths:
            STAGE.relative(path)
            destinations[path].append('module:' + module)
    collisions = [{'target': target, 'providers': sorted(set(providers))} for target, providers in sorted(destinations.items())
                  if len(set(providers)) > 1]
    missing_copy = [row['target'] for row in rows if row['integration'] == 'candidate_product_copy'
                    and (row['staged'], row['target']) not in by_source]
    required = sorted(set(platform_modules) | {'libion', ICU_MODULE})
    not_installed = [name for name in required if 'system/lib/' + name + '.so' not in installed.get(name, [])]
    variables = config.get('variables', {})
    require(isinstance(variables, dict), 'invalid_product_variables')
    wrong_flags = [flag for flag in FLAGS if variables.get(flag) != 'true']
    mappings = variables.get('LINKER_FORCED_SHIM_LIBS', [])
    if isinstance(mappings, str):
        mappings = mappings.split()
    require(isinstance(mappings, list) and all(isinstance(value, str) for value in mappings),
            'invalid_linker_mapping_list')
    return {'copy_or_module_collisions': collisions, 'missing_vendor_copy_rules': missing_copy,
            'required_platform_modules_not_installed': not_installed,
            'expected_candidate_flags_not_enabled': wrong_flags,
            'exact_ir_scoped_icu_mapping_present': ICU_MAPPING in mappings,
            'unexpected_global_icu_mapping': any(ICU_MODULE in value and value != ICU_MAPPING for value in mappings),
            'evaluated_module_installation_available': True}


def inventory(stage_root, stage_hash, config=None, config_hash=None):
    manifest, rows = inspect_stage(stage_root, stage_hash)
    providers = {row['elf']['soname'] or Path(row['source']).name: row['target'] for row in rows
                 if row['elf'] and row['source'].endswith('.so')}
    external = sorted({needed for row in rows for needed in (row['elf'] or {}).get('needed', [])
                       if needed not in providers})
    framework = sorted(name[:-3] for name in external if name in PLATFORM_LIBRARIES)
    unknown = sorted(set(external) - {name + '.so' for name in framework})
    report = {'schema': 1, 'status': 'private_offline_integration_inventory',
              'stage_manifest_sha256': stage_hash, 'effective_configuration_sha256': config_hash,
              'system_image_bytes': SYSTEM_BYTES, 'expected_proprietary_files': rows,
              'proprietary_file_count': len(rows), 'private_blobs_not_for_public_redistribution': True,
              'external_platform_modules_required_by_vendor_dt_needed': framework,
              'unresolved_nonplatform_dependency_names': unknown,
              'required_explicit_modules': ['libion', ICU_MODULE],
              'required_exact_icu_mapping': ICU_MAPPING, 'required_candidate_flags': list(FLAGS),
              'service_binary_presence': {name: 'system/bin/' + name in {x['target'] for x in rows}
                                          for name in ('rtk_ctl', 'amp_ctl', 'android_ir_user', 'wifinativeservice')},
              'bootable_image_claimed': False, 'runtime_hardware_verified': False, 'device_modified': False,
              'excluded': ['userdata and network credentials', 'device keys, securestore and RPMB',
                           'radio calibration and personal Bluetooth addresses', 'KT upgrade/reset/integrity services',
                           'raw partition images and signing private keys'],
              'unresolved_bringup': ['Stock kernel/ramdisk does not become Android 7 compatible through system.img alone.',
                                    'Framebuffer-only selection avoids the incompatible stock HWC layer ABI; EGL/Mali/gralloc, fences and actual display output remain unverified.',
                                    'LCD and amplifier helpers require reviewed rootdir actions and hardware permissions.',
                                    'Wi-Fi module ordering is known, but parameters/calibration/firmware paths remain unverified.',
                                    'Bluetooth transport and firmware/NV policy remain unverified.',
                                    'IR daemon startup, key layout and runtime behavior of the exact IR-scoped ICU loader mapping remain unverified; evaluated mapping presence is checked separately.']}
    if config is None:
        report['effective_configuration_checked'] = False
        report['integration_blockers'] = ['evaluated_product_configuration_missing']
    else:
        report['effective_configuration_checked'] = True
        report['effective_configuration'] = inspect_effective(config, rows, framework)
        result = report['effective_configuration']
        blockers = [key for key in ('copy_or_module_collisions', 'missing_vendor_copy_rules',
                    'required_platform_modules_not_installed', 'expected_candidate_flags_not_enabled') if result[key]]
        if not result['exact_ir_scoped_icu_mapping_present'] or result['unexpected_global_icu_mapping']:
            blockers.append('icu_loader_mapping_not_exact')
        report['integration_blockers'] = blockers
    if unknown:
        report['integration_blockers'].append('unresolved_nonplatform_dependencies')
    report['static_product_integration_complete'] = not report['integration_blockers']
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage-root', required=True, type=Path)
    parser.add_argument('--stage-manifest-sha256', required=True)
    parser.add_argument('--effective-config', type=Path)
    parser.add_argument('--effective-config-sha256')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    require(bool(args.effective_config) == bool(args.effective_config_sha256), 'effective_configuration_requires_hash')
    config = pinned(args.effective_config.parent, args.effective_config.name, args.effective_config_sha256) if args.effective_config else None
    result = inventory(args.stage_root, args.stage_manifest_sha256, config, args.effective_config_sha256)
    output = STAGE.no_symlinks(args.output)
    require(output.parent.is_dir() and not output.exists(), 'fresh_output_required')
    with output.open('xb') as stream:
        stream.write(STAGE.json_bytes(result))
    print(json.dumps({'output': str(output), 'proprietary_file_count': result['proprietary_file_count'],
                      'integration_blockers': result['integration_blockers'], 'bootable_image_claimed': False}))


if __name__ == '__main__':
    main()
