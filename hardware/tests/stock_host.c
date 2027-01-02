// SPDX-License-Identifier: MIT
/*
 * Runs the stock backup and restore of the USB installer on ordinary files.
 *   stock_host backup|check|restore|undo|state EMMC_IMAGE STICK_DIRECTORY
 * STOCK_CUT=N ends the process after N bytes were written, as a power cut would.
 * STOCK_STOP=N ends it when step N of a job begins. STOCK_FLIP=OFFSET lets one byte go wrong that is written there.
 * STOCK_FREE=N is the free space the stick reports.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>

#define MIB (1024u * 1024u)
static char problem[300];
static long long cut = -1, flip = -1;

static int fail(const char *format, ...)
{
	va_list args;

	va_start(args, format);
	vsnprintf(problem, sizeof(problem), format, args);
	va_end(args);
	return -1;
}

static void say(const char *format, ...)
{
	va_list args;

	va_start(args, format);
	vprintf(format, args);
	va_end(args);
	putchar('\n');
}

static void job_start(const char *step, uint64_t total)
{
	printf("step %s %llu\n", step, (unsigned long long)total);
	if (getenv("STOCK_STOP") && getenv("STOCK_STOP")[0] == step[0]) {
		fflush(stdout);
		_exit(9);
	}
}
static void job_add(uint64_t bytes) { (void)bytes; }
static void job_detail(const char *detail) { (void)detail; }

static int full_read(int fd, uint8_t *buf, size_t len, uint64_t offset)
{
	for (size_t got = 0; got < len;) {
		ssize_t r = pread(fd, buf + got, len - got, offset + got);

		if (r <= 0)
			return -1;
		got += r;
	}
	return 0;
}

static int full_write(int fd, const uint8_t *buf, size_t len, uint64_t offset)
{
	size_t now = cut >= 0 && (unsigned long long)cut < len ? (size_t)cut : len;

	for (size_t put = 0; put < now;) {
		ssize_t w = pwrite(fd, buf + put, now - put, offset + put);

		if (w <= 0)
			return -1;
		put += w;
	}
	if (now < len)
		_exit(9);
	if (cut >= 0)
		cut -= len;
	if (flip >= (long long)offset && flip < (long long)(offset + len)) {
		uint8_t wrong = ~buf[flip - offset];

		if (pwrite(fd, &wrong, 1, flip) != 1)
			return -1;
	}
	return 0;
}

static int host_statvfs(const char *path, struct statvfs *v)
{
	int bad = statvfs(path, v);

	if (!bad && getenv("STOCK_FREE")) {
		v->f_frsize = 4096;
		v->f_bavail = strtoull(getenv("STOCK_FREE"), NULL, 10) / 4096;
	}
	return bad;
}
#define statvfs(path, v) host_statvfs(path, v)
/* The cut is the end of this process, not of the machine, so nothing has to reach the disk. */
static int no_fsync(int fd) { (void)fd; return 0; }
#define fsync no_fsync
#include "../usb-installer/stock.h"

int main(int argc, char **argv)
{
	struct stat st;
	int fd, bad;

	if (argc != 4 || (fd = open(argv[2], O_RDWR)) < 0 || fstat(fd, &st))
		return 2;
	if (getenv("STOCK_CUT"))
		cut = atoll(getenv("STOCK_CUT"));
	if (getenv("STOCK_FLIP"))
		flip = atoll(getenv("STOCK_FLIP"));
	if (!strcmp(argv[1], "backup"))
		bad = stock_backup(fd, st.st_size, argv[3], NULL);
	else if (!strcmp(argv[1], "check"))
		bad = stock_check(fd, st.st_size, argv[3]);
	else if (!strcmp(argv[1], "restore"))
		bad = stock_restore(fd, st.st_size, argv[3]);
	else if (!strcmp(argv[1], "undo"))
		bad = stock_undo(fd, argv[3]);
	else
		bad = !stock_only_armed(fd, argv[3]);
	printf("touched %d\n", stock_touched);
	if (bad)
		printf("failed: %s\n", problem);
	return bad ? 1 : 0;
}
