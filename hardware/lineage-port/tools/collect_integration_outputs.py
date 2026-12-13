#!/usr/bin/env python3
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import stat
import subprocess


HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


INVENTORY = load('outputs_inventory', HERE / 'integration_inventory.py')
STAGE = INVENTORY.STAGE
ELF = load('outputs_elf', HERE / 'elf_abi.py')
require = STAGE.require
PRODUCT = 'target/product/ct1105_sb'
ION = 'vendor/kaon/ct1105_sb/proprietary/system/lib/libion.so'
MAX_LIBRARY = 64 * 1024 * 1024
MAX_GRAPH = 512 * 1024 * 1024


def graph_digest(path):
    path = STAGE.no_symlinks(path)
    before = path.stat()
    require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= MAX_GRAPH, 'ninja_graph_size_or_type')
    digest, total = hashlib.sha256(), 0
    with path.open('rb') as stream:
        while True:
            line = stream.readline(4 * 1024 * 1024 + 1)
            if not line:
                break
            require(len(line) <= 4 * 1024 * 1024, 'ninja_line_size_limit')
            require(not re.match(rb'\s*(?:subninja|include)\s', line), 'additional_ninja_files_require_review')
            total += len(line)
            require(total <= MAX_GRAPH, 'ninja_graph_size_limit')
            digest.update(line)
    after = path.stat()
    require(total == before.st_size == after.st_size and before.st_mtime_ns == after.st_mtime_ns
            and before.st_ino == after.st_ino, 'ninja_graph_changed_while_reading')
    return digest.hexdigest()


def read_pinned(path, checksum):
    require(re.fullmatch('[0-9a-f]{64}', checksum or ''), 'input_hash_required')
    raw = STAGE.read_regular(path, STAGE.MAX_MANIFEST)
    require(STAGE.digest(raw) == checksum, 'input_hash_mismatch: ' + str(path))
    return json.loads(raw)


def verify_build_invocation(build, result):
    """Bind new results to the current request; retain explicitly scoped old evidence."""
    require(result.get('schema') in (1, 2), 'unsupported_build_result_schema')
    request_path = build / 'integration-build-request.json'
    if result['schema'] == 2:
        invocation = result.get('invocation_id')
        require(isinstance(invocation, str) and re.fullmatch('[0-9a-f]{32}', invocation),
                'build_invocation_id_required')
        request_sha = result.get('request_sha256')
        request = read_pinned(request_path, request_sha)
        require(request.get('schema') == 2 and request.get('invocation_id') == invocation,
                'build_request_invocation_mismatch')
        for name in ('staging_sha256', 'source_receipt_sha256', 'vendor_stage_sha256', 'runner_sha256'):
            require(isinstance(request.get(name), str) and re.fullmatch('[0-9a-f]{64}', request[name]),
                    'build_request_pin_missing: ' + name)
        require(isinstance(request.get('command'), list) and request['command'], 'build_request_command_missing')
        require(all(key in result and result[key] == value for key, value in request.items()),
                'build_result_request_fields_mismatch')
        return {'mode': 'current_request_hash_and_invocation_verified', 'verified': True,
                'invocation_id': invocation, 'request_sha256': request_sha}
    require('invocation_id' not in result and 'request_sha256' not in result,
            'invocation_fields_require_new_schema')
    # Legacy artifacts remain usable only as historical hash-pinned evidence.
    # In particular, they cannot stand in for a new in-progress/failed request.
    request_sha = None
    if request_path.exists() or request_path.is_symlink():
        raw = STAGE.read_regular(request_path, STAGE.MAX_MANIFEST)
        request_sha = STAGE.digest(raw)
        request = json.loads(raw)
        require(request.get('schema') == 1 and 'invocation_id' not in request and
                'request_sha256' not in request, 'legacy_result_with_new_request_rejected')
        require(all(key in result and result[key] == value for key, value in request.items()),
                'legacy_build_request_mismatch')
    return {'mode': 'legacy_hash_pinned_no_invocation_proof', 'verified': False,
            'invocation_id': None, 'request_sha256': request_sha}


def parse_queries(raw, targets):
    require(len(raw) <= 16 * 1024 * 1024, 'ninja_query_output_limit')
    records, current, section = {}, None, None
    for line in raw.decode('utf-8').splitlines():
        if not line:
            continue
        if not line.startswith(' '):
            require(line.endswith(':'), 'unexpected_query_header')
            current = line[:-1]
            require(current in targets and current not in records, 'unexpected_or_duplicate_query_target')
            records[current] = {'rule': None, 'explicit': [], 'implicit': [], 'order_only': []}
            section = None
        elif line.startswith('  input: '):
            require(current is not None and section is None, 'unexpected_query_input')
            rule = line[len('  input: '):]
            require(re.fullmatch('[A-Za-z0-9_.-]+', rule), 'invalid_query_rule')
            records[current]['rule'], section = rule, 'input'
        elif line == '  outputs:':
            require(current is not None, 'unexpected_query_outputs')
            section = 'outputs'
        elif line.startswith('    '):
            require(current is not None and section in ('input', 'outputs'), 'unexpected_query_dependency')
            if section == 'outputs':
                continue
            value = line[4:]
            category = 'explicit'
            if value.startswith('|| '):
                category, value = 'order_only', value[3:]
            elif value.startswith('| '):
                category, value = 'implicit', value[2:]
            require(value and len(value) < 4096, 'invalid_query_dependency')
            records[current][category].append(value)
            require(sum(len(records[current][key]) for key in ('explicit', 'implicit', 'order_only')) <= 4096,
                    'query_dependency_limit')
        else:
            raise ValueError('unexpected_query_format')
    require(set(records) == set(targets), 'query_targets_incomplete')
    require(all(row['rule'] is not None for row in records.values()), 'target_has_no_build_edge')
    return records


class NinjaQuery:
    def __init__(self, source, ninja_file):
        self.source, self.ninja_file = source, ninja_file
        self.tool = STAGE.no_symlinks(source / 'prebuilts/ninja/linux-x86/ninja')
        self.tool_sha = STAGE.digest(STAGE.read_regular(self.tool, 16 * 1024 * 1024))
        self.cache, self.batches = {}, []

    def __call__(self, targets):
        missing = sorted(set(targets) - set(self.cache))
        if missing:
            require(len(missing) <= 64, 'query_batch_limit')
            command = [str(self.tool), '-n', '-f', str(self.ninja_file), '-t', 'query'] + missing
            result = subprocess.run(command, cwd=self.source, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'},
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            require(result.returncode == 0, 'ninja_query_failed: ' + result.stderr.decode(errors='replace')[-1000:])
            self.cache.update(parse_queries(result.stdout, missing))
            self.batches.append({'command': command, 'stdout_sha256': STAGE.digest(result.stdout)})
        return {target: self.cache[target] for target in targets}


def required_modules(config, inventory):
    require(config.get('schema') == 1 and config.get('kind') == 'evaluated_android_product_configuration',
            'evaluated_config_required')
    for name, expected in {'TARGET_PRODUCT': 'lineage_ct1105_sb', 'TARGET_DEVICE': 'ct1105_sb',
                           'TARGET_ARCH': 'arm', 'TARGET_BOARD_PLATFORM': 'bigfish'}.items():
        require(config.get(name) == expected, 'wrong_product_identity: ' + name)
    require(config.get('installed_modules') == {}, 'previously_claimed_installed_modules_rejected')
    require(isinstance(config.get('PRODUCT_PACKAGES'), list), 'product_packages_missing')
    require(inventory.get('schema') == 1 and inventory.get('status') == 'private_offline_integration_inventory',
            'integration_inventory_required')
    require(inventory.get('unresolved_nonplatform_dependency_names') == [], 'unresolved_inventory_dependencies')
    platform = inventory.get('external_platform_modules_required_by_vendor_dt_needed')
    explicit = inventory.get('required_explicit_modules')
    require(isinstance(platform, list) and isinstance(explicit, list)
            and set(explicit) == {'libion', INVENTORY.ICU_MODULE}, 'unexpected_required_modules')
    names = sorted(set(platform + explicit))
    allowed = {name[:-3] for name in INVENTORY.PLATFORM_LIBRARIES} | set(explicit)
    require(1 <= len(names) <= 64 and all(isinstance(name, str) and
            re.fullmatch('lib[A-Za-z0-9_+.-]+', name) and '..' not in name and name in allowed for name in names),
            'unapproved_module_name')
    require(all(name in config['PRODUCT_PACKAGES'] for name in explicit), 'explicit_candidate_module_not_in_evaluated_product')
    return names


def inspect_module_files(source, build, config, inventory, query):
    modules = required_modules(config, inventory)
    product = build / PRODUCT
    rows, pending, seen = {}, {}, set()
    for module in modules:
        target = product / 'system/lib' / (module + '.so')
        raw = STAGE.read_regular(target, MAX_LIBRARY)
        elf = ELF.parse(raw)
        require(elf['type'] == 3 and elf['dynamic_symbols_present'] and elf['soname'] == module + '.so',
                'installed_shared_library_identity_mismatch: ' + module)
        rows[module] = {'module': module, 'path': 'system/lib/' + module + '.so',
                        'bytes': len(raw), 'sha256': STAGE.digest(raw), 'soname': elf['soname'],
                        'elf_class': elf['class'], 'machine': elf['machine'], 'needed': elf['needed'],
                        'ninja_install_chain': []}
        pending[module] = str(target)
    ion_rows = [row for row in inventory.get('expected_proprietary_files', []) if row.get('staged') == ION]
    require(len(ion_rows) == 1, 'pinned_stock_libion_identity_missing')
    ion_raw = STAGE.read_regular(source / ION, MAX_LIBRARY)
    require(STAGE.digest(ion_raw) == ion_rows[0]['sha256'] and len(ion_raw) == ion_rows[0]['bytes'],
            'stock_libion_input_changed')
    require(rows['libion']['sha256'] == ion_rows[0]['sha256'], 'installed_libion_not_exact_stock_prebuilt')
    for depth in range(5):
        if not pending:
            break
        records, following = query(list(pending.values())), {}
        for module, target in pending.items():
            require(target not in seen, 'cyclic_install_chain')
            seen.add(target)
            edge = records[target]
            require(edge['rule'] != 'phony', 'phony_install_edge_rejected')
            name = module + '.so'
            intermediate = str(product / 'obj/SHARED_LIBRARIES' / (module + '_intermediates')) + '/'
            alternatives = {str(product / 'obj/lib' / name), str(product / 'symbols/system/lib' / name)}
            candidates = []
            for candidate in edge['explicit']:
                if candidate in alternatives or (candidate.startswith(intermediate) and
                        candidate.endswith('/' + name) and '..' not in Path(candidate).parts):
                    candidates.append(candidate)
                if module == 'libion' and candidate == ION:
                    candidates.append(candidate)
            require(len(candidates) == 1, 'single_explicit_module_provider_required: ' + module)
            provider = candidates[0]
            provider_path = source / provider if provider == ION else Path(provider)
            raw = STAGE.read_regular(provider_path, MAX_LIBRARY)
            checksum = STAGE.digest(raw)
            if depth == 0:
                require(checksum == rows[module]['sha256'], 'installed_copy_differs_from_provider: ' + module)
            row = {'target': target, 'rule': edge['rule'], 'provider': provider,
                   'provider_sha256': checksum, 'provider_bytes': len(raw)}
            rows[module]['ninja_install_chain'].append(row)
            if provider == ION:
                rows[module]['module_provider_kind'] = 'pinned_original_stock_prebuilt'
            elif provider.startswith(intermediate) and module != 'libion':
                rows[module]['module_provider_kind'] = 'same_build_shared_library_intermediate'
            else:
                following[module] = provider
        pending = following
    require(not pending, 'install_chain_depth_limit')
    for module, row in rows.items():
        require(STAGE.digest(STAGE.read_regular(product / row['path'], MAX_LIBRARY)) == row['sha256'],
                'installed_file_changed_during_collection')
        for edge in row['ninja_install_chain']:
            path = source / edge['provider'] if edge['provider'] == ION else Path(edge['provider'])
            require(STAGE.digest(STAGE.read_regular(path, MAX_LIBRARY)) == edge['provider_sha256'],
                    'provider_changed_during_collection')
    return rows


def collect(source, build, config_path, config_sha, inventory_path, inventory_sha, result_sha):
    source, build = STAGE.no_symlinks(source), STAGE.no_symlinks(build)
    require(source.is_dir() and build.is_dir() and source.is_absolute() and build.is_absolute(), 'roots_required')
    config = read_pinned(config_path, config_sha)
    inventory = read_pinned(inventory_path, inventory_sha)
    require(inventory.get('effective_configuration_sha256') in (None, config_sha), 'inventory_config_mismatch')
    result_path = build / 'integration-build-result.json'
    result = read_pinned(result_path, result_sha)
    require(result.get('status') == 'systemimage_make_succeeded' and result.get('returncode') == 0,
            'successful_systemimage_build_required')
    invocation = verify_build_invocation(build, result)
    require(result.get('staging_sha256') == config.get('evidence', {}).get('staging_sha256') and
            result.get('vendor_stage_sha256') == inventory.get('stage_manifest_sha256'),
            'build_source_or_vendor_stage_mismatch')
    ninja_file = build / 'build-lineage_ct1105_sb.ninja'
    ninja_sha = graph_digest(ninja_file)
    query = NinjaQuery(source, ninja_file)
    rows = inspect_module_files(source, build, config, inventory, query)
    require(graph_digest(ninja_file) == ninja_sha, 'ninja_graph_changed_during_collection')
    for path, checksum in [(config_path, config_sha), (inventory_path, inventory_sha), (result_path, result_sha)]:
        read_pinned(path, checksum)
    require(verify_build_invocation(build, result) == invocation, 'build_request_changed_during_collection')
    report = copy.deepcopy(config)
    report['installed_modules'] = {name: [row['path']] for name, row in sorted(rows.items())}
    report['installed_modules_status'] = 'required_arm32_libraries_verified_from_files_and_ninja_install_edges'
    report['installed_module_evidence'] = {'schema': 1, 'scope': 'required_vendor_platform_dependencies_and_two_explicit_modules_only',
        'original_effective_config_sha256': config_sha, 'integration_inventory_sha256': inventory_sha,
        'successful_build_result_sha256': result_sha, 'ninja_graph': str(ninja_file), 'ninja_graph_sha256': ninja_sha,
        'build_invocation': invocation,
        'ninja_tool_sha256': query.tool_sha, 'read_only_query_batches': query.batches,
        'libraries': [rows[name] for name in sorted(rows)], 'system_image_contents_verified': False,
        'runtime_abi_verified': False, 'bootable_image_claimed': False, 'make_executed': False}
    return report


def main():
    parser = argparse.ArgumentParser()
    for name in ('source-root', 'build-root', 'effective-config', 'integration-inventory', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('effective-config-sha256', 'integration-inventory-sha256', 'build-result-sha256'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    output = STAGE.no_symlinks(args.output)
    source = STAGE.no_symlinks(args.source_root)
    require(output.parent.is_dir() and not output.exists() and output != source and source not in output.parents,
            'fresh_output_outside_source_required')
    result = collect(source, args.build_root, args.effective_config, args.effective_config_sha256,
                     args.integration_inventory, args.integration_inventory_sha256, args.build_result_sha256)
    with output.open('xb') as stream:
        stream.write(STAGE.json_bytes(result))
    print(json.dumps({'output': str(output), 'verified_installed_module_count': len(result['installed_modules']),
                      'system_image_contents_verified': False, 'runtime_abi_verified': False}))


if __name__ == '__main__':
    main()
