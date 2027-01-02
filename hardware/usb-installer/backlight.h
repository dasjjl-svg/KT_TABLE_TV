/* SPDX-License-Identifier: MIT */
#ifndef CT1105_BACKLIGHT_H
#define CT1105_BACKLIGHT_H
#include <linux/i2c-dev.h>

/*
 * The panel's backlight. CT1105-SB only: the panel controller takes DDC/CI on I2C bus 3, address 0x37,
 * as the TV's own software uses it. Feature 0xe1 is the panel, 0x10 the brightness: 0 is dark, 185 the
 * factory setting. Other boards keep their backlight. It is switched on at every start, because the
 * controller may still have the 0 of a dark screen that lost its power.
 */
static void backlight(int on)
{
	static const uint8_t steps[][2] = { { 0xe1, 1 }, { 0x10, 185 } };
	char model[64];
	int fd;

	if (slurp("/proc/device-tree/model", model, sizeof(model)) < 0 || ct1105_usb_board(model) != CT1105_SB_BOARD)
		return;
	fd = open("/dev/i2c-3", O_RDWR | O_CLOEXEC);
	if (fd < 0)
		return;
	ioctl(fd, I2C_SLAVE, 0x37);
	for (int i = on ? 0 : 1; i < 2; i++) {
		uint8_t m[7] = { 0x51, 0x84, 0x03, steps[i][0], 0, on ? steps[i][1] : 0 };

		m[6] = 0x6e ^ m[0] ^ m[1] ^ m[2] ^ m[3] ^ m[4] ^ m[5];
		if (write(fd, m, 7) != 7)
			say("backlight: %s", strerror(errno));
		usleep(50000);
	}
	close(fd);
}
#endif
