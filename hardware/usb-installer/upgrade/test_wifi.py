"""Exercise the actual W6 staging function with a mock Android package manager."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).with_name('wifi.sh')
KERNEL = '#51x1-ir4-lk3-cpu26ro SMP PREEMPT'
ORIGINAL = '9c42a3cbf224e5c4436c2b20a92c334899273ecaeaf3f91238b80a9baf05cf93'
ACTIVE = '7c56dcd14d94af52c9c6eef3c8fe77b390ea6153478c66c569900533d5511fc5'
FACTORY = '9b050026b603eccf8eb24dbef068c7b7a47e43d545c72621666925a279715f12'
UPDATE = '1c0f73ae7f377cc774e6e82594c566bb43de4c6283b3079496a9580427ee1431'
LIST = 'list staged-sessions --only-ready'
CREATE = 'install-create --apex --staged --enable-rollback 2 -S 8970888'
WRITE = 'install-write -S 8970888 42 base.apex -'
COMMIT = 'install-commit --staged-ready-timeout 180000 42'
ABANDON = 'install-abandon 42'

# Do not expose host commands on PATH. The mock delegates only text parsing.
MOCK = r"""
PATH=./no-commands
cut() { /usr/bin/cut "$@"; }
sed() { /usr/bin/sed "$@"; }
uname() { [ "$*" = "-v" ] && printf '%s\n' "$KERNEL"; }
sha256sum() {
    case "$1" in
        ./apex/com.android.wifi/javalib/service-wifi.jar) hash=$SERVICE ;;
        ./system/apex/com.android.wifi.capex) hash=$FACTORY ;;
        ./system/etc/ct1105/w6.apex) hash=$UPDATE ;;
        *) return 1 ;;
    esac
    [ -n "$hash" ] || return 1
    printf '%s  %s\n' "$hash" "$1"
}
stat() {
    [ "$*" = "-c %s ./system/etc/ct1105/w6.apex" ] || return 1
    printf '%s\n' "$SIZE"
}
pm() {
    printf '%s\n' "$*" >> calls
    [ "$1" != "$FAIL" ] || return 1
    case "$1" in
        list) printf '%s\n' "$PENDING" ;;
        install-create) printf '%s\n' "$REPLY" ;;
        install-write)
            IFS= read -r input && [ "$input" = 'mock update' ] || return 1
            if [ "$RACE" = 1 ]; then printf 'other\n' > "$marker"; fi ;;
        install-commit)
            IFS= read -r id < "$marker" && [ "$id" = "$4" ] || return 1 ;;
        install-abandon) return 0 ;;
        *) return 1 ;;
    esac
}
"""


class WifiStaging(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.marker = self.root / 'data/system/ct1105-w6-1c0f73ae'
        self.marker.parent.mkdir(parents=True)
        self.update = self.root / 'system/etc/ct1105/w6.apex'
        self.update.parent.mkdir(parents=True)
        self.update.write_text('mock update\n')
        body, count = re.subn(r'=(/(?:data|system|apex)/)', r'=.\1', SOURCE.read_text())
        self.assertEqual(count, 4)
        self.script = MOCK + body + '\nstage_wifi_w6\n'

    def stage(self, expected, calls, marker=None, **changes):
        env = dict(KERNEL=KERNEL, SERVICE=ORIGINAL, FACTORY=FACTORY, UPDATE=UPDATE,
                   SIZE='8970888', PENDING='', FAIL='', RACE='0',
                   REPLY='Success: created install session [42]', LC_ALL='C')
        env.update(changes)
        log = self.root / 'calls'
        log.write_text('')
        p = subprocess.run(['/bin/sh', '-u'], cwd=self.root, input=self.script,
                           env=env, capture_output=True, text=True, timeout=5)
        self.assertEqual(p.returncode, expected, p.stderr)
        self.assertEqual(log.read_text().splitlines(), calls)
        if marker is None:
            self.assertFalse(self.marker.exists())
        else:
            self.assertEqual(self.marker.read_text(), marker + '\n')
            self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)

    def test_already_active_then_rollback(self):
        self.stage(0, [], 'active', SERVICE=ACTIVE)
        self.stage(0, [], 'active', SERVICE=ORIGINAL)

    def test_original_then_repeat_and_rollback(self):
        self.stage(0, [LIST, CREATE, WRITE, COMMIT], '42')
        for state in (ORIGINAL, ACTIVE, ORIGINAL):
            self.stage(0, [], '42', SERVICE=state)

    def test_w5_to_w6_then_rollback(self):
        old = '1534a0603df2b4688d6dfc0895af4a31e770a2a024ffa7e7f8db625607b92daf'
        self.stage(0, [LIST, CREATE, WRITE, COMMIT], '42', SERVICE=old)
        self.stage(0, [], '42', SERVICE=old)

    def test_v113_kernel_also_accepted(self):
        self.stage(0, [LIST, CREATE, WRITE, COMMIT], '42', KERNEL='#35-bt2-w8-lcd-pq-qbs SMP PREEMPT')

    def test_unknown_or_damaged_input(self):
        for name, value in [('KERNEL', '#35-bt2-hdmi-w4-60p-zme SMP PREEMPT'),
                            ('SERVICE', '0' * 64), ('SERVICE', ''),
                            ('FACTORY', '0' * 64), ('FACTORY', ''),
                            ('UPDATE', '0' * 64), ('UPDATE', ''),
                            ('SIZE', '8970887'), ('SIZE', '')]:
            with self.subTest(name=name, value=value):
                self.stage(1, [LIST] if name == 'SIZE' else [], **{name: value})

    def test_pending_or_unavailable(self):
        self.stage(1, [LIST], PENDING='sessionId = 17')
        self.stage(1, [LIST], FAIL='list')
        self.stage(0, [LIST, CREATE, WRITE, COMMIT], '42')

    def test_create_failure_or_invalid_session(self):
        self.stage(1, [LIST, CREATE], FAIL='install-create')
        for reply in ('Failure', 'Success: [abc]', 'Success: [1]\nSuccess: [2]'):
            self.stage(1, [LIST, CREATE], REPLY=reply)

    def test_write_failure_abandons_and_allows_retry(self):
        self.stage(1, [LIST, CREATE, WRITE, ABANDON], FAIL='install-write')
        self.stage(0, [LIST, CREATE, WRITE, COMMIT], '42')

    def test_marker_race_does_not_overwrite(self):
        self.stage(1, [LIST, CREATE, WRITE, ABANDON], 'other', RACE='1')
        self.stage(0, [], 'other')

    def test_commit_timeout_does_not_resubmit(self):
        self.stage(1, [LIST, CREATE, WRITE, COMMIT], '42', FAIL='install-commit')
        self.stage(0, [], '42')


if __name__ == '__main__':
    unittest.main()
