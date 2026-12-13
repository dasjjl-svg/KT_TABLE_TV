#!/usr/bin/env python3
"""Run real preinit media selection against mocked syscalls, never host devices."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent

MOCK = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#undef memset
#undef memcpy
#define CT1105_PREINIT_TEST 1
#include "liveusb_preinit.c"
static int mode, serialfd, binds, clears, rw_opens, fat_mounts, legacy_opens, execs, forks;
static int direct_io, read_ahead;
static char paths[128][128], logbuf[65536], backings[3][128];
static jmp_buf finished;
static void le32(unsigned char *p, unsigned v) {
    p[0]=v; p[1]=v>>8; p[2]=v>>16; p[3]=v>>24;
}
static int part(const char *p) {
    size_t n=strlen(p); return p[n-1]>='1' && p[n-1]<='4' ? p[n-1]-'0' : 0;
}
static int third(const char *p) { return strstr(p,"/sdc") != NULL; }
static void fill_mbr(unsigned char *p, const char *device) {
    unsigned starts[4]={2048,264192,1902592,2033664};
    unsigned sizes[4]={262144,1638400,131072,4194304};
    memset(p,0,512); p[510]=0x55; p[511]=0xaa;
    le32(p+440, (mode==2 || (mode==5 && !third(device))) ? 0xC1105232 : 0xC1105A16);
    for(int i=0;i<4;i++) {
        unsigned char *entry=p+446+16*i;
        entry[0]=i ? 0 : 0x80; entry[4]=i ? 0x83 : 0x0c;
        le32(entry+8,starts[i]); le32(entry+12,sizes[i]);
    }
    if(mode==9) le32(p+446+16+8,2048); /* Overlapping p2 */
}
static void fill_sb(unsigned char *p, int partition) {
    memset(p,0,1024);
    if(partition==2) {
        le32(p,0xe0f5e1e2U); p[12]=12; le32(p+36,176052);
        if(mode==10) p[0]=0;
    } else {
        p[56]=0x53; p[57]=0xef; le32(p+24,2);
        le32(p+4,partition==3 ? 16384 : 524288);
        strcpy((char *)p+120,partition==3 ? "CT1105_META_V6" : "CT1105_DATA_V6");
        if(mode==3 && partition==4) strcpy((char *)p+120,"userdata");
    }
}
long ct1105_test_syscall(long n,long a,long b,long c,long d,long e,long f) {
    (void)e;(void)f;
    if(n==SYS_openat) {
        const char *p=(const char *)b;
        if(strstr(p,"mmc") || strstr(p,"mtd")) abort();
        if(strstr(p,"/lineage/")) legacy_opens++;
        if((c & 3)==O_RDWR) rw_opens++;
        int fd=16+(serialfd++ % 112); snprintf(paths[fd],sizeof(paths[fd]),"%s",p); return fd;
    }
    if(n==SYS_write) {
        size_t used=strlen(logbuf), length=(size_t)c;
        if(used+length<sizeof(logbuf)) { memcpy(logbuf+used,(void *)b,length); logbuf[used+length]=0; }
        return c;
    }
    if(n==SYS_newfstatat) {
        const char *p=(char *)b; struct stat_k *st=(struct stat_k *)c;
        memset(st,0,sizeof(*st)); st->st_dev=1;
        if(strstr(p,"/ct1105_boot_sync")) return mode==12 ? 0 : -2;
        if(strstr(p,"/sys/class/block/sd")) {
            if(!strstr(p,"/sda") && !(mode==5 && third(p))) return -2;
            if(mode==1 && part(p)>=2) return -2;
        }
        return 0;
    }
    if(n==SYS_readlinkat) {
        const char *target=mode==4 ? "../../devices/pci0000/ata1/block/sda" :
            "../../devices/platform/f9890000.usb/usb1/1-1/1-1:1.0/host0/target0/block/sda";
        size_t length=strlen(target); if(length>(size_t)d) return -1;
        memcpy((void *)c,target,length); return length;
    }
    if(n==SYS_pread64) {
        unsigned char raw[1024]; const char *p=paths[a];
        int partition=part(p);
        if(mode==8 && partition==4) return 0;
        if(partition) fill_sb(raw,partition); else fill_mbr(raw,p);
        long offset=d-(partition ? 1024 : 0), length=partition ? 1024 : 512;
        if(offset<0 || offset+c>length) abort();
        memcpy((void *)b,raw+offset,c); return c;
    }
    if(n==SYS_ioctl) {
        const char *p=paths[a];
        if(b==BLKGETSIZE64) {
            int partition=part(p);
            *(uint64_t *)c=partition==2 ? (800ULL<<20) : partition==3 ? (64ULL<<20) :
                            partition==4 ? (2048ULL<<20) : (uint64_t)6227968*512;
            if(mode==11 && partition==4) *(uint64_t *)c-=512;
            return 0;
        }
        if(b==LOOP_SET_FD) {
            if(mode==7 && strstr(p,"loop13")) return -16;
            if(binds<3) snprintf(backings[binds],128,"%s",paths[c]);
            binds++; return 0;
        }
        if(b==LOOP_SET_STATUS64) return mode==6 ? -5 : 0;
        if(b==LOOP_SET_DIRECT_IO) {
            if(binds!=3 || !strstr(p,"/loop14") || c!=1) abort();
            direct_io++; return mode==13 ? -22 : 0;
        }
        if(b==BLKRASET) {
            if(binds!=3 || strcmp(p,backings[2]) || c!=2048) abort();
            read_ahead++; return mode==14 ? -13 : 0;
        }
        if(b==LOOP_CLR_FD) { clears++; return 0; }
    }
    if(n==SYS_mount && c && !strcmp((char *)c,"vfat")) { fat_mounts++; return 0; }
    if(n==SYS_clone) { forks++; return 123; }
    if(n==SYS_execve) { execs++; longjmp(finished,1); }
    if(n==SYS_nanosleep && strstr(logbuf,"refusing legacy FAT")) longjmp(finished,2);
    if(n==SYS_exit_group) abort();
    return 0;
}
int main(int argc,char **argv) {
    if(argc!=2) return 99; mode=atoi(argv[1]);
    if(mode==15) {
        int result=bind_loop_dev("/preinit_tmp/dev/loop14",14,
                                 "/preinit_tmp/usb/lineage/userdata.img",LOOP_READ_WRITE);
        return !(result==0 && binds==1 && legacy_opens==1 && !direct_io && !read_ahead);
    }
    if(!setjmp(finished)) main_preinit(0,NULL,NULL);
    printf("binds=%d clears=%d rw=%d fat=%d legacy=%d exec=%d forks=%d\n%s",
           binds,clears,rw_opens,fat_mounts,legacy_opens,execs,forks,logbuf);
    if(fat_mounts || legacy_opens) return 20;
    if(mode==0 || mode==5 || mode==13 || mode==14) {
        const char *disk=mode==5 ? "/sdc" : "/sda";
        if(direct_io!=1 || read_ahead!=1) return 22;
        if(mode==13 && !strstr(logbuf,"using buffered I/O")) return 23;
        if(mode==14 && !strstr(logbuf,"Could not apply 1 MiB read-ahead")) return 24;
        return !(binds==3 && execs==1 && forks==0 && strstr(backings[0],disk) &&
                 strstr(backings[1],disk) && strstr(backings[2],disk));
    }
    if(direct_io || read_ahead || execs || forks || !strstr(logbuf,"refusing legacy FAT")) return 21;
    if(mode==6) return !(binds>0 && binds==clears && rw_opens==0);
    if(mode==7) return !(binds>0 && binds==clears);
    return !(binds==0 && rw_opens==0);
}
'''


class StrictMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="ct1105-media-test-")
        root = Path(cls.temp.name)
        (root / "display_startup_embedded.h").write_text(
            '#define CT1105_DISPLAY_VIA_INIT 1\nstatic const char ct1105_display_startup[]="";\n')
        source = root / "mock.c"
        source.write_text(MOCK)
        cls.binary = root / "mock"
        subprocess.run([shutil.which("cc"), "-std=c11", "-O0", "-fno-builtin", "-I", str(root),
                        "-I", str(HERE), str(source), "-o", str(cls.binary)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_case(self, mode):
        result = subprocess.run([str(self.binary), str(mode)], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_valid_mbr_ignores_present_legacy_fat_images(self): self.run_case(0)
    def test_fat_only_disk_never_reaches_android_init(self): self.run_case(1)
    def test_legacy_mbr_generation_is_rejected(self): self.run_case(2)
    def test_old_userdata_label_is_rejected_before_rw_open(self): self.run_case(3)
    def test_non_usb_scsi_disk_is_rejected(self): self.run_case(4)
    def test_valid_third_usb_is_selected_over_old_first_usb(self): self.run_case(5)
    def test_failed_readonly_loop_configuration_is_rolled_back(self): self.run_case(6)
    def test_partial_loop_binding_is_rolled_back(self): self.run_case(7)
    def test_truncated_superblock_is_rejected(self): self.run_case(8)
    def test_wrong_partition_geometry_is_rejected(self): self.run_case(9)
    def test_wrong_system_filesystem_is_rejected(self): self.run_case(10)
    def test_kernel_partition_size_must_match_mbr(self): self.run_case(11)
    def test_direct_io_refusal_keeps_valid_userdata_buffered(self): self.run_case(13)
    def test_read_ahead_refusal_keeps_bootable_userdata(self): self.run_case(14)
    def test_legacy_file_backed_userdata_keeps_original_io(self): self.run_case(15)


if __name__ == "__main__":
    unittest.main()
