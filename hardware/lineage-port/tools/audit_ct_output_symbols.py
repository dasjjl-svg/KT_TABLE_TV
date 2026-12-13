#!/usr/bin/env python3
import argparse
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('ct_output_generic_audit', HERE / 'audit_vendor_symbols.py')
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)
STAGE, ELF = AUDIT.STAGE, AUDIT.ELF
require = STAGE.require
MAX_FILE = 64 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024
MAX_FILES = 128
SHIM = AUDIT.ICU_LINK.SONAME
SEARCH_DIRS = ('system/lib', 'system/vendor/lib')
MODULE_STATUS = 'required_arm32_libraries_verified_from_files_and_ninja_install_edges'


def checksum(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value), 'sha256_required')
    return value


def pinned(path, expected):
    raw = STAGE.read_regular(path, STAGE.MAX_MANIFEST)
    require(STAGE.digest(raw) == checksum(expected), 'manifest_hash_mismatch: ' + str(path))
    return json.loads(raw)


def library_name(value):
    require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_+.-]+\.so', value)
            and '..' not in value, 'unsafe_needed_basename')
    return value


def provenance(build, config, inventory, build_sha, config_sha):
    require(build.get('status') == 'systemimage_make_succeeded' and build.get('returncode') == 0,
            'successful_ct_systemimage_build_required')
    require(build.get('device_modified') is False and build.get('bootable_image_claimed') is False,
            'unexpected_build_runtime_claim')
    image = build.get('image', {})
    require(image.get('bytes') == 838860800, 'expected_system_image_size_required')
    checksum(image.get('sha256'))
    require(config.get('schema') == 1 and config.get('kind') == 'evaluated_android_product_configuration',
            'evaluated_ct_config_required')
    for key, value in {'TARGET_PRODUCT': 'lineage_ct1105_sb', 'TARGET_DEVICE': 'ct1105_sb',
                       'TARGET_ARCH': 'arm', 'TARGET_BOARD_PLATFORM': 'bigfish'}.items():
        require(config.get(key) == value, 'wrong_ct_product: ' + key)
    require(config.get('installed_modules_status') == MODULE_STATUS, 'actual_installed_module_evidence_required')
    evidence = config.get('installed_module_evidence', {})
    require(evidence.get('schema') == 1 and evidence.get('successful_build_result_sha256') == build_sha
            and evidence.get('make_executed') is False and evidence.get('runtime_abi_verified') is False,
            'installed_module_build_provenance_mismatch')
    require(build.get('schema') in (1, 2), 'unsupported_build_result_schema')
    if build['schema'] == 2:
        invocation = evidence.get('build_invocation', {})
        identifier = build.get('invocation_id')
        require(isinstance(identifier, str) and re.fullmatch('[0-9a-f]{32}', identifier),
                'build_invocation_id_required')
        checksum(build.get('request_sha256'))
        require(invocation.get('mode') == 'current_request_hash_and_invocation_verified'
                and invocation.get('verified') is True and invocation.get('invocation_id') == identifier
                and invocation.get('request_sha256') == build['request_sha256'],
                'installed_module_invocation_provenance_mismatch')
    else:
        require('invocation_id' not in build and 'request_sha256' not in build,
                'invocation_fields_require_new_schema')
    for key in ('original_effective_config_sha256', 'integration_inventory_sha256', 'ninja_graph_sha256', 'ninja_tool_sha256'):
        checksum(evidence.get(key))
    require(config.get('evidence', {}).get('staging_sha256') == build.get('staging_sha256'),
            'installed_config_staging_mismatch')
    checksum(build.get('staging_sha256')); checksum(build.get('vendor_stage_sha256'))
    require(inventory.get('schema') == 1 and inventory.get('status') == 'private_offline_integration_inventory'
            and inventory.get('effective_configuration_sha256') == config_sha
            and inventory.get('stage_manifest_sha256') == build.get('vendor_stage_sha256'),
            'final_inventory_provenance_mismatch')
    require(inventory.get('static_product_integration_complete') is True
            and inventory.get('integration_blockers') == []
            and inventory.get('unresolved_nonplatform_dependency_names') == [], 'completed_final_inventory_required')
    require(inventory.get('private_blobs_not_for_public_redistribution') is True
            and inventory.get('runtime_hardware_verified') is False
            and inventory.get('device_modified') is False, 'unexpected_inventory_scope')
    effective = inventory.get('effective_configuration', {})
    require(effective.get('exact_ir_scoped_icu_mapping_present') is True
            and effective.get('unexpected_global_icu_mapping') is False, 'exact_icu_scope_required')
    mappings = config.get('variables', {}).get('LINKER_FORCED_SHIM_LIBS')
    if isinstance(mappings, str):
        mappings = mappings.split()
    require(isinstance(mappings, list) and mappings.count(AUDIT.ICU_MAPPING) == 1
            and all(SHIM not in value or value == AUDIT.ICU_MAPPING for value in mappings),
            'unexpected_icu_mapping')
    for flag in ('CT1105_SB_EXPERIMENTAL_ICU53_FORWARDER', 'CT1105_SB_EXPERIMENTAL_IR_ICU53_LOADER'):
        require(config.get('variables', {}).get(flag) == 'true', 'icu_module_not_enabled_in_product')
    rows = evidence.get('libraries')
    require(isinstance(rows, list) and 1 <= len(rows) <= 64, 'invalid_installed_module_evidence_count')
    expected = set(inventory.get('external_platform_modules_required_by_vendor_dt_needed', []))
    require(set(inventory.get('required_explicit_modules', [])) == {'libion', SHIM[:-3]},
            'unexpected_explicit_modules')
    expected.update(inventory['required_explicit_modules'])
    found = {}
    for row in rows:
        name = row.get('module')
        require(isinstance(name, str) and re.fullmatch(r'lib[A-Za-z0-9_+.-]+', name) and '..' not in name,
                'unsafe_installed_module_name')
        path = 'system/lib/' + name + '.so'
        require(name not in found and row.get('path') == path and row.get('soname') == name + '.so'
                and config.get('installed_modules', {}).get(name) == [path], 'installed_module_path_or_identity_mismatch')
        require(isinstance(row.get('ninja_install_chain'), list) and row['ninja_install_chain'],
                'ninja_install_evidence_missing')
        require(row.get('module_provider_kind') == ('pinned_original_stock_prebuilt' if name == 'libion'
                    else 'same_build_shared_library_intermediate'), 'wrong_installed_provider_kind')
        checksum(row.get('sha256'))
        require(isinstance(row.get('bytes'), int) and 0 < row['bytes'] <= MAX_FILE, 'invalid_installed_size')
        found[name] = row
    require(set(found) == expected and set(config['installed_modules']) == expected,
            'installed_evidence_module_set_mismatch')
    return found


class Tree:
    def __init__(self, root):
        self.root = STAGE.no_symlinks(root)
        require(self.root.is_dir(), 'product_root_required')
        self.rows, self.parsed, self.absent, self.total = {}, {}, set(), 0

    def read(self, relative, expected=None, role='same_product_transitive_file_not_individually_ninja_traced'):
        relative = STAGE.relative(relative)
        require(relative.startswith('system/'), 'outside_system_tree')
        if relative not in self.rows:
            require(len(self.rows) < MAX_FILES, 'closure_file_limit')
            raw = STAGE.read_regular(self.root / relative, MAX_FILE)
            self.total += len(raw)
            require(self.total <= MAX_TOTAL, 'closure_size_limit')
            elf = ELF.parse(raw)
            require(elf['type'] == 3 and elf['dynamic_symbols_present'], 'dynamic_arm32_elf_required')
            require(len(elf['needed']) <= MAX_FILES, 'dependency_list_limit')
            AUDIT.ICU_LINK.reject_embedded_search_paths(raw)
            self.parsed[relative] = elf
            self.rows[relative] = {'path': relative, 'sha256': STAGE.digest(raw), 'bytes': len(raw),
                                   'needed': elf['needed'], 'soname': elf['soname'], 'evidence_role': role}
        row = self.rows[relative]
        if expected is not None:
            require(row['sha256'] == expected.get('sha256') and row['bytes'] == expected.get('bytes'),
                    'installed_payload_hash_or_size_mismatch: ' + relative)
        return {'id': 'installed:/' + relative, 'origin': 'actual_ct_output',
                'name': Path(relative).name, 'elf': self.parsed[relative]}

    def lookup(self, name):
        library_name(name)
        require(name != SHIM, 'icu_shim_must_not_enter_global_dependency_graph')
        matches = []
        for directory in SEARCH_DIRS:
            path = directory + '/' + name
            absolute = STAGE.no_symlinks(self.root / path)
            if absolute.exists():
                matches.append(path)
            else:
                self.absent.add(path)
        require(len(matches) <= 1, 'ambiguous_installed_provider: ' + name)
        if not matches:
            return None
        result = self.read(matches[0])
        require(result['elf']['soname'] in (None, name), 'dependency_soname_mismatch')
        return result

    def recheck(self):
        for path, row in self.rows.items():
            require(STAGE.digest(STAGE.read_regular(self.root / path, MAX_FILE)) == row['sha256'],
                    'installed_tree_changed_during_audit')
        for path in self.absent:
            require(not STAGE.no_symlinks(self.root / path).exists(), 'missing_provider_appeared_during_audit')


def inspect_tree(root, installed, inventory):
    tree = Tree(root)
    for row in installed.values():
        item = tree.read(row['path'], row, 'pinned_actual_module_and_ninja_install_evidence')
        require(item['elf']['soname'] == row['soname'] and item['elf']['needed'] == row.get('needed'),
                'installed_elf_evidence_mismatch')
    stock_rows = inventory.get('expected_proprietary_files')
    require(isinstance(stock_rows, list) and 1 <= len(stock_rows) <= 32, 'invalid_vendor_file_count')
    consumers, seen, skipped = [], set(), []
    for row in stock_rows:
        source = row.get('source')
        require(source in STAGE.ALLOWED or source == STAGE.ION, 'unapproved_vendor_input')
        target = source[1:]
        require(target not in seen and row.get('target') == target
                and row.get('staged') == STAGE.PREFIX + target, 'vendor_path_mismatch_or_duplicate')
        seen.add(target)
        checksum(row.get('sha256'))
        if not row.get('elf') or row['elf'].get('type') != 3:
            skipped.append({'path': target, 'reason': 'not_userspace_dynamic_elf'})
            continue
        item = tree.read(target, row, 'pinned_stock_bytes_in_actual_installed_tree')
        require(item['elf']['needed'] == row['elf'].get('needed')
                and item['elf']['soname'] == row['elf'].get('soname'), 'vendor_elf_metadata_mismatch')
        item['id'] = 'stock:' + source
        consumers.append(item)
    require(any(c['id'] == AUDIT.ICU_CONSUMER for c in consumers), 'ir_consumer_required')
    require(STAGE.ION[1:] in seen, 'installed_stock_libion_pin_required')
    shim = tree.read('system/lib/' + SHIM)
    require(shim['elf']['soname'] == SHIM, 'actual_icu_soname_mismatch')
    exports = {s['name'] for s in shim['elf']['exports'] if s['type'] in (2, 10)}
    require(exports == AUDIT.ICU_LINK.EXPORTS, 'actual_icu_function_exports_mismatch')
    for name in AUDIT.ICU_LINK.EXPORTS:
        rows = [x for x in shim['elf']['exports'] if x['name'] == name]
        require(len(rows) == 1 and rows[0]['type'] == 2 and rows[0]['binding'] == 'GLOBAL'
                and rows[0]['visibility'] == 0 and rows[0]['version'] is None,
                'actual_icu_export_binding_or_type_mismatch')
    imports = {s['name'] for s in shim['elf']['imports'] if s['name'].endswith(('_53', '_56'))}
    require(imports == AUDIT.ICU_LINK.IMPORTS and 'libicuuc.so' in shim['elf']['needed'],
            'actual_icu_import_contract_mismatch')
    providers, missing = {}, set()
    queue = [name for item in consumers + [shim] for name in item['elf']['needed']]
    while queue:
        name = library_name(queue.pop(0))
        require(name != SHIM, 'unexpected_direct_icu_dependency')
        if name in providers or name in missing:
            continue
        require(len(providers) + len(missing) < MAX_FILES, 'dependency_closure_name_limit')
        item = tree.lookup(name)
        if item is None:
            missing.add(name)
        else:
            providers[name] = item
            queue.extend(item['elf']['needed'])
    comparisons = []
    for item in consumers:
        result = AUDIT.compare_scoped_icu(item, providers, shim)
        if item['id'] == AUDIT.ICU_CONSUMER:
            result['loader_mapping_configured_in_evaluated_product'] = True
        comparisons.append(result)
    comparisons.append(AUDIT.compare_consumer(shim, providers))
    counts = Counter()
    for result in comparisons:
        counts.update(result['status_counts'])
    tree.recheck()
    return {'consumers': comparisons, 'status_counts': dict(sorted(counts.items())),
            'strong_imports_without_candidate': sum(value for key, value in counts.items()
                if key.startswith('strong_') or key == 'icu53_vs56_symbol_name_mismatch'),
            'symbol_candidates_with_type_difference': sum(bool(candidate.get('type_difference'))
                for result in comparisons for row in result['symbol_results'] for candidate in row['candidates']),
            'private_vendor_consumer_count': len(consumers), 'installed_file_count': len(tree.rows),
            'installed_files': [tree.rows[k] for k in sorted(tree.rows)], 'skipped': skipped,
            'missing_dependency_inputs': sorted(missing),
            'all_supplied_dependency_closures_complete': all(not x['missing_libraries'] for x in comparisons),
            'scoped_shim': {'path': 'system/lib/' + SHIM, 'sha256': tree.rows['system/lib/' + SHIM]['sha256'],
                            'mapping': AUDIT.ICU_MAPPING, 'global_provider': False,
                            'product_mapping_configured': True, 'runtime_loader_verified': False}}


def audit(product_root, build_path, build_sha, config_path, config_sha, inventory_path, inventory_sha):
    build = pinned(build_path, build_sha)
    config = pinned(config_path, config_sha)
    inventory = pinned(inventory_path, inventory_sha)
    installed = provenance(build, config, inventory, build_sha, config_sha)
    result = inspect_tree(product_root, installed, inventory)
    for path, expected in ((build_path, build_sha), (config_path, config_sha), (inventory_path, inventory_sha)):
        pinned(path, expected)
    result.update(schema=1, status='actual_ct_installed_tree_symbol_candidates_audited',
        product='lineage_ct1105_sb', build_result_sha256=build_sha, installed_config_sha256=config_sha,
        final_inventory_sha256=inventory_sha, vendor_stage_sha256=inventory['stage_manifest_sha256'],
        source_staging_sha256=build['staging_sha256'], system_image_declared_sha256=build['image']['sha256'],
        implementation_sha256={path.relative_to(HERE.parent).as_posix():
            STAGE.digest(STAGE.read_regular(path, STAGE.MAX_MANIFEST)) for path in
            [HERE / name for name in ('audit_ct_output_symbols.py', 'audit_vendor_symbols.py',
                'elf_abi.py', 'extract_stock.py', 'stage_vendor.py')] +
            [HERE.parent / 'compatibility/shims/icu53-to56/link_target.py']},
        system_image_bytes_read_or_verified=False, generic_reference_result_reused=False,
        source_or_build_out_modified=False, device_modified=False, runtime_abi_verified=False,
        runtime_loader_verified=False, runtime_hardware_verified=False, bootable_image_claimed=False,
        abi_compatibility_conclusion='not_determined',
        limitations=['Only actual installed-tree DT_NEEDED export candidates are compared; loading and execution are not performed.',
          'Transitive files without direct installed-module evidence are marked individually; their Ninja provenance is not inferred.',
          'Consumers audited are the selected stock dynamic ELF files and the actual ICU shim; not every platform provider import is audited.',
          'Missing dependency files are incomplete inputs, not a demonstrated ABI failure.',
          'No reproduction of loader namespaces, global preload/interposition, dlopen, relocation order or symbol-address selection.',
          'Matching names/versions do not verify C++ layouts, gralloc/private handles, ION ioctls, fences or device behavior.',
          'The compiled ICU module is considered only for the exact IR mapping; global injection and runtime conversion are not inferred.',
          'The final system image must be validated separately against this installed tree.'])
    return result


def output_boundary(product, output):
    require(product.parts[-3:] == ('target', 'product', 'ct1105_sb'), 'ct_product_root_layout_required')
    build_root = product.parents[2]
    require(output.parent.is_dir() and not output.exists() and output != build_root
            and build_root not in output.parents, 'fresh_output_outside_build_required')


def main():
    parser = argparse.ArgumentParser()
    for name in ('product-root', 'build-result', 'installed-config', 'final-inventory', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    for name in ('build-result-sha256', 'installed-config-sha256', 'final-inventory-sha256'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    product = STAGE.no_symlinks(args.product_root)
    require(bool(os.statvfs(product).f_flag & os.ST_RDONLY), 'product_tree_must_be_read_only')
    output = STAGE.no_symlinks(args.output)
    output_boundary(product, output)
    result = audit(product, args.build_result, args.build_result_sha256,
                   args.installed_config, args.installed_config_sha256,
                   args.final_inventory, args.final_inventory_sha256)
    with output.open('xb') as stream:
        stream.write(STAGE.json_bytes(result))
    os.chmod(output, 0o600)
    print(json.dumps({'output': str(output), 'status_counts': result['status_counts'],
                     'missing_dependency_inputs': result['missing_dependency_inputs'],
                     'runtime_abi_verified': False}))


if __name__ == '__main__':
    main()
