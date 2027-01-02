import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).parents[1]
ASSET = 'KT-TableTV-OneClick-macOS' if os.uname().sysname == 'Darwin' else 'KT-TableTV-OneClick-Linux-x64'
SUPPORTED = os.uname().sysname == 'Darwin' or (os.uname().sysname, os.uname().machine) == ('Linux', 'x86_64')


@unittest.skipUnless(SUPPORTED, 'launcher supports macOS and Linux x86_64 only')
class OneLineLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.release = Path(self.temp.name) / 'release dir'
        self.release.mkdir()
        self.home = Path(self.temp.name) / 'work dir'
        self.binary = b'#!/bin/sh\nprintf "%s|" "$CT1105_ONECLICK_HOME" "$@"\n'
        (self.release / ASSET).write_bytes(self.binary)
        self.write_sum(hashlib.sha256(self.binary).hexdigest())

    def write_sum(self, digest):
        (self.release / (ASSET + '.sha256')).write_text(f'{digest}  {ASSET}\n')

    def invoke(self, *arguments, run=True, piped=False, name='KT-TableTV.sh'):
        environment = {**os.environ, 'CT1105_RELEASE_BASE_URL': self.release.as_uri(), 'CT1105_ONECLICK_HOME': str(self.home)}
        environment.pop('CT1105_RELEASE_TAG', None)
        environment['CT1105_NO_RUN'] = '0' if run else '1'
        script = ROOT / name
        if piped:
            return subprocess.run(['/bin/sh', '-s', '--', *arguments], input=script.read_bytes(), env=environment, capture_output=True)
        return subprocess.run(['/bin/sh', str(script), *arguments], stdin=subprocess.DEVNULL, env=environment, capture_output=True)

    def installed(self):
        return self.home / 'bin' / ASSET

    def test_downloads_verifies_and_keeps_executable(self):
        result = self.invoke(run=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(self.installed().read_bytes(), self.binary)
        self.assertTrue(os.access(self.installed(), os.X_OK))

    def test_reuses_verified_copy_without_downloading_again(self):
        self.invoke(run=False)
        (self.release / ASSET).unlink()
        result = self.invoke(run=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode())

    def test_replaces_stale_copy(self):
        self.installed().parent.mkdir(parents=True)
        self.installed().write_bytes(b'old')
        self.assertEqual(self.invoke(run=False).returncode, 0)
        self.assertEqual(self.installed().read_bytes(), self.binary)

    def test_rejects_wrong_hash_and_installs_nothing(self):
        self.write_sum('0' * 64)
        result = self.invoke(run=False)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.installed().exists())
        self.assertFalse((self.home / 'bin' / (ASSET + '.new')).exists())

    def test_rejects_malformed_hash_file(self):
        (self.release / (ASSET + '.sha256')).write_text('<html>not found</html>\n')
        self.assertEqual(self.invoke(run=False).returncode, 1)
        self.assertFalse(self.installed().exists())

    def test_missing_release_fails(self):
        (self.release / (ASSET + '.sha256')).unlink()
        self.assertEqual(self.invoke(run=False).returncode, 1)

    def test_piped_script_never_feeds_itself_to_the_executable(self):
        result = self.invoke('selftest', 'two words', piped=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        # With a terminal the executable runs on /dev/tty; without one the launcher only reports the path.
        if b'selftest' in result.stdout:
            self.assertIn(f'{self.home}|selftest|two words|'.encode(), result.stdout)
        else:
            self.assertIn(str(self.installed()).encode(), result.stdout)

    def test_oneclick_shortcuts_use_usb_installer(self):
        for name in ('KT-TableTV-OneClick.sh', 'KT-TableTV-OneClick.command'):
            with self.subTest(name=name):
                result = self.invoke(name=name, run=False)
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                self.assertEqual(self.installed().read_bytes(), self.binary)
                result = self.invoke('--verify', 'folder with spaces', name=name)
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                self.assertIn(b'|--verify|folder with spaces|', result.stdout)

    def test_powershell_launcher_is_ascii_and_points_at_same_release(self):
        text = (ROOT / 'KT-TableTV.ps1').read_bytes()
        text.decode('ascii')
        shell = (ROOT / 'KT-TableTV.sh').read_text(encoding='utf-8')
        for needle in ('https://github.com/dasjjl-svg/KT_TABLE_TV', 'v1.1.8'):
            self.assertIn(needle.encode(), text)
            self.assertIn(needle, shell)


if __name__ == '__main__': unittest.main()
