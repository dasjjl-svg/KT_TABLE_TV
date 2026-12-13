import copy
import unittest
from unittest import mock

import macos_resource_probe as probe


class ProbeTests(unittest.TestCase):
    def vm_text(self, page_size=16384):
        return ('Mach Virtual Memory Statistics: (page size of %d bytes)\n' % page_size
                + '\n'.join('%s: %d.' % (k, i + 1) for i, k in enumerate(probe.PAGE_FIELDS + probe.COUNTERS)))

    def sample(self):
        return {'monotonic': 10.0,
                'process': probe.parse_process('42 Sat Nov 14 17:19:22 2026 10416 0:01.25 S /a path/tool\n', 42),
                'vm': probe.parse_vm_stat(self.vm_text()),
                'swap': probe.parse_swap('vm.swapusage: total = 8.00G used = 1024.25M free = 7167.75M (encrypted)')}

    def test_vm_page_units(self):
        for size in (4096, 16384):
            record = probe.parse_vm_stat(self.vm_text(size))
            self.assertEqual(record['bytes']['Pages free'], size)
            self.assertEqual(record['counter_pages']['Swapins'], 9)

    def test_vm_missing_duplicate_or_bad_page_size(self):
        for text in (self.vm_text(512), self.vm_text().replace('Swapins', 'Unknown'),
                     self.vm_text() + '\nPages free: 9.'):
            with self.assertRaises(ValueError):
                probe.parse_vm_stat(text)

    def test_swap_decimal_units(self):
        self.assertEqual(self.sample()['swap']['used_bytes'], 1074003968)
        self.assertEqual(self.sample()['swap']['total_bytes'], 8 * 1024 ** 3)

    def test_swap_missing_or_duplicate(self):
        for text in ('total = 1G free = 1G', 'total = 1G free = 1G free = 1G', 'total = 1B used = 0B free = 1B'):
            with self.assertRaises(ValueError):
                probe.parse_swap(text)

    def test_cpu_formats(self):
        for text, value in [('0:00.05', .05), ('120:01.25', 7201.25), ('2:03:04', 7384), ('1-02:03:04.5', 93784.5)]:
            self.assertEqual(probe.cpu_seconds(text), value)

    def test_cpu_invalid(self):
        for text in ('', '-1:00', '1:60', '1:00:60', '1-02:03'):
            with self.assertRaises(ValueError):
                probe.cpu_seconds(text)

    def test_pid_and_full_path(self):
        p = self.sample()['process']
        self.assertEqual(p['executable'], '/a path/tool')
        self.assertEqual(p['rss_bytes'], 10416 * 1024)
        for text in ('', '43 Sat Nov 14 17:19:22 2026 10 0:00 S /tool'):
            with self.assertRaises(ValueError):
                probe.parse_process(text, 42)

    def test_zombie_is_ended_not_an_executable_change(self):
        with self.assertRaises(probe.ProcessEndedError):
            probe.parse_process('42 Sat Nov 14 17:19:22 2026 0 0:00.01 Z (sleep)\n', 42)

    def test_delta_and_negative_swap_delta_allowed(self):
        a = self.sample(); b = copy.deepcopy(a)
        b['monotonic'] += 5
        b['process']['cpu_seconds'] += 10
        b['vm']['counter_pages']['Swapins'] += 3
        b['swap']['used_bytes'] -= 1024
        r = probe.compare(a, b)
        self.assertEqual(r['cpu_cores_used'], 2)
        self.assertEqual(r['system_counter_delta_bytes']['Swapins'], 49152)
        self.assertEqual(r['system_swap_used_delta_bytes'], -1024)

    def test_pid_reuse_or_executable_change_rejected(self):
        a = self.sample()
        for field, value in [('pid', 43), ('started_local', 'later'), ('executable', '/different')]:
            b = copy.deepcopy(a); b['monotonic'] += 1; b['process'][field] = value
            with self.assertRaises(ValueError):
                probe.compare(a, b)

    def test_counter_reset_or_bad_interval_rejected(self):
        a = self.sample()
        for change in range(4):
            b = copy.deepcopy(a); b['monotonic'] += 1
            if change == 0: b['monotonic'] -= 1
            if change == 1: b['process']['cpu_seconds'] -= 1
            if change == 2: b['vm']['counter_pages']['Swapins'] -= 1
            if change == 3: b['vm']['page_size'] = 4096
            with self.assertRaises(ValueError):
                probe.compare(a, b)

    def test_ended_process_preserves_only_observed_baseline(self):
        a = self.sample()
        with mock.patch.object(probe, 'snapshot', side_effect=[a, probe.ProcessEndedError()]), mock.patch.object(probe.time, 'sleep'):
            result = probe.observe(42, '/a path/tool', 1)
        self.assertEqual(result['status'], 'process_ended_before_second_sample')
        self.assertEqual(result['before'], a)
        self.assertIsNone(result['after'])
        self.assertIsNone(result['interval'])

    def test_observer_does_not_hide_identity_or_tool_errors(self):
        for error in (ValueError('executable changed'), RuntimeError('ps failed')):
            with mock.patch.object(probe, 'snapshot', side_effect=[self.sample(), error]), mock.patch.object(probe.time, 'sleep'):
                with self.assertRaises(type(error)):
                    probe.observe(42, '/a path/tool', 1)

    def test_unstarted_process_has_no_fake_sample(self):
        with mock.patch.object(probe, 'snapshot', side_effect=probe.ProcessEndedError()), mock.patch.object(probe.time, 'sleep') as sleep:
            with self.assertRaises(probe.ProcessEndedError):
                probe.observe(42, '/a path/tool', 1)
            sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
