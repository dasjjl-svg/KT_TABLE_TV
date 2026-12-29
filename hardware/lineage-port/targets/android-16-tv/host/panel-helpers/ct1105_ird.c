// SPDX-License-Identifier: GPL-2.0-only
// Private HomePanelTV IR Blaster control daemon (\0ct1105.ir.v1).
// Accepts fixed 5-byte binary commands from HomePanelTV UID (or root) only; no shell or user paths.
// Opens /dev/ttyAMA2 on demand with exclusive flock and restores termios immediately after each call.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#include "ct1105_ir_codec.h"
#include "ct1105_ir_proto.h"

#ifndef ENOKEY
#define ENOKEY ENOENT
#endif

#ifndef CT_IRD_TEST
#include <android/log.h>
#include <sys/sysmacros.h>
#include <sys/system_properties.h>
#define LOG(...) __android_log_print(ANDROID_LOG_WARN, "CtIr", __VA_ARGS__)
#else
#define LOG(...) ((void)0)
#endif

#define CT_IR_PORT "/dev/ttyAMA2"
#define CT_IR_SYS  "/sys/class/tty/ttyAMA2/"

struct ct_ird_ctx {
    struct ct_ir_daemon_state state;
    const char *preset_dir;
};

static const char *ct_ird_slot_filename(uint32_t slot) {
    switch (slot) {
    case CT_IR_APPLIANCE_AX85_FAN_UP:  return "ax85_fan_up.json";
    case CT_IR_APPLIANCE_AIR_POWER:    return "air_power.json";
    case CT_IR_APPLIANCE_AIR_FAN_DOWN: return "air_fan_down.json";
    case CT_IR_APPLIANCE_AIR_MODE:     return "air_mode.json";
    case CT_IR_APPLIANCE_AC_POWER:     return "ac_power.json";
    case CT_IR_APPLIANCE_AC_TEMP_UP:   return "ac_temp_up.json";
    case CT_IR_APPLIANCE_AC_TEMP_DOWN: return "ac_temp_down.json";
    case CT_IR_APPLIANCE_FAN_POWER:    return "fan_power.json";
    case CT_IR_APPLIANCE_FAN_SPEED:    return "fan_speed.json";
    default:                           return NULL;
    }
}

static uint32_t ct_ird_scan_presets(const char *dir) {
    uint32_t mask = (1U << CT_IR_APPLIANCE_AX85_FAN_UP); // Built-in AX85 fan-up always present
    if (!dir)
        return mask;
    for (uint32_t slot = 1; slot <= CT_IR_APPLIANCE_SLOT_MAX; slot++) {
        const char *fname = ct_ird_slot_filename(slot);
        if (!fname)
            continue;
        char path[256];
        snprintf(path, sizeof path, "%s/%s", dir, fname);
        struct stat st;
        if (lstat(path, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0 && st.st_size <= 65536)
            mask |= (1U << slot);
    }
    return mask;
}

static int ct_ird_load_slot_waveform(const struct ct_ird_ctx *ctx, uint32_t slot,
                                     uint8_t *uei_out, size_t uei_cap) {
    const char *fname = ct_ird_slot_filename(slot);
    if (!fname)
        return -EINVAL;
    if (ctx->preset_dir) {
        char path[256];
        snprintf(path, sizeof path, "%s/%s", ctx->preset_dir, fname);
        struct stat st;
        if (lstat(path, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0 && st.st_size <= 65536) {
            int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
            if (fd >= 0) {
                char *buf = malloc((size_t)st.st_size + 1U);
                if (buf) {
                    ssize_t n = read(fd, buf, (size_t)st.st_size);
                    close(fd);
                    if (n == st.st_size) {
                        buf[n] = '\0';
                        uint32_t carrier = ctx->state.carrier_hz;
                        uint32_t pulses[CT_IR_MAX_PULSES];
                        int np = ct_ir_parse_pattern_text(buf, &carrier, pulses, CT_IR_MAX_PULSES);
                        free(buf);
                        if (np >= 2)
                            return ct_ir_encode_uei_df(pulses, (size_t)np, carrier,
                                                       CT_IR_DEFAULT_GAP_US, false, uei_out, uei_cap);
                        return -EINVAL;
                    }
                    free(buf);
                } else {
                    close(fd);
                }
            }
        }
    }
    if (slot == CT_IR_APPLIANCE_AX85_FAN_UP) {
        if (ctx->state.carrier_hz == CT_IR_DEFAULT_CARRIER) {
            if (uei_cap < sizeof(ct_ir_ax85_fan_up_uei))
                return -ENOSPC;
            memcpy(uei_out, ct_ir_ax85_fan_up_uei, sizeof(ct_ir_ax85_fan_up_uei));
            return (int)sizeof(ct_ir_ax85_fan_up_uei);
        }
        uint8_t secs[2][7] = {
            {0x02, 0x7b, 0x0f, 0x00, 0x00, 0x00, 0xf0},
            {0x01, 0x2b, 0x0f, 0x00, 0x20, 0x1b, 0xf0},
        };
        uint32_t pulses[CT_IR_MAX_PULSES];
        int np = ct_ir_build_samsung_sections(secs, 2, pulses, CT_IR_MAX_PULSES);
        if (np < 2)
            return np;
        return ct_ir_encode_uei_df(pulses, (size_t)np, ctx->state.carrier_hz,
                                   CT_IR_DEFAULT_GAP_US, false, uei_out, uei_cap);
    }
    return -ENOENT;
}

// Hardware UART backend hooks (overridden by deterministic mock in CT_IRD_TEST).
static int ct_ird_hw_probe(uint32_t *out_installed_mask);
static int ct_ird_hw_send_key(uint32_t code24, uint8_t key_id, uint32_t repeats,
                              uint32_t hold_ms, uint32_t *out_ack_ms, uint32_t *out_total_ms);
static int ct_ird_hw_send_pattern(const uint8_t *uei_buf, size_t uei_len, uint32_t repeats,
                                  uint32_t hold_ms, uint32_t *out_ack_ms, uint32_t *out_total_ms);

static void ct_ird_init(struct ct_ird_ctx *ctx, const char *preset_dir) {
    memset(ctx, 0, sizeof(*ctx));
    ctx->preset_dir = preset_dir;
    ctx->state.active_tv_code = 1860;
    ctx->state.repeat_count = 3; // Stock Kaonmedia /bin/irblaster reliable 3x default
    ctx->state.carrier_hz = CT_IR_DEFAULT_CARRIER;
    ctx->state.hold_ms = 0;
    ctx->state.preset_mask = ct_ird_scan_presets(preset_dir);
}

static int ct_ird_refresh(struct ct_ird_ctx *ctx) {
    ctx->state.preset_mask = ct_ird_scan_presets(ctx->preset_dir);
    uint32_t mask = 0;
    int rc = ct_ird_hw_probe(&mask);
    if (rc == 0) {
        ctx->state.chip_ready = 1;
        ctx->state.installed_mask = mask;
        // Auto-select an installed TV codeset if current selection is not installed.
        if (ctx->state.active_tv_code == 2051 && !(mask & CT_IR_CODE_FLAG_T2051)) {
            if (mask & CT_IR_CODE_FLAG_T1860)
                ctx->state.active_tv_code = 1860;
            else if (mask & CT_IR_CODE_FLAG_T4150)
                ctx->state.active_tv_code = 4150;
        }
    } else {
        ctx->state.chip_ready = 0;
    }
    return rc;
}

static int ct_ird_command(struct ct_ird_ctx *ctx, uint8_t cmd, uint32_t value) {
    ctx->state.preset_mask = ct_ird_scan_presets(ctx->preset_dir);

    switch (cmd) {
    case '?':
        if (value != 0)
            return -EINVAL;
        return ct_ird_refresh(ctx);

    case 'T':
        if (value != 1860U && value != 4150U && value != 2051U)
            return -EINVAL;
        ctx->state.active_tv_code = value;
        return 0;

    case 'R':
        if (value < 1U || value > 5U)
            return -EINVAL;
        ctx->state.repeat_count = value;
        return 0;

    case 'C':
        if (value < CT_IR_MIN_CARRIER || value > CT_IR_MAX_CARRIER)
            return -EINVAL;
        ctx->state.carrier_hz = value;
        return 0;

    case 'H':
        if (value != 0U && (value < 80U || value > 1500U))
            return -EINVAL;
        ctx->state.hold_ms = value;
        return 0;

    case 'K': {
        uint8_t key = (uint8_t)(value & 0xffU);
        uint32_t code24 = (value >> 8) & 0xffffffU;
        if (key == 0)
            return -EINVAL;
        if (code24 == 0)
            code24 = ctx->state.active_tv_code;
        int rc = ct_ird_refresh(ctx);
        if (rc < 0)
            return rc;
        uint32_t ack_ms = 0, total_ms = 0;
        rc = ct_ird_hw_send_key(code24, key, ctx->state.repeat_count, ctx->state.hold_ms,
                                &ack_ms, &total_ms);
        if (rc == 0) {
            ctx->state.last_ack_ms = ack_ms;
            ctx->state.last_total_ms = total_ms;
        }
        return rc;
    }

    case 'A': {
        if (value < 1U || value > CT_IR_APPLIANCE_SLOT_MAX)
            return -EINVAL;
        uint8_t uei_buf[CT_IR_MAX_UEI_BUF];
        int uei_len = ct_ird_load_slot_waveform(ctx, value, uei_buf, sizeof uei_buf);
        if (uei_len < 0)
            return uei_len;
        int rc = ct_ird_refresh(ctx);
        if (rc < 0)
            return rc;
        uint32_t ack_ms = 0, total_ms = 0;
        rc = ct_ird_hw_send_pattern(uei_buf, (size_t)uei_len, ctx->state.repeat_count,
                                    ctx->state.hold_ms, &ack_ms, &total_ms);
        if (rc == 0) {
            ctx->state.last_ack_ms = ack_ms;
            ctx->state.last_total_ms = total_ms;
        }
        return rc;
    }

    case 'I': {
        if (value != 2051U && value != 1860U)
            return -EINVAL;
        int rc = ct_ird_refresh(ctx);
        if (rc < 0)
            return rc;
        uint32_t need_flag = (value == 2051U) ? CT_IR_CODE_FLAG_T2051 : CT_IR_CODE_FLAG_T1860;
        if (!(ctx->state.installed_mask & need_flag))
            return -ENOKEY;
        ctx->state.active_tv_code = value;
        return 0;
    }

    default:
        return -EINVAL;
    }
}

#ifndef CT_IRD_TEST

static int64_t now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) < 0)
        return 0;
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int read_ulong_sysfs(const char *path, unsigned long *out) {
    char buf[40];
    FILE *f = fopen(path, "r");
    if (!f)
        return -errno;
    if (!fgets(buf, sizeof buf, f)) {
        fclose(f);
        return -EIO;
    }
    fclose(f);
    *out = strtoul(buf, NULL, 0);
    return 0;
}

struct uart_session {
    int fd;
    struct termios saved;
    bool restore;
};

static void uart_close(struct uart_session *s) {
    if (s->fd < 0)
        return;
    if (s->restore)
        tcsetattr(s->fd, TCSANOW, &s->saved);
    close(s->fd);
    s->fd = -1;
    s->restore = false;
}

static int uart_open(struct uart_session *s) {
    s->fd = -1;
    s->restore = false;

    char device[PROP_VALUE_MAX];
    __system_property_get("ro.product.device", device);
    unsigned long iomem = 0, clk = 0;
    if (strcmp(device, "ct1105_sb_android16") != 0 ||
        read_ulong_sysfs(CT_IR_SYS "iomem_base", &iomem) != 0 || iomem != 0xf8b02000UL)
        return -ENODEV;

    int fd = open(CT_IR_PORT, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -errno;
    s->fd = fd;

    struct stat st;
    if (fstat(fd, &st) < 0 || !S_ISCHR(st.st_mode) ||
        major(st.st_rdev) != 204 || minor(st.st_rdev) != 66) {
        uart_close(s);
        return -ENODEV;
    }
    if (flock(fd, LOCK_EX | LOCK_NB) < 0) {
        int err = -errno;
        uart_close(s);
        return err;
    }
    int busy = 0;
    if (ioctl(fd, TIOCGEXCL, &busy) < 0 || busy ||
        ioctl(fd, TIOCGETD, &busy) < 0 || busy) {
        uart_close(s);
        return -EBUSY;
    }
    // amba-pl011 populates uport->uartclk inside pl011_startup() on open().
    if (read_ulong_sysfs(CT_IR_SYS "uartclk", &clk) != 0 || clk != 75000000UL) {
        uart_close(s);
        return -ENODEV;
    }
    if (tcgetattr(fd, &s->saved) < 0) {
        int err = -errno;
        uart_close(s);
        return err;
    }
    struct termios t = s->saved;
    cfmakeraw(&t);
    t.c_cflag = CREAD | CLOCAL | CS8;
    t.c_cc[VMIN] = 1;
    t.c_cc[VTIME] = 0;
    if (cfsetspeed(&t, B19200) < 0 || tcsetattr(fd, TCSANOW, &t) < 0) {
        int err = -errno;
        uart_close(s);
        return err;
    }
    s->restore = true;

    struct pollfd p = {fd, POLLIN, 0};
    if (poll(&p, 1, 25) != 0) {
        uart_close(s);
        return -EBUSY;
    }
    return 0;
}

static int uart_take(int fd, uint8_t *out, size_t len, int64_t deadline) {
    while (len > 0) {
        int timeout = (int)(deadline - now_ms());
        if (timeout <= 0)
            return -ETIMEDOUT;
        struct pollfd d = {fd, POLLIN, 0};
        int r = poll(&d, 1, timeout);
        if (r < 0) {
            if (errno == EINTR)
                continue;
            return -errno;
        }
        if (r == 0)
            return -ETIMEDOUT;
        ssize_t n = read(fd, out, len);
        if (n < 0) {
            if (errno == EAGAIN || errno == EINTR)
                continue;
            return -errno;
        }
        if (n == 0)
            return -EIO;
        out += n;
        len -= (size_t)n;
    }
    return 0;
}

static int uart_frame(int fd, uint8_t *data, size_t cap, int64_t deadline, size_t *out_len) {
    uint8_t head[2];
    int rc = uart_take(fd, head, 2, deadline);
    if (rc < 0)
        return rc;
    size_t n = (size_t)head[0] * 256U + head[1];
    if (n == 0 || n > cap)
        return -EPROTO;
    rc = uart_take(fd, data, n, deadline);
    if (rc < 0)
        return rc;
    if (data[0] != 0)
        return -(0x100 + (int)data[0]);
    *out_len = n;
    return 0;
}

static int uart_write_pkt(int fd, const uint8_t *pkt, size_t len) {
    struct pollfd idle = {fd, POLLIN, 0};
    if (poll(&idle, 1, 0) != 0)
        return -EBUSY;
    if (write(fd, "\0", 1) != 1)
        return -EIO;
    usleep(20000);
    if (write(fd, pkt, len) != (ssize_t)len)
        return -EIO;
    return 0;
}

static int uart_query_Unlocked(int fd, uint8_t cmd, uint32_t code24,
                               uint8_t *reply, size_t cap, size_t *out_payload_len) {
    uint8_t pkt[10] = {'M', 'i', 'n', 'i', 0, 1, cmd, 0, 0, 0};
    size_t plen = 1;
    if (cmd == CT_UEI_CMD_KEYMAP) {
        plen = 4;
        pkt[5] = 4;
        pkt[7] = (uint8_t)(code24 >> 16);
        pkt[8] = (uint8_t)(code24 >> 8);
        pkt[9] = (uint8_t)code24;
    }
    int rc = uart_write_pkt(fd, pkt, 6U + plen);
    if (rc < 0)
        return rc;
    int64_t deadline = now_ms() + 1400;
    size_t n = 0;
    rc = uart_frame(fd, reply, cap, deadline, &n);
    if (rc < 0)
        return rc;
    if (n == 1) {
        rc = uart_frame(fd, reply, cap, deadline, &n);
        if (rc < 0)
            return rc;
    }
    if (n <= 1)
        return -EPROTO;
    *out_payload_len = n - 1U;
    return 0;
}

static int uart_verify_chip_Unlocked(int fd, uint32_t *out_mask) {
    uint8_t r[768];
    size_t n = 0;
    int rc = uart_query_Unlocked(fd, CT_UEI_CMD_VERSION, 0, r, sizeof r, &n);
    if (rc < 0)
        return rc;
    if (n != CT_IR_EXPECTED_FW_LEN || memcmp(r + 1, CT_IR_EXPECTED_FW, CT_IR_EXPECTED_FW_LEN) != 0)
        return -ENXIO;
    if (!out_mask)
        return 0;
    rc = uart_query_Unlocked(fd, CT_UEI_CMD_LIST, 0, r, sizeof r, &n);
    if (rc < 0)
        return rc;
    unsigned count = r[1];
    if (n != 1U + count * 3U)
        return -EPROTO;
    uint32_t mask = ((uint32_t)count & 0xffU) << 16;
    for (unsigned i = 0; i < count; i++) {
        const uint8_t *p = &r[2U + 3U * i];
        uint32_t v = ((uint32_t)p[0] << 16) | ((uint32_t)p[1] << 8) | p[2];
        if (v == 1860U)      mask |= CT_IR_CODE_FLAG_T1860;
        else if (v == 4150U) mask |= CT_IR_CODE_FLAG_T4150;
        else if (v == 2051U) mask |= CT_IR_CODE_FLAG_T2051;
        else if (v == 0x0b0000U) mask |= CT_IR_CODE_FLAG_E0000;
    }
    *out_mask = mask;
    return 0;
}

static int uart_wait_two_stage(int fd, uint32_t *out_ack_ms, uint32_t *out_total_ms) {
    uint8_t r[32];
    size_t n = 0;
    int64_t t0 = now_ms();
    int rc = uart_frame(fd, r, sizeof r, t0 + 1500, &n);
    if (rc < 0)
        return rc;
    if (n != 1)
        return -EPROTO;
    uint32_t ack = (uint32_t)(now_ms() - t0);
    rc = uart_frame(fd, r, sizeof r, now_ms() + 2000, &n);
    if (rc < 0)
        return rc;
    if (n != 1)
        return -EPROTO;
    if (out_ack_ms)   *out_ack_ms = ack;
    if (out_total_ms) *out_total_ms = (uint32_t)(now_ms() - t0);
    return 0;
}

static int uart_stop_continuous(int fd) {
    uint8_t r[16];
    size_t n = 0;
    if (write(fd, "\0", 1) != 1)
        return -EIO;
    int rc = uart_frame(fd, r, sizeof r, now_ms() + 1000, &n);
    if (rc < 0)
        return rc;
    return n == 1 ? 0 : -EPROTO;
}

static int ct_ird_hw_probe(uint32_t *out_installed_mask) {
    struct uart_session s;
    int rc = uart_open(&s);
    if (rc < 0)
        return rc;
    rc = uart_verify_chip_Unlocked(s.fd, out_installed_mask);
    uart_close(&s);
    return rc;
}

static int ct_ird_hw_send_key(uint32_t code24, uint8_t key_id, uint32_t repeats,
                              uint32_t hold_ms, uint32_t *out_ack_ms, uint32_t *out_total_ms) {
    struct uart_session s;
    int rc = uart_open(&s);
    if (rc < 0)
        return rc;

    uint32_t mask = 0;
    rc = uart_verify_chip_Unlocked(s.fd, &mask);
    if (rc < 0) {
        uart_close(&s);
        return rc;
    }

    // Verify key is in the installed codeset's keymap before transmitting.
    uint8_t kmap[257];
    size_t klen = 0;
    rc = uart_query_Unlocked(s.fd, CT_UEI_CMD_KEYMAP, code24, kmap, sizeof kmap, &klen);
    if (rc < 0) {
        uart_close(&s);
        return rc;
    }
    if (!memchr(kmap + 1, key_id, klen)) {
        uart_close(&s);
        return -ENOKEY;
    }

    uint8_t pkt[14] = {
        'M', 'i', 'n', 'i', 0, 8, CT_UEI_CMD_KEY,
        (uint8_t)(code24 >> 16), (uint8_t)(code24 >> 8), (uint8_t)code24,
        key_id, (hold_ms > 0) ? 0x00 : 0x80, 0x00, 0x00
    };

    for (uint32_t i = 0; i < repeats; i++) {
        if (i > 0)
            usleep(250000);
        int64_t t0 = now_ms();
        rc = uart_write_pkt(s.fd, pkt, sizeof pkt);
        if (rc < 0)
            break;
        if (hold_ms > 0) {
            uint8_t r[16];
            size_t n = 0;
            rc = uart_frame(s.fd, r, sizeof r, t0 + 1500, &n);
            if (rc < 0 || n != 1) {
                rc = rc < 0 ? rc : -EPROTO;
                break;
            }
            uint32_t ack = (uint32_t)(now_ms() - t0);
            usleep((useconds_t)hold_ms * 1000U);
            rc = uart_stop_continuous(s.fd);
            if (rc < 0)
                break;
            if (out_ack_ms)   *out_ack_ms = ack;
            if (out_total_ms) *out_total_ms = (uint32_t)(now_ms() - t0);
        } else {
            rc = uart_wait_two_stage(s.fd, out_ack_ms, out_total_ms);
            if (rc < 0)
                break;
        }
    }
    uart_close(&s);
    return rc;
}

static int ct_ird_hw_send_pattern(const uint8_t *uei_buf, size_t uei_len, uint32_t repeats,
                                  uint32_t hold_ms, uint32_t *out_ack_ms, uint32_t *out_total_ms) {
    if (uei_len + 4U > 512U)
        return -E2BIG;
    struct uart_session s;
    int rc = uart_open(&s);
    if (rc < 0)
        return rc;

    rc = uart_verify_chip_Unlocked(s.fd, NULL);
    if (rc < 0) {
        uart_close(&s);
        return rc;
    }

    uint8_t pkt[16 + CT_IR_MAX_UEI_BUF];
    size_t plen = uei_len + 4U;
    pkt[0] = 'M';
    pkt[1] = 'i';
    pkt[2] = 'n';
    pkt[3] = 'i';
    pkt[4] = (uint8_t)(plen >> 8);
    pkt[5] = (uint8_t)(plen & 0xffU);
    pkt[6] = CT_UEI_CMD_PATTERN;
    pkt[7] = 0x00;
    pkt[8] = 0x01;
    pkt[9] = (hold_ms > 0) ? 0x10 : 0x90;
    memcpy(pkt + 10, uei_buf, uei_len);

    for (uint32_t i = 0; i < repeats; i++) {
        if (i > 0)
            usleep(250000);
        int64_t t0 = now_ms();
        rc = uart_write_pkt(s.fd, pkt, 10U + uei_len);
        if (rc < 0)
            break;
        if (hold_ms > 0) {
            uint8_t r[16];
            size_t n = 0;
            rc = uart_frame(s.fd, r, sizeof r, t0 + 1500, &n);
            if (rc < 0 || n != 1) {
                rc = rc < 0 ? rc : -EPROTO;
                break;
            }
            uint32_t ack = (uint32_t)(now_ms() - t0);
            usleep((useconds_t)hold_ms * 1000U);
            rc = uart_stop_continuous(s.fd);
            if (rc < 0)
                break;
            if (out_ack_ms)   *out_ack_ms = ack;
            if (out_total_ms) *out_total_ms = (uint32_t)(now_ms() - t0);
        } else {
            rc = uart_wait_two_stage(s.fd, out_ack_ms, out_total_ms);
            if (rc < 0)
                break;
        }
    }
    uart_close(&s);
    return rc;
}

static volatile sig_atomic_t stopping;
static void on_stop(int sig) {
    (void)sig;
    stopping = 1;
}

static void serve_client(struct ct_ird_ctx *ctx, int client, uid_t home_uid) {
    struct ucred peer;
    socklen_t len = sizeof(peer);
    struct timeval limit = {.tv_sec = 6, .tv_usec = 0};
    uint8_t req[5];

    if (getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &len) != 0 ||
        (peer.uid != home_uid && peer.uid != 0) ||
        setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit)) != 0 ||
        setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof(limit)) != 0 ||
        recv(client, req, sizeof(req), MSG_WAITALL) != (ssize_t)sizeof(req))
        return;

    uint32_t arg = 0;
    memcpy(&arg, req + 1, sizeof(arg));
    int status = ct_ird_command(ctx, req[0], ntohl(arg));
    ctx->state.status = status;
    if (status < 0)
        LOG("IR command %c failed (%d)", req[0], status);

    const struct ct_ir_daemon_state *s = &ctx->state;
    uint32_t resp[10] = {
        (uint32_t)s->status,
        s->chip_ready,
        s->installed_mask,
        s->active_tv_code,
        s->repeat_count,
        s->carrier_hz,
        s->hold_ms,
        s->preset_mask,
        s->last_ack_ms,
        s->last_total_ms,
    };
    for (size_t i = 0; i < 10U; i++)
        resp[i] = htonl(resp[i]);
    send(client, resp, sizeof(resp), MSG_NOSIGNAL);
}

int main(int argc, char **argv) {
    if (argc != 2 || getuid() != 0 || strlen(argv[1]) != 5 || argv[1][0] != '1' ||
        strspn(argv[1], "0123456789") != 5)
        return 2;
    uid_t home_uid = (uid_t)atoi(argv[1]);

    struct ct_ird_ctx ctx;
    ct_ird_init(&ctx, CT_IR_PRESET_DIR);
    (void)ct_ird_refresh(&ctx);

    const char name[] = "\0" CT_IR_SOCKET_NAME;
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    memcpy(addr.sun_path, name, sizeof(name) - 1U);
    int server = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (server < 0 ||
        bind(server, (struct sockaddr *)&addr,
             offsetof(struct sockaddr_un, sun_path) + sizeof(name) - 1U) != 0 ||
        listen(server, 4) != 0) {
        if (server >= 0)
            close(server);
        return 1;
    }

    struct sigaction sa = {.sa_handler = on_stop};
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGHUP, SIG_IGN);

    struct pollfd pfd = {.fd = server, .events = POLLIN};
    while (!stopping) {
        int n = poll(&pfd, 1, -1);
        if (n < 0 && errno != EINTR)
            break;
        if (n <= 0)
            continue;
        int client = accept4(server, NULL, NULL, SOCK_CLOEXEC);
        if (client < 0)
            break;
        serve_client(&ctx, client, home_uid);
        close(client);
    }
    close(server);
    return 0;
}
#endif
