"""Exercise migration on ordinary temporary files. No connected device is used."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import subprocess
import unittest

HERE = Path(__file__).resolve().parent


class USBUpgrade(unittest.TestCase):
    def setUp(self):
        self.scratch = TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        for s in ('system/etc/ct1105', 'data/misc/adb', 'data/system', 'tmp/mesa_vendor_lib'):
            (self.root / s).mkdir(parents=True)

    def run_sh(self, code):
        subprocess.run(['sh', '-eu'], cwd=self.root, input=code, text=True, check=True)

    def test_early(self):
        text = (HERE / 'early.sh').read_text()
        line = b'sample legacy authorization'
        text = re.sub(r'[a-f0-9]{64}', sha256(line).hexdigest(), text)
        text = text.replace('/data/', './data/').replace('src=/system/', 'src=./system/')
        code = """patches=./tmp
kmsg=./warning
chown() { return 0; }
chcon() { return 0; }
sha256sum() { python3 -c 'import hashlib,sys;print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest()," -")'; }
""" + text
        driver = self.root / 'tmp/mesa_vendor_lib/libgallium_dri.so'
        driver.write_bytes(b'old')
        (self.root / 'system/etc/ct1105/libgallium_dri.so').write_bytes(b'new')
        keys = self.root / 'data/misc/adb/adb_keys'
        keys.write_bytes(b'first entry\n'+line+b'\nother * $ entry\n')
        self.run_sh(code)
        self.assertEqual(keys.read_bytes(), b'first entry\nother * $ entry\n')
        self.assertEqual(driver.read_bytes(), b'new')
        keys.write_bytes(line+b'\n')
        self.run_sh(code)
        self.assertEqual(keys.read_bytes(), line+b'\n')
        self.assertFalse((self.root / 'warning').exists())

    def test_apps(self):
        text = (HERE / 'apps.sh').read_text().replace('/data/system/', './data/system/')
        text = text.replace('=/system/', '=./system/').replace(' /system/', ' ./system/')
        code = """hp_apk=./home
hb_apk=./browser
ime_apk=./ime
rk_apk=./remote
cmd() { echo "$*" >> calls; }
log_warn() { echo "$*" >> warnings; }
settings() { echo "$*" >> calls; }
stat() { wc -c < "$3" | tr -d ' '; }
pm() {
    if [ "$1" = path ]; then
        if [ -f "active-$4" ]; then echo "package:active-$4"; fi
        return 0
    fi
    [ "$1 $2 $3 $4 $5" = "install --user 0 -r -S" ] || return 1
    cat > pending
    [ "$(stat -c %s pending)" = "$6" ] || return 1
    dst=$(cat pending)
    if [ -e fail-settings ] && [ "$dst" = com.android.tv.settings ]; then return 1; fi
    mv pending "active-$dst"
    echo "$dst" >> installed
}
""" + text
        settings = 'system/system_ext/priv-app/TvSettingsTwoPanel/TvSettingsTwoPanel.apk'
        apps = {'home':'org.ct1105.homepanel.tv', 'browser':'org.ct1105.homebrowser.tv',
                'ime':'org.ct1105.input.tv', 'remote':'org.ct1105.remotekeys.tv',
                settings:'com.android.tv.settings',
                'system/etc/ct1105/Ct1105MicCorner.apk':'org.ct1105.systemui.miccorner',
                'system/etc/ct1105/Ct1105TvSettingsDietRuntime.apk':'org.ct1105.tvsettings.diet',
                'system/etc/ct1105/WifiRetry.apk':'org.ct1105.wifi.retry',
                'system/etc/ct1105/CT1105Player.apk':'org.ct1105.av1player'}
        for file, pkg in apps.items():
            path = self.root / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(pkg)
        (self.root / 'active-org.ct1105.homepanel.tv').write_text(apps['home'])
        (self.root / 'active-com.android.tv.settings').write_text('older')
        (self.root / 'data/system/ct1105-usb-111-org.ct1105.remotekeys.tv').touch()
        (self.root / 'data/system/ct1105-usb-113-org.ct1105.tvsettings.diet').touch()
        (self.root / 'active-org.ct1105.remotekeys.tv').write_text('old remote')
        for marker, pkg in [('114', 'remotekeys'), ('111', 'homebrowser'), ('111', 'voice')]:
            (self.root / f'data/system/ct1105-usb-{marker}-org.ct1105.{pkg}.tv').touch()
        (self.root / 'data/system/ct1105-usb-114-org.ct1105.tvsettings.diet').touch()
        # All four new APKs must still be checked on a previously updated TV.
        for package in (apps['home'], apps['remote'], 'org.ct1105.tvsettings.diet'):
            (self.root / f'data/system/ct1105-usb-116-{package}').touch()
        (self.root / 'data/system/ct1105-usb-114-com.android.tv.settings').touch()
        fail = self.root / 'fail-settings'
        fail.touch()
        self.run_sh(code)
        log = self.root / 'installed'
        self.assertNotIn('org.ct1105.tvsettings.diet', log.read_text())
        fail.unlink()
        self.run_sh(code)
        result = log.read_text().splitlines()
        self.assertCountEqual(result, set(apps.values()) - {apps['home']})
        for package in (apps['home'], apps['remote'], 'org.ct1105.tvsettings.diet', apps[settings]):
            self.assertTrue((self.root / f'data/system/ct1105-usb-117-{package}').is_file())
        self.assertLess(result.index('com.android.tv.settings'), result.index('org.ct1105.tvsettings.diet'))
        self.run_sh(code)
        self.assertEqual(log.read_text().splitlines(), result)
        calls = (self.root / 'calls').read_text()
        self.assertIn('overlay enable --user 0 org.ct1105.wifi.retry', calls)
        self.assertIn('overlay enable --user 0 org.ct1105.systemui.miccorner', calls)
        self.assertNotIn('org.ct1105.voice.tv', result)
        (self.root / 'active-org.ct1105.voice.tv').write_text('older')
        (self.root / 'system/etc/ct1105/VoiceServiceTV.apk').write_text('org.ct1105.voice.tv')
        self.run_sh(code)
        self.assertEqual(log.read_text().splitlines(), result + ['org.ct1105.voice.tv'])
        self.assertIn('overlay set-priority --user 0 org.ct1105.tvsettings.diet highest', calls)
        self.assertEqual(calls.count('put global enable_freeform_support 1'), 1)


if __name__ == '__main__':
    unittest.main()
