/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * rtk_scaler.h - Realtek RTD2313E DDC/CI VCP protocol helper for Kaonmedia CT1105-SB
 *
 * Reverse-engineered 1:1 from CT1105-SB stock /system/bin/rtk_ctl (0xe48..0xfea)
 * and kernel LCD_BackLight_Off (@0xa05a6ed0):
 *   - Bus: I2C3 (/dev/i2c-3), 7-bit address 0x37 (8-bit write address 0x6e)
 *   - Sub-address (DDC/CI host source): 0x51
 *   - Set VCP Feature (7 bytes):
 *       [0x51, 0x84, 0x03, opcode, val_hi, val_lo, chk]
 *       where chk = 0x84 ^ 0x03 ^ opcode ^ val_hi ^ val_lo
 *   - Stock GET at 0xf62..0xfa8 sends a zero final byte, then reads
 *     10 bytes at subaddress 0x6e. Confirmed on scaler firmware 191209.
 *
 * Fail-open safety invariant:
 *   - On RTD2313E's PWM curve, raw values 0..33 map to 0% duty cycle (panel dark).
 *   - Awake brightness requests (1..255) are clamped to >= RTK_SAFE_MIN_AWAKE_PWM (34)
 *     so dragging the Android brightness slider to minimum can never black out the LCD.
 *   - Explicit 0 is permitted only for display sleep / blanking (or --allow-zero).
 */

#ifndef CT1105_RTK_SCALER_H
#define CT1105_RTK_SCALER_H

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#ifdef __linux__
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define RTK_DEFAULT_I2C_BUS        3
#define RTK_SLAVE_ADDR7            0x37U
#define RTK_SLAVE_ADDR8_WRITE      0x6eU
#define RTK_DDCCI_HOST_SUBADDR     0x51U

#define RTK_SAFE_MIN_AWAKE_PWM     34U
#define RTK_STOCK_DEFAULT_MAX_PWM  185U

/* Verified RTD2313E VCP opcodes from stock rtk_ctl */
#define RTK_VCP_BACKLIGHT          0x10U
#define RTK_VCP_RED_GAIN           0x16U
#define RTK_VCP_GREEN_GAIN         0x18U
#define RTK_VCP_BLUE_GAIN          0x1aU
#define RTK_VCP_OSD_TIME           0xc0U
#define RTK_VCP_OSD_CLOCK          0xc1U
#define RTK_VCP_SCALER_RESET       0xc2U
#define RTK_VCP_TSP_POWER          0xe0U
#define RTK_VCP_LCD_POWER          0xe1U
#define RTK_VCP_OSD_COLOR          0xe2U
#define RTK_VCP_OSD_MENU           0xe3U

static inline void rtk_build_set_vcp(uint8_t opcode, uint16_t value, uint8_t out_pkt[7])
{
    uint8_t hi = (uint8_t)((value >> 8) & 0xffU);
    uint8_t lo = (uint8_t)(value & 0xffU);

    out_pkt[0] = RTK_DDCCI_HOST_SUBADDR; /* 0x51 */
    out_pkt[1] = 0x84U;                  /* length 4 | 0x80 */
    out_pkt[2] = 0x03U;                  /* Set VCP Feature */
    out_pkt[3] = opcode;
    out_pkt[4] = hi;
    out_pkt[5] = lo;
    out_pkt[6] = (uint8_t)(0x87U ^ opcode ^ hi ^ lo);
}

static inline void rtk_build_get_vcp(uint8_t opcode, uint8_t out_pkt[5])
{
    out_pkt[0] = RTK_DDCCI_HOST_SUBADDR; /* 0x51 */
    out_pkt[1] = 0x82U;                  /* length 2 | 0x80 */
    out_pkt[2] = 0x01U;                  /* Get VCP Feature */
    out_pkt[3] = opcode;
    out_pkt[4] = 0;
}

static inline int rtk_vcp_reply(const uint8_t reply[10], uint8_t opcode)
{
    if (reply[0] != 0x6e || reply[1] != 0x88 || reply[2] != 2 ||
        reply[3] != 0 || reply[4] != opcode)
        return -EIO;
    return ((int)reply[8] << 8) | reply[9];
}

static inline int rtk_clock_time(unsigned hour, unsigned minute)
{
    if (hour > 23 || minute > 59) return -EINVAL;
    return (int)((hour << 8) | minute);
}

/*
 * Clamp raw backlight value (0..255):
 *   - If raw == 0 and allow_zero != 0 -> 0 (display sleep)
 *   - Otherwise clamp into [RTK_SAFE_MIN_AWAKE_PWM .. 255]
 */
static inline uint8_t rtk_clamp_backlight_pwm(int raw, int allow_zero)
{
    if (raw <= 0)
        return allow_zero ? 0U : (uint8_t)RTK_SAFE_MIN_AWAKE_PWM;
    if (raw < (int)RTK_SAFE_MIN_AWAKE_PWM)
        return (uint8_t)RTK_SAFE_MIN_AWAKE_PWM;
    if (raw > 255)
        return 255U;
    return (uint8_t)raw;
}

/*
 * Map Android 0..255 brightness luminance to RTD2313E backlight PWM:
 *   - lum == 0 -> 0 if sleep_off != 0, else RTK_SAFE_MIN_AWAKE_PWM
 *   - lum in 1..255 -> linear interpolation in [RTK_SAFE_MIN_AWAKE_PWM .. max_pwm]
 */
static inline uint8_t rtk_scale_android_brightness(uint8_t lum, uint8_t max_pwm, int sleep_off)
{
    uint32_t span, scaled;

    if (lum == 0)
        return sleep_off ? 0U : (uint8_t)RTK_SAFE_MIN_AWAKE_PWM;

    if (max_pwm < 64U)
        max_pwm = 64U;

    span = (uint32_t)max_pwm - RTK_SAFE_MIN_AWAKE_PWM;
    scaled = RTK_SAFE_MIN_AWAKE_PWM + (((uint32_t)(lum - 1U) * span + 127U) / 254U);
    if (scaled > max_pwm)
        scaled = max_pwm;
    return (uint8_t)scaled;
}

/* Exact 256-entry PWM->percent readback table from stock rtk_ctl @ 0x170a */
static inline uint8_t rtk_pwm_to_percent(uint8_t pwm)
{
    static const uint8_t lut[256] = {
          0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,
          0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,
          0,   0,   1,   1,   2,   2,   3,   3,   4,   4,   4,   5,   5,   6,   6,   7,
          7,   8,   8,   8,   9,   9,  10,  10,  11,  11,  12,  12,  13,  13,  13,  14,
         14,  15,  15,  16,  16,  17,  17,  17,  18,  18,  19,  19,  20,  20,  21,  21,
         21,  22,  22,  23,  23,  24,  24,  25,  25,  25,  26,  26,  27,  27,  28,  28,
         29,  29,  29,  30,  30,  31,  31,  32,  32,  33,  33,  33,  34,  34,  35,  35,
         36,  36,  37,  37,  38,  38,  38,  39,  39,  40,  40,  41,  41,  42,  42,  42,
         43,  43,  44,  44,  45,  45,  46,  46,  46,  47,  47,  48,  48,  49,  49,  50,
         50,  50,  51,  51,  52,  52,  53,  53,  54,  54,  54,  55,  55,  56,  56,  57,
         57,  58,  58,  58,  59,  59,  60,  60,  61,  61,  62,  62,  63,  63,  63,  64,
         64,  65,  65,  66,  66,  67,  67,  67,  68,  68,  69,  69,  70,  70,  71,  71,
         71,  72,  72,  73,  73,  74,  74,  75,  75,  75,  76,  76,  77,  77,  78,  78,
         79,  79,  79,  80,  80,  81,  81,  82,  82,  83,  83,  83,  84,  84,  85,  85,
         86,  86,  87,  87,  88,  88,  88,  89,  89,  90,  90,  91,  91,  92,  92,  92,
         93,  93,  94,  94,  95,  95,  96,  96,  96,  97,  97,  98,  98,  99,  99, 100
    };
    return lut[pwm];
}

static inline int rtk_i2c_set_vcp_bus(int bus, uint8_t opcode, uint16_t value, FILE *mock_fp)
{
    uint8_t pkt[7];

    rtk_build_set_vcp(opcode, value, pkt);
    if (mock_fp) {
        fprintf(mock_fp, "WRITE bus=%d addr=0x%02x pkt=%02x %02x %02x %02x %02x %02x %02x\n",
                bus, RTK_SLAVE_ADDR7,
                pkt[0], pkt[1], pkt[2], pkt[3], pkt[4], pkt[5], pkt[6]);
        fflush(mock_fp);
        return 0;
    }

#ifdef __linux__
    char devpath[32];
    struct i2c_msg msg;
    struct i2c_rdwr_ioctl_data rdwr;
    int fd, rc;

    snprintf(devpath, sizeof(devpath), "/dev/i2c-%d", bus);
    fd = open(devpath, O_RDWR | O_CLOEXEC);
    if (fd < 0)
        return -errno;

    memset(&msg, 0, sizeof(msg));
    msg.addr = RTK_SLAVE_ADDR7;
    msg.flags = 0;
    msg.len = sizeof(pkt);
    msg.buf = pkt;

    rdwr.msgs = &msg;
    rdwr.nmsgs = 1;
    rc = ioctl(fd, I2C_RDWR, &rdwr);
    if (rc < 0) {
        int err = -errno;
        close(fd);
        return err;
    }
    close(fd);
    return (rc == 1) ? 0 : -EIO;
#else
    (void)bus;
    return -ENOTSUP;
#endif
}

#ifdef __cplusplus
}
#endif

#endif /* CT1105_RTK_SCALER_H */
