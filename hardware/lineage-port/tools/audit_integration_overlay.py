#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess


class AuditError(ValueError):
    pass


def require(value, reason):
    if not value:
        raise AuditError(reason)


def checksum(path):
    descriptor = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, 'not_single_regular_file')
        result = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
        after = os.fstat(stream.fileno())
        require((before.st_ino, before.st_size, before.st_mtime_ns) ==
                (after.st_ino, after.st_size, after.st_mtime_ns), 'file_changed_during_audit')
    return result.hexdigest()


def relative(value):
    path = Path(value)
    require(bool(value) and str(path) not in ('.', '') and not path.is_absolute() and
            '..' not in path.parts and str(path) == value, 'invalid_receipt_path')
    return path


def inspect_xattrs(path):
    require(callable(getattr(os, 'listxattr', None)), 'linux_extended_attribute_api_required')
    names = os.listxattr(path, follow_symlinks=False)
    for name in names:
        if name.startswith(('trusted.overlay.', 'user.overlay.')):
            suffix = name.split('.', 2)[-1]
            require(suffix not in {'opaque', 'redirect', 'metacopy', 'whiteout'},
                    'overlay_semantic_change: ' + name + ': ' + str(path))
    return names


def audit_upper(upper, expected):
    upper = Path(upper)
    require(upper.is_dir() and not upper.is_symlink(), 'upper_not_regular_directory')
    for value in expected:
        relative(value)
    observed = {}
    directories = 0
    inspect_xattrs(upper)
    for current, children, files in os.walk(upper, followlinks=False):
        for name in sorted(children + files):
            path = Path(current) / name
            path_relative = str(path.relative_to(upper))
            require(not name.startswith('.wh.'), 'whiteout_name_rejected')
            info = path.lstat()
            require(not stat.S_ISLNK(info.st_mode), 'upper_symlink_rejected')
            inspect_xattrs(path)
            if stat.S_ISDIR(info.st_mode):
                directories += 1
                continue
            require(stat.S_ISREG(info.st_mode), 'whiteout_or_special_file_rejected')
            require(path_relative in expected, 'unlisted_upper_file: ' + path_relative)
            actual = checksum(path)
            require(actual == expected[path_relative], 'upper_file_hash_mismatch: ' + path_relative)
            observed[path_relative] = actual
    require(set(observed) == set(expected), 'upper_files_missing_from_receipt')
    return observed, directories


def audit(lower, merged, upper, receipt, receipt_sha256):
    require(os.geteuid() == 0, 'root_required_to_inspect_trusted_overlay_xattrs')
    require(checksum(receipt) == receipt_sha256, 'staging_receipt_hash_mismatch')
    data = json.loads(receipt.read_text())
    require(data['status'] == 'offline_ct_product_sources_staged' and
            data['lower_source'] == str(lower) and data['derived_source'] == str(merged),
            'staging_source_paths_mismatch')
    filesystem = subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '-T', str(merged)], text=True).strip()
    require(filesystem == 'overlay', 'merged_not_overlay')
    options = subprocess.check_output(['findmnt', '-n', '-o', 'OPTIONS', '-T', str(merged)], text=True).strip().split(',')
    require('lowerdir=' + str(lower) in options and 'upperdir=' + str(upper) in options,
            'overlay_mount_sources_mismatch')
    expected = data['derived_files']
    require(isinstance(expected, dict) and 1 <= len(expected) <= 500, 'unexpected_receipt_file_count')
    observed, directories = audit_upper(upper, expected)
    for name, digest in expected.items():
        require(checksum(merged / relative(name)) == digest, 'merged_file_hash_mismatch: ' + name)
    for name, digest in data['original_modified_file_hashes'].items():
        require(checksum(lower / relative(name)) == digest, 'original_patch_input_changed: ' + name)
    require(checksum(receipt) == receipt_sha256, 'receipt_changed_during_audit')
    final, _ = audit_upper(upper, expected)
    require(final == observed, 'overlay_changed_during_audit')
    return {'schema': 1, 'status': 'overlay_upper_exactly_matches_staging_receipt',
            'staging_sha256': receipt_sha256, 'verified_upper_file_count': len(observed),
            'upper_directory_count': directories, 'merged_file_hashes_match': True,
            'original_patch_inputs_unchanged': True, 'trusted_overlay_xattrs_inspected': True,
            'whiteouts_or_redirects_present': False, 'unlisted_upper_files_present': False,
            'original_full_tree_rehashed': False, 'writes_performed': False,
            'device_modified': False, 'bootable_rom_claimed': False}


def main():
    parser = argparse.ArgumentParser()
    for name in ('lower', 'merged', 'upper', 'receipt'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--receipt-sha256', required=True)
    args = parser.parse_args()
    try:
        result = audit(args.lower, args.merged, args.upper, args.receipt, args.receipt_sha256)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(json.dumps({'status': 'blocked', 'error': str(error)}))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
