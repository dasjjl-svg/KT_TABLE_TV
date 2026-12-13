#!/usr/bin/env python3
"""Native syscall mocks for the freestanding helper; no real mount operations."""
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MOCK = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#undef memset
#define CT1105_BIND_RO_TEST 1
#include "bind_ro.c"
static int mode, mounts, unmounts, guard_checks, bad_call;
long ct1105_bind_test_syscall(long n,long a,long b,long c,long d,long e) {
    if(n==SYS_write) { fwrite((const void *)b,1,(size_t)c,stderr); return c; }
    if(n==SYS_newfstatat) {
        ((struct stat_k *)c)->mode=mode==7 ? 0040755 : 0100644;
        return 0;
    }
    if(n==SYS_statfs) {
        struct statfs_k *s=(struct statfs_k *)b;
        int guard=!strcmp((const char *)a,"/data");
        if(guard) guard_checks++;
        if(mode==6 || (mode==10 && !guard)) return -5;
        s->flags=guard ? (mode==4 || (mode==5 && guard_checks>1)) : mode!=3;
        return 0;
    }
    if(n==SYS_mount) {
        mounts++;
        if(c || e || strcmp((const char *)b,"/target")) bad_call=1;
        if(mounts==1) {
            if(d!=4096 || !a || strcmp((const char *)a,"/source")) bad_call=1;
            return mode==1 ? -1 : 0;
        }
        if(d!=4129 || a) bad_call=1;
        return mode==2 ? -16 : 0;
    }
    if(n==SYS_umount2) {
        unmounts++;
        if(strcmp((const char *)a,"/target") || b || c || d || e) bad_call=1;
        return 0;
    }
    bad_call=1;return -38;
}
int main(int argc,char **argv) {
    if(argc!=2)return 99;mode=atoi(argv[1]);
    char *args[]={"bind_ro","/source","/target",0};
    if(mode==8)args[1]="relative";
    int rc=bind_ro_main(mode==9 ? 2 : 3,args);
    if(bad_call)return 98;
    if(mode==0)return !(rc==0 && mounts==2 && unmounts==0 && guard_checks==2);
    if(mode==1)return !(rc!=0 && mounts==1 && unmounts==0);
    if(mode==2 || mode==3 || mode==5 || mode==10)return !(rc!=0 && mounts==2 && unmounts==1);
    return !(rc!=0 && mounts==0 && unmounts==0);
}
'''


class BindRoSyscallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="ct1105-bind-unit-")
        cls.root = Path(cls.temp.name)
        source = cls.root / "mock.c"
        source.write_text(MOCK)
        cls.exe = cls.root / "mock"
        subprocess.run(["cc", "-std=c11", "-O0", "-fno-builtin", "-I", str(HERE),
                        str(source), "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def mode(self, mode):
        p = subprocess.run([str(self.exe), str(mode)], capture_output=True, text=True, timeout=5)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stderr

    def test_exact_bind_and_per_mount_readonly_flags(self):
        self.assertIn("OK target_ro=1 guard_rw=1", self.mode(0))

    def test_bind_failure_never_remounts(self): self.mode(1)
    def test_remount_failure_rolls_back_only_new_file_bind(self): self.mode(2)
    def test_writable_target_after_remount_is_failure(self): self.mode(3)
    def test_already_readonly_data_is_rejected_before_mount(self): self.mode(4)
    def test_data_becoming_readonly_is_failure(self): self.mode(5)
    def test_statfs_error_is_failure(self): self.mode(6)
    def test_directories_cannot_be_bound(self): self.mode(7)
    def test_relative_source_is_rejected(self): self.mode(8)
    def test_missing_arguments_are_rejected(self): self.mode(9)
    def test_unverifiable_target_rolls_back(self): self.mode(10)


if __name__ == "__main__":
    unittest.main()
