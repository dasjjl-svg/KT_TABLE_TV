#!/usr/bin/env python3
"""Host-only failure/order tests. No mounts, Android binaries, or devices are used."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("preinit_builder", HERE / "build_preinit_overlay.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


MOCK_C = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#undef memset
#undef memcpy
#define CT1105_PREINIT_TEST 1
#include "liveusb_preinit.c"
static int mode, sleeps, forks, waits, bind_mounts, ro_remounts;
static char logbuf[32768];
static jmp_buf done;
static void record(const char *s, long n) {
    size_t pos = strlen(logbuf);
    if (n > 0 && pos + (size_t)n < sizeof(logbuf)) { memcpy(logbuf+pos,s,n); logbuf[pos+n]=0; }
}
long ct1105_test_syscall(long n,long a,long b,long c,long d,long e,long f) {
    (void)e;(void)f;
    if (n == SYS_nanosleep) { sleeps++; return 0; }
    if (n == SYS_pipe2) { int *p=(int *)a; p[0]=10; p[1]=11; return 0; }
    if (n == SYS_read) {
        if (mode == 5 && a == 10) { *(char *)b = 'B'; return 1; }
        return 0;
    }
    if (n == SYS_write) { if (a != 11) record((const char *)b,c); return c; }
    if (n == SYS_openat || n == SYS_mknodat || n == SYS_mount) {
        const char *p = (const char *)(n == SYS_mount ? (a ? a : b) : b);
        if (p && (strstr(p,"mmc") || strstr(p,"mtd"))) abort();
        if (n == SYS_mount) {
            /* Regression guard: MS_REMOUNT without MS_BIND hits superblock do_remount()! */
            if ((d & MS_REMOUNT) && !(d & MS_BIND)) abort();
            if ((d & (MS_BIND | MS_REMOUNT | MS_RDONLY)) == (MS_BIND | MS_REMOUNT | MS_RDONLY)) ro_remounts++;
            else if (d & MS_BIND) bind_mounts++;
            if (c && !strcmp((const char *)c,"vfat")) return -22;
        }
        return n == SYS_openat ? 5 : 0;
    }
    if (n == SYS_newfstatat) {
        const char *p=(const char *)b;
        struct stat_k *st=(struct stat_k *)c; memset(st,0,sizeof(*st));
        st->st_dev=1;
        if (mode == 4) {
            if (strstr(p,"/sys/class/block/")) return strstr(p,"sdc") ? 0 : -2;
            return 0;
        }
        if (!strcmp(p,"..")) st->st_dev=mode == 3 ? 1 : 2;
        if (!strcmp(p,"/data/local/tmp/m.so") && sleeps < 7500) return -2;
        return 0;
    }
    if (n == SYS_clone) { forks++; return mode == 2 ? -11 : 123; }
    if (n == SYS_wait4) { waits++; *(int *)b=mode == 1 ? 256 : 0; return a; }
    if (n == SYS_execve) { if (mode == 4 && !strcmp((const char *)a,"/init.real")) longjmp(done,1); return -2; }
    if (n == SYS_exit_group) longjmp(done,2);
    return 0;
}
int main(int argc,char **argv) {
    if(argc != 2) return 99;
    mode=atoi(argv[1]);
    if (mode==4) { if(!setjmp(done)) main_preinit(0,0,0); }
    else start_display(1);
    printf("sleeps=%d forks=%d waits=%d\n%s",sleeps,forks,waits,logbuf);
    if(mode==0) return !(sleeps>=7500 && forks==1 && waits==1 && strstr(logbuf,"script completed"));
    if(mode==1) return !(forks==1 && waits==1 && strstr(logbuf,"ERROR: display setup failed") && !strstr(logbuf,"script completed"));
    if(mode==2) return !(forks==1 && waits==0 && strstr(logbuf,"fork failed"));
    if(mode==3) return !(sleeps==600 && forks==0 && strstr(logbuf,"root unavailable"));
    if(mode==4) return !(forks==1 && strstr(logbuf,"Bound MBR partitions sdX2..4"));
    if(mode==5) return !(bind_mounts==2 && ro_remounts==2 && strstr(logbuf,"script completed"));
    return 98;
}
'''


class PreinitSyscallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="ct1105-preinit-test-")
        cls.root = Path(cls.tmp.name)
        builder.write_display_header(cls.root)
        (cls.root / "mock.c").write_text(MOCK_C)
        cls.exe = cls.root / "mock"
        subprocess.run([shutil.which("cc"), "-std=c11", "-O0", "-fno-builtin", "-I", str(HERE),
                        "-I", str(cls.root), str(cls.root / "mock.c"), "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_late_data_waits_past_old_sixty_second_limit(self):
        self.run_mode(0)

    def test_script_failure_is_reported_without_success(self):
        self.run_mode(1)

    def test_failed_fork_does_not_wait_for_unrelated_children(self):
        self.run_mode(2)

    def test_old_ramdisk_root_is_never_used_for_dynamic_shell(self):
        self.run_mode(3)

    def test_third_usb_disk_mbr_branch_starts_display_helper(self):
        self.run_mode(4)

    def test_bind_ipc_always_sets_ms_bind_on_readonly_remount(self):
        self.run_mode(5)

    def run_mode(self, mode):
        result = subprocess.run([str(self.exe), str(mode)], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


FAKE_TOOL = r'''
import json,os,pathlib,sys,time
r=pathlib.Path(os.environ['FIXTURE_ROOT']); name=pathlib.Path(sys.argv[0]).name
args=sys.argv[1:]
with (r/'events').open('a') as f:f.write(name+' '+ ' '.join(args)+'\n')
if name=='getprop':
    service=args[0].removeprefix('init.svc.')
    p=r/('service-'+service)
    if p.exists():print(p.read_text())
    elif service=='zygote' and os.environ.get('LATE_ZYGOTE_POLLS'):
        countfile=r/'zygote-polls'
        count=int(countfile.read_text())+1 if countfile.exists() else 1
        countfile.write_text(str(count))
        limit=int(os.environ['LATE_ZYGOTE_POLLS'])
        if count<limit:print('' if count<limit//2 else 'stopped')
        else:
            with (r/'events').open('a') as f:f.write('init-started-zygote\n')
            print('restarting')
    else:print('running')
elif name=='stop':
    if not os.environ.get('STUCK_SERVICE'): (r/('service-'+args[0])).write_text('stopped')
elif name=='bind_ro' and os.environ.get('FAIL_MOUNT'):sys.exit(1)
elif name=='sleep':time.sleep(0.002)
'''


class DisplayOrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ct1105-display-test-")
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.patches = self.root / "patches"
        self.patches.mkdir()
        for name in ("m.so", "hwc3"):
            (self.patches / name).write_bytes(b"fixture")
            (self.patches / name).chmod(0o755)
        for name in ("connector", "gralloc", "composer", "kmsg", "events"):
            (self.root / name).touch()
        for name in ("stop", "start", "getprop", "mount", "sleep"):
            p = self.bin / name
            p.write_text("#!" + sys.executable + "\n" + FAKE_TOOL)
            p.chmod(0o755)
        bind = self.patches / "bind_ro"
        bind.write_text("#!" + sys.executable + "\n" + FAKE_TOOL)
        bind.chmod(0o755)
        prime = self.patches / "drm_prime_crtc"
        prime.write_text("#!" + sys.executable + "\n" + r'''
import os,pathlib,sys,time
r=pathlib.Path(os.environ['FIXTURE_ROOT'])
(r/'prime-pid').write_text(str(os.getpid()))
if os.environ.get('FAIL_CRTC'):sys.exit(4)
with (r/'events').open('a') as f:f.write('crtc-ready\n')
(r/'ready').write_text('ready\n')
while True:time.sleep(30)
''')
        prime.chmod(0o755)
        text = (HERE / "display_startup.sh").read_text()
        replacements = {"PATH=/system/bin:/system/xbin:/vendor/bin": "PATH=" + shlex.quote(str(self.bin) + os.pathsep + os.environ["PATH"]),
                        "patches=/data/local/tmp": "patches=" + shlex.quote(str(self.patches))}
        for key, value in {"ready": "ready", "connector": "connector", "gralloc": "gralloc",
                           "composer": "composer", "kmsg": "kmsg"}.items():
            for line in text.splitlines():
                if line.startswith(key + "="):
                    replacements[line] = key + "=" + shlex.quote(str(self.root / value))
        for old, new in replacements.items():
            text = text.replace(old, new)
        self.script = self.root / "startup.sh"
        self.script.write_text(text)

    def tearDown(self):
        p = self.root / "prime-pid"
        if p.exists():
            try: os.kill(int(p.read_text()), signal.SIGTERM)
            except ProcessLookupError: pass
        self.tmp.cleanup()

    def run_script(self, **env):
        result = subprocess.run(["/bin/sh", str(self.script)], env={**os.environ, "FIXTURE_ROOT": str(self.root), **env},
                                text=True, capture_output=True, timeout=15)
        self.events = (self.root / "events").read_text().splitlines()
        self.message = (self.root / "kmsg").read_text()
        return result

    def test_stops_binds_readonly_and_waits_for_crtc_before_starting(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr + self.message)
        stops = [i for i, x in enumerate(self.events) if x.startswith("stop ")]
        mounts = [i for i, x in enumerate(self.events) if x.startswith("bind_ro ")]
        ready = self.events.index("crtc-ready")
        starts = [x for x in self.events if x.startswith("start ")]
        self.assertLess(max(stops), min(mounts))
        self.assertLess(max(mounts), ready)
        self.assertTrue(all(self.events.index(x) > ready for x in starts))
        self.assertEqual(starts, ["start vendor.graphics.allocator", "start vendor.hwcomposer-3", "start surfaceflinger", "start zygote"])
        self.assertEqual(len(mounts), 2)
        self.assertFalse(any(x.startswith("mount ") for x in self.events))

    def test_mount_failure_never_claims_readiness_or_starts_services(self):
        self.assertNotEqual(self.run_script(FAIL_MOUNT="1").returncode, 0)
        self.assertFalse(any(x.startswith("start ") for x in self.events))
        self.assertIn("ERROR: read-only gralloc bind", self.message)

    def test_late_apex_never_stops_or_starts_services_before_init_starts_zygote(self):
        result = self.run_script(LATE_ZYGOTE_POLLS="8")
        self.assertEqual(result.returncode, 0, result.stderr + self.message)
        readiness = self.events.index("init-started-zygote")
        controls = [i for i, x in enumerate(self.events)
                    if x.startswith(("stop ", "start ", "bind_ro ")) or x == "crtc-ready"]
        self.assertTrue(controls)
        self.assertTrue(all(i > readiness for i in controls), self.events)
        self.assertEqual(int((self.root / "zygote-polls").read_text()), 8)

    def test_zygote_never_started_times_out_without_service_controls(self):
        # Shorten only this fixture's deadline; exercise the actual timeout branch.
        text = self.script.read_text().replace('"$count" -lt 12000', '"$count" -lt 4')
        self.script.write_text(text)
        self.assertNotEqual(self.run_script(LATE_ZYGOTE_POLLS="100").returncode, 0)
        self.assertFalse(any(x.startswith(("stop ", "start ", "bind_ro ")) for x in self.events))
        self.assertIn("Android init has not started zygote", self.message)

    def test_crtc_failure_never_starts_services(self):
        self.assertNotEqual(self.run_script(FAIL_CRTC="1").returncode, 0)
        self.assertFalse(any(x.startswith("start ") for x in self.events))
        self.assertIn("ERROR: CRTC initializer exited", self.message)

    def test_unstopped_consumer_prevents_bind_mounts(self):
        self.assertNotEqual(self.run_script(STUCK_SERVICE="1").returncode, 0)
        self.assertFalse(any(x.startswith("bind_ro ") for x in self.events))
        self.assertIn("did not stop", self.message)


if __name__ == "__main__":
    unittest.main()
