#!/usr/bin/env python3
"""Build fresh userdata for the CT1105 0.13 product's existing codec and IME startup paths.

Use --check-base for read-only preflight. To build, supply --c2, its published
--c2-sha256, and a new --output directory. Existing installations keep /data:
update the two staged files with their original ownership/mode/label and install
the same-signer IME using pm install -r; switch the codec at a normal service
restart or reboot. This tool operates exclusively on host-side image files.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile


HERE = Path(__file__).resolve().parent
BASE = 'v7-homepanel-0.13-egl720-speaker-pcm-product-20261203'
BASE_RECEIPT = '403f789836ab869e02e34f50eecd905788916245e8516a9a598b9dbef9baf128'
APK = 'RemoteHangulIME.apk'
HAL = 'c2_hal'
FILES = {HAL: '0755', APK: '0644'}
EPOCH = 1796169600


def check_tree(op, work):
    from homepanel_image_tree import mounted, verify_tree
    if op == 'data':
        verify_tree(work / 'userdata.base.img', work / 'userdata.ext4.img', 'ext4',
                    {'local/tmp/' + member for member in FILES})
        return
    with mounted(work / 'system.raw.img', 'erofs') as system:
        rc = (system / 'system/vendor/etc/init/android.hardware.health-service.example.rc').read_text()
        if 'service vendor.media.c2-ct1105 /data/local/tmp/c2_hal\n' not in rc:
            raise ValueError('Parent Codec2 init executable changed')
        shutil.copyfile(system / 'system/product/app/RemoteHangulIME' / APK, work / 'prebuilt.apk')


def apk_identity(apk, workspace):
    from build_liveusb_candidate import require, run
    sdk = workspace / 'hardware/tooling/android/build36'
    java = '/opt/homebrew/opt/openjdk/bin/java' if sys.platform == 'darwin' else 'java'
    aapt = sdk / 'aapt2' if sys.platform == 'darwin' else 'aapt2'
    certs = run([java, '-jar', sdk / 'apksigner.jar', 'verify', '--print-certs', apk])
    signers = re.findall(r'^Signer #\d+ certificate SHA-256 digest: ([0-9a-f]{64})$', certs, re.M)
    badging = run([aapt, 'dump', 'badging', apk])
    package = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging, re.M)
    require(package and package[1] == 'org.ct1105.input.tv' and len(signers) == 1, f'Bad IME identity: {apk}')
    return int(package[2]), package[3], signers[0]


def elf(path, workspace):
    from build_liveusb_candidate import require, run
    reader = (workspace / 'hardware/tooling/android/android-ndk-r30/toolchains/llvm/prebuilt/'
              'darwin-x86_64/bin/llvm-readelf') if sys.platform == 'darwin' else 'readelf'
    data = run([reader, '-hldn', path])
    build_id = re.search(r'Build ID: ([a-f0-9]+)', data)
    require(re.search(r'Class:\s+ELF32\b', data) and re.search(r'Machine:\s+ARM\s*$', data, re.M)
            and 'Requesting program interpreter: /system/bin/linker' in data and build_id,
            f'Expected an ARM32 Android executable: {path}')
    return build_id[1], set(re.findall(r'Shared library: \[([^\]]+)\]', data))


def build(args):
    from build_homepanel_product import copy_image, update_userdata
    from build_liveusb_candidate import require, run, sha, split_ramdisk, tool
    base, root, ime = args.base.resolve(), args.workspace.resolve(), args.ime.resolve()
    parent = base / 'VERIFICATION.json'
    require(sha(parent) == BASE_RECEIPT, 'Unexpected parent receipt')
    receipt = json.loads(parent.read_text())
    require(args.check_base or (args.output and args.c2 and re.fullmatch('[a-f0-9]{64}', args.c2_sha256 or '')),
            'Provide --c2, --c2-sha256 and --output, or use --check-base')
    output = args.output.resolve() if args.output else None
    if output:
        require(not output.exists() and output.parent.is_dir() and base not in output.parents,
                'Output must be new and outside the frozen parent')
    work_parent = root / 'runtime/lineage-23.2/host/abi-linux-run02/work' if sys.platform == 'darwin' else base.parent
    with tempfile.TemporaryDirectory(dir=work_parent, prefix='.codec-ime-') as tmp:
        work = Path(tmp)
        for helper in (Path(__file__), HERE / 'homepanel_image_tree.py'):
            shutil.copyfile(helper, work / helper.name)
        if sys.platform == 'darwin':
            guest = Path('/work') / work.name
            launch = ['env', 'LIMA_HOME=' + str(root / 'runtime/abi-linux/l'),
                      root / 'hardware/tooling/lima/bin/limactl', 'shell', 'abi', '--']
        else:
            guest, launch = work, []

        def verify_tree(op):
            run([*launch, 'sudo', '-n', 'unshare', '-m', '--propagation', 'private', 'python3',
                 guest / Path(__file__).name, '--guest', op, guest])

        system, userdata = receipt['verified_system_image'], receipt['userdata_image']
        require(system['path'] == 'system.raw.img' and userdata['file'] == 'userdata.ext4.img',
                'Unexpected image names')
        copy_image(base / system['path'], work / system['path'])
        require(sha(work / system['path']) == system['sha256'], 'Parent EROFS mismatch')
        verify_tree('system')
        require(sha(base / userdata['file']) == userdata['sha256'], 'Parent userdata mismatch')
        old = {}
        for name, mode in FILES.items():
            path = 'local/tmp/' + name
            stat = run([tool('debugfs'), '-R', f'stat /{path}', base / userdata['file']])
            require(f'Type: regular    Mode:  {mode}' in stat and re.search(r'User:\s+0\s+Group:\s+0', stat)
                    and 'Links: 1 ' in stat, f'Unexpected parent ext4 inode: /{path}')
            old[name] = work / ('old-' + name)
            run([tool('debugfs'), '-R', f'dump /{path} {old[name].name}', base / userdata['file']], cwd=work)
        old_ime = apk_identity(old[APK], root)
        prebuilt = apk_identity(work / 'prebuilt.apk', root)
        shutil.copyfile(ime, work / APK)
        require(apk_identity(work / APK, root) == (3, '0.3', old_ime[2]) and
                prebuilt[2] == old_ime[2] and max(prebuilt[0], old_ime[0]) < 3,
                'Expected newer RemoteHangulIME 0.3 with the existing system and data signer')
        old_id, old_deps = elf(old[HAL], root)
        voice = (base / 'userdata/local/tmp/voice_boot.sh').read_bytes()
        require(b'install_if_changed "org.ct1105.input.tv" "$ime_apk" "$ime_stamp"' in voice and
                b'pm install -r -g "$apk_path"' in voice, 'Parent IME install path changed')
        for variant in receipt['variants']:
            rd = base / variant['output_file']
            require(sha(rd) == variant['output_ramdisk_sha256'], f'Parent ramdisk mismatch: {rd}')
            entries, _ = split_ramdisk(rd.read_bytes())
            members = {n: body for n, _, body in entries}
            require(members.get('ct1105_boot_sync/voice_boot.sh') == voice and
                    all('ct1105_boot_sync/' + n not in members for n in FILES),
                    'Boot sync could replace a new payload')
        for member, expected in receipt['kernel'].items():
            require(sha(base / member) == expected, f'Parent kernel mismatch: {member}')
        if args.check_base:
            print(f'Parent verified, IME {prebuilt[1]} system / {old_ime[1]} data -> 0.3, signer {old_ime[2]}, '
                  f'base Codec2 build ID {old_id}')
            return
        shutil.copyfile(args.c2, work / HAL)
        require(sha(work / HAL) == args.c2_sha256 and args.c2_sha256 != sha(old[HAL]),
                'Codec2 input digest differs from the specified new release')
        new_id, deps = elf(work / HAL, root)
        require(new_id != old_id and deps <= old_deps, 'New Codec2 build/dependencies need separate integration')
        payloads = {name: work / name for name in FILES}
        with tempfile.TemporaryDirectory(dir=output.parent, prefix='.codec-ime-stage-') as scratch:
            stage = Path(scratch) / 'candidate'
            stage.mkdir()
            for directory in ('kernel', 'userdata'):
                shutil.copytree(base / directory, stage / directory)
            copy_image(work / system['path'], stage / system['path'])
            system.update(base_sha256=system['sha256'],
                          comparison={'changed_files': [], 'metadata_changes': 0, 'identical_parent_image': True})
            for variant in receipt['variants']:
                shutil.copy2(base / variant['output_file'], stage / variant['output_file'])
                variant.update(changed_files=[], updated_startup_scripts=[],
                               parent_ramdisk_sha256=variant['output_ramdisk_sha256'])
            # The original seeds exist inside the ext4 but had no loose staging rows.
            # Register those original bytes so the existing updater verifies both versions.
            for name, mode in FILES.items():
                member = 'local/tmp/' + name
                staged = 'userdata/' + member
                require(not (stage / staged).exists(), f'Unexpected preexisting stage file: {name}')
                shutil.copyfile(old[name], stage / staged)
                (stage / staged).chmod(int(mode, 8))
                receipt['userdata'].append(dict(staged_file=staged, android_target='/data/' + member,
                                                mode=mode, sha256=sha(old[name])))
            changed = update_userdata(work, base, stage, receipt, payloads, EPOCH, preserve_inode_times=True)
            require(set(changed) == {'local/tmp/' + n for n in FILES}, 'Expected exactly two changed files')
            verify_tree('data')
            copy_image(work / userdata['file'], stage / userdata['file'])
            require(sha(stage / userdata['file']) == userdata['sha256'], 'Final ext4 copy mismatch')
            for name, src in ((HAL, args.c2.resolve()), (APK, ime)):
                # A compiler's temporary output may disappear. The candidate's loose
                # payload remains a verified input for an independent image rebuild.
                source, relative_to = ('userdata/local/tmp/' + name, 'candidate')
                if src.is_relative_to(root):
                    source, relative_to = (str(src.relative_to(root)), 'workspace')
                receipt['extra_inputs'][name] = dict(source=source, source_relative_to=relative_to,
                                                     sha256=sha(payloads[name]), previous_sha256=sha(old[name]))
            codec_sources = ('build_ct1105_v7_hals.sh', 'tools/ct1105_c2_service.cpp',
                             'tools/ct1105_yuv420.h', 'tools/codec2/ct1105-vp9-row-mt.patch')
            kernel_dir = root / 'hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb'
            receipt['extra_inputs'][HAL].update(build_id=new_id, shared_libraries=sorted(deps),
                    build_source_sha256={str((kernel_dir / n).relative_to(root)): sha(kernel_dir / n)
                                         for n in codec_sources})
            receipt['extra_inputs'][APK].update(package='org.ct1105.input.tv', version_code=3,
                                                version_name='0.3', certificate_sha256=old_ime[2])
            receipt['parent_candidate'] = dict(name=base.name, receipt_sha256=BASE_RECEIPT)
            receipt['hardware_boot_verified'] = False
            receipt['reproduction'] = dict(entry_point=str(Path(__file__).relative_to(HERE.parents[4])),
                                           entry_sha256=sha(Path(__file__)), timestamp_epoch=EPOCH,
                                           base_candidate=str(base.relative_to(root)) if base.is_relative_to(root) else str(base),
                                           userdata_helper_sha256=sha(HERE / 'build_homepanel_product.py'),
                                           tree_helper_sha256=sha(HERE / 'homepanel_image_tree.py'))
            (stage / 'VERIFICATION.json').write_text(json.dumps(receipt, indent=2) + '\n')
            require(not output.exists(), 'Output appeared during assembly')
            stage.rename(output)
    print(output)


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--guest':
        check_tree(sys.argv[2], Path(sys.argv[3]))
    else:
        root = HERE.parents[4]
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('--base', type=Path, default=root / 'runtime/lineage-23.2' / BASE)
        parser.add_argument('--ime', type=Path, default=root / 'runtime/lineage-23.2/apps/RemoteHangulIME/RemoteHangulIME-system.apk')
        parser.add_argument('--c2', type=Path)
        parser.add_argument('--c2-sha256')
        parser.add_argument('--output', type=Path)
        parser.add_argument('--workspace', default=root, type=Path)
        parser.add_argument('--check-base', action='store_true')
        build(parser.parse_args())
