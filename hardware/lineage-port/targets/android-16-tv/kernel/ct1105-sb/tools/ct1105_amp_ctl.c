// SPDX-License-Identifier: GPL-2.0-only
/*
 * ct1105_amp_ctl.c - Manual soundbar route, diagnostics and speaker control
 * for Kaonmedia CT1105-SB soundbar amplifier (0x3e) and digital receiver (0x10) on /dev/i2c-3.
 *
 * Safety invariants:
 *   - Wraps verified experimental-aiao-amp/amp_core.c state machine directly.
 *   - Only speaker-on can unmute; it holds the analog line until shutdown.
 *   - NEVER invoked automatically at boot; manual opt-in CLI only.
 *   - Uses single-attempt raw I2C_RDWR messages (no SMBus quick probes or undocumented register scans).
 */

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <limits.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#include "../../experimental-aiao-amp/amp_core.h"

#define CT1105_DEFAULT_I2C_BUS 3
#define CT1105_AMP_ADDR7       0x3eU
#define CT1105_RX_ADDR7        0x10U

#ifdef __linux__
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#include <linux/gpio.h>
#include <sys/sysmacros.h>
#endif

struct ctl_ctx {
    int fd;
    int route_fd;
    int mock_fail_at;
    uint8_t amp_regs[256];
    int bus;
    int use_mock;
    FILE *mock_fp;
    uint32_t mock_rx_status;
    int mock_fail_after;
    int op_count;
    uint64_t expected_lease;
};

static uint16_t target_addr7(enum aiao_amp_target t)
{
    if (t == AIAO_AMP_AMPLIFIER)
        return CT1105_AMP_ADDR7;
    if (t == AIAO_AMP_RECEIVER)
        return CT1105_RX_ADDR7;
    return 0;
}

static int cb_validate_lease(void *p, aiao_u64 lease)
{
    struct ctl_ctx *ctx = (struct ctl_ctx *)p;
    return (ctx && lease != 0 && lease == ctx->expected_lease) ? 0 : -EPERM;
}

static int cb_force_isolation(void *p)
{
    struct ctl_ctx *ctx = (struct ctl_ctx *)p;
    return ctx ? 0 : -ENODEV;
}

static int cb_validate_quiescent(void *p, enum aiao_amp_operation op, enum aiao_amp_profile prof)
{
    (void)op;
    (void)prof;
    return p ? 0 : -ENODEV;
}

static int cb_set_route(void *p, enum aiao_amp_profile prof)
{
    struct ctl_ctx *ctx = (struct ctl_ctx *)p;
    if (!ctx)
        return -ENODEV;
    if (ctx->use_mock && ctx->mock_fp)
        fprintf(ctx->mock_fp, "ROUTE %u\n", prof == AIAO_AMP_DIGITAL ? 1U : 0U);
    return 0;
}

static int cb_delay_ms(void *p, aiao_u32 ms)
{
    struct ctl_ctx *ctx = (struct ctl_ctx *)p;
    struct timespec ts;
    if (!ctx)
        return -ENODEV;
    if (ctx->use_mock) {
        if (ctx->mock_fp)
            fprintf(ctx->mock_fp, "DELAY %u\n", (unsigned)ms);
        return 0;
    }
    ts.tv_sec = ms / 1000U;
    ts.tv_nsec = (long)(ms % 1000U) * 1000000L;
    while (nanosleep(&ts, &ts) < 0) {
        if (errno != EINTR)
            return -errno;
    }
    return 0;
}

static int raw_i2c_read_reg8(struct ctl_ctx *ctx, uint16_t addr7, uint8_t reg, uint8_t *out)
{
    if (!ctx || !out)
        return -EINVAL;
    if (ctx->mock_fail_after >= 0 && ctx->op_count >= ctx->mock_fail_after)
        return -EIO;
    if (ctx->op_count++ == ctx->mock_fail_at)
        return -EIO;

    if (ctx->use_mock) {
        *out = addr7 == CT1105_AMP_ADDR7 ? ctx->amp_regs[reg] : (uint8_t)ctx->mock_rx_status;
        if (ctx->mock_fp)
            fprintf(ctx->mock_fp, "READ 0x%02x 0x%02x -> 0x%02x\n", addr7, reg, *out);
        return 0;
    }

#ifdef __linux__
    uint8_t wbuf[1] = { reg };
    uint8_t rbuf[1] = { 0 };
    struct i2c_msg msgs[2];
    struct i2c_rdwr_ioctl_data rdwr;
    int rc;

    memset(msgs, 0, sizeof(msgs));
    msgs[0].addr = addr7;
    msgs[0].flags = 0;
    msgs[0].len = 1;
    msgs[0].buf = wbuf;

    msgs[1].addr = addr7;
    msgs[1].flags = I2C_M_RD;
    msgs[1].len = 1;
    msgs[1].buf = rbuf;

    rdwr.msgs = msgs;
    rdwr.nmsgs = 2;
    rc = ioctl(ctx->fd, I2C_RDWR, &rdwr);
    if (rc < 0)
        return -errno;
    if (rc != 2)
        return -EIO;
    *out = rbuf[0];
    return 0;
#else
    (void)addr7;
    (void)reg;
    return -ENOTSUP;
#endif
}

static int raw_i2c_write_reg8(struct ctl_ctx *ctx, uint16_t addr7, uint8_t reg, uint8_t val)
{
    if (!ctx)
        return -EINVAL;
    if (ctx->mock_fail_after >= 0 && ctx->op_count >= ctx->mock_fail_after)
        return -EIO;
    if (ctx->op_count++ == ctx->mock_fail_at)
        return -EIO;

    if (ctx->use_mock) {
        if (addr7 == CT1105_AMP_ADDR7)
            ctx->amp_regs[reg] = val;
        if (ctx->mock_fp)
            fprintf(ctx->mock_fp, "WRITE 0x%02x 0x%02x 0x%02x\n", addr7, reg, val);
        return 0;
    }

#ifdef __linux__
    uint8_t buf[2] = { reg, val };
    struct i2c_msg msg;
    struct i2c_rdwr_ioctl_data rdwr;
    int rc;

    memset(&msg, 0, sizeof(msg));
    msg.addr = addr7;
    msg.flags = 0;
    msg.len = 2;
    msg.buf = buf;

    rdwr.msgs = &msg;
    rdwr.nmsgs = 1;
    rc = ioctl(ctx->fd, I2C_RDWR, &rdwr);
    if (rc < 0)
        return -errno;
    return (rc == 1) ? 0 : -EIO;
#else
    (void)addr7;
    (void)reg;
    (void)val;
    return -ENOTSUP;
#endif
}

static int cb_read(void *p, enum aiao_amp_target target, aiao_u32 reg, aiao_u32 *val)
{
    struct ctl_ctx *ctx = (struct ctl_ctx *)p;
    uint16_t addr = target_addr7(target);
    uint8_t b = 0;
    int rc;

    if (!addr || reg > 0xffU || !val)
        return -EINVAL;
    rc = raw_i2c_read_reg8(ctx, addr, (uint8_t)reg, &b);
    if (rc == 0)
        *val = b;
    return rc;
}

static int cb_write(void *p, enum aiao_amp_target target, aiao_u32 reg, aiao_u32 val)
{
    struct ctl_ctx *ctx = (struct ctl_ctx *)p;
    uint16_t addr = target_addr7(target);

    if (!addr || reg > 0xffU || val > 0xffU)
        return -EINVAL;
    return raw_i2c_write_reg8(ctx, addr, (uint8_t)reg, (uint8_t)val);
}

/* The paired stock input-0 and mute/power commands target this board only.
 * Hold the line and the cooperating I2C lock until the shutdown readback. */
#ifdef __linux__
static int check_controller(int fd, const char *component)
{
    struct stat st;
    char link[80], actual[PATH_MAX];
    if (fstat(fd, &st) < 0)
        return -errno;
    if (!S_ISCHR(st.st_mode))
        return -ENODEV;
    snprintf(link, sizeof(link), "/sys/dev/char/%u:%u", major(st.st_rdev), minor(st.st_rdev));
    if (!realpath(link, actual))
        return -errno;
    return strstr(actual, component) ? 0 : -ENODEV;
}
#endif

static int speaker_acquire(struct ctl_ctx *ctx)
{
    if (ctx->use_mock) {
        fprintf(ctx->mock_fp, "ACQUIRE I2C3 GPIO7.6\n");
        return 0;
    }
#ifdef __linux__
    int rc = check_controller(ctx->fd, "/f8b13000.i2c/");
    if (rc)
        return rc;
    /* I2C_SLAVE (without FORCE) rejects a bound kernel client. */
    if (ioctl(ctx->fd, I2C_SLAVE, CT1105_AMP_ADDR7) < 0)
        return -errno;
    int chip = open("/dev/gpiochip7", O_RDONLY | O_CLOEXEC);
    if (chip < 0)
        return -errno;
    rc = check_controller(chip, "/f8b27000.gpio/");
    struct gpio_v2_line_info info = {.offset = 6};
    if (!rc && ioctl(chip, GPIO_V2_GET_LINEINFO_IOCTL, &info) < 0)
        rc = -errno;
    if (!rc && (info.flags & GPIO_V2_LINE_FLAG_USED))
        rc = -EBUSY;
    struct gpio_v2_line_request request = {.offsets = {6}, .num_lines = 1};
    snprintf(request.consumer, sizeof(request.consumer), "ct1105-speaker");
    /* Request as-is. Only after checking soft mute will we drive analog low. */
    if (!rc && ioctl(chip, GPIO_V2_GET_LINE_IOCTL, &request) < 0)
        rc = -errno;
    if (!rc)
        ctx->route_fd = request.fd;
    close(chip);
    return rc;
#else
    return -ENOTSUP;
#endif
}

static int select_analog(struct ctl_ctx *ctx)
{
    if (ctx->use_mock) {
        fprintf(ctx->mock_fp, "ANALOG LOW VERIFIED\n");
        return 0;
    }
#ifdef __linux__
    struct gpio_v2_line_config config = {.flags = GPIO_V2_LINE_FLAG_OUTPUT, .num_attrs = 1};
    config.attrs[0].attr.id = GPIO_V2_LINE_ATTR_ID_OUTPUT_VALUES;
    config.attrs[0].attr.values = 0;
    config.attrs[0].mask = 1;
    if (ioctl(ctx->route_fd, GPIO_V2_LINE_SET_CONFIG_IOCTL, &config) < 0)
        return -errno;
    struct gpio_v2_line_values value = {.mask = 1};
    if (ioctl(ctx->route_fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &value) < 0)
        return -errno;
    return (value.bits & 1) ? -EIO : 0;
#else
    return -ENOTSUP;
#endif
}

static int verify_amp(struct ctl_ctx *ctx, uint8_t reg, uint8_t expected)
{
    uint8_t actual;
    int rc = raw_i2c_read_reg8(ctx, CT1105_AMP_ADDR7, reg, &actual);
    if (!rc && actual != expected) {
        fprintf(stderr, "amp reg 0x%02x: expected 0x%02x, read 0x%02x\n", reg, expected, actual);
        return -EIO;
    }
    return rc;
}

static int speaker_soft_mute(void *data)
{
    struct ctl_ctx *ctx = data;
    int rc = raw_i2c_write_reg8(ctx, CT1105_AMP_ADDR7, 0x0e, 0x0f);
    return rc ? rc : verify_amp(ctx, 0x0e, 0x0f);
}

static int speaker_route(void *data, enum aiao_amp_profile profile)
{
    return profile == AIAO_AMP_ANALOG ? select_analog(data) : -EINVAL;
}

static int speaker_shutdown(struct aiao_amp_core *core, struct ctl_ctx *ctx)
{
    /* The first stock off write itself mutes the amplifier. Keep this path
     * usable even if the earlier soft-mute readback or route selection failed. */
    int mute_rc = speaker_soft_mute(ctx);
    if (mute_rc)
        fprintf(stderr, "soft mute failed (%d), attempting stock off sequence\n", mute_rc);
    /* We hold the GPIO exclusively. Driving low is the stock off route, but
     * failure to select it must not prevent the I2C power-off commands. */
    int route_rc = select_analog(ctx);
    struct aiao_amp_core shutdown = {0};
    struct aiao_amp_ops ops = core->ops;
    ops.force_isolation = cb_force_isolation;
    ops.set_route = cb_set_route;
    int rc = aiao_amp_core_init(&shutdown, &ops, ctx, ctx->expected_lease);
    if (!rc)
        rc = aiao_amp_core_power_off(&shutdown);
    if (!rc)
        rc = verify_amp(ctx, 0x0e, 0xaf);
    if (!rc)
        rc = verify_amp(ctx, 0x10, 0x00);
    return rc ? rc : route_rc;
}

static int speaker_control(struct ctl_ctx *ctx, int enable, int seconds)
{
    sigset_t signals;
    sigemptyset(&signals);
    sigaddset(&signals, SIGHUP);
    sigaddset(&signals, SIGINT);
    sigaddset(&signals, SIGTERM);
    sigaddset(&signals, SIGALRM);
    if (sigprocmask(SIG_BLOCK, &signals, NULL) < 0 || signal(SIGPIPE, SIG_IGN) == SIG_ERR)
        return -errno;
    int rc = speaker_acquire(ctx);
    if (rc)
        return rc;

    struct aiao_amp_core core = {0};
    struct aiao_amp_ops ops = {
        .validate_lease = cb_validate_lease,
        .force_isolation = speaker_soft_mute, /* Register readback, not a separate electrical mute. */
        .validate_quiescent = cb_validate_quiescent,
        .set_route = speaker_route, .read = cb_read, .write = cb_write, .delay_ms = cb_delay_ms,
    };
    rc = aiao_amp_core_init(&core, &ops, ctx, ctx->expected_lease);
    if (rc)
        return rc;
    if (enable) {
        /* Read before changing any board state. An unknown state is left alone. */
        rc = verify_amp(ctx, 0x0e, 0xaf);
        if (!rc)
            rc = verify_amp(ctx, 0x10, 0x00);
        if (rc)
            return rc;
        rc = aiao_amp_core_prepare(&core, AIAO_AMP_ANALOG);
        if (!rc)
            rc = verify_amp(ctx, 0x0e, 0x0f);
        if (!rc)
            rc = verify_amp(ctx, 0x10, 0x10);
        if (!rc) {
            sigset_t pending;
            if (sigpending(&pending) < 0)
                rc = -errno;
            else if (sigismember(&pending, SIGTERM) || sigismember(&pending, SIGINT) ||
                     sigismember(&pending, SIGHUP) || sigismember(&pending, SIGALRM))
                rc = -ECANCELED;
        }
        if (!rc)
            rc = raw_i2c_write_reg8(ctx, CT1105_AMP_ADDR7, 0x0e, 0x30);
        if (!rc)
            rc = verify_amp(ctx, 0x0e, 0x30);
        if (!rc) {
            printf("{\"command\":\"speaker-on\",\"state\":\"enabled\",\"pid\":%ld}\n", (long)getpid());
            if (fflush(stdout) == EOF)
                rc = -EPIPE;
            if (!rc && !ctx->use_mock) {
                if (seconds)
                    alarm((unsigned)seconds);
                int signo;
                int error = sigwait(&signals, &signo);
                if (error)
                    rc = -error;
                alarm(0);
            }
        }
    }
    int shutdown_rc = speaker_shutdown(&core, ctx);
    int first_shutdown_rc = shutdown_rc;
    if (shutdown_rc)
        shutdown_rc = speaker_shutdown(&core, ctx); /* One bounded replay of stock off. */
    printf("{\"command\":\"speaker-off\",\"off_verified\":%s,\"run_rc\":%d,"
           "\"first_shutdown_rc\":%d,\"shutdown_rc\":%d}\n",
           shutdown_rc ? "false" : "true", rc, first_shutdown_rc, shutdown_rc);
    return rc ? rc : shutdown_rc;
}

static void usage(const char *prog)
{
    fprintf(stderr,
            "Usage:\n"
            "  %s probe-rx [--bus N] [--mock-trace FILE] [--mock-rx-status HEX]\n"
            "  %s prepare-muted --profile {analog|digital} [--bus N] [--lease N] [--mock-trace FILE] [--mock-rx-status HEX]\n"
            "  %s off [--bus N] [--lease N] [--mock-trace FILE]\n\n"
            "  %s speaker-on [--seconds 1..86400]   (holds the route until timeout or TERM, INT, HUP)\n"
            "  %s speaker-off                      (recover when no route owner is active)\n",
            prog, prog, prog, prog, prog);
}

int main(int argc, char **argv)
{
    struct ctl_ctx ctx;
    const char *cmd = NULL;
    const char *profile_str = NULL;
    const char *mock_path = NULL;
    int i, rc = 0, seconds = 0;

    memset(&ctx, 0, sizeof(ctx));
    ctx.fd = -1;
    ctx.route_fd = -1;
    ctx.mock_fail_at = -1;
    ctx.amp_regs[0x0e] = 0xaf;
    ctx.bus = CT1105_DEFAULT_I2C_BUS;
    ctx.mock_rx_status = 0x10U;
    ctx.mock_fail_after = -1;
    ctx.expected_lease = 1ULL;

    if (argc < 2) {
        usage(argv[0]);
        return 2;
    }
    cmd = argv[1];
    if (strcmp(cmd, "-h") == 0 || strcmp(cmd, "--help") == 0) {
        usage(argv[0]);
        return 0;
    }

    for (i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--bus") == 0 && i + 1 < argc) {
            ctx.bus = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--profile") == 0 && i + 1 < argc) {
            profile_str = argv[++i];
        } else if (strcmp(argv[i], "--lease") == 0 && i + 1 < argc) {
            ctx.expected_lease = strtoull(argv[++i], NULL, 0);
        } else if (strcmp(argv[i], "--mock-trace") == 0 && i + 1 < argc) {
            mock_path = argv[++i];
            ctx.use_mock = 1;
        } else if (strcmp(argv[i], "--mock-rx-status") == 0 && i + 1 < argc) {
            ctx.mock_rx_status = (uint32_t)strtoul(argv[++i], NULL, 0);
        } else if (strcmp(argv[i], "--seconds") == 0 && i + 1 < argc && strcmp(cmd, "speaker-on") == 0) {
            char *end;
            long n = strtol(argv[++i], &end, 10);
            if (*end || n < 1 || n > 86400)
                return 2;
            seconds = (int)n;
        } else if (strcmp(argv[i], "--mock-fail-at") == 0 && i + 1 < argc) {
            ctx.mock_fail_at = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--mock-fail-after") == 0 && i + 1 < argc) {
            ctx.mock_fail_after = atoi(argv[++i]);
        } else {
            fprintf(stderr, "Unknown or incomplete option: %s\n", argv[i]);
            usage(argv[0]);
            return 2;
        }
    }

    if (ctx.bus < 0 || ctx.bus > 15 || ctx.expected_lease == 0) {
        fprintf(stderr, "Invalid bus (%d) or zero lease\n", ctx.bus);
        return 2;
    }

    int speaker = !strcmp(cmd, "speaker-on") || !strcmp(cmd, "speaker-off");
    if ((speaker && (ctx.bus != CT1105_DEFAULT_I2C_BUS || profile_str)) ||
        (!ctx.use_mock && (ctx.mock_fail_at >= 0 || ctx.mock_fail_after >= 0)))
        return 2;
    if (ctx.use_mock) {
        ctx.mock_fp = fopen(mock_path, "w");
        if (!ctx.mock_fp) {
            perror("fopen mock-trace");
            return 1;
        }
    } else {
        char devpath[32];
        snprintf(devpath, sizeof(devpath), "/dev/i2c-%d", ctx.bus);
        ctx.fd = open(devpath, O_RDWR | O_CLOEXEC);
        if (ctx.fd < 0) {
            int err = errno;
            printf("{\"ok\":false,\"error\":\"open %s failed: %s\",\"errno\":%d}\n",
                   devpath, strerror(err), err);
            return 1;
        }
    }

    if (!ctx.use_mock && strcmp(cmd, "probe-rx") && flock(ctx.fd, LOCK_EX | LOCK_NB) < 0) {
        perror("I2C control lock");
        close(ctx.fd);
        return 1;
    }
    /* Older prepare/off verbs also use I2C_RDWR. Reserve the same board GPIO
     * and check the non-forced I2C address before issuing any physical writes. */
    if (!ctx.use_mock && !speaker && strcmp(cmd, "probe-rx")) {
        rc = speaker_acquire(&ctx);
        if (rc) {
            fprintf(stderr, "speaker resources unavailable (%d)\n", rc);
            close(ctx.fd);
            return 1;
        }
    }
#ifdef __linux__
    if (!ctx.use_mock && (!strcmp(cmd, "probe-rx") ||
        (!strcmp(cmd, "prepare-muted") && profile_str && !strcmp(profile_str, "digital"))) &&
        ioctl(ctx.fd, I2C_SLAVE, CT1105_RX_ADDR7) < 0) {
        perror("receiver address unavailable");
        if (ctx.route_fd >= 0) close(ctx.route_fd);
        close(ctx.fd);
        return 1;
    }
#endif
    if (speaker) {
        rc = speaker_control(&ctx, !strcmp(cmd, "speaker-on"), seconds);
        if (rc)
            fprintf(stderr, "speaker control: %s (%d)\n", strerror(-rc), rc);
    } else if (strcmp(cmd, "probe-rx") == 0) {
        uint8_t val = 0;
        rc = raw_i2c_read_reg8(&ctx, CT1105_RX_ADDR7, 0x01U, &val);
        printf("{\"ok\":%s,\"command\":\"probe-rx\",\"bus\":%d,\"receiver_addr\":\"0x%02x\","
               "\"reg\":\"0x01\",\"rc\":%d,\"value\":\"0x%02x\",\"ready_bit4\":%s}\n",
               rc == 0 ? "true" : "false", ctx.bus, CT1105_RX_ADDR7, rc, val,
               (rc == 0 && (val & 0x10U)) ? "true" : "false");
    } else if (strcmp(cmd, "prepare-muted") == 0 || strcmp(cmd, "off") == 0) {
        struct aiao_amp_core core;
        struct aiao_amp_ops ops = {
            .validate_lease = cb_validate_lease,
            .force_isolation = cb_force_isolation,
            .validate_quiescent = cb_validate_quiescent,
            .set_route = cb_set_route,
            .read = cb_read,
            .write = cb_write,
            .delay_ms = cb_delay_ms,
        };
        memset(&core, 0, sizeof(core));
        rc = aiao_amp_core_init(&core, &ops, &ctx, ctx.expected_lease);
        if (rc == 0) {
            if (strcmp(cmd, "prepare-muted") == 0) {
                enum aiao_amp_profile prof;
                if (!profile_str || (strcmp(profile_str, "analog") != 0 && strcmp(profile_str, "digital") != 0)) {
                    fprintf(stderr, "prepare-muted requires --profile analog|digital\n");
                    if (ctx.mock_fp) fclose(ctx.mock_fp);
                    if (ctx.fd >= 0) close(ctx.fd);
                    return 2;
                }
                prof = (strcmp(profile_str, "digital") == 0) ? AIAO_AMP_DIGITAL : AIAO_AMP_ANALOG;
                rc = aiao_amp_core_prepare(&core, prof);
            } else {
                rc = aiao_amp_core_power_off(&core);
            }
        }
        printf("{\"ok\":%s,\"command\":\"%s\",\"bus\":%d,\"rc\":%d,\"state\":%d,"
               "\"successful_writes\":%u,\"receiver_reads\":%u,\"soft_mute_completed\":%d,"
               "\"off_completed\":%d,\"failed_phase\":%d,\"failed_reg\":\"0x%02x\"}\n",
               rc == 0 ? "true" : "false", cmd, ctx.bus, rc, (int)core.status.state,
               (unsigned)core.status.successful_writes, (unsigned)core.status.receiver_reads,
               core.status.soft_mute_write_completed, core.status.off_table_completed,
               (int)core.status.failed_phase, (unsigned)core.status.failed_register);
    } else {
        fprintf(stderr, "Unsupported command: %s\n", cmd);
        rc = 2;
    }

    if (ctx.route_fd >= 0)
        close(ctx.route_fd);
    if (ctx.mock_fp)
        fclose(ctx.mock_fp);
    if (ctx.fd >= 0)
        close(ctx.fd);
    return (rc == 0) ? 0 : 1;
}
