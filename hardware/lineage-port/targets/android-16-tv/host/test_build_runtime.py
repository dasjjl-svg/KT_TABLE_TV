import subprocess
import unittest
from unittest import mock

import build_runtime


class VzDescriptorTests(unittest.TestCase):
    def test_numeric_and_abbreviated_fds_are_counted(self):
        data = 'p64235\nfcwd\nfrtd\nftxt\nf0\nf12\nf9999\nf*0000\nf*35623\n'
        self.assertEqual(build_runtime.descriptor_count(data), 5)

    def test_process_header_without_fds_is_not_a_zero_sample(self):
        with self.assertRaises(RuntimeError):
            build_runtime.descriptor_count('p123\nftxt\n')

    def test_exact_disk_owner_and_executable_required(self):
        query = mock.Mock(side_effect=['42\n42\n', build_runtime.VZ_EXECUTABLE + '\n',
                                      '42\n', build_runtime.VZ_EXECUTABLE + '\n', 'p42\nf1\nf*0002\n'])
        guard = build_runtime.VzMetadataGuard(mock.Mock(), query=query)
        self.assertEqual(guard.identify(), 42)
        self.assertEqual(guard.sample(), 2)
        self.assertIn(str(build_runtime.VM_DISK), query.call_args_list[0].args[0])

    def test_multiple_owners_wrong_executable_and_pid_change_rejected(self):
        for responses in (['42\n43\n'], ['42\n', '/usr/bin/other\n'],
                          ['42\n', build_runtime.VZ_EXECUTABLE, '43\n', build_runtime.VZ_EXECUTABLE]):
            guard = build_runtime.VzMetadataGuard(mock.Mock(), query=mock.Mock(side_effect=responses))
            with self.assertRaises(RuntimeError):
                guard.identify()
                guard.identify()


class VzEvictionTests(unittest.TestCase):
    def setUp(self):
        self.guest = mock.Mock(return_value=subprocess.CompletedProcess([], 0, ''))
        self.sleep = mock.Mock()
        self.guard = build_runtime.VzMetadataGuard(self.guest, clock=lambda: 100, sleep=self.sleep)

    def test_low_pressure_does_not_mutate_guest(self):
        with mock.patch.object(self.guard, 'sample', return_value=55):
            self.guard.check(force=True)
            self.guard.check()
        self.guest.assert_not_called()

    def test_threshold_evicts_guest_metadata_only(self):
        with mock.patch.object(self.guard, 'sample', side_effect=[12000, 162]):
            state = self.guard.check(force=True)
        self.guest.assert_called_once_with('sudo', '-n', 'sh', '-c',
                                           'echo 2 > /proc/sys/vm/drop_caches', timeout=30)
        self.assertEqual(state['evictions'][0], {'before_fd': 12000, 'pause_attempted': False,
                                                'drain_samples': [162], 'after_fd': 162, 'status': 'completed'})
        self.sleep.assert_not_called()

    def test_async_drop_gets_one_bounded_grace_then_requery(self):
        with mock.patch.object(self.guard, 'sample', side_effect=[45623, 41000, 55]):
            state = self.guard.check(force=True)
        self.sleep.assert_called_once_with(1)
        self.assertEqual(state['evictions'][0]['after_fd'], 55)

    def test_no_reduction_stops_the_build(self):
        with mock.patch.object(self.guard, 'sample', side_effect=[30000] * 7), \
                self.assertRaisesRegex(RuntimeError, 'did not drain'):
            self.guard.check(force=True)
        self.assertEqual(self.guest.call_count, 1)
        self.assertEqual(self.sleep.call_count, 5)

    def test_budget_is_bounded_and_no_extra_eviction_occurs(self):
        self.guard.max_evictions = 1
        with mock.patch.object(self.guard, 'sample', side_effect=[30000, 55, 30000]):
            self.guard.check(force=True)
            with self.assertRaisesRegex(RuntimeError, 'budget exhausted'):
                self.guard.check(force=True)
        self.assertEqual(self.guest.call_count, 1)

    def test_failed_guest_command_does_not_continue(self):
        self.guest.return_value.returncode = 1
        with mock.patch.object(self.guard, 'sample', return_value=30000), \
                self.assertRaisesRegex(RuntimeError, 'eviction failed'):
            self.guard.check(force=True)

    def test_platform_budget_and_invalid_budget(self):
        for value in (1, 128, 256, 2048, 4096):
            guard = build_runtime.VzMetadataGuard(self.guest, max_evictions=value)
            self.assertEqual(guard.max_evictions, value)
            self.assertEqual(guard.state['max_evictions'], value)
        for value in (True, False, 0, 4097, -1, 2048.0):
            with self.assertRaises(ValueError):
                build_runtime.VzMetadataGuard(self.guest, max_evictions=value)

    def test_maximum_budget_still_prevents_extra_eviction(self):
        guard = build_runtime.VzMetadataGuard(self.guest, max_evictions=4096)
        guard.state['evictions'] = [{}] * 4096
        with mock.patch.object(guard, 'sample', return_value=8000), \
                self.assertRaisesRegex(RuntimeError, 'budget exhausted'):
            guard.check(force=True)
        self.guest.assert_not_called()


class VzPauseTests(unittest.TestCase):
    def setUp(self):
        self.guest = mock.Mock(return_value=subprocess.CompletedProcess([], 0, ''))
        self.guard = build_runtime.VzMetadataGuard(self.guest, container='ct1105-a16-test', sleep=mock.Mock())
        self.running = {'id': 'a'*64, 'running': True, 'paused': False}
        self.paused = dict(self.running, paused=True)

    def test_owned_container_paused_drained_then_resumed(self):
        states = [self.running, self.paused, self.paused, self.running]
        with mock.patch.object(self.guard, 'container_state', side_effect=states), \
                mock.patch.object(self.guard, 'sample', return_value=55):
            event = {}
            self.guard.evict(event)
        self.assertEqual([call.args[3] for call in self.guest.call_args_list if call.args[2]=='nerdctl'], ['pause', 'unpause'])
        self.assertEqual(event['resume_status'], 'unpaused_or_stopped')

    def test_failed_eviction_still_unpauses(self):
        self.guest.side_effect = [subprocess.CompletedProcess([],0,''), RuntimeError('drop failed'),
                                  subprocess.CompletedProcess([],0,'')]
        states = [self.running, self.paused, self.paused, self.running]
        with mock.patch.object(self.guard, 'container_state', side_effect=states), self.assertRaisesRegex(RuntimeError,'drop failed'):
            self.guard.evict({})
        self.assertIn('unpause', self.guest.call_args.args)

    def test_existing_pause_is_neither_changed_nor_unpaused(self):
        with mock.patch.object(self.guard, 'container_state', return_value=self.paused), \
                self.assertRaisesRegex(RuntimeError, 'already paused'):
            self.guard.evict({})
        self.guest.assert_not_called()

    def test_unpause_failure_stops_runner(self):
        states = [self.running, self.paused, self.paused, self.paused]
        with mock.patch.object(self.guard, 'container_state', side_effect=states), \
                mock.patch.object(self.guard, 'sample', return_value=55), self.assertRaisesRegex(RuntimeError, 'remains paused'):
            self.guard.evict({})

    def test_failed_inspection_is_idle_only_after_absence_verified(self):
        self.guest.side_effect = [subprocess.CompletedProcess([],1,''), subprocess.CompletedProcess([],0,'')]
        self.assertIsNone(self.guard.container_state())
        self.guest.side_effect = [subprocess.CompletedProcess([],1,''), subprocess.CompletedProcess([],0,'ct1105-a16-test\n')]
        with self.assertRaisesRegex(RuntimeError, 'Cannot inspect'):
            self.guard.container_state()


if __name__ == '__main__':
    unittest.main()
