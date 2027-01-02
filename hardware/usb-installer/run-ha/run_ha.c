// SPDX-License-Identifier: MIT
/*
 * run-ha: the TV as a small Home Assistant server that runs from the USB stick.
 *
 * The installer (/init of the same ramdisk) becomes this program: run-ha PARTITION, for example sda1, as
 * PID 1, with /usb, /proc and /sys unmounted and the driver of the TV's own storage taken off. run-ha
 * mounts the image that the PC tool made from the official container image, starts Home Assistant in it
 * and stays as its supervisor: network address, clock, restarts, log, screen and a clean end.
 *
 * On the stick, in ct1105-ha (see tools/usb-oneclick/hausb):
 *   rootfs.img           EROFS, read-only: the files of the container image
 *   data.000 [data.001]  ext4: everything that is written. In it:
 *     config media       /config and /media of Home Assistant
 *     overlay/ID         changes to the image itself, for example packages that Home Assistant adds. They
 *                        belong to one image and go with it, as with a container.
 *     tmp log state      /tmp (emptied at every start), log of Home Assistant, our own small files
 *   ha.txt               version and sizes
 *
 * If it can not start, it lets go of everything and becomes /init --run-failed MESSAGE again.
 * Home Assistant is the only thing here that answers on the network.
 */
#define _GNU_SOURCE
#include "../usb_model.h"
#include "net.h"
#include "policy.h"
#include <arpa/inet.h>
#include <dirent.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/capability.h>
#include <linux/dm-ioctl.h>
#include <linux/filter.h>
#include <linux/fs.h>
#include <linux/if_packet.h>
#include <linux/input.h>
#include <linux/loop.h>
#include <linux/route.h>
#include <net/ethernet.h>
#include <net/if.h>
#include <net/if_arp.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/reboot.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/swap.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/timex.h>
#include <time.h>
#include <unistd.h>

#include "screen.h"
#include "../backlight.h"
#include "../fat_mark.h"

#ifndef TOP
#define TOP "/ha"
#endif
#define STICK TOP "/stick"
#define LOWER TOP "/lower"
#define DATA TOP "/data"
#define ROOT TOP "/root"
#define GROUP TOP "/group"
#define DEV TOP "/dev"			/* the /dev of Home Assistant, which itself can not change it */
#define ETC TOP "/etc"			/* resolv.conf, hosts and hostname for Home Assistant, in memory */
#define OURS "/ct1105-ha/"
#define MODULES "/ct1105/modules/"
#define PORT 8123

#define EARLIEST 1796083200ll		/* 2026-12-01: no clock that says less is right */
#define CLOCK_PATIENCE 180		/* seconds with a network but no time server before we start anyway */
#define NET_PATIENCE 600		/* seconds without a network before we start anyway */
#define STOP_PATIENCE 240		/* Home Assistant may take this long to save its database */
#define BLANK_AFTER 300
#define LOG_BYTES (2 << 20)		/* twice: ha.log and ha.log.1 */

static void say(const char *format, ...)
{
	char line[512];
	va_list args;
	int n = snprintf(line, sizeof(line), "<4>ct1105-ha: ");

	va_start(args, format);
	n += vsnprintf(line + n, sizeof(line) - n - 1, format, args);
	va_end(args);
	if (n > (int)sizeof(line) - 2)
		n = sizeof(line) - 2;
	line[n++] = '\n';
	int fd = open("/dev/kmsg", O_WRONLY | O_APPEND | O_CLOEXEC);
	if (fd >= 0) {
		if (write(fd, line, n) < 0) { }
		close(fd);
	}
}

/* Seconds since the TV was switched on. */
static long long now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_BOOTTIME, &t);
	return t.tv_sec;
}

static int spew(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY | O_CLOEXEC), bad;

	if (fd < 0)
		return -1;
	bad = write(fd, text, strlen(text)) < 0;
	close(fd);
	return bad ? -1 : 0;
}

/* A small file of our own: whole or not there. */
static void keep(const char *path, const char *text)
{
	char part[PATH_MAX];
	int fd;

	snprintf(part, sizeof(part), "%s.new", path);
	fd = open(part, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	if (fd < 0)
		return;
	if (write(fd, text, strlen(text)) == (ssize_t)strlen(text) && !fsync(fd))
		rename(part, path);
	close(fd);
}

static struct ha_info info;
static char part[32];			/* the stick, for example sda1 */
static int data_flaws;			/* ext4 has noted errors in itself */
static int data_stopped;		/* ext4 refuses everything since an error in this run */

/* ---- storage ---- */
static char problem[200];		/* for the person; the first one counts */
static char mounted[32][64];
static int mounted_count;

static int trouble(const char *text, int error)
{
	if (!problem[0])
		snprintf(problem, sizeof(problem), "%s", text);
	say("%s: %s", text, strerror(error));
	return -1;
}

static int put_on(const char *what, const char *where, const char *type, unsigned long flags, const char *options)
{
	mkdir(where, 0755);
	if (mounted_count == (int)(sizeof(mounted) / sizeof(*mounted)) || mount(what, where, type, flags, options))
		return -1;
	snprintf(mounted[mounted_count++], sizeof(mounted[0]), "%s", where);
	return 0;
}

static int loop_open(const char *file, int read_only, dev_t *device)
{
	struct loop_config config = { 0 };
	char path[32];
	struct stat st;
	int control = open("/dev/loop-control", O_RDWR | O_CLOEXEC), number, fd;

	if (control < 0)
		return -1;
	number = ioctl(control, LOOP_CTL_GET_FREE);
	close(control);
	if (number < 0)
		return -1;
	config.fd = open(file, (read_only ? O_RDONLY : O_RDWR) | O_CLOEXEC);
	if ((int)config.fd < 0)
		return -1;
	/* Direct: the pages are cached once, in the file system inside, and its flushes reach the stick. */
	config.info.lo_flags = LO_FLAGS_AUTOCLEAR | LO_FLAGS_DIRECT_IO | (read_only ? LO_FLAGS_READ_ONLY : 0);
	refresh_nodes();
	snprintf(path, sizeof(path), "/dev/loop%d", number);
	fd = open(path, (read_only ? O_RDONLY : O_RDWR) | O_CLOEXEC);
	if (fd >= 0 && (ioctl(fd, LOOP_CONFIGURE, &config) || fstat(fd, &st))) {
		int error = errno;

		close(fd);
		errno = error;
		fd = -1;
	}
	close(config.fd);
	if (fd >= 0)
		*device = st.st_rdev;
	return fd;
}

/* ---- two parts as one disk ---- */
static int dm_call(unsigned long request, uint32_t flags, const dev_t *devices, const long long *bytes)
{
	union {
		struct dm_ioctl head;
		char room[1024];
	} call = { .head = { .version = { 4, 0, 0 }, .data_size = sizeof(call), .data_start = sizeof(struct dm_ioctl),
			     .flags = flags, .name = "ct1105-ha" } };
	int fd = open("/dev/mapper/control", O_RDWR | O_CLOEXEC), result;
	uint64_t start = 0;
	char *at = call.room + sizeof(struct dm_ioctl);

	if (fd < 0)
		return -1;
	for (int i = 0; devices && i < 2; i++) {
		struct dm_target_spec spec = { .sector_start = start, .length = bytes[i] / 512, .next = 128, .target_type = "linear" };

		memcpy(at, &spec, sizeof(spec));
		snprintf(at + sizeof(spec), 128 - sizeof(spec), "%u:%u 0", major(devices[i]), minor(devices[i]));
		start += spec.length;
		at += 128;
		call.head.target_count++;
	}
	result = ioctl(fd, request, &call);
	close(fd);
	return result < 0 ? -1 : (int)minor(call.head.dev);
}

static int remove_tree(int at, const char *name)
{
	struct stat st;
	struct dirent *e;
	DIR *d;
	int fd, bad = 0;

	if (fstatat(at, name, &st, AT_SYMLINK_NOFOLLOW))
		return errno == ENOENT ? 0 : -1;
	if (!S_ISDIR(st.st_mode))
		return unlinkat(at, name, 0);
	fd = openat(at, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
	if (fd < 0 || !(d = fdopendir(fd)))
		return -1;
	while ((e = readdir(d)))
		if (strcmp(e->d_name, ".") && strcmp(e->d_name, ".."))
			bad |= remove_tree(dirfd(d), e->d_name);
	closedir(d);
	return bad | unlinkat(at, name, AT_REMOVEDIR);
}

static int data_mount(void)
{
	static const char *names[] = { STICK OURS "data.000", STICK OURS "data.001" };
	char source[32];
	uint8_t super[1024];
	dev_t devices[2];
	struct stat st;
	int loops[2] = { -1, -1 }, fd, minor_no = 0;

	for (int i = 0; i < info.parts; i++) {
		if (stat(names[i], &st) || st.st_size != info.data[i]) {
			trouble("USB의 데이터 파일이 없거나 크기가 다릅니다", ENOENT);
			goto out;
		}
		loops[i] = loop_open(names[i], 0, &devices[i]);
		if (loops[i] < 0) {
			trouble("USB의 데이터 파일을 열지 못했습니다", errno);
			goto out;
		}
	}
	if (info.parts == 2) {
		if (dm_call(DM_DEV_CREATE, 0, NULL, NULL) < 0 || dm_call(DM_TABLE_LOAD, 0, devices, info.data) < 0 ||
		    (minor_no = dm_call(DM_DEV_SUSPEND, 0, NULL, NULL)) < 0) {
			trouble("데이터 파일 두 개를 잇지 못했습니다", errno);
			goto out;
		}
		refresh_nodes();
		snprintf(source, sizeof(source), "/dev/dm-%d", minor_no);
	} else {
		snprintf(source, sizeof(source), "/dev/loop%u", minor(devices[0]));
	}
	/* Bit 1 of s_state: the kernel has met a contradiction earlier. Only e2fsck on a PC clears it. */
	fd = open(source, O_RDONLY | O_CLOEXEC);
	if (fd >= 0 && pread(fd, super, sizeof(super), 1024) == sizeof(super))
		data_flaws = super[58] & 2;
	close(fd);
	/* After a power cut this replays the journal, which makes the file system whole again. */
	if (put_on(source, DATA, "ext4", MS_NOATIME | MS_NODEV | MS_NOSUID, "errors=remount-ro,commit=30"))
		trouble("데이터 공간을 열지 못했습니다. USB를 PC에서 확인하세요", errno);
out:
	for (int i = 0; i < 2; i++)
		if (loops[i] >= 0)
			close(loops[i]);	/* a mount holds them now, or nobody */
	return problem[0] ? -1 : 0;
}

/* Changes to the image belong to one image: others are from before an update. */
static int overlay_mount(void)
{
	char id[17], options[256], path[96];
	struct dirent *e;
	DIR *d;

	snprintf(id, sizeof(id), "%.16s", info.image);
	mkdir(DATA "/overlay", 0755);
	d = opendir(DATA "/overlay");
	while (d && (e = readdir(d)))
		if (strcmp(e->d_name, ".") && strcmp(e->d_name, "..") && strcmp(e->d_name, id)) {
			say("another image: removing the changes to the old one");
			remove_tree(dirfd(d), e->d_name);
		}
	if (d)
		closedir(d);
	snprintf(path, sizeof(path), DATA "/overlay/%s", id);
	mkdir(path, 0755);
	strcat(path, "/up");
	mkdir(path, 0755);
	snprintf(path, sizeof(path), DATA "/overlay/%s/work", id);
	mkdir(path, 0755);
	snprintf(options, sizeof(options), "lowerdir=" LOWER ",upperdir=" DATA "/overlay/%s/up,workdir=" DATA "/overlay/%s/work", id, id);
	if (put_on("overlay", ROOT, "overlay", MS_NODEV | MS_NOATIME, options))
		return trouble("Home Assistant 파일을 겹쳐 열지 못했습니다", errno);
	return 0;
}

static int bind_on(const char *from, const char *to, int read_only)
{
	if (put_on(from, to, NULL, MS_BIND, NULL))
		return -1;
	return read_only ? mount(NULL, to, NULL, MS_REMOUNT | MS_BIND | MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) : 0;
}

static void touch(const char *path)
{
	close(open(path, O_WRONLY | O_CREAT | O_CLOEXEC, 0644));
}

/*
 * What a container gets from its runtime: /proc, /sys, /dev and /run, and our folders. Home Assistant is
 * root inside ROOT and may put links there, so nothing of ours is written below ROOT once it runs.
 */
static int system_mount(void)
{
	static const struct { const char *name; mode_t mode; int major, minor; } nodes[] = {
		{ "null", 0666, 1, 3 }, { "zero", 0666, 1, 5 }, { "full", 0666, 1, 7 }, { "random", 0666, 1, 8 },
		{ "urandom", 0666, 1, 9 }, { "tty", 0666, 5, 0 },
	};
	static const char *links[][2] = { { "pts/ptmx", "ptmx" }, { "/proc/self/fd", "fd" }, { "/proc/self/fd/0", "stdin" },
		{ "/proc/self/fd/1", "stdout" }, { "/proc/self/fd/2", "stderr" } };
	static const char *folders[] = { "config", "media", "tmp", "log", "state" };
	static const char *files[][2] = { { "resolv.conf", "" }, { "hostname", "ct1105-ha\n" },
		{ "hosts", "127.0.0.1\tlocalhost\n::1\tlocalhost ip6-localhost ip6-loopback\n127.0.1.1\tct1105-ha\n" } };
	struct stat st;
	char path[96], target[96];

	remove_tree(AT_FDCWD, DATA "/tmp");
	for (unsigned i = 0; i < sizeof(folders) / sizeof(*folders); i++) {
		snprintf(path, sizeof(path), DATA "/%s", folders[i]);
		mkdir(path, 0755);
		snprintf(target, sizeof(target), ROOT "/%s", folders[i]);
		if (i < 3 && bind_on(path, target, 0))
			return -1;
	}
	chmod(DATA "/tmp", 01777);
	if (put_on("proc", ROOT "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) ||
	    bind_on(ROOT "/proc/sys", ROOT "/proc/sys", 1) || bind_on(ROOT "/proc/sysrq-trigger", ROOT "/proc/sysrq-trigger", 1) ||
	    /* These take writes from any process of user 0, and the PCI registers reach all of the TV. */
	    bind_on(ROOT "/proc/bus", ROOT "/proc/bus", 1) || bind_on(ROOT "/proc/irq", ROOT "/proc/irq", 1) ||
	    bind_on(ROOT "/proc/fs", ROOT "/proc/fs", 1) || bind_on("/sys", ROOT "/sys", 1) ||
	    put_on("tmpfs", ROOT "/run", "tmpfs", MS_NOSUID | MS_NODEV, "mode=0755,size=32m") ||
	    put_on("tmpfs", DEV, "tmpfs", MS_NOSUID | MS_NOEXEC, "mode=0755,size=1m"))
		return -1;
	umask(0);
	for (unsigned i = 0; i < sizeof(nodes) / sizeof(*nodes); i++) {
		snprintf(path, sizeof(path), DEV "/%s", nodes[i].name);
		if (mknod(path, S_IFCHR | nodes[i].mode, makedev(nodes[i].major, nodes[i].minor)))
			return -1;
	}
	umask(022);
	for (unsigned i = 0; i < sizeof(links) / sizeof(*links); i++) {
		snprintf(path, sizeof(path), DEV "/%s", links[i][1]);
		if (symlink(links[i][0], path)) { }
	}
	mkdir(DEV "/pts", 0755);
	mkdir(DEV "/shm", 0755);
	if (put_on(DEV, ROOT "/dev", NULL, MS_BIND, NULL) ||
	    mount(NULL, ROOT "/dev", NULL, MS_REMOUNT | MS_BIND | MS_RDONLY | MS_NOSUID | MS_NOEXEC, NULL) ||
	    put_on("devpts", ROOT "/dev/pts", "devpts", MS_NOSUID | MS_NOEXEC, "newinstance,ptmxmode=0666,mode=0620,gid=5") ||
	    put_on("tmpfs", ROOT "/dev/shm", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, "mode=1777,size=64m"))
		return -1;
	/* Home Assistant looks for this file to know that it runs in a container. */
	touch(ROOT "/run/.containerenv");
	mkdir(ETC, 0755);
	for (unsigned i = 0; i < sizeof(files) / sizeof(*files); i++) {
		snprintf(path, sizeof(path), ETC "/%s", files[i][0]);
		snprintf(target, sizeof(target), ROOT "/etc/%s", files[i][0]);
		touch(path);
		spew(path, files[i][1]);
		if (!lstat(target, &st) && !S_ISREG(st.st_mode))
			unlink(target);
		touch(target);
		if (bind_on(path, target, 1))
			return -1;
	}
	return 0;
}

static int stick_mount(void)
{
	char source[40], text[700];
	dev_t device;
	struct stat st;
	int fd, old;

	snprintf(source, sizeof(source), "/dev/%s", part);
	mkdir(TOP, 0755);
	old = fat_mark(source, 0);
	if (put_on(source, STICK, "vfat", MS_NOATIME | MS_NODEV | MS_NOSUID | MS_NOEXEC, "utf8=1"))
		return trouble("USB를 열지 못했습니다", errno);
	if (!old && fat_mark(source, 1))
		say("%s keeps its in-use mark", part);
	if (slurp(STICK OURS "ha.txt", text, sizeof(text)) < 0 || ha_info_parse(text, &info))
		return trouble("USB의 Home Assistant 파일이 완성되지 않았습니다. PC에서 다시 만드세요", EINVAL);
	if (stat(STICK OURS "rootfs.img", &st) || st.st_size != info.root)
		return trouble("USB의 rootfs.img가 없거나 크기가 다릅니다", ENOENT);
	fd = loop_open(STICK OURS "rootfs.img", 1, &device);
	if (fd < 0)
		return trouble("USB의 rootfs.img를 열지 못했습니다", errno);
	snprintf(source, sizeof(source), "/dev/loop%u", minor(device));
	if (put_on(source, LOWER, "erofs", MS_RDONLY | MS_NODEV, NULL))
		trouble("USB의 rootfs.img가 손상됐습니다. PC에서 다시 만드세요", errno);
	close(fd);
	return problem[0] ? -1 : 0;
}

/* In reverse order. A loop device lets go of its file a moment after the last user. */
static int let_go(void)
{
	int left = 0;

	while (mounted_count) {
		const char *where = mounted[--mounted_count];
		int tries = 0;

		/* The two joined data files hold the stick, also when the file system on them could not be mounted. */
		if (!strcmp(where, STICK) && info.parts == 2)
			dm_call(DM_DEV_REMOVE, 0, NULL, NULL);
		while (umount(where) && errno == EBUSY && tries++ < 50)
			usleep(100000);
		if (tries > 50) {
			say("%s is still in use", where);
			mount(NULL, where, NULL, MS_REMOUNT | MS_RDONLY, NULL);
			umount2(where, MNT_DETACH);
			left++;
		}
	}
	sync();
	return left;
}

/* ---- memory: compressed swap in RAM, nothing on the stick ---- */
static void zram_start(void)
{
	static union { char page[4096]; uint32_t word[1024]; } head;
	char text[256], *total;
	long long bytes;
	int fd;

	if (slurp("/proc/meminfo", text, sizeof(text)) < 0 || !(total = strstr(text, "MemTotal:")))
		return;
	bytes = atoll(total + 9) * 1024 / 2 / 4096 * 4096;
	snprintf(text, sizeof(text), "%lld", bytes);
	if (spew("/sys/block/zram0/disksize", text))
		return;
	refresh_nodes();
	head.word[256] = 1;			/* what mkswap writes: version, last page, mark */
	head.word[257] = bytes / 4096 - 1;
	memcpy(head.page + 4086, "SWAPSPACE2", 10);
	fd = open("/dev/zram0", O_WRONLY | O_CLOEXEC);
	if (fd < 0)
		return;
	if (write(fd, &head, 4096) != 4096 || fsync(fd) || swapon("/dev/zram0", 0))
		say("no compressed swap: %s", strerror(errno));
	close(fd);
}

/* Drivers for USB radio sticks (Zigbee, Z-Wave, Thread). They fit one kernel; without them all else works. */
static void modules_load(void)
{
	static const char *names[] = { "usbserial", "cp210x", "ch341", "ftdi_sio", "cdc-acm" };
	char path[64];

	for (unsigned i = 0; i < sizeof(names) / sizeof(*names); i++) {
		snprintf(path, sizeof(path), MODULES "%s.ko", names[i]);
		int fd = open(path, O_RDONLY | O_CLOEXEC);

		if (fd < 0)
			continue;
		if (syscall(SYS_finit_module, fd, "", 0) && errno != EEXIST)
			say("module %s: %s", names[i], strerror(errno));
		close(fd);
	}
}

/* ---- USB radio sticks: nodes, and the lasting names that udev would give ---- */
static void clean_name(char *s)
{
	char *to = s;

	for (; *s; s++) {
		char c = *s;

		if (c == '\n')
			break;
		if (!strchr("#+-.:=@_/", c) && !(c >= '0' && c <= '9') && !(c >= 'a' && c <= 'z') && !(c >= 'A' && c <= 'Z'))
			c = '_';
		*to++ = c == '/' ? '_' : c;
	}
	*to = 0;
}

static int attribute(const char *folder, const char *name, char *out, size_t size)
{
	char path[PATH_MAX + 64];

	snprintf(path, sizeof(path), "%s/%s", folder, name);
	if (slurp(path, out, size) <= 0)
		return -1;
	clean_name(out);
	return out[0] ? 0 : -1;
}

static void serial_link(const char *tty)
{
	char path[128], folder[PATH_MAX], number[16] = "", port[16] = "", vendor[64], model[64], serial[64], link[400], target[80];
	char *slash;

	snprintf(path, sizeof(path), "/sys/class/tty/%s/device", tty);
	if (!realpath(path, folder))
		return;
	snprintf(path, sizeof(path), "/sys/class/tty/%s/device/port_number", tty);
	if (slurp(path, port, sizeof(port)) > 0)
		clean_name(port);
	/* Up to the interface, then to the device that holds it. */
	while (attribute(folder, "bInterfaceNumber", number, sizeof(number))) {
		slash = strrchr(folder, '/');
		if (!slash || slash == folder)
			return;
		*slash = 0;
	}
	slash = strrchr(folder, '/');
	*slash = 0;
	if (attribute(folder, "manufacturer", vendor, sizeof(vendor)) && attribute(folder, "idVendor", vendor, sizeof(vendor)))
		return;
	if (attribute(folder, "product", model, sizeof(model)) && attribute(folder, "idProduct", model, sizeof(model)))
		return;
	int have = !attribute(folder, "serial", serial, sizeof(serial));
	snprintf(link, sizeof(link), DEV "/serial/by-id/usb-%s_%s%s%s-if%s%s%s", vendor, model, have ? "_" : "", have ? serial : "",
		 number, port[0] ? "-port" : "", port);
	snprintf(target, sizeof(target), "../../%s", tty);
	if (symlink(target, link)) { }
}

static void serial_scan(void)
{
	static char known[16][16];
	char path[96], text[32];
	struct dirent *e;
	unsigned major_no, minor_no;
	DIR *d;

	mkdir(DEV "/serial", 0755);
	mkdir(DEV "/serial/by-id", 0755);
	for (int i = 0; i < 16; i++) {			/* pulled out */
		snprintf(path, sizeof(path), "/sys/class/tty/%s", known[i]);
		if (!known[i][0] || !access(path, F_OK))
			continue;
		snprintf(path, sizeof(path), DEV "/%s", known[i]);
		unlink(path);
		known[i][0] = 0;
		remove_tree(AT_FDCWD, DEV "/serial/by-id");
		mkdir(DEV "/serial/by-id", 0755);
		for (int j = 0; j < 16; j++)
			if (known[j][0])
				serial_link(known[j]);
	}
	d = opendir("/sys/class/tty");
	while (d && (e = readdir(d))) {
		int slot = -1, seen = 0;

		if ((strncmp(e->d_name, "ttyUSB", 6) && strncmp(e->d_name, "ttyACM", 6)) || strlen(e->d_name) > 15)
			continue;
		for (int i = 0; i < 16; i++) {
			seen |= !strcmp(known[i], e->d_name);
			if (!known[i][0])
				slot = i;
		}
		snprintf(path, sizeof(path), "/sys/class/tty/%s/dev", e->d_name);
		if (seen || slot < 0 || slurp(path, text, sizeof(text)) < 0 || sscanf(text, "%u:%u", &major_no, &minor_no) != 2)
			continue;
		snprintf(path, sizeof(path), DEV "/%s", e->d_name);
		if (mknod(path, S_IFCHR | 0660, makedev(major_no, minor_no)) && errno != EEXIST)
			continue;
		snprintf(known[slot], sizeof(known[0]), "%s", e->d_name);
		serial_link(e->d_name);
		say("serial device %s", e->d_name);
	}
	if (d)
		closedir(d);
}

/* ---- network: one wired interface, DHCP ---- */
enum { D_OFF, D_REBOOT, D_DISCOVER, D_REQUEST, D_BOUND, D_RENEW, D_REBIND };
static struct {
	char name[IFNAMSIZ];
	int index, cable, state, raw, port, tries;
	uint8_t mac[6];
	uint32_t xid, last;		/* last: the address of the previous time, asked for again */
	long long began, next, bound;	/* next: when to send again */
	struct lease offer, lease;	/* lease.ip is 0 without an address */
	long long since;		/* when the network became usable, 0 if it is not */
} net = { .raw = -1, .port = -1 };

static int request_if(unsigned long request, struct ifreq *r)
{
	int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0), result;

	snprintf(r->ifr_name, sizeof(r->ifr_name), "%s", net.name);
	result = ioctl(fd, request, r);
	close(fd);
	return result;
}

static void link_up(const char *name, int up)
{
	struct ifreq r = { 0 };
	int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);

	snprintf(r.ifr_name, sizeof(r.ifr_name), "%s", name);
	if (!ioctl(fd, SIOCGIFFLAGS, &r)) {
		r.ifr_flags = up ? r.ifr_flags | IFF_UP : r.ifr_flags & ~IFF_UP;
		ioctl(fd, SIOCSIFFLAGS, &r);
	}
	close(fd);
}

static int net_number(const char *name, const char *file)
{
	char path[96], text[24];

	snprintf(path, sizeof(path), "/sys/class/net/%s/%s", name, file);
	return slurp(path, text, sizeof(text)) > 0 ? atoi(text) : -1;
}

/*
 * The TV's own port has no address of its own in the device tree: the driver invents one at every start,
 * and the router would hand out another IP address each time. So one invented address is kept. Adapters
 * with an address of their own keep it.
 */
static void stable_mac(const char *name)
{
	char text[32];
	unsigned b[3];
	uint8_t r[3];
	struct ifreq req = { 0 };
	int fd;

	if (net_number(name, "addr_assign_type") <= 0)
		return;
	if (slurp(DATA "/state/mac", text, sizeof(text)) < 0 || sscanf(text, "02:11:05:%2x:%2x:%2x", &b[0], &b[1], &b[2]) != 3) {
		if (getrandom(r, 3, 0) != 3)
			return;
		for (int i = 0; i < 3; i++)
			b[i] = r[i];
		snprintf(text, sizeof(text), "02:11:05:%02x:%02x:%02x\n", b[0], b[1], b[2]);
		keep(DATA "/state/mac", text);
	}
	link_up(name, 0);
	snprintf(req.ifr_name, sizeof(req.ifr_name), "%s", name);
	req.ifr_hwaddr.sa_family = ARPHRD_ETHER;
	memcpy(req.ifr_hwaddr.sa_data, (uint8_t[]){ 2, 0x11, 5, b[0], b[1], b[2] }, 6);
	fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (ioctl(fd, SIOCSIFHWADDR, &req))
		say("%s: keeping the address of the driver: %s", name, strerror(errno));
	close(fd);
}

static void net_enter(int state);

/* Takes the wired interface that has a cable; eth0 if none has. */
static void net_choose(void)
{
	static struct { char name[IFNAMSIZ]; int index; } ready[8];
	char path[96], best[IFNAMSIZ] = "";
	struct ifreq r = { 0 };
	struct dirent *e;
	DIR *d;

	/* An adapter that was pulled out comes back under the same name, switched off and with a new number. */
	for (int i = 0; i < 8; i++)
		if (ready[i].name[0] && net_number(ready[i].name, "ifindex") != ready[i].index)
			ready[i].name[0] = 0;
	if (net.name[0] && net_number(net.name, "ifindex") != net.index) {
		say("network port %s is gone", net.name);
		net_enter(D_OFF);
		memset(&net.lease, 0, sizeof(net.lease));
		net.since = net.cable = net.name[0] = 0;
	}
	d = opendir("/sys/class/net");
	while (d && (e = readdir(d))) {
		int known = 0;

		if (e->d_name[0] == '.' || strlen(e->d_name) >= IFNAMSIZ || net_number(e->d_name, "type") != ARPHRD_ETHER)
			continue;
		snprintf(path, sizeof(path), "/sys/class/net/%s/phy80211", e->d_name);
		if (!access(path, F_OK))
			continue;	/* Wi-Fi */
		snprintf(path, sizeof(path), "/sys/class/net/%s/device", e->d_name);
		if (access(path, F_OK) && strncmp(e->d_name, "eth", 3))
			continue;	/* not a real one */
		snprintf(path, sizeof(path), "/proc/sys/net/ipv6/conf/%s/accept_ra", e->d_name);
		spew(path, "0");
		for (int i = 0; i < 8; i++)
			known |= !strcmp(ready[i].name, e->d_name);
		for (int i = 0; i < 8 && !known; i++)
			if (!ready[i].name[0]) {
				snprintf(ready[i].name, IFNAMSIZ, "%s", e->d_name);
				ready[i].index = net_number(e->d_name, "ifindex");
				stable_mac(e->d_name);
				link_up(e->d_name, 1);
				known = 1;
			}
		int cable = net_number(e->d_name, "carrier") == 1;

		if (!best[0] || (cable && net_number(best, "carrier") != 1) ||
		    (!strcmp(e->d_name, "eth0") && cable == (net_number(best, "carrier") == 1)))
			snprintf(best, sizeof(best), "%s", e->d_name);
	}
	if (d)
		closedir(d);
	if (!best[0] || !strcmp(best, net.name) || (net.name[0] && net_number(net.name, "carrier") == 1))
		return;
	if (net.lease.ip) {		/* moved to another port */
		r.ifr_addr.sa_family = AF_INET;
		request_if(SIOCSIFADDR, &r);
		net.last = net.lease.ip;
		net.lease.ip = 0;
	}
	net_enter(D_OFF);		/* the sockets belong to the old port */
	net.since = 0;
	snprintf(net.name, sizeof(net.name), "%s", best);
	net.index = net_number(best, "ifindex");
	net.cable = 0;
	memset(&r, 0, sizeof(r));
	if (!request_if(SIOCGIFHWADDR, &r))
		memcpy(net.mac, r.ifr_hwaddr.sa_data, 6);
	say("network port %s", best);
}

static void net_close(void)
{
	if (net.raw >= 0)
		close(net.raw);
	if (net.port >= 0)
		close(net.port);
	net.raw = net.port = -1;
}

static void net_open(void)
{
	/* IPv4, UDP, to port 68. Home Assistant's own traffic does not wake us. */
	static struct sock_filter code[] = {
		BPF_STMT(BPF_LD | BPF_B | BPF_ABS, 9), BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 17, 0, 4),
		BPF_STMT(BPF_LDX | BPF_B | BPF_MSH, 0), BPF_STMT(BPF_LD | BPF_H | BPF_IND, 2),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 68, 0, 1), BPF_STMT(BPF_RET | BPF_K, 0xffff), BPF_STMT(BPF_RET | BPF_K, 0),
	};
	struct sock_fprog filter = { sizeof(code) / sizeof(*code), code };
	struct sockaddr_ll ll = { .sll_family = AF_PACKET, .sll_protocol = htons(ETH_P_IP), .sll_ifindex = net.index };
	struct sockaddr_in in = { .sin_family = AF_INET, .sin_port = htons(68) };
	int on = 1;

	net_close();
	net.raw = socket(AF_PACKET, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	setsockopt(net.raw, SOL_SOCKET, SO_ATTACH_FILTER, &filter, sizeof(filter));
	if (bind(net.raw, (struct sockaddr *)&ll, sizeof(ll)))
		say("packet socket: %s", strerror(errno));
	/* For the renewal, which goes to the server alone; answers are still read from the packet socket. */
	net.port = socket(AF_INET, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	setsockopt(net.port, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
	setsockopt(net.port, SOL_SOCKET, SO_BINDTODEVICE, net.name, strlen(net.name) + 1);
	if (bind(net.port, (struct sockaddr *)&in, sizeof(in)))
		say("port 68: %s", strerror(errno));
}

static void net_enter(int state)
{
	if (state != net.state)
		say("DHCP: %s", (const char *[]){ "off", "asking for the last address", "looking for a server", "asking for an address",
						  "address received", "renewing", "renewing with any server" }[state]);
	net.state = state;
	net.tries = 0;
	net.next = now();
	if (state == D_BOUND || state == D_OFF) {
		net_close();
		return;
	}
	if (net.raw < 0)
		net_open();
	if (getrandom(&net.xid, 4, 0) != 4)
		net.xid = net.next * 2654435761u;
	net.began = net.next;
}

static void route_add(uint32_t to, uint32_t router)
{
	struct rtentry route = { .rt_flags = RTF_UP | (router ? RTF_GATEWAY : RTF_HOST), .rt_dev = net.name };
	struct sockaddr_in in = { .sin_family = AF_INET };
	int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);

	in.sin_addr.s_addr = to;
	memcpy(&route.rt_dst, &in, sizeof(in));
	in.sin_addr.s_addr = router;
	memcpy(&route.rt_gateway, &in, sizeof(in));
	in.sin_addr.s_addr = router ? 0 : 0xffffffff;
	memcpy(&route.rt_genmask, &in, sizeof(in));
	if (ioctl(fd, SIOCADDRT, &route) && errno != EEXIST)
		say("route: %s", strerror(errno));
	close(fd);
}

static void resolv_write(void)
{
	char text[160] = "", ip[INET_ADDRSTRLEN];
	int fd = open(ETC "/resolv.conf", O_WRONLY | O_TRUNC | O_CLOEXEC);

	for (int i = 0; i < 3; i++)
		if (net.lease.dns[i])
			sprintf(text + strlen(text), "nameserver %s\n", inet_ntop(AF_INET, &net.lease.dns[i], ip, sizeof(ip)));
	if (fd >= 0) {
		if (write(fd, text, strlen(text)) < 0) { }
		close(fd);
	}
}

static void net_address(uint32_t ip)
{
	struct ifreq r = { 0 };
	struct sockaddr_in *in = (struct sockaddr_in *)&r.ifr_addr;

	in->sin_family = AF_INET;
	in->sin_addr.s_addr = ip;
	if (request_if(SIOCSIFADDR, &r))
		say("address: %s", strerror(errno));
}

static void net_drop(void)
{
	if (net.lease.ip)
		net_address(0);
	memset(&net.lease, 0, sizeof(net.lease));
	net.since = 0;
}

static void net_apply(const struct lease *l)
{
	struct ifreq r = { 0 };
	struct sockaddr_in *in = (struct sockaddr_in *)&r.ifr_addr;
	char text[32];

	if (l->ip != net.lease.ip || l->mask != net.lease.mask || l->router != net.lease.router) {
		net_drop();
		net_address(l->ip);
		in->sin_family = AF_INET;
		in->sin_addr.s_addr = l->mask;
		request_if(SIOCSIFNETMASK, &r);
		in->sin_addr.s_addr = l->ip | ~l->mask;
		request_if(SIOCSIFBRDADDR, &r);
		if (l->router) {
			if ((l->router ^ l->ip) & l->mask)
				route_add(l->router, 0);
			route_add(0, l->router);
		}
		snprintf(text, sizeof(text), "%08x\n", ntohl(l->ip));
		if (l->ip != net.last)
			keep(DATA "/state/lease", text);
	}
	net.lease = *l;
	net.last = l->ip;
	net.bound = net.began;
	if (!net.since)
		net.since = now();
	resolv_write();
	net_enter(D_BOUND);
}

static void net_send(void)
{
	static const int pause[] = { 2, 4, 8, 16, 30 };
	uint8_t packet[28 + 400];
	struct sockaddr_ll all = { .sll_family = AF_PACKET, .sll_protocol = htons(ETH_P_IP), .sll_ifindex = net.index,
				   .sll_halen = 6, .sll_addr = { 255, 255, 255, 255, 255, 255 } };
	struct sockaddr_in server = { .sin_family = AF_INET, .sin_port = htons(67), .sin_addr.s_addr = net.lease.server };
	int renewing = net.state == D_RENEW || net.state == D_REBIND, secs = now() - net.began;
	size_t n;

	if (net.state == D_DISCOVER)
		n = dhcp_build(packet + 28, DHCP_DISCOVER, net.xid, secs, net.mac, 0, net.last, 0);
	else if (renewing)
		n = dhcp_build(packet + 28, DHCP_REQUEST, net.xid, secs, net.mac, net.lease.ip, 0, 0);
	else if (net.state == D_REBOOT)
		n = dhcp_build(packet + 28, DHCP_REQUEST, net.xid, secs, net.mac, 0, net.last, 0);
	else
		n = dhcp_build(packet + 28, DHCP_REQUEST, net.xid, secs, net.mac, 0, net.offer.ip, net.offer.server);
	if (net.state == D_RENEW) {
		if (sendto(net.port, packet + 28, n, 0, (struct sockaddr *)&server, sizeof(server)) < 0)
			say("DHCP renewal: %s", strerror(errno));
	} else {
		n = udp_wrap(packet, renewing ? net.lease.ip : 0, 0xffffffff, 68, 67, n);
		if (sendto(net.raw, packet, n, 0, (struct sockaddr *)&all, sizeof(all)) < 0)
			say("DHCP: %s", strerror(errno));
	}
	net.next = now() + (renewing && net.tries > 1 ? 60 : pause[net.tries < 4 ? net.tries : 4]);
	net.tries++;
}

static void net_receive(void)
{
	uint8_t packet[2048];
	struct lease l;
	ssize_t n;

	while (net.raw >= 0 && (n = recv(net.raw, packet, sizeof(packet), 0)) > 0) {
		size_t size;
		const uint8_t *m = udp_unwrap(packet, n, 68, &size);
		int type = m ? dhcp_parse(m, size, net.xid, net.mac, &l) : 0;

		if (type == DHCP_OFFER && net.state == D_DISCOVER) {
			uint32_t xid = net.xid;
			long long began = net.began;

			net.offer = l;
			net_enter(D_REQUEST);
			net.xid = xid;		/* still the same exchange */
			net.began = began;
			net_send();
		} else if (type == DHCP_ACK && net.state != D_DISCOVER && net.state != D_BOUND) {
			if (!l.server)
				l.server = net.state == D_REQUEST ? net.offer.server : net.lease.server;
			net_apply(&l);
		} else if (type == DHCP_NAK && net.state != D_DISCOVER && net.state != D_BOUND) {
			say("DHCP: the server refuses the address");
			net_drop();
			net.last = 0;
			net_enter(D_DISCOVER);
		}
	}
}

static void net_tick(void)
{
	long long t = now();
	int cable;

	net_choose();
	if (!net.name[0])
		return;
	cable = net_number(net.name, "carrier") == 1;
	if (cable != net.cable) {
		say("network cable %s", cable ? "connected" : "disconnected");
		net.cable = cable;
		/* Plugged in again: perhaps at another router, so ask before going on. */
		net_enter(cable ? net.last ? D_REBOOT : D_DISCOVER : D_OFF);
		if (!cable)
			net.since = 0;
	}
	if (net.lease.ip && net.lease.seconds != 0xffffffff && t >= net.bound + net.lease.seconds) {
		say("DHCP: the address ran out");
		net_drop();
		net_enter(cable ? D_DISCOVER : D_OFF);
	}
	if (!cable)
		return;
	if (net.state == D_BOUND && net.lease.renew != 0xffffffff && t >= net.bound + net.lease.renew)
		net_enter(D_RENEW);
	if (net.state == D_RENEW && t >= net.bound + net.lease.rebind)
		net_enter(D_REBIND);
	if ((net.state == D_REBOOT && net.tries == 3) || (net.state == D_REQUEST && net.tries == 4))
		net_enter(D_DISCOVER);
	if (net.state != D_BOUND && t >= net.next)
		net_send();
}

/* ---- clock: the TV has none that runs without power ---- */
static const char *const time_names[] = { "time.cloudflare.com", "time.google.com", "time.kriss.re.kr", "kr.pool.ntp.org" };
static struct {
	int fd, which, asked, fails, good;	/* asked: 1 for the address of a name, 2 for the time */
	long long next, until;
	struct timespec sent;
	uint64_t cookie;
	uint8_t query[300];
	size_t query_size;
} ntp = { .fd = -1 };

static void ntp_end(void)
{
	if (ntp.fd >= 0)
		close(ntp.fd);
	ntp.fd = -1;
	ntp.asked = 0;
}

static int ask(uint32_t server, int port, const uint8_t *query, size_t size)
{
	struct sockaddr_in to = { .sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = server };

	ntp_end();
	ntp.fd = socket(AF_INET, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	ntp.until = now() + 3;
	/* Connected: only this server's answers come in. */
	return connect(ntp.fd, (struct sockaddr *)&to, sizeof(to)) || send(ntp.fd, query, size, 0) != (ssize_t)size;
}

static int ask_time(uint32_t server)
{
	uint8_t query[48];

	if (getrandom(&ntp.cookie, 8, 0) != 8)
		return -1;
	ntp_query(query, ntp.cookie);
	clock_gettime(CLOCK_BOOTTIME, &ntp.sent);
	if (ask(server, 123, query, sizeof(query)))
		return -1;
	ntp.asked = 2;
	return 0;
}

static void clock_set(int64_t ms)
{
	struct timespec t;
	int64_t off;

	clock_gettime(CLOCK_REALTIME, &t);
	off = ms - (t.tv_sec * 1000ll + t.tv_nsec / 1000000);
	if (off > 500 || off < -500) {
		t.tv_sec = ms / 1000;
		t.tv_nsec = ms % 1000 * 1000000;
		clock_settime(CLOCK_REALTIME, &t);
	} else {
		struct timex small = { .modes = ADJ_OFFSET_SINGLESHOT, .offset = off * 1000 };

		adjtimex(&small);
	}
}

static void clock_note(void)
{
	touch(DATA "/state/clock");
	utimensat(AT_FDCWD, DATA "/state/clock", NULL, 0);
}

/* Without any better knowledge: not before the last time we were running. */
static void clock_start(void)
{
	struct timespec t = { .tv_sec = info.made > EARLIEST ? info.made : EARLIEST };
	struct stat st;

	if (!stat(DATA "/state/clock", &st) && st.st_mtime > t.tv_sec)
		t.tv_sec = st.st_mtime;
	if (time(NULL) < t.tv_sec)
		clock_settime(CLOCK_REALTIME, &t);
}

/* The next server of the list: from DHCP, then by name, then the router itself. */
static void ntp_try(void)
{
	static const int names = sizeof(time_names) / sizeof(*time_names);

	for (; ntp.which < 3 + names + 1; ntp.which++) {
		int i = ntp.which;

		if (i < 3) {
			if (!net.lease.ntp[i] || ask_time(net.lease.ntp[i]))
				continue;
		} else if (i < 3 + names) {
			uint32_t dns = net.lease.dns[ntp.fails % 3] ? net.lease.dns[ntp.fails % 3] : net.lease.dns[0];
			uint16_t id;

			if (!dns || getrandom(&id, 2, 0) != 2)
				continue;
			ntp.query_size = dns_query(ntp.query, id, time_names[i - 3]);
			if (ask(dns, 53, ntp.query, ntp.query_size))
				continue;
			ntp.asked = 1;
		} else if (!net.lease.router || ask_time(net.lease.router)) {
			continue;
		}
		return;
	}
	ntp_end();
	ntp.which = 0;
	if (!ntp.fails++)
		say("no time server answers; trying again");
	ntp.next = now() + (ntp.fails < 5 ? 15 << (ntp.fails - 1) : 300);
}

static void ntp_receive(void)
{
	uint8_t m[1500];
	ssize_t n = recv(ntp.fd, m, sizeof(m), 0);

	if (n < 0 && (errno == EAGAIN || errno == EINTR))
		return;
	if (ntp.asked == 1) {
		uint32_t server = n > 0 ? dns_answer(m, n, ntp.query, ntp.query_size) : 0;

		if (server && !ask_time(server))
			return;
	} else if (n > 0) {
		int64_t ms = ntp_answer(m, n, ntp.cookie, EARLIEST);
		struct timespec t;

		clock_gettime(CLOCK_BOOTTIME, &t);
		if (ms) {
			clock_set(ms + ((t.tv_sec - ntp.sent.tv_sec) * 1000 + (t.tv_nsec - ntp.sent.tv_nsec) / 1000000) / 2);
			if (!ntp.good)
				say("the clock is set");
			clock_note();
			ntp_end();
			ntp.good = 1;
			ntp.which = ntp.fails = 0;
			ntp.next = now() + 6 * 3600;
			return;
		}
	}
	ntp_end();
	ntp.which++;
	ntp_try();
}

static void ntp_tick(void)
{
	if (!net.since) {
		ntp_end();
		ntp.which = 0;
		ntp.next = ntp.good ? ntp.next : 0;
	} else if (ntp.asked && now() >= ntp.until) {
		ntp.which++;
		ntp_try();
	} else if (!ntp.asked && now() >= ntp.next) {
		ntp_try();
	}
}

/* ---- Home Assistant ---- */
enum { G_RUN, G_RESTART, G_REBOOT, G_OFF };
static struct {
	pid_t pid;
	int out, log, crashes, ready, goal, lost;	/* goal: what to do once it has stopped; lost: stick pulled out */
	off_t log_size;
	long long started, next, stop_until, probe;
} ha = { .out = -1, .log = -1 };

/* The image's own settings (hausb puts them there) plus what its start script adds. */
static char **ha_environment(void)
{
	static char text[16384], *list[256];
	int n = 0;

	if (slurp(LOWER "/etc/ct1105-ha.env", text, sizeof(text)) < 0)
		text[0] = 0;
	for (char *p = text, *end; *p && n < 248 && (end = strchr(p, '\n')); p = end + 1) {
		*end = 0;
		list[n++] = p;
	}
	list[n++] = "HOME=/root";
	if (!access(LOWER "/usr/local/lib/libjemalloc.so.2", F_OK)) {
		list[n++] = "LD_PRELOAD=/usr/local/lib/libjemalloc.so.2";
		list[n++] = "MALLOC_CONF=background_thread:true,metadata_thp:auto,dirty_decay_ms:20000,muzzy_decay_ms:20000";
	}
	list[n] = NULL;
	return list;
}

/* Runs in the child. Root inside the image, but without the rights that lead out of it. */
static void ha_become(char **environment)
{
	static const int keep_caps[] = { CAP_CHOWN, CAP_DAC_OVERRIDE, CAP_FOWNER, CAP_FSETID, CAP_KILL, CAP_SETGID, CAP_SETUID,
		CAP_SETPCAP, CAP_NET_BIND_SERVICE, CAP_NET_RAW, CAP_AUDIT_WRITE, CAP_SETFCAP };
	char *const arguments[] = { "python3", "-m", "homeassistant", "--config", "/config", NULL };
	struct rlimit files = { 65536, 65536 };
	sigset_t none;

	setsid();
	spew(GROUP "/ha/cgroup.procs", "0");
	setrlimit(RLIMIT_NOFILE, &files);
	sigemptyset(&none);
	sigprocmask(SIG_SETMASK, &none, NULL);
	if (chroot(ROOT) || chdir("/config")) {
		perror("run-ha: chroot");
		_exit(111);
	}
	for (int cap = 0; cap < 64; cap++) {
		int wanted = 0;

		for (unsigned i = 0; i < sizeof(keep_caps) / sizeof(*keep_caps); i++)
			wanted |= keep_caps[i] == cap;
		if (!wanted)
			prctl(PR_CAPBSET_DROP, cap, 0, 0, 0);
	}
	prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0);
	for (char **e = environment; *e; e++)	/* execvpe() searches our own PATH, not the new one */
		if (!strncmp(*e, "PATH=", 5))
			putenv(*e);
	execvpe(arguments[0], arguments, environment);
	perror("run-ha: python3");
	_exit(112);
}

static void log_open(void)
{
	struct stat st;

	ha.log = open(DATA "/log/ha.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
	ha.log_size = ha.log >= 0 && !fstat(ha.log, &st) ? st.st_size : 0;
}

static void log_copy(void)
{
	char text[8192];
	ssize_t n;

	while (ha.out >= 0 && (n = read(ha.out, text, sizeof(text))) != 0) {
		if (n < 0) {
			if (errno == EAGAIN || errno == EINTR)
				return;
			break;
		}
		if (ha.log_size + n > LOG_BYTES) {
			close(ha.log);
			rename(DATA "/log/ha.log", DATA "/log/ha.log.1");
			log_open();
		}
		if (ha.log >= 0 && write(ha.log, text, n) > 0)
			ha.log_size += n;
	}
	close(ha.out);		/* nobody holds the other end any more */
	ha.out = -1;
}

static void ha_start(void)
{
	char **environment = ha_environment();
	int ends[2];

	if (pipe2(ends, O_CLOEXEC))
		return;
	ha.started = now();
	ha.ready = 0;
	ha.probe = ha.started + 2;
	ha.pid = fork();
	if (!ha.pid) {
		int null = open("/dev/null", O_RDONLY);

		dup2(null, 0);
		dup2(ends[1], 1);
		dup2(ends[1], 2);
		close(null);
		ha_become(environment);
	}
	close(ends[1]);
	if (ha.out >= 0)
		close(ha.out);
	ha.out = ends[0];
	fcntl(ha.out, F_SETFL, O_NONBLOCK);
	if (ha.pid < 0) {
		ha.pid = 0;
		ha.next = ha.started + 30;
		say("fork: %s", strerror(errno));
		return;
	}
	say("Home Assistant started");
}

/* Everything that Home Assistant has left running, whatever it did to its process group. */
static void ha_sweep(void)
{
	char text[128];

	if (spew(GROUP "/ha/cgroup.kill", "1") && getpid() == 1)
		kill(-1, SIGKILL);
	for (int i = 0; i < 50; i++) {
		while (waitpid(-1, NULL, WNOHANG) > 0) { }
		if (slurp(GROUP "/ha/cgroup.events", text, sizeof(text)) <= 0 || strstr(text, "populated 0"))
			break;
		usleep(100000);
	}
}

static int port_answers(void)
{
	struct sockaddr_in to = { .sin_family = AF_INET, .sin_port = htons(PORT), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
	struct pollfd p = { .events = POLLOUT };
	int error = 0, good;
	socklen_t size = sizeof(error);

	p.fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	good = !connect(p.fd, (struct sockaddr *)&to, sizeof(to)) ||
	       (errno == EINPROGRESS && poll(&p, 1, 200) == 1 && !getsockopt(p.fd, SOL_SOCKET, SO_ERROR, &error, &size) && !error);
	close(p.fd);
	return good;
}

static void ha_ended(int status)
{
	long long ran = now() - ha.started;
	int delay;

	log_copy();
	ha.pid = ha.ready = 0;
	ha_sweep();
	if (ha.goal == G_RESTART)
		ha.goal = G_RUN;
	else if (ha.goal != G_RUN)
		return;
	delay = ha.stop_until ? 0 : restart_delay(status, ran, &ha.crashes);
	ha.stop_until = 0;
	ha.next = now() + delay;
	if (WIFEXITED(status))
		say("Home Assistant ended with code %d after %lld s, next start in %d s", WEXITSTATUS(status), ran, delay);
	else
		say("Home Assistant was ended by signal %d after %lld s, next start in %d s", WTERMSIG(status), ran, delay);
}

static void ha_stop(int goal)
{
	ha.goal = goal;
	if (!ha.pid) {
		if (goal == G_RESTART) {
			ha.goal = G_RUN;
			ha.next = ha.crashes = 0;
		}
		return;
	}
	if (!ha.stop_until) {
		say("stopping Home Assistant");
		ha.stop_until = now() + STOP_PATIENCE;
		kill(ha.pid, SIGTERM);
	}
}

/* Time first: without it certificates look wrong and the history gets wrong dates. But a house without
 * internet must work as well. */
static int ha_may_start(void)
{
	return ntp.good || (net.since && now() - net.since > CLOCK_PATIENCE) || now() > NET_PATIENCE;
}

static void ha_tick(void)
{
	pid_t pid;
	int status;

	while ((pid = waitpid(-1, &status, WNOHANG)) > 0)
		if (pid == ha.pid)
			ha_ended(status);
	if (ha.pid && ha.stop_until && now() >= ha.stop_until) {
		say("Home Assistant does not stop by itself");
		ha.stop_until = now() + 10;
		kill(ha.pid, SIGKILL);
	}
	if (!ha.pid && ha.goal == G_RUN && !ha.lost && now() >= ha.next && ha_may_start())
		ha_start();
	if (ha.pid && now() >= ha.probe) {
		int ready = port_answers();

		if (ready != ha.ready)
			say(ready ? "Home Assistant answers on port %d" : "port %d does not answer", PORT);
		ha.ready = ready;
		ha.probe = now() + (ready ? 30 : 3);
	}
}

/* ---- what the person sees ---- */
struct row { uint32_t color; char label[24], value[170]; };
static struct view {
	char big[80], note[2][170];
	uint32_t big_color;
	struct row row[7];
	int rows, menu, selected;
} shown;
static int menu_open, menu_selected, dark;
static long long last_key;
static const char *const menu[] = { "닫기", "HA 다시 시작", "재부팅", "전원 끄기" };
#define MENU 4

static void add(struct view *v, uint32_t color, const char *label, const char *format, ...)
{
	struct row *r = &v->row[v->rows < 7 ? v->rows++ : 6];
	va_list args;

	r->color = color;
	snprintf(r->label, sizeof(r->label), "%s", label);
	va_start(args, format);
	vsnprintf(r->value, sizeof(r->value), format, args);
	va_end(args);
}

static void head(const char *title, const char *subtitle)
{
	rect(0, 0, scr.w, scr.h, C_BG);
	text(120, 70, 54, C_TEXT, title);
	text(120, 150, 34, C_DIM, subtitle);
	rect(120, 215, scr.w - 240, 2, C_PANEL);
}

/* A whole page for the moments when nothing else runs. */
static void message(const char *title, const char *subtitle, const char *first, const char *second)
{
	head(title, subtitle);
	text(120, 300, 34, C_TEXT, first);
	text(120, 362, 34, C_TEXT, second);
	flush();
}

/* After an error ext4 shuts itself down. It does not say so in statfs(), but it opens no file any more. */
static void data_check(void)
{
	int fd;

	if (data_stopped || (fd = open(DATA "/log/ha.log", O_RDONLY | O_CLOEXEC)) >= 0) {
		if (!data_stopped)
			close(fd);
	} else if (errno == EIO) {
		data_stopped = 1;
		say("the data file system has stopped after an error");
	}
}

static int has_owner(void)
{
	char text[4096];
	int fd = open(DATA "/config/.storage/onboarding", O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
	ssize_t n = fd < 0 ? -1 : read(fd, text, sizeof(text) - 1);

	close(fd);
	if (n <= 0)
		return 0;
	text[n] = 0;
	return strstr(text, "\"user\"") != NULL;
}

static void view_make(struct view *v)
{
	char ip[INET_ADDRSTRLEN];
	struct statvfs fs;
	long long t = now();

	memset(v, 0, sizeof(*v));
	if (net.since) {
		snprintf(v->big, sizeof(v->big), "http://%s:%d", inet_ntop(AF_INET, &net.lease.ip, ip, sizeof(ip)), PORT);
		v->big_color = ha.ready ? C_TEXT : C_DIM;
	} else {
		snprintf(v->big, sizeof(v->big), "%s", net.cable ? "주소를 받는 중입니다" : "랜선을 연결하세요");
		v->big_color = C_WARN;
	}

	if (ha.goal != G_RUN)
		add(v, C_WARN, "상태", "Home Assistant를 멈추는 중입니다. 최대 4분 걸립니다. USB를 뽑지 마세요.");
	else if (ha.ready)
		add(v, C_OK, "상태", "준비됐습니다");
	else if (ha.pid && t - ha.started > 900)
		add(v, C_WARN, "상태", "실행 중이지만 %d 포트가 응답하지 않습니다", PORT);
	else if (ha.pid)
		add(v, C_WARN, "상태", "Home Assistant를 시작하는 중입니다. 처음에는 몇 분 걸립니다.");
	else if (ha.crashes)
		add(v, C_BAD, "상태", "Home Assistant가 멈췄습니다. 잠시 뒤 다시 시작합니다. (%d번째)", ha.crashes);
	else if (!net.since)
		add(v, C_WARN, "상태", "네트워크를 기다리는 중입니다");
	else
		add(v, C_WARN, "상태", "인터넷에서 시각을 받는 중입니다");

	if (!net.name[0])
		add(v, C_BAD, "네트워크", "유선 랜 장치를 찾지 못했습니다");
	else if (!net.cable)
		add(v, C_BAD, "네트워크", "랜선이 연결되지 않았습니다. 와이파이는 쓸 수 없습니다.");
	else if (net.since)
		add(v, C_TEXT, "네트워크", "유선 랜에 연결됐습니다");
	else if (net.state == D_DISCOVER && net.tries > 3)
		add(v, C_BAD, "네트워크", "공유기가 주소를 주지 않습니다. 랜선과 공유기를 확인하세요.");
	else
		add(v, C_TEXT, "네트워크", "공유기에서 주소를 받는 중입니다");

	add(v, C_TEXT, "버전", "Home Assistant %s", info.version);
	if (!statvfs(DATA, &fs)) {
		double size = (double)fs.f_blocks * fs.f_frsize / 1e9, room = (double)fs.f_bavail * fs.f_frsize / 1e9;

		if (data_stopped || (fs.f_flag & ST_RDONLY))
			add(v, C_BAD, "데이터", "오류 때문에 저장이 멈췄습니다. 재부팅하세요. 반복되면 USB를 바꾸세요.");
		else
			add(v, room < size / 10 ? C_BAD : C_TEXT, "데이터", "%.1f GB 가운데 %.1f GB 남음%s", size, room,
			    room < size / 10 ? ". 기록 보관 기간을 줄이세요." : "");
	}
	if (data_flaws)
		add(v, C_BAD, "주의", "데이터 공간에 오류 기록이 있습니다. HA 백업을 내려받고 USB를 점검하세요.");
	if (ntp.good) {
		long long korea = time(NULL) + 9 * 3600;
		int year, month, day;

		date_of(korea / 86400, &year, &month, &day);
		add(v, C_TEXT, "시각", "%04d-%02d-%02d %02d:%02d", year, month, day, (int)(korea / 3600 % 24), (int)(korea / 60 % 60));
	} else if (ntp.fails) {
		add(v, C_WARN, "시각", "인터넷 시각을 받지 못해 시계가 틀릴 수 있습니다. 계속 시도합니다.");
	}

	if (ha.ready && !data_stopped && !has_owner()) {
		snprintf(v->note[0], sizeof(v->note[0]), "%s", "PC나 휴대폰의 브라우저에서 위 주소를 열고 지금 계정을 만드세요.");
		snprintf(v->note[1], sizeof(v->note[1]), "%s", "계정을 만들기 전에는 같은 네트워크의 누구나 먼저 관리자가 될 수 있습니다.");
	} else {
		snprintf(v->note[0], sizeof(v->note[0]), "%s", "사용하는 동안 USB를 뽑거나 전원을 바로 끄지 마세요. 메뉴의 '전원 끄기'를 먼저 누르세요.");
	}
	v->menu = menu_open;
	v->selected = menu_selected;
}

static void view_draw(const struct view *v)
{
	int y = 400;

	head("Home Assistant", "USB에서 실행합니다. TV 내장 저장소는 쓰지 않습니다.");
	text(120, 270, 54, v->big_color, v->big);
	for (int i = 0; i < v->rows; i++, y += 58) {
		text(120, y, 34, C_DIM, v->row[i].label);
		text(360, y, 34, v->row[i].color, v->row[i].value);
	}
	for (int i = 0; i < 2; i++)
		text(120, 778 + i * 50, 34, v->note[1][0] ? C_WARN : C_DIM, v->note[i]);
	if (v->menu)
		for (int i = 0, x = 120; i < MENU; i++) {
			int w = text_width(34, menu[i]) + 96;

			rect(x, 900, w, 84, i == v->selected ? C_ACCENT : C_PANEL);
			text(x + 48, 920, 34, C_TEXT, menu[i]);
			x += w + 32;
		}
	else
		text(120, 920, 34, C_DIM, "확인 키: 메뉴    5분 동안 누르지 않으면 화면이 꺼집니다.");
	flush();
}

static void screen_update(int again)
{
	static struct view v;

	if (dark)
		return;
	view_make(&v);
	if (!again && !memcmp(&v, &shown, sizeof(v)))
		return;
	shown = v;
	view_draw(&v);
}

static void screen_dark(int on)
{
	if (dark == on)
		return;
	dark = on;
	menu_open = 0;
	if (on) {
		rect(0, 0, scr.w, scr.h, 0);
		flush();
		backlight(0);
	} else {
		screen_update(1);
		backlight(1);
	}
}

static void key_handle(int key)
{
	last_key = now();
	if (dark) {			/* the first key only wakes the screen */
		screen_dark(0);
		return;
	}
	if (key == K_POWER) {
		screen_dark(1);
		return;
	}
	if (!menu_open) {
		if (key == K_OK && ha.goal == G_RUN) {
			menu_open = 1;
			menu_selected = 0;
		}
	} else if (key == K_PREV || key == K_NEXT) {
		menu_selected = (menu_selected + (key == K_NEXT ? 1 : MENU - 1)) % MENU;
	} else if (key == K_BACK) {
		menu_open = 0;
	} else if (key == K_OK) {
		menu_open = 0;
		if (menu_selected)
			ha_stop((int[]){ G_RUN, G_RESTART, G_REBOOT, G_OFF }[menu_selected]);
	}
	screen_update(0);
}

/* What was pressed before a question came on the screen is no answer to it. */
static void keys_forget(void)
{
	while (key_read() != K_NONE)
		;
}

/* 1 when the key came within the time. */
static int wait_ok(int seconds)
{
	long long until = now() + seconds;

	while (now() < until) {
		if (!input_count)
			input_scan();
		if (poll(inputs, input_count, 1000) > 0) {
			int key = key_read();

			if (key == K_OK)
				return 1;
			if (key == K_NONE)	/* a device that went away */
				input_scan();
		}
	}
	return 0;
}

/* ---- the end ---- */
static void finish(int goal)
{
	screen_dark(0);
	message("정리하는 중입니다.", "USB를 뽑지 마세요.", "", "");
	clock_note();
	net_close();
	ntp_end();
	ha_sweep();
	close(ha.log);
	swapoff("/dev/zram0");
	say("unmounting: %s", let_go() ? "not everything was let go" : "all closed");
	if (goal == G_OFF) {
		message("안전하게 멈췄습니다.", "이제 전원 코드나 USB를 뽑아도 됩니다.", "잠시 뒤 전원을 끕니다. 화면이 켜져 있어도 전원 코드를 뽑으면 됩니다.",
			"지금 확인 키를 누르면 재부팅합니다.");
		keys_forget();
		say("switching off");
		if (!wait_ok(15))
			reboot(RB_POWER_OFF);
	}
	message("재부팅합니다.", "", "", "");
	say("rebooting");
	reboot(RB_AUTOBOOT);
	pause();
}

static char part_size[32];

static void size_of(const char *name, char size[32])
{
	char path[300];

	snprintf(path, sizeof(path), "/sys/class/block/%s/size", name);
	if (slurp(path, size, 32) <= 0)
		size[0] = 0;
}

/* A partition as large as ours, whatever its name is now. Another disk, or an empty card reader, is not the stick. */
static int stick_back(void)
{
	DIR *d = opendir("/sys/class/block");
	struct dirent *e;
	char size[32];
	int found = 0;

	while (d && (e = readdir(d))) {
		if (strncmp(e->d_name, "sd", 2))
			continue;
		size_of(e->d_name, size);
		found |= size[0] && !strcmp(size, part_size);
	}
	if (d)
		closedir(d);
	return found;
}

/*
 * The stick is gone, and with it every file of Home Assistant. Nobody may be there to press a key, so a stick
 * that has come back, after a loose contact for example, starts the TV again. Without one the TV waits:
 * a CT1105-SB might not start at all.
 */
static void stick_lost(void)
{
	int back = 0;

	say("the USB stick is gone");
	ha.lost = 1;
	ha_sweep();
	last_key = now();
	screen_dark(0);
	message("USB가 빠졌습니다.", "Home Assistant가 멈췄습니다.", "USB를 다시 꽂으면 15초 뒤 재부팅합니다. 확인 키를 누르면 바로 재부팅합니다.",
		"다음에는 메뉴의 '전원 끄기'를 먼저 누르세요.");
	keys_forget();
	while (back < 3 && !wait_ok(5))
		back = stick_back() ? back + 1 : 0;
	say("rebooting");
	reboot(RB_AUTOBOOT);
	pause();
}

static void give_up(void)
{
	say("failed: %s", problem);
	let_go();
	rmdir(STICK);
	execl("/init", "/init", "--run-failed", problem, (char *)NULL);
	_exit(1);
}

static int emmc_present(void)
{
	DIR *d = opendir("/sys/class/block");
	struct dirent *e;
	int found = 0;

	while (d && (e = readdir(d)))
		found |= !strncmp(e->d_name, "mmcblk", 6);
	if (d)
		closedir(d);
	return found;
}

static void loop(void)
{
	struct pollfd p[20];
	long long ticked = 0, slow = 0;
	char stick[64];

	snprintf(stick, sizeof(stick), "/sys/class/block/%s", part);
	size_of(part, part_size);
	last_key = now();
	while (ha.goal == G_RUN || ha.goal == G_RESTART || ha.pid) {
		int n = 0, key, scan = 0;

		for (; n < input_count; n++)
			p[n] = inputs[n];
		p[n] = (struct pollfd){ .fd = net.raw, .events = POLLIN };
		p[n + 1] = (struct pollfd){ .fd = ntp.fd, .events = POLLIN };
		p[n + 2] = (struct pollfd){ .fd = ha.out, .events = POLLIN };
		poll(p, n + 3, 1000);
		if (p[n + 2].revents)
			log_copy();
		if (p[n].revents)
			net_receive();
		if (p[n + 1].revents)
			ntp_receive();
		for (int i = 0; i < n; i++)
			scan |= p[i].revents & (POLLERR | POLLHUP | POLLNVAL);
		while ((key = key_read()) != K_NONE)
			key_handle(key);
		if (now() == ticked)
			continue;
		ticked = now();
		if (access(stick, F_OK))
			stick_lost();
		net_tick();
		ntp_tick();
		ha_tick();
		if (scan || !input_count || ticked >= slow + 5) {
			static int inputs_before;
			int count = 0;
			DIR *d = opendir("/sys/class/input");

			for (struct dirent *e; d && (e = readdir(d));)
				count += !strncmp(e->d_name, "event", 5);
			if (d)
				closedir(d);
			if (scan || count != inputs_before)	/* a keyboard came or went */
				input_scan();
			inputs_before = count;
			serial_scan();
			data_check();
			if (ticked / 600 != slow / 600)
				clock_note();
			slow = ticked;
		}
		if (!dark && now() - last_key >= BLANK_AFTER)
			screen_dark(1);
		screen_update(0);
	}
	finish(ha.goal);
}

int main(int argc, char **argv)
{
	char text[16];
	unsigned last;

	mkdir("/proc", 0755);
	mkdir("/sys", 0755);
	umask(022);
	if (put_on("proc", "/proc", "proc", 0, NULL) || put_on("sysfs", "/sys", "sysfs", 0, NULL)) {
		snprintf(problem, sizeof(problem), "%s", "시스템 정보를 열지 못했습니다");
		give_up();
	}
	reboot(RB_DISABLE_CAD);
	refresh_nodes();
	say("starting");
	screen_open();
	backlight(1);
	input_scan();
	message("Home Assistant", "USB에서 준비하는 중입니다. USB를 뽑지 마세요.", "", "");
	if (argc != 2 || !word_of(argv[1], strlen(argv[1]), "abcdefghijklmnopqrstuvwxyz0123456789") || strlen(argv[1]) >= sizeof(part)) {
		snprintf(problem, sizeof(problem), "%s", "USB 이름이 올바르지 않습니다");
		give_up();
	}
	strcpy(part, argv[1]);
	/* The installer has detached the internal storage. Looked at again here, before anything is mounted. */
	if (emmc_present()) {
		snprintf(problem, sizeof(problem), "%s", "TV 내장 저장소가 분리되지 않아 시작하지 않았습니다");
		give_up();
	}
	modules_load();
	if (stick_mount() || data_mount() || overlay_mount())
		give_up();
	if (system_mount()) {
		trouble("Home Assistant의 실행 환경을 만들지 못했습니다", errno);
		give_up();
	}
	if (put_on("cgroup2", GROUP, "cgroup2", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) || mkdir(GROUP "/ha", 0755))
		say("no process group control: %s", strerror(errno));
	zram_start();
	/* Small steps to a slow stick instead of long pauses. */
	spew("/proc/sys/vm/dirty_background_bytes", "16777216");
	spew("/proc/sys/vm/dirty_bytes", "67108864");
	sethostname("ct1105-ha", 9);
	clock_start();
	log_open();
	/*
	 * No public IPv6 address: Home Assistant listens on IPv6 as well, and not every router keeps the
	 * internet away from it. Addresses inside the house (fe80::) stay.
	 */
	spew("/proc/sys/net/ipv6/conf/all/accept_ra", "0");
	spew("/proc/sys/net/ipv6/conf/default/accept_ra", "0");
	link_up("lo", 1);
	if (slurp(DATA "/state/lease", text, sizeof(text)) > 0 && sscanf(text, "%8x", &last) == 1 && host_address(htonl(last)))
		net.last = htonl(last);
	if (data_flaws)
		say("the data image has noted errors");
	say("version %s is ready to start", info.version);
	loop();
	return 1;
}
