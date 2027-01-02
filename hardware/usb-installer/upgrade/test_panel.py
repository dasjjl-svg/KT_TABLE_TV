"""Test the panel migration using only disposable files and a mock root owner."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
HASHES = {
    'ct1105_hdmid': '87f78babf470a092407518b45bad8f9dc2f5c54a5f4dee4087252374f3d60fe4',
    'ct1105_lcd_clock': '82f46f2d7de381beed5b8d60905f4c95156e2d2adee9c8871b0953c4d1c1db7c',
    'ct1105_usb_music': '67bc10346ea426548a0a483aec52b3821b7c34ced0a3682df449df115b56f803',
    'ct1105_pqd': 'da48c5debd46343e475d1ee4268550efccbbffe6245ac200fe6b3bf11117c875',
    'ct1105_qbsd': 'ca054a44cd4a10526a9b23ee1483346559f77bf4945db0e203df8bac85ed7dbc',
    'ct1105_ir': '88954435dc724edac0e2e574a87b678a77fae1c7b5f890de592f1c61a8681142',
    'ct1105_ird': '27e6a9c3f62c9a1dcc69786dd75d95f535796fa1a73c69da32b33dda1abd7090',
    'ntfs3.ko': 'a4e62ef94e0bfe222ec698d7142e547e5126be4a5eab249619c3c065ad8070bf',
    'ct1105_cpu21.sh': '5d6cadc2be78b7f9dd81691f2b4d5ae538b2df4551a835dd5ced2f61eab05fa7',
    'start.sh': '4af32567af2b3a90569b696b7710941f887462c543e905611db4e9da8f6f1adf',
}

MOCK = r"""
stat() {
    [ "$1 $2" = '-c %u:%g:%a' ] || exit 1
    printf '0:0:'
    command stat STAT_FORMAT "$3"
}
chown() { [ "$1" = 0:0 ] && [ -f "$2" ]; }
cat() {
    if [ "${1##*/}" = "$fail" ]; then printf truncated; else command cat "$@"; fi
}
mv() {
    command mv "$@" || return 1
    echo "${3##*/}" >> copies
}
"""


class PanelInstall(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / 'system/etc/ct1105'
        self.dst = self.root / 'data/local/ct1105-panel'
        self.src.mkdir(parents=True)
        self.dst.parent.mkdir(parents=True)
        self.copies = self.root / 'copies'
        self.copies.touch()
        for name, digest in HASHES.items():
            (self.src / name).write_bytes(bytes.fromhex(digest))
        (self.src / 'other.apk').write_bytes(b'ignored')
        script = (HERE / 'panel.sh').read_text()
        self.assertIn('src=/system/etc/ct1105\n', script)
        self.assertIn('dst=/data/local/ct1105-panel\n', script)
        script = script.replace('=/system/', '=./system/').replace('=/data/', '=./data/')
        fmt = '-f %Lp' if sys.platform == 'darwin' else '-c %a'
        self.code = MOCK.replace('STAT_FORMAT', fmt) + script + '\nsync_panel_helpers\n'

    def sync(self, success=True, fail=''):
        self.copies.write_bytes(b'')
        result = subprocess.run(['sh', '-eu', '-c', 'fail=$1\n' + self.code, 'panel-test', fail],
                                cwd=self.root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        self.assertFalse(list(self.dst.glob('.update.*')))
        return self.copies.read_text().splitlines()

    def test_install_and_repair(self):
        self.assertEqual(self.sync(), list(HASHES))
        self.assertEqual({p.name for p in self.dst.iterdir()}, set(HASHES))
        self.assertEqual(self.sync(), [])
        (self.dst / 'ct1105_lcd_clock').write_bytes(b'old')
        (self.dst / 'ntfs3.ko').chmod(0o644)
        (self.dst / 'user-data').write_bytes(b'keep')
        self.assertEqual(self.sync(), ['ct1105_lcd_clock', 'ntfs3.ko'])
        self.assertEqual((self.dst / 'user-data').read_bytes(), b'keep')
        for name in HASHES:
            path = self.dst / name
            self.assertEqual(sha256(path.read_bytes()).digest(), sha256((self.src / name).read_bytes()).digest())
            self.assertEqual(path.stat().st_mode & 0o7777, 0o600 if name == 'ntfs3.ko' else 0o755)

    def test_keep_114_installs_policy_before_start(self):
        self.sync()
        profile = self.dst / 'ct1105_cpu21.sh'
        start = self.dst / 'start.sh'
        profile.unlink()
        start.write_bytes(b'1.1.4')
        account = self.root / 'data/user-settings'
        account.write_bytes(b'keep')
        self.assertEqual(self.sync(False, profile.name), [])
        self.assertFalse(profile.exists())
        self.assertEqual(start.read_bytes(), b'1.1.4')
        self.assertEqual(self.sync(), [profile.name, start.name])
        self.assertEqual(self.sync(), [])
        self.assertEqual(account.read_bytes(), b'keep')

    def test_partial_copy_and_retry(self):
        self.sync()
        for name in ('ct1105_usb_music', 'start.sh'):
            (self.dst / name).write_bytes(b'previous')
        self.assertEqual(self.sync(False, 'ct1105_usb_music'), [])
        for name in ('ct1105_usb_music', 'start.sh'):
            self.assertEqual((self.dst / name).read_bytes(), b'previous')
        self.assertEqual(self.sync(), ['ct1105_usb_music', 'start.sh'])

    def test_empty_source_and_links(self):
        first = self.src / 'ct1105_hdmid'
        first.write_bytes(b'')
        self.assertEqual(self.sync(False), [])
        first.unlink()
        self.assertEqual(self.sync(False), [])
        first.symlink_to(self.src / 'other.apk')
        self.assertEqual(self.sync(False), [])
        first.unlink()
        first.write_bytes(b'valid')
        (self.dst / first.name).symlink_to(first)
        self.assertEqual(self.sync(False), [])
        self.assertEqual(first.read_bytes(), b'valid')

    def test_unsafe_destination(self):
        self.dst.symlink_to(self.src, target_is_directory=True)
        self.assertEqual(self.sync(False), [])
        self.dst.unlink()
        self.dst.mkdir(mode=0o700)
        self.assertEqual(self.sync(False), [])

    def test_release_hashes(self):
        # The standalone source tree ships without compiled helpers.
        base = HERE.parents[3]
        manifest = base / 'work/system/manifest.json'
        if not manifest.is_file():
            self.skipTest('local release manifest unavailable')
        info = json.loads(manifest.read_text())
        if info.get('version') in ('1.1.7', '1.1.8'):
            roles = HERE.parent / 'roles'
            self.assertEqual(info, json.loads((roles / 'layout.json').read_text()))
            table = json.loads((manifest.parent / 'catalog.json').read_text())
            for name, digest in HASHES.items():
                if name == 'ct1105_cpu21.sh':
                    continue
                if name == 'start.sh':
                    digest = '7adfca6033764699b82d4471d1e4241e45e715b6b6e68f5f34e3d36a2e9bdae9'
                dest = './lib/modules/' if name == 'ntfs3.ko' else './bin/ct1105-panel/'
                self.assertEqual(table['vendor'][dest + name][1], digest)
            script = (roles / 'ct1105_voice_boot.sh').read_bytes()
            self.assertEqual(sha256(script).hexdigest(), table['system_ext']['./bin/ct1105_voice_boot.sh'][1])
            policy = HERE.parents[1] / 'lineage-port/targets/android-16-tv/host/panel-helpers/ct1105_cpu21.sh'
            self.assertIn(policy.read_bytes(), script)
            return
        payloads = info['payloads']
        for name, digest in HASHES.items():
            self.assertEqual(payloads['./system/etc/ct1105/' + name], digest)
            binary = (base.parent / 'ct1105-ntfs/build' if name == 'ntfs3.ko' else base / 'helpers') / name
            if binary.is_file():
                self.assertEqual(sha256(binary.read_bytes()).hexdigest(), digest)


if __name__ == '__main__':
    unittest.main()
