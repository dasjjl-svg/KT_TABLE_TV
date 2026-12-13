import os
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


DEVICE = Path(__file__).resolve().parents[1] / 'device/kaon/ct1105_sb_android16'
SPEC = importlib.util.spec_from_file_location('lineage_device_validator', DEVICE / 'validate_config.py')
validator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validator)


@unittest.skipUnless(os.path.isdir(os.environ.get('LINEAGE_SOURCE_ROOT', '')), "Requires local LineageOS 23.2 source checkout")
class LineageSoongExportsTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads((DEVICE / 'build-contract.json').read_text())

    def test_pinned_exports_keep_every_generator_variable_even_when_empty(self):
        namespace = validator.evaluate_lineage_soong_exports(self.contract)
        self.assertEqual(set(namespace), set(self.contract['lineage_soong_exports']['required_names']))
        self.assertTrue(namespace)
        self.assertEqual(set(namespace.values()), {''})
        self.assertIn('TARGET_KERNEL_PLATFORM_TARGET', namespace)
        validator.verify_lineage_soong_variables(self.contract, {'VendorVars': {'lineageVarsPlugin': namespace}})

    def test_omitting_upstream_include_reproduces_missing_variable_names(self):
        original = (DEVICE / 'BoardConfig.mk').read_text()
        include = 'include vendor/lineage/config/BoardConfigSoong.mk\n'
        self.assertEqual(original.count(include), 1)
        with tempfile.TemporaryDirectory() as directory:
            board = Path(directory) / 'BoardConfig.mk'
            board.write_text(original.replace(include, ''))
            namespace = validator.evaluate_lineage_soong_exports(self.contract, board)
        self.assertEqual(namespace, {})
        with self.assertRaises(AssertionError):
            validator.verify_lineage_soong_variables(self.contract, {'VendorVars': {'lineageVarsPlugin': namespace}})

    def test_actual_json_gate_rejects_missing_export_or_invented_kernel_source(self):
        namespace = {name: '' for name in self.contract['lineage_soong_exports']['required_names']}
        for bad in ('missing', 'fake_source'):
            with self.subTest(kind=bad):
                altered = namespace.copy()
                if bad == 'missing':
                    del altered['TARGET_KERNEL_PLATFORM_TARGET']
                else:
                    altered['TARGET_KERNEL_SOURCE'] = 'kernel/not-selected'
                with self.assertRaises(AssertionError):
                    validator.verify_lineage_soong_variables(self.contract, {'VendorVars': {'lineageVarsPlugin': altered}})

    def test_changed_pinned_export_source_is_rejected(self):
        changed = copy.deepcopy(self.contract)
        changed['lineage_soong_exports']['pinned_sources']['vendor/lineage/config/BoardConfigSoong.mk']['sha256'] = '0' * 64
        with self.assertRaises(AssertionError):
            validator.evaluate_lineage_soong_exports(changed)


if __name__ == '__main__':
    unittest.main()
