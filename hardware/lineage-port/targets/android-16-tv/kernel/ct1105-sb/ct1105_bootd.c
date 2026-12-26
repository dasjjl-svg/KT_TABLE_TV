// SPDX-License-Identifier: GPL-2.0
/*
 * CT1105-SB Native Freestanding AArch64 Boot & Steady-State Tuner (ct1105_bootd)
 *
 * Built freestanding (-nostdlib -fno-stack-protector -static -Os -s, < 16 KiB)
 * using raw AArch64 Linux syscalls with zero libc overhead and zero subshell forks:
 *   1. ct1105_ir_tune [delay] [period]  (or ct1105_bootd --ir [delay] [period]):
 *      Enables +nec on /sys/class/rc/rc0/protocols and programs EVIOCSREP
 *      (default 260 ms / 65 ms) on matching /dev/input/event* IR receivers.
 *   2. ct1105_bootd --steady:
 *      Applies post-boot steady-state tuning in < 2 ms in-process:
 *        - CPUFreq schedutil (400000..1596000 kHz, rate_limit_us = 5000)
 *        - Mali-T720 Panfrost devfreq simple_ondemand (200..500 MHz, 50 ms, power/control=on)
 *        - Internal eMMC mmcblk0 queue tuning (128 KiB read-ahead, rq_affinity=2, iostats=0)
 *        - VM / MGLRU tuning (swappiness=100, page-cluster=0, dirty bytes, extra_free_kbytes=24576)
 *        - Network sysctls (fq_codel, tcp_fastopen=3, tcp_notsent_lowat=131072, RPS=c)
 *        - IRQ SMP affinity (f9841000.ethernet & ath10k_pci -> CPU2 '4', f9200000.gpu -> CPU1 '2')
 *        - Selective thread nice + /dev/cpuset/foreground/tasks boost:
 *            surfaceflinger / composer3 / audioserver -> -8
 *            c2_hal / media.swcodec                   -> -4
 *            org.ct1105.homepanel.tv (main + RenderThread* + hwuiTask*) -> -6
 */

#include <stdint.h>
#include <asm/ioctl.h>
#include <asm/unistd.h>
#include <linux/input.h>

#define AT_FDCWD        (-100)
#define O_RDONLY        00
#define O_WRONLY        01
#define O_RDWR          02
#define O_DIRECTORY     040000
#define O_CLOEXEC       02000000

#define PRIO_PROCESS    0

struct linux_dirent64 {
    uint64_t       d_ino;
    int64_t        d_off;
    unsigned short d_reclen;
    unsigned char  d_type;
    char           d_name[];
};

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

static unsigned long c_strlen(const char *s) {
    unsigned long n = 0;
    while (s && s[n]) n++;
    return n;
}

static int streq(const char *a, const char *b) {
    if (!a || !b) return 0;
    while (*a && *b) {
        if (*a != *b) return 0;
        a++;
        b++;
    }
    return *a == *b;
}

static int starts_with(const char *s, const char *pfx) {
    while (*pfx) {
        if (*s++ != *pfx++) return 0;
    }
    return 1;
}

static int ends_with(const char *s, const char *sfx) {
    unsigned long sl = c_strlen(s);
    unsigned long fl = c_strlen(sfx);
    if (sl < fl) return 0;
    return streq(s + sl - fl, sfx);
}

static int str_contains(const char *hay, const char *needle) {
    if (!hay || !needle || !*needle) return 0;
    for (; *hay; hay++) {
        const char *h = hay;
        const char *n = needle;
        while (*h && *n && *h == *n) {
            h++;
            n++;
        }
        if (!*n) return 1;
    }
    return 0;
}

static int str_contains_span(const char *hay, unsigned long len, const char *needle) {
    unsigned long nl = c_strlen(needle);
    if (nl == 0 || len < nl) return 0;
    for (unsigned long i = 0; i + nl <= len; i++) {
        unsigned long j = 0;
        while (j < nl && hay[i + j] == needle[j]) j++;
        if (j == nl) return 1;
    }
    return 0;
}

static int parse_uint(const char *s, int *out) {
    if (!s || *s < '0' || *s > '9') return -1;
    int v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10 + (*s - '0');
        s++;
    }
    if (*s != '\0') return -1;
    *out = v;
    return 0;
}

static char *append_str(char *dst, char *end, const char *src) {
    while (*src && dst < end) {
        *dst++ = *src++;
    }
    *dst = '\0';
    return dst;
}

static char *append_uint(char *dst, char *end, unsigned int val) {
    char tmp[16];
    int i = 0;
    if (val == 0) {
        tmp[i++] = '0';
    } else {
        while (val > 0 && i < (int)sizeof(tmp)) {
            tmp[i++] = (char)('0' + (val % 10U));
            val /= 10U;
        }
    }
    while (i > 0 && dst < end) {
        *dst++ = tmp[--i];
    }
    *dst = '\0';
    return dst;
}

static int sys_open(const char *path, int flags) {
    return (int)sc6(__NR_openat, AT_FDCWD, (long)path, flags, 0, 0, 0);
}

static void sys_close(int fd) {
    sc6(__NR_close, fd, 0, 0, 0, 0, 0);
}

static long sys_read(int fd, void *buf, unsigned long len) {
    return sc6(__NR_read, fd, (long)buf, (long)len, 0, 0, 0);
}

static long sys_write(int fd, const void *buf, unsigned long len) {
    return sc6(__NR_write, fd, (long)buf, (long)len, 0, 0, 0);
}

static int write_file_str(const char *path, const char *val) {
    int fd = sys_open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    long n = sys_write(fd, val, c_strlen(val));
    sys_close(fd);
    return (n > 0) ? 0 : -1;
}

static int write_dir_attr(const char *dir, const char *sub, const char *attr, const char *val) {
    char path[256];
    char *end = path + sizeof(path) - 1;
    char *p = append_str(path, end, dir);
    p = append_str(p, end, "/");
    p = append_str(p, end, sub);
    p = append_str(p, end, "/");
    append_str(p, end, attr);
    return write_file_str(path, val);
}

static long read_small_file(const char *path, char *buf, unsigned long cap) {
    if (cap == 0) return -1;
    int fd = sys_open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    unsigned long total = 0;
    while (total < cap - 1) {
        long n = sys_read(fd, buf + total, cap - 1 - total);
        if (n <= 0) break;
        total += (unsigned long)n;
    }
    sys_close(fd);
    buf[total] = '\0';
    return (long)total;
}

static int tune_ir_repeat(const char *delay_arg, const char *period_arg, int verbose) {
    int delay_ms = 260;
    int period_ms = 65;
    if (delay_arg) parse_uint(delay_arg, &delay_ms);
    if (period_arg) parse_uint(period_arg, &period_ms);
    if (delay_ms < 120 || delay_ms > 1000) delay_ms = 260;
    if (period_ms < 30 || period_ms > 500) period_ms = 65;

    write_file_str("/sys/class/rc/rc0/protocols", "+nec\n");
    write_file_str("/sys/class/rc/rc1/protocols", "+nec\n");

    int tuned = 0;
    for (unsigned int i = 0; i < 32U; i++) {
        char path[48];
        char *end = path + sizeof(path) - 1;
        char *p = append_str(path, end, "/dev/input/event");
        append_uint(p, end, i);

        int fd = sys_open(path, O_RDWR | O_CLOEXEC);
        if (fd < 0) continue;

        char name[128];
        memset(name, 0, sizeof(name));
        if (sc6(__NR_ioctl, fd, (long)EVIOCGNAME(sizeof(name) - 1), (long)name, 0, 0, 0) >= 0) {
            if (str_contains(name, "hix5hd2-ir") || str_contains(name, "rc-kt") ||
                str_contains(name, "ir") || str_contains(name, "IR")) {
                unsigned int rep[2] = { (unsigned int)delay_ms, (unsigned int)period_ms };
                if (sc6(__NR_ioctl, fd, (long)EVIOCSREP, (long)rep, 0, 0, 0) == 0) {
                    tuned++;
                    if (verbose) {
                        char msg[256];
                        char *me = msg + sizeof(msg) - 1;
                        char *m = append_str(msg, me, "[ct1105-ir-tune] ");
                        m = append_str(m, me, path);
                        m = append_str(m, me, " (");
                        m = append_str(m, me, name);
                        m = append_str(m, me, "): repeat delay=");
                        m = append_uint(m, me, (unsigned int)delay_ms);
                        m = append_str(m, me, "ms period=");
                        m = append_uint(m, me, (unsigned int)period_ms);
                        m = append_str(m, me, "ms\n");
                        sys_write(1, msg, (unsigned long)(m - msg));
                    }
                }
            }
        }
        sys_close(fd);
    }
    return (tuned > 0) ? 0 : 1;
}

static void tune_cpufreq_schedutil(void) {
    const char *root = "/sys/devices/system/cpu/cpufreq";
    int dfd = sys_open(root, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dfd >= 0) {
        uint8_t dbuf[1024];
        for (;;) {
            long nread = sc6(__NR_getdents64, dfd, (long)dbuf, sizeof(dbuf), 0, 0, 0);
            if (nread <= 0) break;
            for (long pos = 0; pos < nread; ) {
                struct linux_dirent64 *d = (struct linux_dirent64 *)(dbuf + pos);
                if (starts_with(d->d_name, "policy")) {
                    write_dir_attr(root, d->d_name, "scaling_governor", "schedutil\n");
                    write_dir_attr(root, d->d_name, "scaling_max_freq", "1596000\n");
                    write_dir_attr(root, d->d_name, "scaling_min_freq", "400000\n");
                    write_dir_attr(root, d->d_name, "scaling_max_freq", "1596000\n");
                    write_dir_attr(root, d->d_name, "schedutil/rate_limit_us", "5000\n");
                }
                pos += d->d_reclen;
            }
        }
        sys_close(dfd);
    }
    write_file_str("/sys/devices/system/cpu/cpufreq/schedutil/rate_limit_us", "5000\n");
}

static void tune_panfrost_devfreq(void) {
    /* Keep runtime PM always-on FIRST so Mali-T720 AXI slave @ 0xf9200000 never clock-gates */
    write_file_str("/sys/devices/platform/soc@f0000000/f9200000.gpu/power/control", "on\n");

    const char *root = "/sys/devices/platform/soc@f0000000/f9200000.gpu/devfreq";
    int dfd = sys_open(root, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dfd < 0) return;

    uint8_t dbuf[1024];
    for (;;) {
        long nread = sc6(__NR_getdents64, dfd, (long)dbuf, sizeof(dbuf), 0, 0, 0);
        if (nread <= 0) break;
        for (long pos = 0; pos < nread; ) {
            struct linux_dirent64 *d = (struct linux_dirent64 *)(dbuf + pos);
            if (d->d_name[0] != '.') {
                write_dir_attr(root, d->d_name, "governor", "simple_ondemand\n");
                write_dir_attr(root, d->d_name, "max_freq", "500000000\n");
                write_dir_attr(root, d->d_name, "min_freq", "300000000\n");
                write_dir_attr(root, d->d_name, "max_freq", "500000000\n");
                write_dir_attr(root, d->d_name, "polling_interval", "50\n");
            }
            pos += d->d_reclen;
        }
    }
    sys_close(dfd);
}

static void tune_block_vm_and_net(void) {
    /* Internal 8-bit DDR52 eMMC (mmcblk0) steady-state queue tuning */
    write_file_str("/sys/block/mmcblk0/queue/rotational", "0\n");
    write_file_str("/sys/block/mmcblk0/queue/add_random", "0\n");
    write_file_str("/sys/block/mmcblk0/queue/iostats", "0\n");
    write_file_str("/sys/block/mmcblk0/queue/read_ahead_kb", "128\n");
    write_file_str("/sys/block/mmcblk0/queue/nr_requests", "128\n");
    write_file_str("/sys/block/mmcblk0/queue/rq_affinity", "2\n");

    /* VM & MGLRU tuning for 2 GiB Android 16 TV + LZ4 ZRAM */
    write_file_str("/proc/sys/vm/page-cluster", "0\n");
    write_file_str("/proc/sys/vm/swappiness", "100\n");
    write_file_str("/proc/sys/vm/dirty_background_bytes", "4194304\n");
    write_file_str("/proc/sys/vm/dirty_bytes", "16777216\n");
    write_file_str("/proc/sys/vm/extra_free_kbytes", "24576\n");
    write_file_str("/sys/kernel/mm/lru_gen/enabled", "y\n");
    write_file_str("/sys/kernel/mm/lru_gen/min_ttl_ms", "1000\n");

    /* Low-latency TCP/qdisc & RPS steering across CPUs 2-3 */
    write_file_str("/proc/sys/net/core/default_qdisc", "fq_codel\n");
    write_file_str("/proc/sys/net/ipv4/tcp_fastopen", "3\n");
    write_file_str("/proc/sys/net/ipv4/tcp_notsent_lowat", "131072\n");
    write_file_str("/proc/sys/net/ipv4/tcp_slow_start_after_idle", "0\n");
    write_file_str("/proc/sys/net/core/netdev_max_backlog", "2048\n");
    write_file_str("/proc/sys/net/ipv4/tcp_rmem", "4096 131072 2097152\n");
    write_file_str("/proc/sys/net/ipv4/tcp_wmem", "4096 65536 1048576\n");
    write_file_str("/sys/class/net/eth0/tx_queue_len", "256\n");
    write_file_str("/sys/class/net/eth0/queues/rx-0/rps_cpus", "c\n");
    write_file_str("/sys/class/net/wlan0/queues/rx-0/rps_cpus", "c\n");
}

static char intr_buf[32768];

static void spread_irq_affinity(void) {
    long len = read_small_file("/proc/interrupts", intr_buf, sizeof(intr_buf));
    if (len <= 0) return;

    unsigned long i = 0;
    unsigned long total = (unsigned long)len;
    while (i < total) {
        unsigned long line_start = i;
        while (i < total && intr_buf[i] != '\n') i++;
        unsigned long line_len = i - line_start;
        if (i < total && intr_buf[i] == '\n') i++;

        const char *line = intr_buf + line_start;
        unsigned long k = 0;
        while (k < line_len && (line[k] == ' ' || line[k] == '\t')) k++;
        if (k >= line_len || line[k] < '0' || line[k] > '9') continue;

        unsigned int irq = 0;
        while (k < line_len && line[k] >= '0' && line[k] <= '9') {
            irq = irq * 10U + (unsigned int)(line[k] - '0');
            k++;
        }
        if (k >= line_len || line[k] != ':') continue;

        const char *mask = 0;
        if (str_contains_span(line, line_len, "f9841000.ethernet") ||
            str_contains_span(line, line_len, "ath10k_pci")) {
            mask = "4\n";
        } else if (str_contains_span(line, line_len, "f9200000.gpu")) {
            mask = "2\n";
        }
        if (mask) {
            char path[64];
            char *end = path + sizeof(path) - 1;
            char *p = append_str(path, end, "/proc/irq/");
            p = append_uint(p, end, irq);
            append_str(p, end, "/smp_affinity");
            write_file_str(path, mask);
        }
    }
}

static const char *path_basename(const char *s) {
    const char *base = s;
    for (; *s; s++) {
        if (*s == '/') base = s + 1;
    }
    return base;
}

static void strip_newline(char *s) {
    for (; *s; s++) {
        if (*s == '\n' || *s == '\r') {
            *s = '\0';
            return;
        }
    }
}

static int classify_process(unsigned int pid, int *nice_out, int *selective_out) {
    char path[64];
    char cmdline[192];
    char comm[64];
    char *end = path + sizeof(path) - 1;
    char *p = append_str(path, end, "/proc/");
    p = append_uint(p, end, pid);
    append_str(p, end, "/cmdline");

    cmdline[0] = '\0';
    read_small_file(path, cmdline, sizeof(cmdline));
    const char *base = path_basename(cmdline);

    p = append_str(path, end, "/proc/");
    p = append_uint(p, end, pid);
    append_str(p, end, "/comm");
    comm[0] = '\0';
    read_small_file(path, comm, sizeof(comm));
    strip_newline(comm);

    if (streq(base, "surfaceflinger") || streq(comm, "surfaceflinger") ||
        streq(base, "audioserver") || streq(comm, "audioserver") ||
        str_contains(base, "android.hardware.graphics.composer3") ||
        streq(base, "hwc3_v2") || streq(base, "hwc3") ||
        str_contains(comm, "composer3") || streq(comm, "hwc3_v2")) {
        *nice_out = -8;
        *selective_out = 0;
        return 1;
    }
    if (streq(base, "c2_hal") || streq(comm, "c2_hal") ||
        str_contains(base, "media.swcodec") || str_contains(comm, "media.swcodec")) {
        *nice_out = -4;
        *selective_out = 0;
        return 1;
    }
    if (streq(base, "org.ct1105.homepanel.tv")) {
        *nice_out = -6;
        *selective_out = 1;
        return 1;
    }
    return 0;
}

static void boost_critical_threads(void) {
    int pfd = sys_open("/proc", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (pfd < 0) return;

    int cpuset_fd = sys_open("/dev/cpuset/foreground/tasks", O_WRONLY | O_CLOEXEC);

    uint8_t pbuf[2048];
    uint8_t tbuf[2048];
    for (;;) {
        long nread = sc6(__NR_getdents64, pfd, (long)pbuf, sizeof(pbuf), 0, 0, 0);
        if (nread <= 0) break;
        for (long pos = 0; pos < nread; ) {
            struct linux_dirent64 *d = (struct linux_dirent64 *)(pbuf + pos);
            int pid_val = 0;
            if (parse_uint(d->d_name, &pid_val) == 0 && pid_val > 1) {
                int target_nice = 0;
                int selective = 0;
                if (classify_process((unsigned int)pid_val, &target_nice, &selective)) {
                    char tdir[64];
                    char *te = tdir + sizeof(tdir) - 1;
                    char *tp = append_str(tdir, te, "/proc/");
                    tp = append_uint(tp, te, (unsigned int)pid_val);
                    append_str(tp, te, "/task");

                    int tfd = sys_open(tdir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
                    if (tfd >= 0) {
                        for (;;) {
                            long tn = sc6(__NR_getdents64, tfd, (long)tbuf, sizeof(tbuf), 0, 0, 0);
                            if (tn <= 0) break;
                            for (long tpos = 0; tpos < tn; ) {
                                struct linux_dirent64 *td = (struct linux_dirent64 *)(tbuf + tpos);
                                int tid_val = 0;
                                if (parse_uint(td->d_name, &tid_val) == 0 && tid_val > 1) {
                                    int match = 1;
                                    if (selective && tid_val != pid_val) {
                                        char cpath[96];
                                        char tcomm[64];
                                        char *ce = cpath + sizeof(cpath) - 1;
                                        char *cp = append_str(cpath, ce, tdir);
                                        cp = append_str(cp, ce, "/");
                                        cp = append_uint(cp, ce, (unsigned int)tid_val);
                                        append_str(cp, ce, "/comm");
                                        tcomm[0] = '\0';
                                        read_small_file(cpath, tcomm, sizeof(tcomm));
                                        strip_newline(tcomm);
                                        if (!starts_with(tcomm, "RenderThread") &&
                                            !starts_with(tcomm, "hwuiTask")) {
                                            match = 0;
                                        }
                                    }
                                    if (match) {
                                        if (cpuset_fd >= 0) {
                                            char tid_str[24];
                                            char *se = tid_str + sizeof(tid_str) - 1;
                                            char *sp = append_uint(tid_str, se, (unsigned int)tid_val);
                                            sp = append_str(sp, se, "\n");
                                            sys_write(cpuset_fd, tid_str, (unsigned long)(sp - tid_str));
                                        }
                                        sc6(__NR_setpriority, PRIO_PROCESS, tid_val, target_nice, 0, 0, 0);
                                    }
                                }
                                tpos += td->d_reclen;
                            }
                        }
                        sys_close(tfd);
                    }
                }
            }
            pos += d->d_reclen;
        }
    }

    if (cpuset_fd >= 0) sys_close(cpuset_fd);
    sys_close(pfd);
}

int main_bootd(int argc, char **argv) {
    const char *prog = (argc >= 1 && argv && argv[0]) ? argv[0] : "";
    if (ends_with(prog, "ct1105_ir_tune")) {
        return tune_ir_repeat((argc >= 2) ? argv[1] : 0, (argc >= 3) ? argv[2] : 0, 1);
    }
    if (argc >= 2 && streq(argv[1], "--ir")) {
        return tune_ir_repeat((argc >= 3) ? argv[2] : 0, (argc >= 4) ? argv[3] : 0, 1);
    }
    if (argc >= 2 && streq(argv[1], "--steady")) {
        tune_ir_repeat(0, 0, 0);
        tune_cpufreq_schedutil();
        tune_panfrost_devfreq();
        tune_block_vm_and_net();
        spread_irq_affinity();
        boost_critical_threads();
        return 0;
    }
    return 1;
}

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
    "    bl main_bootd\n"
    "    mov x8, #94\n"
    "    svc #0\n"
    "1:  b 1b\n"
);
