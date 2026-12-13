import importlib.util
from pathlib import Path
import unittest


SPEC = importlib.util.spec_from_file_location('init_analysis', Path(__file__).with_name('analyze_init.py'))
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class DraftPolicyTests(unittest.TestCase):
    identities = {'system', 'root', 'audio', 'graphics', 'input'}
    service = '\n'.join(['service ct_lcd_on /system/bin/rtk_ctl lcdpower 1', '    class ct_bringup', '    user system', '    group system graphics', '    disabled', '    oneshot'])

    def check_service(self, text):
        return MODULE.validate_init(text, self.identities, MODULE.DRAFT_COMMANDS)

    def test_disabled_observed_service_is_accepted(self):
        self.assertEqual(self.check_service(self.service)[0]['name'], 'ct_lcd_on')

    def test_automatic_action_is_rejected(self):
        with self.assertRaises(MODULE.AnalysisError):
            self.check_service(self.service + '\non boot\n    start ct_lcd_on\n')

    def test_root_identity_is_rejected(self):
        with self.assertRaises(MODULE.AnalysisError):
            self.check_service(self.service.replace('user system', 'user root'))

    def test_missing_disabled_is_rejected(self):
        with self.assertRaises(MODULE.AnalysisError):
            self.check_service(self.service.replace('    disabled\n', ''))

    def test_different_command_is_rejected(self):
        with self.assertRaises(MODULE.AnalysisError):
            self.check_service(self.service.replace('lcdpower 1', 'lcdpower 0'))

    def test_android_seventeen_character_name_is_rejected(self):
        with self.assertRaises(MODULE.AnalysisError):
            self.check_service(self.service.replace('ct_lcd_on', 'a' * 17))

    def test_quotes_outside_verified_subset_are_rejected(self):
        with self.assertRaises(MODULE.AnalysisError):
            self.check_service(self.service.replace('lcdpower', '"lcdpower"'))

    def test_observed_command_is_required(self):
        with self.assertRaises(MODULE.AnalysisError):
            MODULE.validate_init(self.service, self.identities, set())

    def test_fstab_preserves_existing_data_without_format_flags(self):
        text = '\n'.join(['/dev/block/platform/soc/by-name/system /system ext4 ro wait', '/dev/block/platform/soc/by-name/userdata /data ext4 nosuid,nodev wait', '/dev/block/platform/soc/by-name/cache /cache ext4 nosuid,nodev wait'])
        self.assertEqual(len(MODULE.validate_fstab(text)), 3)
        for flag in ['formattable', 'forceencrypt=footer', 'check']:
            with self.assertRaises(MODULE.AnalysisError):
                MODULE.validate_fstab(text.replace('/data ext4 nosuid,nodev wait', '/data ext4 nosuid,nodev wait,' + flag))

    def test_world_writable_device_node_is_rejected(self):
        with self.assertRaises(MODULE.AnalysisError):
            MODULE.validate_ueventd('/dev/hi_i2c 0666 system system', self.identities, {'/dev/hi_i2c': ['/dev/hi_i2c', '0666', 'system', 'system']})

    def test_raw_memory_device_is_rejected(self):
        with self.assertRaises(MODULE.AnalysisError):
            MODULE.validate_ueventd('/dev/mem 0660 system audio', self.identities, {'/dev/mem': ['/dev/mem', '0660', 'system', 'audio']})

    def test_stock_continuation_and_section_boundaries(self):
        text = 'service wpa_supplicant /system/bin/wpa_supplicant \\\n    -iwlan0\n    disabled\non boot\n    start wpa_supplicant\n'
        services, actions = MODULE.stock_sections(text, 'fixture')
        self.assertEqual(services[0]['argv'], ['/system/bin/wpa_supplicant', '-iwlan0'])
        self.assertEqual(actions[0]['commands'][0]['tokens'], ['start', 'wpa_supplicant'])


if __name__ == '__main__':
    unittest.main()
