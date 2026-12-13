import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
from unittest import mock
import uuid

import dumpvars


@unittest.skipUnless(dumpvars.LOCK.is_file(), "Requires local LineageOS 23.2 source checkout")
class FinderReceiptTests(unittest.TestCase):
    def setUp(self):
        self.verification = {'source_lock_sha256': dumpvars.LOCK_SHA256,
                             'selected_projects_sha256': 'b'*64, 'lfs_verification_sha256': 'c'*64}
        self.inputs = {'device/kaon/ct1105_sb_android16/BoardConfig.mk': 'd'*64}
        self.layout = 'e'*64
        self.receipt = {'image': dumpvars.IMAGE, 'overlay_unmounted': True, 'build_started': True,
                        'status': 'dumpvars_passed', 'exit_code': 0,
                        'source_verification': copy.deepcopy(self.verification),
                        'guest_artifacts': '/work/android16-config/dumpvars-20261114T032113Z-780b0b',
                        'configuration_evaluated_and_values_verified': True, 'container_absent': True,
                        'termination_verified': True, 'source_layout_sha256': self.layout,
                        'overlay_input_sha256': self.inputs}

    def decide(self):
        return dumpvars.finder_cache_eligibility(self.receipt, self.verification, self.inputs, self.layout)

    def test_identical_finished_configuration_is_eligible(self):
        self.assertEqual(self.decide(), {'eligible': True})

    def test_failed_config_can_reuse_tools_but_not_database(self):
        self.receipt.update(status='dumpvars_failed', exit_code=2)
        self.assertEqual(self.decide()['reason'], 'source_configuration_not_successfully_finished')

    def test_unverified_finished_state_or_changed_inputs_skips_database(self):
        original = copy.deepcopy(self.receipt)
        for field, value in [('container_absent', False), ('termination_verified', False),
                             ('configuration_evaluated_and_values_verified', False),
                             ('overlay_input_sha256', {'other': 'x'}), ('source_layout_sha256', 'f'*64)]:
            self.receipt = dict(original, **{field: value})
            self.assertFalse(self.decide()['copied'])

    def test_changed_source_or_image_is_not_a_valid_tool_cache_either(self):
        self.receipt['image'] = 'other'
        with self.assertRaises(ValueError): self.decide()


class FinderCopyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name).resolve()
        self.source, self.target = root/'source', root/'target'
        (self.source/'out/.module_paths').mkdir(parents=True)
        (self.target/'out').mkdir(parents=True)
        self.params = copy.deepcopy(dumpvars.FINDER_PARAMS)
        self.db = self.source/'out/.module_paths/files.db'
        self.write_database()
        (self.source/'out/.module_paths/Android.bp.list').write_text('must not be copied')
        (self.source/'out/soong.variables').write_text('must not be copied')

    def write_database(self):
        self.db.write_bytes(b'Android finder version 1\n' + json.dumps(self.params).encode() + b'\n[]\n')

    def execute(self):
        output = []
        namespace = {'source': self.source, 'target': self.target, 'expected': dumpvars.FINDER_PARAMS,
                     'json': json, 'hashlib': hashlib, 'stat': stat, 'os': os, 'uuid': uuid,
                     'print': output.append}
        with mock.patch.object(os, 'chown'):
            exec(dumpvars.FINDER_COPY_BODY, namespace)
        return json.loads(output[0])

    def test_copies_only_database_and_rechecks_actual_digest(self):
        result = self.execute()
        raw = self.db.read_bytes()
        self.assertTrue(result['copied'])
        self.assertEqual(result['source_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result['source_sha256'], result['copied_sha256'])
        self.assertEqual((self.target/'out/.module_paths/files.db').read_bytes(), raw)
        self.assertEqual(sorted(str(p.relative_to(self.target/'out')) for p in (self.target/'out').rglob('*')),
                         ['.module_paths', '.module_paths/files.db'])

    def test_old_random_hostname_skips_database(self):
        self.params['FilesystemView'] = 'builder@oldrandom'
        self.write_database()
        self.assertEqual(self.execute(), {'copied': False, 'reason': 'finder_parameters_differ'})
        self.assertFalse((self.target/'out/.module_paths').exists())

    def test_any_parameter_change_or_extra_key_skips_database(self):
        for change in ({'RootDirs': ['external']}, {'extra': True}, {'FollowSymlinks': 0}):
            self.params = dict(dumpvars.FINDER_PARAMS, **change)
            self.write_database()
            self.assertFalse(self.execute()['copied'])

    def test_existing_target_directory_is_preserved(self):
        target = self.target/'out/.module_paths'
        target.mkdir()
        (target/'files.db').write_text('preserve')
        with self.assertRaisesRegex(RuntimeError, 'Preserving'): self.execute()
        self.assertEqual((target/'files.db').read_text(), 'preserve')

    def test_database_symlink_is_rejected(self):
        original = self.db.with_name('original')
        self.db.rename(original)
        self.db.symlink_to(original.name)
        with self.assertRaises(OSError): self.execute()

    def test_oversize_database_is_rejected_before_copy(self):
        with self.db.open('r+b') as handle: handle.truncate(256*1024**2 + 1)
        with self.assertRaisesRegex(RuntimeError, '256MiB'): self.execute()
        self.assertFalse((self.target/'out/.module_paths').exists())

    def test_changed_source_during_copy_is_rejected(self):
        real_fstat = os.fstat
        count = 0
        def changed(fd):
            nonlocal count
            count += 1
            if count == 2:
                with self.db.open('ab') as handle: handle.write(b'changed')
            return real_fstat(fd)
        with mock.patch.object(os, 'fstat', side_effect=changed), \
                self.assertRaisesRegex(RuntimeError, 'changed during copy'):
            self.execute()
        self.assertFalse((self.target/'out/.module_paths/files.db').exists())


if __name__ == '__main__':
    unittest.main()
