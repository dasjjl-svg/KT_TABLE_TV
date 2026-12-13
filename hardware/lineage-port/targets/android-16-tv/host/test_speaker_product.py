"""Verify both display variants occupy the normal kernel slots in a speaker release."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_homepanel_product as product


class SpeakerProductTest(unittest.TestCase):
    def exercise(self, corrupt=None):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source, work, stage = (root / name for name in ('input', 'work', 'stage'))
            for directory in (source, work, stage):
                directory.mkdir()
            release = {}
            for name in product.SPEAKER_RELEASE:
                data = name.encode()
                release[name] = sha256(data).hexdigest()
                (source / name).write_bytes(b'wrong' if name == corrupt else data)
                if name.endswith('-speaker.dtb'):
                    (source / name.replace('-speaker.dtb', '.dtb')).write_bytes(b'ordinary DTB')
            receipt = {'kernel': {'kernel/' + n.replace('-speaker.dtb', '.dtb'): ''
                                  for n in release if n != 'ct1105_amp_ctl'}}
            with patch.dict(product.SPEAKER_RELEASE, release):
                product.install_speaker_kernel(source, stage, work, receipt)
            for name in release:
                if name == 'ct1105_amp_ctl':
                    target = work / name
                else:
                    key = 'kernel/' + name.replace('-speaker.dtb', '.dtb')
                    target = stage / key
                    self.assertEqual(receipt['kernel'][key], release[name])
                self.assertEqual(target.read_bytes(), name.encode())

    def test_selects_both_speaker_dtbs_and_matching_cli(self):
        self.exercise()

    def test_rejects_wrong_kernel_either_dtb_or_cli(self):
        for member in product.SPEAKER_RELEASE:
            with self.subTest(member=member), self.assertRaisesRegex(ValueError, 'Unverified speaker component'):
                self.exercise(member)


if __name__ == '__main__':
    unittest.main()
