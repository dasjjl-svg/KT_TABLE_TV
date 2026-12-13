import copy
import difflib
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import time
import types
import unittest
import shlex

import dumpvars
import graph_memory
import offline_build


@unittest.skipUnless(dumpvars.SOURCE.is_dir(), "Requires local LineageOS 23.2 source checkout")
class GraphMemoryOverlayTests(unittest.TestCase):
    def setUp(self):
        self.original = (dumpvars.SOURCE / graph_memory.SOURCE_FILE).read_bytes()
        self.profile = graph_memory.identity(graph_memory.DERIVED_SHA256)
        self.digest = graph_memory.fingerprint(self.profile)

    def test_exact_two_line_transform_and_pinned_digest(self):
        derived = graph_memory.derive(self.original)
        self.assertEqual(hashlib.sha256(derived).hexdigest(), graph_memory.DERIVED_SHA256)
        changes = list(difflib.ndiff(self.original.decode().splitlines(), derived.decode().splitlines()))
        self.assertEqual([line[2:] for line in changes if line.startswith('+ ')],
                         ['\tinvocationEnv["GOMEMLIMIT"] = "5GiB"', '\tinvocationEnv["GOGC"] = "50"'])
        self.assertFalse(any(line.startswith('- ') for line in changes))

    def test_changed_upstream_file_rejected(self):
        with self.assertRaisesRegex(ValueError, 'exact pinned'):
            graph_memory.derive(self.original + b'\n')

    def test_valid_receipts_and_tampering(self):
        graph_memory.validate_receipt(None, None)
        graph_memory.validate_receipt(self.profile, self.digest)
        for profile, digest in ((None, self.digest), (self.profile, None), (self.profile, '0'*64)):
            with self.assertRaises(ValueError): graph_memory.validate_receipt(profile, digest)
        changed = copy.deepcopy(self.profile)
        changed['environment']['GOGC'] = 'off'
        with self.assertRaises(ValueError):
            graph_memory.validate_receipt(changed, graph_memory.fingerprint(changed))

    def test_prepare_writes_only_local_derivation_and_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/'overlay'
            profile, digest = graph_memory.prepare(directory, dumpvars.SOURCE, dumpvars.LOCK)
            self.assertEqual((profile, digest), (self.profile, self.digest))
            self.assertEqual(sorted(path.name for path in directory.iterdir()), ['identity.json', 'soong.go'])
            self.assertEqual(hashlib.sha256((directory/'soong.go').read_bytes()).hexdigest(), graph_memory.DERIVED_SHA256)
        self.assertEqual((dumpvars.SOURCE/graph_memory.SOURCE_FILE).read_bytes(), self.original)

    def test_only_exact_read_only_file_bind_is_allowed(self):
        base = '/work/android16-platform/run-20261114T050000Z-abcdef'
        self.assertEqual(graph_memory.bind_args(base, self.profile, self.digest),
                         ['-v', base+'/host-tool-overlay/soong.go:/source/build/soong/ui/build/soong.go:ro'])
        self.assertEqual(graph_memory.bind_args(base, None, None), [])
        with self.assertRaises(ValueError): graph_memory.bind_args('/tmp/other', self.profile, self.digest)

    def test_output_resume_requires_explicit_same_memory_profile(self):
        inputs = {'local': 'input'}
        layout = 'a'*64
        previous = {'image': dumpvars.IMAGE, 'source_verification': {'source_lock_sha256': dumpvars.LOCK_SHA256},
                    'overlay_input_sha256': inputs, 'platform_compilation_started': True,
                    'overlay_unmounted': True, 'container_absent': True, 'termination_verified': True,
                    'source_layout_sha256': layout, 'status': 'compilation_failed',
                    'output_directory': '/work/android16-platform/run-20261114T050000Z-abcdef/out',
                    'host_tool_overlay': self.profile, 'host_tool_overlay_sha256': self.digest}
        self.assertEqual(offline_build.reusable_guest_directory(previous, inputs, layout, self.digest),
                         previous['output_directory'][:-4])
        with self.assertRaises(ValueError): offline_build.reusable_guest_directory(previous, inputs, layout)
        previous.update(host_tool_overlay=None, host_tool_overlay_sha256=None)
        with self.assertRaises(ValueError):
            offline_build.reusable_guest_directory(previous, inputs, layout, self.digest)

    def test_generated_ninja_environment_verified_and_recorded(self):
        raw = b'build /out/soong/build.lineage_ct1105_sb_tv.ninja: g.bootstrap.build.ninja | $\n\n  env = GOGC=50 GOMEMLIMIT=5GiB \n\nbuild other: phony\n'
        output = []
        namespace = {'raw':raw, 'json':json, 'shlex':shlex, 'hashlib':hashlib, 'print':output.append}
        exec(graph_memory.NINJA_CHECK_BODY, namespace)
        record = json.loads(output[0])
        self.assertTrue(record['verified'])
        self.assertEqual(record['environment'], graph_memory.ENVIRONMENT)
        self.assertEqual(record['bootstrap_ninja_sha256'], hashlib.sha256(raw).hexdigest())
        for bad in (raw.replace(b'5GiB',b'8GiB'),raw.replace(b'GOGC=50',b'GOGC=off'),
                    raw.replace(b'env =',b'other ='),raw.replace(b'GOGC=50',b'GOGC=50 GOGC=50')):
            namespace['raw'] = bad
            with self.assertRaises(RuntimeError): exec(graph_memory.NINJA_CHECK_BODY, namespace)


class NinjaWriteRaceTests(unittest.TestCase):
    valid = (b'build /out/soong/build.lineage_ct1105_sb_tv.ninja: g.bootstrap.build.ninja\n'
             b'  env = GOGC=50 GOMEMLIMIT=5GiB \n\nbuild other: phony\n')

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / 'bootstrap.ninja'
        self.now = time.time()
        self.clock = types.SimpleNamespace(time=lambda: self.now, sleep=lambda seconds: None)
        self.namespace = {'os': os, 'stat': stat, 'time': self.clock, 'shlex': shlex,
                          'json': json, 'hashlib': hashlib}
        exec(graph_memory.NINJA_PARSE + graph_memory.NINJA_READER, self.namespace)
        self.check = self.namespace['check_ninja_file']

    def write(self, raw, age=1):
        self.path.write_bytes(raw)
        os.utime(self.path, (self.now - age, self.now - age))

    def test_recent_empty_file_waits_but_final_check_refuses(self):
        self.write(b'')
        result = self.check(self.path)
        self.assertTrue(result['pending'])
        self.assertFalse(result['verified'])
        self.assertEqual(result['pending_reason'], 'recent_incomplete_write')
        self.assertEqual(result['observed_bytes'], 0)
        with self.assertRaises(RuntimeError): self.check(self.path, required=True)

    def test_recent_partial_environment_waits_then_completed_file_passes_final(self):
        self.write(self.valid[:self.valid.index(b'GOGC=50') + 3])
        self.assertEqual(self.check(self.path)['pending_reason'], 'recent_incomplete_write')
        self.write(self.valid)
        result = self.check(self.path, required=True)
        self.assertTrue(result['verified'])
        self.assertTrue(result['required_final_check'])
        self.assertTrue(result['read_identity_stable'])
        self.assertEqual(result['bootstrap_ninja_sha256'], hashlib.sha256(self.valid).hexdigest())

    def test_stable_wrong_environment_is_not_silently_tolerated(self):
        self.write(self.valid.replace(b'5GiB', b'8GiB'), age=31)
        with self.assertRaisesRegex(RuntimeError, 'environment differs'): self.check(self.path)
        self.write(self.valid.replace(b'5GiB', b'8GiB'))
        self.assertFalse(self.check(self.path)['verified'])
        with self.assertRaisesRegex(RuntimeError, 'environment differs'):
            self.check(self.path, required=True)

    def test_stalled_empty_and_future_timestamp_do_not_get_unbounded_grace(self):
        for age in (31, -60):
            self.write(b'', age=age)
            with self.subTest(age=age), self.assertRaises(RuntimeError): self.check(self.path)

    def test_growth_during_sampling_is_pending_and_final_rejects_it(self):
        self.write(self.valid, age=60)
        def append(_):
            with self.path.open('ab') as stream:
                stream.write(b'build later: phony\n')
        self.clock.sleep = append
        result = self.check(self.path)
        self.assertEqual(result['pending_reason'], 'changed_during_read')
        self.assertFalse(result['verified'])
        with self.assertRaisesRegex(RuntimeError, 'complete stable file'):
            self.check(self.path, required=True)

    def test_replacement_during_read_is_not_accepted_as_verified(self):
        self.write(self.valid, age=60)
        def replace(_):
            self.path.unlink()
            self.path.write_bytes(self.valid.replace(b'GOGC=50', b'GOGC=off'))
        self.clock.sleep = replace
        result = self.check(self.path)
        self.assertEqual(result['pending_reason'], 'changed_during_read')
        self.assertFalse(result['verified'])

    def test_missing_file_allowed_only_while_build_is_running(self):
        result = self.check(self.path)
        self.assertFalse(result['present'])
        self.assertFalse(result['verified'])
        with self.assertRaisesRegex(RuntimeError, 'not_created'): self.check(self.path, required=True)

    def test_invalid_file_types_and_size_do_not_get_write_grace(self):
        destination = self.path.with_name('real.ninja')
        destination.write_bytes(self.valid)
        self.path.symlink_to(destination)
        with self.assertRaises(OSError): self.check(self.path)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaisesRegex(RuntimeError, 'Unexpected generated'): self.check(self.path)
        self.path.unlink()
        with self.path.open('wb') as stream:
            stream.truncate(32 * 1024**2 + 1)
        with self.assertRaisesRegex(RuntimeError, 'Unexpected generated'): self.check(self.path)


if __name__ == '__main__':
    unittest.main()
