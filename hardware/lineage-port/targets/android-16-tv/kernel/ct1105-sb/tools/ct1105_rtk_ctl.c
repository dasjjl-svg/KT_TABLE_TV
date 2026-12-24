// SPDX-License-Identifier: GPL-2.0-only
/*
 * ct1105_rtk_ctl.c - Clean-room userspace CLI for Realtek RTD2313E LCD scaler
 * on Kaonmedia CT1105-SB (/dev/i2c-3, 7-bit address 0x37).
 *
 * Replaces proprietary /system/bin/rtk_ctl (which depended on 32-bit libhi_msp.so)
 * using standard Linux I2C_RDWR ioctls and fail-open awake brightness clamping.
 */

#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef __linux__
#include <dirent.h>
#include <fcntl.h>
#include <linux/input.h>
#include <sys/ioctl.h>
#include <unistd.h>
#endif

#include "rtk_scaler.h"

static void usage(const char *prog)
{
    fprintf(stderr,
            "Usage: %s [--bus N] [--allow-zero] [--nonfatal] [--mock-log PATH] <command> <value>\n"
            "\n"
            "Commands:\n"
            "  backlight <0..255>   Set LCD backlight PWM (1..33 clamped to %u; 0 requires --allow-zero)\n"
            "  tsppower  <0|1>      Touch panel power via RTD2313E (VCP 0xE0)\n"
            "  lcdpower  <0|1>      Scaler panel power via RTD2313E (VCP 0xE1)\n"
            "  osdcolor  <0|4|5|6|7> Test pattern / close OSD (VCP 0xE2)\n"
            "  osdmenu   <1..4>     Scaler OSD key press (VCP 0xE3)\n"
            "  redgain   <0..100>   Red channel gain (VCP 0x16)\n"
            "  greengain <0..100>   Green channel gain (VCP 0x18)\n"
            "  bluegain  <0..100>   Blue channel gain (VCP 0x1A)\n"
            "  ir-repeat <ms> <ms>  Tune hix5hd2-ir EV_REP delay/period via EVIOCSREP\n",
            prog, RTK_SAFE_MIN_AWAKE_PWM);
}

static int configure_ir_repeat(int delay_ms, int period_ms, FILE *mock_fp)
{
    if (delay_ms < 50 || delay_ms > 2000 || period_ms < 20 || period_ms > 1000)
        return -EINVAL;
    if (mock_fp) {
        fprintf(mock_fp, "IR_REPEAT delay_ms=%d period_ms=%d\n", delay_ms, period_ms);
        return 0;
    }
#ifdef __linux__
    DIR *dir = opendir("/sys/class/input");
    if (!dir)
        return -errno;
    int updated = 0;
    int last_err = -ENODEV;
    struct dirent *ent;
    while ((ent = readdir(dir)) != NULL) {
        if (strncmp(ent->d_name, "event", 5) != 0)
            continue;
        char name_path[128];
        snprintf(name_path, sizeof(name_path), "/sys/class/input/%s/device/name", ent->d_name);
        FILE *nfp = fopen(name_path, "r");
        if (!nfp)
            continue;
        char dev_name[64] = {0};
        (void)fgets(dev_name, sizeof(dev_name), nfp);
        fclose(nfp);
        if (!strstr(dev_name, "hix5hd2") && !strstr(dev_name, "RC for"))
            continue;
        char ev_path[64];
        snprintf(ev_path, sizeof(ev_path), "/dev/input/%s", ent->d_name);
        int fd = open(ev_path, O_RDWR | O_CLOEXEC);
        if (fd < 0) {
            last_err = -errno;
            continue;
        }
        unsigned int rep[2] = { (unsigned int)delay_ms, (unsigned int)period_ms };
        if (ioctl(fd, EVIOCSREP, rep) == 0)
            updated++;
        else
            last_err = -errno;
        close(fd);
    }
    closedir(dir);
    return updated > 0 ? 0 : last_err;
#else
    return -ENOSYS;
#endif
}

static int parse_int(const char *s, int *out)
{
    char *end = NULL;
    long v;

    if (!s || !*s || !out)
        return -EINVAL;
    errno = 0;
    v = strtol(s, &end, 0);
    if (errno != 0 || !end || *end != '\0' || v < INT_MIN || v > INT_MAX)
        return -EINVAL;
    *out = (int)v;
    return 0;
}

int main(int argc, char **argv)
{
    int bus = RTK_DEFAULT_I2C_BUS;
    int allow_zero = 0;
    int nonfatal = 0;
    const char *mock_path = NULL;
    FILE *mock_fp = NULL;
    int argi = 1;

    while (argi < argc && strncmp(argv[argi], "--", 2) == 0) {
        if (strcmp(argv[argi], "--bus") == 0) {
            if (argi + 1 >= argc || parse_int(argv[argi + 1], &bus) != 0 || bus < 0 || bus > 16) {
                fprintf(stderr, "Invalid --bus value\n");
                return 2;
            }
            argi += 2;
        } else if (strcmp(argv[argi], "--allow-zero") == 0) {
            allow_zero = 1;
            argi++;
        } else if (strcmp(argv[argi], "--nonfatal") == 0) {
            nonfatal = 1;
            argi++;
        } else if (strcmp(argv[argi], "--mock-log") == 0) {
            if (argi + 1 >= argc) {
                fprintf(stderr, "Missing --mock-log path\n");
                return 2;
            }
            mock_path = argv[argi + 1];
            argi += 2;
        } else if (strcmp(argv[argi], "--help") == 0) {
            usage(argv[0]);
            return 0;
        } else {
            fprintf(stderr, "Unknown option: %s\n", argv[argi]);
            usage(argv[0]);
            return 2;
        }
    }

    if (argi < argc && strcmp(argv[argi], "ir-repeat") == 0) {
        int delay_ms = 0, period_ms = 0;
        if (argc - argi != 3 ||
            parse_int(argv[argi + 1], &delay_ms) != 0 ||
            parse_int(argv[argi + 2], &period_ms) != 0) {
            fprintf(stderr, "Usage: ir-repeat <delay_ms> <period_ms>\n");
            return 2;
        }
        if (mock_path) {
            mock_fp = fopen(mock_path, "a");
            if (!mock_fp) {
                perror("fopen mock-log");
                return 1;
            }
        }
        int ir_rc = configure_ir_repeat(delay_ms, period_ms, mock_fp);
        if (mock_fp)
            fclose(mock_fp);
        if (ir_rc != 0) {
            fprintf(stderr, "ct1105_rtk_ctl: ir-repeat %d %d failed: %s (%d)\n",
                    delay_ms, period_ms, strerror(-ir_rc), ir_rc);
            return nonfatal ? 0 : 1;
        }
        printf("OK cmd=ir-repeat delay_ms=%d period_ms=%d\n", delay_ms, period_ms);
        return 0;
    }

    if (argc - argi != 2) {
        usage(argv[0]);
        return 2;
    }

    const char *cmd = argv[argi];
    int raw_val = 0;
    if (parse_int(argv[argi + 1], &raw_val) != 0) {
        fprintf(stderr, "Invalid numeric value: %s\n", argv[argi + 1]);
        return 2;
    }

    uint8_t opcode = 0;
    uint16_t vcp_val = 0;

    if (strcmp(cmd, "backlight") == 0) {
        if (raw_val < 0 || raw_val > 255) {
            fprintf(stderr, "backlight value must be in 0..255\n");
            return 2;
        }
        opcode = RTK_VCP_BACKLIGHT;
        vcp_val = rtk_clamp_backlight_pwm(raw_val, allow_zero);
    } else if (strcmp(cmd, "tsppower") == 0) {
        if (raw_val != 0 && raw_val != 1) {
            fprintf(stderr, "tsppower value must be 0 or 1\n");
            return 2;
        }
        opcode = RTK_VCP_TSP_POWER;
        vcp_val = (uint16_t)raw_val;
    } else if (strcmp(cmd, "lcdpower") == 0) {
        if (raw_val != 0 && raw_val != 1) {
            fprintf(stderr, "lcdpower value must be 0 or 1\n");
            return 2;
        }
        opcode = RTK_VCP_LCD_POWER;
        vcp_val = (uint16_t)raw_val;
    } else if (strcmp(cmd, "osdcolor") == 0) {
        if (!(raw_val == 0 || (raw_val >= 4 && raw_val <= 7))) {
            fprintf(stderr, "osdcolor value must be 0, 4, 5, 6, or 7\n");
            return 2;
        }
        opcode = RTK_VCP_OSD_COLOR;
        vcp_val = (uint16_t)raw_val;
    } else if (strcmp(cmd, "osdmenu") == 0) {
        if (raw_val < 1 || raw_val > 4) {
            fprintf(stderr, "osdmenu value must be in 1..4\n");
            return 2;
        }
        opcode = RTK_VCP_OSD_MENU;
        vcp_val = (uint16_t)raw_val;
    } else if (strcmp(cmd, "redgain") == 0 || strcmp(cmd, "greengain") == 0 ||
               strcmp(cmd, "bluegain") == 0) {
        if (raw_val < 0 || raw_val > 100) {
            fprintf(stderr, "gain value must be in 0..100\n");
            return 2;
        }
        opcode = (cmd[0] == 'r') ? RTK_VCP_RED_GAIN :
                 (cmd[0] == 'g') ? RTK_VCP_GREEN_GAIN : RTK_VCP_BLUE_GAIN;
        vcp_val = (uint16_t)raw_val;
    } else {
        fprintf(stderr, "Unsupported command: %s\n", cmd);
        usage(argv[0]);
        return 2;
    }

    if (mock_path) {
        mock_fp = fopen(mock_path, "a");
        if (!mock_fp) {
            perror("fopen mock-log");
            return 1;
        }
    }

    int rc = rtk_i2c_set_vcp_bus(bus, opcode, vcp_val, mock_fp);
    if (mock_fp)
        fclose(mock_fp);

    if (rc != 0) {
        fprintf(stderr, "ct1105_rtk_ctl: %s %u failed on /dev/i2c-%d: %s (%d)\n",
                cmd, (unsigned)vcp_val, bus, strerror(-rc), rc);
        return nonfatal ? 0 : 1;
    }

    if (opcode == RTK_VCP_BACKLIGHT) {
        printf("BACKLIGHT_PWM=%u PERCENT=%u\n",
               (unsigned)vcp_val, (unsigned)rtk_pwm_to_percent((uint8_t)vcp_val));
    } else {
        printf("OK cmd=%s opcode=0x%02x val=%u\n", cmd, opcode, (unsigned)vcp_val);
    }
    return 0;
}
