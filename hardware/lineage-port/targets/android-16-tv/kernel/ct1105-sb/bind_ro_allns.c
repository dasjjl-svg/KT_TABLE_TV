/* Freestanding AArch64 file bind with cross-mount-namespace MS_RDONLY enforcement.
 *
 * Why this exists (discovered on real CT1105-SB hardware 2026-11-30):
 *   When Android init runs ct1105-display in `on post-fs-data` (after enter_default_mount_ns),
 *   `mount(source, target, NULL, MS_BIND, NULL)` propagates the new file bind mount across the
 *   MS_SHARED `/system` peer group into Android's `bootstrap` mount namespace (where `console`
 *   and early services live). However, Linux VFS `do_reconfigure_mnt()` (`MS_BIND | MS_REMOUNT |
 *   MS_RDONLY`) only sets `MNT_READONLY` on the caller's mount in the `default` namespace,
 *   leaving the propagated peer mount in `bootstrap` namespace `rw`.
 *
 *   After locking `target` read-only in the caller's namespace, this helper enumerates `/proc`
 *   for any distinct mount namespace (`ns/mnt`) where `target` exists and is not yet `ST_RDONLY`,
 *   enters that namespace via `setns(fd, CLONE_NEWNS)`, applies `MS_BIND | MS_REMOUNT | MS_RDONLY`,
 *   verifies `target_ro == 1 && guard_rw == 1`, and restores the caller's original mount namespace.
 */
#include <stdint.h>
#include <stddef.h>

#define SYS_umount2 39
#define SYS_mount 40
#define SYS_statfs 43
#define SYS_openat 56
#define SYS_close 57
#define SYS_getdents64 61
#define SYS_write 64
#define SYS_newfstatat 79
#define SYS_exit_group 94
#define SYS_setns 268

#define AT_FDCWD (-100)
#define O_RDONLY 0
#define O_DIRECTORY 040000
#define CLONE_NEWNS 0x00020000
#define MS_RDONLY 1UL
#define MS_REMOUNT 32UL
#define MS_BIND 4096UL
#define ST_RDONLY 1UL

struct statfs_k {
    int64_t type, bsize, blocks, bfree, bavail, files, ffree;
    int32_t fsid[2];
    int64_t namelen, frsize, flags, spare[4];
};
struct stat_k { uint64_t dev, ino; uint32_t mode; uint8_t rest[108]; };
struct linux_dirent64 {
    uint64_t d_ino;
    int64_t d_off;
    unsigned short d_reclen;
    unsigned char d_type;
    char d_name[];
};

_Static_assert(sizeof(struct statfs_k) == 120, "AArch64 statfs ABI");
_Static_assert(offsetof(struct statfs_k, flags) == 80, "AArch64 f_flags ABI");
_Static_assert(sizeof(struct stat_k) == 128, "AArch64 stat ABI");

static long call(long n, long a, long b, long c, long d, long e) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x3 __asm__("x3") = d;
    register long x4 __asm__("x4") = e;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x8) : "memory", "cc");
    return x0;
}

void *memset(void *p, int value, unsigned long size) {
    volatile unsigned char *q = p;
    for (unsigned long i = 0; i < size; i++) q[i] = (unsigned char)value;
    return p;
}

static void say(const char *s) {
    unsigned long n = 0;
    while (s[n]) n++;
    while (n) {
        long done = call(SYS_write, 2, (long)s, n, 0, 0);
        if (done == -4) continue;
        if (done <= 0) return;
        s += done; n -= (unsigned long)done;
    }
}

static void number(long n) {
    char b[24]; int i = 23;
    b[i] = 0;
    unsigned long v = n < 0 ? (unsigned long)-n : (unsigned long)n;
    do { b[--i] = (char)('0' + v % 10); v /= 10; } while (v);
    if (n < 0) b[--i] = '-';
    say(b + i);
}

static int error(const char *what, long result) {
    say("[ct1105-bind-ro] ERROR "); say(what); say(" result="); number(result); say("\n");
    return 1;
}

static int regular(const char *path) {
    struct stat_k st;
    if (call(SYS_newfstatat, AT_FDCWD, (long)path, (long)&st, 0, 0) < 0) return 0;
    return (st.mode & 0170000) == 0100000;
}

static long readonly(const char *path) {
    struct statfs_k st;
    long r = call(SYS_statfs, (long)path, (long)&st, 0, 0, 0);
    return r < 0 ? r : !!(st.flags & ST_RDONLY);
}

static int is_digits(const char *s) {
    if (!*s) return 0;
    for (; *s; s++) if (*s < '0' || *s > '9') return 0;
    return 1;
}

static void build_ns_relpath(char *out, const char *pid) {
    const char *q = "/ns/mnt";
    int i = 0;
    while (*pid && i < 32) out[i++] = *pid++;
    while (*q) out[i++] = *q++;
    out[i] = 0;
}

static int remount_peer_namespaces(const char *target, const char *guard, long *ns_count_out) {
    long orig_ns = call(SYS_openat, AT_FDCWD, (long)"/proc/self/ns/mnt", O_RDONLY, 0, 0);
    if (orig_ns < 0) return 0; /* /proc unavailable in minimal unit-test environment */

    struct stat_k orig_st;
    if (call(SYS_newfstatat, orig_ns, (long)"", (long)&orig_st, 0x1000 /* AT_EMPTY_PATH */, 0) < 0) {
        call(SYS_close, orig_ns, 0, 0, 0, 0);
        return -1;
    }

    long proc_fd = call(SYS_openat, AT_FDCWD, (long)"/proc", O_RDONLY | O_DIRECTORY, 0, 0);
    if (proc_fd < 0) {
        call(SYS_close, orig_ns, 0, 0, 0, 0);
        return 0;
    }

    uint64_t seen_ino[64];
    int seen_n = 0;
    seen_ino[seen_n++] = orig_st.ino;

    char buf[2048];
    int status = 0;
    for (;;) {
        long nread = call(SYS_getdents64, proc_fd, (long)buf, sizeof(buf), 0, 0);
        if (nread <= 0) break;
        long pos = 0;
        while (pos < nread) {
            struct linux_dirent64 *d = (struct linux_dirent64 *)(buf + pos);
            pos += d->d_reclen;
            if (!is_digits(d->d_name)) continue;
            char ns_rel[48];
            build_ns_relpath(ns_rel, d->d_name);
            long ns_fd = call(SYS_openat, proc_fd, (long)ns_rel, O_RDONLY, 0, 0);
            if (ns_fd < 0) continue;
            struct stat_k st;
            if (call(SYS_newfstatat, ns_fd, (long)"", (long)&st, 0x1000, 0) == 0) {
                int dup = 0;
                for (int k = 0; k < seen_n; k++) if (seen_ino[k] == st.ino) { dup = 1; break; }
                if (!dup && seen_n < 64) {
                    seen_ino[seen_n++] = st.ino;
                    if (call(SYS_setns, ns_fd, CLONE_NEWNS, 0, 0, 0) == 0) {
                        if (regular(target) && readonly(target) == 0) {
                            long mr = call(SYS_mount, 0, (long)target, 0, MS_BIND | MS_REMOUNT | MS_RDONLY, 0);
                            if (mr != 0 || readonly(target) != 1 || readonly(guard) != 0) {
                                status = -1;
                            } else {
                                (*ns_count_out)++;
                            }
                        }
                    }
                }
            }
            call(SYS_close, ns_fd, 0, 0, 0, 0);
            if (status != 0) break;
        }
        if (status != 0) break;
    }

    if (call(SYS_setns, orig_ns, CLONE_NEWNS, 0, 0, 0) != 0) status = -1;
    call(SYS_close, proc_fd, 0, 0, 0, 0);
    call(SYS_close, orig_ns, 0, 0, 0, 0);
    return status;
}

int bind_ro_main(long argc, char **argv) {
    if (argc != 3 && argc != 4) return error("usage: bind_ro SOURCE TARGET [RW_GUARD]", -22);
    const char *source = argv[1], *target = argv[2], *guard = argc == 4 ? argv[3] : "/data";
    if (source[0] != '/' || target[0] != '/' || guard[0] != '/' ||
        !regular(source) || !regular(target)) return error("absolute regular file paths required", -22);
    long r = readonly(guard);
    if (r != 0) return error("guard must already be writable", r);

    say("[ct1105-bind-ro] source="); say(source); say(" target="); say(target); say("\n");
    r = call(SYS_mount, (long)source, (long)target, 0, MS_BIND, 0);
    if (r != 0) return error("MS_BIND flags=4096", r);
    r = call(SYS_mount, 0, (long)target, 0, MS_BIND | MS_REMOUNT | MS_RDONLY, 0);
    if (r != 0) {
        error("MS_BIND|MS_REMOUNT|MS_RDONLY flags=4129", r);
        call(SYS_umount2, (long)target, 0, 0, 0, 0);
        return 1;
    }
    long peer_ns = 0;
    if (remount_peer_namespaces(target, guard, &peer_ns) != 0) {
        error("peer namespace remount", -1);
        call(SYS_umount2, (long)target, 0, 0, 0, 0);
        return 1;
    }
    long target_ro = readonly(target), guard_ro = readonly(guard);
    if (target_ro != 1 || guard_ro != 0) {
        error("postcondition target_ro", target_ro);
        error("postcondition guard_ro", guard_ro);
        call(SYS_umount2, (long)target, 0, 0, 0, 0);
        return 1;
    }
    say("[ct1105-bind-ro] OK target_ro=1 guard_rw=1 peer_ns="); number(peer_ns);
    say(" guard="); say(guard); say("\n");
    return 0;
}

__asm__(
    ".section .text._start,\"ax\",%progbits\n"
    ".globl _start\n"
    ".type _start,%function\n"
    "_start:\n"
    "    ldr x0, [sp]\n"
    "    add x1, sp, #8\n"
    "    bl bind_ro_main\n"
    "    mov x8, #94\n"
    "    svc #0\n"
    "1:  b 1b\n"
);
