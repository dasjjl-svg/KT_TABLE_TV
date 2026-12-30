/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PMOC_DDR_H
#define CT1105_PMOC_DDR_H
#include "ct1105_pmoc_params.h"

/* p18 plain CV200 only. The tag is compared as data. Never map an address
 * supplied in a wake record or perform DDR-controller writes from Linux.
 */
#define CT_DDR_TAG     0xf8407100U
#define CT_DDR_START   0x7100U
#define CT_DDR_WORDS   121U
#define CT_DDR_STATE   77U
#define CT_WATCH_WORDS 1024U

static inline int ct1105_ddr_table(ct1105_pmoc_u32 tag, const ct1105_pmoc_u32 *w,
				   unsigned int nr)
{
	unsigned int lane, n = 0;
	ct1105_pmoc_u32 high, low;

	if (!w || nr != CT_DDR_WORDS || tag != CT_DDR_TAG)
		return -EINVAL;
	/* Fixed stride, independent of untrusted counts. */
#define CT_DDR_GROUP(len, addr) do {					\
	if (w[n] != (len) || w[n + 1] != (addr))			\
		return -EBADMSG;					\
	n += (len) + 2;						\
} while (0)
	for (lane = 0; lane < 4; lane++)
		CT_DDR_GROUP(13, 0xf8a3c210U + lane * 0x80);
	for (lane = 0; lane < 4; lane++) {
		CT_DDR_GROUP(3, 0xf8a3c61cU + lane * 0x80);
		CT_DDR_GROUP(1, 0xf8a3c640U + lane * 0x80);
		CT_DDR_GROUP(2, 0xf8a3c270U + lane * 0x80);
	}
	CT_DDR_GROUP(1, 0xf8a3c070U);
	high = w[n - 1];
	CT_DDR_GROUP(1, 0xf8a3c070U);
	low = w[n - 1];
	/* Conservative: the two source samples must agree outside bit 19. */
	if ((high ^ low) != 0x80000U || (low & 0x80000U))
		return -EBADMSG;
	CT_DDR_GROUP(1, 0xf8a3c004U);
	if (w[n - 1] != 0x8000)
		return -EBADMSG;
	CT_DDR_GROUP(1, 0xf8a3c004U);
#undef CT_DDR_GROUP
	return n + 1 == nr && !w[n - 1] && !w[n] ? 0 : -EBADMSG;
}

/* Compare all lane values, not just the structure of the table. Index
 * snapshots by a fixed provider-defined order, never by firmware addresses.
 * The last sample is PHY +0x70, which the wake code pulses high then low.
 */
static inline int ct1105_ddr_compare(ct1105_pmoc_u32 tag, const ct1105_pmoc_u32 *w,
				     const ct1105_pmoc_u32 *before,
				     const ct1105_pmoc_u32 *after)
{
	unsigned int n = 0, i = 0, g, j;
	int ret = ct1105_ddr_table(tag, w, CT_DDR_WORDS);

	if (ret || !before || !after)
		return ret ? ret : -EINVAL;
	for (g = 0; g < 16; g++) {
		unsigned int len = w[n];

		if (len > 76 - i || n + 2 + len > 108)
			return -EBADMSG;
		n += 2;
		for (j = 0; j < len; j++, i++, n++)
			if (w[n] != before[i] || after[i] != before[i])
				return -EIO;
	}
	if (n != 108 || i != 76 || w[110] != (before[76] | 0x80000U) ||
	    w[113] != (before[76] & ~0x80000U) || after[76] != w[113])
		return -EIO;
	return 0;
}

/* One isolated 4 KiB page. This detects local corruption, never asserts
 * that the DRAM as a whole, firmware training data or caches survived.
 */
static inline ct1105_pmoc_u32 ct1105_watch_word(unsigned int seq, unsigned int i)
{
	return (0x974b23c1U * seq) ^ (0x9e3779b9U * (i + 1)) ^ 0x55aa33ccU;
}

static inline void ct1105_watch_fill(volatile ct1105_pmoc_u32 *p, unsigned int seq)
{
	unsigned int i;

	for (i = 0; i < CT_WATCH_WORDS; i++)
		p[i] = ct1105_watch_word(seq, i);
}

static inline int ct1105_watch_verify(const volatile ct1105_pmoc_u32 *p, unsigned int seq)
{
	unsigned int i;

	if (!p || !seq)
		return -EINVAL;
	for (i = 0; i < CT_WATCH_WORDS; i++)
		if (p[i] != ct1105_watch_word(seq, i))
			return -EIO;
	return 0;
}
#endif
