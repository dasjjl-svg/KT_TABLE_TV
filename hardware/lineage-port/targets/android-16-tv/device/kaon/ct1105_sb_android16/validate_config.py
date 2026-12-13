#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


DEVICE = Path(__file__).resolve().parent
ROOT = DEVICE.parents[6]
# The pinned full source checkout: CT1105_ANDROID_SOURCE if set, else the Mac's case-sensitive volume, else the WSL
# builder's tree on the Windows PC (single-PC mode; run this in WSL as builder, GNU Make is needed).
_MAC_SOURCE = Path('${LINEAGE_SOURCE_ROOT}/android')
ANDROID_SOURCE = (Path(os.environ['CT1105_ANDROID_SOURCE']) if os.environ.get('CT1105_ANDROID_SOURCE') else
                  next((p for p in (_MAC_SOURCE, Path.home() / 'ct1105/android') if p.is_dir()), _MAC_SOURCE))


def make_include(path):
    return 'include ' + str(path).replace(' ', '\\ ') + '\n'


def run_make(body, goals, variables=(), cwd=None):
    make = shutil.which('make')
    if make is None:
        raise RuntimeError('GNU Make is required for configuration guard checks')
    with tempfile.TemporaryDirectory(prefix='ct1105-tv16-config-') as tmp:
        path = Path(tmp) / 'check.mk'
        path.write_text(body)
        return subprocess.run([make, '--no-print-directory', '-s', '-f', str(path),
                               *goals, *variables], text=True, capture_output=True,
                              cwd=ANDROID_SOURCE if cwd is None else cwd)


def evaluate_lineage_soong_exports(contract, board=None):
    export = contract['lineage_soong_exports']
    sources = {}
    for name, metadata in export['pinned_sources'].items():
        data = (ANDROID_SOURCE / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == metadata['sha256'], name
        sources[name] = data.decode()
    config = sources['build/make/core/config.mk']
    macro_names = ('add_soong_config_namespace', 'add_soong_config_var',
                   'soong_config_define_internal', 'soong_config_set')
    macros = ''
    for name in macro_names:
        matches = re.findall(r'^define ' + name + r'\n.*?^endef\n', config, re.M | re.S)
        assert len(matches) == 1, name
        macros += matches[0]
    body = (macros +
            make_include(DEVICE / 'BoardConfig.mk' if board is None else board) +
            '$(foreach v,$(SOONG_CONFIG_lineageVarsPlugin),$(info $(v)=$(SOONG_CONFIG_lineageVarsPlugin_$(v))))\n'
            'dumpvars:\n\t@true\n')
    result = run_make(body, ['dumpvars'], ['CT1105_SB_ANDROID16_CONFIG_ONLY=true'])
    assert result.returncode == 0, result.stderr
    pairs = [line.split('=', 1) for line in result.stdout.splitlines()]
    assert all(len(pair) == 2 for pair in pairs)
    namespace = dict(pairs)
    assert len(namespace) == len(pairs)
    generated_names = set(re.findall(r'\$\(([A-Z_]+)\)', sources['vendor/lineage/build/soong/Android.bp']))
    assert generated_names <= set(export['required_names'])
    return namespace


def check_lineage_soong_exports(contract):
    export = contract['lineage_soong_exports']
    namespace = evaluate_lineage_soong_exports(contract)
    assert set(namespace) == set(export['required_names'])
    assert all(value == '' for value in namespace.values())
    assert export['kernel_header_generation_configured'] is False
    assert export['kernel_header_generation_validated'] is False
    return {'namespace': 'lineageVarsPlugin', 'exported_names': sorted(namespace),
            'empty_values_retained': True, 'pinned_Make_export_macros_evaluated': True,
            'full_Soong_variables_JSON_verified': False,
            'kernel_header_generation_configured': False, 'kernel_header_generation_validated': False}


def verify_lineage_soong_variables(contract, document):
    namespace = document['VendorVars']['lineageVarsPlugin']
    required = set(contract['lineage_soong_exports']['required_names'])
    assert required <= set(namespace)
    assert all(isinstance(namespace[name], str) for name in required)
    for name in ('TARGET_KERNEL_SOURCE', 'TARGET_KERNEL_CONFIG',
                 'TARGET_KERNEL_PLATFORM_TARGET', 'TARGET_PREBUILT_KERNEL_HEADERS'):
        assert namespace[name] == '', name
    return sorted(required)


def derive_lineage_product(upstream, derivation):
    assert hashlib.sha256(upstream).hexdigest() == derivation['source_sha256']
    expected = upstream.decode()
    for line in derivation['removed_exact_lines']:
        assert line.endswith('\n') and expected.splitlines(keepends=True).count(line) == 1
        expected = ''.join(item for item in expected.splitlines(keepends=True) if item != line)
    for replacement in derivation['replacements']:
        assert expected.count(replacement['old']) == 1
        expected = expected.replace(replacement['old'], replacement['new'])
    result = expected.encode()
    assert hashlib.sha256(result).hexdigest() == derivation['derived_sha256']
    return result


def check_lineage_products(contract):
    derivations = contract['lineage_product_derivations']
    assert len(derivations) == 2
    removed = {'Updater', 'htop', 'nano', 'vim', 'nano_recovery', 'sshd', 'sshd_config', 'start-ssh'}
    assert set(derivations[0]['removed_direct_package_entries']) == removed
    assert not derivations[1]['removed_direct_package_entries']
    for derivation in derivations:
        assert derivation['source_commit'] == contract['source_commits']['LineageOS/android_vendor_lineage']
        original = (ROOT / derivation['source_reference']).read_bytes()
        assert (DEVICE / derivation['derived_file']).read_bytes() == derive_lineage_product(original, derivation)
    assert '$(call inherit-product, device/kaon/ct1105_sb_android16/lineage_common_tv_slim.mk)' in (DEVICE / 'lineage_ct1105_sb_tv.mk').read_text()
    with tempfile.TemporaryDirectory(prefix='ct1105-lineage-slim-') as tmp:
        fixture = Path(tmp) / 'vendor/lineage/config'
        fixture.mkdir(parents=True)
        (fixture / 'version.mk').write_text('')
        (fixture / 'lineage_sdk_common.mk').write_text('PRODUCT_PACKAGES += org.lineageos.platform\n')
        def evaluate(paths):
            body = 'PRODUCT_IS_ATV := true\nTARGET_BUILD_VARIANT := userdebug\ninherit-product =\n'
            body += ''.join(make_include(path) for path in paths)
            body += 'inspect:\n\t@printf "%s\\n" "$(PRODUCT_PACKAGES)" "$(PRODUCT_COPY_FILES)"\n'
            result = run_make(body, ['inspect'], cwd=tmp)
            assert result.returncode == 0, result.stderr
            return [set(line.split()) for line in result.stdout.splitlines()]
        original = evaluate([ROOT / item['source_reference'] for item in derivations])
        slim = evaluate([DEVICE / item['derived_file'] for item in derivations])
    assert original[0] - slim[0] == removed and not slim[0] - original[0]
    assert {'scp', 'sftp', 'ssh', 'ssh-keygen', 'bash', 'curl', 'getcap', 'setcap',
            'rsync', 'org.lineageos.platform', 'LeanbackIME', 'Catapult'} <= slim[0]
    removed_copy = {entry.replace('$(TARGET_COPY_OUT_SYSTEM_EXT)', '').replace('$(TARGET_COPY_OUT_PRODUCT)', '')
                    for entry in derivations[0]['removed_copy_file_entries']}
    assert original[1] - slim[1] == removed_copy and not slim[1] - original[1]
    return sorted(removed)


def check():
    contract = json.loads((DEVICE / 'build-contract.json').read_text())
    lineage_removed = check_lineage_products(contract)
    lineage_exports = check_lineage_soong_exports(contract)
    binder = contract['architecture']['binder_transport']
    upstream_config = ROOT / 'runtime/lineage-23.2/source-metadata/references/build-make/core/config.mk'
    assert hashlib.sha256(upstream_config.read_bytes()).hexdigest() == binder['source_sha256']
    assert 'KATI_deprecated_var TARGET_USES_64_BIT_BINDER,All devices use 64-bit binder by default now.' in upstream_config.read_text()
    assert 'TARGET_USES_64_BIT_BINDER' not in (DEVICE / 'BoardConfig.mk').read_text()
    assert binder['bits'] == 64 and binder['deprecated_flag_set'] is False
    source = ROOT / 'runtime/lineage-23.2/slim-profile/references/atv_system.mk'
    upstream = source.read_bytes()
    derivation = contract['system_product_derivation']
    assert hashlib.sha256(upstream).hexdigest() == derivation['source_sha256']
    expected = upstream.decode()
    for name in derivation['removed_direct_package_entries']:
        entry = '    ' + name + ' \\\n'
        assert expected.count(entry) == 1, name
        expected = expected.replace(entry, '')
    derived = (DEVICE / derivation['derived_file']).read_bytes()
    assert derived.decode() == expected
    assert hashlib.sha256(derived).hexdigest() == derivation['derived_sha256']

    body = make_include(DEVICE / 'BoardConfig.mk') + make_include(DEVICE / 'device.mk')
    body += ('dumpvars:\n'
             '\t@printf "%s\\n" "$(TARGET_ARCH)" "$(TARGET_ARCH_VARIANT)" "$(TARGET_CPU_VARIANT)" "$(TARGET_CPU_ABI)" '
             '"$(PRODUCT_CHARACTERISTICS)" "$(PRODUCT_SHIPPING_API_LEVEL)" '
             '"$(BOARD_SYSTEMIMAGE_PARTITION_SIZE)" "$(TARGET_COPY_OUT_VENDOR)" '
             '"$(TARGET_COPY_OUT_PRODUCT)" "$(TARGET_COPY_OUT_SYSTEM_EXT)" '
             '"$(PRODUCT_BUILD_SYSTEM_IMAGE)" "$(PRODUCT_BUILD_BOOT_IMAGE)" '
             '"$(BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE)" "$(BOARD_EROFS_COMPRESSOR)" "$(BOARD_EROFS_COMPRESS_HINTS)"\n')
    variables = ['CT1105_SB_ANDROID16_CONFIG_ONLY=true']
    result = run_make(body, ['dumpvars'], variables)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        'arm', 'armv8-a', 'cortex-a53', 'armeabi-v7a', 'tv', '22', '838860800', 'system/vendor',
        'system/product', 'system/system_ext', 'false', 'false',
        'erofs', 'lz4hc,9', 'device/kaon/ct1105_sb_android16/erofs_compress_hints.txt']
    hints = (DEVICE / 'erofs_compress_hints.txt').read_bytes()
    assert hints == (ANDROID_SOURCE / 'device/google/cuttlefish/shared/erofs_compress_hints.txt').read_bytes() == b'0 .*\\.apex$'
    apps = run_make(make_include(DEVICE / 'device.mk') +
                    'inspect:\n\t@printf "%s\\n" "$(PRODUCT_PACKAGES)"\n', ['inspect'])
    assert apps.returncode == 0, apps.stderr
    assert set(apps.stdout.split()) == {'HomePanelTV', 'HomeBrowserTV', 'RemoteHangulIME'}
    assert contract['korean_remote_IME_module']['product_package_selected'] is True
    assert run_make(body, ['dumpvars']).returncode != 0
    rejected = []
    for goal in ['systemimage', 'bootimage', 'recoveryimage', 'vendorimage',
                 'target-files-package', 'otapackage', 'bacon', 'flash', 'update',
                 'userdataimage', 'superimage', 'droid']:
        result = run_make(body, [goal], variables)
        assert result.returncode != 0 and 'targets are disabled' in result.stderr, goal
        rejected.append(goal)
    result = run_make(body, ['dumpvars', 'systemimage'], variables)
    assert result.returncode != 0 and 'targets are disabled' in result.stderr
    result = run_make(make_include(DEVICE / 'Android.mk') + 'all:\n\t@true\n',
                      ['all'], ['TARGET_DEVICE=ct1105_sb_android16'])
    assert result.returncode != 0 and 'full module build is not enabled' in result.stderr

    offline = ['CT1105_SB_ANDROID16_OFFLINE_BUILD=true']
    result = run_make(body, ['dumpvars'], offline)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-5:] == ['true', 'false', 'erofs', 'lz4hc,9', 'device/kaon/ct1105_sb_android16/erofs_compress_hints.txt']
    offline_body = body + 'systemimage HomePanelTV:\n\t@true\n'
    result = run_make(offline_body, [], offline)
    assert result.returncode != 0 and 'requires an explicit' in result.stderr
    release_query = ['CALLED_FROM_SETUP=true', 'DUMP_MANY_VARS=PRODUCT_RELEASE_CONFIG_MAPS']
    result = run_make(offline_body, [], offline + release_query)
    assert result.returncode == 0, result.stderr
    for query in [[], ['CALLED_FROM_SETUP=true'], ['DUMP_MANY_VARS=PRODUCT_RELEASE_CONFIG_MAPS'],
                  ['CALLED_FROM_SETUP=false', 'DUMP_MANY_VARS=PRODUCT_RELEASE_CONFIG_MAPS'],
                  ['CALLED_FROM_SETUP=true', 'DUMP_MANY_VARS=PRODUCT_RELEASE_CONFIG_MAPS TARGET_ARCH'],
                  ['CALLED_FROM_SETUP=true', 'DUMP_MANY_VARS=TARGET_ARCH']]:
        result = run_make(offline_body, [], offline + query)
        assert result.returncode != 0 and 'requires an explicit' in result.stderr, query
    result = run_make(offline_body, ['bootimage'], offline + release_query)
    assert result.returncode != 0 and 'offline build permits' in result.stderr
    # soong_ui's Kati cleanspec pass (-f build/make/core/cleanbuild.mk) reads the board with no goals and with
    # SOONG_MAKEVARS_MK + TARGET_DEVICE_DIR but no SOONG_ANDROID_MK (ui/build/kati.go runKatiCleanSpec); the main pass
    # (runKatiBuild) also sets SOONG_ANDROID_MK, so an empty-goal main pass and every other empty-goal evaluation stay rejected.
    kati_vars = ['SOONG_MAKEVARS_MK=out/soong/make_vars-lineage_ct1105_sb_tv.mk',
                 'TARGET_DEVICE_DIR=device/kaon/ct1105_sb_android16']
    cleanspec = run_make(offline_body, [], offline + kati_vars)
    assert cleanspec.returncode == 0, cleanspec.stderr
    main_pass = run_make(offline_body, [], offline + kati_vars + ['SOONG_ANDROID_MK=out/soong/Android-lineage_ct1105_sb_tv.mk'])
    assert main_pass.returncode != 0 and 'requires an explicit' in main_pass.stderr
    result = run_make(offline_body, ['bootimage'], offline + kati_vars)
    assert result.returncode != 0 and 'offline build permits' in result.stderr
    result = run_make(offline_body, [], offline + kati_vars[1:])
    assert result.returncode != 0 and 'requires an explicit' in result.stderr
    for goal in ['systemimage', 'HomePanelTV']:
        assert run_make(offline_body, [goal], offline).returncode == 0
    ninja_source = ANDROID_SOURCE / 'build/make/core/ninja_config.mk'
    assert ninja_source.is_file(), 'Pinned full source ninja_config.mk is required'
    kati_body = ('HOST_OS := linux\n' + make_include(DEVICE / 'BoardConfig.mk') +
                 'ORIGINAL_MAKECMDGOALS := $(MAKECMDGOALS)\n' + make_include(ninja_source) +
                 'HomePanelTV systemimage:\n\t@printf "%s\\n" "$(KATI_GOALS)" "$(NINJA_GOALS)"\n')
    for goal in ['HomePanelTV', 'systemimage']:
        result = run_make(kati_body, [goal], offline)
        assert result.returncode == 0 and result.stdout.splitlines() == [goal, goal], result.stderr
    for goal in ['bootimage', 'recoveryimage', 'vendorimage', 'otapackage',
                 'target-files-package', 'flash', 'update', 'userdataimage', 'superimage', 'droid', 'bacon']:
        result = run_make(offline_body, [goal], offline)
        assert result.returncode != 0 and 'offline build permits' in result.stderr, goal
    assert run_make(offline_body, ['systemimage', 'bootimage'], offline).returncode != 0
    result = run_make(make_include(DEVICE / 'Android.mk') + 'systemimage:\n\t@true\n',
                      ['systemimage'], offline + ['TARGET_DEVICE=ct1105_sb_android16'])
    assert result.returncode == 0, result.stderr

    product_body = ('inherit-product =\n' + make_include(DEVICE / 'lineage_ct1105_sb_tv.mk') +
                    make_include(DEVICE / 'atv_system_slim.mk') +
                    'inspect:\n\t@printf "%s\\n" "$(PRODUCT_IS_ATV)" '
                    '"$(PRODUCT_SUPPORTS_TUNER)" "$(PRODUCT_SUPPORTS_CAMERA)" '
                    '"$(PRODUCT_PACKAGES)" "$(PRODUCT_PROPERTY_OVERRIDES)"\n')
    default = run_make(product_body, ['inspect'])
    assert default.returncode == 0, default.stderr
    fields = default.stdout.splitlines()
    assert fields[0:2] == ['true', 'false']
    packages = fields[3].split()
    assert 'cameraserver' in packages and 'CameraExtensionsProxy' in packages
    assert 'libmedia_tv_tuner' not in packages
    assert not set(derivation['removed_direct_package_entries']) & set(packages)
    assert {'KeyChain', 'CertInstaller', 'PackageInstaller_tv', 'VpnDialogs'} <= set(packages)
    no_camera = run_make(product_body, ['inspect'], ['CT1105_SB_ANDROID16_WITHOUT_CAMERA=true'])
    assert no_camera.returncode == 0, no_camera.stderr
    fields = no_camera.stdout.splitlines()
    assert fields[2] == 'false'
    assert 'cameraserver' not in fields[3].split()
    assert 'config.disable_cameraservice=true' in fields[4].split()
    for flag in ('full_product_configuration_evaluated', 'full_dependency_closure_verified',
                 'firmware_build_enabled', 'device_runtime_verified', 'flash_ready'):
        assert contract[flag] is False, flag
    return {
        'status': 'passed',
        'scope': 'local_Make_evaluation_upstream_derivation_and_build_guards_only',
        'package_entries_removed': derivation['removed_direct_package_entries'],
        'lineage_package_entries_removed': lineage_removed,
        'lineage_exact_upstream_derivations_verified': True,
        'lineage_make_package_and_copy_differences_verified': True,
        'lineage_soong_exports': lineage_exports,
        'rejected_build_goals': rejected,
        'mixed_goal_rejected': True,
        'module_build_rejected': True,
        'offline_build_requires_explicit_flag': True,
        'offline_system_and_app_goals_allowed': True,
        'offline_empty_goal_rejected': True,
        'offline_exact_internal_release_map_empty_goal_allowed': True,
        'offline_kati_cleanspec_pass_allowed': True,
        'system_filesystem': 'erofs lz4hc,9, .apex uncompressed (Cuttlefish hint file)',
        'offline_main_pass_empty_goal_rejected': True,
        'offline_other_internal_empty_goal_queries_rejected': True,
        'offline_app_and_system_goals_survive_Kati_filter': True,
        'offline_boot_recovery_OTA_flash_rejected': True,
        'camera_opt_out_default_off': True,
        'upstream_64bit_Binder_default_verified': True,
        'deprecated_Binder_board_flag_absent': True,
        'local_app_package_entries': sorted(apps.stdout.split()),
        'full_Android_product_graph_evaluated': False,
        'device_modified': False,
        'flash_ready': False,
    }


if __name__ == '__main__':
    print(json.dumps(check(), ensure_ascii=False, indent=2))
