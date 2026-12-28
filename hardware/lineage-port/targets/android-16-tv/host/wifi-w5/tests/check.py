"""Offline checks. Only the temporary workspace receives generated files."""
from pathlib import Path
import json
import os
import statistics
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def check_report():
    m = json.loads((ROOT / 'tests/reconnect.json').read_text())
    assert m['runs'] == m['completed'] == m['wifi_validated'] == len(m['ip_wait_us']) == 16
    assert statistics.median(m['ip_wait_us']) == 1615000 and max(m['ip_wait_us']) == 6670000
    assert m['w5_requested'] == m['w5_verified'] == 0
    assert [row['run'] for row in m['status30']] == [5, 8, 10, 13, 15]
    assert all(0 < row['scan_overlap_us'] <= row['delay_us'] for row in m['status30'])
    median = statistics.median(row['delay_us'] for row in m['status30'])
    assert median == 2918804 and median - m['baseline_W3_median_us'] == 13324
    print('PASS 16 reconnects, 5 temporary denials, no measured acceleration', flush=True)


def run_suite(tmp):
    def run(*args, **kwargs):
        subprocess.run(args, check=True, cwd=tmp, env=dict(os.environ, TMPDIR=str(tmp)), **kwargs)

    # Exercise the C code actually added by the patch, with host-only device stubs.
    patch = (ROOT / 'kernel/0006-ct1105-auth30.patch').read_text()
    added = '\n'.join(line[1:] for line in patch.splitlines()
                      if line.startswith('+') and not line.startswith('+++'))
    case = added.index('switch (fc & IEEE80211_FCTL_STYPE)')
    (tmp / 'rx_switch.h').write_text(added[case:added.index('}', case) + 1] + '\n')
    (tmp / 'proof.inc').write_text(added[added.index('struct ct1105_auth30_event {'):] + '\n')
    cc = ['clang', '-std=c11', '-pthread', '-O1', '-I', ROOT / 'kernel', '-I', tmp]
    run(*cc, ROOT / 'kernel/test_proof.c', '-o', 'proof')
    run(tmp / 'proof')
    run(*cc, '-Wno-return-type', ROOT / 'tests/wire.c', '-o', 'wire')
    with (tmp / 'kernel-output').open('wb') as stream:
        run(tmp / 'wire', stdout=stream)

    # Feed mock C output to Java using an ordinary file, never a live sysfs path.
    src = (ROOT / 'framework/Ct1105W5.java').read_text()
    path = '/sys/module/mac80211/parameters/ct1105_auth30'
    assert src.count(path) == 1
    (tmp / 'Ct1105W5.java').write_text(src.replace(path, 'fake_sysfs'))
    run('javac', '--release', '11', '-proc:none', '-d', tmp,
        *sorted((ROOT / 'tests/stubs').rglob('*.java')), 'Ct1105W5.java', ROOT / 'tests/W5Test.java')
    run('java', '-cp', tmp, 'com.android.server.wifi.W5Test', '2447,1', '2447,50', '2447,100', '2447,200')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without Python optimization')
    check_report()
    with tempfile.TemporaryDirectory(dir=ROOT) as work:
        run_suite(Path(work))
