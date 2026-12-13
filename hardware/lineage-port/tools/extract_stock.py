#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import tempfile


SYSTEM_SHA256 = '3097d636eb949317a3ec144f9672c0a483b1d4639c00b209d365fedf6457e95a'
MAX_FILE = 8 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
SEEDS = {
    '/lib/hw/audio.primary.bigfish.so': 'board_audio_hal',
    '/lib/hw/hidisplay.bigfish.so': 'board_display_hal',
    '/lib/hw/hwcomposer.bigfish.so': 'board_composer_hal',
    '/vendor/lib/hw/gralloc.bigfish.so': 'board_graphics_allocator',
    '/vendor/lib/egl/libGLES_mali.so': 'board_gpu_driver',
    '/vendor/lib/libbt-vendor.so': 'stock_bluetooth_vendor_library',
    '/bin/rtk_ctl': 'stock_init_display_controller_service',
    '/bin/android_ir_user': 'stock_init_infrared_service',
    '/bin/wifinativeservice': 'stock_init_wifi_service',
    '/lib/modules/qca6174a.ko': 'stock_wifi_kernel_module',
    '/lib/modules/cfg80211_6174.ko': 'stock_wifi_kernel_dependency',
    '/lib/modules/compat.ko': 'stock_wifi_kernel_dependency',
    '/lib/modules/btusb.ko': 'stock_bluetooth_kernel_module',
    '/lib/modules/ehci-platform.ko': 'stock_init_usb_kernel_module',
    '/lib/modules/ohci-platform.ko': 'stock_init_usb_kernel_module',
    '/lib/modules/xhci-plat-hcd.ko': 'stock_init_usb_kernel_module',
    '/lib/firmware/athwlan.bin': 'stock_wifi_executable_firmware',
    '/lib/firmware/btfw32.tlv': 'stock_bluetooth_executable_firmware',
}
FRAMEWORK = set('libc.so libm.so libdl.so liblog.so libcutils.so libutils.so libbinder.so '
                'libhardware.so libhardware_legacy.so libstdc++.so libstlport.so libc++.so '
                'libz.so libgccdemangle.so libunwind.so libbacktrace.so libui.so libgui.so '
                'libEGL.so libGLESv1_CM.so libGLESv2.so libsync.so libtinyalsa.so libaudioutils.so '
                'libmedia.so libaudioresampler.so libspeexresampler.so libselinux.so libcrypto.so '
                'libssl.so libexpat.so libxml2.so libpng.so libjpeg.so libskia.so libinput.so '
                'libcamera_client.so libcamera_metadata.so libstagefright_foundation.so '
                'libnetutils.so libwpa_client.so libusbhost.so libnetd_client.so libprocessgroup.so'.split())
VENDOR_NAMES = {'liboverlay.so', 'libinfrared.so', 'libwifinativeservice.so', 'libwifinativeserviceclient.so',
                'libhidisplayclient.so', 'libhidisplayservice.so', 'libhiaoservice.so', 'libhal.so',
                'libampctl.so', 'libpqclient.so', 'libpqhal.so', 'libpqservice.so'}
SENSITIVE = re.compile(r'(?:drm|hdcp|widevine|playready|netflix|provision|keystore|keymaster|credential|password|secret|securestore|serial|bdaddr|\.pem$|\.key$)', re.I)
DEFERRED = [
    {'path': '/lib/firmware/btnv32.bin', 'reason': 'bluetooth_nv_or_address_configuration_requires_review'},
    {'path': '/lib/firmware/fakeboar*.bin', 'reason': 'radio_board_calibration_requires_review'},
    {'path': '/lib/firmware/otp.bin', 'reason': 'otp_named_firmware_requires_content_and_driver_review'},
    {'path': '/lib/firmware/wlan/*', 'reason': 'radio_configuration_requires_secret_and_address_review'},
    {'path': '/etc/wifi/*', 'reason': 'network_configuration_excluded'},
    {'path': '/etc/bluetooth/*', 'reason': 'bluetooth_configuration_excluded'},
    {'path': '/vendor/rtk/*', 'reason': 'display_controller_flash_and_calibration_not_selected'},
    {'path': '/lib/hw/camera.bigfish.so', 'reason': 'camera_hardware_and_runtime_need_not_confirmed'},
    {'path': '/data/*', 'reason': 'userdata_never_read'},
    {'path': '/build.prop', 'reason': 'device_identifiers_and_fingerprint_not_exported'},
    {'path': 'DRM_and_key_material', 'reason': 'outside_port_bringup_scope'},
]


class ExtractionError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ExtractionError(message)


def sha256(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(data)
    return result.hexdigest()


def source_path(value):
    require(isinstance(value, str) and value.startswith('/') and value != '/', 'Invalid source path')
    require(re.fullmatch(r'/[A-Za-z0-9_.+/-]+', value) is not None, 'Unsafe path characters')
    parts = value.split('/')[1:]
    require(all(part not in ('', '.', '..') for part in parts), 'Path traversal is forbidden')
    require(str(PurePosixPath(value)) == value, 'Non-canonical path')
    return value


def dependency_class(name):
    require(re.fullmatch(r'[A-Za-z0-9_.+-]+\.so', name) is not None, 'Unsafe ELF dependency name')
    if SENSITIVE.search(name) or name == 'libteec.so':
        return 'excluded_security_component'
    if name == 'libion.so':
        return 'needs_vendor_extension_analysis_only'
    if name in FRAMEWORK or name.startswith('libstagefright'):
        return 'platform_abi_dependency_not_copied'
    if name.startswith('libhi_') or name in VENDOR_NAMES:
        return 'vendor_dependency'
    return 'unclassified_dependency_not_copied'


def elf32(data):
    def region(offset, size):
        require(0 <= offset <= len(data) and 0 <= size <= len(data) - offset, 'ELF range exceeds file')
        return data[offset:offset + size]
    require(data.startswith(b'\x7fELF'), 'Not an ELF file')
    require(len(data) >= 52 and data[4:7] == b'\x01\x01\x01', 'Only ELF32 little-endian is supported')
    values = struct.unpack('<16sHHIIIIIHHHHHH', region(0, 52))
    _, kind, machine, version, _, phoff, shoff, flags, ehsize, phsize, phnum, shsize, shnum, _ = values
    require(machine == 40 and version == 1 and ehsize == 52, 'Expected ARM ELF32')
    require(phnum <= 4096 and shnum <= 4096, 'ELF table is too large')
    require(phnum == 0 or phsize == 32, 'Unsupported program header size')
    require(shnum == 0 or shsize == 40, 'Unsupported section header size')
    headers = [struct.unpack('<IIIIIIII', region(phoff + i * phsize, phsize)) for i in range(phnum)]
    loads = [header for header in headers if header[0] == 1]
    dynamics = [header for header in headers if header[0] == 2]
    require(len(dynamics) <= 1, 'Multiple dynamic tables are unsupported')
    needed_offsets, strings_address, strings_size, soname_offset = [], None, None, None
    if dynamics:
        header = dynamics[0]
        dynamic = region(header[1], header[4])
        require(len(dynamic) % 8 == 0, 'Malformed dynamic table')
        ended = False
        for offset in range(0, len(dynamic), 8):
            tag, value = struct.unpack_from('<iI', dynamic, offset)
            if tag == 0:
                ended = True
                break
            if tag == 1:
                needed_offsets.append(value)
            elif tag == 5:
                strings_address = value
            elif tag == 10:
                strings_size = value
            elif tag == 14:
                soname_offset = value
        require(ended, 'Unterminated dynamic table')
    needed, soname = [], None
    if needed_offsets or soname_offset is not None:
        require(strings_address is not None and strings_size is not None and 0 < strings_size <= len(data), 'Missing dynamic string table')
        mapped = [h for h in loads if h[2] <= strings_address and strings_size <= h[4] - (strings_address - h[2])]
        require(len(mapped) == 1, 'Dynamic string table is not uniquely file backed')
        h = mapped[0]
        strings = region(h[1] + strings_address - h[2], strings_size)
        def read_string(offset):
            require(0 <= offset < len(strings), 'Invalid dynamic string offset')
            end = strings.find(b'\x00', offset)
            require(end >= 0 and end - offset <= 255, 'Unterminated or oversized dynamic string')
            value = strings[offset:end].decode('ascii')
            require(re.fullmatch(r'[A-Za-z0-9_.+-]+\.so', value) is not None, 'Unsafe shared library identifier')
            return value
        needed = sorted(set(read_string(offset) for offset in needed_offsets))
        if soname_offset is not None:
            soname = read_string(soname_offset)
    extensions = []
    sections = [struct.unpack('<IIIIIIIIII', region(shoff + i * shsize, shsize)) for i in range(shnum)]
    for section in sections:
        if section[1] != 11:
            continue
        require(section[9] == 16 and section[5] % 16 == 0 and section[6] < len(sections), 'Malformed dynamic symbols')
        linked = sections[section[6]]
        strings = region(linked[4], linked[5])
        symbols = region(section[4], section[5])
        for offset in range(0, len(symbols), 16):
            name, _, _, info, _, section_index = struct.unpack_from('<IIIBBH', symbols, offset)
            require(name < len(strings), 'Symbol string offset exceeds table')
            end = strings.find(b'\x00', name)
            require(end >= 0, 'Unterminated symbol')
            value = strings[name:end].decode('ascii', errors='replace')
            if value in ('ion_map_iommu', 'ion_unmap_iommu', '_Z17overlay_singletonv', '_Z21overlay_set_alloc_devPv'):
                extensions.append({'name': value, 'defined': section_index != 0, 'binding': info >> 4})
    return {'class': 'ELF32', 'byte_order': 'little', 'machine': 'ARM', 'type': kind,
            'flags': flags, 'needed': needed, 'soname': soname, 'vendor_extension_symbols': extensions}


class ImageReader:
    def __init__(self, image, debugfs, expected_sha256, expected_size=838860800):
        image = Path(image)
        require(image.is_file() and not image.is_symlink(), 'Image must be a regular non-symlink file')
        require(image.stat().st_size == expected_size, 'System partition size mismatch')
        require(re.fullmatch('[0-9a-f]{64}', expected_sha256) is not None, 'Invalid expected SHA256')
        require(sha256(image) == expected_sha256, 'Source checksum mismatch')
        self.image, self.debugfs, self.expected_sha256 = image.resolve(), str(debugfs), expected_sha256
        self.directories = {'/'}

    def command(self, request):
        result = subprocess.run([self.debugfs, '-R', request, str(self.image)], capture_output=True, text=True,
                                env={**os.environ, 'LC_ALL': 'C'}, timeout=30)
        require(result.returncode == 0, 'Read-only debugfs command failed')
        return result

    def metadata(self, path):
        source_path(path)
        result = self.command('stat ' + path)
        if 'File not found' in result.stderr:
            return None
        match = re.search(r'Inode:\s+(\d+)\s+Type:\s+(\w+)\s+Mode:\s+(\d+)', result.stdout)
        owner = re.search(r'User:\s+(\d+)\s+Group:\s+(\d+)\s+(?:Project:\s+\d+\s+)?Size:\s+(\d+)', result.stdout)
        require(match is not None and owner is not None, 'Unrecognized image inode metadata')
        return {'inode': int(match[1]), 'kind': match[2], 'mode': match[3], 'uid': int(owner[1]), 'gid': int(owner[2]), 'size': int(owner[3])}

    def check_parents(self, path):
        for parent in reversed(PurePosixPath(path).parents):
            value = str(parent)
            if value in self.directories:
                continue
            info = self.metadata(value)
            require(info is not None and info['kind'] == 'directory', 'Symlink or non-directory ancestor')
            self.directories.add(value)

    def extract(self, path, destination, maximum=MAX_FILE):
        source_path(path)
        require(not SENSITIVE.search(path), 'Security material is not selected')
        self.check_parents(path)
        before = self.metadata(path)
        require(before is not None and before['kind'] == 'regular', 'Symlink, absent, or non-regular source rejected')
        require(0 < before['size'] <= maximum, 'Source file exceeds size limit')
        destination = Path(destination)
        require(not destination.exists() and not destination.is_symlink(), 'Refusing destination overwrite')
        require('"' not in str(destination) and '\n' not in str(destination) and '\r' not in str(destination), 'Unsafe destination path')
        result = self.command('dump ' + path + ' "' + str(destination) + '"')
        require(not re.search(r'(?:File not found|while |Usage:|Error)', result.stderr, re.I), 'debugfs dump failed')
        require(destination.is_file() and not destination.is_symlink(), 'Dump did not create a regular file')
        require(destination.stat().st_size == before['size'], 'Dump size mismatch')
        require(self.metadata(path) == before, 'Source metadata changed during extraction')
        os.chmod(destination, 0o600)
        return before


def extract(args):
    os.umask(0o077)
    reader = ImageReader(args.image, args.debugfs, args.expected_sha256)
    output = Path(args.output)
    require(not output.exists(), 'Output directory already exists')
    require(not any((parent / '.git').exists() for parent in [output.resolve(), *output.resolve().parents]), 'Private blobs must not be extracted inside a Git checkout')
    require(reader.image.parent not in output.resolve().parents, 'Output must not be inside the original backup directory')
    output.mkdir(parents=True, mode=0o700)
    output = output.resolve()
    queue = [(path, category, None, False) for path, category in SEEDS.items()]
    rows, missing, dependency_edges, seen = [], [], [], set()
    total = 0
    with tempfile.TemporaryDirectory(prefix='.staging-', dir=output) as temporary:
        temporary = Path(temporary)
        while queue:
            path, category, dependency_of, analysis_only = queue.pop(0)
            if path in seen:
                continue
            seen.add(path)
            source_path(path)
            if reader.metadata(path) is None:
                missing.append({'path': '/system' + path, 'reason': 'not_present_in_stock_image'})
                continue
            local = temporary / hashlib.sha256(path.encode()).hexdigest()
            info = reader.extract(path, local)
            total += info['size']
            require(total <= MAX_TOTAL, 'Extraction total size exceeded')
            data = local.read_bytes()
            elf = elf32(data) if data.startswith(b'\x7fELF') else None
            require(elf is not None or category.endswith('executable_firmware'), 'Unexpected non-ELF payload')
            folder = 'analysis-only' if analysis_only else 'blobs'
            relative = Path(folder, 'system', path[1:])
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            shutil.move(str(local), target)
            row = {'source': '/system' + path, 'output': relative.as_posix(), 'sha256': sha256(target),
                   'size': info['size'], 'stock_metadata': info, 'category': category,
                   'analysis_only': analysis_only, 'redistribution_approved': False, 'hardware_verified': False,
                   'elf': elf}
            if dependency_of:
                row['first_dependency_of'] = '/system' + dependency_of
            if path.endswith('.ko'):
                vermagic = re.search(rb'(?:^|\x00)vermagic=([^\x00]{1,256})\x00', data)
                row['kernel_vermagic'] = vermagic[1].decode('ascii', errors='replace') if vermagic else None
                row['target_kernel_abi_verified'] = False
            rows.append(row)
            if not elf:
                continue
            for name in elf['needed']:
                classification = dependency_class(name)
                edge = {'from': '/system' + path, 'needed': name, 'classification': classification}
                if classification in ('vendor_dependency', 'needs_vendor_extension_analysis_only'):
                    candidates = [candidate for candidate in ('/vendor/lib/' + name, '/lib/' + name) if reader.metadata(candidate) is not None]
                    if len(candidates) == 1:
                        chosen = candidates[0]
                        edge['stock_path'] = '/system' + chosen
                        queue.append((chosen, classification, path, classification.endswith('analysis_only')))
                    else:
                        edge['resolution'] = 'missing_or_ambiguous'
                dependency_edges.append(edge)
    require(sha256(reader.image) == reader.expected_sha256, 'Original source image changed')
    unresolved = [edge for edge in dependency_edges if edge['classification'] != 'vendor_dependency' or edge.get('resolution')]
    manifest = {'format_version': 1, 'status': 'private_analysis_only_not_build_ready', 'device': 'CT1105-SB',
                'source_partition': 'system_mmcblk0p19', 'source_sha256': reader.expected_sha256,
                'source_size': reader.image.stat().st_size, 'source_unchanged': True, 'filesystem_access': 'debugfs_read_only',
                'source_known_fsck_issue': 'inode_bitmap_padding_not_set_no_repair_performed',
                'files': sorted(rows, key=lambda row: row['source']), 'file_count': len(rows), 'total_bytes': total,
                'missing_seeds': missing, 'dependencies': dependency_edges, 'unresolved_target_dependencies': unresolved,
                'deferred_or_excluded': DEFERRED, 'public_blobs': False,
                'limitations': ['DT_NEEDED is not a complete dlopen/service/kernel dependency graph',
                                'Stock Android 5.1 libraries are not validated against the target Android ABI',
                                'Stock kernel modules require a matching kernel ABI and symbol versions',
                                'Wireless calibration/configuration is deliberately absent and must be reviewed before bring-up',
                                'Stock firmware presence does not establish runtime loading or hardware functionality',
                                'All binary files remain private; redistribution rights were not established']}
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    candidates = [row['source'].removeprefix('/system/') if hasattr(str, 'removeprefix') else row['source'][8:] for row in rows if not row['analysis_only']]
    (output / 'proprietary-files.candidate.txt').write_text('# Analysis candidate only; not an approved or complete build input.\n' + '\n'.join(sorted(candidates)) + '\n')
    return output / 'manifest.json'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--expected-sha256', default=SYSTEM_SHA256)
    parser.add_argument('--debugfs', default='/opt/homebrew/opt/e2fsprogs/sbin/debugfs')
    args = parser.parse_args()
    print(extract(args))


if __name__ == '__main__':
    try:
        main()
    except (ExtractionError, OSError, ValueError, UnicodeError) as error:
        raise SystemExit('Extraction refused: ' + str(error))
