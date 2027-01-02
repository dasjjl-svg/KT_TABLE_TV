// SPDX-License-Identifier: MIT
/*
 * Stands in for the installer as /init of the test ramdisk. It leaves the system as installer.c does when it starts
 * a mode (device nodes in /dev, nothing mounted, no open files) and execs run-lineage with the partition's name.
 * Called back with --run-failed it reports the reason and everything that was left behind, then switches off.
 *
 * With /probe in the ramdisk it is /init.real too: it then looks at what Android would get.
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#include "../../digest.h"

static void print_file(const char *path)
{
	char buf[4096];
	int fd = open(path, O_RDONLY);
	ssize_t n;

	printf("TEST %s:\n", path);
	fflush(stdout);
	while (fd >= 0 && (n = read(fd, buf, sizeof(buf))) > 0)
		if (write(1, buf, n) < 0)
			break;
	close(fd);
}

/* Reads each device to its end, then writes over the place where two parts of userdata meet. */
static void probe(uint64_t seam)
{
	static uint8_t buf[1 << 20];
	char path[64], text[32], hex[65];
	int fd;

	print_file("/proc/mounts");
	print_file("/system/etc/fstab.bigfish");
	print_file("/odm/etc/fstab.bigfish");
	for (int i = 0; i < 32; i++) {
		unsigned major_no, minor_no;
		uint64_t bytes = 0;
		struct sha c;
		ssize_t n;
		int readonly = 0;

		snprintf(path, sizeof(path), "/sys/class/block/dm-%d/dev", i);
		fd = open(path, O_RDONLY);
		if (fd < 0)
			break;
		n = read(fd, text, sizeof(text) - 1);
		close(fd);
		if (n <= 0 || sscanf(text, "%u:%u", &major_no, &minor_no) != 2)
			break;
		snprintf(path, sizeof(path), "/dev/dm-%d", i);
		mknod(path, S_IFBLK | 0600, makedev(major_no, minor_no));
		fd = open(path, O_RDONLY);
		ioctl(fd, BLKROGET, &readonly);
		ioctl(fd, BLKGETSIZE64, &bytes);
		printf("TEST dm-%d %llu %s", i, (unsigned long long)bytes, readonly ? "ro" : "rw");
		if (readonly) {
			sha_init(&c);
			while ((n = read(fd, buf, sizeof(buf))) > 0)
				sha_update(&c, buf, n);
			sha_final(&c, hex);
			printf(" %s", n ? strerror(errno) : hex);
			close(fd);
			fd = open(path, O_RDWR);
			printf(" %s", fd < 0 ? "locked" : pwrite(fd, buf, 4096, 0) == 4096 && !fsync(fd) ? "WRITTEN" : "locked");
		} else if (bytes > seam) {
			close(fd);
			fd = open(path, O_RDWR);
			for (unsigned k = 0; k < sizeof(buf); k++)
				buf[k] = k / 4096 + k * 7;
			printf(" %s", pwrite(fd, buf, sizeof(buf), seam - sizeof(buf) / 2) == sizeof(buf) && !fsync(fd) ? "seam" : "FAILED");
		}
		putchar('\n');
		fflush(stdout);
		if (fd >= 0)
			close(fd);
	}
	printf("TEST end\n");
	fflush(stdout);
	sleep(1);
	reboot(RB_POWER_OFF);
}

int main(int argc, char **argv)
{
	char part[16] = "sda1", path[64], text[32] = "";
	unsigned major_no, minor_no;
	int fd;

	mkdir("/proc", 0755);
	mkdir("/sys", 0755);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	if (!access("/probe", F_OK) && !access("/odm/etc/fstab.bigfish", F_OK))
		probe(4290772992);
	if (argc == 3 && !strcmp(argv[1], "--run-failed")) {
		DIR *d = opendir("/sys/class/block");
		struct dirent *e;

		sleep(1);
		printf("\nTEST run-failed: %s\n", argv[2]);
		print_file("/proc/mounts");
		while ((e = readdir(d))) {
			if (!strncmp(e->d_name, "dm-", 3))
				printf("TEST left: %s\n", e->d_name);
			snprintf(path, sizeof(path), "/sys/class/block/%.20s/loop/backing_file", e->d_name);
			if (!access(path, F_OK))
				printf("TEST left: %s\n", e->d_name);
		}
		printf("TEST end\n");
		fflush(stdout);
		sleep(1);
		reboot(RB_POWER_OFF);
	}
	snprintf(path, sizeof(path), "/sys/class/block/%s/dev", part);
	for (int i = 0; i < 300 && access(path, F_OK); i++)
		usleep(100000);
	fd = open(path, O_RDONLY);
	if (fd >= 0 && read(fd, text, sizeof(text) - 1) > 0 && sscanf(text, "%u:%u", &major_no, &minor_no) == 2)
		mknod("/dev/sda1", S_IFBLK | 0600, makedev(major_no, minor_no));
	close(fd);
	printf("\nTEST hand-over of %s (%s)\n", part, (text[strcspn(text, "\n")] = 0, text));
	fflush(stdout);
	umount("/proc");
	umount("/sys");
	execl("/ct1105/run-lineage", "run-lineage", part, (char *)NULL);
	execl("/init", "/init", "--run-failed", "exec", (char *)NULL);
	return 1;
}
