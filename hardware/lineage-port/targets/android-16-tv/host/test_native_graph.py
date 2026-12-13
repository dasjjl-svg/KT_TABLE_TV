import hashlib
import copy
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock

import native_graph


def valid_profile():
    value = {'schema': 1, 'name': 'native-arm64-frontend-x86-host-targets',
             'source_file': native_graph.SOURCE_FILE, 'source_lock_sha256': native_graph.LOCK_SHA256,
             'original_sha256': native_graph.SOURCE_SHA256, 'derived_sha256': native_graph.DERIVED_SHA256,
             'native_executable': native_graph.NATIVE_PATH, 'tiny_graph_equivalent': True,
             'full_graph_verified': False, 'binary_bytes': 128}
    for key in ('verification', 'inputs', 'compile', 'selection', 'comparison', 'binary'):
        value[key + '_sha256'] = 'a' * 64
    return value


class NativeGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def elf(self, machine=183, kind=2):
        raw = bytearray(128)
        raw[:7] = b'\x7fELF\x02\x01\x01'
        struct.pack_into('<HHI', raw, 16, kind, machine, 1)
        struct.pack_into('<QQ', raw, 24, 0x400078, 64)
        struct.pack_into('<HHH', raw, 52, 64, 56, 1)
        struct.pack_into('<II6Q', raw, 64, 1, 5, 0, 0x400000, 0x400000, 128, 128, 4096)
        return bytes(raw)

    def check_elf(self, raw):
        path = self.root / 'frontend'
        path.write_bytes(raw)
        return native_graph.verify_arm64_binary(path, hashlib.sha256(raw).hexdigest())

    def test_arm64_exec(self):
        self.assertEqual(self.check_elf(self.elf())['elf_machine'], 183)

    def test_binary_copy_fallback_preserves_source(self):
        source = self.root / 'source'; source.write_bytes(self.elf())
        destination = self.root / 'copy'
        sha = hashlib.sha256(self.elf()).hexdigest()
        with mock.patch.object(native_graph, 'clone_binary', return_value=False):
            result = native_graph.copy_verified_binary(source, destination, sha)
        self.assertEqual(result['method'], 'bounded_copy')
        self.assertEqual(source.read_bytes(), destination.read_bytes())
        with self.assertRaises(ValueError): native_graph.copy_verified_binary(source, destination, sha)

    def test_claimed_clone_still_requires_actual_elf_and_digest(self):
        source = self.root / 'source'; source.write_bytes(self.elf())
        destination = self.root / 'copy'
        sha = hashlib.sha256(self.elf()).hexdigest()
        def bad_clone(src, dst):
            dst.write_bytes(b'corrupt')
            return True
        with mock.patch.object(native_graph, 'clone_binary', side_effect=bad_clone), self.assertRaises(ValueError):
            native_graph.copy_verified_binary(source, destination, sha)
        self.assertEqual(source.read_bytes(), self.elf())

    def test_actual_copy_has_independent_inode(self):
        source = self.root / 'source'; source.write_bytes(self.elf())
        destination = self.root / 'copy'
        native_graph.copy_verified_binary(source, destination, hashlib.sha256(self.elf()).hexdigest())
        self.assertNotEqual(source.stat().st_ino, destination.stat().st_ino)
        destination.write_bytes(b'changed')
        self.assertEqual(source.read_bytes(), self.elf())

    def test_arm64_pie(self):
        self.assertEqual(self.check_elf(self.elf(kind=3))['elf_machine'], 183)

    def test_x86_rejected(self):
        with self.assertRaises(ValueError):
            self.check_elf(self.elf(machine=62))

    def test_relocatable_rejected(self):
        with self.assertRaises(ValueError):
            self.check_elf(self.elf(kind=1))

    def test_dynamic_interpreter_rejected(self):
        raw = bytearray(self.elf())
        struct.pack_into('<I', raw, 64, 3)
        with self.assertRaisesRegex(ValueError, 'interpreter'):
            self.check_elf(bytes(raw))

    def test_missing_or_truncated_load_table_rejected(self):
        with self.assertRaisesRegex(ValueError, 'program headers'):
            self.check_elf(self.elf()[:64])

    def test_entry_outside_load_rejected(self):
        raw = bytearray(self.elf())
        struct.pack_into('<Q', raw, 24, 0x500000)
        with self.assertRaisesRegex(ValueError, 'entry'):
            self.check_elf(bytes(raw))

    def test_load_beyond_file_rejected(self):
        raw = bytearray(self.elf())
        struct.pack_into('<Q', raw, 64 + 32, 4096)
        with self.assertRaisesRegex(ValueError, 'PT_LOAD'):
            self.check_elf(bytes(raw))

    def test_short_or_other_class_rejected(self):
        for raw in (b'not an elf', b'\x7fELF\x01\x01\x01' + bytes(57)):
            with self.subTest(raw=raw[:7]), self.assertRaises(ValueError):
                self.check_elf(raw)

    def test_digest_required(self):
        path = self.root / 'frontend'
        path.write_bytes(self.elf())
        with self.assertRaises(ValueError):
            native_graph.verify_arm64_binary(path, '0' * 64)

    def test_symlink_rejected(self):
        path = self.root / 'original'
        path.write_bytes(self.elf())
        link = self.root / 'link'
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            native_graph.verify_arm64_binary(link, hashlib.sha256(self.elf()).hexdigest())

    def test_oversize_rejected(self):
        path = self.root / 'large'
        path.write_bytes(bytes(65))
        with self.assertRaises(ValueError):
            native_graph.regular_bytes(path, 64)

    def test_source_pin_rejects_unrelated_source(self):
        with self.assertRaises(ValueError):
            native_graph.derive(native_graph.BUILDER_ANCHOR + native_graph.DEPENDENCY_ANCHOR)

    def test_dispatch_keeps_other_edges_and_adds_dependency(self):
        raw = b'prefix\n' + native_graph.BUILDER_ANCHOR + native_graph.DEPENDENCY_ANCHOR + b'suffix\n'
        with mock.patch.object(native_graph, 'SOURCE_SHA256', hashlib.sha256(raw).hexdigest()):
            derived = native_graph.derive(raw)
        self.assertTrue(derived.startswith(b'prefix\n'))
        self.assertTrue(derived.endswith(b'suffix\n'))
        self.assertEqual(derived.count(native_graph.NATIVE_PATH.encode()), 1)
        self.assertIn(b'append(append([]string(nil), i.Implicits...), primaryBuilderFile)', derived)

    def test_duplicate_anchor_rejected(self):
        raw = native_graph.BUILDER_ANCHOR * 2 + native_graph.DEPENDENCY_ANCHOR
        with mock.patch.object(native_graph, 'SOURCE_SHA256', hashlib.sha256(raw).hexdigest()):
            with self.assertRaises(ValueError):
                native_graph.derive(raw)

    def test_missing_dependency_anchor_rejected(self):
        raw = native_graph.BUILDER_ANCHOR
        with mock.patch.object(native_graph, 'SOURCE_SHA256', hashlib.sha256(raw).hexdigest()):
            with self.assertRaises(ValueError):
                native_graph.derive(raw)

    def test_native_identity_and_readonly_mounts(self):
        profile = valid_profile()
        base = '/work/android16-platform/run-20261114T020000Z-abcdef'
        args = native_graph.bind_args(base, profile, native_graph.fingerprint(profile))
        self.assertEqual(args, ['-v', base + '/native-graph/bootstrap.go:/source/' + native_graph.SOURCE_FILE + ':ro',
                                '-v', base + '/native-graph/soong_build:/ct1105-native/soong_build:ro'])

    def test_rehashed_profile_cannot_change_declared_architecture_or_validation(self):
        for key, value in (('name', 'native-arm64-host-targets'), ('full_graph_verified', True),
                           ('tiny_graph_equivalent', False), ('binary_bytes', True), ('extra', True)):
            profile = valid_profile(); profile[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                native_graph.validate_identity(profile, native_graph.fingerprint(profile))

    def test_execution_composite_distinguishes_each_overlay(self):
        values = [native_graph.execution_fingerprint(a, b) for a, b in
                  ((None, None), ('a' * 64, None), (None, 'a' * 64), ('a' * 64, 'a' * 64))]
        self.assertEqual(len(set(values)), 4)

    def test_ninja_requires_builder_and_dependency(self):
        namespace = {'hashlib': hashlib}
        exec(native_graph.NINJA_PARSE, namespace)
        parse = namespace['parse_ninja_environment']
        raw = ('build /out/soong/build.lineage_ct1105_sb_tv.ninja: g.bootstrap | /ct1105-native/soong_build\n'
               '  builder = /ct1105-native/soong_build\n').encode()
        self.assertTrue(parse(raw)['verified'])
        for wrong in (raw.replace(b' | /ct1105-native/soong_build', b''),
                      raw.replace(b'builder = /ct1105-native/soong_build', b'builder = old-soong'), raw + raw):
            with self.assertRaises(RuntimeError): parse(wrong)

    def test_traversal_and_parent_symlink_rejected(self):
        target = self.root / 'target'; target.mkdir()
        (self.root / 'link').symlink_to(target)
        for relative in ('../outside', '/absolute', 'link/file'):
            with self.assertRaises(ValueError): native_graph.bounded_path(self.root, relative)

    def test_changed_stage_and_source_rejected(self):
        source = self.root / 'source'; source.mkdir()
        stage = self.root / 'stage'; stage.mkdir()
        (source / 'file.go').write_bytes(b'original')
        (stage / 'file.go').write_bytes(b'derived')
        (self.root / 'bootstrap.ninja').write_bytes(b'ninja')
        (self.root / 'plugin.go').write_bytes(b'plugin')
        inputs = {'source_files': [{'source': 'file.go', 'destination': 'file.go',
                  'source_sha256': hashlib.sha256(b'original').hexdigest(),
                  'derived_sha256': hashlib.sha256(b'derived').hexdigest(), 'bytes': 7}],
                  'embedded_files': [], 'compiler': {}}
        with mock.patch.object(native_graph, 'BOOTSTRAP_SHA256', hashlib.sha256(b'ninja').hexdigest()), \
                mock.patch.object(native_graph, 'PLUGIN_SHA256', hashlib.sha256(b'plugin').hexdigest()):
            native_graph.verify_inputs(self.root, source, inputs)
            (stage / 'file.go').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'Derived'):
                native_graph.verify_inputs(self.root, source, inputs)
            (stage / 'file.go').write_bytes(b'derived')
            (source / 'file.go').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'Original'):
                native_graph.verify_inputs(self.root, source, inputs)


class NativeReceiptTests(unittest.TestCase):
    def setUp(self):
        self.verification = {'status': 'native_frontend_tiny_graph_verified', 'tiny_graph_equivalent': True,
                             'full_graph_verified': False, 'binaries': {'arm64': {'sha256': 'a' * 64,
                             'bytes': 128, 'elf_machine': 183}}}
        self.inputs = {'bootstrap_sha256': native_graph.BOOTSTRAP_SHA256,
                       'plugin_sha256': native_graph.PLUGIN_SHA256,
                       'declared_host': {'os': 'linux', 'arch': 'amd64', 'HostMusl': False},
                       'original_source_changed': False, 'product_inputs_changed': False,
                       'source_files': [None] * 750, 'embedded_files': [None] * 5,
                       'packages': [None] * 134, 'patches': [None] * 3}
        self.compiled = {'status': 'both_frontends_compiled_not_graph_verified', 'exit_code': 0,
                         'container_absent': True, 'inputs_sha256': native_graph.INPUTS_SHA256,
                         'binaries': copy.deepcopy(self.verification['binaries'])}
        self.selected = {'status': 'exact_source_selection_passed', 'container_absent': True,
                         'original_source_and_compiler_hashes_match': True,
                         'inputs_sha256': native_graph.INPUTS_SHA256,
                         'checks': [{'arch': arch, 'embedded_files': 5, 'matches': True, 'packages': 134,
                                     'selected_go_files': 750} for arch in ('amd64', 'arm64')]}
        self.compared = {'status': 'tiny_graph_commands_and_dependencies_match',
                         'original_amd64_vs_derived_amd64': True, 'derived_amd64_vs_arm64': True,
                         'probe_dependency_errors': 0, 'full_graph_verified': False}

    def check(self):
        native_graph.validate_receipts(self.verification, self.inputs, self.compiled, self.selected, self.compared)

    def test_complete_tiny_only_chain_passes(self):
        self.check()

    def test_compile_only_not_promoted(self):
        self.verification['status'] = 'both_frontends_compiled_not_graph_verified'
        with self.assertRaises(ValueError): self.check()

    def test_failed_or_unterminated_compile_rejected(self):
        for key, value in (('exit_code', 1), ('exit_code', False), ('container_absent', False)):
            original = self.compiled[key]; self.compiled[key] = value
            with self.assertRaises(ValueError): self.check()
            self.compiled[key] = original

    def test_changed_closure_rejected(self):
        self.selected['checks'][1]['selected_go_files'] = 749
        with self.assertRaises(ValueError): self.check()

    def test_changed_host_target_rejected(self):
        self.inputs['declared_host']['arch'] = 'arm64'
        with self.assertRaises(ValueError): self.check()

    def test_mismatched_binary_rejected(self):
        self.compiled['binaries']['arm64']['sha256'] = 'b' * 64
        with self.assertRaises(ValueError): self.check()

    def test_missing_dependency_error_or_non_equivalence_rejected(self):
        for key, value in (('probe_dependency_errors', 1), ('probe_dependency_errors', False),
                           ('original_amd64_vs_derived_amd64', False), ('derived_amd64_vs_arm64', False)):
            original = self.compared[key]; self.compared[key] = value
            with self.assertRaises(ValueError): self.check()
            self.compared[key] = original

    def test_collector_checks_actual_dispatch_binary_and_receipt_chain(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); directory = root / 'native-graph'; directory.mkdir()
            source = root / 'source'; source_file = source / native_graph.SOURCE_FILE
            source_file.parent.mkdir(parents=True)
            raw = native_graph.BUILDER_ANCHOR + native_graph.DEPENDENCY_ANCHOR
            source_file.write_bytes(raw)
            original_sha = hashlib.sha256(raw).hexdigest()
            with mock.patch.object(native_graph, 'SOURCE_SHA256', original_sha):
                derived = native_graph.derive(raw)
            (directory / 'bootstrap.go').write_bytes(derived)
            binary = NativeGraphTests().elf()
            (directory / 'soong_build').write_bytes(binary)
            self.compiled['binaries']['arm64'] = {'sha256': hashlib.sha256(binary).hexdigest(),
                                                 'bytes': len(binary), 'elf_machine': 183}
            self.verification['binaries'] = copy.deepcopy(self.compiled['binaries'])
            inputs_raw = json.dumps(self.inputs).encode(); inputs_sha = hashlib.sha256(inputs_raw).hexdigest()
            self.compiled['inputs_sha256'] = self.selected['inputs_sha256'] = inputs_sha
            records = {'inputs': self.inputs, 'compile': self.compiled, 'selection': self.selected,
                       'comparison': self.compared}
            hashes = {}
            for name, value in records.items():
                data = json.dumps(value).encode(); (directory / (name + '.json')).write_bytes(data)
                hashes[name + '_sha256'] = hashlib.sha256(data).hexdigest()
            self.verification.update(hashes)
            data = json.dumps(self.verification).encode(); (directory / 'verification.json').write_bytes(data)
            hashes['verification_sha256'] = hashlib.sha256(data).hexdigest()
            with mock.patch.object(native_graph, 'INPUTS_SHA256', inputs_sha), \
                    mock.patch.object(native_graph, 'SOURCE_SHA256', original_sha), \
                    mock.patch.object(native_graph, 'DERIVED_SHA256', hashlib.sha256(derived).hexdigest()):
                profile = valid_profile(); profile.update(hashes, binary_sha256=hashlib.sha256(binary).hexdigest())
                (directory / 'profile.json').write_text(json.dumps(profile))
                sha = native_graph.fingerprint(profile)
                record = {'native_graph_frontend': profile, 'native_graph_frontend_sha256': sha,
                          'host_execution_sha256': native_graph.execution_fingerprint(None, sha),
                          'native_graph_runtime': {'verified': True, 'builder': native_graph.NATIVE_PATH,
                                                   'native_frontend_declared_dependency': True}}
                self.assertTrue(native_graph.verify_local_execution(root, record, source)['source_and_dispatch_recomputed'])
                for filename, original in (('bootstrap.go', derived), ('soong_build', binary), ('verification.json', data)):
                    path = directory / filename; path.write_bytes(original + b'changed')
                    with self.subTest(filename=filename), self.assertRaises((ValueError, json.JSONDecodeError)):
                        native_graph.verify_local_execution(root, record, source)
                    path.write_bytes(original)


if __name__ == '__main__':
    unittest.main()
