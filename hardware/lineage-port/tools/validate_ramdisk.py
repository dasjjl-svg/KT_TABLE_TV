#!/usr/bin/env python3
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import struct
import zlib


MAX_COMPRESSED = 32 * 1024 * 1024
MAX_UNCOMPRESSED = 128 * 1024 * 1024
MAX_ENTRIES = 10000
FS_MGR_SOURCE_SHA256 = '20943359355a8e80f07d245f92a19a5881ce2ce97673ccc3b915f860deb9d3b7'
MKBOOTFS_SOURCE_SHA256 = 'd829ffb0691a25200db9fa5837a7e5240fdb7ad058df4f0b725a7ff50503e7e2'


class ValidationError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def regular_bytes(path, limit):
    path = Path(path)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode), 'input_must_be_regular_file')
    require(info.st_size <= limit, 'input_too_large')
    return path.read_bytes()


def unpack_gzip(data):
    require(0 < len(data) <= MAX_COMPRESSED, 'compressed_size_out_of_bounds')
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        raw = decoder.decompress(data, MAX_UNCOMPRESSED + 1)
    except zlib.error as exc:
        raise ValidationError('invalid_gzip') from exc
    require(len(raw) <= MAX_UNCOMPRESSED, 'expanded_size_out_of_bounds')
    require(decoder.eof, 'truncated_or_oversized_gzip')
    require(not decoder.unused_data and not decoder.unconsumed_tail,
            'extra_gzip_member_or_trailing_bytes')
    return raw


def normalized_name(name):
    if name.startswith('./'):
        name = name[2:]
    if name == '.':
        return '.'
    require(bool(name) and not name.startswith('/'), 'invalid_archive_path')
    require(all(part not in ('', '.', '..') for part in name.split('/')),
            'noncanonical_archive_path')
    require(not any(ord(c) < 32 or c == '\\' for c in name), 'invalid_path_character')
    return name


def align4(value):
    return (value + 3) & ~3


def parse_newc(raw, allowed_character_nodes=None):
    allowed_character_nodes = {} if allowed_character_nodes is None else dict(allowed_character_nodes)
    for name, numbers in allowed_character_nodes.items():
        require(normalized_name(name) == name and name.startswith('dev/') and
                isinstance(numbers, tuple) and len(numbers) == 2 and
                all(type(value) is int and 0 <= value <= 0xfffff for value in numbers),
                'invalid_character_node_allowlist')
    require(len(raw) <= MAX_UNCOMPRESSED, 'archive_too_large')
    offset, entries, payloads = 0, {}, {}
    while True:
        require(offset + 110 <= len(raw), 'truncated_cpio_header')
        header = raw[offset:offset + 110]
        require(header[:6] in (b'070701', b'070702'), 'unsupported_cpio_magic')
        require(re.fullmatch(b'[0-9a-fA-F]{104}', header[6:]) is not None,
                'invalid_cpio_numeric_header')
        values = [int(header[i:i + 8], 16) for i in range(6, 110, 8)]
        ino, mode, uid, gid, nlink, mtime, size, devmajor, devminor, rmajor, rminor, namesize, checksum = values
        require(1 <= namesize <= 4096, 'invalid_cpio_name_size')
        name_start, name_end = offset + 110, offset + 110 + namesize
        require(name_end <= len(raw), 'truncated_cpio_name')
        encoded_name = raw[name_start:name_end]
        require(encoded_name[-1:] == b'\0' and b'\0' not in encoded_name[:-1], 'invalid_cpio_name')
        try:
            original_name = encoded_name[:-1].decode('utf-8')
        except UnicodeDecodeError as exc:
            raise ValidationError('invalid_utf8_name') from exc
        start, end = align4(name_end), align4(name_end) + size
        require(end <= len(raw) and align4(end) <= len(raw), 'truncated_cpio_payload')
        require(not any(raw[name_end:start]) and not any(raw[end:align4(end)]),
                'nonzero_cpio_padding')
        content = raw[start:end]
        if header[:6] == b'070702':
            require(sum(content) & 0xffffffff == checksum, 'cpio_checksum_mismatch')
        else:
            require(checksum == 0, 'unexpected_newc_checksum')
        offset = align4(end)
        if original_name == 'TRAILER!!!':
            require(size == 0 and not any(raw[offset:]), 'invalid_cpio_trailer')
            break
        name = normalized_name(original_name)
        require(name not in entries, 'duplicate_archive_entry')
        require(len(entries) < MAX_ENTRIES, 'too_many_archive_entries')
        kind = stat.S_IFMT(mode)
        character = kind == stat.S_IFCHR and name in allowed_character_nodes
        require(kind in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK) or character,
                'unsupported_archive_entry_type')
        require(nlink > 0, 'invalid_link_count')
        require(kind != stat.S_IFREG or nlink == 1, 'hardlinked_regular_file_not_supported')
        require(kind != stat.S_IFDIR or size == 0, 'directory_has_payload')
        require(name != '.' or kind == stat.S_IFDIR, 'archive_root_must_be_directory')
        if character:
            require((rmajor, rminor) == allowed_character_nodes[name] and size == 0 and
                    uid == gid == 0 and stat.S_IMODE(mode) == 0o600 and nlink == 1,
                    'character_node_metadata_mismatch')
        else:
            require(rmajor == rminor == 0 and name not in allowed_character_nodes,
                    'unexpected_device_numbers_or_character_node_type')
        entry = {'path': name, 'type': {stat.S_IFREG: 'file', stat.S_IFDIR: 'directory',
                 stat.S_IFLNK: 'symlink', stat.S_IFCHR: 'character'}[kind], 'mode': oct(stat.S_IMODE(mode)),
                 'uid': uid, 'gid': gid, 'size': size, 'mtime': mtime}
        if kind == stat.S_IFLNK:
            require(0 < size <= 4096 and b'\0' not in content, 'invalid_symlink_payload')
            try:
                entry['target'] = content.decode('utf-8')
            except UnicodeDecodeError as exc:
                raise ValidationError('invalid_symlink_utf8') from exc
        elif kind == stat.S_IFREG:
            entry['sha256'] = sha(content)
        elif character:
            entry.update(major=rmajor, minor=rminor)
        entries[name], payloads[name] = entry, content
    for name in entries:
        for parent in PurePosixPath(name).parents:
            if str(parent) == '.':
                continue
            require(str(parent) in entries and entries[str(parent)]['type'] == 'directory',
                    'missing_or_nondirectory_parent')
    require(set(allowed_character_nodes) <= set(entries), 'allowed_character_node_missing')
    return entries, payloads


def resolve_link(name, entries):
    seen = set()
    while name in entries and entries[name]['type'] == 'symlink':
        require(name not in seen, 'symlink_cycle')
        seen.add(name)
        target = entries[name]['target']
        parts = [] if target.startswith('/') else name.split('/')[:-1]
        for part in target.split('/'):
            if part in ('', '.'):
                continue
            if part == '..':
                require(parts, 'symlink_escapes_root')
                parts.pop()
            else:
                parts.append(part)
        name = '/'.join(parts)
    return name


def inspect_init(data):
    require(len(data) >= 52 and data[:7] == b'\x7fELF\x01\x01\x01', 'init_not_elf32_little_endian')
    values = struct.unpack_from('<16sHHIIIIIHHHHHH', data)
    _, kind, machine, version, entry, phoff, _, flags, ehsize, phsize, phnum, _, _, _ = values
    require(machine == 40 and kind in (2, 3) and version == 1 and ehsize == 52,
            'init_not_arm_executable')
    require(phsize == 32 and 0 < phnum < 1024 and phoff + phnum * 32 <= len(data),
            'invalid_init_program_headers')
    headers = [struct.unpack_from('<8I', data, phoff + i * phsize) for i in range(phnum)]
    for h in headers:
        require(h[1] + h[4] <= len(data), 'init_program_segment_out_of_bounds')
    loads = [h for h in headers if h[0] == 1]
    require(loads, 'init_load_segment_missing')
    require(all(h[4] <= h[5] and h[2] + h[5] <= 0x100000000 for h in loads),
            'init_load_memory_extent_invalid')
    require(any(h[6] & 1 and h[2] <= (entry & ~1) < h[2] + h[5] for h in loads),
            'init_entry_not_in_executable_load_segment')
    interpreter = any(h[0] == 3 for h in headers)
    dynamic = any(h[0] == 2 for h in headers)
    return {'class': 'ELF32', 'machine': 'ARM', 'entry': hex(entry),
            'has_interpreter': interpreter, 'has_dynamic_segment': dynamic,
            'static_init': not interpreter and not dynamic, 'sha256': sha(data)}


def inspect_ct(entries, payloads, fs_mgr_source_verified=False):
    required = ['init', 'init.rc', 'init.environ.rc', 'init.zygote32.rc', 'init.usb.rc',
                'init.usb.configfs.rc', 'ueventd.rc', 'init.bigfish.rc', 'ueventd.bigfish.rc',
                'fstab.ct1105_sb', 'default.prop', 'sepolicy', 'file_contexts.bin',
                'property_contexts', 'service_contexts', 'seapp_contexts']
    missing = [name for name in required if name not in entries or entries[name]['type'] != 'file']
    issues = [{'kind': 'required_file_missing', 'path': name} for name in missing]
    init = inspect_init(payloads['init']) if 'init' not in missing else None
    if init and not init['static_init']:
        issues.append({'kind': 'early_init_dynamic_dependencies_unreviewed'})
    if init and (entries['init']['uid'] != 0 or not int(entries['init']['mode'], 8) & 0o100):
        issues.append({'kind': 'init_owner_or_execute_mode_invalid'})
    for name in ('sbin/ueventd', 'sbin/watchdogd'):
        if name not in entries or resolve_link(name, entries) != 'init':
            issues.append({'kind': 'init_alias_missing_or_wrong', 'path': name})
    mounts = []
    for line in payloads.get('fstab.ct1105_sb', b'').decode('utf-8').splitlines():
        fields = line.split('#', 1)[0].split()
        if not fields:
            continue
        require(len(fields) == 5, 'unexpected_fstab_record')
        device, mount, filesystem, options, manager = fields
        name = mount.lstrip('/')
        kind = entries.get(name, {}).get('type', 'absent')
        mounts.append({'device': device, 'mountpoint': mount, 'type': filesystem,
                       'options': options, 'fs_mgr_options': manager, 'root_entry_type': kind})
        if kind == 'symlink' and fs_mgr_source_verified:
            mounts[-1]['symlink_handling'] = 'pinned_fs_mgr_unlinks_symlink_then_mkdir_before_mount'
        elif kind != 'directory':
            issues.append({'kind': 'mountpoint_is_not_directory', 'path': name,
                           'actual_type': kind, 'target': entries.get(name, {}).get('target')})
    return {'required_file_count': len(required), 'init': init, 'mounts': mounts,
            'issues': issues, 'structural_closure_passed': not issues}


def compare_source(entries, source, mkbootfs_source_verified=False):
    require(isinstance(source.get('entries'), list), 'source_entries_missing')
    expected = {}
    for row in source['entries']:
        name = normalized_name(row['path'])
        require(name not in expected, 'duplicate_source_manifest_entry')
        expected[name] = row
    omissions = []
    if mkbootfs_source_verified and 'root' not in entries and 'root' in expected:
        require(expected['root']['type'] == 'directory' and
                not any(name.startswith('root/') for name in expected),
                'mkbootfs_omitted_nonempty_or_nondirectory_root')
        del expected['root']
        omissions.append('root')
    require(set(entries) - {'.'} == set(expected) - {'.'}, 'source_archive_path_set_mismatch')
    for name in set(expected) - {'.'}:
        actual, original = entries[name], expected[name]
        require(actual['type'] == original['type'], 'source_archive_type_mismatch: ' + name)
        key = 'target' if actual['type'] == 'symlink' else 'sha256'
        if actual['type'] != 'directory':
            require(actual.get(key) == original.get(key), 'source_archive_content_mismatch: ' + name)
    return {'path_and_content_match': True, 'entry_count': len(expected),
            'documented_empty_directory_omissions': omissions,
            'ownership_mode_match_to_host_required': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--source-manifest', type=Path)
    parser.add_argument('--fs-mgr-source', type=Path)
    parser.add_argument('--mkbootfs-source', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    archive = regular_bytes(args.archive, MAX_COMPRESSED)
    raw = unpack_gzip(archive)
    entries, payloads = parse_newc(raw)
    fs_mgr_verified = False
    if args.fs_mgr_source:
        source = regular_bytes(args.fs_mgr_source, 2 * 1024 * 1024)
        require(sha(source) == FS_MGR_SOURCE_SHA256, 'unreviewed_fs_mgr_source')
        fs_mgr_verified = True
    mkbootfs_verified = False
    if args.mkbootfs_source:
        source = regular_bytes(args.mkbootfs_source, 2 * 1024 * 1024)
        require(sha(source) == MKBOOTFS_SOURCE_SHA256, 'unreviewed_mkbootfs_source')
        mkbootfs_verified = True
    report = {'schema': 1, 'status': 'offline_ramdisk_archive_inspected',
              'archive': {'file': args.archive.name, 'bytes': len(archive), 'sha256': sha(archive),
                          'expanded_bytes': len(raw), 'expanded_sha256': sha(raw)},
              'entries': sorted(entries.values(), key=lambda item: item['path']),
              'ct_structure': inspect_ct(entries, payloads, fs_mgr_verified), 'device_modified': False,
              'kernel_compatibility_verified': False, 'vendor_signature_validated': False,
              'boot_image_built': False, 'bootable_image_claimed': False}
    if fs_mgr_verified:
        report['fs_mgr_source_sha256'] = FS_MGR_SOURCE_SHA256
    if mkbootfs_verified:
        report['mkbootfs_source_sha256'] = MKBOOTFS_SOURCE_SHA256
    if args.source_manifest:
        manifest = regular_bytes(args.source_manifest, 16 * 1024 * 1024)
        original = json.loads(manifest)
        report['source_comparison'] = compare_source(entries, original, mkbootfs_verified)
        report['source_comparison']['manifest_sha256'] = sha(manifest)
        for key in ('system_image_sha256', 'source_staging_sha256'):
            if key in original:
                require(re.fullmatch('[0-9a-f]{64}', original[key]) is not None, 'invalid_source_hash')
                report['source_comparison'][key] = original[key]
    require(not args.output.exists() and not args.output.is_symlink(), 'output_already_exists')
    with args.output.open('x') as out:
        out.write(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'entries': len(entries),
                      'issues': report['ct_structure']['issues']}))


if __name__ == '__main__':
    main()
