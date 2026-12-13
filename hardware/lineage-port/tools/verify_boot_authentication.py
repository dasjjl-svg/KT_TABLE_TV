#!/usr/bin/env python3
"""Verify private saved CT1105-SB signatures offline; never sign or write images."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import zlib


PROJECT = Path(__file__).resolve().parents[3]
IMAGE_ROOT = PROJECT / 'runtime/system-backup/captures/63f058d0ba694a329f06ebe378a6f9cd/images'
SPI = PROJECT / 'runtime/system-backup/captures/de45d2bebb1a42b9834b20e02292628c/files/spi_nor_main.bin'
PINS = {
    'spi': ('48516545245c62bbc92a57d7a78e9c77a562e40acbf4df78449e632a7888d559', 4194304),
    'mmcblk0p17': ('060fec25b7d38f098cde4fb804f9d7de5830054e24f5944f68290c64d5611978', 41943040),
    'mmcblk0p18': ('11c0cf2e580905697f1d089d07385bd6b15a3b5db8ba7b01f019d35bb52e182c', 41943040),
}
MAGIC = b'Hisilicon_ADVCA_ImgHead_MagicNum'.ljust(32, b'\0')
MODULUS_SHA256 = '6dc944b70308d609091aaa4c64aade0c1af7ae81f2343c292c7a03e3b8420535'
DER_SHA256 = bytes.fromhex('3031300d060960864801650304020105000420')
SYSTEM_LIST_MAX_BYTES = 16 * 1024 * 1024
SYSTEM_LIST_TRAILER_BYTES = 8192
SYSTEM_LIST_LENGTH_FROM_END = 0x1fcc
SYSTEM_LIST_SIGNATURE_FROM_END = 0x1f8c


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_regular(path, minimum, maximum, prefix):
    path = Path(path)
    expected = path.lstat()
    require(stat.S_ISREG(expected.st_mode) and minimum <= expected.st_size <= maximum,
            prefix + '_size_or_type')
    identity = lambda value: (value.st_dev, value.st_ino, value.st_mode, value.st_size,
                              value.st_mtime_ns, value.st_ctime_ns)
    descriptor = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(descriptor)
        require(identity(expected) == identity(before), prefix + '_changed_before_open')
        pieces, remaining = [], before.st_size
        while remaining:
            chunk = os.read(descriptor, min(1024 * 1024, remaining))
            require(chunk, prefix + '_truncated')
            pieces.append(chunk)
            remaining -= len(chunk)
        require(not os.read(descriptor, 1), prefix + '_grew')
        after = os.fstat(descriptor)
        require(identity(before) == identity(after) == identity(path.lstat()), prefix + '_changed')
        return b''.join(pieces)
    finally:
        os.close(descriptor)


def read_pinned(path, name):
    expected, size = PINS[name]
    data = read_regular(path, size, size, 'unreviewed_input')
    require(sha(data) == expected, 'input_hash_mismatch')
    return data


def read_system_list(path):
    return read_regular(path, SYSTEM_LIST_TRAILER_BYTES, SYSTEM_LIST_MAX_BYTES, 'system_list_input')


def crc_mpeg2(data):
    value = 0xffffffff
    for byte in data:
        value ^= byte << 24
        for _ in range(8):
            value = ((value << 1) ^ (0x04c11db7 if value & 0x80000000 else 0)) & 0xffffffff
    return value


def public_key(spi):
    require(len(spi) >= 512, 'public_record_truncated')
    modulus = spi[:256]
    exponent = int.from_bytes(spi[508:512], 'big')
    require(sha(modulus) == MODULUS_SHA256, 'unrecognized_public_modulus')
    require(exponent == 3 and int.from_bytes(modulus, 'big').bit_length() == 2048,
            'unrecognized_public_key_parameters')
    return int.from_bytes(modulus, 'big'), exponent


def emsa_sha256(data, width=256):
    digest_info = DER_SHA256 + hashlib.sha256(data).digest()
    padding = width - len(digest_info) - 3
    require(padding >= 8, 'rsa_encoding_too_short')
    return b'\x00\x01' + b'\xff' * padding + b'\x00' + digest_info


def rsa_sha256_valid(data, signature, modulus, exponent):
    require(modulus.bit_length() == 2048 and exponent in (3, 65537), 'unreviewed_rsa_parameters')
    if len(signature) != 256:
        return False
    integer = int.from_bytes(signature, 'big')
    if integer >= modulus:
        return False
    recovered = pow(integer, exponent, modulus).to_bytes(256, 'big')
    return recovered == emsa_sha256(data)


def parse_header(image):
    require(len(image) >= 8192 and image[:32] == MAGIC, 'plain_advca_header_missing')
    total, code, signed, signature, signature_bytes = struct.unpack_from('<5I', image, 40)
    require(8192 <= total <= len(image) and code == 8192, 'advca_total_or_code_offset')
    require(code < signed <= signature and signature_bytes == 256 and
            signature <= total and signature_bytes <= total - signature, 'advca_signed_or_signature_range')
    require(crc_mpeg2(image[:232]) == struct.unpack_from('<I', image, 232)[0], 'advca_header_crc')
    return {'header_bytes': 236, 'header_area_bytes': code, 'declared_total_bytes': total,
            'signed_start': 0, 'signed_end_exclusive': signed, 'signature_offset': signature,
            'signature_bytes': signature_bytes, 'header_crc_mpeg2_matches': True,
            'plaintext_magic_selects_no_container_decryption': True}


def verify_image(image, key):
    fields = parse_header(image)
    end, offset = fields['signed_end_exclusive'], fields['signature_offset']
    valid = rsa_sha256_valid(image[:end], image[offset:offset + 256], *key)
    require(valid, 'rsa_pkcs1_v1_5_sha256_signature_mismatch')
    fields.update(signed_data_sha256=sha(image[:end]), signature_valid_with_saved_public_key=True,
                  signature_scheme='RSASSA-PKCS1-v1_5 with SHA-256; exact 256-byte EMSA comparison')
    return fields


def verify_environment(spi, offset, key):
    require(offset in (0x100000, 0x200000), 'unreviewed_environment_offset')
    record, header = spi[offset:offset + 65536], spi[offset + 65536:offset + 65536 + 900]
    require(len(record) == 65536 and len(header) == 900, 'environment_truncated')
    require(zlib.crc32(record[4:]) & 0xffffffff == struct.unpack_from('<I', record)[0], 'environment_data_crc')
    require(header[:32] == MAGIC and struct.unpack_from('<I', header, 52)[0] == 65536 and
            struct.unpack_from('<I', header, 76)[0] == 1, 'environment_signed_header')
    require(crc_mpeg2(header[:896]) == struct.unpack_from('<I', header, 896)[0], 'environment_header_crc')
    require(hashlib.sha256(record).digest() == header[80:112], 'environment_hash_mismatch')
    require(rsa_sha256_valid(record, header[116:372], *key), 'environment_rsa_mismatch')
    return {'spi_offset': offset, 'signed_bytes': 65536, 'signature_offset': offset + 65536 + 116,
            'data_crc_matches': True, 'header_crc_mpeg2_matches': True, 'stored_sha256_matches': True,
            'signature_valid_with_saved_public_key': True, 'signed_data_sha256': sha(record)}


def verify_fastboot(spi, key):
    require(len(spi) == PINS['spi'][1], 'fastboot_backup_size')
    aux_address, aux_bytes = struct.unpack_from('<II', spi, 0x214)
    unchecked, checked_bytes, total = struct.unpack_from('<III', spi, 0x400)
    require((aux_address, aux_bytes, unchecked, checked_bytes, total) ==
            (0x3000, 0x3400, 0x100, 0x42e00, 0x43000), 'unreviewed_fastboot_geometry')
    start = aux_address + aux_bytes + unchecked
    end = start + checked_bytes
    require(end + 256 == aux_address + aux_bytes + total, 'fastboot_checked_range')
    records = []
    for label, first, last, signature in [('parameter_area', 0x400, 0x2ec0, 0x2ec0),
                                         ('checked_boot_area', start, end, end)]:
        require(rsa_sha256_valid(spi[first:last], spi[signature:signature + 256], *key),
                'fastboot_rsa_mismatch: ' + label)
        records.append({'label': label, 'signed_start': first, 'signed_end_exclusive': last,
                        'signature_offset': signature, 'signature_bytes': 256,
                        'signed_data_sha256': sha(spi[first:last]),
                        'signature_valid_with_saved_public_key': True,
                        'bootrom_acceptance_observed': False})
    return records


def parse_system_list(data):
    require(SYSTEM_LIST_TRAILER_BYTES <= len(data) <= SYSTEM_LIST_MAX_BYTES,
            'system_list_size_outside_read_limit')
    length_offset = len(data) - SYSTEM_LIST_LENGTH_FROM_END
    signature_offset = len(data) - SYSTEM_LIST_SIGNATURE_FROM_END
    payload_length = struct.unpack_from('<I', data, length_offset)[0]
    require(4 < payload_length <= length_offset and
            length_offset + 4 <= signature_offset and signature_offset + 256 <= len(data),
            'system_list_payload_or_signature_range')
    return {'file_bytes': len(data), 'signed_start': 0,
            'signed_end_exclusive': payload_length,
            'length_field_offset': length_offset,
            'signature_offset': signature_offset, 'signature_bytes': 256,
            'authenticated_expected_file_count': struct.unpack_from('<I', data, payload_length - 4)[0]}


def verify_system_list(data, key):
    fields = parse_system_list(data)
    end, offset = fields['signed_end_exclusive'], fields['signature_offset']
    payload, signature = data[:end], data[offset:offset + 256]
    require(rsa_sha256_valid(payload, signature, *key), 'system_list_rsa_mismatch')
    controls = []
    for label, changed_offset in [('first_payload_byte', 0),
                                  ('authenticated_file_count', end - 4),
                                  ('signature_byte', offset)]:
        changed = bytearray(data)
        changed[changed_offset] ^= 1
        require(not rsa_sha256_valid(changed[:end], changed[offset:offset + 256], *key),
                'system_list_negative_control_unexpectedly_valid')
        controls.append({'label': label, 'offset': changed_offset,
                         'signature_rejected': True, 'modified_file_saved': False})
    fields.update(file_sha256=sha(data), signed_data_sha256=sha(payload),
                  signature_valid_with_saved_public_key=True,
                  signature_scheme='RSASSA-PKCS1-v1_5 with SHA-256; exact 256-byte EMSA comparison',
                  negative_controls=controls,
                  key_or_list_records_exported=False,
                  file_count_compared_to_system_image=False,
                  individual_file_sha1_verified=False,
                  modified_system_acceptance_verified=False,
                  live_verifier_execution_observed=False,
                  scope='Signature and authenticated expected count only; filesystem acceptance is not established.',
                  read_limit_bytes=SYSTEM_LIST_MAX_BYTES,
                  read_limit_is_operational_not_vendor_format_maximum=True,
                  trailing_metadata_or_padding_authentication_claimed=False)
    return fields


def negative_controls(image, key):
    fields = parse_header(image)
    code = fields['header_area_bytes']
    require(image[code:code + 8] == b'ANDROID!', 'android_body_missing')
    kernel_size, _, ramdisk_size = struct.unpack_from('<III', image, code + 8)
    page = struct.unpack_from('<I', image, code + 36)[0]
    require(page == 16384 and ramdisk_size > 0, 'unreviewed_android_layout')
    ramdisk = code + page + ((kernel_size + page - 1) // page) * page
    padding = ramdisk + ramdisk_size
    end, signature = fields['signed_end_exclusive'], fields['signature_offset']
    require(ramdisk < padding < end, 'negative_control_offsets')
    controls = []
    for label, offset in [('vendor_header_byte', 64), ('ramdisk_byte', ramdisk),
                          ('signed_padding_byte', padding)]:
        changed = bytearray(image[:end])
        changed[offset] ^= 1
        valid = rsa_sha256_valid(changed, image[signature:signature + 256], *key)
        require(not valid, 'negative_control_unexpectedly_valid')
        controls.append({'label': label, 'offset': offset, 'one_byte_changed': True,
                         'original_signature_unchanged': True, 'signature_rejected': True,
                         'modified_image_saved': False})
    return controls


def inspect(spi, recovery, kernel, system_list=None):
    key = public_key(spi)
    for label, data in [('spi', spi), ('mmcblk0p17', recovery), ('mmcblk0p18', kernel)]:
        expected, size = PINS[label]
        require(len(data) == size and sha(data) == expected, 'unrecognized_saved_backup: ' + label)
    report = {'schema': 1, 'status': 'saved_stock_signatures_cryptographically_verified_offline',
            'inputs_sha256': {name: PINS[name][0] for name in PINS},
            'public_key': {'source': 'verified SPI backup, fastboot partition first 512 bytes',
                           'modulus_offset': 0, 'modulus_bytes': 256, 'modulus_bits': 2048,
                           'modulus_sha256': MODULUS_SHA256, 'exponent_offset': 508,
                           'exponent_bytes': 4, 'exponent_byte_order': 'big-endian', 'exponent': key[1],
                           'record_sha256': sha(spi[:512]), 'key_bytes_exported': False},
            'images': {'recovery_p17': verify_image(recovery, key), 'kernel_p18': verify_image(kernel, key)},
            'environments': [verify_environment(spi, offset, key) for offset in (0x100000, 0x200000)],
            'fastboot': verify_fastboot(spi, key),
            'negative_controls': negative_controls(kernel, key),
            'conclusion': 'The p18 signature covers the vendor header and complete Android body, including the ramdisk. Preserving the stock kernel does not preserve validity after changing the ramdisk. The prepared unsigned body has no accepted vendor signature.',
            'limitations': {'otp_or_bootrom_public_key_trust_binding_verified': False,
                            'current_live_verifier_trace_observed': False, 'private_key_available': False,
                            'custom_image_vendor_authentication_accepted': False,
                            'recovery_restore_tested': False, 'device_accessed': False,
                            'image_written': False, 'signature_generated': False}}
    if system_list is not None:
        report['system_list'] = verify_system_list(system_list, key)
        report['inputs_sha256']['system_list'] = sha(system_list)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--system-list', type=Path,
                        help='Optional private saved system_list; verify its signature, not filesystem contents.')
    args = parser.parse_args()
    allowed = (PROJECT / 'runtime/bootloader-analysis/boot-auth').resolve()
    output = args.output.absolute()
    require(output.parent.resolve() == allowed and not output.exists() and not output.is_symlink(),
            'output_must_be_new_private_analysis_json')
    paths = {'spi': SPI, 'mmcblk0p17': IMAGE_ROOT / 'mmcblk0p17.img',
             'mmcblk0p18': IMAGE_ROOT / 'mmcblk0p18.img'}
    data = {name: read_pinned(path, name) for name, path in paths.items()}
    system_list = read_system_list(args.system_list) if args.system_list is not None else None
    report = inspect(data['spi'], data['mmcblk0p17'], data['mmcblk0p18'], system_list)
    for name, path in paths.items():
        require(sha(read_pinned(path, name)) == sha(data[name]), 'backup_changed_during_analysis')
    if system_list is not None:
        require(read_system_list(args.system_list) == system_list, 'system_list_changed_during_analysis')
        report['system_list']['input_path'] = str(args.system_list.absolute())
    report['verifier_sha256'] = sha(Path(__file__).read_bytes())
    descriptor = os.open(str(output), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as handle:
        json.dump(report, handle, indent=2)
        handle.write('\n')
    print(json.dumps({'status': report['status'], 'output': str(output),
                      'verified_signatures': 6 + int(system_list is not None),
                      'negative_controls_rejected': 3 + 3 * int(system_list is not None)}))


if __name__ == '__main__':
    main()
