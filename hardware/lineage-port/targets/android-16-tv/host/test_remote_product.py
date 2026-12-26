"""Verify the product's IR wake policy and the keylayout copies read by EventHub."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

import build_homepanel_product as product


class RemoteProductTest(unittest.TestCase):
    def setUp(self):
        xml = product.TARGET / 'apps/Ct1105RemoteKeyOverlay/res/xml/global_keys.xml'
        self.current = product.global_keys(ET.parse(xml).getroot())
        self.stock = [
            {'keyCode': 'KEYCODE_' + key, 'component': 'com.google.android.tv/.receiver.GlobalKeyReceiver'}
            for key in ('DVR', 'GUIDE', 'TV', 'TV_INPUT')
        ] + [{'keyCode': 'KEYCODE_PAIRING', 'component': 'com.android.tv.settings/.GlobalKeyReceiver',
              'dispatchWhenNonInteractive': 'true'}]

    def test_only_pairing_wake_flag_changes_and_new_genie_key_wakes_without_dispatch(self):
        product.verify_remote_keys(self.stock, self.current, self.current)
        self.assertEqual(self.stock[-1]['dispatchWhenNonInteractive'], 'true')
        for key_code, attribute, value in (
                ('KEYCODE_PAIRING', 'dispatchWhenNonInteractive', 'true'),
                ('KEYCODE_PAIRING', 'component', 'com.example/.Other'),
                ('KEYCODE_MACRO_4', 'dispatchWhenNonInteractive', 'true'),
                ('KEYCODE_GUIDE', 'component', 'com.example/.Other')):
            edited = [dict(key) for key in self.current]
            next(key for key in edited if key['keyCode'] == key_code)[attribute] = value
            with self.subTest(key=key_code, attr=attribute), self.assertRaises(ValueError):
                product.verify_remote_keys(self.stock, edited, edited)

    def test_only_remote_power_and_assist_aliases_are_remapped(self):
        base = product.TARGET / 'kernel/ct1105-sb/keylayout/Vendor_0001_Product_0001_Version_0100.kl'
        layout = product.TARGET / 'device/kaon/ct1105_sb_android16/hw/hix5hd2-ir.kl'
        product.verify_remote_layout(base, layout)
        with tempfile.TemporaryDirectory() as scratch:
            edited = Path(scratch) / 'kt_ir.kl'
            for scan, wrong in ((116, 'POWER'), (142, 'POWER'), (265, 'MACRO_4'), (102, 'ASSIST')):
                with self.subTest(scan=scan):
                    edited.write_text(''.join(f'key {scan} {wrong} WAKE\n' if line.startswith(f'key {scan} ')
                                              else line for line in layout.read_text().splitlines(keepends=True)))
                    with self.assertRaises(ValueError):
                        product.verify_remote_layout(base, edited)

    def test_boot_seed_replaces_every_stale_eventhub_alias(self):
        board = product.TARGET / 'kernel/ct1105-sb'
        layout = product.TARGET / 'device/kaon/ct1105_sb_android16/hw/hix5hd2-ir.kl'
        script = (board / 'display_v7_prepare.sh').read_text()
        start = script.index('if [ -r "$patches/kt_ir.kl" ]; then')
        install = script[start:script.index('\nfi\n', start) + len('\nfi\n')]
        aliases = ('Vendor_0001_Product_0001_Version_0100.kl', 'Vendor_0001_Product_0001.kl', 'hix5hd2-ir.kl')
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            target = root / 'system/devices/keylayout'
            target.mkdir(parents=True)
            # Redirect Android's /data subtree and device-only ownership/label operations.
            command = 'chown() { :; }\nrestorecon() { :; }\n' + install.replace('/data/system', '"$test_data"/system')
            baseline = board / 'keylayout' / aliases[0]
            for seed in (baseline, layout):
                with self.subTest(seed=seed.name):
                    shutil.copyfile(seed, root / 'kt_ir.kl')
                    for name in aliases:
                        shutil.copyfile(baseline, target / name)
                    subprocess.run(['/bin/sh', '-eu', '-c', command], check=True,
                                   env={**os.environ, 'test_data': scratch, 'patches': scratch, 'kmsg': os.devnull})
                    for name in aliases:
                        if seed == layout:
                            self.assertEqual((target / name).read_bytes(), layout.read_bytes(), name)
                        actual = (target / name).read_text().splitlines()
                        self.assertEqual([row.split() for row in actual if row.startswith('key ')],
                                         [row.split() for row in layout.read_text().splitlines()
                                          if row.startswith('key ')], name)

    def test_pairing_key_target_stays_resolvable_while_bluetooth_follows_the_controller(self):
        # KEYCODE_PAIRING reaches TV Settings' GlobalKeyReceiver, which starts its only
        # CONNECT_INPUT activity without a fallback. The boot script must keep that package's
        # components enabled and gate Bluetooth on the HCI controller instead.
        pairing = next(key for key in self.current if key['keyCode'] == 'KEYCODE_PAIRING')
        package = pairing['component'].split('/')[0]
        self.assertEqual(package, 'com.android.tv.settings')
        script = (product.TARGET / 'kernel/ct1105-sb/voice_boot.sh').read_text()
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            commands = root / 'bin'
            commands.mkdir()
            stub = commands / 'android-command'
            # Android refuses both Bluetooth toggles while the no_bluetooth restriction is set.
            stub.write_text('''#!/bin/sh
cd "$BOOT_TEST" || exit 1
echo "${0##*/} $*" >> calls
case "${0##*/} $*" in
    "pm set-user-restriction --user 0 no_bluetooth 1") : > disallowed ;;
    "pm set-user-restriction --user 0 no_bluetooth 0") rm -f disallowed ;;
    "cmd bluetooth_manager enable"|"cmd bluetooth_manager disable") [ ! -e disallowed ] || exit 255 ;;
esac
exit 0
''')
            stub.chmod(0o755)
            for name in ('am', 'appops', 'cmd', 'device_config', 'getprop', 'ime', 'pm',
                         'renice', 'settings', 'sleep', 'svc', 'wm'):
                (commands / name).symlink_to(stub.name)
            data = root / 'data'
            (data / 'whisper').mkdir(parents=True)
            (data / 'whisper/ggml-base-q5_1.bin').touch()
            (data / 'ct1105_whisperd').symlink_to(stub)
            for old, new in (('PATH=/system/bin:/system/xbin:/vendor/bin', f'PATH="{commands}:/usr/bin:/bin"'),
                             ('/data/local/tmp', str(data)), ('/dev/kmsg', os.devnull),
                             ('/system/product/app/', f'{root}/product/'), ('/data/system/', f'{root}/system/'),
                             ('/sys/', f'{root}/sys/'), ('/dev/i2c-2', str(root / 'no-i2c'))):
                script = script.replace(old, new)
            boot = root / 'voice_boot.sh'
            boot.write_text(script)
            controllers = root / 'sys/class/bluetooth'
            controllers.mkdir(parents=True)
            for controller in (None, 'hci0', 'hci2', None):
                with self.subTest(controller=controller):
                    for node in controllers.iterdir():
                        node.rmdir()
                    if controller:
                        (controllers / controller).mkdir()
                    (root / 'calls').write_text('')
                    subprocess.run(['/bin/sh', str(boot)], check=True, timeout=60,
                                   env={**os.environ, 'BOOT_TEST': scratch})
                    calls = (root / 'calls').read_text().splitlines()
                    self.assertFalse(any(row.startswith('ct1105_whisperd ') for row in calls))
                    self.assertIn(f'pm enable {package}/.accessories.AddAccessoryActivity', calls)
                    self.assertEqual([row for row in calls if row.startswith('pm disable') and package in row], [])
                    self.assertIn('pm enable com.android.bluetooth', calls)
                    self.assertEqual([row for row in calls if row.startswith('pm disable')
                                      and 'com.android.bluetooth' in row.split()], [])
                    self.assertEqual((root / 'disallowed').exists(), controller is None)
                    self.assertEqual('cmd bluetooth_manager enable' in calls, controller is not None)


if __name__ == '__main__':
    unittest.main()
