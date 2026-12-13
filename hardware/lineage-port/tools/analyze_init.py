#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import sys


class AnalysisError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise AnalysisError(message)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1048576), b''):
            h.update(chunk)
    return h.hexdigest()


def logical_lines(text):
    pending, start = '', 0
    for number, line in enumerate(text.splitlines(), 1):
        if not pending:
            start = number
        pending += line.rstrip()
        if pending.endswith('\\'):
            pending = pending[:-1] + ' '
            continue
        tokens = shlex.split(pending, comments=True, posix=True)
        if tokens:
            yield start, tokens
        pending = ''
    require(not pending, 'Unfinished continuation')


def stock_sections(text, source):
    services, actions, current = [], [], None
    for number, tokens in logical_lines(text):
        if tokens[0] in ('service', 'on', 'import'):
            if tokens[0] == 'service':
                require(len(tokens) >= 3, 'Malformed stock service')
                current = {'name': tokens[1], 'argv': tokens[2:], 'options': [], 'source': source, 'line': number}
                services.append(current)
            elif tokens[0] == 'on':
                current = {'trigger': tokens[1:], 'commands': [], 'source': source, 'line': number}
                actions.append(current)
            else:
                current = None
        elif current is not None:
            current['options' if 'name' in current else 'commands'].append({'line': number, 'tokens': tokens})
    return services, actions


def verify_references(directory):
    index = json.loads((directory / 'reference-index.json').read_text())
    contents = {}
    for row in index['references']:
        path = directory / row['file']
        raw = path.read_bytes()
        git_blob = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
        require(git_blob == row['gitBlobSha'], 'Official reference Git blob mismatch: ' + row['path'])
        if 'sha256' in row:
            require(hashlib.sha256(raw).hexdigest() == row['sha256'], 'Official reference checksum mismatch')
        contents[row['path']] = raw.decode()
    service = contents['init/service.cpp']
    for name in ['class', 'disabled', 'group', 'oneshot', 'user']:
        require(re.search(r'\{"' + name + r'",\s*\{', service), 'Service option absent from target parser')
    require('name.size() > 16' in service, 'Target service-name limit changed')
    require('if (nargs != 4)' in contents['init/ueventd.cpp'], 'Target ueventd field-count check changed')
    require('"wait"' in contents['fs_mgr/fs_mgr_fstab.c'], 'Target fs_mgr wait flag unavailable')
    ids = set(re.findall(r'\{\s*"([a-z0-9_]+)"\s*,\s*AID_', contents['include/private/android_filesystem_config.h']))
    require({'system', 'graphics', 'audio', 'input'} <= ids, 'Target Android identities unavailable')
    return contents, ids, index['references']


DRAFT_COMMANDS = {
    ('/system/bin/rtk_ctl', 'lcdpower', '1'),
    ('/system/bin/rtk_ctl', 'backlight', '-1'),
    ('/system/bin/amp_ctl', 'input', '0'),
    ('/system/bin/amp_ctl', 'mute', '0'),
}


def validate_init(text, identities, stock_commands):
    require(not any(character in text for character in ('"', "'", '\\', '$', ';', '`')), 'Draft exceeds the validated simple-token subset')
    services, names, current = [], set(), None
    arity = {'class': (1, 1), 'user': (1, 1), 'group': (1, 4), 'disabled': (0, 0), 'oneshot': (0, 0)}
    for number, tokens in logical_lines(text):
        if tokens[0] == 'service':
            require(len(tokens) >= 3, 'Service needs a name and executable')
            name, command = tokens[1], tuple(tokens[2:])
            require(re.fullmatch(r'[A-Za-z0-9_-]{1,16}', name) and name not in names, 'Invalid or duplicate service name')
            require(command in DRAFT_COMMANDS and command in stock_commands, 'Command is not an observed permitted stock operation')
            current = {'name': name, 'argv': list(command), 'line': number, 'options': {}}
            services.append(current)
            names.add(name)
        else:
            require(current is not None and tokens[0] in arity, 'Actions, imports and unreviewed service options are forbidden')
            option, values = tokens[0], tokens[1:]
            low, high = arity[option]
            require(low <= len(values) <= high, 'Wrong service option argument count')
            require(option not in current['options'], 'Duplicate service option')
            current['options'][option] = values
    require(bool(services), 'No draft services')
    for service in services:
        options = service['options']
        require(set(options) == set(arity), 'Every draft service requires explicit identity, class, disabled and oneshot')
        require(options['class'] == ['ct_bringup'], 'Draft must not join an automatically started class')
        require(options['user'] == ['system'], 'Unreviewed root or other identity in draft')
        require(all(name in identities and name != 'root' for name in options['group']), 'Unknown or root group in draft')
    return services


def validate_ueventd(text, identities, observed):
    allowed = {'/dev/graphics/fb*', '/dev/hi_gfx2d', '/dev/hi_disp', '/dev/hi_i2c', '/dev/hi_gpio',
               '/dev/hi_pq', '/dev/hi_ao', '/dev/hi_ai', '/dev/hi_ir', '/dev/hi_keyled', '/dev/vinput'}
    result, paths = [], set()
    for number, tokens in logical_lines(text):
        require(len(tokens) == 4, 'ueventd device rule must have four fields')
        path, mode, user, group = tokens
        require(path in allowed and path not in paths, 'Unreviewed or duplicate device permission rule')
        require(re.fullmatch(r'0[0-7]{3}', mode) and not int(mode, 8) & 0o007, 'World-accessible or invalid mode')
        require(user in identities and group in identities, 'Unknown ueventd identity')
        require(tokens == observed.get(path), 'Draft device rule differs from observed stock permissions')
        result.append({'line': number, 'path': path, 'mode': mode, 'uid': user, 'gid': group})
        paths.add(path)
    require(paths == allowed, 'Draft permission set incomplete')
    return result


def validate_fstab(text):
    expected = {'/system': ('system', 'ro'), '/data': ('userdata', 'nosuid,nodev'), '/cache': ('cache', 'nosuid,nodev')}
    result, mounts = [], set()
    for number, tokens in logical_lines(text):
        require(len(tokens) == 5, 'fstab requires five fields')
        device, mount, filesystem, mount_flags, fs_mgr_flags = tokens
        require(mount in expected and mount not in mounts, 'Unexpected or duplicate mount point')
        name, flags = expected[mount]
        require(device == '/dev/block/platform/soc/by-name/' + name, 'Unexpected block-device alias')
        require(filesystem == 'ext4' and mount_flags == flags and fs_mgr_flags == 'wait', 'Unreviewed mount, formatting, encryption or fsck flags')
        result.append({'line': number, 'device': device, 'mountPoint': mount, 'filesystem': filesystem, 'mountFlags': mount_flags, 'fsMgrFlags': fs_mgr_flags})
        mounts.add(mount)
    require(mounts == set(expected), 'Draft mount set incomplete')
    return result


def decision(service):
    name, path = service['name'], service['argv'][0]
    if name == 'adbd':
        return 'target_debug_policy_only', 'do not copy stock debug sockets, network settings or privileged launch behavior'
    if path.endswith(('/rtk_isp', '/cnxt_version_set', '/cnxt_check_reset')) or name in ('pre-recovery', 'resize2fs'):
        return 'exclude', 'firmware/update/recovery or filesystem mutation is not a hardware bring-up service'
    if any(word in path for word in ('teecd', 'drmserver', 'quber_service', 'hisysmanager')) or name == 'console':
        return 'exclude', 'DRM, management/control broker or interactive root service is not copied'
    if path.endswith('/init.bigfish.sh'):
        return 'split_required', 'mixed hardware init, broad chmod, update/integrity trigger, network rewrite and IPTV startup'
    if path.endswith(('/rtk_ctl', '/amp_ctl')):
        return 'disabled_subset_candidate', 'only observed LCD power/backlight and amplifier input/unmute calls have inert prototypes'
    if path.endswith('/wpa_supplicant'):
        return 'replace_with_target_platform', 'retain observed nl80211/interface/control semantics; Android 7 executable, privileges and driver integration need review'
    if 'dhcpcd' in path or '/ppp/' in path:
        return 'replace_with_target_network_stack', 'do not preserve KT-specific DHCP client identifiers or legacy connection scripts'
    if path.endswith(('/wifinativeservice', '/android_ir_user', '/displaysetting', '/pqsetting', '/hiaoservice', '/hdmi_switch', '/inno_rcu', '/speaker_unmute', '/adacmon', '/ledservice')):
        return 'analyze_before_port', 'vendor hardware path exists in stock init; necessity, ABI and least-privilege domain remain unresolved'
    if name in ('start_hci_filter', 'uim'):
        return 'defer', 'generic multi-vendor Bluetooth service presence does not establish active hardware path'
    if 'kt_dnsmasq' in name or name in ('narrow_zone', 'netshared', 'regmon', 'check-standby', 'change_gpuclock'):
        return 'exclude_from_initial_port', 'KT network policy, monitoring or power/clock policy must not be copied wholesale'
    return 'target_platform_or_defer', 'use target Android service where provided; otherwise establish hardware need before inclusion'


def analyze(args):
    os.umask(0o077)
    workspace = Path(args.workspace).resolve()
    tool = workspace / 'hardware/lineage-port/tools/extract_stock.py'
    spec = importlib.util.spec_from_file_location('stock_extract', tool)
    extract = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(extract)
    device = workspace / 'hardware/lineage-port/device/kaon/ct1105_sb'
    profile_hash = digest(device / 'build-profile.json')
    require('port incomplete' in (device / 'Android.mk').read_text(), 'Port build gate is missing')
    draft = device / 'drafts'
    for file in device.glob('*.mk'):
        require(not any(name in file.read_text() for name in ('drafts/', 'init.ct1105_sb.rc', 'ueventd.ct1105_sb.rc', 'fstab.ct1105_sb')), 'A draft is referenced by active build configuration')
    reference_dir = workspace / 'runtime/lineage-analysis/init-port'
    reference, identities, refs = verify_references(reference_dir)
    ramdisk = workspace / 'runtime/bootloader-analysis/kernel/normal-ramdisk'
    services, actions, sources = [], [], []
    for path in sorted(ramdisk.glob('init*.rc')):
        source = str(path.relative_to(workspace))
        found, events = stock_sections(path.read_text(), source)
        services += found
        actions += events
        sources.append({'path': source, 'sha256': digest(path)})
    commands = {tuple(service['argv']) for service in services}
    draft_services = validate_init((draft / 'init.ct1105_sb.rc').read_text(), identities, commands)
    observed_permissions = {tokens[0]: tokens for _, tokens in logical_lines((ramdisk / 'ueventd.bigfish.rc').read_text()) if len(tokens) == 4 and tokens[0].startswith('/dev/')}
    permissions = validate_ueventd((draft / 'ueventd.ct1105_sb.rc').read_text(), identities, observed_permissions)
    fstab = validate_fstab((draft / 'fstab.ct1105_sb').read_text())
    require('"system_check"' not in reference['init/builtins.cpp'], 'Target builtins changed; re-evaluate vendor command finding')
    output = Path(args.output).resolve()
    require(reference_dir.resolve() in output.parents, 'Output must be below the private init analysis directory')
    require(not output.exists(), 'Analysis output already exists')
    output.mkdir(parents=True, mode=0o700)
    extras = output / 'private-executables'
    extras.mkdir(mode=0o700)
    source = workspace / 'runtime/system-backup/captures/63f058d0ba694a329f06ebe378a6f9cd/images/mmcblk0p19.img'
    expected = '3097d636eb949317a3ec144f9672c0a483b1d4639c00b209d365fedf6457e95a'
    reader = extract.ImageReader(source, args.debugfs, expected)
    selected = {'/system/bin/amp_ctl', '/system/bin/displaysetting', '/system/bin/pqsetting', '/system/bin/hiaoservice', '/system/bin/hdmi_switch', '/system/bin/wpa_supplicant', '/system/bin/inno_rcu', '/system/bin/speaker_unmute', '/system/bin/adacmon', '/system/bin/ledservice', '/system/lib/libampctl.so', '/system/lib/libhidisplayservice.so', '/system/lib/libpqservice.so', '/system/lib/libhiaoservice.so', '/system/lib/libledservice.so'}
    metadata, supplemental = {}, []
    for path in sorted({service['argv'][0] for service in services if service['argv'][0].startswith('/system/')} | selected):
        metadata[path] = reader.metadata(path.removeprefix('/system'))
        if path not in selected or metadata[path] is None or metadata[path]['kind'] != 'regular':
            continue
        target = extras / PurePosixPath(path).name
        reader.extract(path.removeprefix('/system'), target)
        raw = target.read_bytes()
        row = {'source': path, 'output': str(target.relative_to(output)), 'sha256': digest(target), 'size': len(raw), 'publicRedistributionAllowed': False, 'includedInBuild': False}
        if raw.startswith(b'\x7fELF'):
            row['elf'] = extract.elf32(raw)
        supplemental.append(row)
    for service in draft_services:
        info = metadata[service['argv'][0]]
        require(info is not None and info['kind'] == 'regular' and int(info['mode'], 8) & 0o111, 'Draft executable is absent or not executable in stock image')
    for service in services:
        category, reason = decision(service)
        service['portDecision'] = category
        service['reason'] = reason
        service['stockExecutableMetadata'] = metadata.get(service['argv'][0])
        service['defaultStockIdentity'] = next((option['tokens'][1] for option in service['options'] if option['tokens'][0] == 'user'), 'root (implicit init default)')
        service['includedInBuild'] = False
    inventory_file = workspace / 'runtime/lineage-analysis/vendor-inventory/manifest.json'
    inventory = json.loads(inventory_file.read_text())
    modules = []
    for row in inventory['files']:
        if not row['source'].endswith('.ko'):
            continue
        path = inventory_file.parent / row['output']
        require(digest(path) == row['sha256'], 'Vendor module checksum mismatch')
        raw = path.read_bytes()
        fields = {}
        for key in ('depends', 'vermagic', 'alias', 'firmware'):
            fields[key] = sorted({value.decode('ascii') for value in re.findall(rb'(?:^|\x00)' + key.encode() + rb'=([^\x00]*)', raw)})
        modules.append({'source': row['source'], 'sha256': row['sha256'], 'modinfo': fields, 'includedInBuild': False})
    module_log = workspace / 'runtime/system-backup/captures/de45d2bebb1a42b9834b20e02292628c/files/proc_modules.bin'
    loaded = [line.split()[0] for line in module_log.read_text().splitlines() if line.split()]
    target_options = set(re.findall(r'\{"([a-z_]+)",\s*\{[^\n]+&Service::Handle', reference['init/service.cpp']))
    stock_option_mismatches = [{'service': service['name'], 'source': service['source'], **option} for service in services for option in service['options'] if option['tokens'][0] not in target_options]
    require(digest(source) == expected, 'Original system image checksum changed')
    require(digest(device / 'build-profile.json') == profile_hash, 'Main build profile changed during analysis')
    result = {
        'schemaVersion': 1, 'status': 'offline_inactive_drafts_validated',
        'sourceImageSha256': expected, 'sourceImageUnchanged': True, 'mainBuildProfileUnchanged': True,
        'deviceAccessed': False, 'buildGateReleased': False, 'draftsIncludedInBuild': False,
        'validationScope': 'Strict host-side subset validator cross-checked against pinned cm-14.1 parser source; not an execution of Android init or hardware testing.',
        'officialReferences': refs, 'stockInitSources': sources,
        'services': services, 'actions': actions, 'supplementalExecutableAnalysis': supplemental,
        'stockServiceOptionsNotAcceptedByTargetParser': stock_option_mismatches,
        'drafts': {'services': draft_services, 'ueventd': permissions, 'fstab': fstab},
        'bringupAreas': {
            'lcd': {'stockCommands': ['/system/bin/rtk_ctl lcdpower 1', '/system/bin/rtk_ctl backlight -1'], 'dependencies': ['libhi_common.so', 'libhi_msp.so'], 'kernelInterface': '/dev/hi_i2c', 'confirmed': 'rtk_ctl imports HI_UNF_I2C operations; exact service argument vectors are in stock init.', 'unknown': 'Boot-time sequencing and UID system/SELinux access remain untested; no start actions are emitted.'},
            'audio': {'stockBootCalls': ['spk_mode_adac: amp_ctl input 0 on boot', 'spk_unmute: amp_ctl mute 0 at sys.boot_completed=1'], 'hal': '/system/lib/hw/audio.primary.bigfish.so', 'amplifierDependency': '/system/lib/libampctl.so', 'confirmed': 'Stock amp_ctl DT_NEEDED includes libampctl.so.', 'unknown': 'HAL routing, amplifier register state and any separate hiaoservice necessity are not runtime tested.'},
            'wifi': {'capturedLoadedModules': ['compat', 'cfg80211_6174', 'qca6174a'], 'dependencyOrderFromModinfo': ['compat', 'cfg80211_6174', 'qca6174a'], 'stockInterface': 'wlan0', 'stockSupplicantDriver': 'nl80211', 'stockSupplicantControlSocket': 'wpa_wlan0', 'confirmed': 'All three modules are in the saved /proc/modules and module dependency strings establish ordering.', 'unknown': 'Actual parameters, board calibration, firmware lookup, Android 7 network policy and supplicant privileges; no insmod or Wi-Fi service draft is emitted.'},
            'remoteInput': {'stockCandidates': ['/system/bin/android_ir_user', '/system/bin/inno_rcu'], 'confirmed': 'inno_rcu imports KT platform/BLE libraries in addition to vendor hardware APIs.', 'unknown': 'Which daemon is indispensable for existing remote input; no KT-coupled daemon is automatically included.'},
        },
        'modules': modules, 'capturedLoadedModules': {'source': str(module_log.relative_to(workspace)), 'sha256': digest(module_log), 'names': loaded},
        'confirmedFindings': [
            'Stock eMMC mounting uses the custom emmc-fs event and ext4@ partition syntax; target do_mount only translates mtd@ names.',
            'Stock system_check action invokes a builtin absent from the cm-14.1 builtin table.',
            'QCA module metadata requires compat before cfg80211_6174 before qca6174a; all three appear in the saved loaded-module list.',
            'Stock script couples hardware setup to IPTV processes, broad permissions, resolver replacement and reset checks; it is not copied.',
            'Draft service argument vectors exactly match observed stock calls, but the proposed system identity replaces stock root and is not runtime verified.',
        ],
        'unresolved': [
            'Whether LCD/amplifier commands work under UID system and narrowly scoped SELinux domains; no permissive or root fallback was added.',
            'Actual module load parameters, board-specific Wi-Fi calibration, firmware search path and target wpa_supplicant privilege handling.',
            'Whether any vendor display/audio daemon is required in addition to the HAL, and whether its Binder/platform ABI works on Android 7.',
            'Display/GPU mmap access and SELinux policy; broad stock /dev/mem, /dev/ion and /dev/mali* permissions were not copied.',
            'Generation of the same by-name block symlinks by the target ueventd and a compatible boot ramdisk.',
            'Android 5-to-7 userdata migration and recovery; the draft fstab does not add formatting, encryption or repair flags.',
        ],
        'deliberatelyExcluded': ['KT update/integrity/reset flows', 'DRM/TEE services', 'hisysmanager and other general control brokers', 'root console', 'stock init.bigfish.sh as a whole', 'securestore mount', 'tmpdata mount until a non-KT need is established', 'world-writable device permissions', 'unverified automatic module insertion', 'automatic starts or imports'],
    }
    (output / 'init-port-analysis.json').write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    return output / 'init-port-analysis.json'


def main():
    parser = argparse.ArgumentParser()
    root = Path(__file__).resolve().parents[3]
    parser.add_argument('--workspace', default=str(root))
    parser.add_argument('--output', default=str(root / 'runtime/lineage-analysis/init-port/analysis'))
    parser.add_argument('--debugfs', default='/opt/homebrew/opt/e2fsprogs/sbin/debugfs')
    args = parser.parse_args()
    print(analyze(args))


if __name__ == '__main__':
    try:
        main()
    except (AnalysisError, OSError, ValueError, KeyError) as error:
        print('Init analysis refused: ' + str(error), file=sys.stderr)
        sys.exit(1)
