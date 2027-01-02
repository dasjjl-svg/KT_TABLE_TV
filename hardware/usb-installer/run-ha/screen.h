/* SPDX-License-Identifier: MIT */
/*
 * Screen, text and remote keys of run-ha. The same way as in ../installer.c, from which the drawing code
 * comes: one DRM dumb buffer through a shadow copy, glyphs from ../gen_font.py, device nodes from sysfs
 * because the kernel has no devtmpfs. say() is the program's log.
 */
#ifndef CT1105_RUN_HA_SCREEN_H
#define CT1105_RUN_HA_SCREEN_H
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

static void say(const char *format, ...) __attribute__((format(printf, 1, 2)));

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
		if (!strncmp(name, "mmcblk", 6) || !strncmp(name, "mtd", 3))
			continue;	/* the TV's own storage is none of our business */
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

/* ---- input: every /dev/input/event* ---- */
enum { K_NONE, K_PREV, K_NEXT, K_OK, K_BACK, K_POWER, K_OTHER };
static struct pollfd inputs[16];
static int input_count;

static void input_scan(void)
{
	char path[64];

	while (input_count)
		close(inputs[--input_count].fd);
	refresh_nodes();
	for (int i = 0; i < 16; i++) {
		snprintf(path, sizeof(path), "/dev/input/event%d", i);
		int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);

		if (fd >= 0)
			inputs[input_count++] = (struct pollfd){ .fd = fd, .events = POLLIN };
	}
}

/* The next key that went down, or K_NONE. Never waits. */
static int key_read(void)
{
	struct input_event ev;

	for (int i = 0; i < input_count; i++)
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
			case KEY_BACK: case KEY_EXIT: case KEY_ESC:
				return K_BACK;
			case KEY_POWER: case KEY_SLEEP:
				return K_POWER;
			}
			return K_OTHER;
		}
	return K_NONE;
}
#endif
