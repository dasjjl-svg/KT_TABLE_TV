// SPDX-License-Identifier: GPL-2.0-only
/*
 * drm_prime_crtc_auto.c - Freestanding AArch64 KMS CRTC initializer for CT1105-SB
 * Auto-discovers the first KMS-capable /dev/dri/cardN (card0..card2) so simpledrm
 * scanout succeeds regardless of whether companion Panfrost GPU is enabled.
 */
#include <stdint.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>

#define SYS_ioctl       29
#define SYS_openat      56
#define SYS_close       57
#define SYS_write       64
#define SYS_exit_group  94
#define SYS_nanosleep   101

struct ts_k { int64_t s; int64_t ns; };

static long sc(long n, long a0, long a1, long a2) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a0;
    register long x1 __asm__("x1") = a1;
    register long x2 __asm__("x2") = a2;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x8) : "memory", "cc");
    return x0;
}

void *memset(void *s, int c, unsigned long n) {
    volatile uint8_t *p = (volatile uint8_t *)s;
    for (unsigned long i = 0; i < n; i++) p[i] = (uint8_t)c;
    return s;
}

void *memcpy(void *d, const void *s, unsigned long n) {
    uint8_t *dp = (uint8_t *)d;
    const uint8_t *sp = (const uint8_t *)s;
    for (unsigned long i = 0; i < n; i++) dp[i] = sp[i];
    return d;
}

static void pr(const char *s, long v) {
    char b[64]; int i = 0;
    while (s[i]) { b[i] = s[i]; i++; }
    if (v < 0) { b[i++] = '-'; v = -v; }
    char d[24]; int k = 0;
    if (v == 0) d[k++] = '0';
    while (v > 0) { d[k++] = '0' + (v % 10); v /= 10; }
    while (k > 0) b[i++] = d[--k];
    b[i++] = '\n';
    sc(SYS_write, 1, (long)b, i);
}

void _start(void) {
    static const char * const cards[3] = {
        "/dev/dri/card0",
        "/dev/dri/card1",
        "/dev/dri/card2",
    };
    long fd = -1;
    uint32_t crtc_ids[8];
    uint32_t conn_ids[8];
    struct drm_mode_card_res res;

    for (int idx = 0; idx < 3; idx++) {
        long cfd = sc(SYS_openat, -100, (long)cards[idx], 2);
        if (cfd < 0) continue;
        sc(SYS_ioctl, cfd, DRM_IOCTL_SET_MASTER, 0);
        memset(&res, 0, sizeof(res));
        res.crtc_id_ptr = (uint64_t)(uintptr_t)crtc_ids;
        res.count_crtcs = 8;
        res.connector_id_ptr = (uint64_t)(uintptr_t)conn_ids;
        res.count_connectors = 8;
        long r_res = sc(SYS_ioctl, cfd, DRM_IOCTL_MODE_GETRESOURCES, (long)&res);
        if (r_res == 0 && res.count_crtcs > 0 && res.count_crtcs <= 8 &&
            res.count_connectors > 0 && res.count_connectors <= 8) {
            fd = cfd;
            pr("kms_card=", idx);
            break;
        }
        sc(SYS_ioctl, cfd, DRM_IOCTL_DROP_MASTER, 0);
        sc(SYS_close, cfd, 0, 0);
    }
    if (fd < 0) sc(SYS_exit_group, 1, 0, 0);

    struct drm_mode_modeinfo modes[8];
    struct drm_mode_get_connector conn;
    memset(&conn, 0, sizeof(conn));
    conn.connector_id = conn_ids[0];
    conn.modes_ptr = (uint64_t)(uintptr_t)modes;
    conn.count_modes = 8;
    long r_conn = sc(SYS_ioctl, fd, DRM_IOCTL_MODE_GETCONNECTOR, (long)&conn);
    pr("getconn=", r_conn);
    pr("nmodes=", conn.count_modes);
    if (r_conn < 0 || conn.count_modes == 0 || conn.count_modes > 8) sc(SYS_exit_group, 3, 0, 0);

    struct drm_mode_create_dumb cd;
    memset(&cd, 0, sizeof(cd));
    cd.width = modes[0].hdisplay;
    cd.height = modes[0].vdisplay;
    cd.bpp = 32;
    long r_dumb = sc(SYS_ioctl, fd, DRM_IOCTL_MODE_CREATE_DUMB, (long)&cd);
    pr("dumb=", r_dumb);
    if (r_dumb != 0) sc(SYS_exit_group, 3, 0, 0);

    struct drm_mode_fb_cmd fb;
    memset(&fb, 0, sizeof(fb));
    fb.width = cd.width;
    fb.height = cd.height;
    fb.pitch = cd.pitch;
    fb.bpp = 32;
    fb.depth = 24;
    fb.handle = cd.handle;
    long r_fb = sc(SYS_ioctl, fd, DRM_IOCTL_MODE_ADDFB, (long)&fb);
    pr("addfb=", r_fb);
    pr("fb_id=", fb.fb_id);
    if (r_fb != 0) sc(SYS_exit_group, 3, 0, 0);

    struct drm_mode_crtc crtc;
    memset(&crtc, 0, sizeof(crtc));
    crtc.crtc_id = crtc_ids[0];
    crtc.fb_id = fb.fb_id;
    crtc.set_connectors_ptr = (uint64_t)(uintptr_t)&conn_ids[0];
    crtc.count_connectors = 1;
    crtc.mode = modes[0];
    crtc.mode_valid = 1;
    long r_set = sc(SYS_ioctl, fd, DRM_IOCTL_MODE_SETCRTC, (long)&crtc);
    pr("setcrtc=", r_set);

    long r_drop = sc(SYS_ioctl, fd, DRM_IOCTL_DROP_MASTER, 0);
    pr("drop=", r_drop);
    if (r_set != 0 || r_drop != 0) sc(SYS_exit_group, 4, 0, 0);

    register long x8 __asm__("x8") = SYS_openat;
    register long x0 __asm__("x0") = -100;
    register long x1 __asm__("x1") = (long)"/dev/.ct1105-crtc-ready";
    register long x2 __asm__("x2") = 1 | 0100 | 0200;
    register long x3 __asm__("x3") = 0600;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x8) : "memory", "cc");
    if (x0 < 0) sc(SYS_exit_group, 5, 0, 0);
    long ready_fd = x0;
    if (sc(SYS_write, ready_fd, (long)"ready\n", 6) != 6) sc(SYS_exit_group, 5, 0, 0);
    sc(SYS_close, ready_fd, 0, 0);

    struct ts_k ts = { 3600, 0 };
    for (;;) sc(SYS_nanosleep, (long)&ts, 0, 0);
}
