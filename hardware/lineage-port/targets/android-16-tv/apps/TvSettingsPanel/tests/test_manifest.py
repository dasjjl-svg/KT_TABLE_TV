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
    def test_only_one_private_boot_receiver_added(self):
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

        # Compare the entire decoded document, including permissions and all old components.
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
