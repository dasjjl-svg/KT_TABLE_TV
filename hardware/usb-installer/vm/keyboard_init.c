// SPDX-License-Identifier: MIT
/*
 * Test only, never on a USB stick: /init of the virtual TV. QEMU has no USB keyboard here, so this
 * makes a uinput keyboard driven by the second serial port, has the screen driver list its modes and
 * then becomes the real installer (/installer), which stays PID 1 and is not changed in any way.
 *
 * Serial commands, one per line:   k<code>  press and release a Linux key code; answers "k<code>"
 *                                  s        answers "s <bytes written to mmcblk0> <bytes written to sda>"
 */
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <fcntl.h>
#include <linux/uinput.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <termios.h>
#include <unistd.h>

static unsigned long long written(const char *disk)
{
	char path[64];
	unsigned long long sectors = 0;
	FILE *f;

	snprintf(path, sizeof(path), "/sys/class/block/%s/stat", disk);
	f = fopen(path, "r");
	if (!f)
		return 0;
	if (fscanf(f, "%*s %*s %*s %*s %*s %*s %llu", &sectors) != 1)
		sectors = 0;
	fclose(f);
	return sectors * 512;
}

static void emit(int fd, int type, int code, int value)
{
	struct input_event ev = { .type = type, .code = code, .value = value };

	if (write(fd, &ev, sizeof(ev)) != sizeof(ev))
		_exit(1);
}

static void serve(int input, int port)
{
	FILE *in = fdopen(port, "r");
	char line[32];

	while (in && fgets(line, sizeof(line), in)) {
		if (line[0] == 'k') {
			for (int down = 1; down >= 0; down--) {
				emit(input, EV_KEY, atoi(line + 1), down);
				emit(input, EV_SYN, SYN_REPORT, 0);
			}
			dprintf(port, "k%d\n", atoi(line + 1));
		} else if (line[0] == 's') {
			dprintf(port, "s %llu %llu\n", written("mmcblk0"), written("sda"));
		}
	}
	_exit(0);
}

/*
 * The installer asks the connector for its modes with room for 32. The kernel answers that from the
 * list of the last probe, and simpledrm has not been probed when nothing else uses it, so probe it once.
 */
static void probe_screen(void)
{
	uint32_t connector = 0;
	struct drm_mode_card_res res = { .connector_id_ptr = (uintptr_t)&connector, .count_connectors = 1 };
	struct drm_mode_get_connector conn = { 0 };
	int fd;

	mknod("/dev/card0", S_IFCHR | 0600, makedev(226, 0));
	fd = open("/dev/card0", O_RDWR);
	unlink("/dev/card0");
	if (fd < 0)
		return;
	if (!ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &res) && connector) {
		conn.connector_id = connector;
		ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, &conn);
	}
	close(fd);
}

int main(void)
{
	struct uinput_setup setup = { .id = { .bustype = BUS_VIRTUAL }, .name = "virtual TV remote" };
	struct termios tio;
	int input, port;

	mkdir("/dev", 0755);
	mknod("/dev/uinput", S_IFCHR | 0600, makedev(10, 223));
	mknod("/dev/ttyAMA1", S_IFCHR | 0600, makedev(204, 65));
	input = open("/dev/uinput", O_WRONLY);
	port = open("/dev/ttyAMA1", O_RDWR | O_NOCTTY);
	if (input < 0 || port < 0) {
		perror("virtual TV keyboard");
	} else {
		tcgetattr(port, &tio);
		cfmakeraw(&tio);
		tcsetattr(port, TCSANOW, &tio);
		ioctl(input, UI_SET_EVBIT, EV_KEY);
		for (int code = 1; code < KEY_MAX; code++)
			ioctl(input, UI_SET_KEYBIT, code);
		if (ioctl(input, UI_DEV_SETUP, &setup) || ioctl(input, UI_DEV_CREATE))
			perror("virtual TV keyboard");
		else if (!fork())
			serve(input, port);
	}
	unlink("/dev/uinput");
	unlink("/dev/ttyAMA1");
	close(input);
	close(port);
	probe_screen();
	execl("/installer", "/init", (char *)NULL);
	perror("/installer");
	return 1;
}
