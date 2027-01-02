"""pin_release.py on a made-up release. The real source file is only read."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
import pin_release  # noqa: E402

IMAGE = b'ANDROID!' + b'x' * (pin_release.BL31_START - 8) + bytes(pin_release.BL31_BYTES) + b'y' * 1000


class PinReleaseTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / 'ct1105').mkdir()
        (self.root / 'ct1105.img').write_bytes(b'ANDROID!installer')
        self.files({'system.img': b'system', 'boot-bw.img': IMAGE + b'boot'})
        (self.root / 'kttvboot.img').write_bytes(IMAGE)
        self.source = pin_release.SOURCE.read_text('utf-8')

    def files(self, files):
        lines = ['# sha256, bytes, file, partition']
        for name, data in files.items():
            (self.root / 'ct1105' / name).write_bytes(data)
            lines.append(f'{hashlib.sha256(data).hexdigest()} {len(data)} {name} target')
        (self.root / 'ct1105/manifest.txt').write_text('\n'.join(lines) + '\n')

    def test_all_pins_are_written(self):
        text = pin_release.apply_pins(self.source, pin_release.release_pins(self.root))
        manifest = hashlib.sha256((self.root / 'ct1105/manifest.txt').read_bytes()).hexdigest()
        for part in (f'String MANIFEST = "{manifest}";',
                     f'String INSTALLER = "{hashlib.sha256(b"ANDROID!installer").hexdigest()}";',
                     'installer.length() != 17L)',
                     f'String BW_INSTALLER = "{hashlib.sha256(IMAGE).hexdigest()}";',
                     f'long BW_INSTALLER_BYTES = {len(IMAGE)}L;'):
            self.assertEqual(text.count(part), 1, part)
        self.assertEqual(len(text.splitlines()), len(self.source.splitlines()))
        self.assertEqual(pin_release.apply_pins(text, pin_release.release_pins(self.root)), text)

    def test_release_without_bw(self):
        (self.root / 'kttvboot.img').unlink()
        with self.assertRaisesRegex(ValueError, 'belong together'):
            pin_release.release_pins(self.root)
        self.files({'system.img': b'system'})
        text = pin_release.apply_pins(self.source, pin_release.release_pins(self.root))
        self.assertIn('String BW_INSTALLER = "";', text)
        self.assertIn('long BW_INSTALLER_BYTES = 0L;', text)

    def test_wrong_files_are_refused(self):
        filled = bytearray(IMAGE)
        filled[pin_release.BL31_START + pin_release.BL31_BYTES - 1] = 1
        (self.root / 'kttvboot.img').write_bytes(filled)
        with self.assertRaisesRegex(ValueError, 'must have zeros'):
            pin_release.release_pins(self.root)
        (self.root / 'kttvboot.img').write_bytes(IMAGE)
        (self.root / 'ct1105/system.img').write_bytes(b'sYstem')
        with self.assertRaisesRegex(ValueError, 'not the file in manifest'):
            pin_release.release_pins(self.root)
        self.files({'system.img': b'system', 'boot-bw.img': IMAGE})
        (self.root / 'ct1105.img').write_bytes(b'nothing')
        with self.assertRaisesRegex(ValueError, 'not a boot image'):
            pin_release.release_pins(self.root)


if __name__ == '__main__':
    unittest.main()
