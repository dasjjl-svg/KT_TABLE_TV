/* Freestanding AArch64 file bind: never remount the backing filesystem.
 * Usage: bind_ro SOURCE TARGET [WRITABLE_GUARD_PATH] (default guard: /data).
 * The optional guard enables isolated Linux namespace tests without /data.
 */
#include <stdint.h>
#include <stddef.h>

#define SYS_umount2 39
#define SYS_mount 40
#define SYS_statfs 43
#define SYS_write 64
#define SYS_newfstatat 79
#define SYS_exit_group 94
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
_Static_assert(sizeof(struct statfs_k) == 120, "AArch64 statfs ABI");
_Static_assert(offsetof(struct statfs_k, flags) == 80, "AArch64 f_flags ABI");
_Static_assert(sizeof(struct stat_k) == 128, "AArch64 stat ABI");

#ifdef CT1105_BIND_RO_TEST
extern long ct1105_bind_test_syscall(long, long, long, long, long, long);
#define call ct1105_bind_test_syscall
#else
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
#endif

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
    if (call(SYS_newfstatat, -100, (long)path, (long)&st, 0, 0) < 0) return 0;
    return (st.mode & 0170000) == 0100000;
}

static long readonly(const char *path) {
    struct statfs_k st;
    long r = call(SYS_statfs, (long)path, (long)&st, 0, 0, 0);
    return r < 0 ? r : !!(st.flags & ST_RDONLY);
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
    long target_ro = readonly(target), guard_ro = readonly(guard);
    if (target_ro != 1 || guard_ro != 0) {
        error("postcondition target_ro", target_ro);
        error("postcondition guard_ro", guard_ro);
        call(SYS_umount2, (long)target, 0, 0, 0, 0);
        return 1;
    }
    say("[ct1105-bind-ro] OK target_ro=1 guard_rw=1 guard="); say(guard); say("\n");
    return 0;
}

#ifndef CT1105_BIND_RO_TEST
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
#endif
