// SPDX-License-Identifier: MIT
/*
 * CT1105-SB / CT1105-LW / CT1105 USB installer: boot from the USB stick, draw on the panel, take the remote, report
 * what is on the TV, back the internal storage up to the stick and install the system from it.
 *
 * The TV is written in one place only, through target_open() in the install section, and only
 * after the person confirms on the install page. Everything else opens the TV's storage
 * read-only. The backup writes its own folder on the USB stick.
 *
 * It runs as PID 1 (/init) from the initramfs of the installer boot image. The kernel has no
 * devtmpfs, so device nodes are made from sysfs.
 */
#define _GNU_SOURCE
#include "usb_model.h"
#include "usb_layout.h"
#include <dirent.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <errno.h>
#include <fcntl.h>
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
#define ENV_BYTES 0x10000
#define USB_DIR "/usb"
#define BOOT_FILE "ct1105.img"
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

/* ---- SHA-256 and CRC-32 ---- */
static const uint32_t sha_k[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
	0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
	0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
	0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
	0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
	0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
	0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
	0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

static uint32_t ror(uint32_t v, int n) { return v >> n | v << (32 - n); }

static void sha_block(uint32_t s[8], const uint8_t *p)
{
	uint32_t w[64], a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7];

	for (int i = 0; i < 16; i++)
		w[i] = (uint32_t)p[i * 4] << 24 | p[i * 4 + 1] << 16 | p[i * 4 + 2] << 8 | p[i * 4 + 3];
	for (int i = 16; i < 64; i++)
		w[i] = w[i - 16] + (ror(w[i - 15], 7) ^ ror(w[i - 15], 18) ^ w[i - 15] >> 3) + w[i - 7] +
		       (ror(w[i - 2], 17) ^ ror(w[i - 2], 19) ^ w[i - 2] >> 10);
	for (int i = 0; i < 64; i++) {
		uint32_t t1 = h + (ror(e, 6) ^ ror(e, 11) ^ ror(e, 25)) + ((e & f) ^ (~e & g)) + sha_k[i] + w[i];
		uint32_t t2 = (ror(a, 2) ^ ror(a, 13) ^ ror(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));

		h = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
	}
	s[0] += a; s[1] += b; s[2] += c; s[3] += d; s[4] += e; s[5] += f; s[6] += g; s[7] += h;
}

struct sha { uint32_t s[8]; uint64_t len; uint8_t buf[64]; size_t fill; };

static void sha_init(struct sha *c)
{
	static const uint32_t start[8] = { 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
					   0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19 };

	memcpy(c->s, start, sizeof(start));
	c->len = 0;
	c->fill = 0;
}

static void sha_update(struct sha *c, const uint8_t *data, size_t len)
{
	c->len += len;
	if (c->fill) {
		size_t take = 64 - c->fill < len ? 64 - c->fill : len;

		memcpy(c->buf + c->fill, data, take);
		c->fill += take;
		data += take;
		len -= take;
		if (c->fill < 64)
			return;
		sha_block(c->s, c->buf);
		c->fill = 0;
	}
	for (; len >= 64; data += 64, len -= 64)
		sha_block(c->s, data);
	memcpy(c->buf, data, len);
	c->fill = len;
}

static void sha_final(struct sha *c, char hex[65])
{
	uint64_t bits = c->len * 8;
	uint8_t pad[72] = { 0x80 }, length[8];
	size_t n = (c->fill < 56 ? 56 : 120) - c->fill;

	for (int i = 0; i < 8; i++)
		length[i] = bits >> (56 - 8 * i);
	sha_update(c, pad, n);
	sha_update(c, length, 8);
	for (int i = 0; i < 8; i++)
		sprintf(hex + i * 8, "%08x", c->s[i]);
}

static void sha256_hex(const uint8_t *data, size_t len, char hex[65])
{
	struct sha c;

	sha_init(&c);
	sha_update(&c, data, len);
	sha_final(&c, hex);
}

static uint32_t crc32_of(const uint8_t *p, size_t n)
{
	uint32_t c = ~0u;

	while (n--) {
		c ^= *p++;
		for (int k = 0; k < 8; k++)
			c = c >> 1 ^ (0xedb88320 & -(c & 1));
	}
	return ~c;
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

/* ---- input: every /dev/input/event* ---- */
enum { K_NONE, K_PREV, K_NEXT, K_OK };
static struct pollfd inputs[16];
static int input_count;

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
			switch (ev.code) {
			case KEY_UP: case KEY_LEFT: case KEY_VOLUMEUP: case KEY_CHANNELUP:
				return K_PREV;
			case KEY_DOWN: case KEY_RIGHT: case KEY_VOLUMEDOWN: case KEY_CHANNELDOWN: case KEY_TAB:
				return K_NEXT;
			case KEY_OK: case KEY_ENTER: case KEY_KPENTER: case KEY_SELECT: case KEY_SPACE:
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

static int usb_mount(void)
{
	static const char *types[] = { "vfat", "exfat" };
	char path[64];
	struct dirent *e;
	DIR *d;

	if (usb_dev[0])
		return 0;
	refresh_nodes();
	d = opendir("/sys/class/block");
	if (!d)
		return -1;
	while ((e = readdir(d)) && !usb_dev[0]) {
		if (strncmp(e->d_name, "sd", 2))
			continue;
		snprintf(path, sizeof(path), "/dev/%s", e->d_name);
		for (unsigned t = 0; t < 2; t++)
			if (!mount(path, USB_DIR, types[t], MS_RDONLY | MS_NOATIME, t ? "" : "utf8")) {
				snprintf(usb_dev, sizeof(usb_dev), "%s", e->d_name);
				break;
			}
	}
	closedir(d);
	return usb_dev[0] ? 0 : -1;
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
		if (!strncmp(hex, STOCK_P1_SHA256, 16))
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
			add(C_OK, "현재 부팅 설정", "USB 우선, 없으면 내장 저장소");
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
		int has_image = !stat(USB_DIR "/" BOOT_FILE, &st);

		add(has_image ? C_OK : C_WARN, "USB", "%s, 전체 %.1f GB, 여유 %.1f GB, %s %s", usb_dev,
		    (double)vfs.f_blocks * vfs.f_frsize / 1e9, (double)vfs.f_bavail * vfs.f_frsize / 1e9, BOOT_FILE,
		    has_image ? "있음" : "없음");
	} else {
		add(C_WARN, "USB", "아직 보이지 않습니다");
	}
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

static void buttons(const char *const *labels, int count, int selected)
{
	int x = 120;

	for (int i = 0; i < count; i++) {
		int w = text_width(34, labels[i]) + 96;

		rect(x, 900, w, 84, i == selected ? C_ACCENT : C_PANEL);
		text(x + 48, 920, 34, C_TEXT, labels[i]);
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
	int y = 250;

	page("CT1105-SB / CT1105-LW / CT1105 USB 설치 v1.1.7", "백업은 USB에만 저장합니다. 설치는 확인을 거친 뒤에만 TV에 씁니다.");
	for (int i = 0; i < report_count; i++, y += 62) {
		text(120, y, 34, C_DIM, report[i].label);
		text(520, y, 34, report[i].color, report[i].value);
	}
	text(120, 1010, 34, C_DIM, "리모컨 방향키로 고르고 확인을 누르세요. 재부팅 전에 USB를 뽑으면 원래 시스템으로 켜집니다.");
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

	/* One folder per TV, named after the eMMC serial, so a stick can hold more than one backup. */
	if (slurp("/sys/class/block/mmcblk0/device/cid", cid, sizeof(cid)) < 26)
		return fail("내장 저장소의 고유 번호를 읽지 못했습니다");
	snprintf(backup_dir, sizeof(backup_dir), USB_DIR "/ct1105-backup-%.8s", cid + 18);
	if (usb_writable(1))
		return fail("USB를 쓰기 가능으로 바꾸지 못했습니다: %s", strerror(errno));
	if (mkdir(backup_dir, 0755) && errno != EEXIST)
		return fail("백업 폴더를 만들지 못했습니다: %s", strerror(errno));
	snprintf(path, sizeof(path), "%s/manifest.txt", backup_dir);
	snprintf(tmp, sizeof(tmp), "%s/manifest.new", backup_dir);
	unlink(path);		/* a backup counts only when its manifest was written at the very end */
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
	if (usb_writable(0) || umount(USB_DIR))
		return fail("USB를 다시 붙이지 못했습니다: %s", strerror(errno));
	snprintf(line, sizeof(line), "%s", usb_dev);
	usb_dev[0] = 0;
	if (usb_mount() || strcmp(line, usb_dev))
		return fail("USB를 다시 붙이지 못했습니다");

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

	page("내장 저장소 백업", "TV를 지금 상태의 시스템으로 되돌릴 수 있도록 USB에 복사합니다.");
	snprintf(line, sizeof(line), "USB에 약 %.1f GB를 씁니다. 20분쯤 걸립니다.", total / 1e9);
	text(120, 300, 34, C_TEXT, line);
	text(120, 362, 34, C_TEXT, skipped_size ? "계정·앱·설정이 든 사용자 영역은 백업하지 않습니다. 되돌린 뒤에는 다시 로그인해야 합니다."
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
	pthread_t thread;
	int painting;

	if (choose(ask, 2, 0, backup_ask_body) != 1)
		return;
	started = now();
	job = (struct job){ .title = "내장 저장소 백업", .step = "준비 중", .started = started, .running = 1 };
	painting = !pthread_create(&thread, NULL, painter, NULL);
	backup_result = backup_run();
	pthread_mutex_lock(&job_lock);
	job.running = 0;
	pthread_mutex_unlock(&job_lock);
	if (painting)
		pthread_join(thread, NULL);
	backup_seconds = now() - started;
	if (backup_result)
		usb_writable(0);
	choose(done, 1, 0, backup_done_body);
}

/*
 * installer --render FILE: for testing on a running system. Inspects the TV, draws the page into
 * memory and writes it as a PPM picture. Touches neither the screen nor the USB stick.
 */
/* ---- install: the only code that writes to the TV ---- */
#define PAYLOAD_DIR USB_DIR "/ct1105"

/* manifest.txt line: "<sha256> <bytes> <file> <partition name>" */
struct item { char sha[65]; uint64_t bytes; char file[48]; char target[24]; };
static struct item items[6];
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
#define CT1105_MANIFEST_SHA256 "8f6a6ff6f2087814df4287c59e0fbc3e621173bac9cfa531ae65fc3756cc7fa9"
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
		if (count == 6 || sscanf(line, "%64s %llu %47s %23s", it.sha, &bytes, it.file, it.target) != 4 ||
		    strlen(it.sha) != 64 || strchr(it.file, '/')) {
			fclose(f);
			return fail("설치 파일 목록이 손상됐습니다");
		}
		it.bytes = bytes;
		items[count++] = it;
	}
	fclose(f);
	item_count = count;
	if (!item_for("system") || !item_for("fastplay") || !item_for("bootargs2") ||
	    item_for("bootargs2")->bytes != ENV_BYTES)
		return fail("설치 파일 목록에 필요한 항목이 없습니다");
	return 0;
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

/* Zeroes the whole partition, writes the blocks of the pack, then hashes them back from the storage. */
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
	at = sizeof(h) + (uint64_t)h.count * 4;
	for (uint32_t i = 0; i < h.count && !bad; i++) {
		uint64_t len = pack_len(&h, numbers[i]);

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
 * between displaying the menu and confirming the upgrade. */
static int can_keep_userdata(void)
{
	uint8_t sb[2048];

	return !part_read("userdata", sb, sizeof(sb)) &&
	       sb[1080] == 0x53 && sb[1081] == 0xef && !memcmp(sb + 1144, "CT1105_", 7);
}

static int install_run(int wipe)
{
	static const char *const reset[] = { "tmpdata", "cache", "userdata" };
	char model[128] = "", path[128], hex[65];
	uint8_t bcb[64] = { 0 };
	uint64_t total = 0;
	uint8_t *env;

	problem[0] = 0;
	if ((!block && posix_memalign((void **)&block, 4096, BLOCK)) ||
	    (!block2 && posix_memalign((void **)&block2, 4096, BLOCK)))
		return fail("메모리가 부족합니다");
	slurp("/proc/device-tree/model", model, sizeof(model));
	/* Both finishes use the same SB device tree. An installer DT alone
	 * does not identify the cabinet. Keep all storage checks below. */
	if (!ct1105_usb_model(model))
		return fail("CT1105-SB, CT1105-LW 또는 CT1105에서만 설치할 수 있습니다");
	if (!usb_dev[0])
		return fail("USB가 보이지 않습니다");
	if (!wipe && (check_partition("userdata", 6017777664ULL) || !can_keep_userdata()))
		return fail("기존 사용자 영역을 확인할 수 없습니다. 초기화하지 않고 중단합니다");
	if (payload_read())
		return -1;
	for (int i = 0; wipe && i < 3; i++)
		if (!item_for(reset[i]))
			return fail("이 설치 파일로는 초기화 설치를 할 수 없습니다 (%s 파일 없음)", reset[i]);
	/* Preflight all destinations before system.img, including the backup
	 * boundary. fastplaybak is checked for geometry but never writable. */
	if (check_partition("bootargs2", ENV_BYTES) || check_partition("misc", sizeof(bcb)) ||
	    check_partition("fastplay", item_for("fastplay")->bytes) ||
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
	for (int i = 0; i < item_count; i++)
		total += items[i].bytes;

	/* 1: every file is checked before the first byte goes to the TV. */
	job_start("1/3  설치 파일 확인", total);
	for (int i = 0; i < item_count; i++) {
		int src;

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
		if (stream(src, 0, items[i].bytes, -1, hex)) {
			close(src);
			return -1;
		}
		close(src);
		if (strcmp(hex, items[i].sha))
			return fail("%s 파일이 손상됐습니다. USB를 다시 만들어 주세요.", items[i].file);
	}
	env = malloc(ENV_BYTES + 1);
	snprintf(path, sizeof(path), PAYLOAD_DIR "/%s", item_for("bootargs2")->file);
	if (!env || slurp(path, (char *)env, ENV_BYTES + 1) != ENV_BYTES) {
		free(env);
		return fail("부팅 설정 파일을 읽지 못했습니다");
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
	job_start("3/3  부팅 영역 쓰기", item_for("fastplay")->bytes * 2);
	memcpy(bcb, "boot-kernel", 11);
	memcpy(bcb + 32, "install-success-2", 17);
	if (write_file(item_for("fastplay")) || write_bytes("bootargs2", env, ENV_BYTES) ||
	    write_bytes("misc", bcb, sizeof(bcb))) {
		free(env);
		return -1;
	}
	free(env);
	sync();
	say("install complete");
	return 0;
}

static int install_result, install_keep_offered;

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
}

static void install(void)
{
	static const char *const fresh[] = { "취소", "초기화하고 설치" };
	static const char *const ours[] = { "취소", "설정 유지하고 설치", "초기화하고 설치" };
	static const char *const done[] = { "돌아가기" };
	pthread_t thread;
	int choice, painting;

	/* Settings can be kept only when userdata already belongs to this system. */
	install_keep_offered = can_keep_userdata();
	choice = install_keep_offered ? choose(ours, 3, 0, install_ask_body) : choose(fresh, 2, 0, install_ask_body);
	if (!choice)
		return;
	job = (struct job){ .title = "설치", .step = "준비 중", .started = now(), .running = 1 };
	painting = !pthread_create(&thread, NULL, painter, NULL);
	install_result = install_run(!install_keep_offered || choice == 2);
	pthread_mutex_lock(&job_lock);
	job.running = 0;
	pthread_mutex_unlock(&job_lock);
	if (painting)
		pthread_join(thread, NULL);
	choose(done, 1, 0, install_done_body);
}

static const char *const main_buttons[] = { "다시 검사", "USB에 백업", "설치", "재부팅" };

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
	buttons(main_buttons, 4, 0);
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
	say("installer starting");
	screen_open();
	input_scan();
	inspect();
	for (;;) {
		int key;

		main_body();
		buttons(main_buttons, 4, selected);
		flush();
		key = key_wait(1000);
		if (key == K_NONE) {
			/* The USB stick and USB keyboards can show up a few seconds after boot. */
			if (!usb_dev[0] && waited++ < 30) {
				input_scan();
				if (!usb_mount())
					inspect();
			}
		} else if (key != K_OK) {
			selected = (selected + (key == K_NEXT ? 1 : 3)) % 4;
		} else if (selected == 0) {
			inspect();
		} else if (selected == 1) {
			backup();
			inspect();
		} else if (selected == 2) {
			install();
			inspect();
		} else {
			page("재부팅합니다.", "");
			flush();
			say("rebooting on request");
			umount(USB_DIR);
			sync();
			reboot(RB_AUTOBOOT);
		}
	}
}
