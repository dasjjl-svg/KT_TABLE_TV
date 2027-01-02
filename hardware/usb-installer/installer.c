// SPDX-License-Identifier: MIT
/*
 * CT1105 USB installer: boot from the USB stick, draw on the panel, take the remote, report what is on the
 * TV, back the internal storage up to the stick, install the system from it, put the stock system
 * back, or hand over to a system that runs from the stick.
 *
 * The TV is written in two places only, and only after the person confirms: by the install, through
 * target_open(), and by the stock restore, through stock_write() in stock.h. Everything else opens
 * the TV's storage read-only. The backups write their own folders on the USB stick.
 *
 * It runs as PID 1 (/init) from the initramfs of the installer boot image. The kernel has no
 * devtmpfs, so device nodes are made from sysfs.
 */
#define _GNU_SOURCE
#include "usb_model.h"
#include "usb_layout.h"
#include "digest.h"
#include <dirent.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/fs.h>
#include <linux/input.h>
#include <poll.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/sysmacros.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>

struct glyph { uint32_t cp; uint16_t w, h; int16_t x, y; uint16_t adv; uint32_t off; };
struct font { int px, ascent, line, count; const struct glyph *glyphs; const uint8_t *alpha; };
#include "font_data.h"
#include "logo_data.h"

#define C_BG 0x10151b
#define C_PANEL 0x1d2630
#define C_TEXT 0xf1f4f7
#define C_DIM 0x93a0ad
#define C_OK 0x39b86f
#define C_WARN 0xe0a030
#define C_BAD 0xe05555
#define C_ACCENT 0x3b82f6

/* First 128 KiB of bootargs1 on a stock CT1105-SB (fastboot 3.3.0-00119): the signed boot environment. */
#define STOCK_P1_SHA256 "f42b1cd1e62a8807"
#define BW_P1_SHA256 "63c8b7c898b9f8bd78b631deb2389dd1c6f8e94e75ebb958e537af9a5a5e1a39"
#define BW_ENV_SHA256 "8bc45eae4ada05877d39143a0f62f8d0282a8acd4bf88a370c183e1327d75d22"
#define ENV_BYTES 0x10000
#define USB_DIR "/usb"
#define VERSION "v1.1.8"
#define RUN_FILE USB_DIR "/ct1105-run.txt"	/* "lineage" or "ha": what this stick starts by itself */
#define MIB (1024u * 1024u)
#define BLOCK (4 * MIB)			/* read and write unit */
#define PIECE (256ull * MIB)		/* backup file size; far below the 4 GiB limit of FAT32 */

/* ---- log ---- */
static void say(const char *format, ...)
{
	char line[512];
	va_list args;
	int n = snprintf(line, sizeof(line), "<4>ct1105-install: ");

	va_start(args, format);
	n += vsnprintf(line + n, sizeof(line) - n - 1, format, args);
	va_end(args);
	if (n > (int)sizeof(line) - 2)
		n = sizeof(line) - 2;
	line[n++] = '\n';
	int fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
	if (fd >= 0) {
		if (write(fd, line, n) < 0) { }
		close(fd);
	}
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

/* ---- device nodes from sysfs (no devtmpfs in this kernel) ---- */
static void make_nodes(const char *kind, mode_t type)
{
	char dir[64], path[384], text[1024], node[256];
	struct dirent *e;
	DIR *d;

	snprintf(dir, sizeof(dir), "/sys/dev/%s", kind);
	d = opendir(dir);
	if (!d)
		return;
	while ((e = readdir(d))) {
		unsigned major_no, minor_no;
		char *name, *end, *slash;

		if (sscanf(e->d_name, "%u:%u", &major_no, &minor_no) != 2)
			continue;
		snprintf(path, sizeof(path), "%s/%s/uevent", dir, e->d_name);
		if (slurp(path, text, sizeof(text)) < 0 || !(name = strstr(text, "DEVNAME=")))
			continue;
		name += 8;
		if ((end = strchr(name, '\n')))
			*end = 0;
		snprintf(node, sizeof(node), "/dev/%s", name);
		for (slash = node + 5; (slash = strchr(slash, '/')); slash++) {
			*slash = 0;
			mkdir(node, 0755);
			*slash = '/';
		}
		if (mknod(node, type | 0600, makedev(major_no, minor_no)) && errno != EEXIST)
			say("mknod %s: %s", node, strerror(errno));
	}
	closedir(d);
}

static void refresh_nodes(void)
{
	make_nodes("char", S_IFCHR);
	make_nodes("block", S_IFBLK);
}

/* ---- screen: one DRM dumb buffer, drawn through a shadow copy ---- */
static struct { int fd, w, h, pitch; uint32_t fb, *map, *shadow; size_t size; } scr = { .fd = -1 };

static int screen_try(const char *path)
{
	uint32_t conn_ids[8] = { 0 }, crtc_ids[8] = { 0 }, enc_ids[8] = { 0 }, fb_ids[8] = { 0 };
	struct drm_mode_card_res res = { .connector_id_ptr = (uintptr_t)conn_ids, .crtc_id_ptr = (uintptr_t)crtc_ids,
		.encoder_id_ptr = (uintptr_t)enc_ids, .fb_id_ptr = (uintptr_t)fb_ids,
		.count_connectors = 8, .count_crtcs = 8, .count_encoders = 8, .count_fbs = 8 };
	struct drm_mode_modeinfo modes[32], mode;
	struct drm_mode_get_connector conn = { .modes_ptr = (uintptr_t)modes, .count_modes = 32 };
	struct drm_mode_create_dumb dumb = { .bpp = 32 };
	struct drm_mode_fb_cmd fb = { .bpp = 32, .depth = 24 };
	struct drm_mode_map_dumb map = { 0 };
	struct drm_mode_crtc crtc = { 0 };
	int fd = open(path, O_RDWR | O_CLOEXEC);

	if (fd < 0)
		return -1;
	if (ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &res) || !res.count_connectors || !res.count_crtcs)
		goto fail;
	conn.connector_id = conn_ids[0];
	if (ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, &conn) || !conn.count_modes)
		goto fail;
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
	fb.handle = dumb.handle;
	map.handle = dumb.handle;
	if (ioctl(fd, DRM_IOCTL_MODE_ADDFB, &fb) || ioctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &map))
		goto fail;
	scr.map = mmap(NULL, dumb.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, map.offset);
	if (scr.map == MAP_FAILED)
		goto fail;
	scr.shadow = malloc(dumb.size);
	if (!scr.shadow)
		goto fail;
	memset(scr.map, 0, dumb.size);
	crtc.crtc_id = crtc_ids[0];
	crtc.fb_id = fb.fb_id;
	crtc.set_connectors_ptr = (uintptr_t)&conn_ids[0];
	crtc.count_connectors = 1;
	crtc.mode = mode;
	crtc.mode_valid = 1;
	if (ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &crtc)) {
		say("%s: SETCRTC: %s", path, strerror(errno));
		goto fail;
	}
	scr.fd = fd;
	scr.fb = fb.fb_id;
	scr.w = dumb.width;
	scr.h = dumb.height;
	scr.pitch = dumb.pitch / 4;
	scr.size = dumb.size;
	say("screen %s %dx%d", path, scr.w, scr.h);
	return 0;
fail:
	close(fd);
	return -1;
}

static void screen_open(void)
{
	static const char *force[] = { "/sys/class/drm/card1-HDMI-A-1/status", "/sys/class/drm/card0-HDMI-A-1/status" };
	static const char *cards[] = { "/dev/dri/card1", "/dev/dri/card0" };

	for (unsigned i = 0; i < 2; i++) {
		int fd = open(force[i], O_WRONLY | O_CLOEXEC);

		if (fd >= 0) {
			if (write(fd, "on\n", 3) < 0) { }
			close(fd);
		}
	}
	for (int attempt = 0; attempt < 50 && scr.fd < 0; attempt++) {
		refresh_nodes();
		for (unsigned i = 0; i < 2 && scr.fd < 0; i++)
			screen_try(cards[i]);
		if (scr.fd < 0)
			usleep(100000);
	}
	if (scr.fd < 0)
		say("no screen; continuing with the kernel log only");
}

static void flush(void)
{
	struct drm_mode_fb_dirty_cmd dirty = { .fb_id = scr.fb };

	if (scr.fd < 0)
		return;
	memcpy(scr.map, scr.shadow, scr.size);
	ioctl(scr.fd, DRM_IOCTL_MODE_DIRTYFB, &dirty);	/* not every driver needs or accepts it */
}

static void rect(int x, int y, int w, int h, uint32_t color)
{
	if (!scr.shadow)
		return;
	for (int j = y < 0 ? 0 : y; j < y + h && j < scr.h; j++)
		for (int i = x < 0 ? 0 : x; i < x + w && i < scr.w; i++)
			scr.shadow[j * scr.pitch + i] = color;
}

static const struct font *font_for(int px)
{
	const struct font *best = &fonts[0];

	for (unsigned i = 0; i < sizeof(fonts) / sizeof(fonts[0]); i++)
		if (abs(fonts[i].px - px) < abs(best->px - px))
			best = &fonts[i];
	return best;
}

static const struct glyph *glyph_for(const struct font *f, uint32_t cp)
{
	int lo = 0, hi = f->count - 1;

	while (lo <= hi) {
		int mid = (lo + hi) / 2;

		if (f->glyphs[mid].cp == cp)
			return &f->glyphs[mid];
		if (f->glyphs[mid].cp < cp)
			lo = mid + 1;
		else
			hi = mid - 1;
	}
	return cp == '?' ? NULL : glyph_for(f, '?');
}

static uint32_t next_cp(const char **s)
{
	const unsigned char *p = (const unsigned char *)*s;
	uint32_t cp = *p++;
	int more = cp >= 0xf0 ? 3 : cp >= 0xe0 ? 2 : cp >= 0xc0 ? 1 : 0;

	if (more)
		cp &= 0x3f >> more;
	while (more-- && (*p & 0xc0) == 0x80)
		cp = cp << 6 | (*p++ & 0x3f);
	*s = (const char *)p;
	return cp;
}

/* Draws one line with its top at y; returns the x after the last glyph. */
static int text(int x, int y, int px, uint32_t color, const char *s)
{
	const struct font *f = font_for(px);

	while (*s) {
		const struct glyph *g = glyph_for(f, next_cp(&s));

		if (!g)
			continue;
		for (int j = 0; j < g->h && scr.shadow; j++) {
			int py = y + g->y + j;

			if (py < 0 || py >= scr.h)
				continue;
			for (int i = 0; i < g->w; i++) {
				int qx = x + g->x + i;
				uint32_t a = f->alpha[g->off + j * g->w + i], *dst;

				if (!a || qx < 0 || qx >= scr.w)
					continue;
				dst = &scr.shadow[py * scr.pitch + qx];
				*dst = ((((color >> 16 & 255) * a + (*dst >> 16 & 255) * (255 - a)) / 255) << 16) |
				       ((((color >> 8 & 255) * a + (*dst >> 8 & 255) * (255 - a)) / 255) << 8) |
				       (((color & 255) * a + (*dst & 255) * (255 - a)) / 255);
			}
		}
		x += g->adv;
	}
	return x;
}

static int text_width(int px, const char *s)
{
	const struct font *f = font_for(px);
	int w = 0;

	while (*s) {
		const struct glyph *g = glyph_for(f, next_cp(&s));

		if (g)
			w += g->adv;
	}
	return w;
}

#include "backlight.h"

/* ---- input: every /dev/input/event* ---- */
enum { K_NONE, K_PREV, K_NEXT, K_OK };
static struct pollfd inputs[16];
static int input_count, key_any;	/* key_any: some key was pressed, also one that has no meaning here */

static void input_scan(void)
{
	char path[64];

	for (int i = 0; i < input_count; i++)
		close(inputs[i].fd);
	input_count = 0;
	refresh_nodes();
	for (int i = 0; i < 16; i++) {
		snprintf(path, sizeof(path), "/dev/input/event%d", i);
		int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);

		if (fd >= 0)
			inputs[input_count++] = (struct pollfd){ .fd = fd, .events = POLLIN };
	}
}

static int key_wait(int timeout_ms)
{
	struct input_event ev;

	if (poll(inputs, input_count, timeout_ms) <= 0)
		return K_NONE;
	for (int i = 0; i < input_count; i++) {
		if (inputs[i].revents & (POLLERR | POLLHUP | POLLNVAL)) {
			input_scan();
			return K_NONE;
		}
		while (read(inputs[i].fd, &ev, sizeof(ev)) == sizeof(ev)) {
			if (ev.type != EV_KEY || ev.value != 1)
				continue;
			key_any = 1;
			switch (ev.code) {
			case KEY_UP: case KEY_LEFT: case KEY_VOLUMEUP: case KEY_CHANNELUP:
				return K_PREV;
			case KEY_DOWN: case KEY_RIGHT: case KEY_VOLUMEDOWN: case KEY_CHANNELDOWN: case KEY_TAB:
				return K_NEXT;
			case KEY_OK: case KEY_ENTER: case KEY_KPENTER: case KEY_SELECT: case KEY_SPACE:
			case KEY_VIDEO_NEXT:	/* the source key on the body of a CT1105-BW */
				return K_OK;
			}
		}
	}
	return K_NONE;
}

/* ---- what is on the TV (everything opened read-only) ---- */
struct line { uint32_t color; char label[64], value[200]; };
static struct line report[12];
static int report_count;

static void add(uint32_t color, const char *label, const char *format, ...)
{
	struct line *l = &report[report_count < 12 ? report_count++ : 11];
	va_list args;

	l->color = color;
	snprintf(l->label, sizeof(l->label), "%s", label);
	va_start(args, format);
	vsnprintf(l->value, sizeof(l->value), format, args);
	va_end(args);
	say("%s: %s", l->label, l->value);
}

/* Partition number by the name the kernel got from blkdevparts; 0 if there is none. */
static int part_by_name(const char *name)
{
	char path[96], text[512], want[64];

	snprintf(want, sizeof(want), "PARTNAME=%s\n", name);
	for (int n = 1; n < 40; n++) {
		snprintf(path, sizeof(path), "/sys/class/block/mmcblk0p%d/uevent", n);
		if (slurp(path, text, sizeof(text)) > 0 && strstr(text, want))
			return n;
	}
	return 0;
}

static int part_read(const char *name, uint8_t *buf, size_t len)
{
	char path[64];
	int n = part_by_name(name), fd;
	size_t got = 0;

	if (!n)
		return -1;
	snprintf(path, sizeof(path), "/dev/mmcblk0p%d", n);
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0) {	/* Android's layout, for --render */
		snprintf(path, sizeof(path), "/dev/block/mmcblk0p%d", n);
		fd = open(path, O_RDONLY | O_CLOEXEC);
	}
	if (fd < 0)
		return -1;
	while (got < len) {
		ssize_t r = read(fd, buf + got, len - got);

		if (r <= 0)
			break;
		got += r;
	}
	close(fd);
	return got == len ? 0 : -1;
}

static const char *env_get(const uint8_t *env, const char *key)
{
	size_t klen = strlen(key);

	for (const char *p = (const char *)env + 4; *p && p < (const char *)env + ENV_BYTES - 1; p += strlen(p) + 1)
		if (!strncmp(p, key, klen) && p[klen] == '=')
			return p + klen + 1;
	return NULL;
}

static char usb_dev[32];

static int usb_gone(void)
{
	char path[64];

	snprintf(path, sizeof(path), "/sys/class/block/%s", usb_dev);
	return usb_dev[0] && strcmp(usb_dev, "none") && access(path, F_OK);
}

/* With more than one drive in the TV, the one with our boot image is the right one; otherwise the first. */
static int usb_mount_pass(int any)
{
	static const char *types[] = { "vfat", "exfat" };
	char path[64];
	struct dirent *e;
	DIR *d = opendir("/sys/class/block");

	while (d && (e = readdir(d)) && !usb_dev[0]) {
		if (strncmp(e->d_name, "sd", 2))
			continue;
		snprintf(path, sizeof(path), "/dev/%s", e->d_name);
		for (unsigned t = 0; t < 2; t++) {
			if (mount(path, USB_DIR, types[t], MS_RDONLY | MS_NOATIME, t ? "" : "utf8"))
				continue;
			if (any || !access(USB_DIR "/ct1105.img", F_OK) || !access(USB_DIR "/kttvboot.img", F_OK))
				snprintf(usb_dev, sizeof(usb_dev), "%s", e->d_name);
			else
				umount(USB_DIR);
			break;
		}
	}
	if (d)
		closedir(d);
	return usb_dev[0] ? 0 : -1;
}

static int usb_mount(void)
{

	if (usb_gone()) {
		say("the USB stick %s is gone", usb_dev);
		umount2(USB_DIR, MNT_DETACH);
		usb_dev[0] = 0;
	}
	if (usb_dev[0])
		return 0;
	refresh_nodes();
	return usb_mount_pass(0) ? usb_mount_pass(1) : 0;
}

/* The stick is mounted read-only except while a backup is being written. */
static int usb_writable(int on)
{
	if (!usb_dev[0])
		return -1;
	if (!on)
		sync();
	return mount(NULL, USB_DIR, NULL, MS_REMOUNT | MS_NOATIME | (on ? 0 : MS_RDONLY), NULL);
}

static int fail(const char *format, ...);

/* Mounts the stick again, so that the next read comes from the stick and not from the page cache. */
static int usb_reopen(void)
{
	char before[sizeof(usb_dev)];

	if (usb_writable(0) || umount(USB_DIR))
		return fail("USB를 다시 붙이지 못했습니다: %s", strerror(errno));
	memcpy(before, usb_dev, sizeof(before));
	usb_dev[0] = 0;
	if (usb_mount() || strcmp(before, usb_dev))
		return fail("USB를 다시 붙이지 못했습니다");
	return 0;
}

static int full_read(int fd, uint8_t *buf, size_t len, uint64_t offset);
static void stock_report(void);

/* ---- which board this is ---- */
/* Two files that the CT1105-BW images need and that stay KT's: every TV gives its own copy. */
enum { BW_BL31, BW_WIFI };
static const struct { uint64_t emmc; uint32_t size; const char *sha; } bw_stock[] = {
	[BW_BL31] = { 1421ull * MIB + 24712, 36904, "b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d" },
	[BW_WIFI] = { 1461ull * MIB + 108687360, 8124, "859b59c501fae66eb8d904b5d68e19d8c4d87970a87919daddd17e58ce615b44" },
};

static int bw_stock_read(int which, uint8_t *buf)
{
	int fd = open("/dev/mmcblk0", O_RDONLY | O_CLOEXEC), bad;
	char hex[65];

	if (fd < 0)
		return -1;
	bad = full_read(fd, buf, bw_stock[which].size, bw_stock[which].emmc);
	close(fd);
	if (bad)
		return -1;
	sha256_hex(buf, bw_stock[which].size, hex);
	return strcmp(hex, bw_stock[which].sha) ? -1 : 0;
}

/*
 * The device tree only says which image was started. The signed stock settings in bootargs1, which
 * no installer changes, and the stock BL31 say which board it was started on.
 */
static int board_find(void)
{
	static uint8_t buf[2 * ENV_BYTES];
	char model[128] = "", hex[65];
	int wanted, bw;

	slurp("/proc/device-tree/model", model, sizeof(model));
	wanted = ct1105_usb_board(model);
	if (wanted == CT1105_NO_BOARD || part_read("bootargs1", buf, sizeof(buf)))
		return CT1105_NO_BOARD;
	sha256_hex(buf, sizeof(buf), hex);
	bw = !strcmp(hex, BW_P1_SHA256);
	if (wanted == CT1105_BW_BOARD)
		return bw && !bw_stock_read(BW_BL31, buf) ? CT1105_BW_BOARD : CT1105_NO_BOARD;
	return bw ? CT1105_NO_BOARD : CT1105_SB_BOARD;
}

static int board;

static void inspect(void)
{
	static uint8_t buf[2 * ENV_BYTES];
	char text[256], hex[65];
	struct utsname un;
	struct statvfs vfs;
	struct stat st;

	report_count = 0;
	if (slurp("/proc/device-tree/model", text, sizeof(text)) > 0)
		add(C_TEXT, "기기", "%s", text);
	board = board_find();
	uname(&un);
	add(C_TEXT, "설치 커널", "%s", un.release);

	if (slurp("/sys/class/block/mmcblk0/size", text, sizeof(text)) > 0) {
		int parts = 0;

		for (int n = 1; n < 40; n++) {
			char path[64];

			snprintf(path, sizeof(path), "/sys/class/block/mmcblk0p%d", n);
			parts += !access(path, F_OK);
		}
		add(parts ? C_TEXT : C_BAD, "내장 저장소", "%.1f GB, 파티션 %d개", atoll(text) * 512 / 1e9, parts);
	} else {
		add(C_BAD, "내장 저장소", "찾지 못했습니다");
	}

	if (!part_read("bootargs1", buf, sizeof(buf))) {
		sha256_hex(buf, sizeof(buf), hex);
		if (!strncmp(hex, STOCK_P1_SHA256, 16) || !strcmp(hex, BW_P1_SHA256))
			add(C_OK, "서명된 부팅 설정", "순정과 같습니다 (%.16s)", hex);
		else
			add(C_WARN, "서명된 부팅 설정", "순정과 다릅니다 (%.16s)", hex);
	} else {
		add(C_BAD, "서명된 부팅 설정", "읽지 못했습니다");
	}

	if (!part_read("bootargs2", buf, ENV_BYTES)) {
		uint32_t stored = buf[0] | buf[1] << 8 | buf[2] << 16 | (uint32_t)buf[3] << 24;
		const char *bootcmd;

		buf[ENV_BYTES - 1] = 0;
		if (stored != crc32_of(buf + 4, ENV_BYTES - 4))
			add(C_WARN, "현재 부팅 설정", "체크섬이 맞지 않습니다");
		else if (!(bootcmd = env_get(buf, "bootcmd")))
			add(C_WARN, "현재 부팅 설정", "부팅 명령이 없습니다");
		else if (strstr(bootcmd, "fatload usb"))
			add(C_OK, "현재 부팅 설정", "USB 우선");
		else
			add(C_TEXT, "현재 부팅 설정", "내장 저장소로 부팅");
	} else {
		add(C_BAD, "현재 부팅 설정", "읽지 못했습니다");
	}

	if (!part_read("misc", buf, 64)) {
		buf[63] = 0;
		buf[31] = 0;
		if (buf[0])
			add(C_WARN, "부트로더 명령", "%s / %s", (char *)buf, (char *)buf + 32);
		else
			add(C_TEXT, "부트로더 명령", "없음");
	}

	if (!usb_mount() && !statvfs(USB_DIR, &vfs)) {
		const char *image = board == CT1105_BW_BOARD ? "kttvboot.img" : "ct1105.img";
		int has_image;

		snprintf(text, sizeof(text), USB_DIR "/%s", image);
		has_image = !stat(text, &st);

		add(has_image ? C_OK : C_WARN, "USB", "%s, 전체 %.1f GB, 여유 %.1f GB, %s %s", usb_dev,
		    (double)vfs.f_blocks * vfs.f_frsize / 1e9, (double)vfs.f_bavail * vfs.f_frsize / 1e9, image,
		    has_image ? "있음" : "없음");
	} else {
		add(C_WARN, "USB", "아직 보이지 않습니다");
	}
	stock_report();
}

/* ---- pages ---- */
#define BRAND "DCInside SFF Gallery"

/* Top right of every page: the mark, then the name. */
static void brand(void)
{
	int text_x = scr.w - 120 - text_width(34, BRAND), x0 = text_x - 20 - LOGO_W, y0 = 64;

	for (int j = 0; j < LOGO_H && scr.shadow; j++)
		for (int i = 0; i < LOGO_W; i++) {
			uint32_t a = logo_alpha[j * LOGO_W + i], *dst;

			if (!a || x0 + i < 0 || x0 + i >= scr.w || y0 + j >= scr.h)
				continue;
			dst = &scr.shadow[(y0 + j) * scr.pitch + x0 + i];
			*dst = ((((C_TEXT >> 16 & 255) * a + (*dst >> 16 & 255) * (255 - a)) / 255) << 16) |
			       ((((C_TEXT >> 8 & 255) * a + (*dst >> 8 & 255) * (255 - a)) / 255) << 8) |
			       (((C_TEXT & 255) * a + (*dst & 255) * (255 - a)) / 255);
		}
	text(text_x, y0 + (LOGO_H - 34) / 2 - 6, 34, C_TEXT, BRAND);
}

static void page(const char *title, const char *subtitle)
{
	rect(0, 0, scr.w, scr.h, C_BG);
	brand();
	text(120, 70, 54, C_TEXT, title);
	text(120, 150, 34, C_DIM, subtitle);
	rect(120, 215, scr.w - 240, 2, C_PANEL);
}

/* One row at the bottom; what does not fit goes to a second row, and then the first moves up. */
static void buttons(const char *const *labels, int count, int selected)
{
	int x = 120, y = 900, width = 0;

	for (int i = 0; i < count; i++)
		width += text_width(34, labels[i]) + 96 + (i ? 32 : 0);
	if (width > scr.w - 240)
		y = 796;
	for (int i = 0; i < count; i++) {
		int w = text_width(34, labels[i]) + 96;

		if (x > 120 && x + w > scr.w - 120) {
			x = 120;
			y += 104;
		}
		rect(x, y, w, 84, i == selected ? C_ACCENT : C_PANEL);
		text(x + 48, y + 20, 34, C_TEXT, labels[i]);
		x += w + 32;
	}
}

/* Returns the chosen button. */
static int choose(const char *const *labels, int count, int selected, void (*body)(void))
{
	for (;;) {
		int key;

		body();
		buttons(labels, count, selected);
		flush();
		do
			key = key_wait(1000);
		while (key == K_NONE);
		if (key == K_OK)
			return selected;
		selected = (selected + (key == K_NEXT ? 1 : count - 1)) % count;
	}
}

static void main_body(void)
{
	int y = 240;

	page("KT 테이블TV USB 설치 " VERSION, "백업은 USB에만 저장합니다. 설치와 복원은 확인을 거친 뒤에만 TV에 씁니다.");
	for (int i = 0; i < report_count; i++, y += 58) {
		text(120, y, 34, C_DIM, report[i].label);
		text(520, y, 34, report[i].color, report[i].value);
	}
	text(120, 1010, 34, C_DIM, "리모컨 방향키로 고르고 확인을 누르세요.");
}

/* ---- backup of the internal storage to the USB stick ---- */
static double now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec / 1e9;
}

/*
 * The copy blocks for seconds at a time inside write() while the kernel flushes to a slow stick, so
 * the progress page is drawn by its own thread. Nothing else draws while that thread runs.
 */
struct job { const char *title; const char *step; char detail[200]; uint64_t done, total; double started; int running; };
static struct job job;
static pthread_mutex_t job_lock = PTHREAD_MUTEX_INITIALIZER;
static char problem[300];

static int fail(const char *format, ...)
{
	va_list args;

	va_start(args, format);
	vsnprintf(problem, sizeof(problem), format, args);
	va_end(args);
	say("failed: %s", problem);
	return -1;
}

static void *painter(void *unused)
{
	(void)unused;
	for (;;) {
		struct job j;
		char line[200];
		double elapsed;
		int width = scr.w - 240;

		pthread_mutex_lock(&job_lock);
		j = job;
		pthread_mutex_unlock(&job_lock);
		if (!j.running)
			return NULL;
		elapsed = now() - j.started;
		page(j.title, "끝날 때까지 USB와 전원을 뽑지 마세요.");
		text(120, 300, 54, C_TEXT, j.step);
		text(120, 400, 34, C_DIM, j.detail);
		rect(120, 500, width, 36, C_PANEL);
		if (j.total)
			rect(120, 500, (int)((double)width * j.done / j.total), 36, C_ACCENT);
		snprintf(line, sizeof(line), "%.0f / %.0f MB   %.1f MB/s   %d분 %02d초 지남", j.done / 1e6, j.total / 1e6,
			 elapsed > 1 ? j.done / 1e6 / elapsed : 0.0, (int)elapsed / 60, (int)elapsed % 60);
		text(120, 570, 34, C_TEXT, line);
		flush();
		usleep(250000);
	}
}

/* Runs work() behind the progress page; returns its result. */
static int job_run(const char *title, int (*work)(void))
{
	pthread_t thread;
	int painting, result;

	job = (struct job){ .title = title, .step = "준비 중", .started = now(), .running = 1 };
	painting = !pthread_create(&thread, NULL, painter, NULL);
	result = work();
	pthread_mutex_lock(&job_lock);
	job.running = 0;
	pthread_mutex_unlock(&job_lock);
	if (painting)
		pthread_join(thread, NULL);
	input_scan();		/* keys pressed meanwhile are not for the pages that come now */
	return result;
}

static void job_start(const char *step, uint64_t total)
{
	pthread_mutex_lock(&job_lock);
	job.step = step;
	job.detail[0] = 0;
	job.done = 0;
	job.total = total;
	job.started = now();
	pthread_mutex_unlock(&job_lock);
	say("%s (%llu bytes)", step, (unsigned long long)total);
}

static void job_add(uint64_t bytes)
{
	pthread_mutex_lock(&job_lock);
	job.done += bytes;
	if (job.total && job.done * 20 / job.total != (job.done - bytes) * 20 / job.total)
		say("%s %d%% after %.0f s", job.step, (int)(job.done * 100 / job.total), now() - job.started);
	pthread_mutex_unlock(&job_lock);
}

static void job_detail(const char *detail)
{
	pthread_mutex_lock(&job_lock);
	snprintf(job.detail, sizeof(job.detail), "%s", detail);
	pthread_mutex_unlock(&job_lock);
}

/* A stretch of a device: [start, start + size). */
struct source { const char *name; const char *dev; uint64_t start, size; };
static struct source sources[4];
static uint64_t skipped_start, skipped_size;
static char backup_dir[128];
static uint8_t *block;

static uint64_t dev_size(const char *sys_name)
{
	char path[96], text[32];

	snprintf(path, sizeof(path), "/sys/class/block/%s/size", sys_name);
	return slurp(path, text, sizeof(text)) > 0 ? strtoull(text, NULL, 10) * 512 : 0;
}

static uint64_t sys_number(const char *sys_name, const char *file)
{
	char path[96], text[32];

	snprintf(path, sizeof(path), "/sys/class/block/%s/%s", sys_name, file);
	return slurp(path, text, sizeof(text)) > 0 ? strtoull(text, NULL, 10) * 512 : 0;
}

/*
 * What goes into the backup: everything except the userdata partition. That partition holds only
 * accounts, apps and settings, which a factory reset recreates, and it is three quarters of the
 * storage. Returns the number of bytes to copy.
 */
static uint64_t backup_plan(void)
{
	uint64_t whole = dev_size("mmcblk0"), total = 0;
	char part[32];
	int n = part_by_name("userdata");

	skipped_start = skipped_size = 0;
	if (n) {
		snprintf(part, sizeof(part), "mmcblk0p%d", n);
		skipped_start = sys_number(part, "start");
		skipped_size = sys_number(part, "size");
		if (!skipped_start || skipped_start + skipped_size > whole)
			skipped_start = skipped_size = 0;
	}
	sources[0] = (struct source){ "mmcblk0", "/dev/mmcblk0", 0, skipped_size ? skipped_start : whole };
	sources[1] = (struct source){ "mmcblk0-after-userdata", "/dev/mmcblk0", skipped_start + skipped_size,
				      skipped_size ? whole - skipped_start - skipped_size : 0 };
	sources[2] = (struct source){ "mmcblk0boot0", "/dev/mmcblk0boot0", 0, dev_size("mmcblk0boot0") };
	sources[3] = (struct source){ "mmcblk0boot1", "/dev/mmcblk0boot1", 0, dev_size("mmcblk0boot1") };
	for (int i = 0; i < 4; i++)
		total += sources[i].size;
	return whole ? total : 0;
}

/* Hashes [offset, offset+len) of a file or device; when out_fd >= 0 also copies it there. */
static int stream(int in_fd, uint64_t offset, uint64_t len, int out_fd, char hex[65])
{
	struct sha c;

	sha_init(&c);
	while (len) {
		size_t want = len < BLOCK ? len : BLOCK, got = 0;

		while (got < want) {
			ssize_t r = pread(in_fd, block + got, want - got, offset + got);

			if (r <= 0)
				return fail("읽기 오류 (위치 %llu): %s", (unsigned long long)(offset + got),
					    r ? strerror(errno) : "끝에 닿음");
			got += r;
		}
		sha_update(&c, block, want);
		for (size_t put = 0; out_fd >= 0 && put < want;) {
			ssize_t w = write(out_fd, block + put, want - put);

			if (w <= 0)
				return fail("USB 쓰기 오류: %s", strerror(errno));
			put += w;
		}
		offset += want;
		len -= want;
		job_add(want);
	}
	sha_final(&c, hex);
	return 0;
}

/* One manifest line per backup file: "<sha256> <bytes> <file name>". */
static int manifest_write(FILE *f, const char *hex, uint64_t bytes, const char *name)
{
	if (fprintf(f, "%s %llu %s\n", hex, (unsigned long long)bytes, name) < 0 || fflush(f) || fsync(fileno(f)))
		return fail("목록 파일 쓰기 오류: %s", strerror(errno));
	return 0;
}

/*
 * One folder per TV, named after the eMMC serial, so a stick can hold more than one backup. A finished
 * one stays as it is: only the folder of an interrupted backup, without a manifest.txt, is used again.
 */
static int backup_folder(const char *serial)
{
	char path[sizeof(backup_dir) + 16];

	snprintf(backup_dir, sizeof(backup_dir), USB_DIR "/ct1105-backup-%.8s", serial);
	for (int n = 2;; n++) {
		snprintf(path, sizeof(path), "%s/manifest.txt", backup_dir);
		if (access(path, F_OK))
			return 0;
		if (n > 99)
			return fail("USB에 백업 폴더가 너무 많습니다. 일부를 PC로 옮기세요.");
		snprintf(backup_dir, sizeof(backup_dir), USB_DIR "/ct1105-backup-%.8s-%d", serial, n);
	}
}

static int backup_run(void)
{
	char path[256], tmp[256], name[64], hex[65], line[256], cid[64] = "";
	struct statvfs vfs;
	uint64_t total = 0, need;
	FILE *list;
	int pieces = 0;

	problem[0] = 0;
	if (!block && posix_memalign((void **)&block, 4096, BLOCK))
		return fail("메모리가 부족합니다");
	if (!usb_dev[0])
		return fail("USB가 보이지 않습니다");
	total = backup_plan();
	if (!total)
		return fail("내장 저장소를 찾지 못했습니다");
	need = total + 64 * MIB;
	if (statvfs(USB_DIR, &vfs) || (uint64_t)vfs.f_bavail * vfs.f_frsize < need)
		return fail("USB 여유 공간이 부족합니다 (%.1f GB 필요)", need / 1e9);

	if (slurp("/sys/class/block/mmcblk0/device/cid", cid, sizeof(cid)) < 26)
		return fail("내장 저장소의 고유 번호를 읽지 못했습니다");
	if (backup_folder(cid + 18))
		return -1;
	if (usb_writable(1))
		return fail("USB를 쓰기 가능으로 바꾸지 못했습니다: %s", strerror(errno));
	if (mkdir(backup_dir, 0755) && errno != EEXIST)
		return fail("백업 폴더를 만들지 못했습니다: %s", strerror(errno));
	/* A backup counts only when its manifest.txt is there, and that gets its name at the very end. */
	snprintf(tmp, sizeof(tmp), "%s/manifest.new", backup_dir);
	list = fopen(tmp, "w");
	if (!list)
		return fail("목록 파일을 만들지 못했습니다: %s", strerror(errno));

	/* Pieces of an earlier, larger backup must not be mistaken for part of this one. */
	for (int n = 0; n < 200; n++) {
		snprintf(path, sizeof(path), "%s/mmcblk0.%03d", backup_dir, n);
		unlink(path);
	}
	if (fprintf(list, "# sha256, bytes, file. A file NAME.NNN starts at byte NNN * %llu of its stretch.\n"
			  "# mmcblk0 is the internal storage from byte 0.\n", (unsigned long long)PIECE) < 0 ||
	    (skipped_size && fprintf(list, "# Not included: userdata, bytes %llu to %llu of the internal storage.\n"
					   "# mmcblk0-after-userdata starts at byte %llu.\n",
				     (unsigned long long)skipped_start,
				     (unsigned long long)(skipped_start + skipped_size),
				     (unsigned long long)(skipped_start + skipped_size)) < 0)) {
		fclose(list);
		return fail("목록 파일 쓰기 오류: %s", strerror(errno));
	}

	job_start("1/2  내장 저장소를 USB로 복사", total);
	for (int i = 0; i < 4; i++) {
		int in = open(sources[i].dev, O_RDONLY | O_CLOEXEC);

		if (in < 0 && sources[i].size) {
			fclose(list);
			return fail("%s 열기 실패: %s", sources[i].name, strerror(errno));
		}
		for (uint64_t off = 0; off < sources[i].size; off += PIECE, pieces++) {
			uint64_t len = sources[i].size - off < PIECE ? sources[i].size - off : PIECE;
			int out, bad;

			snprintf(name, sizeof(name), "%s.%03d", sources[i].name, (int)(off / PIECE));
			job_detail(name);
			snprintf(path, sizeof(path), "%s/%s", backup_dir, name);
			out = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
			if (out < 0) {
				close(in);
				fclose(list);
				return fail("%s 만들기 실패: %s", name, strerror(errno));
			}
			bad = stream(in, sources[i].start + off, len, out, hex) || fsync(out);
			if (close(out) || bad) {
				close(in);
				fclose(list);
				return problem[0] ? -1 : fail("%s 저장 실패: %s", name, strerror(errno));
			}
			if (manifest_write(list, hex, len, name)) {
				close(in);
				fclose(list);
				return -1;
			}
		}
		if (in >= 0)
			close(in);
	}
	fclose(list);

	/* Remount so the check below reads the stick itself, not the page cache of what was just written. */
	if (usb_reopen())
		return -1;

	job_start("2/2  USB에 저장된 내용 확인", total);
	list = fopen(tmp, "r");
	if (!list)
		return fail("목록 파일을 읽지 못했습니다: %s", strerror(errno));
	while (fgets(line, sizeof(line), list)) {
		char want[65], got[65];
		unsigned long long bytes;
		struct stat st;
		int in, bad;

		if (line[0] == '#')
			continue;
		if (sscanf(line, "%64s %llu %63s", want, &bytes, name) != 3) {
			fclose(list);
			return fail("목록 파일이 손상됐습니다");
		}
		job_detail(name);
		snprintf(path, sizeof(path), "%s/%s", backup_dir, name);
		in = open(path, O_RDONLY | O_CLOEXEC);
		if (in < 0 || fstat(in, &st) || (uint64_t)st.st_size != bytes) {
			fclose(list);
			return fail("%s 크기가 맞지 않습니다", name);
		}
		bad = stream(in, 0, bytes, -1, got);
		close(in);
		if (bad || strcmp(want, got)) {
			fclose(list);
			return problem[0] ? -1 : fail("%s 내용이 원본과 다릅니다. USB를 바꿔 다시 해 보세요.", name);
		}
		pieces--;
	}
	fclose(list);
	if (pieces)
		return fail("확인한 파일 수가 맞지 않습니다");

	snprintf(path, sizeof(path), "%s/manifest.txt", backup_dir);
	if (usb_writable(1) || rename(tmp, path) || usb_writable(0))
		return fail("목록 파일을 마무리하지 못했습니다: %s", strerror(errno));
	say("backup complete in %s", backup_dir);
	return 0;
}

static int backup_result;
static double backup_seconds;

static void backup_ask_body(void)
{
	char line[200];
	uint64_t total = backup_plan();

	page("내장 저장소 백업", "지금 시스템을 보관용으로 USB에 복사합니다. 이 프로그램에 되돌리는 기능은 없습니다.");
	snprintf(line, sizeof(line), "USB에 약 %.1f GB를 씁니다. 20분쯤 걸립니다.", total / 1e9);
	text(120, 300, 34, C_TEXT, line);
	text(120, 362, 34, C_TEXT, skipped_size ? "계정·앱·설정이 든 사용자 영역은 백업하지 않습니다."
						 : "백업에는 이 TV의 계정·설정이 들어 있습니다. USB를 남에게 주지 마세요.");
	text(120, 424, 34, C_TEXT, "TV에는 아무것도 쓰지 않습니다. 중간에 끊기면 처음부터 다시 하면 됩니다.");
}

static void backup_done_body(void)
{
	char line[300];

	if (backup_result) {
		page("내장 저장소 백업", "백업하지 못했습니다. TV는 바뀐 것이 없습니다.");
		text(120, 300, 34, C_BAD, problem);
		return;
	}
	page("내장 저장소 백업", "백업을 마쳤고, USB에 저장된 내용이 원본과 같은지 확인했습니다.");
	snprintf(line, sizeof(line), "저장 위치: USB의 %s 폴더", backup_dir + sizeof(USB_DIR));
	text(120, 300, 34, C_OK, line);
	snprintf(line, sizeof(line), "걸린 시간: %d분 %02d초", (int)backup_seconds / 60, (int)backup_seconds % 60);
	text(120, 362, 34, C_TEXT, line);
}

static void backup(void)
{
	static const char *const ask[] = { "취소", "백업 시작" }, *const done[] = { "돌아가기" };
	double started;

	if (choose(ask, 2, 0, backup_ask_body) != 1)
		return;
	started = now();
	backup_result = job_run("내장 저장소 백업", backup_run);
	backup_seconds = now() - started;
	if (backup_result)
		usb_writable(0);
	choose(done, 1, 0, backup_done_body);
}

/* ---- install: the only code that writes to the TV ---- */
#define PAYLOAD_DIR USB_DIR "/ct1105"

/* manifest.txt line: "<sha256> <bytes> <file> <partition name>" */
struct item { char sha[65]; uint64_t bytes; char file[48]; char target[24]; };
static struct item items[7];
static int item_count;
static uint8_t *block2;

static const struct item *item_for(const char *target)
{
	for (int i = 0; i < item_count; i++)
		if (!strcmp(items[i].target, target))
			return &items[i];
	return NULL;
}

/* Pin the entire set, including the kernel/system pair, before opening
 * any target. Parse the same bytes we hashed, never a second USB read. */
#ifndef CT1105_MANIFEST_SHA256
#define CT1105_MANIFEST_SHA256 "4c75873883775325fb82669f4a50add50d8666dbf94a9aa57b34ef6aa836a0a3"
#endif

static int payload_read(void)
{
	char line[256], manifest[2048], hash[65];
	FILE *f = fopen(PAYLOAD_DIR "/manifest.txt", "rb");
	int count = 0;

	item_count = 0;
	if (!f)
		return fail("USB에 설치 파일(ct1105 폴더)이 없습니다");
	size_t len = fread(manifest, 1, sizeof(manifest), f);
	int complete = !ferror(f) && feof(f) && len && len < sizeof(manifest);
	fclose(f);
	sha256_hex((uint8_t *)manifest, len, hash);
	if (!complete || strcmp(hash, CT1105_MANIFEST_SHA256))
		return fail("설치 버전이 다릅니다. 같은 버전의 USB 전체를 다시 준비하세요");
	f = fmemopen(manifest, len, "r");
	if (!f)
		return fail("설치 파일 목록을 읽을 수 없습니다");
	memset(items, 0, sizeof(items));
	while (fgets(line, sizeof(line), f)) {
		unsigned long long bytes;
		struct item it;

		if (line[0] == '#' || line[0] == '\n')
			continue;
		if (count == 7 || sscanf(line, "%64s %llu %47s %23s", it.sha, &bytes, it.file, it.target) != 4 ||
		    strlen(it.sha) != 64 || strchr(it.file, '/')) {
			fclose(f);
			return fail("설치 파일 목록이 손상됐습니다");
		}
		it.bytes = bytes;
		items[count++] = it;
	}
	fclose(f);
	item_count = count;
	if (!item_for("system") || !item_for(board == CT1105_BW_BOARD ? "fastplay-bw" : "fastplay") ||
	    !item_for("bootargs2") || item_for("bootargs2")->bytes != ENV_BYTES)
		return fail("설치 파일 목록에 필요한 항목이 없습니다");
	return 0;
}

/* Each board has its own boot image; a CT1105-BW keeps the boot settings that button 3 made for it. */
static int item_used(const struct item *it)
{
	return board == CT1105_BW_BOARD ? strcmp(it->target, "fastplay") && strcmp(it->target, "bootargs2")
					: strcmp(it->target, "fastplay-bw");
}

static int check_partition(const char *name, uint64_t need)
{
	int n = part_by_name(name);
	char part[32];

	snprintf(part, sizeof(part), "mmcblk0p%d", n);
	if (!ct1105_target_ok(name, n, sys_number(part, "start"), sys_number(part, "size"), need))
		return fail("%s 파티션 배치가 다릅니다. 설치를 중단합니다", name);
	return 0;
}

static int target_open(const char *name, uint64_t need)
{
	static const char *const allowed[] = { "system", "fastplay", "bootargs2", "misc", "tmpdata", "cache", "userdata" };
	char path[64], part[32];
	int n = 0, fd;

	for (unsigned i = 0; i < sizeof(allowed) / sizeof(*allowed); i++)
		if (!strcmp(allowed[i], name))
			n = part_by_name(name);
	if (!n)
		return fail("%s 파티션을 찾지 못했습니다", name);
	snprintf(part, sizeof(part), "mmcblk0p%d", n);
	if (!ct1105_target_ok(name, n, sys_number(part, "start"), sys_number(part, "size"), need))
		return fail("%s 파티션이 설치 파일보다 작습니다", name);
	snprintf(path, sizeof(path), "/dev/%s", part);
	fd = open(path, O_RDWR | O_CLOEXEC);
	if (fd < 0)
		return fail("%s 열기 실패: %s", name, strerror(errno));
	return fd;
}

/* Flushes, drops the cached copy and hashes what the storage itself now holds. */
static int target_check(int fd, const char *name, uint64_t len, const char *want)
{
	char got[65];

	if (fsync(fd) || ioctl(fd, BLKFLSBUF, 0))
		return fail("%s 내려쓰기 실패: %s", name, strerror(errno));
	if (stream(fd, 0, len, -1, got))
		return -1;
	if (strcmp(got, want))
		return fail("%s 영역을 다시 읽으니 내용이 다릅니다. 다시 설치해 보세요.", name);
	return 0;
}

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
	for (size_t put = 0; put < len;) {
		ssize_t w = pwrite(fd, buf + put, len - put, offset + put);

		if (w <= 0)
			return -1;
		put += w;
	}
	return 0;
}

#include "stock.h"

/* ---- the stock system of this TV: what the stick holds of it, backup, restore ---- */
static struct { char id[13], why[300]; int stock, record, armed, finished, cut; } tv;	/* why: the folder is there and no good */

/* Fills tv and adds its line to the report. Reads only. */
static void stock_report(void)
{
	static struct stock_boot b;
	char before[sizeof(problem)], folder[128];
	int fd = open("/dev/mmcblk0", O_RDONLY | O_CLOEXEC);

	memset(&tv, 0, sizeof(tv));
	if (fd < 0)
		return;
	memcpy(before, problem, sizeof(before));
	if (!stock_id(fd, tv.id)) {
		tv.record = usb_dev[0] && !stock_boot_load(fd, USB_DIR, tv.id, &b);
		stock_path(folder, sizeof(folder), USB_DIR, tv.id, NULL);
		if (!tv.record && usb_dev[0] && !access(folder, F_OK))
			snprintf(tv.why, sizeof(tv.why), "%s", problem);
		tv.stock = tv.record ? !stock_changed(fd, b.slot) : !stock_changed(fd, 1) || !stock_changed(fd, 2);
		tv.armed = tv.record && stock_only_armed(fd, USB_DIR);
		tv.finished = tv.record && stock_finished(USB_DIR, tv.id);
		tv.cut = stock_noted(fd);
	}
	memcpy(problem, before, sizeof(problem));
	close(fd);
	if (tv.finished)
		add(C_OK, "순정 백업", "이 USB에 이 TV의 순정 백업이 있습니다 (%s)", tv.stock ? "TV는 아직 순정" : "복원할 수 있음");
	else if (tv.why[0])
		add(C_BAD, "순정 백업", "%s", tv.why);
	else if (tv.stock && tv.record)
		add(C_WARN, "순정 백업", "아직 없습니다. 설치하기 전에 USB에 백업하세요.");
	else if (tv.stock)
		add(C_WARN, "순정 백업", "이 USB에 순정 앱 ③ 단계의 기록이 없어 만들 수 없습니다");
	else
		add(C_TEXT, "순정 백업", "이 USB에는 이 TV의 순정 백업이 없습니다");
	/* The boot settings of a CT1105-BW fall back to the stock system by themselves. */
	if (tv.armed && board != CT1105_BW_BOARD)
		add(C_WARN, "USB 없이 켜기", "지금은 USB가 있어야 켜집니다. '순정 복원'을 누르면 원래대로 켜집니다.");
}

static int stock_open(int flags)
{
	int fd = open("/dev/mmcblk0", flags | O_CLOEXEC);

	return fd < 0 ? fail("내장 저장소 열기 실패: %s", strerror(errno)) : fd;
}

static int stock_reopen(void)
{
	if (usb_reopen())
		return -1;
	return usb_writable(1) ? fail("USB를 쓰기 가능으로 바꾸지 못했습니다: %s", strerror(errno)) : 0;
}

/* Runs one of the stock jobs with the storage open. Only the backup writes to the stick: a worn one that takes no more writes still restores. */
static int stock_work(int flags, int (*work)(int emmc))
{
	int backup = flags == O_RDONLY;
	int fd, bad;

	problem[0] = 0;
	if (!usb_dev[0])
		return fail("USB가 보이지 않습니다");
	if ((fd = stock_open(flags)) < 0)
		return -1;
	bad = backup && usb_writable(1) ? fail("USB를 쓰기 가능으로 바꾸지 못했습니다: %s", strerror(errno)) : work(fd);
	close(fd);
	if (backup && usb_writable(0) && !bad)
		bad = fail("USB 쓰기를 마무리하지 못했습니다: %s", strerror(errno));
	return bad;
}

static int stock_do_backup(int emmc) { return stock_backup(emmc, dev_size("mmcblk0"), USB_DIR, stock_reopen); }
static int stock_do_restore(int emmc) { return stock_restore(emmc, dev_size("mmcblk0"), USB_DIR); }
static int stock_do_undo(int emmc) { return stock_undo(emmc, USB_DIR); }

static int stock_check_run(void)
{
	int fd, bad;

	problem[0] = 0;
	if ((fd = stock_open(O_RDONLY)) < 0)
		return -1;
	bad = stock_check(fd, dev_size("mmcblk0"), USB_DIR);
	close(fd);
	return bad;
}

static int stock_backup_run(void) { return stock_work(O_RDONLY, stock_do_backup); }
static int stock_restore_run(void) { return stock_work(O_RDWR, stock_do_restore); }
static int stock_undo_run(void) { return stock_work(O_RDWR, stock_do_undo); }
static int stock_result;

static void stock_backup_ask_body(void)
{
	page("순정 백업", "이 TV를 나중에 순정으로 되돌릴 수 있도록 내장 저장소 전체를 USB에 복사합니다.");
	text(120, 300, 34, C_TEXT, "USB에 5 GB쯤 씁니다(최대 8 GB). 16 GB 이상의 USB를 권합니다. 20~40분쯤 걸립니다.");
	text(120, 362, 34, C_WARN, "백업에는 이 TV의 계정과 개인 정보가 들어 있습니다. USB를 남에게 주지 마세요.");
	text(120, 424, 34, C_TEXT, "TV에는 아무것도 쓰지 않습니다. 중간에 끊기면 다시 눌러 이어서 할 수 있습니다.");
}

static void stock_backup_done_body(void)
{
	char line[200];

	if (stock_result) {
		page("순정 백업", "백업하지 못했습니다. TV는 바뀐 것이 없습니다.");
		text(120, 300, 34, C_BAD, problem);
		return;
	}
	page("순정 백업", "백업을 마쳤고, USB에 저장된 내용을 다시 읽어 확인했습니다.");
	snprintf(line, sizeof(line), "저장 위치: USB의 ct1105-stock-%s 폴더", tv.id);
	text(120, 300, 34, C_OK, line);
	text(120, 362, 34, C_TEXT, "이 폴더가 있어야 순정으로 되돌릴 수 있습니다. 다른 곳에도 한 벌 복사해 두세요.");
}

static void stock_have_body(void)
{
	char line[200];

	page("순정 백업", "이 USB에 이 TV의 순정 백업이 이미 있습니다. 덮어쓰지 않습니다.");
	snprintf(line, sizeof(line), "저장 위치: USB의 ct1105-stock-%s 폴더", tv.id);
	text(120, 300, 34, C_OK, line);
	text(120, 362, 34, C_TEXT, "이 폴더가 있어야 순정으로 되돌릴 수 있습니다. 다른 곳에도 한 벌 복사해 두세요.");
}

static void stock_cut_body(void)
{
	page("순정 백업", "끝나지 않은 순정 복원이 있어 지금은 백업할 수 없습니다.");
	text(120, 300, 34, C_WARN, "지금 TV에는 쓰다 만 시스템이 있습니다.");
	text(120, 362, 34, C_TEXT, "복원할 때 쓴 백업이 있는 USB로 '순정 복원'을 다시 하세요.");
}

/* Returns 0 when the TV's stock system is on the stick. */
static int stock_backup_page(void)
{
	static const char *const ask[] = { "취소", "백업 시작" }, *const done[] = { "계속" }, *const back[] = { "돌아가기" };

	if (tv.cut || tv.finished) {
		choose(back, 1, 0, tv.cut ? stock_cut_body : stock_have_body);
		return tv.cut ? -1 : 0;
	}
	if (choose(ask, 2, 0, stock_backup_ask_body) != 1)
		return -1;
	stock_result = job_run("순정 백업", stock_backup_run);
	choose(done, 1, 0, stock_backup_done_body);
	return stock_result;
}

static void stock_undo_body(void)
{
	page("순정으로 되돌리기", "이 TV에는 아직 순정 시스템이 그대로 있습니다. 부팅 설정만 되돌리면 됩니다.");
	text(120, 300, 34, C_TEXT, "순정 앱 ③ 단계가 바꾼 부팅 설정을 원래대로 씁니다. 몇 초면 끝납니다.");
	text(120, 362, 34, C_TEXT, "계정·앱·설정은 그대로 남습니다.");
}

static void stock_restore_body(void)
{
	page("순정으로 되돌리기", "USB의 순정 백업을 TV 내장 저장소에 다시 씁니다.");
	text(120, 300, 34, C_WARN, "지금 TV에 있는 시스템과 계정·앱·설정이 모두 지워집니다.");
	text(120, 362, 34, C_TEXT, "TV는 백업할 때의 상태로 돌아갑니다. 30분쯤 걸립니다.");
	text(120, 424, 34, C_TEXT, "먼저 백업 전체를 검사하고, 이상이 있으면 TV에 쓰지 않습니다.");
	text(120, 486, 34, C_TEXT, "쓰는 도중에 전원이 끊기면 이 USB를 꽂은 채 다시 켜서 처음부터 다시 하세요.");
}

static void stock_missing_body(void)
{
	page("순정으로 되돌리기", "이 USB로는 이 TV를 순정으로 되돌릴 수 없습니다.");
	text(120, 300, 34, C_WARN, tv.why[0] ? tv.why : "이 TV에서 만든 순정 백업이 USB에 없습니다.");
	text(120, 362, 34, C_TEXT, tv.why[0] ? "PC에 복사해 둔 ct1105-stock 폴더가 있으면 그 폴더로 바꿔 넣고 다시 하세요. 지우지는 마세요."
					     : "설치하기 전에 이 TV에서 만든 ct1105-stock 폴더가 필요합니다. 다른 TV의 백업은 쓸 수 없습니다.");
}

static void stock_restore_done_body(void)
{
	if (stock_result) {
		page("순정으로 되돌리기", stock_touched ? "끝내지 못했습니다. 다시 해야 합니다." : "되돌리지 못했습니다. TV는 바뀐 것이 없습니다.");
		text(120, 300, 34, C_BAD, problem);
		if (stock_touched)
			text(120, 362, 34, C_TEXT, "USB를 꽂은 채 재부팅하면 이 화면으로 돌아옵니다. 순정 복원을 다시 누르세요.");
		return;
	}
	page("순정으로 되돌리기", "순정으로 되돌렸습니다.");
	text(120, 300, 34, C_OK, "USB를 뽑고 재부팅하세요.");
	text(120, 362, 34, C_WARN, "다시 켤 때 부트로더가 부팅 설정을 옮깁니다. 순정 화면이 나올 때까지 전원을 뽑지 마세요.");
}

static void restart(void);

static void stock_restore_page(void)
{
	static const char *const ask[] = { "취소", "순정으로 되돌리기" }, *const done[] = { "돌아가기" }, *const end[] = { "재부팅" };

	problem[0] = 0;
	if (!tv.armed && !tv.finished) {
		choose(done, 1, 0, stock_missing_body);
		return;
	}
	if (choose(ask, 2, 0, tv.armed ? stock_undo_body : stock_restore_body) != 1)
		return;
	stock_result = job_run("순정으로 되돌리기", tv.armed ? stock_undo_run : stock_restore_run);
	/* The bootloader has its command now. Anything else that writes to the TV has to wait for the next start. */
	choose(stock_result ? done : end, 1, 0, stock_restore_done_body);
	if (!stock_result)
		restart();
}

/* Blocks that already hold the right bytes are left alone, so a rerun after a power cut is cheap. */
static int write_file(const struct item *it)
{
	char path[128];
	int src, fd, bad = 0;

	job_detail(it->target);
	snprintf(path, sizeof(path), PAYLOAD_DIR "/%s", it->file);
	src = open(path, O_RDONLY | O_CLOEXEC);
	if (src < 0)
		return fail("%s 열기 실패: %s", it->file, strerror(errno));
	fd = target_open(it->target, it->bytes);
	if (fd < 0) {
		close(src);
		return -1;
	}
	for (uint64_t off = 0; off < it->bytes && !bad; off += BLOCK) {
		size_t want = it->bytes - off < BLOCK ? it->bytes - off : BLOCK;

		if (full_read(src, block, want, off))
			bad = fail("%s 읽기 오류: %s", it->file, strerror(errno));
		else if (full_read(fd, block2, want, off))
			bad = fail("%s 영역 읽기 오류: %s", it->target, strerror(errno));
		else if (memcmp(block, block2, want) && full_write(fd, block, want, off))
			bad = fail("%s 영역 쓰기 오류: %s", it->target, strerror(errno));
		job_add(want);
	}
	close(src);
	if (!bad)
		bad = target_check(fd, it->target, it->bytes, it->sha);
	close(fd);
	return bad;
}

static int write_bytes(const char *target, const uint8_t *data, size_t len)
{
	char want[65];
	int fd = target_open(target, len), bad;

	if (fd < 0)
		return -1;
	job_detail(target);
	sha256_hex(data, len, want);
	bad = full_write(fd, data, len, 0) ? fail("%s 영역 쓰기 오류: %s", target, strerror(errno))
					   : target_check(fd, target, len, want);
	close(fd);
	return bad;
}

/* ---- the boot image of a CT1105-BW: ours, plus the two files of this TV ---- */
#define BW_BL31_AT 16520
#define BW_WIFI_NAME "lib/firmware/ath10k/QCA6174/hw3.0/board-ct1105-bw.bin"
static uint8_t *bw_image;
static int bw_no_wifi;

/* Where the Wi-Fi file of an image is: the last entry of its ramdisk, an uncompressed cpio archive. 0 if not there. */
static size_t bw_wifi_at(const uint8_t *image, size_t size)
{
	uint32_t kernel, ramdisk;
	size_t start, name;
	const uint8_t *found;

	if (size < 16384 || memcmp(image, "ANDROID!", 8))
		return 0;
	memcpy(&kernel, image + 8, 4);
	memcpy(&ramdisk, image + 16, 4);
	start = 16384 + ((size_t)kernel + 16383) / 16384 * 16384;
	if (start > size || ramdisk > size - start)
		return 0;
	found = memmem(image + start, ramdisk, BW_WIFI_NAME, sizeof(BW_WIFI_NAME));
	if (!found)
		return 0;
	name = found - image;
	name = start + (name + sizeof(BW_WIFI_NAME) - start + 3) / 4 * 4;
	return name + bw_stock[BW_WIFI].size <= start + ramdisk ? name : 0;
}

/* A range holds zeros or the expected file. Returns 1 when it holds the file, 0 when empty, -1 otherwise. */
static int bw_range(const uint8_t *data, int which)
{
	char hex[65];

	if (!data[0] && !memcmp(data, data + 1, bw_stock[which].size - 1))
		return 0;
	sha256_hex(data, bw_stock[which].size, hex);
	return strcmp(hex, bw_stock[which].sha) ? -1 : 1;
}

/* ct1105-stock-<id>/wifi.bin of this TV; empty when the stick has no such folder. */
static void bw_wifi_path(char *path, size_t size)
{
	int fd = open("/dev/mmcblk0", O_RDONLY | O_CLOEXEC);
	char id[13];

	path[0] = 0;
	if (fd < 0)
		return;
	if (!stock_id(fd, id)) {
		stock_path(path, size, USB_DIR, id, NULL);
		if (access(path, F_OK))
			path[0] = 0;
		else
			stock_path(path, size, USB_DIR, id, "wifi.bin");
	}
	close(fd);
}

/* The Wi-Fi file of this TV: from its stock system, from the stick, or from the image of an earlier install. */
static int bw_wifi_find(uint8_t *out, size_t image_size)
{
	char path[256];
	uint8_t *old;
	size_t at = 0;
	int found = 0;

	if (!bw_stock_read(BW_WIFI, out))
		return 0;
	bw_wifi_path(path, sizeof(path));
	if (path[0] && !stock_slurp(path, out, bw_stock[BW_WIFI].size) && bw_range(out, BW_WIFI) == 1)
		return 0;
	old = malloc(image_size);
	if (old && !part_read("fastplay", old, image_size)) {
		const uint8_t *name = old, *end = old + image_size;

		/* By its name, not by the header of the image: an unfinished restore has its note there. */
		while (!found && (name = memmem(name, end - name, BW_WIFI_NAME, sizeof(BW_WIFI_NAME)))) {
			name += sizeof(BW_WIFI_NAME);
			at = (name - old + 3) / 4 * 4;
			found = at + bw_stock[BW_WIFI].size <= image_size && bw_range(old + at, BW_WIFI) == 1;
		}
	}
	if (found)
		memcpy(out, old + at, bw_stock[BW_WIFI].size);
	free(old);
	return found ? 0 : -1;
}

/*
 * Checks boot-bw.img against the list with both ranges empty, as the list has it, and completes it
 * in memory. The Wi-Fi file also goes to this TV's folder on the stick: the install overwrites the
 * stock system it comes from, and a power cut must not lose it.
 */
static int bw_prepare(const struct item *it)
{
	static uint8_t filled[8124], saved[8124];
	char path[256], tmp[256 + 4], hex[65];
	size_t wifi;
	int fd, has_wifi, bad;

	free(bw_image);
	bw_image = malloc(it->bytes);
	snprintf(path, sizeof(path), PAYLOAD_DIR "/%s", it->file);
	fd = open(path, O_RDONLY | O_CLOEXEC);
	bad = !bw_image || fd < 0 || full_read(fd, bw_image, it->bytes, 0);
	if (fd >= 0)
		close(fd);
	if (bad)
		return fail("%s 읽기 오류: %s", it->file, strerror(errno));
	wifi = bw_wifi_at(bw_image, it->bytes);
	if (!wifi || bw_range(bw_image + BW_BL31_AT, BW_BL31) < 0 || (has_wifi = bw_range(bw_image + wifi, BW_WIFI)) < 0)
		return fail("%s 파일이 손상됐습니다. 포맷하지 말고 PC 딸깍툴을 이 USB에 다시 실행하세요.", it->file);
	memcpy(filled, bw_image + wifi, sizeof(filled));
	memset(bw_image + BW_BL31_AT, 0, bw_stock[BW_BL31].size);
	memset(bw_image + wifi, 0, sizeof(filled));
	sha256_hex(bw_image, it->bytes, hex);
	if (strcmp(hex, it->sha))
		return fail("%s 파일이 손상됐습니다. 포맷하지 말고 PC 딸깍툴을 이 USB에 다시 실행하세요.", it->file);
	if (bw_stock_read(BW_BL31, bw_image + BW_BL31_AT))
		return fail("이 TV의 순정 부팅 프로그램을 읽지 못했습니다");

	bw_no_wifi = !has_wifi && bw_wifi_find(filled, it->bytes);
	if (bw_no_wifi) {
		say("no Wi-Fi data of this TV found");
		return 0;
	}
	memcpy(bw_image + wifi, filled, sizeof(filled));
	bw_wifi_path(path, sizeof(path));
	/* A file that a power cut left short is written once more. */
	if (has_wifi || !path[0] || (!stock_slurp(path, saved, sizeof(saved)) && bw_range(saved, BW_WIFI) == 1))
		return 0;
	if (usb_writable(1))
		return fail("USB를 쓰기 가능으로 바꾸지 못했습니다: %s", strerror(errno));
	snprintf(tmp, sizeof(tmp), "%s.new", path);
	bad = stock_chunk_save(tmp, filled, sizeof(filled)) || rename(tmp, path);
	if (usb_writable(0) || bad)
		return fail("USB 쓰기 오류: %s", strerror(errno));
	return 0;
}

/* ---- run a system from the stick ---- */
/*
 * Both runners refuse to start while the internal storage is visible, so its driver is taken away
 * first: whatever runs from the stick can not write to the TV. Only a reboot brings it back.
 */
static int emmc_detach(void)
{
	char hosts[8][PATH_MAX], name[PATH_MAX], device[64], *at;
	struct dirent *e;
	int count = 0;
	DIR *d = opendir("/sys/class/mmc_host");

	/* All hosts, also one whose storage has not shown up yet: it could do so while the system runs. */
	while (d && (e = readdir(d)) && count < 8) {
		snprintf(name, sizeof(name), "/sys/class/mmc_host/%s", e->d_name);
		if (e->d_name[0] != '.' && realpath(name, hosts[count]) && (at = strstr(hosts[count], "/mmc_host/"))) {
			*at = 0;
			count++;
		}
	}
	if (d)
		closedir(d);
	for (int i = 0; i < count; i++) {
		int fd, bad;

		snprintf(device, sizeof(device), "%s", strrchr(hosts[i], '/') + 1);
		strncat(hosts[i], "/driver/unbind", sizeof(hosts[i]) - strlen(hosts[i]) - 1);
		fd = open(hosts[i], O_WRONLY | O_CLOEXEC);
		bad = fd < 0 || write(fd, device, strlen(device)) != (ssize_t)strlen(device);
		if (bad)
			say("%s keeps its driver", device);
		if (fd >= 0)
			close(fd);
	}
	for (int i = 0; i < 50 && !access("/sys/class/block/mmcblk0", F_OK); i++)
		usleep(100000);
	return access("/sys/class/block/mmcblk0", F_OK) ? 0 : -1;
}

static const struct mode { const char *word, *runner, *button, *name, *ready; } modes[] = {
	{ "lineage", "/ct1105/run-lineage", "USB로 LineageOS 실행", "LineageOS", USB_DIR "/ct1105-usb/usb.txt" },
	{ "ha", "/ct1105/run-ha", "USB로 HA 실행", "Home Assistant", USB_DIR "/ct1105-ha/ha.txt" },
};

static int mode_ready(const struct mode *m)
{
	return usb_dev[0] && !access(m->runner, X_OK) && !access(m->ready, R_OK);
}

static int sysfs_write(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY | O_CLOEXEC), bad;

	if (fd < 0)
		return -1;
	bad = write(fd, text, strlen(text)) != (ssize_t)strlen(text);
	close(fd);
	return bad ? -1 : 0;
}

/*
 * A system that runs from the stick needs the Wi-Fi file of a CT1105-BW too. Until the file is there, the driver of
 * that kernel does not touch the chip and lets the device go (../lineage-port/.../ct1105-bw/patches/0004).
 */
static void bw_wifi_give(void)
{
	static uint8_t data[8124];
	char path[300] = "/" BW_WIFI_NAME;
	struct dirent *e;
	int fd;
	DIR *d;

	if (bw_wifi_find(data, 32 * MIB))
		return;
	for (char *p = path + 1; (p = strchr(p, '/')); *p++ = '/') {
		*p = 0;
		mkdir(path, 0755);
	}
	fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
	if (fd < 0)
		return;
	full_write(fd, data, sizeof(data), 0);
	close(fd);
	d = opendir("/sys/bus/pci/devices");
	while (d && (e = readdir(d))) {
		char vendor[16];

		snprintf(path, sizeof(path), "/sys/bus/pci/devices/%s/vendor", e->d_name);
		if (e->d_name[0] == '.' || slurp(path, vendor, sizeof(vendor)) < 0 || strncmp(vendor, "0x168c", 6))
			continue;
		snprintf(path, sizeof(path), "/sys/bus/pci/devices/%s/driver/unbind", e->d_name);
		sysfs_write(path, e->d_name);		/* there is none while the driver waits for the file */
		if (sysfs_write("/sys/bus/pci/drivers_probe", e->d_name))
			say("Wi-Fi %s: %s", e->d_name, strerror(errno));
	}
	if (d)
		closedir(d);
}

/* Returns only when the system could not be started; problem says why. */
static void mode_start(const struct mode *m)
{
	char dev[sizeof(usb_dev)], line[200];

	snprintf(line, sizeof(line), "USB에서 %s를 시작합니다.", m->name);
	page(line, "TV 내장 저장소는 쓰지 않습니다. USB를 뽑지 마세요.");
	flush();
	memcpy(dev, usb_dev, sizeof(dev));
	if (board == CT1105_BW_BOARD)
		bw_wifi_give();
	if (umount(USB_DIR)) {
		fail("USB를 놓지 못했습니다: %s", strerror(errno));
		return;
	}
	usb_dev[0] = 0;
	if (emmc_detach()) {
		fail("내장 저장소를 분리하지 못해 USB 시스템을 시작하지 않았습니다");
		usb_mount();
		return;
	}
	say("starting %s from %s", m->word, dev);
	while (input_count)
		close(inputs[--input_count].fd);
	if (scr.fd >= 0) {
		munmap(scr.map, scr.size);
		close(scr.fd);
		free(scr.shadow);
		memset(&scr, 0, sizeof(scr));
		scr.fd = -1;
	}
	umount("/proc");
	umount("/sys");
	execl(m->runner, strrchr(m->runner, '/') + 1, dev, (char *)NULL);
	/* Same way back as from a runner that gave up. */
	execl("/init", "/init", "--run-failed", "실행 파일을 시작하지 못했습니다", (char *)NULL);
	_exit(1);
}

/* What the stick wants to start by itself, unless a key is pressed during the countdown. */
static const struct mode *mode_wanted(void)
{
	char word[16];

	if (!usb_dev[0] || slurp(RUN_FILE, word, sizeof(word)) <= 0)
		return NULL;
	word[strcspn(word, "\r\n ")] = 0;
	for (unsigned i = 0; i < sizeof(modes) / sizeof(*modes); i++)
		if (!strcmp(word, modes[i].word) && mode_ready(&modes[i]))
			return &modes[i];
	return NULL;
}

static int mode_countdown(const struct mode *m)
{
	double end = now() + 8;
	char line[200];
	int left, shown = 0;

	key_any = 0;
	while (now() < end) {
		left = (int)(end - now()) + 1;
		if (left != shown) {
			snprintf(line, sizeof(line), "%d초 뒤 USB에서 %s를 시작합니다.", left, m->name);
			page(line, "리모컨의 아무 키나 누르면 설치·백업·복원 메뉴가 나옵니다.");
			flush();
			shown = left;
		}
		if (key_wait(200) != K_NONE || key_any)
			return 0;
	}
	return 1;
}

/*
 * A pack holds the 4 MiB blocks of a partition image that are not all zero:
 *   16 bytes "CT1105PACK1", u64 image bytes, u32 block bytes, u32 block count,
 *   one u32 block number per block, then the blocks. Little-endian.
 */
#define PACK_MAGIC "CT1105PACK1\0\0\0\0"
struct pack_head { char magic[16]; uint64_t bytes; uint32_t block, count; };

static uint64_t pack_len(const struct pack_head *h, uint32_t number)
{
	uint64_t start = (uint64_t)number * BLOCK;

	return h->bytes - start < BLOCK ? h->bytes - start : BLOCK;
}

static int pack_open(const char *path, struct pack_head *h, uint32_t **numbers)
{
	int src = open(path, O_RDONLY | O_CLOEXEC);

	*numbers = NULL;
	if (src < 0)
		return fail("%s 열기 실패: %s", path, strerror(errno));
	if (full_read(src, (uint8_t *)h, sizeof(*h), 0) || memcmp(h->magic, PACK_MAGIC, 16) || h->block != BLOCK ||
	    h->count > (h->bytes + BLOCK - 1) / BLOCK || !(*numbers = malloc(h->count * 4 + 4)) ||
	    full_read(src, (uint8_t *)*numbers, h->count * 4, sizeof(*h))) {
		close(src);
		free(*numbers);
		return fail("사용자 영역 파일이 손상됐습니다");
	}
	for (uint32_t i = 0; i < h->count; i++)
		if ((uint64_t)(*numbers)[i] * BLOCK >= h->bytes || (i && (*numbers)[i] <= (*numbers)[i - 1])) {
			close(src);
			free(*numbers);
			return fail("사용자 영역 파일이 손상됐습니다");
		}
	return src;
}

/*
 * Zeroes the whole partition, writes the blocks of the pack, then hashes them back from the storage.
 * The first block, which makes it a filesystem, comes last: a partition that is cut short has none.
 */
static int write_pack(const struct item *it)
{
	char path[128], got[65];
	struct pack_head h;
	struct sha c;
	uint32_t *numbers;
	uint64_t at;
	int src, fd, bad = 0;

	job_detail(it->target);
	snprintf(path, sizeof(path), PAYLOAD_DIR "/%s", it->file);
	src = pack_open(path, &h, &numbers);
	if (src < 0)
		return -1;
	fd = target_open(it->target, h.bytes);
	if (fd < 0) {
		close(src);
		free(numbers);
		return -1;
	}
	for (uint64_t off = 0; off < h.bytes && !bad; off += 16 * BLOCK) {
		uint64_t range[2] = { off, h.bytes - off < 16 * BLOCK ? h.bytes - off : 16 * BLOCK };

		if (ioctl(fd, BLKZEROOUT, range))
			bad = fail("%s 영역 지우기 오류: %s", it->target, strerror(errno));
		job_add(range[1]);
	}
	at = sizeof(h) + (uint64_t)h.count * 4 + (h.count ? pack_len(&h, numbers[0]) : 0);
	for (uint32_t n = 1; n <= h.count && !bad; n++) {
		uint32_t i = n % h.count;
		uint64_t len = pack_len(&h, numbers[i]);

		if (!i) {
			at = sizeof(h) + (uint64_t)h.count * 4;
			if (fsync(fd)) {
				bad = fail("%s 내려쓰기 실패: %s", it->target, strerror(errno));
				break;
			}
		}
		if (full_read(src, block, len, at))
			bad = fail("%s 읽기 오류: %s", it->file, strerror(errno));
		else if (full_write(fd, block, len, (uint64_t)numbers[i] * BLOCK))
			bad = fail("%s 영역 쓰기 오류: %s", it->target, strerror(errno));
		at += len;
		job_add(len);
	}
	close(src);
	if (!bad && (fsync(fd) || ioctl(fd, BLKFLSBUF, 0)))
		bad = fail("%s 내려쓰기 실패: %s", it->target, strerror(errno));
	sha_init(&c);
	sha_update(&c, (const uint8_t *)&h, sizeof(h));
	sha_update(&c, (const uint8_t *)numbers, (size_t)h.count * 4);
	for (uint32_t i = 0; i < h.count && !bad; i++) {
		uint64_t len = pack_len(&h, numbers[i]);

		if (full_read(fd, block, len, (uint64_t)numbers[i] * BLOCK))
			bad = fail("%s 영역 읽기 오류: %s", it->target, strerror(errno));
		sha_update(&c, block, len);
		job_add(len);
	}
	sha_final(&c, got);
	if (!bad && strcmp(got, it->sha))
		bad = fail("%s 영역을 다시 읽으니 내용이 다릅니다. 다시 설치해 보세요.", it->target);
	close(fd);
	free(numbers);
	return bad;
}

/* installer --pack IMAGE OUTPUT: make a pack from a partition image (runs on any Linux or Android). */
static int pack_make(const char *image, const char *output)
{
	struct pack_head h = { .block = BLOCK };
	uint32_t *numbers;
	struct stat st;
	int in = open(image, O_RDONLY | O_CLOEXEC), out;
	uint64_t blocks;

	if (in < 0 || fstat(in, &st) || posix_memalign((void **)&block, 4096, BLOCK))
		return 1;
	memcpy(h.magic, PACK_MAGIC, 16);
	h.bytes = st.st_size;
	blocks = (h.bytes + BLOCK - 1) / BLOCK;
	numbers = malloc(blocks * 4 + 4);
	for (int pass = 0; pass < 2; pass++) {
		uint32_t count = 0;

		if (pass) {
			out = open(output, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
			if (out < 0 || write(out, &h, sizeof(h)) != sizeof(h) ||
			    write(out, numbers, h.count * 4) != (ssize_t)(h.count * 4))
				return 1;
		}
		for (uint64_t n = 0; n < blocks; n++) {
			uint64_t len = pack_len(&h, n);
			size_t i = 0;

			if (pass && (count == h.count || numbers[count] != n))
				continue;
			if (full_read(in, block, len, n * BLOCK))
				return 1;
			if (pass) {
				if (write(out, block, len) != (ssize_t)len)
					return 1;
				count++;
				continue;
			}
			while (i < len && !block[i])
				i++;
			if (i < len)
				numbers[count++] = n;
		}
		if (!pass)
			h.count = count;
		else if (fsync(out) || close(out))
			return 1;
	}
	printf("%s: %u of %llu blocks\n", output, h.count, (unsigned long long)blocks);
	return 0;
}

/* A keep-data request always fails closed, even if storage changed
 * between displaying the menu and confirming the upgrade. A restore that was cut short has
 * already put stock data over the metadata, which the keep-data install does not write. */
static int can_keep_userdata(void)
{
	uint8_t sb[2048];

	return !part_read("tmpdata", sb, sizeof(sb)) && sb[1080] == 0x53 && sb[1081] == 0xef &&
	       !part_read("userdata", sb, sizeof(sb)) &&
	       sb[1080] == 0x53 && sb[1081] == 0xef && !memcmp(sb + 1144, "CT1105_", 7);
}

static int install_run(int wipe)
{
	static const char *const reset[] = { "tmpdata", "cache", "userdata" };
	static const uint8_t no_label[4096];
	const struct item *boot;
	char path[128], hex[65];
	uint8_t bcb[64] = { 0 }, pending[sizeof(bcb)];
	uint64_t total = 0;
	uint8_t *env;

	problem[0] = 0;
	if ((!block && posix_memalign((void **)&block, 4096, BLOCK)) ||
	    (!block2 && posix_memalign((void **)&block2, 4096, BLOCK)))
		return fail("메모리가 부족합니다");
	/* The name on the cabinet is not known here. Keep all storage checks below. */
	board = board_find();
	if (board == CT1105_NO_BOARD)
		return fail("이 부팅 이미지와 TV의 기판이 맞지 않습니다. 설치하지 않았습니다");
	if (!usb_dev[0])
		return fail("USB가 보이지 않습니다");
	if (!wipe && (check_partition("userdata", 6017777664ULL) || !can_keep_userdata()))
		return fail("기존 사용자 영역을 확인할 수 없습니다. 초기화하지 않고 중단합니다");
	if (payload_read())
		return -1;
	boot = item_for(board == CT1105_BW_BOARD ? "fastplay-bw" : "fastplay");
	for (int i = 0; wipe && i < 3; i++)
		if (!item_for(reset[i]))
			return fail("이 설치 파일로는 초기화 설치를 할 수 없습니다 (%s 파일 없음)", reset[i]);
	/* Preflight all destinations before system.img, including the backup
	 * boundary. fastplaybak is checked for geometry but never writable. */
	if (check_partition("bootargs2", ENV_BYTES) || check_partition("misc", sizeof(bcb)) ||
	    check_partition("fastplay", boot->bytes) ||
	    check_partition("fastplaybak", 1) || check_partition("system", item_for("system")->bytes))
		return -1;
	for (int i = 0; wipe && i < 3; i++) {
		struct pack_head h;
		uint32_t *numbers;
		snprintf(path, sizeof(path), PAYLOAD_DIR "/%s", item_for(reset[i])->file);
		int fd = pack_open(path, &h, &numbers);
		if (fd < 0)
			return -1;
		close(fd);
		free(numbers);
		if (check_partition(reset[i], h.bytes))
			return -1;
	}
	/* The boot settings of a CT1105-BW are not written here, so they have to be the right ones already. */
	if (board == CT1105_BW_BOARD) {
		uint8_t *now_env = malloc(ENV_BYTES);

		if (now_env && !part_read("bootargs2", now_env, ENV_BYTES))
			sha256_hex(now_env, ENV_BYTES, hex);
		else
			hex[0] = 0;
		free(now_env);
		if (strcmp(hex, BW_ENV_SHA256))
			return fail("TV의 부팅 설정이 이 설치와 맞지 않습니다. 순정 앱의 ③ 단계를 먼저 하세요");
	}
	for (int i = 0; i < item_count; i++)
		if (item_used(&items[i]))
			total += items[i].bytes;

	/* 1: every file is checked before the first byte goes to the TV. */
	job_start("1/3  설치 파일 확인", total);
	for (int i = 0; i < item_count; i++) {
		int src;

		if (!item_used(&items[i]))
			continue;
		job_detail(items[i].file);
		snprintf(path, sizeof(path), PAYLOAD_DIR "/%s", items[i].file);
		src = open(path, O_RDONLY | O_CLOEXEC);
		if (src < 0)
			return fail("%s 열기 실패: %s", items[i].file, strerror(errno));
		struct stat st;
		if (fstat(src, &st) || !S_ISREG(st.st_mode) || (uint64_t)st.st_size != items[i].bytes) {
			close(src);
			return fail("%s 파일 크기가 다릅니다", items[i].file);
		}
		if (!strcmp(items[i].target, "fastplay-bw")) {
			close(src);
			if (bw_prepare(&items[i]))
				return -1;
			job_add(items[i].bytes);
			continue;
		}
		if (stream(src, 0, items[i].bytes, -1, hex)) {
			close(src);
			return -1;
		}
		close(src);
		if (strcmp(hex, items[i].sha))
			return fail("%s 파일이 손상됐습니다. 포맷하지 말고 PC 딸깍툴을 이 USB에 다시 실행하세요.", items[i].file);
	}
	env = malloc(ENV_BYTES + 1);
	snprintf(path, sizeof(path), PAYLOAD_DIR "/%s", item_for("bootargs2")->file);
	if (!env || slurp(path, (char *)env, ENV_BYTES + 1) != ENV_BYTES) {
		free(env);
		return fail("부팅 설정 파일을 읽지 못했습니다");
	}

	/*
	 * A command that is still waiting for the bootloader would bring stock settings back at the next
	 * start, and after a power cut from here on there is no whole stock system left. Without it the TV
	 * starts with the settings that started this stick. Those of a CT1105-BW were checked above.
	 */
	if (board != CT1105_BW_BOARD &&
	    (part_read("misc", pending, sizeof(pending)) ? fail("misc 영역 읽기 오류: %s", strerror(errno))
							 : memcmp(pending, bcb, sizeof(bcb)) && write_bytes("misc", bcb, sizeof(bcb)))) {
		free(env);
		return -1;
	}

	/* 2: the system. Until step 3 the TV still boots what it booted before, or this stick. */
	job_start("2/3  시스템 쓰기", item_for("system")->bytes * 2);
	if (write_file(item_for("system"))) {
		free(env);
		return -1;
	}
	/*
	 * A reset writes ready-made filesystems. Userdata already holds the drivers and boot scripts
	 * this system keeps under /data. Metadata and cache are empty but formatted: when Android had
	 * to format them itself, that first boot never started its main services.
	 */
	/* Until the new one is complete, nothing may look like a userdata that can be kept. */
	if (wipe && write_bytes("userdata", no_label, sizeof(no_label))) {
		free(env);
		return -1;
	}
	for (int i = 0; wipe && i < 3; i++) {
		const struct item *it = item_for(reset[i]);
		struct pack_head h;
		uint32_t *numbers;
		int src;

		snprintf(path, sizeof(path), PAYLOAD_DIR "/%s", it->file);
		src = pack_open(path, &h, &numbers);
		if (src < 0) {
			free(env);
			return -1;
		}
		close(src);
		free(numbers);
		job_start("2/3  사용자 영역 초기화", h.bytes + (it->bytes - sizeof(h) - h.count * 4ull) * 2);
		if (write_pack(it)) {
			free(env);
			return -1;
		}
	}

	/* 3: what the bootloader reads comes last: the boot image, then the boot settings. */
	memcpy(bcb, "boot-kernel", 11);
	memcpy(bcb + 32, "install-success-2", 17);
	job_start("3/3  부팅 영역 쓰기", board == CT1105_BW_BOARD ? boot->bytes : boot->bytes * 2);
	if (board == CT1105_BW_BOARD ? write_bytes("fastplay", bw_image, boot->bytes)
				     : write_file(boot) || write_bytes("bootargs2", env, ENV_BYTES) ||
				       write_bytes("misc", bcb, sizeof(bcb))) {
		free(env);
		return -1;
	}
	free(env);
	sync();
	say("install complete");
	return 0;
}

static int install_result, install_keep_offered, install_wipe;

static int install_work(void) { return install_run(install_wipe); }

static void install_ask_body(void)
{
	page("설치", "USB의 시스템을 TV 내장 저장소에 씁니다.");
	text(120, 300, 34, C_WARN, "지금 TV에 들어 있는 시스템은 지워집니다.");
	text(120, 362, 34, C_TEXT, install_keep_offered ? "초기화하면 계정·앱·설정도 지워집니다. 유지하면 시스템만 바꿉니다."
							: "계정·앱·설정도 모두 지워집니다. 순정으로 되돌리려면 먼저 백업해 두세요.");
	text(120, 424, 34, C_TEXT, "몇 분에서 10분쯤 걸립니다. 끝날 때까지 USB와 전원을 뽑지 마세요.");
}

static void install_done_body(void)
{
	if (install_result) {
		page("설치", "설치를 마치지 못했습니다.");
		text(120, 300, 34, C_BAD, problem);
		text(120, 362, 34, C_TEXT, "USB를 꽂은 채 재부팅하면 이 화면으로 돌아옵니다. 다시 설치해 보세요.");
		return;
	}
	page("설치", "설치를 마쳤습니다.");
	text(120, 300, 34, C_OK, "USB를 뽑고 재부팅하세요. 첫 부팅은 몇 분 걸릴 수 있습니다.");
	text(120, 362, 34, C_WARN, "다시 켤 때 부트로더가 부팅 설정을 옮깁니다. 화면이 잠시 검어도 전원을 뽑지 마세요.");
	if (board == CT1105_BW_BOARD && bw_no_wifi)
		text(120, 424, 34, C_WARN, "이 TV의 와이파이 데이터를 찾지 못했습니다. 와이파이가 안 되면 유선을 쓰세요.");
}

static void install_stock_body(void)
{
	page("설치", tv.finished ? "이 TV에는 순정 시스템이 있지만, USB의 순정 백업은 지금 이 TV에 쓸 수 없습니다."
				 : "이 TV에는 순정 시스템이 있고, 순정 백업은 아직 없습니다.");
	text(120, 300, 34, C_WARN, "백업하지 않고 설치하면 이 TV를 다시 순정으로 되돌릴 수 없습니다.");
	if (tv.finished) {
		text(120, 362, 34, C_BAD, problem);
		text(120, 424, 34, C_TEXT, "새로 백업하려면 '순정 복원'으로 순정을 켠 뒤, USB의 ct1105-stock 폴더를 PC로 옮기고");
		text(120, 486, 34, C_TEXT, "순정 앱 ③ 단계부터 다시 하세요.");
	} else if (tv.record) {
		text(120, 362, 34, C_TEXT, "순정 백업은 20~40분쯤 걸리고, USB에 5~8 GB가 더 필요합니다.");
	} else {
		text(120, 362, 34, C_TEXT, "백업하려면 순정 앱 ③ 단계를 한 USB에서 ct1105-stock으로 시작하는 폴더를");
		text(120, 424, 34, C_TEXT, "이 USB의 맨 위에 복사한 뒤 다시 하세요.");
		if (board == CT1105_BW_BOARD)	/* this board starts stock by itself without a stick */
			text(120, 486, 34, C_TEXT, "USB를 뽑고 순정을 켜서 이 USB로 ③ 단계를 다시 해도 됩니다.");
		text(120, 548, 34, C_BAD, tv.why);	/* empty when there is no folder at all */
	}
}

static void install(void)
{
	static const char *const fresh[] = { "취소", "초기화하고 설치" };
	static const char *const ours[] = { "취소", "설정 유지하고 설치", "초기화하고 설치" };
	static const char *const done[] = { "돌아가기" };
	int choice;

	/* Last chance to keep the way back to stock: there is no backup yet, or none that the restore would take. */
	if (tv.stock && (!tv.finished || job_run("순정 백업 확인", stock_check_run))) {
		static const char *const first[] = { "취소", "순정 백업 후 설치", "백업 없이 설치" }, *const without[] = { "취소", "백업 없이 설치" };

		if (!tv.finished && tv.record) {
			choice = choose(first, 3, 0, install_stock_body);
			if (!choice || (choice == 1 && stock_backup_page()))
				return;
		} else if (!choose(without, 2, 0, install_stock_body)) {
			return;
		}
	}
	/* Settings can be kept only when userdata already belongs to this system. */
	install_keep_offered = can_keep_userdata();
	choice = install_keep_offered ? choose(ours, 3, 0, install_ask_body) : choose(fresh, 2, 0, install_ask_body);
	if (!choice)
		return;
	install_wipe = !install_keep_offered || choice == 2;
	install_result = job_run("설치", install_work);
	choose(done, 1, 0, install_done_body);
}

/* ---- main menu ---- */
enum { DO_INSPECT, DO_BACKUP, DO_INSTALL, DO_STOCK, DO_LINEAGE, DO_HA, DO_REBOOT };
static const char *main_labels[DO_REBOOT + 1];
static int main_does[DO_REBOOT + 1], main_count;

static void main_menu(void)
{
	static const char *const labels[] = { "다시 검사", "USB에 백업", "설치", "순정 복원", NULL, NULL, "재부팅" };

	main_count = 0;
	for (int i = 0; i <= DO_REBOOT; i++) {
		const struct mode *m = i == DO_LINEAGE ? &modes[0] : i == DO_HA ? &modes[1] : NULL;

		if (m && !mode_ready(m))
			continue;
		main_labels[main_count] = m ? m->button : labels[i];
		main_does[main_count++] = i;
	}
}

static void restart(void)
{
	page("재부팅합니다.", "");
	flush();
	say("rebooting on request");
	umount(USB_DIR);
	sync();
	reboot(RB_AUTOBOOT);
}

static void run_failed_body(void)
{
	page("USB 시스템을 시작하지 못했습니다.", "TV 내장 저장소는 바뀐 것이 없습니다.");
	text(120, 300, 34, C_BAD, problem);
	text(120, 362, 34, C_TEXT, "재부팅하면 처음 화면으로 돌아갑니다. 포맷하지 말고 PC 딸깍툴을 이 USB에 다시 실행해 보세요.");
}

/*
 * installer --render FILE: for testing on a running system. Inspects the TV, draws the page into
 * memory and writes it as a PPM picture. Touches neither the screen nor the USB stick.
 */
static int render_to_file(const char *path)
{
	FILE *f;

	scr.w = 1920;
	scr.h = 1080;
	scr.pitch = scr.w;
	scr.shadow = calloc(scr.w * scr.h, 4);
	snprintf(usb_dev, sizeof(usb_dev), "none");
	inspect();
	main_body();
	main_menu();
	buttons(main_labels, main_count, 0);
	f = fopen(path, "wb");
	if (!f || !scr.shadow)
		return 1;
	fprintf(f, "P6\n%d %d\n255\n", scr.w, scr.h);
	for (int i = 0; i < scr.w * scr.h; i++) {
		uint8_t rgb[3] = { scr.shadow[i] >> 16, scr.shadow[i] >> 8, scr.shadow[i] };

		fwrite(rgb, 1, 3, f);
	}
	return fclose(f) ? 1 : 0;
}

int main(int argc, char **argv)
{
	int selected = 0, waited = 0;

	if (argc == 4 && !strcmp(argv[1], "--pack"))
		return pack_make(argv[2], argv[3]);
	if (argc == 3 && !strcmp(argv[1], "--render"))
		return render_to_file(argv[2]);

	mkdir("/dev", 0755);
	mkdir("/proc", 0755);
	mkdir("/sys", 0755);
	mkdir(USB_DIR, 0755);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	refresh_nodes();
	say("installer " VERSION " starting");
	screen_open();
	backlight(1);
	input_scan();
	/* A runner that could not start its system comes back here. The internal storage is detached by then. */
	if (argc == 3 && !strcmp(argv[1], "--run-failed")) {
		static const char *const again[] = { "재부팅" };

		fail("%s", argv[2]);
		choose(again, 1, 0, run_failed_body);
		restart();
	}
	inspect();
	for (;;) {
		static int asked;
		const struct mode *wanted = asked ? NULL : mode_wanted();
		int key;

		if (wanted) {
			asked = 1;
			if (mode_countdown(wanted)) {
				static const char *const back[] = { "돌아가기" };

				mode_start(wanted);
				choose(back, 1, 0, run_failed_body);
				inspect();
			}
		}
		main_menu();
		if (selected >= main_count)
			selected = 0;
		main_body();
		buttons(main_labels, main_count, selected);
		flush();
		key = key_wait(1000);
		if (usb_gone()) {	/* another one, or the same with other files, may come */
			waited = 0;
			inspect();
			continue;
		}
		if (key == K_NONE) {
			/* The USB stick and USB keyboards can show up a few seconds after boot. */
			if (!usb_dev[0] && waited++ < 30) {
				input_scan();
				if (!usb_mount())
					inspect();
			}
			continue;
		}
		if (key != K_OK) {
			selected = (selected + (key == K_NEXT ? 1 : main_count - 1)) % main_count;
			continue;
		}
		switch (main_does[selected]) {
		case DO_BACKUP:
			if (tv.stock || tv.cut)
				stock_backup_page();
			else
				backup();
			break;
		case DO_INSTALL:
			install();
			break;
		case DO_STOCK:
			stock_restore_page();
			break;
		case DO_LINEAGE:
		case DO_HA: {
			static const char *const back[] = { "돌아가기" };

			mode_start(&modes[main_does[selected] - DO_LINEAGE]);
			choose(back, 1, 0, run_failed_body);
			break;
		}
		case DO_REBOOT:
			restart();
		}
		inspect();
	}
}
