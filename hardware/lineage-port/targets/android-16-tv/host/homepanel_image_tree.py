"""Linux read-only mount operations used by build_homepanel_product.py."""
import argparse
import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path


PRODUCT_APK = 'system/product/app/HomePanelTV/HomePanelTV.apk'
BROWSER_APK = 'system/product/app/HomeBrowserTV/HomeBrowserTV.apk'
IME_APK = 'system/product/app/RemoteHangulIME/RemoteHangulIME.apk'
TVSETTINGS_OVERLAY = 'system/product/overlay/Ct1105TvSettingsOverlay.apk'
COMPANION_SYSTEM_APKS = (
    (BROWSER_APK, 'HomeBrowserTV.apk'),
    (IME_APK, 'RemoteHangulIME.apk'),
    (TVSETTINGS_OVERLAY, 'Ct1105TvSettingsOverlay.apk'),
)
PREOPT_SYSTEM_ARTIFACTS = (
    ('system/product/app/HomePanelTV/oat/arm/HomePanelTV.odex', 'preopt-HomePanelTV.odex'),
    ('system/product/app/HomePanelTV/oat/arm/HomePanelTV.vdex', 'preopt-HomePanelTV.vdex'),
    ('system/product/app/HomeBrowserTV/oat/arm/HomeBrowserTV.odex', 'preopt-HomeBrowserTV.odex'),
    ('system/product/app/HomeBrowserTV/oat/arm/HomeBrowserTV.vdex', 'preopt-HomeBrowserTV.vdex'),
    ('system/product/app/RemoteHangulIME/oat/arm/RemoteHangulIME.odex', 'preopt-RemoteHangulIME.odex'),
    ('system/product/app/RemoteHangulIME/oat/arm/RemoteHangulIME.vdex', 'preopt-RemoteHangulIME.vdex'),
    ('system/system_ext/priv-app/TvSystemUI/oat/arm/TvSystemUI.odex', 'preopt-TvSystemUI.odex'),
    ('system/system_ext/priv-app/TvSystemUI/oat/arm/TvSystemUI.vdex', 'preopt-TvSystemUI.vdex'),
)
KEYLAYOUT = 'system/vendor/usr/keylayout/hix5hd2-ir.kl'
VENDOR_CONTEXTS = 'system/vendor/etc/selinux/vendor_service_contexts'
VENDOR_FSTAB_LIVEUSB = 'system/vendor/etc/fstab.bigfish_liveusb'
TV_OVERLAY = 'system/product/overlay/TvFrameworkOverlay.apk'
REMOTE_OVERLAY = 'system/product/overlay/Ct1105RemoteKeyOverlay.apk'


@contextmanager
def mounted(image, filesystem):
    if not image.is_file() or image.is_symlink():
        raise ValueError(f'Expected a regular image: {image}')
    options = 'ro,noload,loop' if filesystem == 'ext4' else 'ro,loop'
    with tempfile.TemporaryDirectory() as directory:
        subprocess.run(['mount', '-t', filesystem, '-o', options, image, directory], check=True)
        try:
            yield Path(directory)
        finally:
            subprocess.run(['umount', directory], check=True)


def merge_mapper_context(original, fragment):
    service, label = fragment.split()
    matches = []
    for line in original.splitlines():
        fields = line.partition(b'#')[0].split()
        if fields and fields[0] == service:
            matches.append(fields)
    if matches == [[service, label]]:
        return original
    if matches:
        raise ValueError('Ambiguous or conflicting label for mapper/minigbm')
    separator = b'\n' if original and not original.endswith(b'\n') else b''
    return original + separator + fragment.strip() + b'\n'


def archive_product(work, remote=False):
    archive = work / 'product.tar'
    payloads = [(PRODUCT_APK, PRODUCT_APK, 'HomePanelTV.apk')]
    with mounted(work / 'system.base.img', 'erofs') as root:
        contexts = (root / VENDOR_CONTEXTS).read_bytes()
        updated = merge_mapper_context(contexts, (work / 'mapper-context').read_bytes())
        if updated != contexts:
            (work / 'vendor_service_contexts').write_bytes(updated)
            payloads.append((VENDOR_CONTEXTS, VENDOR_CONTEXTS, 'vendor_service_contexts'))
        with (root / PRODUCT_APK).open('rb') as apk:
            original_digest = hashlib.file_digest(apk, 'sha256').hexdigest()
        for erofs_path, member in COMPANION_SYSTEM_APKS:
            if (work / member).is_file():
                shutil.copyfile(root / erofs_path, work / ('base-erofs-' + member))
                payloads.append((erofs_path, erofs_path, member))
        if (work / 'fstab.bigfish_liveusb').is_file() and (root / VENDOR_FSTAB_LIVEUSB).is_file():
            shutil.copyfile(root / VENDOR_FSTAB_LIVEUSB, work / 'base-erofs-fstab.bigfish_liveusb')
            payloads.append((VENDOR_FSTAB_LIVEUSB, VENDOR_FSTAB_LIVEUSB, 'fstab.bigfish_liveusb'))
        for erofs_path, member in PREOPT_SYSTEM_ARTIFACTS:
            if (work / member).is_file() and (root / erofs_path).is_file():
                shutil.copyfile(root / erofs_path, work / ('base-erofs-' + member))
                payloads.append((erofs_path, erofs_path, member))
        if remote:
            # An explicit OverlayConfig supersedes manifest priorities on this partition.
            if (root / REMOTE_OVERLAY).exists() or (root / TV_OVERLAY).with_name('config').joinpath('config.xml').exists():
                raise ValueError('Expected the TV product with manifest-configured overlays')
            vendor_layouts = (root / KEYLAYOUT).parent
            if any((vendor_layouts / n).exists() for n in
                   ('Vendor_0001_Product_0001_Version_0100.kl', 'Vendor_0001_Product_0001.kl')):
                raise ValueError('Unexpected higher-priority vendor keylayout')
            shutil.copyfile(root / TV_OVERLAY, work / 'TvFrameworkOverlay.apk')
            shutil.copyfile(root / KEYLAYOUT, work / 'base-vendor.kl')
            payloads += [(KEYLAYOUT, KEYLAYOUT, 'kt_ir.kl'), (REMOTE_OVERLAY, TV_OVERLAY, 'Ct1105RemoteKeyOverlay.apk')]
        subprocess.run(['tar', '--sort=name', '--format=pax', '--numeric-owner', '--xattrs',
                        '--xattrs-include=*', '--pax-option=delete=atime,delete=ctime', '--acls',
                        '-C', root, '-cf', archive, '.'], check=True)
    # The original PAX record holds ownership, mtime, ACLs and SELinux attributes.
    # Append the replacement member exactly as accepted by mkfs.erofs --tar=f.
    replacement = work / 'replacement.tar'
    with tarfile.open(archive) as original, tarfile.open(replacement, 'w', format=tarfile.PAX_FORMAT) as output:
        for target, template, member in payloads:
            header = original.getmember('./' + template)
            label = header.pax_headers.get('SCHILY.xattr.security.selinux', '').rstrip('\0')
            if not header.isreg() or (header.uid, header.gid, header.mode) != (0, 0, 0o644) or not label:
                raise ValueError(f'Unexpected parent metadata for {template}')
            if target == VENDOR_CONTEXTS and label != 'u:object_r:vendor_service_contexts_file:s0':
                raise ValueError(f'Unexpected vendor service contexts file label: {label}')
            if target == VENDOR_FSTAB_LIVEUSB and label != 'u:object_r:vendor_configs_file:s0':
                raise ValueError(f'Unexpected vendor fstab file label: {label}')
            if target not in (KEYLAYOUT, VENDOR_CONTEXTS, VENDOR_FSTAB_LIVEUSB) and label != 'u:object_r:system_file:s0':
                raise ValueError(f'Unexpected APK label: {label}')
            header.name = './' + target
            header.pax_headers.pop('path', None)
            header.pax_headers.pop('size', None)
            header.size = (work / member).stat().st_size
            with (work / member).open('rb') as payload:
                output.addfile(header, payload)
    subprocess.run(['tar', '-Af', archive, replacement], check=True)
    print(original_digest)


def verify_tree(old, new, filesystem, expected):
    with mounted(old, filesystem) as before, mounted(new, filesystem) as after:
        result = subprocess.run(['rsync', '-niaHAXc', '--delete', '--numeric-ids',
                                 '--modify-window=-1', '--out-format=%i|%n', str(before) + '/',
                                 str(after) + '/'], capture_output=True, text=True, check=True)
        changes = set()
        for line in result.stdout.splitlines():
            item, name = line.split('|', 1)
            if filesystem == 'erofs' and name == REMOTE_OVERLAY and item.startswith('*deleting'):
                # rsync compares from the parent to the candidate, hence *deleting for a new file.
                changes.add(name)
                continue
            if filesystem == 'ext4' and item.startswith('*deleting') and (
                    name == 'local/tmp/hwc3_v2' or
                    name.startswith(('local/tmp/media_apps/', 'local/tmp/widevine/', 'local/tmp/mesa_vendor_lib/'))):
                if not name.endswith('/'):
                    changes.add(name)
                continue
            # A regular file's checksum and size may change; no other flags may.
            if len(item) != 11 or item[1] != 'f' or item[2] != 'c' or item[4:] != '.......':
                raise ValueError(f'Unexpected {filesystem} metadata or entry change: {line}')
            changes.add(name)
        if changes != expected:
            raise ValueError(f'Unexpected changed files in {filesystem}: {changes} (expected {expected})')
        if filesystem == 'erofs':
            sources = {PRODUCT_APK: 'HomePanelTV.apk'}
            if VENDOR_CONTEXTS in expected:
                sources[VENDOR_CONTEXTS] = 'vendor_service_contexts'
            if VENDOR_FSTAB_LIVEUSB in expected:
                sources[VENDOR_FSTAB_LIVEUSB] = 'fstab.bigfish_liveusb'
            for erofs_path, member in COMPANION_SYSTEM_APKS:
                if erofs_path in expected:
                    sources[erofs_path] = member
            for erofs_path, member in PREOPT_SYSTEM_ARTIFACTS:
                if erofs_path in expected:
                    sources[erofs_path] = member
            if REMOTE_OVERLAY in expected:
                sources.update({REMOTE_OVERLAY: 'Ct1105RemoteKeyOverlay.apk', KEYLAYOUT: 'kt_ir.kl'})
                def metadata(path):
                    s = path.stat()
                    return (s.st_mode, s.st_uid, s.st_gid, s.st_mtime_ns,
                            {k: os.getxattr(path, k) for k in os.listxattr(path)})
                if metadata(after / REMOTE_OVERLAY) != metadata(before / TV_OVERLAY):
                    raise ValueError('New remote overlay metadata differs from the product template')
            for name, member in sources.items():
                if (after / name).read_bytes() != (new.parent / member).read_bytes():
                    raise ValueError(f'EROFS file differs from input: {name}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['archive', 'archive-remote', 'verify-system', 'verify-data'])
    parser.add_argument('work', type=Path)
    parser.add_argument('changed', nargs='*')
    args = parser.parse_args()
    if args.operation in ('archive', 'archive-remote'):
        archive_product(args.work, args.operation == 'archive-remote')
    elif args.operation == 'verify-system':
        verify_tree(args.work / 'system.base.img', args.work / 'system.raw.img', 'erofs', set(args.changed))
    else:
        verify_tree(args.work / 'userdata.base.img', args.work / 'userdata.ext4.img', 'ext4', set(args.changed))
