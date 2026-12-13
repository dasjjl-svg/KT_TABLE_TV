#!/usr/bin/env python3
"""Assemble the CT1105 optional EGL720 product from a HomePanel 0.13 candidate.

    python3 build_egl720_product.py --output <new candidate directory>

The frozen base and its saved data remain usable for rollback. For an update that
preserves data, match the new system with the two new ramdisk variants. Brand-new
installations use the included seeded userdata. Native 1080p remains the default.
On a capable panel choose 720p in Display & Sound > Resolution and confirm it.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import uuid
from pathlib import Path


HERE = Path(__file__).resolve().parent
BASE_NAME = 'v7-homepanel-0.13-remote79-vsync-product-20261203'
HAL_PATH = 'system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu'
PROP_PATH = 'system/vendor/build.prop'
HAL_SHA = 'a3ab2445e9ebe909e52dde8ad4f4670f0b1848c3e66c99e3ce2caac252d9e0bd'
BUILD_ID = '2913a88143de19a50176fb036c818c08976010f1'
COMPOSER_CONTEXT = 'u:object_r:hal_graphics_composer_default_exec:s0'
VENDOR_CONTEXT = 'u:object_r:vendor_file:s0'
VENDOR_PROPERTIES = ('ro.vendor.ct1105.system_hwc=1', 'ro.vendor.ct1105.egl_720p=true')
EPOCH = 1796169600


def need(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open('rb') as f:
        checksum = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            checksum.update(chunk)
        return checksum.hexdigest()


def archive(work):
    from homepanel_image_tree import mounted
    tar_path = work / 'product.tar'
    with mounted(work / 'system.base.img', 'erofs') as root:
        props = (root / PROP_PATH).read_bytes()
        lines = props.decode().splitlines()
        need('ro.product.vendor.device=ct1105_sb_android16' in lines, 'Wrong vendor device identity')
        for new in VENDOR_PROPERTIES:
            prefix = new.split('=', 1)[0] + '='
            need(not any(line.startswith(prefix) for line in lines), f'Duplicate {prefix}')
        (work / 'build.prop').write_bytes(props + (b'' if props.endswith(b'\n') else b'\n') +
                                          ('\n'.join(VENDOR_PROPERTIES) + '\n').encode())
        subprocess.run(['tar', '--sort=name', '--format=pax', '--numeric-owner', '--xattrs',
                        '--xattrs-include=*', '--pax-option=delete=atime,delete=ctime', '--acls',
                        '-C', root, '-cf', tar_path, '.'], check=True)
    replacements = work / 'replacements.tar'
    with tarfile.open(tar_path) as original, tarfile.open(replacements, 'w', format=tarfile.PAX_FORMAT) as new:
        for name, src, mode, gid in [(HAL_PATH, 'hwc3', 0o755, 2000), (PROP_PATH, 'build.prop', 0o600, 0)]:
            header = original.getmember('./' + name)
            context = 'SCHILY.xattr.security.selinux'
            old = header.pax_headers[context]
            need(header.isreg() and (header.uid, header.gid, header.mode, old.rstrip('\0')) ==
                 (0, gid, mode, VENDOR_CONTEXT), f'Unexpected parent metadata for {name}')
            if name == HAL_PATH:
                header.pax_headers[context] = COMPOSER_CONTEXT + old[len(VENDOR_CONTEXT):]
            payload = work / src
            header.size = payload.stat().st_size
            header.pax_headers.pop('size', None)
            with payload.open('rb') as stream:
                new.addfile(header, stream)
    subprocess.run(['tar', '-Af', tar_path, replacements], check=True)


def verify_system(work):
    from homepanel_image_tree import mounted
    with mounted(work / 'system.base.img', 'erofs') as before, mounted(work / 'system.raw.img', 'erofs') as after:
        changes = subprocess.check_output(['rsync', '-niaHAXc', '--delete', '--numeric-ids',
                     '--modify-window=-1', '--out-format=%i|%n', str(before) + '/', str(after) + '/'], text=True)
        changed = {}
        for line in changes.splitlines():
            item, name = line.split('|', 1)
            need(len(item) == 11 and item[1:3] == 'fc' and item[4:10] == '......' and
                 item[10] == ('x' if name == HAL_PATH else '.'), f'Unexpected filesystem change: {line}')
            changed[name] = item
        need(changed.keys() == {HAL_PATH, PROP_PATH}, f'Unexpected system changes: {changed}')
        for name, src in [(HAL_PATH, 'hwc3'), (PROP_PATH, 'build.prop')]:
            target = after / name
            need(digest(target) == digest(work / src), f'System readback mismatch: {name}')
        def attrs(path):
            return {key: os.getxattr(path, key) for key in os.listxattr(path)}
        expected = attrs(before / HAL_PATH)
        previous = expected['security.selinux']
        expected['security.selinux'] = COMPOSER_CONTEXT.encode() + previous[len(VENDOR_CONTEXT):]
        need(attrs(after / HAL_PATH) == expected, 'Unexpected composer xattrs')
        need(b'/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu' in
             (after / 'system/vendor/etc/init/hwc3.rc').read_bytes(), 'Composer init target mismatch')


def build(args):
    from build_homepanel_product import copy_image, update_ramdisk, update_userdata
    from build_liveusb_candidate import run
    base, output, root = args.base.resolve(), args.output.resolve(), args.workspace.resolve()
    need(base.is_dir() and not output.exists() and output.parent.is_dir() and base not in output.parents,
         'Choose a new output directory outside the input product')
    runtime = root / 'runtime/lineage-23.2'
    hal_location = args.hwc.resolve() if args.hwc else runtime / 'boot-ct1105-sb-bringup/hwc3-egl720-20261203/hwc3'
    receipt_path = base / 'VERIFICATION.json'
    receipt = json.loads(receipt_path.read_text())
    need(receipt['package'] == 'org.ct1105.homepanel.tv' and receipt['version_name'] == '0.13',
         'Expected the 0.13 CT1105 product')
    work_parent = runtime / 'host/abi-linux-run02/work' if sys.platform == 'darwin' else output.parent
    with tempfile.TemporaryDirectory(prefix='.egl720-work-', dir=work_parent) as tmp, \
         tempfile.TemporaryDirectory(prefix='.egl720-stage-', dir=output.parent) as stage_tmp:
        work, stage = Path(tmp), Path(stage_tmp) / 'candidate'
        stage.mkdir()
        helper = HERE / 'homepanel_image_tree.py'
        for src in (Path(__file__), helper):
            shutil.copyfile(src, work / src.name)
        hal = work / 'hwc3'
        shutil.copyfile(hal_location, hal)
        need(digest(hal) == HAL_SHA, 'HWC is not the approved production build')
        if sys.platform == 'darwin':
            launch = ['env', 'LIMA_HOME=' + str(root / 'runtime/abi-linux/l'),
                      root / 'hardware/tooling/lima/bin/limactl', 'shell', 'abi', '--']
            guest, erofs = Path('/work') / work.name, root / 'hardware/tooling/erofs-utils-1.8.3-macos'
            readelf = root / 'hardware/tooling/android/android-ndk-r30/toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-readelf'
        else:
            guest, launch, erofs, readelf = work, [], Path(''), 'readelf'
        details = run([readelf, '-hn', hal])
        need(re.search(r'Class:\s+ELF32', details) and re.search(r'Machine:\s+ARM\s*$', details, re.M) and
             'Build ID: ' + BUILD_ID in details, 'Wrong architecture or build ID')
        def tree(op):
            run([*launch, 'sudo', '-n', 'unshare', '-m', '--propagation', 'private', 'python3',
                 guest / Path(__file__).name, '--guest', op, guest])
        system = receipt['verified_system_image']
        copy_image(base / system['path'], work / 'system.base.img')
        need(digest(work / 'system.base.img') == system['sha256'], 'Parent system digest mismatch')
        tree('archive')
        with (work / 'system.base.img').open('rb') as src:
            src.seek(1024 + 48)
            fs_uuid = str(uuid.UUID(bytes=src.read(16)))
        image = work / 'system.raw.img'
        env = os.environ.copy()
        env.pop('SOURCE_DATE_EPOCH', None)
        subprocess.run([str(erofs / 'mkfs.erofs'), '--quiet', '--tar=f', '-b4096', '-C4096', '-zlz4hc,9',
                        '-T', str(EPOCH), '--mkfs-time', '--preserve-mtime', '-U', fs_uuid, image,
                        work / 'product.tar'], env=env, check=True)
        run([str(erofs / 'fsck.erofs'), '--extract', image])
        tree('verify-system')
        for name in ('kernel', 'userdata'):
            shutil.copytree(base / name, stage / name)
        for name, checksum in receipt['kernel'].items():
            need(digest(stage / name) == checksum, f'Parent kernel or DTB mismatch: {name}')
        patch = HERE / 'egl720_system_composer.patch'
        script = work / 'display_prepare.sh'
        old_script = base / 'userdata/local/tmp/display_prepare.sh'
        shutil.copyfile(old_script, script)
        run(['patch', '-f', '-F0', script, '-i', patch], cwd=work)
        run(['sh', '-n', script])
        payloads = {script.name: script}
        for variant in receipt['variants']:
            update_ramdisk(base, stage, variant, payloads)
            need(variant['changed_files'] == ['ct1105_boot_sync/display_prepare.sh'], 'Unexpected CPIO change')
        edited = update_userdata(work, base, stage, receipt, payloads, EPOCH)
        need(edited == ['local/tmp/display_prepare.sh'], 'Unexpected userdata changes')
        tree('verify-data')
        copy_image(image, stage / image.name)
        data = work / 'userdata.ext4.img'
        copy_image(data, stage / data.name)
        receipt['verified_system_image'] = {
            'path': image.name, 'base_sha256': system['sha256'], 'sha256': digest(image),
            'bytes': image.stat().st_size, 'product_wake_mask': system['product_wake_mask'],
            'comparison': {'changed_files': ['/' + p for p in (HAL_PATH, PROP_PATH)],
                           'metadata_changes': [{'path': '/' + HAL_PATH, 'security.selinux': COMPOSER_CONTEXT}],
                           'fsck_erofs_full_extract': True}}
        receipt['parent_candidate'] = {'name': base.name, 'receipt_sha256': digest(receipt_path)}
        recipe = HERE.parent / 'kernel/ct1105-sb/build_ct1105_v7_hals.sh'
        receipt['hwc_build'] = {
            'sha256': HAL_SHA, 'build_id': BUILD_ID, 'bytes': hal.stat().st_size, 'installed_path': '/' + HAL_PATH,
            'workspace_binary': str(hal_location.relative_to(root)) if hal_location.is_relative_to(root) else None,
            'build_command': f'bash {recipe.relative_to(HERE.parents[4])} --hwc-only OUTPUT_DIRECTORY',
            'recipe_sha256': digest(recipe), 'vendor_properties': list(VENDOR_PROPERTIES),
            'legacy_userdata_fallback_sha256': receipt['extra_inputs']['hwc3']['sha256'],
            'default_display': '1920x1080', 'selectable_display': '1280x720 after EGL and DRM probe',
            'debug_override': 'persist.ct1105.egl_720p (exact true/false on debuggable CT1105)',
            'user_display_preference_changed': False}
        receipt['hardware_boot_verified'] = False
        receipt['reproduction'] = dict(entry_point=str(Path(__file__).resolve().relative_to(HERE.parents[4])),
            entry_sha256=digest(Path(__file__)), homepanel_tree_sha256=digest(helper),
            boot_patch_sha256=digest(patch), timestamp_epoch=EPOCH)
        (stage / 'VERIFICATION.json').write_text(json.dumps(receipt, indent=2) + '\n')
        need(not output.exists(), 'Output appeared during assembly')
        stage.rename(output)
    print(output)


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--guest':
        operation, workdir = sys.argv[2], Path(sys.argv[3])
        if operation == 'archive':
            archive(workdir)
        elif operation == 'verify-system':
            verify_system(workdir)
        elif operation == 'verify-data':
            from homepanel_image_tree import verify_tree
            verify_tree(workdir / 'userdata.base.img', workdir / 'userdata.ext4.img', 'ext4',
                        {'local/tmp/display_prepare.sh'})
        else:
            raise SystemExit('Unknown image operation')
    else:
        workspace = HERE.parents[4]
        parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
        parser.add_argument('--base', type=Path, default=workspace / 'runtime/lineage-23.2' / BASE_NAME)
        parser.add_argument('--output', type=Path, required=True)
        parser.add_argument('--hwc', type=Path, help='Identical approved ELF, e.g. from --hwc-only')
        parser.add_argument('--workspace', type=Path, default=workspace)
        build(parser.parse_args())
