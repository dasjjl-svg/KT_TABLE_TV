#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct

import inspect_boot_container as stock
import validate_ramdisk as ramdisk


PROJECT = Path(__file__).resolve().parents[3]


def assemble(header_page, kernel, compressed_ramdisk):
    stock.require(header_page[:8] == b'ANDROID!', 'android_header_magic')
    page = struct.unpack_from('<I', header_page, 36)[0]
    stock.require(page == len(header_page) and page == 16384, 'unreviewed_header_page_size')
    stock.require(struct.unpack_from('<I', header_page, 8)[0] == len(kernel), 'kernel_size_changed')
    stock.require(struct.unpack_from('<I', header_page, 24)[0] == 0 and
                  struct.unpack_from('<I', header_page, 40)[0] == 0, 'extra_component_not_supported')
    stock.require(0 < len(compressed_ramdisk) <= ramdisk.MAX_COMPRESSED, 'ramdisk_size_invalid')
    header = bytearray(header_page)
    struct.pack_into('<I', header, 16, len(compressed_ramdisk))
    digest = hashlib.sha1()
    for content in (kernel, compressed_ramdisk, b''):
        digest.update(content)
        digest.update(struct.pack('<I', len(content)))
    header[576:608] = digest.digest() + bytes(12)
    result = bytes(header)
    for content in (kernel, compressed_ramdisk):
        result += content + bytes(stock.aligned(len(content), page) - len(content))
    parsed = stock.parse_android(result, 0)
    stock.require(parsed['end_offset'] == len(result), 'body_size_mismatch')
    stock.require(parsed['kernel_sha256'] == stock.sha(kernel) and
                  parsed['ramdisk_sha256'] == stock.sha(compressed_ramdisk), 'body_payload_mismatch')
    return result, parsed


def build(data, compressed_ramdisk, allowed_character_nodes=None):
    original = stock.inspect(data)
    layout = original['android']
    header = stock.region(data, layout['header_offset'], layout['page_bytes'])
    kernel = stock.region(data, layout['kernel_offset'], layout['kernel_bytes'])
    original_ramdisk = stock.region(data, layout['ramdisk_offset'], layout['ramdisk_bytes'])
    roundtrip, _ = assemble(header, kernel, original_ramdisk)
    stock.require(roundtrip == data[layout['header_offset']:layout['end_offset']],
                  'stock_android_body_roundtrip_failed')
    entries, payloads = ramdisk.parse_newc(ramdisk.unpack_gzip(compressed_ramdisk), allowed_character_nodes)
    stock.require('init' in entries and entries['init']['type'] == 'file', 'init_missing')
    init = ramdisk.inspect_init(payloads['init'])
    stock.require(init['static_init'], 'dynamic_init_not_reviewed')
    body, parsed = assemble(header, kernel, compressed_ramdisk)
    stock.require(not body.startswith(stock.MAGIC), 'vendor_wrapper_unexpected')
    return body, {'schema': 1, 'status': 'unsigned_android_body_for_offline_analysis_only',
                  'stock_sha256': stock.STOCK_SHA256,
                  'stock_android_body_roundtrip_verified': True,
                  'stock_kernel_fip_preserved_byte_exact': True,
                  'stock_kernel_sha256': layout['kernel_sha256'], 'android': parsed,
                  'ramdisk_entry_count': len(entries), 'init': init,
                  'vendor_prefix_included': False, 'vendor_signature_included': False,
                  'authentication_accepted': False, 'flashable_image': False,
                  'boot_tested': False, 'device_modified': False,
                  'kernel_userspace_compatibility_verified': False,
                  'required_before_device_use': ['accepted vendor boot-container authentication',
                     'independent recovery route', 'kernel and ramdisk compatibility',
                     'userdata migration plan', 'hardware startup verification']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stock', type=Path, default=stock.STOCK)
    parser.add_argument('--ramdisk', type=Path, required=True)
    parser.add_argument('--ramdisk-validation', type=Path, required=True)
    parser.add_argument('--system-manifest', type=Path, required=True)
    parser.add_argument('--output-directory', type=Path, required=True)
    args = parser.parse_args()
    output = args.output_directory.absolute()
    allowed = (PROJECT / 'artifacts/lineage-private').resolve()
    stock.require(output.parent.resolve() == allowed and not output.exists() and not output.is_symlink(),
                  'output_must_be_new_private_artifact_directory')
    compressed = ramdisk.regular_bytes(args.ramdisk, ramdisk.MAX_COMPRESSED)
    check_bytes = ramdisk.regular_bytes(args.ramdisk_validation, 16 * 1024 * 1024)
    check = json.loads(check_bytes)
    stock.require(check['archive']['sha256'] == stock.sha(compressed) and
                  check['ct_structure']['structural_closure_passed'] is True and
                  check['source_comparison']['path_and_content_match'] is True,
                  'ramdisk_validation_not_complete_or_mismatched')
    system_bytes = ramdisk.regular_bytes(args.system_manifest, 2 * 1024 * 1024)
    system = json.loads(system_bytes)
    stock.require(system.get('device') == 'CT1105-SB' and system.get('branch') == 'cm-14.1'
                  and system.get('status') == 'private_offline_systemimage_validated_not_boot_tested',
                  'unexpected_system_manifest')
    stock.require(check['source_comparison'].get('system_image_sha256') == system['image']['sha256'] and
                  check['source_comparison'].get('source_staging_sha256') == system['source_staging_sha256'],
                  'system_and_ramdisk_build_provenance_mismatch')
    body, report = build(stock.read_stock(args.stock), compressed)
    report.update(body={'file': 'boot.unsigned-body.bin', 'bytes': len(body), 'sha256': stock.sha(body)},
                  ramdisk={'file': 'ramdisk.cpio.gz', 'bytes': len(compressed), 'sha256': stock.sha(compressed)},
                  ramdisk_validation_sha256=stock.sha(check_bytes),
                  system_manifest_sha256=stock.sha(system_bytes),
                  companion_system_image=system['image'],
                  builder_sha256=stock.sha(Path(__file__).read_bytes()))
    output.mkdir(mode=0o700)
    for name, content in [('boot.unsigned-body.bin', body), ('ramdisk.cpio.gz', compressed),
                          ('ramdisk-validation.json', check_bytes),
                          ('manifest.json', (json.dumps(report, indent=2) + '\n').encode())]:
        with (output / name).open('xb') as out:
            os.chmod(output / name, 0o600)
            out.write(content)
    print(json.dumps({'status': report['status'], 'body_bytes': len(body), 'sha256': stock.sha(body),
                      'output': str(output)}))


if __name__ == '__main__':
    main()
