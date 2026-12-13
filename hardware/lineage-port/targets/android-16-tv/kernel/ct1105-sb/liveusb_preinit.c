/*
 * CT1105-SB (Hi3798CV200) Live-USB Pre-Init Wrapper v6 (/init -> /init.real)
 * ==========================================================================
 * Runs as PID 1 before Android 16 first_stage_init (/init.real) on ACK GKI 6.12
 * (where CONFIG_DEVTMPFS is NOT set!) by mounting sysfs on /preinit_tmp/sys,
 * polling /preinit_tmp/sys/class/block/sd[a-d]*, creating private block nodes
 * with mknod(8, minor) under /preinit_tmp/dev. Init-managed display builds
 * accept only the generation-tagged four-partition MBR candidate, validate
 * its USB ancestry, partition sizes and filesystem headers, then bind actual
 * partitions 2..4 to loop12..14. They never inspect legacy FAT images and need
 * both ramdisk and system fstab to use those loop devices.
 *
 * The legacy helper build retains the older FAT image mode, binding:
 *   - /dev/loop12 (7:12) <- /lineage/system.img   (RO EROFS)
 *   - /dev/loop13 (7:13) <- /lineage/metadata.img (RW ext4)
 *   - /dev/loop14 (7:14) <- /lineage/userdata.img (RW ext4)
 *
 * Spawns a zero-FD helper child before execve("/init.real") that:
 *   1. Anchors cwd inside Android's live /dev tmpfs across SwitchRoot("/system").
 *   2. Exposes /dev/block/sda2..4 (7:12..14) once second-stage ueventd finishes.
 *   3. Once /data mounts, forces simpledrm card0-Unknown-1 status="on", binds
 *      simpledrm-patched libminigbm_gralloc.so + composer3-service.ranchu, and
 *      launches drm_prime_crtc with checked readiness before starting display
 *      services. Init-managed builds instead delegate display to Android init.
 *
 * Strictly touches ZERO internal flash devices (mtd* / mmcblk0*).
 */

#define _GNU_SOURCE
#include <stdint.h>
#include "display_startup_embedded.h"

#define SYS_lsetxattr   6
#define SYS_lgetxattr   9
#define SYS_dup3        24
#define SYS_ioctl       29
#define SYS_mknodat     33
#define SYS_mkdirat     34
#define SYS_unlinkat    35
#define SYS_umount2     39
#define SYS_mount       40
#define SYS_chdir       49
#define SYS_chroot      51
#define SYS_fchmod      52
#define SYS_openat      56
#define SYS_close       57
#define SYS_pipe2       59
#define SYS_read        63
#define SYS_write       64
#define SYS_pread64     67
#define SYS_readlinkat  78
#define SYS_newfstatat  79
#define SYS_fsync       82
#define SYS_exit_group  94
#define SYS_nanosleep   101
#define SYS_setsid      157
#define SYS_clone       220
#define SYS_execve      221
#define SYS_wait4       260

#define AT_FDCWD        (-100)
#define AT_REMOVEDIR    0x200

#define O_RDONLY        00
#define O_WRONLY        01
#define O_RDWR          02
#define O_CREAT         0100
#define O_TRUNC         01000
#define O_CLOEXEC       02000000

#define S_IFBLK         0060000

#define MS_RDONLY       1
#define MS_NOSUID       2
#define MS_NODEV        4
#define MS_NOEXEC       8
#define MS_REMOUNT      32
#define MS_NOATIME      1024
#define MS_BIND         4096
#define MNT_DETACH      2

#define LOOP_SET_FD         0x4C00
#define LOOP_CLR_FD         0x4C01
#define LOOP_SET_STATUS64   0x4C04
#define LOOP_SET_DIRECT_IO  0x4C08
#define BLKRASET            0x1262
#define LO_FLAGS_READ_ONLY  1
#define BLKGETSIZE64        0x80081272UL

/* The init-managed candidate is a complete four-partition image. Copying only
 * recovery.img onto an older FAT live USB must never select its stale /data. */
#define CT1105_CANDIDATE_DISK_ID 0xC1105A16U
#define CT1105_METADATA_LABEL "CT1105_META_V6"
#define CT1105_USERDATA_LABEL "CT1105_DATA_V6"

struct timespec_k {
    int64_t tv_sec;
    int64_t tv_nsec;
};

struct stat_k {
    uint64_t st_dev;
    uint64_t st_ino;
    uint32_t st_mode;
    uint32_t st_nlink;
    uint32_t st_uid;
    uint32_t st_gid;
    uint64_t st_rdev;
    uint64_t __pad1;
    int64_t  st_size;
    int32_t  st_blksize;
    int32_t  __pad2;
    int64_t  st_blocks;
    int64_t  st_atime;
    uint64_t st_atime_nsec;
    int64_t  st_mtime;
    uint64_t st_mtime_nsec;
    int64_t  st_ctime;
    uint64_t st_ctime_nsec;
    uint32_t __unused4;
    uint32_t __unused5;
};

struct loop_info64_k {
    uint64_t lo_device;
    uint64_t lo_inode;
    uint64_t lo_rdevice;
    uint64_t lo_offset;
    uint64_t lo_sizelimit;
    uint32_t lo_number;
    uint32_t lo_encrypt_type;
    uint32_t lo_encrypt_key_size;
    uint32_t lo_flags;
    uint8_t  lo_file_name[64];
    uint8_t  lo_crypt_name[64];
    uint8_t  lo_encrypt_key[32];
    uint64_t lo_init[2];
};

#ifdef CT1105_PREINIT_TEST
extern long ct1105_test_syscall(long, long, long, long, long, long, long);
#define sc6 ct1105_test_syscall
#else
static inline long sc6(long n, long a0, long a1, long a2, long a3, long a4, long a5) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a0;
    register long x1 __asm__("x1") = a1;
    register long x2 __asm__("x2") = a2;
    register long x3 __asm__("x3") = a3;
    register long x4 __asm__("x4") = a4;
    register long x5 __asm__("x5") = a5;
    __asm__ volatile("svc #0"
                     : "+r"(x0)
                     : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x8)
                     : "memory", "cc");
    return x0;
}
#endif

static int k_open(const char *path, int flags) {
    return (int)sc6(SYS_openat, AT_FDCWD, (long)path, flags, 0, 0, 0);
}
static int k_open3(const char *path, int flags, int mode) {
    return (int)sc6(SYS_openat, AT_FDCWD, (long)path, flags, mode, 0, 0);
}
static int k_close(int fd) {
    return (int)sc6(SYS_close, fd, 0, 0, 0, 0, 0);
}
static long k_write(int fd, const void *buf, unsigned long len) {
    return sc6(SYS_write, fd, (long)buf, (long)len, 0, 0, 0);
}
static int k_mkdir(const char *path, int mode) {
    return (int)sc6(SYS_mkdirat, AT_FDCWD, (long)path, mode, 0, 0, 0);
}
static int k_rmdir(const char *path) {
    return (int)sc6(SYS_unlinkat, AT_FDCWD, (long)path, AT_REMOVEDIR, 0, 0, 0);
}
static int k_mknod(const char *path, int mode, unsigned long dev) {
    return (int)sc6(SYS_mknodat, AT_FDCWD, (long)path, mode, (long)dev, 0, 0);
}
static int k_fstatat(const char *path, struct stat_k *st) {
    return (int)sc6(SYS_newfstatat, AT_FDCWD, (long)path, (long)st, 0, 0, 0);
}
static int k_stat(const char *path) {
    struct stat_k st;
    return k_fstatat(path, &st);
}
static int k_chdir(const char *path) {
    return (int)sc6(SYS_chdir, (long)path, 0, 0, 0, 0, 0);
}
static int k_mount(const char *src, const char *tgt, const char *fs, unsigned long flags, const void *data) {
    return (int)sc6(SYS_mount, (long)src, (long)tgt, (long)fs, (long)flags, (long)data, 0);
}
static int k_umount2(const char *tgt, int flags) {
    return (int)sc6(SYS_umount2, (long)tgt, flags, 0, 0, 0, 0);
}
static int k_ioctl(int fd, unsigned long req, long arg) {
    return (int)sc6(SYS_ioctl, fd, (long)req, arg, 0, 0, 0);
}
static void k_msleep(long ms) {
    struct timespec_k ts;
    ts.tv_sec = ms / 1000;
    ts.tv_nsec = (ms % 1000) * 1000000L;
    sc6(SYS_nanosleep, (long)&ts, 0, 0, 0, 0, 0);
}
static long k_fork(void) {
    return sc6(SYS_clone, 17, 0, 0, 0, 0, 0);
}
static unsigned long k_makedev(unsigned int maj, unsigned int min) {
    return ((unsigned long)(min & 0xff)) | ((unsigned long)(maj & 0xfff) << 8) |
           (((unsigned long)(min & ~0xffU)) << 12);
}

static unsigned long c_strlen(const char *s) {
    unsigned long n = 0;
    while (s[n]) n++;
    return n;
}

static void klog_at(const char *kmsg_path, const char *msg) {
    int fd = k_open(kmsg_path, O_WRONLY | O_CLOEXEC);
    if (fd >= 0) {
        k_write(fd, msg, c_strlen(msg));
        k_close(fd);
    }
}

static void klog(const char *msg) {
    klog_at("/dev/kmsg", msg);
}

static void memzero(void *p, unsigned long n) {
    volatile uint8_t *b = (volatile uint8_t *)p;
    for (unsigned long i = 0; i < n; i++) b[i] = 0;
}

void *memset(void *s, int c, unsigned long n) {
    volatile uint8_t *b = (volatile uint8_t *)s;
    for (unsigned long i = 0; i < n; i++) b[i] = (uint8_t)c;
    return s;
}

void *memcpy(void *dst, const void *src, unsigned long n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (unsigned long i = 0; i < n; i++) d[i] = s[i];
    return dst;
}

static int create_blk_alias(const char *dst, unsigned int loop_min) {
    if (k_stat(dst) != 0) {
        if (k_mknod(dst, S_IFBLK | 0600, k_makedev(7, loop_min)) != 0) return -1;
    }
    char ctx[128];
    long n = sc6(SYS_lgetxattr, (long)"block/sda1", (long)"security.selinux",
                 (long)ctx, sizeof(ctx), 0, 0);
    if (n <= 0) {
        n = sc6(SYS_lgetxattr, (long)"block/loop14", (long)"security.selinux",
                (long)ctx, sizeof(ctx), 0, 0);
    }
    if (n > 0) {
        sc6(SYS_lsetxattr, (long)dst, (long)"security.selinux",
            (long)ctx, n, 0, 0);
    }
    return 0;
}

static int bind_readonly_file(const char *src, const char *dst) {
    if (k_mount(src, dst, 0, MS_BIND, 0) != 0) {
        return -1;
    }
    /* Pass MS_BIND | MS_REMOUNT | MS_RDONLY directly to kernel do_reconfigure_mnt().
     * Android Toybox `mount -o remount,bind,ro` omits MS_BIND on remount, which
     * falls into superblock do_remount() and fails with EBUSY or remounts /data RO. */
    unsigned long ro_flags = MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOATIME;
    if (k_mount(0, dst, 0, ro_flags, 0) != 0 &&
        k_mount(0, dst, 0, MS_BIND | MS_REMOUNT | MS_RDONLY, 0) != 0) {
        k_umount2(dst, MNT_DETACH);
        return -2;
    }
    return 0;
}

static void ensure_stdio_null(void) {
    for (int i = 0; i < 3; i++) {
        int fd = k_open("/dev/null", O_RDWR);
        if (fd < 0) break;
        if (fd >= 3) {
            k_close(fd);
            break;
        }
    }
}

static void start_display(uint64_t ramdisk_dev) {
    /* cwd is the moved Android /dev mount. Wait for SwitchRoot before adopting
     * its parent as our root; otherwise a dynamic /system/bin/sh interpreter
     * would be looked up in the discarded first-stage ramdisk. */
    int rooted = 0;
    for (int i = 0; i < 600; i++) {
        struct stat_k st;
        if (ramdisk_dev != 0 && k_fstatat("..", &st) == 0 && st.st_dev != ramdisk_dev &&
            k_stat("../system/bin/sh") == 0 && k_stat("../proc/1") == 0) {
            if (sc6(SYS_chroot, (long)"..", 0, 0, 0, 0, 0) == 0 && k_chdir("/") == 0) {
                rooted = 1;
            }
            break;
        }
        k_msleep(100);
    }
    if (!rooted) {
        klog_at("kmsg", "<3>[ct1105-preinit] ERROR: Android root unavailable for display\n");
        return;
    }
    /* Preserved boots mounted /data around 47/68 s; APEX/zygote work could
     * continue much longer. Twenty minutes is a failure bound, not a delay. */
    for (int i = 0; i < 12000; i++) {
        if (k_stat("/data/local/tmp/m.so") == 0 &&
            k_stat("/data/local/tmp/hwc3") == 0 &&
            k_stat("/data/local/tmp/drm_prime_crtc") == 0 &&
            k_stat("/dev/dri/card0") == 0 &&
            k_stat("/sys/class/drm/card0-Unknown-1/status") == 0) {
            ensure_stdio_null();
            int req_p[2] = {-1, -1};
            int ack_p[2] = {-1, -1};
            if (sc6(SYS_pipe2, (long)req_p, 0, 0, 0, 0, 0) != 0 ||
                sc6(SYS_pipe2, (long)ack_p, 0, 0, 0, 0, 0) != 0) {
                if (req_p[0] >= 0) { k_close(req_p[0]); k_close(req_p[1]); }
                klog("<3>[ct1105-preinit] ERROR: display IPC pipe failed\n");
                return;
            }
            long child = k_fork();
            if (child == 0) {
                k_close(req_p[0]);
                k_close(ack_p[1]);
                if (req_p[1] != 8) {
                    sc6(SYS_dup3, req_p[1], 8, 0, 0, 0, 0);
                    k_close(req_p[1]);
                }
                if (ack_p[0] != 9) {
                    sc6(SYS_dup3, ack_p[0], 9, 0, 0, 0, 0);
                    k_close(ack_p[0]);
                }
                char *a[] = {"sh", "-c", (char *)ct1105_display_startup, 0};
                char *e[] = {
                    "PATH=/system/bin:/system/xbin:/vendor/bin",
                    "ANDROID_ROOT=/system",
                    "CT1105_BIND_IPC=1",
                    0
                };
                sc6(SYS_execve, (long)"/system/bin/sh", (long)a, (long)e, 0, 0, 0);
                sc6(SYS_exit_group, 127, 0, 0, 0, 0, 0);
                return;
            }
            k_close(req_p[1]);
            k_close(ack_p[0]);
            if (child < 0) {
                k_close(req_p[0]);
                k_close(ack_p[1]);
                klog("<3>[ct1105-preinit] ERROR: display setup fork failed\n");
                return;
            }
            char req_ch = 0;
            long nr;
            do { nr = sc6(SYS_read, req_p[0], (long)&req_ch, 1, 0, 0, 0); } while (nr == -4);
            if (nr == 1 && req_ch == 'B') {
                int r1 = bind_readonly_file("/data/local/tmp/m.so",
                                            "/system/vendor/lib/libminigbm_gralloc.so");
                int r2 = (r1 == 0)
                    ? bind_readonly_file("/data/local/tmp/hwc3",
                                         "/system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu")
                    : -1;
                const char *reply = (r1 == 0 && r2 == 0) ? "0\n" : "1\n";
                k_write(ack_p[1], reply, 2);
            }
            k_close(req_p[0]);
            k_close(ack_p[1]);
            int status = 0;
            long waited;
            do { waited = sc6(SYS_wait4, child, (long)&status, 0, 0, 0, 0); } while (waited == -4);
            if (waited != child || status != 0) {
                klog("<3>[ct1105-preinit] ERROR: display setup failed; no readiness claim\n");
            } else {
                klog("<6>[ct1105-preinit] Display setup script completed\n");
            }
            return;
        }
        k_msleep(100);
    }
    klog("<3>[ct1105-preinit] ERROR: display payload/devices absent after 20 minutes\n");
}

__attribute__((noreturn)) static void dev_alias_helper(uint64_t orig_dev_st_dev) {
    sc6(SYS_setsid, 0, 0, 0, 0, 0, 0);

    int anchored = 0;
    for (int i = 0; i < 7500; i++) {
        struct stat_k st;
        if ((orig_dev_st_dev != 0 && k_fstatat("/dev", &st) == 0 && st.st_dev != orig_dev_st_dev) ||
            k_fstatat("/dev/pts", &st) == 0) {
            if (k_chdir("/dev") == 0) {
                anchored = 1;
                break;
            }
        }
        k_msleep(2);
    }

    if (anchored) {
        for (int i = 0; i < 1500; i++) {
            if (k_stat("block/loop14") == 0) {
                break;
            }
            k_msleep(20);
        }
        k_msleep(50);
        k_mkdir("block", 0755);
        if (create_blk_alias("block/sda2", 12) != 0 ||
            create_blk_alias("block/sda3", 13) != 0 ||
            create_blk_alias("block/sda4", 14) != 0) {
            klog_at("kmsg", "<3>[ct1105-preinit] ERROR: block alias creation failed\n");
            sc6(SYS_exit_group, 1, 0, 0, 0, 0, 0);
        }
        klog_at("kmsg", "<6>[ct1105-preinit] External USB block aliases ready\n");

        k_msleep(2000);
        create_blk_alias("block/sda2", 12);
        create_blk_alias("block/sda3", 13);
        create_blk_alias("block/sda4", 14);

#if CT1105_DISPLAY_VIA_INIT
        klog_at("kmsg", "<6>[ct1105-preinit] Display preparation delegated to Android init\n");
#else
        start_display(orig_dev_st_dev);
#endif
    } else {
        klog("<3>[ct1105-preinit] ERROR: Android /dev anchor unavailable\n");
    }

    sc6(SYS_exit_group, 0, 0, 0, 0, 0, 0);
    for (;;) k_msleep(1000);
}

enum loop_backing_mode { LOOP_READ_ONLY, LOOP_READ_WRITE, LOOP_VALIDATED_USERDATA };

static int bind_loop_dev(const char *loop_node, int loop_idx, const char *backing_path,
                         enum loop_backing_mode mode) {
    int ro = mode == LOOP_READ_ONLY;
    k_mknod(loop_node, S_IFBLK | 0600, k_makedev(7, (unsigned int)loop_idx));
    int bfd = k_open(backing_path, (ro ? O_RDONLY : O_RDWR) | O_CLOEXEC);
    if (bfd < 0) return -1;
    int lfd = k_open(loop_node, (ro ? O_RDONLY : O_RDWR) | O_CLOEXEC);
    if (lfd < 0) {
        k_close(bfd);
        return -2;
    }
    if (k_ioctl(lfd, LOOP_SET_FD, bfd) < 0) {
        k_close(lfd);
        k_close(bfd);
        return -3;
    }
    if (ro) {
        struct loop_info64_k info;
        memzero(&info, sizeof(info));
        info.lo_flags = LO_FLAGS_READ_ONLY;
        if (k_ioctl(lfd, LOOP_SET_STATUS64, (long)&info) < 0) {
            k_ioctl(lfd, LOOP_CLR_FD, 0);
            k_close(lfd);
            k_close(bfd);
            return -4;
        }
    }
    if (mode == LOOP_VALIDATED_USERDATA) {
        /* Keep ext4's cache and avoid caching the same I/O again on the raw partition. */
        if (k_ioctl(lfd, LOOP_SET_DIRECT_IO, 1) == 0)
            klog("<6>[ct1105-preinit] Raw USB userdata loop direct I/O enabled\n");
        else
            klog("<4>[ct1105-preinit] Userdata loop direct I/O unavailable, using buffered I/O\n");

        /* BLKRASET uses 512-byte sectors and targets the disk of this exact bound fd. */
        if (k_ioctl(bfd, BLKRASET, 2048) < 0)
            klog("<4>[ct1105-preinit] Could not apply 1 MiB read-ahead to selected USB disk\n");
    }
    k_close(lfd);
    k_close(bfd);
    return 0;
}

#if CT1105_DISPLAY_VIA_INIT
static uint32_t read_le32(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
           (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static int read_at(int fd, void *buffer, unsigned long count, uint64_t offset) {
    unsigned long done = 0;
    while (done < count) {
        long n = sc6(SYS_pread64, fd, (long)((uint8_t *)buffer + done),
                     count - done, (long)(offset + done), 0, 0);
        if (n == -4) continue;
        if (n <= 0 || (unsigned long)n > count - done) return -1;
        done += (unsigned long)n;
    }
    return 0;
}

static int is_usb_disk(const char *sys_path) {
    char target[512];
    long n = sc6(SYS_readlinkat, AT_FDCWD, (long)sys_path,
                 (long)target, sizeof(target), 0, 0);
    if (n <= 0 || n >= (long)sizeof(target)) return 0;
    for (long i = 0; i + 4 < n; i++) {
        if (target[i] == '/' && target[i+1] == 'u' && target[i+2] == 's' &&
            target[i+3] == 'b' && target[i+4] >= '0' && target[i+4] <= '9') return 1;
    }
    return 0;
}

static int valid_candidate_mbr(const char *dev) {
    static const uint32_t starts[4] = {2048, 264192, 1902592, 2033664};
    static const uint32_t sectors[4] = {262144, 1638400, 131072, 4194304};
    uint8_t mbr[512];
    uint64_t bytes = 0;
    int fd = k_open(dev, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    int ok = read_at(fd, mbr, sizeof(mbr), 0) == 0 &&
             k_ioctl(fd, BLKGETSIZE64, (long)&bytes) == 0;
    k_close(fd);
    if (!ok || mbr[510] != 0x55 || mbr[511] != 0xaa ||
        read_le32(mbr + 440) != CT1105_CANDIDATE_DISK_ID ||
        bytes < ((uint64_t)starts[3] + sectors[3]) * 512) return 0;
    for (int i = 0; i < 4; i++) {
        const uint8_t *p = mbr + 446 + i * 16;
        if (p[0] != (i == 0 ? 0x80 : 0) || p[4] != (i == 0 ? 0x0c : 0x83) ||
            read_le32(p + 8) != starts[i] || read_le32(p + 12) != sectors[i]) return 0;
    }
    return 1;
}

static int label_matches(const uint8_t *label, const char *expected) {
    unsigned long n = c_strlen(expected);
    if (n > 16) return 0;
    for (unsigned long i = 0; i < 16; i++) {
        if (label[i] != (i < n ? (uint8_t)expected[i] : 0)) return 0;
    }
    return 1;
}

static int valid_candidate_fs(const char *dev, int partition) {
    static const uint64_t sizes[3] = {800ULL << 20, 64ULL << 20, 2048ULL << 20};
    uint8_t sb[1024];
    uint64_t bytes = 0;
    int fd = k_open(dev, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    int ok = k_ioctl(fd, BLKGETSIZE64, (long)&bytes) == 0 &&
             bytes == sizes[partition - 2] && read_at(fd, sb, sizeof(sb), 1024) == 0;
    k_close(fd);
    if (!ok) return 0;
    if (partition == 2) {
        if (read_le32(sb) != 0xe0f5e1e2U || sb[12] < 9 || sb[12] > 14) return 0;
        uint64_t used = (uint64_t)read_le32(sb + 36) << sb[12];
        return used > 1024 && used <= bytes;
    }
    if (sb[56] != 0x53 || sb[57] != 0xef || read_le32(sb + 24) > 6 ||
        read_le32(sb + 0x150) != 0) return 0;
    uint64_t used = (uint64_t)read_le32(sb + 4) << (10 + read_le32(sb + 24));
    return used == bytes && label_matches(sb + 120,
             partition == 3 ? CT1105_METADATA_LABEL : CT1105_USERDATA_LABEL);
}

static void clear_loop(const char *node) {
    int fd = k_open(node, O_RDONLY | O_CLOEXEC);
    if (fd >= 0) {
        k_ioctl(fd, LOOP_CLR_FD, 0);
        k_close(fd);
    }
}

static uint8_t sync_src_buf[131072];
static uint8_t sync_dst_buf[131072];

static long read_whole_bounded(const char *path, uint8_t *buf, unsigned long cap) {
    int fd = k_open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    unsigned long total = 0;
    while (total < cap) {
        long n = sc6(SYS_read, fd, (long)(buf + total), (long)(cap - total), 0, 0, 0);
        if (n == -4) continue;
        if (n < 0) {
            k_close(fd);
            return -1;
        }
        if (n == 0) {
            k_close(fd);
            return (long)total;
        }
        total += (unsigned long)n;
    }
    uint8_t extra = 0;
    long more = sc6(SYS_read, fd, (long)&extra, 1, 0, 0, 0);
    k_close(fd);
    return (more == 0) ? (long)total : -1;
}

static void sync_one_boot_file(const char *src_path, const char *dst_path, int mode) {
    long slen = read_whole_bounded(src_path, sync_src_buf, sizeof(sync_src_buf));
    if (slen <= 0) return;
    long dlen = read_whole_bounded(dst_path, sync_dst_buf, sizeof(sync_dst_buf));
    if (dlen == slen) {
        int same = 1;
        for (long i = 0; i < slen; i++) {
            if (sync_src_buf[i] != sync_dst_buf[i]) {
                same = 0;
                break;
            }
        }
        if (same) return;
    }
    int wfd = k_open3(dst_path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, mode);
    if (wfd < 0) return;
    long off = 0;
    while (off < slen) {
        long nw = k_write(wfd, sync_src_buf + off, (unsigned long)(slen - off));
        if (nw == -4) continue;
        if (nw <= 0) break;
        off += nw;
    }
    sc6(SYS_fchmod, wfd, mode, 0, 0, 0, 0);
    sc6(SYS_fsync, wfd, 0, 0, 0, 0, 0);
    k_close(wfd);

    char ctx[128];
    if (sc6(SYS_lgetxattr, (long)dst_path, (long)"security.selinux", (long)ctx, sizeof(ctx), 0, 0) <= 0) {
        long cn = sc6(SYS_lgetxattr, (long)"/preinit_tmp/data/local/tmp/m.so",
                      (long)"security.selinux", (long)ctx, sizeof(ctx), 0, 0);
        if (cn > 0) {
            sc6(SYS_lsetxattr, (long)dst_path, (long)"security.selinux", (long)ctx, cn, 0, 0);
        }
    }
    klog("<6>[ct1105-preinit] Synced updated ramdisk voice payload into /data/local/tmp\n");
}

static void sync_boot_payloads_to_userdata(void) {
    if (k_stat("/ct1105_boot_sync/voice_boot.sh") != 0) return;
    k_mkdir("/preinit_tmp/data", 0700);
    if (k_mount("/preinit_tmp/dev/loop14", "/preinit_tmp/data", "ext4", MS_NOATIME, 0) == 0) {
        if (k_stat("/preinit_tmp/data/local/tmp") == 0) {
            sync_one_boot_file("/ct1105_boot_sync/VoiceServiceTV.apk",
                               "/preinit_tmp/data/local/tmp/VoiceServiceTV.apk", 0644);
            sync_one_boot_file("/ct1105_boot_sync/HomePanelTV.apk",
                               "/preinit_tmp/data/local/tmp/HomePanelTV.apk", 0644);
            sync_one_boot_file("/ct1105_boot_sync/voice_boot.sh",
                               "/preinit_tmp/data/local/tmp/voice_boot.sh", 0755);
            sync_one_boot_file("/ct1105_boot_sync/display_prepare.sh",
                               "/preinit_tmp/data/local/tmp/display_prepare.sh", 0755);
            sync_one_boot_file("/ct1105_boot_sync/ct1105_cx20921_ctl",
                               "/preinit_tmp/data/local/tmp/ct1105_cx20921_ctl", 0755);
            sync_one_boot_file("/ct1105_boot_sync/ct1105_resetprop",
                               "/preinit_tmp/data/local/tmp/ct1105_resetprop", 0755);
        }
        k_umount2("/preinit_tmp/data", 0);
    }
}

static int try_bind_candidate(const char *sys_disk, const char *disk,
                              const char *p2, const char *p3, const char *p4) {
    if (!is_usb_disk(sys_disk) || !valid_candidate_mbr(disk) ||
        !valid_candidate_fs(p2, 2) || !valid_candidate_fs(p3, 3) || !valid_candidate_fs(p4, 4)) return 0;
    if (bind_loop_dev("/preinit_tmp/dev/loop12", 12, p2, LOOP_READ_ONLY) != 0) return 0;
    if (bind_loop_dev("/preinit_tmp/dev/loop13", 13, p3, LOOP_READ_WRITE) != 0) {
        clear_loop("/preinit_tmp/dev/loop12");
        return 0;
    }
    if (bind_loop_dev("/preinit_tmp/dev/loop14", 14, p4, LOOP_VALIDATED_USERDATA) != 0) {
        clear_loop("/preinit_tmp/dev/loop13");
        clear_loop("/preinit_tmp/dev/loop12");
        return 0;
    }
    sync_boot_payloads_to_userdata();
    klog("<6>[ct1105-preinit] Validated CT1105 candidate MBR partitions -> loop12..14; legacy FAT disabled\n");
    return 1;
}
#endif

static int try_bind_fat_usb(const char *dev_node) {
    int mrc = k_mount(dev_node, "/preinit_tmp/usb", "vfat", MS_NOATIME,
                      "fmask=0000,dmask=0000,shortname=mixed,utf8");
    if (mrc < 0) {
        mrc = k_mount(dev_node, "/preinit_tmp/usb", "vfat", MS_NOATIME, 0);
    }
    if (mrc != 0) {
        return 0;
    }

    int ok = 0;
    if (k_stat("/preinit_tmp/usb/lineage/system.img") == 0 &&
        k_stat("/preinit_tmp/usb/lineage/metadata.img") == 0 &&
        k_stat("/preinit_tmp/usb/lineage/userdata.img") == 0) {
        int r1 = bind_loop_dev("/preinit_tmp/dev/loop12", 12,
                               "/preinit_tmp/usb/lineage/system.img", LOOP_READ_ONLY);
        int r2 = bind_loop_dev("/preinit_tmp/dev/loop13", 13,
                               "/preinit_tmp/usb/lineage/metadata.img", LOOP_READ_WRITE);
        int r3 = bind_loop_dev("/preinit_tmp/dev/loop14", 14,
                               "/preinit_tmp/usb/lineage/userdata.img", LOOP_READ_WRITE);
        if (r1 == 0 && r2 == 0 && r3 == 0) {
            klog("<6>[ct1105-preinit] Bound FAT32 /lineage/*.img -> loop12..14 OK\n");
            ok = 1;
        } else {
            klog("<3>[ct1105-preinit] ERROR: bind_loop_dev failed on /lineage/*.img\n");
        }
    }
    k_umount2("/preinit_tmp/usb", MNT_DETACH);
    return ok;
}

int main_preinit(int argc, char **argv, char **envp) {
    (void)argc;
    klog("<6>[ct1105-preinit] v6 Live-USB preinit starting (external USB + checked display startup)\n");

    int need_dev_aliases = 0;

    if (k_mkdir("/preinit_tmp", 0700) == 0 || k_stat("/preinit_tmp") == 0) {
        if (k_mount("tmpfs", "/preinit_tmp", "tmpfs", MS_NOSUID | MS_NOEXEC, "mode=0700") == 0) {
            k_mkdir("/preinit_tmp/sys", 0700);
            k_mkdir("/preinit_tmp/dev", 0700);
            k_mkdir("/preinit_tmp/usb", 0700);
            k_mount("sysfs", "/preinit_tmp/sys", "sysfs", MS_NOSUID | MS_NOEXEC | MS_NODEV, 0);

            int bound = 0;

            for (int tick = 0; tick < 200 && !bound; tick++) {
                for (int d = 0; d < 4 && !bound; d++) {
                    char letter = (char)('a' + d);
                    unsigned int base_min = (unsigned int)(d * 16);

                    char sys_p0[40] = "/preinit_tmp/sys/class/block/sdX";
                    char sys_p1[40] = "/preinit_tmp/sys/class/block/sdX1";
                    char sys_p2[40] = "/preinit_tmp/sys/class/block/sdX2";
                    char sys_p3[40] = "/preinit_tmp/sys/class/block/sdX3";
                    char sys_p4[40] = "/preinit_tmp/sys/class/block/sdX4";
                    sys_p0[31] = letter;
                    sys_p1[31] = letter;
                    sys_p2[31] = letter;
                    sys_p3[31] = letter;
                    sys_p4[31] = letter;

                    char dev_p0[32] = "/preinit_tmp/dev/sdX";
                    char dev_p1[32] = "/preinit_tmp/dev/sdX1";
                    char dev_p2[32] = "/preinit_tmp/dev/sdX2";
                    char dev_p3[32] = "/preinit_tmp/dev/sdX3";
                    char dev_p4[32] = "/preinit_tmp/dev/sdX4";
                    dev_p0[19] = letter;
                    dev_p1[19] = letter;
                    dev_p2[19] = letter;
                    dev_p3[19] = letter;
                    dev_p4[19] = letter;

#if CT1105_DISPLAY_VIA_INIT
                    /* Never mount FAT or open legacy image files in this mode.
                     * Validate read-only before making any RW loop binding. */
                    if (k_stat(sys_p0) == 0 && k_stat(sys_p1) == 0 &&
                        k_stat(sys_p2) == 0 && k_stat(sys_p3) == 0 && k_stat(sys_p4) == 0) {
                        k_mknod(dev_p0, S_IFBLK | 0600, k_makedev(8, base_min));
                        k_mknod(dev_p2, S_IFBLK | 0600, k_makedev(8, base_min + 2));
                        k_mknod(dev_p3, S_IFBLK | 0600, k_makedev(8, base_min + 3));
                        k_mknod(dev_p4, S_IFBLK | 0600, k_makedev(8, base_min + 4));
                        if (try_bind_candidate(sys_p0, dev_p0, dev_p2, dev_p3, dev_p4)) {
                            bound = 1;
                            need_dev_aliases = 1;
                        }
                    }
#else
                    if (k_stat(sys_p1) == 0) {
                        k_mknod(dev_p1, S_IFBLK | 0600, k_makedev(8, base_min + 1));
                        if (try_bind_fat_usb(dev_p1)) {
                            bound = 1;
                            need_dev_aliases = 1;
                        }
                    }

                    if (!bound && k_stat(sys_p1) != 0 && k_stat(sys_p0) == 0) {
                        k_mknod(dev_p0, S_IFBLK | 0600, k_makedev(8, base_min));
                        if (try_bind_fat_usb(dev_p0)) {
                            bound = 1;
                            need_dev_aliases = 1;
                        }
                    }

                    if (!bound && k_stat(sys_p2) == 0 && k_stat(sys_p3) == 0 && k_stat(sys_p4) == 0) {
                        k_mknod(dev_p2, S_IFBLK | 0600, k_makedev(8, base_min + 2));
                        k_mknod(dev_p3, S_IFBLK | 0600, k_makedev(8, base_min + 3));
                        k_mknod(dev_p4, S_IFBLK | 0600, k_makedev(8, base_min + 4));
                        int r1 = bind_loop_dev("/preinit_tmp/dev/loop12", 12, dev_p2, LOOP_READ_ONLY);
                        int r2 = bind_loop_dev("/preinit_tmp/dev/loop13", 13, dev_p3, LOOP_READ_WRITE);
                        int r3 = bind_loop_dev("/preinit_tmp/dev/loop14", 14, dev_p4, LOOP_READ_WRITE);
                        if (r1 == 0 && r2 == 0 && r3 == 0) {
                            klog("<6>[ct1105-preinit] Bound MBR partitions sdX2..4 -> loop12..14 OK\n");
                            bound = 1;
                            need_dev_aliases = 1;
                        }
                    }
#endif
                }
                if (!bound) k_msleep(100);
            }

            if (!bound) {
                klog("<3>[ct1105-preinit] WARNING: USB Live media not detected within 20s\n");
            }

            k_umount2("/preinit_tmp/sys", MNT_DETACH);
            k_umount2("/preinit_tmp", MNT_DETACH);
        }
        k_rmdir("/preinit_tmp");
    }

#if CT1105_DISPLAY_VIA_INIT
    if (!need_dev_aliases) {
        klog("<2>[ct1105-preinit] FATAL: validated four-partition candidate absent; refusing legacy FAT and init handoff\n");
        for (;;) k_msleep(1000);
    }
#endif

#if !CT1105_DISPLAY_VIA_INIT
    if (need_dev_aliases) {
        struct stat_k dev_st0;
        uint64_t orig_st_dev = (k_fstatat("/dev", &dev_st0) == 0) ? dev_st0.st_dev : 0;
        long child = k_fork();
        if (child == 0) {
            dev_alias_helper(orig_st_dev);
        } else if (child < 0) {
            klog("<3>[ct1105-preinit] ERROR: could not start USB/display helper\n");
        }
    }
#endif

    char *real_argv[2] = {"/init", 0};
    if (argv && argv[0]) {
        sc6(SYS_execve, (long)"/init.real", (long)argv, (long)envp, 0, 0, 0);
    }
    sc6(SYS_execve, (long)"/init.real", (long)real_argv, (long)envp, 0, 0, 0);
    klog("<2>[ct1105-preinit] FATAL: execve(/init.real) failed!\n");
    for (;;) k_msleep(1000);
}

#ifndef CT1105_PREINIT_TEST
__asm__(
    ".section .text._start,\"ax\",%progbits\n"
    ".globl _start\n"
    ".type _start,%function\n"
    "_start:\n"
    "    ldr x0, [sp]\n"
    "    add x1, sp, #8\n"
    "    add x2, x0, #1\n"
    "    add x2, x1, x2, lsl #3\n"
    "    mov x3, sp\n"
    "    and sp, x3, #~15\n"
    "    bl main_preinit\n"
    "1:  b 1b\n"
);
#endif
