// SPDX-License-Identifier: MIT
/*
 * Test only: /init of the virtual TV. The first start goes on to the keyboard program of ../../vm, which
 * starts /installer. When run-ha gives up it starts /init --run-failed MESSAGE, which has to reach the real
 * installer. Compiled with -DDIRECT it is /installer itself and hands over to run-ha without any menu.
 */
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	FILE *log;

#ifdef DIRECT
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	while (access("/sys/class/block/sda1", F_OK))
		usleep(200000);
	umount("/sys");
	if (argc == 1)
		execl("/ct1105/run-ha", "run-ha", "sda1", (char *)NULL);
#else
	if (argc == 1)
		execl("/keyboard_init", "/init", (char *)NULL);
	if (!access("/real-installer", F_OK))
		execv("/real-installer", argv);
#endif
	mknod("/dev/kmsg", S_IFCHR | 0600, 1 << 8 | 11);
	log = fopen("/dev/kmsg", "w");
	if (log)
		fprintf(log, "<4>test: %s %s\n", argc > 1 ? argv[1] : "", argc > 2 ? argv[2] : "");
	if (log)
		fclose(log);
	for (;;)
		pause();
}
