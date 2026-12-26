#!/usr/bin/env python3
"""Update HomePanel in a verified v7 candidate's EROFS, userdata ext4 and both CPIOs.

Run with --base <existing-candidate> --output <new-directory>. Supply --apk to
select another build signed by the same product signer. --remote-overlay APK adds
the platform-signed global key overlay and the device's matching IR layout while
preserving inherited startup scripts. --speaker-kernel DIR selects
the reviewed CT1105-SB speaker kernel, both display DTBs and its userspace helper.
The speaker-only mode preserves the input Android system and ramdisks. macOS uses the workspace
Lima 'abi' VM and its /work share for read-only Linux filesystem mounts. Linux
uses unshare, GNU tar, rsync, erofs-utils, e2fsprogs, aapt2, Java and Python 3.11+.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from build_liveusb_candidate import ZSTD_MAGIC, align, require, run, sha, split_ramdisk, tool, write_cpio, zstd_compress
from homepanel_image_tree import (
    COMPANION_SYSTEM_APKS,
    KEYLAYOUT,
    PREOPT_SYSTEM_ARTIFACTS,
    PRODUCT_APK,
    REMOTE_OVERLAY,
    VENDOR_CONTEXTS,
    VENDOR_FSTAB_LIVEUSB,
)


HERE = Path(__file__).resolve().parent
TARGET = HERE.parent
ROOT = HERE.parents[4]
PACKAGE = 'org.ct1105.homepanel.tv'
PLATFORM_CERT = 'c8a2e9bccf597c2fb6dc66bee293fc13f2fc47ec77bc6b2b0d52c11f51192ab8'
# Static AArch64 speech daemon from kernel/ct1105-sb/build_ct1105_voice_engine.sh (on-demand model load build).
VOICE_ENGINE = 'runtime/lineage-23.2/boot-ct1105-sb-bringup/voice-hal-20261206/ct1105_whisperd'
CX20921_CTL = 'runtime/lineage-23.2/boot-ct1105-sb-bringup/voice-hal-20261201/ct1105_cx20921_ctl'
# Anti-pop continuous zero-PCM bias + 12ms linear fade-in Audio Core V4 AIDL HAL.
AUDIO_HAL = 'runtime/lineage-23.2/boot-ct1105-sb-bringup/v6-hal-20261130/android.hardware.audio.service-aidl'
# /data/local/tmp binaries that --sync-companion-apps replaces, with their ext4 modes.
COMPANION_BINARIES = (
    ('bt_hci', '0755'),
    ('ct1105_whisperd', '0755'),
    ('ct1105_cx20921_ctl', '0755'),
    ('audio_hal', '0755'),
)
MEDIA_BUNDLE_DIR = 'runtime/lineage-23.2/media-bundle-20261206'
MEDIA_BUNDLE_FILES = (
    ('media_apps/SmartTube.apk', 'SmartTube.apk', '0644'),
    ('media_apps/Metrolist.apk', 'Metrolist.apk', '0644'),
    ('media_apps/laftel_tv/base.apk', 'laftel_tv/base.apk', '0644'),
    ('media_apps/laftel_tv/config.ko.apk', 'laftel_tv/config.ko.apk', '0644'),
    ('media_apps/laftel_tv/config.en.apk', 'laftel_tv/config.en.apk', '0644'),
    ('media_apps/laftel_tv/config.xhdpi.apk', 'laftel_tv/config.xhdpi.apk', '0644'),
    ('media_apps/chzzk_tv/base.apk', 'chzzk_tv/base.apk', '0644'),
    ('media_apps/chzzk_tv/config.armeabi_v7a.apk', 'chzzk_tv/config.armeabi_v7a.apk', '0644'),
    ('media_apps/chzzk_tv/config.ko.apk', 'chzzk_tv/config.ko.apk', '0644'),
    ('media_apps/chzzk_tv/config.en.apk', 'chzzk_tv/config.en.apk', '0644'),
    ('media_apps/chzzk_tv/config.xhdpi.apk', 'chzzk_tv/config.xhdpi.apk', '0644'),
    ('media_apps/soop_tv/base.apk', 'soop_tv/base.apk', '0644'),
    ('media_apps/soop_tv/config.armeabi_v7a.apk', 'soop_tv/config.armeabi_v7a.apk', '0644'),
    ('media_apps/soop_tv/config.ko.apk', 'soop_tv/config.ko.apk', '0644'),
    ('media_apps/soop_tv/config.en.apk', 'soop_tv/config.en.apk', '0644'),
    ('media_apps/soop_tv/config.xhdpi.apk', 'soop_tv/config.xhdpi.apk', '0644'),
    ('widevine/apex_manifest.pb', 'widevine/apex_manifest.pb', '0644'),
    ('widevine/android.hardware.drm-service.widevine', 'widevine/android.hardware.drm-service.widevine', '0755'),
    ('widevine/bin/hw/android.hardware.drm-service.widevine', 'widevine/android.hardware.drm-service.widevine', '0755'),
    ('widevine/lib/libcrypto.so', 'widevine/lib/libcrypto.so', '0644'),
)
GRAPHICS_MEDIA_UPGRADES = (
    ('hwc3_v2', 'runtime/lineage-23.2/hwc3-v024/hwc3', '0755'),
    ('mesa_vendor_lib/libgallium_dri.so', 'runtime/lineage-23.2/hwc3-v022/libgallium_dri.so', '0644'),
)
# Ramdisk /init built from kernel/ct1105-sb/liveusb_preinit.c (v3: userdata loop direct I/O, 1 MiB USB
# read-ahead). Products up to 0.17 kept their parents' v2 binary, so the default and companion modes set it.
PREINIT_DIR = 'runtime/lineage-23.2/boot-ct1105-sb-bringup/bootopt-20261204-compiled-v3'
PREINIT_SOURCE_REL = 'hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/liveusb_preinit.c'


def copy_image(source, target):
    require(source.is_file() and not source.is_symlink(), f'Expected a regular image: {source}')
    if sys.platform == 'darwin':
        run(['cp', '-c', source, target])
    else:
        run(['cp', '--sparse=always', '--reflink=auto', source, target])


def apk_identity(apk, workspace):
    sdk = workspace / 'hardware/tooling/android/build36'
    java = '/opt/homebrew/opt/openjdk/bin/java' if sys.platform == 'darwin' else 'java'
    aapt = sdk / 'aapt2' if sys.platform == 'darwin' else 'aapt2'
    badging = run([aapt, 'dump', 'badging', apk])
    match = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging, re.M)
    require(match, f'Unreadable APK badging: {apk}')
    certs = run([java, '-jar', sdk / 'apksigner.jar', 'verify', '--print-certs', apk])
    signers = re.findall(r'^Signer #\d+ certificate SHA-256 digest: ([0-9a-f]+)$', certs, re.M)
    require(len(signers) == 1, f'Expected single APK signer: {apk}')
    return match[1], int(match[2]), match[3], signers[0]


def verify_apk(apk, base, workspace, check_source_version):
    pkg, code, version, signer = apk_identity(apk, workspace)
    require(pkg == base['package'] == PACKAGE, 'Unexpected launcher package')
    require(code > base['version_code'], 'Expected a newer launcher than the parent')
    if check_source_version:
        identity = ET.parse(TARGET / 'apps/HomePanelTV/AndroidManifest.xml').getroot()
        android = '{http://schemas.android.com/apk/res/android}'
        require((identity.get(android + 'versionCode'), identity.get(android + 'versionName')) ==
                (str(code), version), 'Default production APK does not match the current source version')
    require(signer == base['apk_certificate_sha256'], 'Unexpected APK signer')
    return code, version


def verify_companion_apk(apk, expected_pkg, manifest_rel, expected_signer, workspace):
    pkg, code, version, signer = apk_identity(apk, workspace)
    require(pkg == expected_pkg, f'Unexpected companion package {pkg} != {expected_pkg}')
    identity = ET.parse(TARGET / manifest_rel).getroot()
    android = '{http://schemas.android.com/apk/res/android}'
    require((identity.get(android + 'versionCode'), identity.get(android + 'versionName')) ==
            (str(code), version), f'Companion APK {apk.name} does not match {manifest_rel}')
    require(signer == expected_signer, f'Unexpected companion APK signer on {apk.name}')
    return code, version, signer


def readelf(path, workspace):
    reader = (workspace / 'hardware/tooling/android/android-ndk-r30/toolchains/llvm/prebuilt/'
              'darwin-x86_64/bin/llvm-readelf') if sys.platform == 'darwin' else 'readelf'
    return run([reader, '-hld', path])


def verify_arm32_elf(path, workspace):
    data = readelf(path, workspace)
    require(re.search(r'Class:\s+ELF32\b', data) and re.search(r'Machine:\s+ARM\s*$', data, re.M)
            and 'Requesting program interpreter: /system/bin/linker' in data,
            f'Expected an ARM32 Android executable: {path}')


def verify_static_aarch64_elf(path, workspace):
    data = readelf(path, workspace)
    require(re.search(r'Class:\s+ELF64\b', data) and re.search(r'Machine:\s+AArch64\s*$', data, re.M)
            and re.search(r'Type:\s+EXEC\b', data) and not re.search(r'^\s*(INTERP|DYNAMIC)\s', data, re.M),
            f'Expected a static AArch64 executable: {path}')


def aapt_xml(aapt, apk, name):
    """Read aapt2's compiled XML tree, retaining element order and scalar values."""
    stack = []
    for line in run([aapt, 'dump', 'xmltree', '--file', name, apk]).splitlines():
        match = re.fullmatch(r'( *)E: ([\w.-]+) \(line=\d+\)', line)
        if match:
            depth, tag = len(match[1]), match[2]
            while stack and stack[-1][0] >= depth:
                stack.pop()
            if stack:
                node = ET.SubElement(stack[-1][1], tag)
            else:
                root = node = ET.Element(tag)
            stack.append((depth, node))
        elif line.lstrip().startswith('A: '):
            attr, value = line.strip()[3:].split('=', 1)
            key = re.sub(r'\(0x[0-9a-f]+\)$', '', attr).rsplit(':', 1)[-1]
            node.set(key, value.split(' (Raw: ', 1)[0].strip('"'))
    return root


def global_keys(root):
    require(root.tag == 'global_keys' and root.attrib == {'version': '1'} and
            all(child.tag == 'key' and not len(child) for child in root), 'Unexpected global keys format')
    return [child.attrib for child in root]


def verify_remote_keys(inherited, compiled, source):
    expected = [key.copy() for key in inherited]
    codes = {'KEYCODE_DVR', 'KEYCODE_GUIDE', 'KEYCODE_TV', 'KEYCODE_TV_INPUT', 'KEYCODE_PAIRING'}
    require(len(expected) == len(codes) and {key.get('keyCode') for key in expected} == codes,
            'Expected the five stock TV global keys in the parent overlay')
    pairing = next(key for key in expected if key['keyCode'] == 'KEYCODE_PAIRING')
    require(pairing.get('dispatchWhenNonInteractive') == 'true' and
            pairing.get('component') == 'com.android.tv.settings/.GlobalKeyReceiver',
            'Unexpected parent pairing key policy')
    pairing['dispatchWhenNonInteractive'] = 'false'
    expected.append({'keyCode': 'KEYCODE_MACRO_4', 'component': PACKAGE + '/.GenieKeyReceiver',
                     'dispatchWhenNonInteractive': 'false'})
    require(compiled == source == expected, 'Remote overlay changes an unexpected TV global key or wake policy')


def verify_remote_profile(work, workspace, data_seed):
    aapt = workspace / 'hardware/tooling/android/build36/aapt2' if sys.platform == 'darwin' else 'aapt2'
    java = '/opt/homebrew/opt/openjdk/bin/java' if sys.platform == 'darwin' else 'java'
    signer = workspace / 'hardware/tooling/android/build36/apksigner.jar'
    apk, tv = work / 'Ct1105RemoteKeyOverlay.apk', work / 'TvFrameworkOverlay.apk'
    for signed, priority in ((tv, '0'), (apk, '1')):
        certs = run([java, '-jar', signer, 'verify', '--print-certs', signed])
        require(re.findall(r'^Signer #\d+ certificate SHA-256 digest: ([0-9a-f]+)$', certs, re.M)
                == [PLATFORM_CERT], f'Expected CT1105 platform signer: {signed.name}')
        manifest = aapt_xml(aapt, signed, 'AndroidManifest.xml')
        overlay = manifest.find('overlay')
        require(overlay is not None and overlay.get('targetPackage') == 'android' and
                overlay.get('priority') == priority and overlay.get('isStatic') == 'true',
                f'Unexpected framework overlay priority or mode: {signed.name}')
    require(manifest.get('package') == 'org.ct1105.remotekeys.overlay', 'Expected product remote overlay')
    resources = run([aapt, 'dump', 'resources', apk])
    require(re.findall(r'^\s*resource 0x[0-9a-f]+ (\S+)', resources, re.M) == ['xml/global_keys'],
            'Remote overlay must contain only the global key map')
    compiled = global_keys(aapt_xml(aapt, apk, 'res/xml/global_keys.xml'))
    inherited = global_keys(aapt_xml(aapt, tv, 'res/xml/global_keys.xml'))
    source = TARGET / 'apps/Ct1105RemoteKeyOverlay/res/xml/global_keys.xml'
    verify_remote_keys(inherited, compiled, global_keys(ET.parse(source).getroot()))
    launcher = aapt_xml(aapt, work / 'HomePanelTV.apk', 'AndroidManifest.xml')
    require(any(node.get('name') in ('.GenieKeyReceiver', PACKAGE + '.GenieKeyReceiver')
                and node.get('exported') == 'true'
                and node.find("intent-filter/action[@name='android.intent.action.GLOBAL_BUTTON']") is not None
                for node in launcher.findall('application/receiver')), 'Missing remote receiver in signed launcher')
    verify_remote_layout(data_seed, work / 'kt_ir.kl')


def verify_remote_layout(data_seed, layout):
    def bindings(path):
        return [line.split('#', 1)[0].split() for line in path.read_text().splitlines()
                if line.split('#', 1)[0].strip()]
    accepted = bindings(layout)
    parent = bindings(data_seed)
    aliases = {'102': 'ASSIST', '582': 'ASSIST', '428': 'ASSIST', '116': 'POWER', '142': 'POWER'}
    for scan, original in aliases.items():
        require([row for row in parent if row[:2] == ['key', scan]] == [['key', scan, original, 'WAKE']],
                f'Unexpected parent IR mapping for scan {scan}')
    expected = [['key', row[1], 'MACRO_4', 'WAKE'] if row[0] == 'key' and row[1] in aliases
                else row for row in parent]
    require(accepted == expected, 'Unexpected changes to the device IR mapping')


def compiled_preinit(workspace):
    """Return the compiled preinit after checking it was built from the current source."""
    compiled = workspace / PREINIT_DIR
    report = json.loads((compiled / 'build-report.json').read_text())
    binary = compiled / 'liveusb_preinit'
    require(report['source_inputs'].get(PREINIT_SOURCE_REL) == sha(workspace / PREINIT_SOURCE_REL),
            'Compiled preinit does not match the current liveusb_preinit.c')
    require(report['liveusb_preinit']['sha256'] == sha(binary), 'Compiled preinit differs from its build report')
    return binary


ATH10K_HW = 'ath10k/QCA6174/hw3.0'
ATH10K_FILES = ('board-2.bin', 'board.bin', 'firmware-6.bin')
REGDB_FILES = ('regulatory.db', 'regulatory.db.p7s')


def synthesize_ct1105_board2(board_bin: bytes) -> bytes:
    """Build a compact QCA-ATH10K-BOARD TLV bundle matching CT1105-SB PCIe QCA6174A (sub=0000:0000)."""
    def tlv(tag: int, payload: bytes) -> bytes:
        padded = payload + b'\x00' * ((4 - len(payload) % 4) % 4)
        return struct.pack('<II', tag, len(payload)) + padded

    names = [b'bus=pci,vendor=168c,device=003e,subsystem-vendor=0000,subsystem-device=0000']
    names.extend(f'bus=pci,bmi-chip-id=0,bmi-board-id={bid}'.encode('ascii') for bid in range(32))
    entry_payload = b''.join(tlv(0, n) for n in names) + tlv(1, board_bin)
    return b'QCA-ATH10K-BOARD\x00\x00\x00\x00' + tlv(0, entry_payload)


def read_wifi_firmware(work, verified_userdata, workspace=ROOT):
    # board.bin contains the product's radio calibration; synthesize a compact board-2.bin for sub=0000:0000
    # so ath10k_pci succeeds on the first early-boot probe without board-2.bin mismatch or >32 MiB bloat.
    firmware = {}
    for name in ('board.bin', 'firmware-6.bin'):
        target = work / ('early-wifi-' + name)
        run([tool('debugfs'), '-R', f'dump /local/tmp/firmware/{ATH10K_HW}/{name} {target.name}',
             verified_userdata], cwd=work)
        require(target.is_file() and target.stat().st_size > 0, f'Missing product radio firmware: {name}')
        firmware[name] = target.read_bytes()
    firmware['board-2.bin'] = synthesize_ct1105_board2(firmware['board.bin'])
    reg_dir = workspace / 'runtime/lineage-23.2/boot-ct1105-sb-bringup/wifi-hal-20261130/firmware'
    if all((reg_dir / n).is_file() for n in REGDB_FILES):
        for n in REGDB_FILES:
            firmware[n] = (reg_dir / n).read_bytes()
    return firmware


def stage_wifi_entries(entries, bodies, firmware):
    require(set(ATH10K_FILES) <= set(firmware), 'Incomplete early radio firmware')
    members = {name: fields for name, fields, _ in entries}
    inode = max(fields[0] for fields in members.values())
    prefix = 'lib/firmware/' + ATH10K_HW
    paths = [(str(p), stat.S_IFDIR | 0o755) for p in reversed(Path(prefix).parents) if str(p) != '.']
    paths.append((prefix, stat.S_IFDIR | 0o755))
    for name in ATH10K_FILES:
        path = prefix + '/' + name
        paths.append((path, stat.S_IFREG | 0o644))
        bodies[path] = firmware[name]
    for name in REGDB_FILES:
        if name in firmware:
            path = 'lib/firmware/' + name
            paths.append((path, stat.S_IFREG | 0o644))
            bodies[path] = firmware[name]
    for path, mode in paths:
        if path in members:
            require(stat.S_IFMT(members[path][1]) == stat.S_IFMT(mode), f'Unexpected CPIO member type: {path}')
            continue
        inode += 1
        fields = [inode, mode, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(path.encode()) + 1, 0]
        entries.insert(-1, (path, fields, b''))


def update_ramdisk(base, output, variant, payloads, preinit=None, *, wifi_firmware=None, extra_cpio_files=None):
    name = variant['output_file']
    source = base / name
    require(source.is_file() and source.name == name and sha(source) == variant['output_ramdisk_sha256'],
            f'Invalid parent ramdisk: {name}')
    raw = source.read_bytes()
    entries, config = split_ramdisk(raw)
    bodies = {'ct1105_boot_sync/' + key: path.read_bytes() for key, path in payloads.items()}
    if preinit is not None:
        bodies['init'] = preinit.read_bytes()
    require(bodies.keys() <= {n for n, _, _ in entries}, 'Missing boot-sync entries')
    if extra_cpio_files:
        existing_names = {n for n, _, _ in entries}
        inode = max(fields[0] for _, fields, _ in entries)
        for path, data in extra_cpio_files.items():
            if path not in existing_names:
                inode += 1
                fields = [inode, stat.S_IFREG | 0o644, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(path.encode()) + 1, 0]
                entries.insert(-1, (path, fields, b''))
            bodies[path] = data
    if wifi_firmware is not None:
        stage_wifi_entries(entries, bodies, wifi_firmware)
    updated = [(n, fields, bodies.get(n, old)) for n, fields, old in entries]
    trailer = raw[-(20 + len(config)):]
    raw_cpio = write_cpio(updated)
    compressed = io.BytesIO()
    with gzip.GzipFile(fileobj=compressed, mode='wb', compresslevel=9, mtime=0) as gz:
        gz.write(raw_cpio)
    packed = compressed.getvalue()
    if len(packed) > 1_900_000 or raw[:4] == ZSTD_MAGIC:
        packed = zstd_compress(raw_cpio, level=19)
        result = packed.ljust(align(len(packed)), b'\0') + trailer
    else:
        result = packed.ljust(max(len(raw) - len(trailer), align(len(packed))), b'\0') + trailer
    path = output / name
    path.write_bytes(result)
    shutil.copymode(source, path)
    verified, cfg = split_ramdisk(result)
    require(cfg == config and len(entries) == len(verified), 'Bootconfig or CPIO count changed')
    changes = []
    for (n, fields, old), (n2, actual, body) in zip(entries, verified):
        expected = fields.copy()
        expected[6] = len(body)
        require(n == n2 and actual == expected and body == bodies.get(n, old), f'Unexpected CPIO change: {n}')
        if old != body:
            changes.append(n)
    inits = [body for n, _, body in verified if n == 'init']
    require(len(inits) == 1, f'Expected one /init in {name}')
    variant.update(parent_ramdisk_sha256=variant['output_ramdisk_sha256'], output_ramdisk_sha256=sha(path),
                   output_ramdisk_bytes=len(result), members_verified=len(verified), changed_files=sorted(changes),
                   updated_startup_scripts=sorted(n for n in changes if n.endswith('.sh')),
                   preinit_sha256=hashlib.sha256(inits[0]).hexdigest())


def update_userdata(work, base, stage, receipt, payloads, epoch, *, preserve_inode_times=False, new_members=()):
    data = work / 'userdata.ext4.img'
    parent = receipt['userdata_image']
    source = base / parent['file']
    copy_image(source, work / 'userdata.base.img')
    require(sha(work / 'userdata.base.img') == parent['sha256'], 'Parent userdata digest mismatch')
    copy_image(work / 'userdata.base.img', data)
    os.environ['E2FSPROGS_FAKE_TIME'] = str(epoch)
    debugfs = tool('debugfs')
    commands = [f'set_current_time {epoch}']
    changes = []
    created_dirs = set()
    saved_dir_times = {}
    new_member_set = set(new_members)
    if new_members:
        cand_dirs = {'local/tmp'}
        for rel_m in new_member_set:
            for pdir in Path('local/tmp/' + rel_m).parents:
                pstr = str(pdir)
                if pstr not in ('.', 'local'):
                    cand_dirs.add(pstr)
        for dstr in sorted(cand_dirs):
            proc = subprocess.run([str(debugfs), '-R', f'stat /{dstr}', str(data)],
                                  cwd=work, capture_output=True, text=True)
            if proc.returncode == 0 and 'Type: directory' in proc.stdout:
                t_entries = re.findall(r'^\s*(atime|mtime|ctime|crtime): 0x([0-9a-f]+):([0-9a-f]+)',
                                       proc.stdout, re.M)
                if len(t_entries) == 4:
                    saved_dir_times[dstr] = {f: (int(s, 16), int(e, 16)) for f, s, e in t_entries}
                    created_dirs.add(dstr)
    for i, row in enumerate(receipt['userdata']):
        target = row['android_target']
        member = target.removeprefix('/data/')
        require(target == '/data/' + member and row['staged_file'] == 'userdata/' + member
                and re.fullmatch(r'local/tmp/[a-zA-Z0-9_./-]+', member) and '..' not in Path(member).parts,
                f'Invalid userdata path: {target}')
        staged = stage / row['staged_file']
        require(sha(staged) == row['sha256'], f'Parent payload mismatch: {target}')
        rel_name = member.removeprefix('local/tmp/')
        is_new = rel_name in new_member_set
        replacement = payloads.get(rel_name)
        if not is_new and (replacement is None or sha(replacement) == row['sha256']):
            continue
        if not is_new:
            old = work / f'old-{i}'
            run([debugfs, '-R', f'dump /{member} {old.name}', data], cwd=work)
            require(sha(old) == row['sha256'], f'Parent ext4 payload mismatch: {member}')
        else:
            for pdir in reversed(Path(member).parents):
                pstr = str(pdir)
                if pstr in ('.', 'local', 'local/tmp') or pstr in created_dirs:
                    continue
                created_dirs.add(pstr)
                commands.extend([f'mkdir /{pstr}', f'set_inode_field /{pstr} mode 040755',
                                 f'set_inode_field /{pstr} uid 0', f'set_inode_field /{pstr} gid 0'])
                for field in ('atime', 'mtime', 'ctime', 'crtime'):
                    commands.extend([f'set_inode_field /{pstr} {field} @{epoch}',
                                     f'set_inode_field /{pstr} {field}_extra 0'])
        tmp = work / f'payload-{i}'
        shutil.copyfile(replacement, tmp)
        shutil.copyfile(replacement, staged)
        os.utime(tmp, (epoch, epoch))
        mode = row['mode']
        require(mode in ('0644', '0755'), f'Unexpected mode: {member}')
        exists_in_ext4 = not is_new
        if is_new:
            st_proc = subprocess.run([str(debugfs), '-R', f'stat /{member}', str(data)],
                                     cwd=work, capture_output=True, text=True)
            if st_proc.returncode == 0 and 'Inode:' in st_proc.stdout:
                exists_in_ext4 = True
        if exists_in_ext4:
            commands.append(f'rm /{member}')
        commands.extend([f'write {tmp.name} /{member}', f'set_inode_field /{member} mode 010{mode}',
                         f'set_inode_field /{member} uid 0', f'set_inode_field /{member} gid 0'])
        times = {field: (epoch, 0) for field in ('atime', 'mtime', 'ctime', 'crtime')}
        if preserve_inode_times and exists_in_ext4:
            original = run([debugfs, '-R', f'stat /{member}', data], cwd=work)
            entries = re.findall(r'^\s*(atime|mtime|ctime|crtime): 0x([0-9a-f]+):([0-9a-f]+)', original, re.M)
            require({field for field, _, _ in entries} == times.keys(), f'Missing inode times: {member}')
            times = {field: (int(sec, 16), int(extra, 16)) for field, sec, extra in entries}
        for field, (sec, extra) in times.items():
            commands.extend([f'set_inode_field /{member} {field} @{sec}',
                             f'set_inode_field /{member} {field}_extra {extra}'])
        changes.append(member)
        row['sha256'] = sha(staged)
    for dstr, dtimes in saved_dir_times.items():
        for field, (sec, extra) in dtimes.items():
            commands.extend([f'set_inode_field /{dstr} {field} @{sec}',
                             f'set_inode_field /{dstr} {field}_extra {extra}'])
    require(set(payloads) <= {row['android_target'].removeprefix('/data/local/tmp/') for row in receipt['userdata']},
            'Missing required parent userdata payload')
    cmdfile = work / 'ext4.commands'
    cmdfile.write_text('\n'.join(commands) + '\n')
    run([debugfs, '-w', '-f', cmdfile, data], cwd=work)
    for i, row in enumerate(receipt['userdata']):
        member = row['android_target'].removeprefix('/data/')
        dumped = work / f'check-{i}'
        run([debugfs, '-R', f'dump /{member} {dumped.name}', data], cwd=work)
        require(sha(dumped) == row['sha256'], f'Ext4 payload mismatch: {member}')
    fsck = run([tool('e2fsck'), '-fn', data])
    parent.update(file=data.name, base_sha256=parent['sha256'], sha256=sha(data), bytes=data.stat().st_size,
                  payloads_read_back=len(receipt['userdata']), fsck=fsck.strip(),
                  comparison={'changed_files': ['/' + n for n in changes], 'metadata_changes': 0})
    return changes


# The approved 6.12.96 board release pairs the tested driver and CLI with BOTH
# display DTBs. Exact input identities prevent pairing a PCM-only/older image
# with the amplifier profile or swapping default and Panfrost device trees.
SPEAKER_RELEASE = {
    'Image': '124b49c3f18529d518da34934b253d4b575633d1eee9fdf859065e6f6c7141f8',
    'Image.gz': '83019cd9ef7b868e7f091c33dbef81198538a3663d654c5484719aba98a49436',
    'System.map': '33201cfd035161bd6b1c215b44335b140f0590e953210a115faac63c70823ff8',
    'config': '552ed90df77e113a65f727825b3697fddbcc52e46c3c1fa8775b67d99acca7f9',
    'hi3798cv200-ct1105-sb-v7-usb2hs-speaker.dtb': '5e38f39b24d085c836206febd942afdc28504dba63370abacb45ab2a8f059975',
    'hi3798cv200-ct1105-sb-v7-panfrost-usb2hs-speaker.dtb': 'c9c7b303229ed4fbe5f9f8d55ba264ab7fde7026b061855fba3c12380a37b8fb',
    'ct1105_amp_ctl': 'bd334f7cb37c5193dd5a0e961de76dd035f39f0a25119fe958cbbed9180f2389',
}


def install_speaker_kernel(source, stage, work, receipt):
    expected = {'kernel/' + n.replace('-speaker.dtb', '.dtb') for n in SPEAKER_RELEASE if n != 'ct1105_amp_ctl'}
    require(set(receipt['kernel']) == expected, 'Unexpected parent kernel component names')
    (stage / 'kernel').mkdir()
    for name, digest in SPEAKER_RELEASE.items():
        origin = source / name
        require(origin.is_file() and not origin.is_symlink(), f'Missing speaker component: {name}')
        key = 'kernel/' + name.replace('-speaker.dtb', '.dtb')
        dest = work / name if name == 'ct1105_amp_ctl' else stage / key
        shutil.copyfile(origin, dest)
        require(sha(dest) == digest, f'Unverified speaker component: {name}')
        if name != 'ct1105_amp_ctl':
            receipt['kernel'][key] = digest


def build_speaker_product(base, dest, workspace, source, epoch, launcher_source=None):
    receipt_path = base / 'VERIFICATION.json'
    receipt = json.loads(receipt_path.read_text())
    work_parent = workspace / 'runtime/lineage-23.2/host/abi-linux-run02/work' if sys.platform == 'darwin' else dest.parent
    with tempfile.TemporaryDirectory(prefix='.speaker-images-', dir=work_parent) as scratch, \
         tempfile.TemporaryDirectory(prefix='.speaker-out-', dir=dest.parent) as temporary:
        work, stage = Path(scratch), Path(temporary) / 'candidate'
        stage.mkdir()
        for key, digest in receipt['kernel'].items():
            require(sha(base / key) == digest, f'Parent kernel mismatch: {key}')
        install_speaker_kernel(source, stage, work, receipt)
        system = receipt['verified_system_image']
        preserved = [(system['path'], system['sha256'])]
        preserved.extend((v['output_file'], v['output_ramdisk_sha256']) for v in receipt['variants'])
        require({v['variant'] for v in receipt['variants']} == {'default', 'panfrost'},
                'Expected default and Panfrost Android ramdisks')
        for name, digest in preserved:
            require(Path(name).name == name, f'Unexpected Android image name: {name}')
            copy_image(base / name, stage / name)
            require(sha(stage / name) == digest, f'Parent Android image mismatch: {name}')
        shutil.copytree(base / 'userdata', stage / 'userdata')
        cli = 'ct1105_amp_ctl'
        changes = update_userdata(work, base, stage, receipt, {cli: work / cli}, epoch)
        helper = HERE / 'homepanel_image_tree.py'
        shutil.copyfile(helper, work / helper.name)
        guest, launch = work, []
        if sys.platform == 'darwin':
            guest = Path('/work') / work.name
            launch = ['env', 'LIMA_HOME=' + str(workspace / 'runtime/abi-linux/l'),
                      workspace / 'hardware/tooling/lima/bin/limactl', 'shell', 'abi', '--']
        run([*launch, 'sudo', '-n', 'unshare', '-m', '--propagation', 'private', 'python3',
             guest / helper.name, 'verify-data', guest, *changes])
        copy_image(work / 'userdata.ext4.img', stage / 'userdata.ext4.img')
        require(sha(stage / 'userdata.ext4.img') == receipt['userdata_image']['sha256'], 'Final ext4 copy mismatch')
        driver_root = 'hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/drivers/'
        receipt['kernel_build_inputs'] = {
            driver_root + 'snd_ct1105_aiao.c': 'e82b3d02502b5da27169abd4b401a72006540481c6835ab9ed4e9cf8d030756a',
            driver_root + 'drm_ct1105_vdp.c': '698731208b4e64961e8f93205486922fe24ec64b27a564c1e93b97e8ac5d9477',
            driver_root + 'hisi_ct1105_vdec.c': '7d8c2cf2428fb1a6a2c7ca368795f4f13017e0623bd36b1027b3c3a168cd141e',
        }
        system['base_sha256'] = system['sha256']
        system['comparison'] = {'changed_files': [], 'metadata_changes': 0, 'identical_parent_image': True}
        for variant in receipt['variants']:
            variant.update(parent_ramdisk_sha256=variant['output_ramdisk_sha256'],
                           changed_files=[], updated_startup_scripts=[])
        receipt.pop('build_log', None)
        previous = receipt['extra_inputs'][cli]['sha256']
        receipt['extra_inputs'][cli] = {'source': str(source / cli), 'sha256': SPEAKER_RELEASE[cli],
                                         'previous_sha256': previous}
        receipt['speaker_profile'] = 'kaonmedia,ct1105-sb-analog-speaker'
        receipt['parent_candidate'] = {'name': base.name, 'receipt_sha256': sha(receipt_path)}
        receipt['hardware_boot_verified'] = False
        receipt['reproduction'] = {'entry_point': str(Path(__file__).resolve().relative_to(ROOT)),
                                   'entry_sha256': sha(Path(__file__)), 'speaker_kernel': str(source),
                                   'base_candidate': str(base),
                                   'tree_helper_sha256': sha(helper), 'timestamp_epoch': epoch}
        if launcher_source:
            original_base, source_apk = launcher_source
            receipt['parent_candidate'] = {'name': original_base.name,
                                           'receipt_sha256': sha(original_base / 'VERIFICATION.json')}
            receipt['reproduction'].update(base_candidate=str(original_base), source_apk=str(source_apk),
                                           source_apk_sha256=sha(source_apk))
        (stage / 'VERIFICATION.json').write_text(json.dumps(receipt, indent=2) + '\n')
        require(not dest.exists(), 'Output appeared during assembly')
        stage.rename(dest)
    print(dest)


def build(args):
    base, dest = args.base.resolve(), args.output.resolve()
    require(base.is_dir() and not dest.exists() and dest.parent.is_dir() and base not in dest.parents,
            'Choose a new output directory outside the input candidate')
    workspace = args.workspace.resolve()
    if getattr(args, 'speaker_kernel', None):
        if args.apk or getattr(args, 'sync_companion_apps', False) or getattr(args, 'remote_overlay', None):
            with tempfile.TemporaryDirectory(prefix='.launcher-base-', dir=dest.parent) as temporary:
                launcher_base = Path(temporary) / 'launcher'
                launcher = argparse.Namespace(**vars(args))
                launcher.speaker_kernel, launcher.output = None, launcher_base
                build(launcher)
                build_speaker_product(launcher_base, dest, workspace, args.speaker_kernel.resolve(),
                                      args.epoch, (base, args.apk.resolve() if args.apk else
                                                  workspace / 'runtime/lineage-23.2/apps/HomePanelTV-system.apk'))
        else:
            build_speaker_product(base, dest, workspace, args.speaker_kernel.resolve(), args.epoch)
        return
    apk = args.apk.resolve() if args.apk else workspace / 'runtime/lineage-23.2/apps/HomePanelTV-system.apk'
    receipt_path = base / 'VERIFICATION.json'
    receipt = json.loads(receipt_path.read_text())
    epoch = args.epoch
    sb = TARGET / 'kernel/ct1105-sb'
    sources = {'HomePanelTV.apk': apk, 'display_prepare.sh': sb / 'display_v7_prepare.sh',
               'voice_boot.sh': sb / 'voice_boot.sh'}
    remote = getattr(args, 'remote_overlay', None)
    sync_companions = bool(getattr(args, 'sync_companion_apps', False))
    require(not (remote and sync_companions), 'Cannot combine --remote-overlay with --sync-companion-apps')
    companion_specs = {}
    if remote:
        key_source = TARGET / 'device/kaon/ct1105_sb_android16/hw/hix5hd2-ir.kl'
        sources = {'HomePanelTV.apk': apk, 'kt_ir.kl': key_source}
    elif sync_companions:
        companion_specs = {
            'HomeBrowserTV.apk': (
                workspace / 'runtime/lineage-23.2/apps/HomeBrowserTV/HomeBrowserTV-system.apk',
                'org.ct1105.homebrowser.tv', 'apps/HomeBrowserTV/AndroidManifest.xml', '0644', True,
            ),
            'RemoteHangulIME.apk': (
                workspace / 'runtime/lineage-23.2/apps/RemoteHangulIME/RemoteHangulIME-system.apk',
                'org.ct1105.input.tv', 'apps/RemoteHangulIME/AndroidManifest.xml', '0644', True,
            ),
            'Ct1105TvSettingsOverlay.apk': (
                workspace / 'runtime/lineage-23.2/apps/TvSettingsDietOverlay/Ct1105TvSettingsOverlay-system.apk',
                'org.ct1105.tvsettings.overlay', 'apps/TvSettingsDietOverlay/AndroidManifest.xml', '0644', True,
            ),
            'VoiceServiceTV.apk': (
                workspace / 'runtime/lineage-23.2/apps/VoiceServiceTV/VoiceServiceTV.apk',
                'org.ct1105.voice.tv', 'apps/VoiceServiceTV/AndroidManifest.xml', '0644', False,
            ),
        }
        for name, (src_path, *_rest) in companion_specs.items():
            sources[name] = src_path
        sources['bt_hci'] = workspace / 'runtime/lineage-23.2/boot-ct1105-sb-bringup/bt-hal-20261130/bt_hci'
        sources['ct1105_whisperd'] = workspace / VOICE_ENGINE
        sources['ct1105_cx20921_ctl'] = workspace / CX20921_CTL
        sources['audio_hal'] = workspace / AUDIO_HAL
        if (workspace / 'runtime/lineage-23.2/hwc3-v022/hwc3').is_file():
            sources['hwc3'] = workspace / 'runtime/lineage-23.2/hwc3-v022/hwc3'
        if (workspace / 'runtime/lineage-23.2/boot-ct1105-sb-bringup/v7-hal-20261130/c2_hal').is_file():
            sources['c2_hal'] = workspace / 'runtime/lineage-23.2/boot-ct1105-sb-bringup/v7-hal-20261130/c2_hal'
        if (sb / 'tools/media_codecs_v7.xml').is_file():
            sources['media_codecs.xml'] = sb / 'tools/media_codecs_v7.xml'
            sources['vendor_etc/media_codecs.xml'] = sb / 'tools/media_codecs_v7.xml'
        for dst_rel, ws_rel, _mode in GRAPHICS_MEDIA_UPGRADES:
            if (workspace / ws_rel).is_file():
                sources[dst_rel] = workspace / ws_rel
        media_bundle_root = workspace / MEDIA_BUNDLE_DIR
        if media_bundle_root.is_dir():
            for dst_rel, src_rel, _mode in MEDIA_BUNDLE_FILES:
                sources[dst_rel] = media_bundle_root / src_rel
    work_parent = workspace / 'runtime/lineage-23.2/host/abi-linux-run02/work' if sys.platform == 'darwin' else dest.parent
    with tempfile.TemporaryDirectory(prefix='.homepanel-images-', dir=work_parent) as scratch, \
         tempfile.TemporaryDirectory(prefix='.homepanel-out-', dir=dest.parent) as stage_dir:
        work, stage = Path(scratch), Path(stage_dir) / 'candidate'
        stage.mkdir()
        # All images use one snapshot, including the bytes examined by apksigner.
        payloads = {name: work / name for name in sources}
        for name, source in sources.items():
            payloads[name].parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, payloads[name])
        if remote:
            shutil.copyfile(remote, work / 'Ct1105RemoteKeyOverlay.apk')
        code, version = verify_apk(payloads['HomePanelTV.apk'], receipt, workspace, args.apk is None)
        # Checked before the image work so a preinit build report older than its source fails early.
        preinit = None if remote else compiled_preinit(workspace)
        companion_meta = {}
        parent_ext4_seeds = {}
        if sync_companions:
            parent_data_img = base / receipt['userdata_image']['file']
            existing_staged = {row['android_target'].removeprefix('/data/local/tmp/') for row in receipt['userdata']}
            for name, mode in (('VoiceServiceTV.apk', '0644'), *COMPANION_BINARIES):
                if name not in existing_staged:
                    stat_txt = run([tool('debugfs'), '-R', f'stat /local/tmp/{name}', parent_data_img])
                    require(f'Type: regular    Mode:  {mode}' in stat_txt and
                            re.search(r'User:\s+0\s+Group:\s+0', stat_txt),
                            f'Unexpected parent ext4 inode for /local/tmp/{name}')
                seed = work / ('parent-seed-' + name)
                run([tool('debugfs'), '-R', f'dump /local/tmp/{name} {seed.name}', parent_data_img], cwd=work)
                parent_ext4_seeds[name] = (seed, mode)
            _, _, _, parent_voice_signer = apk_identity(parent_ext4_seeds['VoiceServiceTV.apk'][0], workspace)
            for name, (src_path, pkg_name, manifest_rel, _mode, use_product_signer) in companion_specs.items():
                expected_signer = receipt['apk_certificate_sha256'] if use_product_signer else parent_voice_signer
                c_code, c_ver, c_sig = verify_companion_apk(
                    payloads[name], pkg_name, manifest_rel, expected_signer, workspace)
                companion_meta[name] = (src_path, pkg_name, c_code, c_ver, c_sig)
            verify_arm32_elf(payloads['bt_hci'], workspace)
            verify_static_aarch64_elf(payloads['ct1105_whisperd'], workspace)
            verify_static_aarch64_elf(payloads['ct1105_cx20921_ctl'], workspace)
            verify_arm32_elf(payloads['audio_hal'], workspace)
        helper = HERE / 'homepanel_image_tree.py'
        shutil.copyfile(helper, work / helper.name)
        if sys.platform == 'darwin':
            vm = workspace / 'hardware/tooling/lima/bin/limactl'
            guest = Path('/work') / work.name
            launch = ['env', 'LIMA_HOME=' + str(workspace / 'runtime/abi-linux/l'), vm, 'shell', 'abi', '--']
            erofs = workspace / 'hardware/tooling/erofs-utils-1.8.3-macos'
        else:
            guest, launch, erofs = work, [], Path('')
        def tree(operation, changed=()):
            # Only regular input images are mounted, read-only, in a private VM/Linux namespace.
            return run([*launch, 'sudo', '-n', 'unshare', '-m', '--propagation', 'private', 'python3',
                        guest / helper.name, operation, guest, *changed])
        system = receipt['verified_system_image']
        original = (base / system['path']).resolve()
        copy_image(original, work / 'system.base.img')
        require(sha(work / 'system.base.img') == system['sha256'], 'Parent EROFS digest mismatch')
        shutil.copyfile(HERE.parent / 'device/kaon/ct1105_sb_android16/sepolicy/service_contexts', work / 'mapper-context')
        fstab_src = TARGET / 'device/kaon/ct1105_sb_android16/hw/fstab.bigfish_liveusb'
        if not remote and fstab_src.is_file():
            shutil.copyfile(fstab_src, work / 'fstab.bigfish_liveusb')
        preopt_dir = workspace / 'runtime/lineage-23.2/preopt-0.19'
        if sync_companions and preopt_dir.is_dir():
            for _erofs_path, member in PREOPT_SYSTEM_ARTIFACTS:
                if code > 19 and 'HomePanelTV.' in member:
                    continue
                fname = member.removeprefix('preopt-')
                if (preopt_dir / fname).is_file():
                    shutil.copyfile(preopt_dir / fname, work / member)
        original_apk_digest = tree('archive-remote' if remote else 'archive').strip()
        require(re.fullmatch('[0-9a-f]{64}', original_apk_digest), 'Invalid product launcher digest')
        if remote:
            verify_remote_profile(work, workspace, base / 'userdata/local/tmp/kt_ir.kl')
        with (work / 'system.base.img').open('rb') as stream:
            stream.seek(1024 + 48)
            fs_uuid = str(uuid.UUID(bytes=stream.read(16)))
        image = work / 'system.raw.img'
        env = os.environ.copy()
        env.pop('SOURCE_DATE_EPOCH', None)  # This option clamps file mtimes in erofs-utils.
        hints_file = TARGET / 'device/kaon/ct1105_sb_android16/erofs_compress_hints.txt'
        erofs_cmd = [str(erofs / 'mkfs.erofs'), '--quiet', '--tar=f', '-b4096', '-C4096', '-zlz4hc,9']
        if hints_file.is_file():
            erofs_cmd.append(f'--compress-hints={hints_file}')
        erofs_cmd.extend(['-T', str(epoch), '--mkfs-time', '--preserve-mtime', '-U', fs_uuid, image, work / 'product.tar'])
        subprocess.run(erofs_cmd, env=env, check=True)
        run([str(erofs / 'fsck.erofs'), '--extract', image])
        changed_system = [] if original_apk_digest == sha(payloads['HomePanelTV.apk']) else [PRODUCT_APK]
        if (work / 'vendor_service_contexts').exists():
            changed_system.append(VENDOR_CONTEXTS)
        if (work / 'base-erofs-fstab.bigfish_liveusb').exists() and (
                sha(work / 'base-erofs-fstab.bigfish_liveusb') != sha(work / 'fstab.bigfish_liveusb')):
            changed_system.append(VENDOR_FSTAB_LIVEUSB)
        if sync_companions:
            for erofs_path, member in COMPANION_SYSTEM_APKS:
                if sha(work / ('base-erofs-' + member)) != sha(payloads[member]):
                    changed_system.append(erofs_path)
            for erofs_path, member in PREOPT_SYSTEM_ARTIFACTS:
                if (work / ('base-erofs-' + member)).exists() and (
                        sha(work / ('base-erofs-' + member)) != sha(work / member)):
                    changed_system.append(erofs_path)
        if remote:
            changed_system.append(REMOTE_OVERLAY)
            if sha(work / 'base-vendor.kl') != sha(payloads['kt_ir.kl']):
                changed_system.append(KEYLAYOUT)
        tree('verify-system', changed_system)
        for name in ('kernel', 'userdata'):
            shutil.copytree(base / name, stage / name)
        for name, checksum in receipt['kernel'].items():
            require(sha(stage / name) == checksum, f'Parent kernel component mismatch: {name}')
        existing_staged = {row['android_target'].removeprefix('/data/local/tmp/') for row in receipt['userdata']}
        previous_userdata_digests = {
            row['android_target'].removeprefix('/data/local/tmp/'): row['sha256'] for row in receipt['userdata']
        }
        for name, (seed, mode) in parent_ext4_seeds.items():
            previous_userdata_digests[name] = sha(seed)
            if name not in existing_staged:
                staged_rel = 'userdata/local/tmp/' + name
                shutil.copyfile(seed, stage / staged_rel)
                (stage / staged_rel).chmod(int(mode, 8))
                receipt['userdata'].append(dict(staged_file=staged_rel, android_target='/data/local/tmp/' + name,
                                                mode=mode, sha256=sha(seed)))
        new_userdata_members = []
        if sync_companions:
            extra_staged_candidates = []
            if (workspace / MEDIA_BUNDLE_DIR).is_dir():
                extra_staged_candidates.extend((dst_rel, mode) for dst_rel, _src_rel, mode in MEDIA_BUNDLE_FILES)
            for dst_rel, ws_rel, mode in GRAPHICS_MEDIA_UPGRADES:
                if (workspace / ws_rel).is_file():
                    extra_staged_candidates.append((dst_rel, mode))
            for dst_rel, mode in extra_staged_candidates:
                if dst_rel not in existing_staged and dst_rel in payloads:
                    staged_rel = 'userdata/local/tmp/' + dst_rel
                    (stage / staged_rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(payloads[dst_rel], stage / staged_rel)
                    (stage / staged_rel).chmod(int(mode, 8))
                    receipt['userdata'].append(dict(staged_file=staged_rel,
                                                    android_target='/data/local/tmp/' + dst_rel,
                                                    mode=mode, sha256=sha(payloads[dst_rel])))
                    existing_staged.add(dst_rel)
                    new_userdata_members.append(dst_rel)
        changes = update_userdata(work, base, stage, receipt, payloads, epoch,
                                  preserve_inode_times=bool(remote or sync_companions),
                                  new_members=new_userdata_members)
        wifi_firmware = read_wifi_firmware(work, work / 'userdata.ext4.img', workspace)
        extra_cpio = None
        if not remote:
            fstab_raw = fstab_src.read_bytes()
            extra_cpio = {
                'adb_debug.prop': (
                    b'ro.adb.secure=1\n'
                    b'ro.debuggable=1\n'
                    b'ro.force.debuggable=1\n'
                    b'persist.sys.disable_rescue=true\n'
                ),
                'system/etc/fstab.bigfish': fstab_raw,
                'system/etc/fstab.bigfish_liveusb': fstab_raw,
            }
            adb_pubkey_path = getattr(args, 'adb_pubkey', None)
            if not adb_pubkey_path and os.environ.get('CT1105_ADB_PUBKEY'):
                adb_pubkey_path = Path(os.environ['CT1105_ADB_PUBKEY'])
            if adb_pubkey_path:
                adb_pubkey_raw = Path(adb_pubkey_path).resolve().read_bytes().strip()
                if adb_pubkey_raw:
                    extra_cpio['adb_keys'] = adb_pubkey_raw + b'\n'
        boot_keys = {'HomePanelTV.apk', 'VoiceServiceTV.apk', 'display_prepare.sh', 'voice_boot.sh',
                     'ct1105_cx20921_ctl'}
        for variant in receipt['variants']:
            boot_payloads = ({'HomePanelTV.apk': payloads['HomePanelTV.apk']} if remote
                             else {k: v for k, v in payloads.items() if k in boot_keys})
            update_ramdisk(base, stage, variant, boot_payloads, preinit,
                           wifi_firmware=wifi_firmware, extra_cpio_files=extra_cpio)
        tree('verify-data', changes)
        copy_image(image, stage / image.name)
        copy_image(work / 'userdata.ext4.img', stage / 'userdata.ext4.img')
        receipt['verified_system_image'] = {'path': image.name, 'sha256': sha(image), 'bytes': image.stat().st_size,
            'base_sha256': system['sha256'], 'product_wake_mask': system['product_wake_mask'],
            'comparison': {'metadata_changes': 0, 'changed_files': ['/' + p for p in changed_system],
                           'fsck_erofs_full_extract': True}}
        receipt.update(version_code=code, version_name=version, hardware_boot_verified=False,
                       parent_candidate={'name': base.name, 'receipt_sha256': sha(receipt_path)})
        receipt.pop('production_homepanel_apk', None)
        if apk.is_relative_to(workspace):
            receipt['production_homepanel_apk'] = str(apk.relative_to(workspace))
        receipt['reproduction'] = {'entry_point': str(Path(__file__).resolve().relative_to(ROOT)),
            'entry_sha256': sha(Path(__file__)), 'tree_helper_sha256': sha(helper),
            'source_apk_sha256': sha(payloads['HomePanelTV.apk']),
            'sync_companion_apps': sync_companions,
            'timestamp_epoch': epoch}
        if sync_companions:
            for name, (src_path, pkg_name, c_code, c_ver, c_sig) in companion_meta.items():
                src_label = str(src_path.relative_to(workspace)) if src_path.is_relative_to(workspace) else str(src_path)
                receipt['extra_inputs'][name] = {
                    'source': src_label, 'source_relative_to': 'workspace',
                    'sha256': sha(payloads[name]), 'previous_sha256': previous_userdata_digests[name],
                    'package': pkg_name, 'version_code': c_code, 'version_name': c_ver,
                    'certificate_sha256': c_sig,
                }
            for name, _mode in COMPANION_BINARIES:
                bin_src = sources[name]
                bin_label = str(bin_src.relative_to(workspace)) if bin_src.is_relative_to(workspace) else str(bin_src)
                receipt['extra_inputs'][name] = {
                    'source': bin_label, 'source_relative_to': 'workspace',
                    'sha256': sha(payloads[name]), 'previous_sha256': previous_userdata_digests[name],
                }
        if remote:
            receipt['remote_profile'] = {'overlay': '/' + REMOTE_OVERLAY, 'overlay_sha256': sha(work / 'Ct1105RemoteKeyOverlay.apk'),
                                        'certificate_sha256': PLATFORM_CERT, 'keylayout_sha256': sha(payloads['kt_ir.kl']),
                                        'global_keys_source_sha256': sha(TARGET / 'apps/Ct1105RemoteKeyOverlay/res/xml/global_keys.xml')}
            receipt['extra_inputs']['kt_ir.kl'] = {'source': str(key_source.relative_to(ROOT)), 'sha256': sha(payloads['kt_ir.kl'])}
        (stage / 'VERIFICATION.json').write_text(json.dumps(receipt, indent=2) + '\n')
        require(not dest.exists(), 'Output appeared during assembly')
        stage.rename(dest)
    print(dest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--apk', type=Path)
    parser.add_argument('--sync-companion-apps', action='store_true',
                        help='Also update HomeBrowserTV, RemoteHangulIME, Ct1105TvSettingsOverlay, VoiceServiceTV, '
                             'bt_hci and ct1105_whisperd')
    parser.add_argument('--remote-overlay', type=Path, metavar='APK',
                        help='Select the product remote-key overlay and matching device IR mapping')
    parser.add_argument('--speaker-kernel', type=Path, metavar='DIR',
                        help='Select the reviewed internal-speaker kernel/DTBs and matching CLI')
    parser.add_argument('--adb-pubkey', type=Path, metavar='PUBKEY',
                        help='Optional developer adbkey.pub to authorize in ramdisk adb_keys')
    parser.add_argument('--workspace', type=Path, default=ROOT)
    parser.add_argument('--epoch', type=int, default=1796169600, help='Fixed filesystem creation time')
    build(parser.parse_args())
