/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_HDMI_EDID_H
#define CT1105_HDMI_EDID_H

/* The shared transmitter is downstream of the fixed DRM canvas. Parse
 * explicitly advertised timings only, never infer a mode from max size. */
struct ct_hdmi_sink {
	u32 modes;
	u16 address;
	u8 preferred;
};

static u8 ct_dtd_vic(const u8 *d)
{
	unsigned int clock = d[0] | (d[1] << 8);
	unsigned int w = d[2] | ((d[4] & 0xf0) << 4);
	unsigned int h = d[5] | ((d[7] & 0xf0) << 4);
	unsigned int ht = w + d[3] + ((d[4] & 15) << 8);
	unsigned int vt = h + d[6] + ((d[7] & 15) << 8);
	unsigned int fp = d[8] | ((d[11] & 0xc0) << 2);
	unsigned int sync = d[9] | ((d[11] & 0x30) << 4);

	/* Progressive, positive separate sync, no stereo or borders. */
	if (!clock || d[17] != 0x1e || d[15] || d[16] || (d[11] & 15))
		return 0;
	if (w == 1920 && h == 1080 && vt == 1125 && sync == 44 && d[10] == 0x45) {
		if (ht == 2200 && fp == 88 && (clock == 14850 || clock == 14835))
			return 16;
		if (ht == 2640 && fp == 528 && clock == 14850)
			return 31;
	}
	if (w == 1280 && h == 720 && vt == 750 && sync == 40 && d[10] == 0x55) {
		if (ht == 1650 && fp == 110 && (clock == 7425 || clock == 7418))
			return 4;
		if (ht == 1980 && fp == 440 && clock == 7425)
			return 19;
	}
	return 0;
}

static bool ct_valid_pa(u16 addr)
{
	/* No root-TV address, and no occupied port after an empty level. */
	if (addr < 0x1000 || addr == 0xffff)
		return false;
	while (!(addr & 15))
		addr >>= 4;
	while (addr) {
		if (!(addr & 15))
			return false;
		addr >>= 4;
	}
	return true;
}

static void ct_add_vic(struct ct_hdmi_sink *sink, u32 allowed, u8 vic, bool native)
{
	if (!vic || vic >= 32 || !(allowed & BIT(vic)))
		return;
	sink->modes |= BIT(vic);
	if (native && !sink->preferred)
		sink->preferred = vic;
}

/* The DDC reader checks every block checksum and base header before this. */
static int ct_parse_edid(const u8 *edid, size_t len, u32 allowed, struct ct_hdmi_sink *sink)
{
	static const u8 order[] = { 16, 31, 4, 19 };
	bool found_pa = false;
	unsigned int i, block;

	*sink = (struct ct_hdmi_sink){ .address = 0xffff };
	if (len < 128 || len != 128U * (edid[126] + 1) || edid[18] != 1 ||
	    !(edid[20] & 0x80))
		return -EBADMSG;
	for (i = 54; i + 18 <= 126; i += 18)
		ct_add_vic(sink, allowed, ct_dtd_vic(edid + i), i == 54 && (edid[24] & 2));
	for (block = 1; block <= edid[126]; block++) {
		const u8 *e = edid + block * 128;
		unsigned int end = e[2];

		if (e[0] != 2 || !end)
			continue;
		if (end < 4 || end > 127)
			return -EBADMSG;
		for (i = 4; e[1] >= 3 && i < end; ) {
			u8 tag = e[i] >> 5, n = e[i] & 31;
			const u8 *p = e + ++i;
			unsigned int j;

			if (n > end - i)
				return -EBADMSG;
			if (tag == 2) {
				for (j = 0; j < n; j++) {
					/* 193..253 are extended VICs, not native SVDs. */
					if (p[j] < 193)
						ct_add_vic(sink, allowed, p[j] & 127, p[j] & 128);
				}
			} else if (tag == 3 && n >= 5 && p[0] == 3 && p[1] == 12 && !p[2]) {
				u16 pa = (p[3] << 8) | p[4];

				if (!ct_valid_pa(pa) || (found_pa && sink->address != pa))
					pa = 0xffff;
				found_pa = true;
				sink->address = pa;
			}
			i += n;
		}
		for (i = end; i + 18 <= 127; i += 18)
			ct_add_vic(sink, allowed, ct_dtd_vic(e + i), (i - end) / 18 < (e[3] & 15));
	}
	for (i = 0; !sink->preferred && i < ARRAY_SIZE(order); i++)
		if (sink->modes & BIT(order[i]))
			sink->preferred = order[i];
	return sink->preferred ? 0 : -EOPNOTSUPP;
}
#endif
