#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile
import uuid


SPEC = importlib.util.spec_from_file_location('image_integration', Path(__file__).with_name('integration_inventory.py'))
INTEGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INTEGRATION)
STAGE = INTEGRATION.STAGE
require = STAGE.require
MAX_FILES = 30000
MAX_BYTES = 838860800
MAX_TEXT = 2 * 1024 * 1024
PROPERTY_VALUES = {'ro.product.device': 'ct1105_sb', 'ro.product.model': 'CT1105_SB',
                   'ro.product.manufacturer': 'Kaonmedia', 'ro.build.version.sdk': '25',
                   'ro.product.cpu.abi': 'armeabi-v7a', 'ro.board.platform': 'bigfish'}
FORBIDDEN_NAMES = re.compile(r'(^|/)(?:\.git|\.codex[^/]*|securestore|\.ssh)(?:/|$)|'
                             r'(?:^|/)(?:accounts\.db|adb_keys|authorized_keys|id_rsa|id_ed25519)$|'
                             r'\.(?:pk8|p12|pfx|pcap|pcapng)$|'
                             r'(?:^|/)(?:mmcblk[^/]*|bootargs\d*|userdata|securestore|systemimage|recovery|spi[-_]?dump)\.(?:img|bin|raw|dump)$', re.I)
PRIVATE_KEY = re.compile(rb'-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----')
ASSIGNED_SECRET = re.compile(rb'^[ \t]*(?:psk|password|refresh_token|access_token)[ \t]*[:=][ \t]*(.*?)\s*$', re.M | re.I)
EXPECTED_EXEC_LABELS = {'bin/rtk_ctl': 'u:object_r:ct_lcd_exec:s0',
                        'bin/amp_ctl': 'u:object_r:ct_amp_exec:s0',
                        'bin/android_ir_user': 'u:object_r:ct_ir_exec:s0'}


def digest_file(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def filesystem_identity(image):
    with image.open('rb') as stream:
        stream.seek(1024)
        block = stream.read(1024)
    require(len(block) == 1024 and block[56:58] == b'\x53\xef', 'raw_ext4_superblock_required')
    count, log_size = struct.unpack_from('<I', block, 4)[0], struct.unpack_from('<I', block, 24)[0]
    incompat = struct.unpack_from('<I', block, 96)[0]
    if incompat & 0x80:
        count |= struct.unpack_from('<I', block, 336)[0] << 32
    require(log_size in (0, 1, 2), 'unexpected_ext4_block_size')
    block_size = 1024 << log_size
    require(count * block_size == image.stat().st_size == MAX_BYTES, 'filesystem_geometry_does_not_cover_raw_image')
    return {'block_size': block_size, 'block_count': count,
            'uuid': str(uuid.UUID(bytes=block[104:120])),
            'volume_label': block[120:136].rstrip(b'\0').decode('ascii')}


def safe_image_path(value):
    require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.+@/-]+', value)
            and not value.startswith('/') and all(part not in ('', '.', '..') for part in value.split('/')),
            'unsafe_image_path')
    return value


def check_file_policy(name, data):
    require(not FORBIDDEN_NAMES.search(name) and not name.startswith(('data/', 'persist/', 'runtime/')),
            'excluded_private_or_raw_material_path: ' + name)
    require(not private_key_candidate(data), 'private_key_material_detected: ' + name)
    if len(data) <= MAX_TEXT and b'\0' not in data:
        values = [match[1].strip() for match in ASSIGNED_SECRET.finditer(data)]
        require(all(value in (b'', b'""', b"''") for value in values), 'assigned_credential_detected: ' + name)


def private_key_candidate(data):
    matches = list(PRIVATE_KEY.finditer(data))
    if not matches:
        return False
    try:
        elf_identity(data)
    except ValueError:
        return True
    for match in matches:
        start, end = match.span()
        isolated_start = start >= 52 and data[start - 1:start] == b'\0'
        isolated_end = any(data.startswith(suffix, end) for suffix in (b'\0', b'\n\0', b'\r\n\0'))
        if not (isolated_start and isolated_end):
            return True
    return False


def read_tree(root):
    root = STAGE.no_symlinks(root)
    require(root.is_dir(), 'system_tree_missing')
    rows, total = {}, 0
    for directory, directories, names in os.walk(root, followlinks=False):
        for name in sorted(directories + names):
            path = Path(directory) / name
            relative = safe_image_path(str(path.relative_to(root)))
            check_file_policy(relative, b'')
            info = path.lstat()
            require(len(rows) < MAX_FILES, 'filesystem_entry_limit')
            if stat.S_ISLNK(info.st_mode):
                target = os.readlink(path)
                require('\n' not in target and '\0' not in target, 'invalid_symlink_target')
                rows[relative] = {'type': 'symlink', 'target': target}
            elif stat.S_ISDIR(info.st_mode):
                rows[relative] = {'type': 'directory'}
            else:
                require(stat.S_ISREG(info.st_mode), 'unexpected_system_tree_node')
                require(0 <= info.st_size <= MAX_BYTES, 'system_file_size_limit')
                total += info.st_size
                require(total <= MAX_BYTES, 'system_tree_exceeds_partition')
                raw = path.read_bytes()
                require(len(raw) == info.st_size, 'source_tree_changed_during_read')
                check_file_policy(relative, raw)
                rows[relative] = {'type': 'regular', 'bytes': len(raw), 'sha256': STAGE.digest(raw)}
    return rows


def parse_ls(output, parent):
    result = {}
    for line in output.splitlines():
        if not line:
            continue
        fields = line.split('/')
        require(len(fields) == 8 and fields[0] == fields[-1] == '', 'unrecognized_debugfs_listing')
        inode, mode, uid, gid, name, size = fields[1:7]
        if name in ('.', '..') or inode == '0':
            continue
        require(inode.isdigit() and int(inode) > 0 and re.fullmatch('[0-7]+', mode)
                and uid.isdigit() and gid.isdigit() and (not size or size.isdigit()),
                'invalid_debugfs_metadata')
        path = safe_image_path(parent + '/' + name if parent else name)
        require(path not in result, 'duplicate_debugfs_entry')
        kind = stat.S_IFMT(int(mode, 8))
        require(kind in (stat.S_IFDIR, stat.S_IFREG, stat.S_IFLNK), 'unexpected_ext4_node_type')
        result[path] = {'inode': int(inode), 'mode': int(mode, 8) & 0o7777,
                        'uid': int(uid), 'gid': int(gid),
                        'type': {stat.S_IFDIR: 'directory', stat.S_IFREG: 'regular', stat.S_IFLNK: 'symlink'}[kind],
                        'bytes': int(size) if size else None}
    return result


def command(argv, timeout=300):
    result = subprocess.run([str(item) for item in argv], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout)
    require(result.returncode == 0, 'read_only_tool_failed: ' + str(argv[0]) + ': ' +
            result.stderr.decode(errors='replace')[-1000:])
    return result


def debugfs(debugfs_tool, image, request):
    result = command([debugfs_tool, '-R', request, image])
    error = result.stderr.decode(errors='replace')
    require(not re.search(r'(File not found|Usage:|Could not|Command not found|Invalid |Bad |while |Error)', error, re.I),
            'debugfs_read_error: ' + error[-1000:])
    return result.stdout.decode()


def image_tree(debugfs_tool, image):
    rows, queue, directory_inodes = {}, [''], set()
    while queue:
        parent = queue.pop(0)
        entries = parse_ls(debugfs(debugfs_tool, image, 'ls -p /' + parent), parent)
        require(len(rows) + len(entries) <= MAX_FILES and not set(rows) & set(entries), 'image_tree_limit_or_duplicate')
        rows.update(entries)
        for path, row in entries.items():
            if row['type'] == 'directory':
                require(row['inode'] not in directory_inodes, 'directory_inode_cycle')
                directory_inodes.add(row['inode'])
                queue.append(path)
    return rows


def compare_paths(source, image):
    extra = set(image) - set(source)
    require(extra <= {'lost+found'}, 'unexpected_files_in_image: ' + repr(sorted(extra)[:20]))
    require(set(source) <= set(image), 'source_files_missing_from_image')
    if 'lost+found' in extra:
        require(image['lost+found']['type'] == 'directory', 'unexpected_lost_found_type')
    for path, row in source.items():
        require(image[path]['type'] == row['type'], 'image_node_type_mismatch: ' + path)


def parse_properties(raw):
    result = {}
    for line in raw.decode('utf-8').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, separator, value = line.partition('=')
        require(separator and re.fullmatch('[a-zA-Z0-9_.-]+', key) and key not in result,
                'duplicate_or_malformed_build_property')
        result[key] = value
    require(not any(key in result for key in ('ro.serialno', 'ro.boot.serialno', 'wifi.mac', 'persist.service.bdroid.bdaddr')),
            'device_unique_property_not_allowed')
    require(result.get('ro.ct1105.hw_bringup', '0') != '1' and result.get('ro.ct1105.amp_bringup', '0') != '1',
            'hardware_actions_must_remain_opt_in')
    return result


def properties(raw):
    result = parse_properties(raw)
    for key, value in PROPERTY_VALUES.items():
        require(result.get(key) == value, 'unexpected_build_property: ' + key)
    return {key: result[key] for key in PROPERTY_VALUES}


def elf_identity(raw):
    require(len(raw) >= 52 and raw[:7] == b'\x7fELF\x01\x01\x01', 'system_elf_must_be_little_endian_elf32')
    kind, machine, version = struct.unpack_from('<HHI', raw, 16)
    flags, header_size = struct.unpack_from('<IH', raw, 36)
    require(machine == 40 and version == 1 and header_size == 52 and flags >> 24 == 5
            and kind in (1, 2, 3), 'unexpected_system_elf')
    return {'class': 'ELF32', 'byte_order': 'little', 'machine': 'ARM', 'type': kind, 'flags': flags}


def read_symlink(debugfs_tool, image, name, scratch):
    value = debugfs(debugfs_tool, image, 'stat /' + name)
    match = re.search(r'^Fast link dest: "(.*)"$', value, re.M)
    if match is not None:
        return match[1]
    target = scratch / 'long-symlink'
    if target.exists():
        target.unlink()
    debugfs(debugfs_tool, image, 'dump /' + name + ' "' + str(target) + '"')
    require(target.is_file() and not target.is_symlink() and target.stat().st_size <= 4096,
            'symlink_payload_missing_or_oversized')
    return target.read_bytes().decode('utf-8')


def selinux_label(debugfs_tool, image, name):
    value = debugfs(debugfs_tool, image, 'ea_list /' + name)
    labels = re.findall(r'^\s+security\.selinux \((\d+)\) = "([^"\n]+)"$', value, re.M)
    require(len(labels) == 1, 'missing_or_unexpected_selinux_label: ' + name)
    size, encoded = labels[0]
    nul = encoded.endswith(r'\000')
    label = encoded[:-4] if nul else encoded
    require(re.fullmatch('u:object_r:[a-zA-Z0-9_]+:s0', label)
            and int(size) == len(label) + int(nul),
            'missing_or_unexpected_selinux_label: ' + name)
    require(name not in EXPECTED_EXEC_LABELS or label == EXPECTED_EXEC_LABELS[name],
            'unexpected_helper_selinux_label: ' + name)
    return label


def validate_root_output(root, contract_path, contract_hash, inventory):
    root = STAGE.no_symlinks(root)
    require(root.is_dir(), 'separate_root_output_missing')
    contract = INTEGRATION.pinned(contract_path.parent, contract_path.name, contract_hash)
    destinations = {'init.bigfish.rc': 'root/init.bigfish.rc',
                    'fstab.ct1105_sb': 'root/fstab.ct1105_sb',
                    'ueventd.bigfish.rc': 'root/ueventd.bigfish.rc'}
    require(contract.get('schemaVersion') == 1 and contract.get('runtimeVerified') is False
            and contract.get('bootableImageClaimed') is False and contract.get('defaultPropertyValues') == {}
            and contract.get('copyDestinations') == destinations
            and set(contract.get('candidateSha256', {})) == set(destinations), 'unreviewed_rootdir_contract')
    module_path = Path(__file__).parents[1] / 'device/kaon/ct1105_sb/tools/validate_rootdir.py'
    spec = importlib.util.spec_from_file_location('ct_rootdir_validation', module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    checks = {'init.bigfish.rc': module.validate_init, 'fstab.ct1105_sb': module.validate_fstab,
              'ueventd.bigfish.rc': module.validate_ueventd}
    files = {}
    for name, check in checks.items():
        raw = STAGE.read_regular(root / name, MAX_TEXT)
        require(STAGE.digest(raw) == contract['candidateSha256'][name], 'root_output_differs_from_reviewed_candidate: ' + name)
        check(raw.decode('utf-8'))
        check_file_policy(name, raw)
        files[name] = STAGE.digest(raw)
    init = STAGE.read_regular(root / 'init.rc', MAX_TEXT)
    require(STAGE.digest(init) == contract.get('officialSourceSha256', {}).get('system/core/rootdir/init.rc'),
            'root_platform_init_differs_from_pinned_source')
    require(re.search(rb'^import /init\.\$\{ro\.hardware\}\.rc\s*$', init, re.M), 'root_hardware_import_missing')
    defaults = STAGE.read_regular(root / 'default.prop', MAX_TEXT)
    parse_properties(defaults)
    check_file_policy('default.prop', defaults)
    files.update({'init.rc': STAGE.digest(init), 'default.prop': STAGE.digest(defaults)})
    providers = {row['source']: row for row in inventory['expected_proprietary_files']}
    require(set(contract.get('requiredExecutableProviders', {})) == {
                '/system/bin/rtk_ctl', '/system/bin/amp_ctl', '/system/lib/libampctl.so'},
            'root_helper_contract_coverage_incomplete')
    for name, expected in contract.get('requiredExecutableProviders', {}).items():
        require(name in providers and providers[name]['sha256'] == expected['sha256']
                and providers[name]['elf']['needed'] == expected['needed'], 'root_helper_provider_mismatch: ' + name)
    return {'status': 'separate_root_output_reviewed_subset_matches', 'contract_sha256': contract_hash,
            'files_sha256': files, 'root_files_not_in_system_image': True,
            'whole_root_output_validated': False, 'boot_image_packaged': False,
            'runtime_verified': False, 'unresolved': contract['unresolved']}


def validate(image, expected_image_hash, tree, inventory, output, debugfs_tool, fsck_tool):
    image, output, tree = STAGE.no_symlinks(image), STAGE.no_symlinks(output), STAGE.no_symlinks(tree)
    require(not any(character in str(output) for character in '\\"\n\r\0'),
            'validation_output_has_debugfs_command_delimiter')
    require(image.is_file() and image.stat().st_size == MAX_BYTES, 'raw_system_partition_size_required')
    require(re.fullmatch('[0-9a-f]{64}', expected_image_hash or '') and
            digest_file(image) == expected_image_hash, 'system_image_hash_mismatch')
    geometry = filesystem_identity(image)
    require(output.parent.is_dir() and not output.exists(), 'fresh_validation_output_required')
    require(output != tree and tree not in output.parents and output not in tree.parents,
            'validation_output_must_be_separate')
    source = read_tree(tree)
    require('build.prop' in source, 'system_build_properties_missing')
    reviewed_properties = properties((tree / 'build.prop').read_bytes())
    output.mkdir(mode=0o700)
    try:
        checked = subprocess.run([str(fsck_tool), '-f', '-n', str(image)], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, timeout=600)
        (output / 'e2fsck-readonly.txt').write_bytes(checked.stdout + checked.stderr)
        require(checked.returncode == 0, 'readonly_filesystem_check_failed: ' + str(checked.returncode))
        listed = image_tree(debugfs_tool, image)
        compare_paths(source, listed)
        elf_records = []
        with tempfile.TemporaryDirectory(prefix='image-payload-', dir=output) as temporary:
            scratch = Path(temporary)
            regulars = [(path, row) for path, row in sorted(source.items()) if row['type'] == 'regular']
            commands = []
            for index, (path, row) in enumerate(regulars):
                commands.append('dump /' + path + ' "' + str(scratch / str(index)) + '"')
            batch = scratch / 'read-only-commands.txt'
            batch.write_text('\n'.join(commands) + '\n')
            result = command([debugfs_tool, '-f', batch, image], timeout=600)
            require(not re.search(rb'(File not found|Could not|Command not found|Invalid |Bad |while |Error)', result.stderr, re.I),
                    'debugfs_batch_read_failed')
            for index, (path, row) in enumerate(regulars):
                payload = scratch / str(index)
                require(payload.is_file() and not payload.is_symlink(), 'image_payload_read_missing')
                raw = payload.read_bytes()
                require(len(raw) == row['bytes'] and STAGE.digest(raw) == row['sha256'],
                        'image_payload_differs_from_build_tree: ' + path)
                check_file_policy(path, raw)
                if raw.startswith(b'\x7fELF'):
                    parsed = elf_identity(raw)
                    elf_records.append({'path': path, 'sha256': row['sha256'], 'elf': parsed})
                payload.unlink()
            for path, row in source.items():
                if row['type'] == 'symlink':
                    require(read_symlink(debugfs_tool, image, path, scratch) == row['target'],
                            'image_symlink_target_mismatch: ' + path)
        labels, vendor_metadata, needed_edges = {}, {}, []
        for row in inventory['expected_proprietary_files']:
            path = row['target'][len('system/'):]
            require(path in source and source[path]['sha256'] == row['sha256'] and
                    source[path]['bytes'] == row['bytes'], 'reviewed_vendor_payload_missing_or_changed: ' + path)
            actual = listed[path]
            require(actual['uid'] == 0 and actual['gid'] == (2000 if path.startswith('bin/') else 0)
                    and actual['mode'] == int(row['expected_mode'], 8),
                    'vendor_payload_image_permissions_mismatch: ' + path)
            labels[path] = selinux_label(debugfs_tool, image, path)
            vendor_metadata[path] = {key: actual[key] for key in ('mode', 'uid', 'gid')}
            for needed in (row.get('elf') or {}).get('needed', []):
                providers = [prefix + needed for prefix in ('lib/', 'vendor/lib/') if prefix + needed in source]
                require(providers, 'vendor_needed_library_missing_from_image: ' + path + ':' + needed)
                needed_edges.append({'consumer': path, 'needed': needed, 'candidate_provider_paths': providers,
                                     'runtime_loader_resolution_verified': False})
        for module in inventory.get('required_explicit_modules', []):
            require('lib/' + module + '.so' in source, 'explicit_library_module_missing_from_image: ' + module)
        require(read_tree(tree) == source, 'build_tree_changed_during_validation')
        require(digest_file(image) == expected_image_hash, 'image_changed_during_read_only_validation')
        report = {'schema': 1, 'status': 'offline_system_image_structurally_validated',
                  'system_image_sha256': expected_image_hash, 'system_image_bytes': MAX_BYTES,
                  'raw_ext4': True, 'readonly_e2fsck_exit_code': 0,
                  'filesystem_identity': geometry,
                  'source_tree_entry_count': len(source), 'all_image_paths_matched_build_tree': True,
                  'all_regular_file_payloads_matched_build_tree': True,
                  'all_symlinks_matched_build_tree': True, 'reviewed_properties': reviewed_properties,
                  'reviewed_vendor_payloads_verified': inventory['proprietary_file_count'],
                  'vendor_file_selinux_labels': labels,
                  'vendor_file_permissions': vendor_metadata,
                  'vendor_direct_needed_provider_presence': needed_edges,
                  'static_product_integration_complete': inventory.get('static_product_integration_complete', False),
                  'product_integration_blockers': inventory.get('integration_blockers', []),
                  'elf_count': len(elf_records), 'elf_files': elf_records,
                  'files': source, 'known_private_material_indicators_found': False,
                  'system_image_modified': False, 'device_modified': False,
                  'bootable_image_claimed': False, 'kernel_ramdisk_compatibility_verified': False,
                  'rootdir_validated_separately_required': True, 'runtime_hardware_verified': False,
                  'limitations': ['File policy detects specified paths, private-key candidates and credential assignments; it is not proof against every possible secret encoding.',
                                  'An isolated NUL-terminated private-key BEGIN marker in an ARM32 ELF is treated as a format constant; associated, separated or differently encoded secret material cannot be ruled out by this indicator scan.',
                                  'This validates a separately built system filesystem, not a signed boot container, loader acceptance, partition flashing or working hardware.',
                                  'Root init/fstab/ueventd files belong to the separate root output and are not validated as files inside system.img.']}
        (output / 'validation.json').write_bytes(STAGE.json_bytes(report))
        return report
    except Exception as error:
        (output / 'failure.json').write_bytes(STAGE.json_bytes({'status': 'image_validation_failed', 'reason': str(error),
                                                              'device_modified': False, 'bootable_image_claimed': False}))
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', required=True, type=Path)
    parser.add_argument('--image-sha256', required=True)
    parser.add_argument('--system-tree', required=True, type=Path)
    parser.add_argument('--inventory', required=True, type=Path)
    parser.add_argument('--inventory-sha256', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--root-tree', type=Path)
    parser.add_argument('--root-contract', type=Path)
    parser.add_argument('--root-contract-sha256')
    parser.add_argument('--debugfs', default='debugfs')
    parser.add_argument('--e2fsck', default='e2fsck')
    args = parser.parse_args()
    require(len([x for x in (args.root_tree, args.root_contract, args.root_contract_sha256) if x is not None]) in (0, 3),
            'root_output_requires_contract_and_hash')
    inventory = INTEGRATION.pinned(args.inventory.parent, args.inventory.name, args.inventory_sha256)
    require(inventory.get('status') == 'private_offline_integration_inventory' and
            inventory.get('system_image_bytes') == MAX_BYTES and inventory.get('bootable_image_claimed') is False,
            'reviewed_integration_inventory_required')
    root_review = validate_root_output(args.root_tree, args.root_contract, args.root_contract_sha256, inventory) if args.root_tree else None
    result = validate(args.image, args.image_sha256, STAGE.no_symlinks(args.system_tree), inventory,
                      args.output, args.debugfs, args.e2fsck)
    if root_review is not None:
        (args.output / 'root-output-validation.json').write_bytes(STAGE.json_bytes(root_review))
    print(json.dumps({key: result[key] for key in ('status', 'system_image_sha256', 'elf_count', 'bootable_image_claimed')}))


if __name__ == '__main__':
    main()
