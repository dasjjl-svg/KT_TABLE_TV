// SPDX-License-Identifier: MIT
/*
 * CT1105-SB USB installer, stage 1: boot from the USB stick, draw on the panel, take the remote,
 * and report what is on the TV. This stage opens every block device read-only and writes nothing.
 *
 * It runs as PID 1 (/init) from the initramfs of the installer boot image. The kernel has no
 * devtmpfs, so device nodes are made from sysfs.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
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

static void sha256_hex(const uint8_t *data, size_t len, char hex[65])
{
	uint32_t s[8] = { 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19 };
	uint8_t tail[128] = { 0 };
	size_t done = len & ~(size_t)63, rest = len - done, pad;
	uint64_t bits = (uint64_t)len * 8;

	for (size_t i = 0; i < done; i += 64)
		sha_block(s, data + i);
	memcpy(tail, data + done, rest);
	tail[rest] = 0x80;
	pad = rest < 56 ? 64 : 128;
	for (int i = 0; i < 8; i++)
		tail[pad - 1 - i] = bits >> (8 * i);
	sha_block(s, tail);
	if (pad == 128)
		sha_block(s, tail + 64);
	for (int i = 0; i < 8; i++)
		sprintf(hex + i * 8, "%08x", s[i]);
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
static void draw(int selected)
{
	static const char *buttons[] = { "다시 검사", "재부팅" };
	int y = 250, x = 120;

	rect(0, 0, scr.w, scr.h, C_BG);
	text(120, 70, 54, C_TEXT, "CT1105-SB USB 설치 프로그램");
	text(120, 150, 34, C_DIM, "1단계 시험판입니다. 기기를 읽기만 하고 아무것도 쓰지 않습니다.");
	rect(120, 215, scr.w - 240, 2, C_PANEL);
	for (int i = 0; i < report_count; i++, y += 62) {
		text(120, y, 34, C_DIM, report[i].label);
		text(520, y, 34, report[i].color, report[i].value);
	}
	for (int i = 0; i < 2; i++) {
		int w = text_width(34, buttons[i]) + 96;

		rect(x, 900, w, 84, i == selected ? C_ACCENT : C_PANEL);
		text(x + 48, 920, 34, C_TEXT, buttons[i]);
		x += w + 32;
	}
	text(120, 1010, 34, C_DIM, "리모컨 방향키로 고르고 확인을 누르세요. 재부팅 전에 USB를 뽑으면 원래 시스템으로 켜집니다.");
	flush();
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
	draw(0);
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

	if (argc == 3 && !strcmp(argv[1], "--render"))
		return render_to_file(argv[2]);

	mkdir("/dev", 0755);
	mkdir("/proc", 0755);
	mkdir("/sys", 0755);
	mkdir(USB_DIR, 0755);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	refresh_nodes();
	say("stage 1 (read-only) starting");
	screen_open();
	input_scan();
	inspect();
	draw(selected);
	for (;;) {
		int key = key_wait(1000);

		if (key == K_NONE) {
			/* The USB stick and USB keyboards can show up a few seconds after boot. */
			if (!usb_dev[0] && waited++ < 30) {
				input_scan();
				if (!usb_mount()) {
					inspect();
					draw(selected);
				}
			}
			continue;
		}
		if (key == K_PREV || key == K_NEXT) {
			selected ^= 1;
		} else if (selected == 0) {
			inspect();
		} else {
			rect(0, 0, scr.w, scr.h, C_BG);
			text(120, 500, 54, C_TEXT, "재부팅합니다.");
			flush();
			say("rebooting on request");
			umount(USB_DIR);
			sync();
			reboot(RB_AUTOBOOT);
		}
		draw(selected);
	}
}
