// SPDX-License-Identifier: MIT
/*
 * /ct1105/run-lineage PARTITION   (for example sda1)
 *
 * Starts the release's LineageOS from files on a USB stick. The installer (/init of ct1105.img) execs this program
 * as PID 1 after it has unbound the eMMC driver, so the internal storage does not exist for the running system.
 *
 *   ct1105/system.img        read-only loop device, its six logical partitions as device-mapper devices
 *   ct1105-usb/userdata.NNN  read-write loop devices, joined to one device-mapper device
 *   ct1105-usb/metadata.000, cache.000
 *
 * system.img is used as it is. Android finds its storage in an fstab, and looks for that in /odm/etc before
 * /vendor/etc: a small tmpfs on /odm carries one that names the devices made here. Android's first stage moves that
 * mount to the new root like any other. Then /init.real runs, as it does after the eMMC preinit.
 *
 * When something is missing, everything made so far is taken down and the installer shows the reason.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/dm-ioctl.h>
#include <linux/fs.h>
#include <linux/loop.h>
#include <signal.h>
#include <stdarg.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <drm/drm.h>
#include <drm/drm_mode.h>

#include "logo_data.h"
#include "lp.h"
#include "setup.h"
#include "../fat_mark.h"

#define TMP "/run-lineage"		/* in the ramdisk; Android frees it with the rest */
#define SYS TMP "/sys"
#define PROC TMP "/proc"
#define STICK TMP "/stick"
#define MNT TMP "/mnt"
#define FSTAB "/system/etc/fstab.bigfish"
#define INIT "/init.real"
#define FIRST_LOOP 16			/* loop0 to loop15 stay free for the APEX files of Android */
#define READ_AHEAD 512			/* sectors; what the release uses for USB storage */

extern char **environ;

static pid_t splash_pid;
static int loops[SET_FILES + 2], loop_count;
static char maps[LP_PARTITIONS + 3][40];
static int map_minor[LP_PARTITIONS + 3], map_count;
static int odm_mounted;

static void say(const char *format, ...)
{
	static int fd = -1;	/* stays open: the splash still talks when Android has emptied this /dev */
	char line[512];
	va_list args;
	int n = snprintf(line, sizeof(line), "<5>ct1105-run: ");

	va_start(args, format);
	n += vsnprintf(line + n, sizeof(line) - n - 1, format, args);
	va_end(args);
	if (n > (int)sizeof(line) - 2)
		n = sizeof(line) - 2;
	line[n++] = '\n';
	if (fd < 0)
		fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
	if (fd >= 0 && write(fd, line, n) < 0) { }
}

static int slurp(const char *path, char *buf, size_t size)
{
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	ssize_t n;

	if (fd < 0)
		return -1;
	n = read(fd, buf, size - 1);
	close(fd);
	if (n < 0)
		return -1;
	buf[n] = 0;
	return (int)n;
}

static int spill(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644), bad;

	if (fd < 0)
		return -1;
	bad = write(fd, text, strlen(text)) != (ssize_t)strlen(text);
	return close(fd) || bad ? -1 : 0;
}

/* ---- device nodes: this kernel has no devtmpfs ---- */

/* Makes TMP/NAME for a device of a sysfs class. Returns its path, or NULL while there is no such device. */
static const char *node(const char *class, const char *name, mode_t type)
{
	static char path[96];
	unsigned major_no, minor_no;
	char text[32];

	snprintf(path, sizeof(path), SYS "/class/%s/%s/dev", class, name);
	if (slurp(path, text, sizeof(text)) < 0 || sscanf(text, "%u:%u", &major_no, &minor_no) != 2)
		return NULL;
	snprintf(path, sizeof(path), TMP "/%s", name);
	unlink(path);
	return mknod(path, type | 0600, makedev(major_no, minor_no)) ? NULL : path;
}

static int node_open(const char *class, const char *name, mode_t type, int flags)
{
	const char *path = node(class, name, type);

	return path ? open(path, flags | O_CLOEXEC) : -1;
}

static int emmc_present(void)
{
	DIR *d = opendir(SYS "/class/block");
	struct dirent *e;
	int found = !d;		/* not being able to look is a reason to stop too */

	while (d && (e = readdir(d)))
		found |= !strncmp(e->d_name, "mmcblk", 6);
	if (d)
		closedir(d);
	return found;
}

/* ---- splash: what the eMMC preinit does between the boot logo and Android's first picture ---- */
static int splash_draw(const char *path)
{
	uint32_t conn_ids[8] = { 0 }, crtc_ids[8] = { 0 }, enc_ids[8] = { 0 }, fb_ids[8] = { 0 };
	struct drm_mode_card_res res = { .connector_id_ptr = (uintptr_t)conn_ids, .crtc_id_ptr = (uintptr_t)crtc_ids,
		.encoder_id_ptr = (uintptr_t)enc_ids, .fb_id_ptr = (uintptr_t)fb_ids,
		.count_connectors = 8, .count_crtcs = 8, .count_encoders = 8, .count_fbs = 8 };
	struct drm_mode_modeinfo modes[32], mode;
	struct drm_mode_get_connector conn = { 0 };
	struct drm_mode_create_dumb dumb = { .bpp = 32 };
	struct drm_mode_fb_cmd fb = { .bpp = 32, .depth = 24 };
	struct drm_mode_map_dumb map = { 0 };
	struct drm_mode_crtc crtc = { 0 };
	struct drm_mode_fb_dirty_cmd dirty = { 0 };
	uint32_t *pixels;
	int fd = open(path, O_RDWR | O_CLOEXEC);

	if (fd < 0)
		return -1;
	if (ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &res) || !res.count_connectors || !res.count_crtcs)
		goto fail;
	/* The modes the kernel knows already. A question with no room for them makes it look for some first. */
	for (int probed = 0; !conn.count_modes; probed++) {
		struct drm_mode_get_connector ask = { .connector_id = conn_ids[0] };

		if (probed == 2 || (probed && ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, &ask)))
			goto fail;
		conn = (struct drm_mode_get_connector){ .connector_id = conn_ids[0], .modes_ptr = (uintptr_t)modes,
							.count_modes = 32 };
		if (ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, &conn))
			goto fail;
	}
	mode = modes[0];
	for (uint32_t i = 0; i < conn.count_modes && i < 32; i++)
		if (modes[i].hdisplay == 1920 && modes[i].vdisplay == 1080) {
			mode = modes[i];
			break;
		}
	dumb.width = mode.hdisplay;
	dumb.height = mode.vdisplay;
	if (ioctl(fd, DRM_IOCTL_MODE_CREATE_DUMB, &dumb))
		goto fail;
	fb.width = dumb.width;
	fb.height = dumb.height;
	fb.pitch = dumb.pitch;
	fb.handle = map.handle = dumb.handle;
	if (ioctl(fd, DRM_IOCTL_MODE_ADDFB, &fb) || ioctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &map))
		goto fail;
	pixels = mmap(NULL, dumb.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, map.offset);
	if (pixels == MAP_FAILED)
		goto fail;
	for (uint64_t i = 0; i < dumb.size / 4; i++)
		pixels[i] = 0x101418;
	/* The mark of the installer's pages, twice as large, in the middle. */
	for (uint32_t y = 0; y < 2 * LOGO_H && dumb.width >= 2 * LOGO_W && dumb.height >= 2 * LOGO_H; y++)
		for (uint32_t x = 0; x < 2 * LOGO_W; x++) {
			uint32_t grey = 0x18 + logo_alpha[y / 2 * LOGO_W + x / 2] * (0xe8 - 0x18) / 255;

			if (logo_alpha[y / 2 * LOGO_W + x / 2])
				pixels[((dumb.height - 2 * LOGO_H) / 2 + y) * (dumb.pitch / 4) +
				       (dumb.width - 2 * LOGO_W) / 2 + x] = grey << 16 | grey << 8 | grey;
		}
	munmap(pixels, dumb.size);
	crtc.crtc_id = crtc_ids[0];
	crtc.fb_id = dirty.fb_id = fb.fb_id;
	crtc.set_connectors_ptr = (uintptr_t)&conn_ids[0];
	crtc.count_connectors = 1;
	crtc.mode = mode;
	crtc.mode_valid = 1;
	if (ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &crtc))
		goto fail;
	ioctl(fd, DRM_IOCTL_MODE_DIRTYFB, &dirty);
	return fd;
fail:
	close(fd);
	return -1;
}

/*
 * A child holds the picture until ct1105_display_prepare.sh creates /dev/.ct1105-release-splash. Android's first
 * stage gives itself a new root, which this child does not follow: it looks through /proc/1/root. The sign comes
 * before the display service starts, which needs the screen for itself. Without one, this ends after ten minutes.
 */
static void splash_start(void)
{
	static const char *const cards[] = { "card1", "card0" };
	int proc, fd = -1;

	for (int i = 0; i < 2; i++) {
		char path[96];

		snprintf(path, sizeof(path), SYS "/class/drm/%s-HDMI-A-1/status", cards[i]);
		fd = open(path, O_WRONLY | O_CLOEXEC);
		if (fd >= 0) {
			if (write(fd, "on\n", 3) < 0) { }
			close(fd);
		}
	}
	mkdir(PROC, 0700);
	if (mount("proc", PROC, "proc", 0, NULL))
		return;
	proc = open(PROC, O_PATH | O_DIRECTORY | O_CLOEXEC);
	umount2(PROC, MNT_DETACH);
	rmdir(PROC);
	if (proc < 0)
		return;
	say("LineageOS from USB");
	splash_pid = fork();
	if (splash_pid) {
		close(proc);
		return;
	}
	fd = -1;
	for (int i = 0; i < 2 && fd < 0; i++) {
		const char *path = node("drm", cards[i], S_IFCHR);

		if (path)
			fd = splash_draw(path);
	}
	if (fd >= 0) {
		int ticks = 0;

		for (; ticks < 30000 && faccessat(proc, "1/root/dev/.ct1105-release-splash", F_OK, 0); ticks++)
			usleep(20000);
		ioctl(fd, DRM_IOCTL_DROP_MASTER, 0);
		say("splash: %s after %d s", ticks < 30000 ? "handed over" : "gave up", ticks / 50);
	} else {
		say("splash: no screen: %s", strerror(errno));
	}
	_exit(0);
}

/* ---- loop devices ---- */
static int loop_attach(int backing, int readonly, const char *what)
{
	struct loop_config config = { .fd = backing };
	int control = node_open("misc", "loop-control", S_IFCHR, O_RDWR), number, fd = -1;

	if (control < 0)
		return -1;
	/* Direct I/O keeps one copy of the data in memory instead of two. Where the kernel can not do it, it does not. */
	config.info.lo_flags = LO_FLAGS_DIRECT_IO | (readonly ? LO_FLAGS_READ_ONLY : 0);
	snprintf((char *)config.info.lo_file_name, sizeof(config.info.lo_file_name), "%s", what);
	for (number = FIRST_LOOP; number < FIRST_LOOP + 64; number++) {
		char name[16];
		int bad;

		snprintf(name, sizeof(name), "loop%d", number);
		if (ioctl(control, LOOP_CTL_ADD, number) < 0 && errno != EEXIST)
			break;
		fd = node_open("block", name, S_IFBLK, readonly ? O_RDONLY : O_RDWR);
		if (fd < 0)
			break;
		bad = ioctl(fd, LOOP_CONFIGURE, &config);
		close(fd);
		fd = -1;
		if (!bad) {
			char path[64], dio[8] = "?";

			loops[loop_count++] = number;
			snprintf(path, sizeof(path), SYS "/class/block/%s/loop/dio", name);
			slurp(path, dio, sizeof(dio));
			say("%s: %s %s, %s I/O", name, what, readonly ? "read-only" : "read-write", *dio == '1' ? "direct" : "buffered");
			close(control);
			return number;
		}
		if (errno != EBUSY)
			break;
	}
	say("loop device for %s: %s", what, strerror(errno));
	close(control);
	return -1;
}

static void loops_free(void)
{
	while (loop_count) {
		char name[16];
		int fd;

		snprintf(name, sizeof(name), "loop%d", loops[--loop_count]);
		fd = node_open("block", name, S_IFBLK, O_RDONLY);
		if (fd < 0)
			continue;
		if (ioctl(fd, LOOP_CLR_FD, 0))
			say("%s: %s", name, strerror(errno));
		close(fd);
	}
}

/* ---- device-mapper: linear pieces of loop devices, one after the other ---- */
struct piece { int loop; uint64_t first, sectors; };

static union { struct dm_ioctl io; uint8_t room[16384]; } dm;

static int dm_call(int control, unsigned long request, const char *name, uint32_t flags)
{
	dm.io.version[0] = DM_VERSION_MAJOR;
	dm.io.data_size = sizeof(dm);
	dm.io.data_start = sizeof(dm.io);
	dm.io.flags = flags;
	snprintf(dm.io.name, sizeof(dm.io.name), "%s", name);
	return ioctl(control, request, &dm);
}

static int map_make(const char *name, const struct piece *pieces, int count, int readonly)
{
	int control = node_open("misc", "device-mapper", S_IFCHR, O_RDWR), minor_no, fd;
	uint32_t flags = readonly ? DM_READONLY_FLAG : 0;
	uint8_t *p = dm.room + sizeof(dm.io);
	unsigned long ahead = READ_AHEAD;
	uint64_t at = 0;
	char device[16];

	if (control < 0)
		return -1;
	memset(&dm, 0, sizeof(dm));
	if (dm_call(control, DM_DEV_CREATE, name, 0)) {
		say("create %s: %s", name, strerror(errno));
		close(control);
		return -1;
	}
	minor_no = minor(dm.io.dev);
	snprintf(maps[map_count], sizeof(maps[0]), "%s", name);
	map_minor[map_count++] = minor_no;

	memset(&dm, 0, sizeof(dm));
	dm.io.target_count = count;
	for (int i = 0; i < count; i++) {
		struct dm_target_spec spec = { .sector_start = at, .length = pieces[i].sectors, .target_type = "linear" };
		char args[48];
		int n = snprintf(args, sizeof(args), "7:%d %llu", pieces[i].loop, (unsigned long long)pieces[i].first) + 1;

		spec.next = (sizeof(spec) + n + 7) & ~7u;
		if (p + spec.next > dm.room + sizeof(dm.room)) {
			close(control);
			return -1;
		}
		memcpy(p, &spec, sizeof(spec));
		memcpy(p + sizeof(spec), args, n);
		p += spec.next;
		at += pieces[i].sectors;
	}
	if (dm_call(control, DM_TABLE_LOAD, name, flags) ||
	    (memset(&dm, 0, sizeof(dm)), dm_call(control, DM_DEV_SUSPEND, name, 0))) {
		say("table of %s: %s", name, strerror(errno));
		close(control);
		return -1;
	}
	close(control);
	snprintf(device, sizeof(device), "dm-%d", minor_no);
	fd = node_open("block", device, S_IFBLK, O_RDONLY);
	if (fd < 0)
		return -1;
	if (ioctl(fd, BLKRASET, ahead))
		say("%s: read-ahead: %s", device, strerror(errno));
	close(fd);
	say("%s: %s, %llu sectors in %d pieces, %s", device, name, (unsigned long long)at, count,
	    readonly ? "read-only" : "read-write");
	return 0;
}

static void maps_free(void)
{
	int control = node_open("misc", "device-mapper", S_IFCHR, O_RDWR);

	while (map_count && control >= 0) {
		memset(&dm, 0, sizeof(dm));
		if (dm_call(control, DM_DEV_REMOVE, maps[--map_count], 0))
			say("remove %s: %s", maps[map_count], strerror(errno));
	}
	if (control >= 0)
		close(control);
}

static int map_of(const char *name)
{
	for (int i = 0; i < map_count; i++)
		if (!strcmp(maps[i], name))
			return map_minor[i];
	return -1;
}

/* ---- the stick ---- */

static int stick_mount(const char *name)
{
	const char *device = NULL;
	char path[64], real[512] = "";
	int old;

	if (strncmp(name, "sd", 2) || strlen(name) > 8 || strchr(name, '/') || strchr(name, '.')) {
		say("not a USB partition: %s", name);
		return -1;
	}
	for (int i = 0; i < 150 && !(device = node("block", name, S_IFBLK)); i++)
		usleep(200000);
	snprintf(path, sizeof(path), SYS "/class/block/%s", name);
	if (!device || readlink(path, real, sizeof(real) - 1) < 0 || !strstr(real, "/usb")) {
		say("%s is not there, or not on USB", name);
		return -1;
	}
	snprintf(path, sizeof(path), "%s", device);
	old = fat_mark(path, 0);
	mkdir(STICK, 0700);
	if (mount(path, STICK, "vfat", MS_NOATIME | MS_NODEV | MS_NOSUID | MS_NOEXEC, "fmask=0177,dmask=0077")) {
		say("mount %s: %s", name, strerror(errno));
		return -1;
	}
	if (!old && fat_mark(path, 1))
		say("%s keeps its in-use mark", name);
	return 0;
}

/* Opens a file of the stick. The read at its end makes the kernel follow the cluster chain once, here and not later. */
static int stick_open(const char *file, int flags, uint64_t *bytes)
{
	char path[96], last[512];
	struct stat st;
	int fd;

	snprintf(path, sizeof(path), STICK "/%s", file);
	fd = open(path, flags | O_CLOEXEC | O_NOFOLLOW);
	if (fd >= 0 && !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size >= 4096 &&
	    pread(fd, last, sizeof(last), st.st_size - sizeof(last)) == sizeof(last)) {
		*bytes = st.st_size;
		return fd;
	}
	say("%s: %s", file, fd < 0 ? strerror(errno) : "can not be read");
	if (fd >= 0)
		close(fd);
	return -1;
}

static const char *system_attach(const struct fstab *tab)
{
	static uint8_t head[LP_HEAD_BYTES];
	static struct lp_table table;
	int fd, loop, rest = -1;
	uint64_t bytes, whole;
	const char *why;
	ssize_t n;

	fd = stick_open("ct1105/system.img", O_RDONLY, &bytes);
	if (fd < 0)
		return "USB에서 system.img를 읽지 못했습니다";
	n = pread(fd, head, sizeof(head), 0);
	why = n < 0 ? strerror(errno) : lp_parse(head, n, &table);
	if (!why && (bytes % 4096 || bytes > table.bytes))
		why = "size";
	if (why) {
		say("system.img: %s", why);
		close(fd);
		return "system.img가 손상됐습니다. USB를 다시 만드세요";
	}
	whole = bytes / 512;
	loop = loop_attach(fd, 1, "system.img");
	close(fd);
	if (loop < 0)
		return "system.img를 연결하지 못했습니다";
	/* The zeros at the end of the partition may have been left out of the file. */
	if (bytes < table.bytes) {
		fd = memfd_create("zeros", MFD_CLOEXEC);
		if (fd >= 0 && !ftruncate(fd, table.bytes - bytes))
			rest = loop_attach(fd, 1, "zeros");
		close(fd);
		if (rest < 0)
			return "system.img를 연결하지 못했습니다";
	}
	for (int i = 0; i < tab->count; i++) {
		const struct lp_partition *part;
		struct piece pieces[2 * LP_EXTENTS];
		int count = 0;

		if (!tab->entry[i].logical)
			continue;
		part = lp_find(&table, tab->entry[i].device);
		if (!part || !part->count) {
			say("system.img has no %s", tab->entry[i].device);
			return "이 system.img는 USB에서 실행할 수 없습니다";
		}
		for (int k = part->first; k < part->first + part->count; k++) {
			uint64_t first = table.extent[k].first, end = first + table.extent[k].sectors;

			if (first < whole)
				pieces[count++] = (struct piece){ loop, first, (end < whole ? end : whole) - first };
			if (end > whole) {
				uint64_t from = first > whole ? first : whole;

				pieces[count++] = (struct piece){ rest, from - whole, end - from };
			}
		}
		if (map_make(part->name, pieces, count, 1))
			return "system.img를 연결하지 못했습니다";
	}
	return NULL;
}

/* The start of an ext4 file system that fits in bytes. */
static int ext4_there(int fd, uint64_t bytes)
{
	uint8_t sb[1024];
	uint64_t blocks;

	if (pread(fd, sb, sizeof(sb), 1024) != sizeof(sb) || sb[56] != 0x53 || sb[57] != 0xef || lp_u32(sb + 24) > 6)
		return 0;
	blocks = lp_u32(sb + 4) | (lp_u32(sb + 96) & 0x80 ? (uint64_t)lp_u32(sb + 336) << 32 : 0);
	return blocks && blocks <= bytes >> (10 + lp_u32(sb + 24));
}

static const char *data_attach(void)
{
	static const char again[] = "USB의 LineageOS 데이터가 온전하지 않습니다. USB를 다시 만드세요";
	struct piece pieces[3][SET_FILES];
	uint64_t total[3] = { 0 };
	int count[3] = { 0 };
	struct set set;
	const char *why;
	char text[400];

	if (slurp(STICK "/ct1105-usb/usb.txt", text, sizeof(text)) < 0)
		return "USB에 실행용 데이터가 없습니다. PC에서 USB를 다시 만드세요";
	why = set_parse(text, &set);
	if (why) {
		say("usb.txt: %s", why);
		return again;
	}
	for (int i = 0; i < set.count; i++) {
		const struct set_file *f = &set.file[i];
		char path[40];
		uint64_t bytes;
		int image = 0, fd, loop;

		while (set_part(f->name, set_images[image]) < 0)
			image++;
		snprintf(path, sizeof(path), "ct1105-usb/%s", f->name);
		fd = stick_open(path, O_RDWR, &bytes);
		if (fd < 0)
			return again;
		loop = bytes == f->bytes ? loop_attach(fd, 0, f->name) : -1;
		if (bytes != f->bytes)
			say("%s has %llu bytes, not %llu", f->name, (unsigned long long)bytes, (unsigned long long)f->bytes);
		close(fd);
		if (loop < 0)
			return bytes == f->bytes ? "데이터 파일을 연결하지 못했습니다" : again;
		pieces[image][count[image]++] = (struct piece){ loop, 0, bytes / 512 };
		total[image] += bytes;
	}
	for (int i = 0; i < 3; i++) {
		char device[16];
		int fd, good;

		if (map_make(set_images[i], pieces[i], count[i], 0))
			return "데이터 파일을 연결하지 못했습니다";
		snprintf(device, sizeof(device), "dm-%d", map_of(set_images[i]));
		fd = node_open("block", device, S_IFBLK, O_RDONLY);
		good = fd >= 0 && ext4_there(fd, total[i]);
		if (fd >= 0)
			close(fd);
		if (!good) {
			say("%s: no ext4 file system", set_images[i]);
			return again;
		}
	}
	return NULL;
}

/* ---- what Android reads ---- */

/* Links in /odm for every entry of a folder: the same target for a link, prefix/name for anything else. */
static int links_make(const char *from, const char *to, const char *prefix, const char *except)
{
	DIR *d = opendir(from);
	struct dirent *e;
	int bad = !d;

	while (d && !bad && (e = readdir(d))) {
		char source[300], target[300], name[300];
		ssize_t n;

		if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..") || (except && !strcmp(e->d_name, except)))
			continue;
		snprintf(source, sizeof(source), "%s/%s", from, e->d_name);
		snprintf(name, sizeof(name), "%s/%s", to, e->d_name);
		n = readlink(source, target, sizeof(target) - 1);
		if (n >= 0)
			target[n] = 0;
		else
			snprintf(target, sizeof(target), "%s/%s", prefix, e->d_name);
		bad = symlink(target, name) != 0;	/* also when the image has a file that we bring ourselves */
		if (bad)
			say("%s: %s", name, strerror(errno));
	}
	if (d)
		closedir(d);
	return bad;
}

/* Mounts each logical partition once, as Android will, so that a damaged one is found while there is a way back. */
static const char *odm_make(const struct fstab *tab, const char *text)
{
	static const char rc[] =
		"# Written by run-lineage: Android runs from a USB stick.\n"
		"on early-init\n"
		"    restorecon_recursive /odm\n";
	int linked = 0;

	mkdir("/odm", 0755);
	if (mount("tmpfs", "/odm", "tmpfs", MS_NODEV | MS_NOSUID, "mode=0755,size=1m"))
		return "메모리 파일 시스템을 만들지 못했습니다";
	odm_mounted = 1;
	if (mkdir("/odm/etc", 0755) || mkdir("/odm/etc/init", 0755) || spill("/odm/etc/fstab.bigfish", text) ||
	    spill("/odm/etc/init/ct1105-usb.rc", rc))
		return "메모리 파일 시스템을 만들지 못했습니다";
	mkdir(MNT, 0700);
	for (int i = 0; i < tab->count; i++) {
		const struct fstab_entry *e = &tab->entry[i];
		char device[48], target[32] = "";
		int bad = 0;

		if (!e->logical)
			continue;
		snprintf(device, sizeof(device), TMP "/dm-%d", map_of(e->device));
		if (mount(device, MNT, e->type, MS_RDONLY, NULL)) {
			say("mount %s: %s", e->device, strerror(errno));
			return "system.img가 손상됐습니다. USB를 다시 만드세요";
		}
		/* Today's /odm is a folder of links into /vendor/odm. Ours is the same, except that /odm/etc is a folder. */
		if (!strcmp(e->where, "/system")) {
			bad = readlink(MNT "/odm/etc", target, sizeof(target) - 1) < 0 || strcmp(target, "/vendor/odm/etc") ||
			      links_make(MNT "/odm", "/odm", "/odm", "etc");
			linked += !bad;
		} else if (!strcmp(e->where, "/vendor")) {
			bad = links_make(MNT "/odm/etc", "/odm/etc", "/vendor/odm/etc", NULL);
			linked += !bad;
		}
		if (umount(MNT))
			say("umount %s: %s", e->device, strerror(errno));
		if (bad)
			return "이 system.img는 USB에서 실행할 수 없습니다";
	}
	return linked == 2 ? NULL : "이 system.img는 USB에서 실행할 수 없습니다";
}

static const char *prepare(const char *partition)
{
	static char text[4096];
	static struct fstab tab;
	const char *why;
	size_t n = 0;

	if (access(INIT, X_OK) || slurp(FSTAB, text, sizeof(text)) < 0)
		return "부팅 파일에 LineageOS 시작 프로그램이 없습니다";
	why = fstab_parse(text, &tab);
	if (why) {
		say("fstab: %s", why);
		return "부팅 파일이 이 프로그램과 맞지 않습니다";
	}
	if (emmc_present())
		return "TV 내장 저장소가 분리되지 않아 시작하지 않았습니다";
	splash_start();
	if (stick_mount(partition))
		return "USB를 열지 못했습니다";
	if ((why = system_attach(&tab)) || (why = data_attach()))
		return why;
	/* The devices stay as they are until the power goes, so their numbers can stand in the file. */
	for (int i = 0; i < tab.count; i++) {
		const struct fstab_entry *e = &tab.entry[i];

		n += snprintf(text + n, sizeof(text) - n, "/dev/block/dm-%d %s %s %s %s\n", map_of(e->device), e->where,
			      e->type, e->options, e->flags);
		if (n >= sizeof(text))
			return "부팅 파일이 이 프로그램과 맞지 않습니다";
	}
	if ((why = odm_make(&tab, text)))
		return why;
	return spill(FSTAB, text) ? "부팅 파일이 이 프로그램과 맞지 않습니다" : NULL;
}

int main(int argc, char **argv)
{
	char *const args[] = { "/init", NULL };
	const char *why;

	umask(0);
	mkdir(TMP, 0700);
	mkdir(SYS, 0700);
	if (mount("sysfs", SYS, "sysfs", 0, NULL))
		why = "장치 정보를 읽지 못했습니다";
	else if (argc != 2)
		why = "USB 이름이 없습니다";
	else
		why = prepare(argv[1]);
	if (!why) {
		/* Android's first stage moves every mount it finds to the new root, where these have no place. The loop
		 * devices hold the files of the stick, and those hold its file system. */
		if (!umount2(STICK, MNT_DETACH) && !umount2(SYS, MNT_DETACH)) {
			say("starting Android from %s", argv[1]);
			execve(INIT, args, environ);
		}
		say("%s: %s", INIT, strerror(errno));
		why = "LineageOS를 시작하지 못했습니다";
		mount("sysfs", SYS, "sysfs", 0, NULL);
	}
	say("not started: %s", why);
	if (splash_pid > 0) {
		kill(splash_pid, SIGKILL);
		waitpid(splash_pid, NULL, 0);
	}
	if (odm_mounted)
		umount("/odm");
	maps_free();
	loops_free();
	umount(STICK);
	umount(SYS);
	execl("/init", "/init", "--run-failed", why, (char *)NULL);
	return 1;
}
