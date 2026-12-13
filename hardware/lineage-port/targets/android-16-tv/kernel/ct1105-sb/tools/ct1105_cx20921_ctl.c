// SPDX-License-Identifier: GPL-2.0-only
/*
 * ct1105_cx20921_ctl.c - Clean-room userspace controller for the on-board
 * Conexant/Synaptics CX20921 far-field voice DSP on Kaonmedia CT1105-SB
 * (/dev/i2c-2, 7-bit slave address 0x41, hardware reset GPIO4_0 on /dev/gpiochip4).
 *
 * Replaces proprietary 32-bit /system/bin/cnxt_mode_recog (which depended on
 * libhi_msp.so) using standard Linux I2C_RDWR and GPIO_V2 ioctls.
 *
 * Safety invariant: hard-locked to I2C bus 2 (0x41) and gpiochip4 line 0;
 * refuses bus 3 so external speaker amplifier 0x3e on I2C3 can never be addressed.
 */

#include <errno.h>
#include <fcntl.h>
#include <linux/gpio.h>
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#define CX20921_I2C_BUS		2
#define CX20921_I2C_ADDR	0x41U

/*
 * Conexant Siena / CX20921 Host Control Protocol IDs
 * Cross-verified against stock CT1105-SB cnxt_version_set (0xc74..0xcd6) and
 * cnxt_mode_recog (0xebc..0xf56):
 *   - FW version:  APP_ID_CONT (0xb32d2300), cmd 0x0103, 0 args -> 4 uint32 words
 *   - Set mode:    APP_ID_CONT (0xb32d2300), cmd 0x0004, arg[0] = mode_id
 *   - Get mode:    APP_ID_SOS  (0x033bf300), cmd 0x012f, arg[0] = APP_ID_CONT -> reply[0] = mode_id
 */
#define APP_ID_SOS		0x033bf300U /* 'SOS ' */
#define APP_ID_CONT		0xb32d2300U /* 'CONT' */

#define CMD_GET_BIT		0x0100U
#define CONT_CMD_FW_VERSION	(0x0003U | CMD_GET_BIT) /* 0x0103 on APP_ID_CONT */
#define CONT_CMD_SET_MODE	0x0004U                 /* 0x0004 on APP_ID_CONT */
#define SOS_CMD_GET_MODE	(0x002fU | CMD_GET_BIT) /* 0x012f on APP_ID_SOS, arg[0]=APP_ID_CONT */

#define MODE_ZSN2_RECOG_16K	0x4aecfa00U /* 'ZSN2' - 2-mic 16 kHz far-field speech recognition */
#define MODE_ZSBW_BYPASS	0xde2cfa00U /* 'ZSBW' - wideband bypass */

static void put_le16(uint8_t *p, uint16_t v)
{
	p[0] = (uint8_t)(v & 0xffU);
	p[1] = (uint8_t)((v >> 8) & 0xffU);
}

static void put_le32(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)(v & 0xffU);
	p[1] = (uint8_t)((v >> 8) & 0xffU);
	p[2] = (uint8_t)((v >> 16) & 0xffU);
	p[3] = (uint8_t)((v >> 24) & 0xffU);
}

static uint32_t get_le32(const uint8_t *p)
{
	return (uint32_t)p[0] |
	       ((uint32_t)p[1] << 8) |
	       ((uint32_t)p[2] << 16) |
	       ((uint32_t)p[3] << 24);
}

static void decode_cx_id(uint32_t id, char out[5])
{
	out[0] = (char)(((id >> 8) & 0x3fU) + 0x20U);
	out[1] = (char)(((id >> 14) & 0x3fU) + 0x20U);
	out[2] = (char)(((id >> 20) & 0x3fU) + 0x20U);
	out[3] = (char)(((id >> 26) & 0x3fU) + 0x20U);
	out[4] = '\0';
}

/*
 * Pulse CX20921 RESET_N on GPIO4_0 (/dev/gpiochip4 offset 0):
 * 0 for 200 ms -> 1 + 1000 ms SPI flash boot settle (matching stock cnxt_mode_recog 0xdf0..0xe28).
 */
static int cx_pulse_reset_gpio4_0(void)
{
	struct gpio_v2_line_request req;
	struct gpio_v2_line_values vals;
	int cfd, rc = 0;

	cfd = open("/dev/gpiochip4", O_RDWR | O_CLOEXEC);
	if (cfd < 0)
		return -errno;

	memset(&req, 0, sizeof(req));
	req.offsets[0] = 0;
	req.num_lines = 1;
	strncpy(req.consumer, "ct1105-cx20921-rst", sizeof(req.consumer) - 1);
	req.config.flags = GPIO_V2_LINE_FLAG_OUTPUT;
	req.config.attrs[0].attr.id = GPIO_V2_LINE_ATTR_ID_OUTPUT_VALUES;
	req.config.attrs[0].attr.values = 0ULL;
	req.config.attrs[0].mask = 1ULL;
	req.config.num_attrs = 1;

	if (ioctl(cfd, GPIO_V2_GET_LINE_IOCTL, &req) < 0) {
		rc = -errno;
		close(cfd);
		return rc;
	}

	usleep(200000);
	memset(&vals, 0, sizeof(vals));
	vals.bits = 1ULL;
	vals.mask = 1ULL;
	if (ioctl(req.fd, GPIO_V2_LINE_SET_VALUES_IOCTL, &vals) < 0)
		rc = -errno;
	usleep(1000000);

	close(req.fd);
	close(cfd);
	return rc;
}

static int cx_i2c_write(int fd, uint16_t reg, const uint8_t *payload, size_t len)
{
	uint8_t buf[64];
	struct i2c_msg msg;
	struct i2c_rdwr_ioctl_data rdwr;

	if (len + 2 > sizeof(buf))
		return -EINVAL;

	buf[0] = (uint8_t)((reg >> 8) & 0xffU);
	buf[1] = (uint8_t)(reg & 0xffU);
	memcpy(buf + 2, payload, len);

	memset(&msg, 0, sizeof(msg));
	msg.addr = CX20921_I2C_ADDR;
	msg.flags = 0;
	msg.len = (uint16_t)(len + 2);
	msg.buf = buf;

	memset(&rdwr, 0, sizeof(rdwr));
	rdwr.msgs = &msg;
	rdwr.nmsgs = 1;

	if (ioctl(fd, I2C_RDWR, &rdwr) < 0)
		return -errno;
	return 0;
}

static int cx_i2c_read(int fd, uint16_t reg, uint8_t *out, size_t len)
{
	uint8_t addr_be[2];
	struct i2c_msg msgs[2];
	struct i2c_rdwr_ioctl_data rdwr;

	addr_be[0] = (uint8_t)((reg >> 8) & 0xffU);
	addr_be[1] = (uint8_t)(reg & 0xffU);

	memset(msgs, 0, sizeof(msgs));
	msgs[0].addr = CX20921_I2C_ADDR;
	msgs[0].flags = 0;
	msgs[0].len = 2;
	msgs[0].buf = addr_be;

	msgs[1].addr = CX20921_I2C_ADDR;
	msgs[1].flags = I2C_M_RD;
	msgs[1].len = (uint16_t)len;
	msgs[1].buf = out;

	memset(&rdwr, 0, sizeof(rdwr));
	rdwr.msgs = msgs;
	rdwr.nmsgs = 2;

	if (ioctl(fd, I2C_RDWR, &rdwr) < 0)
		return -errno;
	return 0;
}

static int cx_send_cmd(int fd, uint32_t app_id, uint16_t cmd_id,
		       const uint32_t *args, size_t num_args,
		       uint32_t *reply_words, size_t max_reply_words,
		       int16_t *out_num_words)
{
	uint8_t body[60];
	uint8_t hdr[4];
	uint16_t hdr_words;
	size_t write_words;
	int rc, tries;
	size_t i;

	if (num_args > 13)
		return -EINVAL;

	/*
	 * Conexant Siena SendCmdV protocol (cnxt_mode_recog @ 0x1100..0x11ea):
	 *   - For SET commands ((cmd_id & 0x0100) == 0): hdr.num_32b_words = num_args.
	 *   - For GET commands ((cmd_id & 0x0100) != 0): hdr.num_32b_words = 13 (max reply
	 *     capacity in 32-bit words); sending 0 causes DSP error 0xfbde (-1058).
	 */
	hdr_words = (cmd_id & CMD_GET_BIT) ? 13U : (uint16_t)num_args;
	write_words = 1U + (size_t)hdr_words;

	/* 1. Write app_module_id + args[] starting at sub-address 0x0004 */
	memset(body, 0, sizeof(body));
	put_le32(body, app_id);
	for (i = 0; i < num_args; ++i)
		put_le32(body + 4 + i * 4, args[i]);

	rc = cx_i2c_write(fd, 0x0004U, body, write_words * 4U);
	if (rc < 0)
		return rc;

	/* 2. Write header (hdr_words, command_id with reply=0) at 0x0000 to trigger DSP */
	put_le16(hdr, hdr_words);
	put_le16(hdr + 2, (uint16_t)(cmd_id & 0x7fffU));
	rc = cx_i2c_write(fd, 0x0000U, hdr, 4);
	if (rc < 0)
		return rc;

	/* 3. Poll header at 0x0000 up to 600 ms (matching stock 3 * 200 ms) until reply bit 31 is set */
	for (tries = 0; tries < 120; ++tries) {
		usleep(5000);
		rc = cx_i2c_read(fd, 0x0000U, hdr, 4);
		if (rc == 0 && (hdr[3] & 0x80U)) {
			int16_t nwords = (int16_t)((uint16_t)hdr[0] | ((uint16_t)hdr[1] << 8));

			if (out_num_words)
				*out_num_words = nwords;
			if (nwords < 0)
				return -EPROTO;
			if (nwords > 0 && reply_words && max_reply_words > 0) {
				size_t to_read = (size_t)nwords;

				if (to_read > max_reply_words)
					to_read = max_reply_words;
				if (to_read > 12)
					to_read = 12;
				rc = cx_i2c_read(fd, 0x0008U, body, to_read * 4);
				if (rc < 0)
					return rc;
				for (i = 0; i < to_read; ++i)
					reply_words[i] = get_le32(body + i * 4);
			}
			return 0;
		}
	}
	return -ETIMEDOUT;
}

static int cx_get_mode(int fd, uint32_t *out_mode)
{
	uint32_t cont_id = APP_ID_CONT;
	uint32_t reply[1] = {0};
	int16_t nwords = 0;
	int rc;

	rc = cx_send_cmd(fd, APP_ID_SOS, SOS_CMD_GET_MODE, &cont_id, 1, reply, 1, &nwords);
	if (rc == 0 && nwords >= 1) {
		*out_mode = reply[0];
		return 0;
	}
	return rc < 0 ? rc : -EPROTO;
}

int main(int argc, char **argv)
{
	int nonfatal = 0;
	int force_reset = 0;
	const char *cmd = "recog";
	int argi = 1;
	int fd, rc, attempt;
	uint32_t cur_mode = 0, reply[4] = {0};
	int16_t nwords = 0;
	char mode_str[5];

	while (argi < argc && strncmp(argv[argi], "--", 2) == 0) {
		if (strcmp(argv[argi], "--nonfatal") == 0) {
			nonfatal = 1;
			argi++;
		} else if (strcmp(argv[argi], "--reset") == 0) {
			force_reset = 1;
			argi++;
		} else {
			fprintf(stderr, "Usage: %s [--nonfatal] [--reset] [status|recog|bypass]\n", argv[0]);
			return 2;
		}
	}
	if (argi < argc)
		cmd = argv[argi];

	if (force_reset)
		cx_pulse_reset_gpio4_0();

	fd = open("/dev/i2c-2", O_RDWR | O_CLOEXEC);
	if (fd < 0) {
		fprintf(stderr, "[ct1105-cx20921] open(/dev/i2c-2) failed: %s\n", strerror(errno));
		return nonfatal ? 0 : 1;
	}

	int fw_ok = 0;
	for (attempt = 0; attempt < 2; ++attempt) {
		if (cx_send_cmd(fd, APP_ID_CONT, CONT_CMD_FW_VERSION, NULL, 0, reply, 4, &nwords) == 0 &&
		    nwords >= 4) {
			fw_ok = 1;
			printf("[ct1105-cx20921] CX20921 alive on /dev/i2c-2@0x41 fw=%u.%u.%u.%u\n",
			       reply[0], reply[1], reply[2], reply[3]);
			break;
		}
		if (attempt == 0 && !force_reset) {
			fprintf(stderr, "[ct1105-cx20921] DSP unresponsive on I2C2; pulsing GPIO4_0 reset...\n");
			cx_pulse_reset_gpio4_0();
		}
	}

	rc = cx_get_mode(fd, &cur_mode);
	if (rc == 0) {
		decode_cx_id(cur_mode, mode_str);
		printf("[ct1105-cx20921] current_mode=0x%08x (%s)\n", cur_mode, mode_str);
	}

	if (strcmp(cmd, "status") == 0) {
		close(fd);
		return (fw_ok || rc == 0 || nonfatal) ? 0 : 1;
	}

	uint32_t target = (strcmp(cmd, "bypass") == 0) ? MODE_ZSBW_BYPASS : MODE_ZSN2_RECOG_16K;
	if (rc == 0 && cur_mode == target) {
		decode_cx_id(target, mode_str);
		printf("[ct1105-cx20921] already in target mode %s (0x%08x)\n", mode_str, target);
		close(fd);
		return 0;
	}

	for (attempt = 0; attempt < 3; ++attempt) {
		rc = cx_send_cmd(fd, APP_ID_CONT, CONT_CMD_SET_MODE, &target, 1, NULL, 0, &nwords);
		if (rc == 0) {
			usleep(50000);
			if (cx_get_mode(fd, &cur_mode) == 0 && cur_mode == target) {
				decode_cx_id(cur_mode, mode_str);
				printf("[ct1105-cx20921] switched mode -> 0x%08x (%s)\n", cur_mode, mode_str);
				close(fd);
				return 0;
			}
		}
		fprintf(stderr, "[ct1105-cx20921] mode switch attempt %d failed (rc=%d); resetting GPIO4_0...\n",
			attempt + 1, rc);
		cx_pulse_reset_gpio4_0();
	}

	close(fd);
	return nonfatal ? 0 : 1;
}
