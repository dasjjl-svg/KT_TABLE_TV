/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_DDR_BOOT_H
#define CT1105_DDR_BOOT_H

#include "ct1105_pmoc_ddr.h"

/*
 * RAM model of the CV200 p18 early wake consumer. All buffers are distinct,
 * owner-provided host-order RAM snapshots, stable for the entire call. Epoch
 * and publication come from the enclosing transaction, never from GEN16.
 * No addresses in the table or receipt are dereferenced. No physical I/O.
 */
#define CT_DDR_WRITES 80U

struct ct1105_ddr_receipt {
	ct1105_pmoc_u32 epoch, read_words, writes, readbacks;
	ct1105_pmoc_u32 addr[CT_DDR_WRITES], value[CT_DDR_WRITES];
	ct1105_pmoc_u32 state[CT_DDR_STATE];
};

/* Fixed source indices and destinations for the 76 lane samples, then
 * PHY +0x70 high, low and +0x04 command, clear. Never size a loop from SRAM.
 */
static inline unsigned int ct1105_ddr_source(unsigned int i)
{
	static const unsigned char pos[6] = { 2, 3, 4, 7, 10, 11 };

	if (i < 52)
		return 2 + i + 2 * (i / 13);
	if (i < 76)
		return 60 + (i - 52) / 6 * 12 + pos[(i - 52) % 6];
	return 110 + (i - 76) * 3;
}

static inline ct1105_pmoc_u32 ct1105_ddr_destination(unsigned int i)
{
	static const unsigned short off[6] = {
		0x61c, 0x620, 0x624, 0x640, 0x270, 0x274
	};

	if (i < 52)
		return 0xf8a3c210U + (i / 13) * 0x80 + (i % 13) * 4;
	if (i < 76)
		return 0xf8a3c000U + (i - 52) / 6 * 0x80 + off[(i - 52) % 6];
	return i < 78 ? 0xf8a3c070U : 0xf8a3c004U;
}

static inline int ct1105_ddr_boot(ct1105_pmoc_u32 tag,
				  const ct1105_pmoc_u32 *table,
				  const ct1105_pmoc_u32 *again, unsigned int nr,
				  const ct1105_pmoc_u32 *before,
				  ct1105_pmoc_u32 epoch, ct1105_pmoc_u32 published_epoch,
				  struct ct1105_ddr_receipt *out)
{
	ct1105_pmoc_u32 saved[CT_DDR_WORDS], prior, command = 0;
	unsigned int i;
	int ret;

	if (!out)
		return -EINVAL;
	prior = out->epoch;
	out->epoch = out->read_words = out->writes = out->readbacks = 0;
	if (prior || !epoch || epoch != published_epoch)
		return -ESTALE;
	if (tag != CT_DDR_TAG || nr != CT_DDR_WORDS || !table || !again ||
	    table == again || !before)
		return -EINVAL;

	for (i = 0; i < CT_DDR_WORDS; i++)
		saved[i] = table[i];
	for (i = 0; i < CT_DDR_WORDS; i++)
		if (saved[i] != again[i])
			return -EAGAIN;
	ret = ct1105_ddr_table(tag, saved, nr);
	if (ret)
		return ret;
	for (i = 0; i < 76; i++)
		if (saved[ct1105_ddr_source(i)] != before[i])
			return -EIO;
	if (saved[110] != (before[76] | 0x80000U) ||
	    saved[113] != (before[76] & ~0x80000U))
		return -EIO;

	out->read_words = CT_DDR_WORDS;
	for (i = 0; i < CT_DDR_WRITES; i++) {
		ct1105_pmoc_u32 v = saved[ct1105_ddr_source(i)];

		out->addr[i] = ct1105_ddr_destination(i);
		out->value[i] = v;
		if (i < 76)
			out->state[i] = v;
		else if (i < 78)
			out->state[76] = v;
		else
			command = v;
		out->writes++;
	}
	if (command || ct1105_ddr_compare(tag, saved, before, out->state))
		return -EIO;
	out->readbacks = CT_DDR_STATE;
	/* The single owner commits only after the complete modeled readback. */
	out->epoch = epoch;
	return 0;
}

/* Also require the caller's independent post-wake snapshot. */
static inline int ct1105_ddr_postflight(ct1105_pmoc_u32 tag,
					const ct1105_pmoc_u32 *table, unsigned int nr,
					const ct1105_pmoc_u32 *before,
					const ct1105_pmoc_u32 *after,
					ct1105_pmoc_u32 epoch,
					const struct ct1105_ddr_receipt *out)
{
	unsigned int i;
	int ret;

	if (!out || nr != CT_DDR_WORDS || !before || !after)
		return -EINVAL;
	if (!epoch || out->epoch != epoch)
		return -ESTALE;
	if (out->read_words != CT_DDR_WORDS || out->writes != CT_DDR_WRITES ||
	    out->readbacks != CT_DDR_STATE)
		return -EIO;
	ret = ct1105_ddr_compare(tag, table, before, after);
	if (ret)
		return ret;
	for (i = 0; i < CT_DDR_WRITES; i++)
		if (out->addr[i] != ct1105_ddr_destination(i) ||
		    out->value[i] != table[ct1105_ddr_source(i)])
			return -EIO;
	for (i = 0; i < CT_DDR_STATE; i++)
		if (out->state[i] != after[i])
			return -EIO;
	return 0;
}
#endif
