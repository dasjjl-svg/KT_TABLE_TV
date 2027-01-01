"""Set INPUT_APK and BUILD_TOOLS to run the binary XML test on a pinned host APK."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build import add_boot_receiver


class ManifestTest(unittest.TestCase):
    def test_unknown_manifest_is_rejected(self):
        with self.assertRaises(ValueError):
            add_boot_receiver(b'<manifest/>')

    @unittest.skipUnless(os.environ.get('INPUT_APK') and os.environ.get('BUILD_TOOLS'),
                         'Set INPUT_APK and BUILD_TOOLS for the aapt2 comparison')
    def test_only_expected_private_components_and_nearby_permissions(self):
        def tree(apk):
            return subprocess.check_output(
                [Path(os.environ['BUILD_TOOLS']) / 'aapt2', 'dump', 'xmltree',
                 apk, '--file', 'AndroidManifest.xml'], text=True).splitlines()

        source = Path(os.environ['INPUT_APK'])
        with zipfile.ZipFile(source) as archive:
            manifest = add_boot_receiver(archive.read('AndroidManifest.xml'))
        with self.assertRaises(ValueError):
            add_boot_receiver(manifest)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'manifest.apk'
            with zipfile.ZipFile(target, 'w') as archive:
                archive.writestr('AndroidManifest.xml', manifest)
            before, after = tree(source), tree(target)

        def at(rows, name):
            i, = [i for i, line in enumerate(rows) if f'"{name}"' in line]
            return i

        # Derive every allowed change from the signed host's original declarations.
        pos = at(before, 'android.permission.BLUETOOTH')
        added = []
        for suffix in ('_CONNECT', '_SCAN'):
            added.extend([before[pos - 1], before[pos].replace('BLUETOOTH"', 'BLUETOOTH' + suffix + '"')])
        added.append(before[pos].split('android:name(')[0] + 'android:usesPermissionFlags(0x01010644)=0x00010000')
        before[pos+1:pos+1] = added
        factory = 'androidx.core.app.CoreComponentFactory'
        index = at(before, factory)
        before[index] = before[index].replace(factory, 'com.android.tv.settings.ct1105.RemoteComponentFactory')
        original = 'com.android.tv.settings.accessories.AddAccessoryActivity'
        index = at(before, original)
        activity = [before[index+i] for i in (-2, 0, 2, 3, 4, 5, 6)]
        activity[1] = activity[1].replace(original, 'com.android.tv.settings.ct1105.KtPairActivity')
        self.assertIn('android:exported', activity[2])
        activity[2] = activity[2].replace('=true', '=false')
        self.assertIn('=false', activity[2])
        pos = at(before, 'com.android.tv.settings.accessories.BluetoothPairingRequest') - 1
        before[pos:pos] = activity
        old = 'com.android.tv.settings.BootReceiver'
        new = 'com.android.tv.settings.ct1105.PanelBootReceiver'
        index, = [i for i, line in enumerate(before) if f'"{old}"' in line]
        receiver = before[index - 1:index + 6]
        self.assertIn('E: receiver', receiver[0])
        self.assertIn('android:exported', receiver[3])
        self.assertIn('"android.intent.action.BOOT_COMPLETED"', receiver[6])
        receiver[1] = receiver[1].replace(old, new)
        receiver[3] = receiver[3].replace('=true', '=false')
        self.assertIn('=false', receiver[3])
        end = index + 6
        self.assertEqual(after, before[:end] + receiver + before[end:])


if __name__ == '__main__':
    unittest.main()
