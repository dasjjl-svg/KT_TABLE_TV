#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile
import zipfile


MODIFIED = {
    'build/core/Makefile': '8492a97434edaa044e51797d8d3a29ac5bc9e04f25939b477546b2d3685c0bc3',
    'system/core/libion/Android.mk': '5ef5561862bdecdd4600aba13b0dbddf2e6b57133e3659188e019d4c06e5a9f2',
    'frameworks/av/services/audioflinger/Android.mk': 'a3454f4a1b05abcb8ce234a99df304a0cbbf593e490a2caa27c8a0f66083005f',
    'frameworks/av/services/audioflinger/Threads.cpp': '505cf00d60e2bf3adc650ec5f0368d45b7521cb69b667b5185ccd70175feb7f6',
    'frameworks/native/services/surfaceflinger/Android.mk': '65d9403264c8978eb2d3991eeb1a97e00cbf0df77d3c54e123f6a02ecce576d2',
    'frameworks/native/services/surfaceflinger/DisplayHardware/HWComposer_hwc1.cpp': '5facec8c2c5f9ba03718267eb009708a429aae8075c0e3c750194e5c00e247fb',
    'external/vim/Android.mk': '5b83ef7d58cbae06ff4d6a3cd6386557edb9e2442db9ef7f6607f882b409c90e',
    'system/extras/ext4_utils/allocate.c': 'c6634ba94f152d65f739cfe11fc8a06e84f33877caf25ffc616597ca27d93a28',
}
EXACT_PATCHED = {
    'frameworks/native/services/surfaceflinger/Android.mk': '7686dea229a6ee40ef44b9623e365b8bec37e30a9761a6c4affc1e4093363141',
    'frameworks/native/services/surfaceflinger/DisplayHardware/HWComposer_hwc1.cpp': 'ac53ebaa91a24074a0c240087513718cb23d87e53d3476a4561e62a7ac3923af',
    'external/vim/Android.mk': 'd2b0c70dc5137772daa7db5d11493a68f05d73980c0c4d36d56838b1e2ae0f87',
    'system/extras/ext4_utils/allocate.c': '9fd91776779e70649590415ab86ccb2a853a7de28ee6fc82744879a32297d193',
}
PATCHES = {
    'patches/cm-14.1-raw-ext4-system-size/0001-ct1105-offline-raw-ext4-size-check.patch':
        '512afe8a4e6bd5be60ca1f48b09af8b18fc517a7bfcb1c81da208b8583ceb09c',
    'patches/cm-14.1-stock-libion/0001-ct1105-sb-select-stock-libion.patch':
        '89a402fa5e6fc477753d2e2811a2f9be82208875f102a1d3cb7e6a36d511ba1c',
    'patches/cm-14.1-legacy-audio-input/0001-ct1105-sb-legacy-input-no-capture-position.patch':
        'ff3dbe15c20ebfbfd0a79f5fa5d1e3c0af1f9a310c04867dd563a7f1befd1fb4',
    'patches/cm-14.1-framebuffer-only/0001-ct1105-sb-framebuffer-only.patch':
        '7e21972fa29337b5f8dfc856312aff71f82323b410c1c801d0e43eb005a927db',
    'patches/cm-14.1-vim-runtime-output/0001-ct1105-offline-vim-runtime-output.patch':
        '5d5a697507d590681a7436277f89a4e954cc8656206f9804baaed3e3bac4ff90',
    'patches/cm-14.1-ext4-inode-padding/0001-ext4-initialize-inode-bitmap-padding.patch':
        '82662cef4cca57c0aef420281b2e05631e0c77867378a867699e38011e583d7a',
}


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_relative(value):
    path = Path(value)
    require(bool(value) and str(path) != '.' and not path.is_absolute() and
            '..' not in path.parts and str(path) == value,
            'invalid_relative_path')
    return path


def reject_symlink_ancestors(path):
    path = Path(os.path.abspath(path))
    for component in [*reversed(path.parents), path]:
        require(not component.is_symlink(), 'symlink_ancestor_rejected: ' + str(component))
    return path


def validate_output_path(output, inputs):
    output = reject_symlink_ancestors(output)
    for root in inputs:
        root = reject_symlink_ancestors(root)
        require(output != root and root not in output.parents, 'receipt_inside_input_tree')
    require(not output.exists(), 'fresh_receipt_required')


def audit_vendor_stage(vendor, stage_sha):
    vendor = reject_symlink_ancestors(vendor)
    manifest = reject_symlink_ancestors(vendor / 'stage-manifest.json')
    require(digest(manifest) == stage_sha, 'vendor_stage_hash_mismatch')
    stage = json.loads(manifest.read_text())
    require(stage.get('device') == 'CT1105-SB' and len(stage['files']) == 28 and
            stage.get('experimental_stock_libion') is True and stage.get('build_enabled') is False,
            'unexpected_vendor_stage')
    expected = {}
    for row in stage['files']:
        relative = safe_relative(row['staged'])
        require(str(relative) == 'vendor/kaon/ct1105_sb/proprietary/' + row['target'],
                'unexpected_vendor_payload_path')
        require(str(relative) not in expected, 'duplicate_vendor_payload')
        path = reject_symlink_ancestors(vendor / relative)
        require(path.is_file() and path.stat().st_size == row['bytes'] and
                digest(path) == row['sha256'], 'vendor_payload_changed')
        expected[str(relative)] = row['sha256']
    makefile = 'vendor/kaon/ct1105_sb/vendor-copy.candidate.mk'
    path = reject_symlink_ancestors(vendor / makefile)
    require(path.is_file() and digest(path) == stage['candidate_makefile_sha256'],
            'vendor_makefile_changed')
    expected[makefile] = stage['candidate_makefile_sha256']
    bundle = reject_symlink_ancestors(vendor / 'vendor/kaon/ct1105_sb')
    actual = set()
    for path in bundle.rglob('*'):
        reject_symlink_ancestors(path)
        require(path.is_dir() or path.is_file(), 'unexpected_vendor_file_type')
        if path.is_file():
            actual.add(str(path.relative_to(vendor)))
    require(actual == set(expected), 'unlisted_vendor_bundle_file')
    return expected


def audit_existing_vendor(lower, merged, vendor, stage_sha):
    lower = reject_symlink_ancestors(lower)
    merged = reject_symlink_ancestors(merged)
    require(lower != merged, 'distinct_source_roots_required')
    expected = audit_vendor_stage(vendor, stage_sha)
    for relative, checksum in expected.items():
        target = reject_symlink_ancestors(merged / relative)
        require(target.is_file() and digest(target) == checksum, 'derived_vendor_copy_changed')
    actual = set()
    for path in (merged / 'vendor/kaon/ct1105_sb').rglob('*'):
        reject_symlink_ancestors(path)
        require(path.is_dir() or path.is_file(), 'unexpected_derived_vendor_file_type')
        if path.is_file():
            actual.add(str(path.relative_to(merged)))
    require(actual == set(expected), 'unlisted_derived_vendor_file')
    for relative, checksum in MODIFIED.items():
        require(digest(reject_symlink_ancestors(lower / relative)) == checksum,
                'original_source_changed')
    return {'status': 'derived_vendor_and_lower_patch_inputs_verified',
            'vendor_files': len(expected), 'original_patch_inputs_unchanged': True,
            'original_patch_input_count': len(MODIFIED),
            'vendor_stage_sha256': stage_sha, 'all_other_staged_sources_verified': False,
            'device_modified': False, 'bootable_rom_claimed': False}


def audit_patch_inputs(lower, merged, port):
    for name, checksum in MODIFIED.items():
        require(digest(reject_symlink_ancestors(lower / name)) == checksum and
                digest(reject_symlink_ancestors(merged / name)) == checksum,
                'upstream_patch_input_changed: ' + name)
    for name, checksum in PATCHES.items():
        require(digest(reject_symlink_ancestors(port / name)) == checksum,
                'patch_hash_mismatch')


def audit_patch_outputs(lower, merged):
    copied = {}
    for name, checksum in MODIFIED.items():
        require(digest(reject_symlink_ancestors(lower / name)) == checksum,
                'original_source_changed')
        actual = digest(reject_symlink_ancestors(merged / name))
        require(actual != checksum, 'patch_not_applied')
        if name in EXACT_PATCHED:
            require(actual == EXACT_PATCHED[name], 'patched_source_hash_mismatch: ' + name)
        copied[name] = actual
    return copied


def copy_tree(source, destination, copied, base):
    source = reject_symlink_ancestors(source)
    destination = reject_symlink_ancestors(destination)
    require(source.is_dir(), 'source_directory_missing')
    require(not destination.exists(), 'destination_already_exists: ' + str(destination))
    for path in sorted(source.rglob('*')):
        require(not path.is_symlink(), 'source_symlink_rejected')
        if not path.is_file() or '__pycache__' in path.parts:
            continue
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        target.chmod(0o644)
        require(digest(target) == digest(path), 'copy_changed')
        copied[str(target.relative_to(base))] = digest(target)


def bootanimation(source, output):
    rows = []
    dimensions = set()
    with tarfile.open(source / 'bootanimation.tar') as archive:
        for item in archive.getmembers():
            if item.isdir():
                continue
            name = str(safe_relative(item.name))
            require(item.isfile() and name.endswith('.png') and item.size < 1024*1024,
                    'unexpected_bootanimation_member')
            raw = archive.extractfile(item).read()
            require(raw[:8] == b'\x89PNG\r\n\x1a\n', 'invalid_png')
            dimensions.add(struct.unpack('>II', raw[16:24]))
            rows.append((name, raw))
    require(len(rows) == 480 and dimensions == {(1620, 540)}, 'unexpected_official_animation')
    desc = '1620 540 60\n' + (source / 'desc.txt').read_text()
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_STORED) as target:
        for name, raw in sorted(rows) + [('desc.txt', desc.encode())]:
            info = zipfile.ZipInfo(name, (2009, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            target.writestr(info, raw)
    return {'source_sha256': digest(source / 'bootanimation.tar'), 'canvas': [1620, 540],
            'original_png_bytes_preserved': True, 'native_panel_resolution_claimed': False,
            'output_sha256': digest(output)}


def prepare(lower, merged, port, vendor, receipt_path, receipt_sha, stage_sha, output):
    lower, merged, port, vendor, receipt_path, output = [reject_symlink_ancestors(path)
        for path in (lower, merged, port, vendor, receipt_path, output)]
    require(lower != merged and lower.is_dir() and merged.is_dir(), 'distinct_source_roots_required')
    validate_output_path(output, [lower, merged, port, vendor])
    require(subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '-T', str(merged)],
                                    text=True).strip() == 'overlay', 'derived_overlay_required')
    options = subprocess.check_output(['findmnt', '-n', '-o', 'OPTIONS', '-T', str(merged)],
                                      text=True).strip().split(',')
    require('lowerdir=' + str(lower) in options, 'overlay_lower_mismatch')
    require(digest(receipt_path) == receipt_sha, 'source_receipt_hash_mismatch')
    receipt = json.loads(receipt_path.read_text())
    require(receipt.get('phase') == 'verified' and receipt.get('full_source_verified') is True and
            receipt.get('selected_project_count') == receipt.get('verified_project_count') == 562 and
            receipt.get('original_index_and_config_unchanged') is True, 'unverified_lower_source')
    identity = lower.stat()
    require(receipt.get('source_root_identity') == {'st_dev': identity.st_dev, 'st_ino': identity.st_ino},
            'lower_source_identity_mismatch')
    audit_vendor_stage(vendor, stage_sha)
    audit_patch_inputs(lower, merged, port)
    copied = {}
    copy_tree(port / 'device/kaon/ct1105_sb', merged / 'device/kaon/ct1105_sb', copied, merged)
    copy_tree(vendor / 'vendor/kaon/ct1105_sb', merged / 'vendor/kaon/ct1105_sb', copied, merged)
    shim = merged / 'device/kaon/ct1105_sb/icu53compat'
    copy_tree(port / 'compatibility/shims/icu53-to56', shim, copied, merged)
    source_mapping = shim / 'linker-opt-in.mk.disabled'
    shutil.copyfile(source_mapping, shim / 'linker-opt-in.mk')
    copied[str((shim / 'linker-opt-in.mk').relative_to(merged))] = digest(shim / 'linker-opt-in.mk')
    animation = merged / 'device/kaon/ct1105_sb/bootanimation.zip'
    animation_metadata = bootanimation(lower / 'vendor/cm/bootanimation', animation)
    copied[str(animation.relative_to(merged))] = digest(animation)
    environment = dict(os.environ, GIT_OPTIONAL_LOCKS='0', GIT_CONFIG_GLOBAL='/dev/null',
                       GIT_CONFIG_NOSYSTEM='1')
    for name in PATCHES:
        for flags in (['--check'], []):
            subprocess.run(['git', 'apply', *flags, str(port / name)], cwd=merged, env=environment,
                           check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    copied.update(audit_patch_outputs(lower, merged))
    audit_existing_vendor(lower, merged, vendor, stage_sha)
    result = {'schema': 1, 'status': 'offline_ct_product_sources_staged',
              'lower_source': str(lower), 'derived_source': str(merged),
              'source_receipt_sha256': receipt_sha, 'vendor_stage_sha256': stage_sha,
              'original_modified_file_hashes': MODIFIED, 'patches': PATCHES,
              'modified_file_count': len(MODIFIED), 'patch_count': len(PATCHES),
              'exact_derived_patch_file_hashes': EXACT_PATCHED,
              'derived_files': copied, 'bootanimation': animation_metadata,
              'original_source_modified': False, 'device_modified': False,
              'bootable_rom_claimed': False, 'physical_restore_verified': False}
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'files': len(copied), 'receipt': str(output), 'sha256': digest(output)}))


def main():
    parser = argparse.ArgumentParser()
    for name in ('lower-root', 'source-root', 'port-root', 'vendor-stage', 'source-receipt', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--receipt-sha256', required=True)
    parser.add_argument('--stage-sha256', required=True)
    parser.add_argument('--audit-existing-vendor', action='store_true')
    args = parser.parse_args()
    if args.audit_existing_vendor:
        print(json.dumps(audit_existing_vendor(args.lower_root, args.source_root,
                                               args.vendor_stage, args.stage_sha256), sort_keys=True))
        return
    prepare(args.lower_root, args.source_root, args.port_root, args.vendor_stage,
            args.source_receipt, args.receipt_sha256, args.stage_sha256, args.output)


if __name__ == '__main__':
    main()
