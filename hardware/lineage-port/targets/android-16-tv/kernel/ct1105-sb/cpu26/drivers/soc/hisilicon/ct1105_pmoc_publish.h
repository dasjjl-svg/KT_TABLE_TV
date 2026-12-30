/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PMOC_PUBLISH_H
#define CT1105_PMOC_PUBLISH_H
#include "ct1105_pmoc_ddr.h"

/* Independent RAM observer for p18 MOVX writes followed by GEN16.
 * Nothing is put into the reserved PM SRAM. A tag read, a retained
 * table, or identical values from another attempt are not a publish.
 */
struct ct1105_publication {
	unsigned int epoch, bytes, tag, consumed;
	unsigned char image[4 * CT_DDR_WORDS];
	int fault;
};

static inline int ct1105_publish_event(struct ct1105_publication *p, unsigned int epoch,
				       unsigned int offset, unsigned int value)
{
	if (!p)
		return -EINVAL;
	if (p->fault)
		return p->fault;
	if (!epoch || epoch != p->epoch || p->tag || p->consumed)
		p->fault = -ESTALE;
	else if (p->bytes >= sizeof(p->image) || offset != CT_DDR_START + p->bytes ||
		 value > 255)
		p->fault = -EBADMSG;
	else
		p->image[p->bytes++] = (unsigned char)value;
	return p->fault;
}

static inline int ct1105_publish_tag(struct ct1105_publication *p, unsigned int epoch,
				     unsigned int tag)
{
	if (!p)
		return -EINVAL;
	if (p->fault)
		return p->fault;
	if (!epoch || epoch != p->epoch || p->tag || p->consumed)
		p->fault = -ESTALE;
	else if (tag != CT_DDR_TAG || p->bytes != sizeof(p->image))
		p->fault = -EBADMSG;
	else
		p->tag = tag;
	return p->fault;
}

/* Only the simulator supplies events from a recorded, sequential C51
 * stream. Its input must be separate from the consumer's SRAM snapshot.
 */
static inline int ct1105_publish_trace(struct ct1105_publication *p, unsigned int epoch,
				       const unsigned char *trace, unsigned int n)
{
	unsigned int i;
	int ret;

	if (!p || !trace || n > sizeof(p->image))
		return -EINVAL;
	for (i = 0; i < n; ++i) {
		ret = ct1105_publish_event(p, epoch, CT_DDR_START + i, trace[i]);
		if (ret)
			return ret;
	}
	return ct1105_publish_tag(p, epoch, CT_DDR_TAG);
}

static inline int ct1105_publish_check(const struct ct1105_publication *p, unsigned int epoch,
				       const ct1105_pmoc_u32 *table, unsigned int consumed)
{
	unsigned int i;

	if (!p || !table)
		return -EINVAL;
	if (p->fault)
		return p->fault;
	if (!epoch || p->epoch != epoch || p->tag != CT_DDR_TAG ||
	    p->bytes != sizeof(p->image) || p->consumed != consumed)
		return -ESTALE;
	for (i = 0; i < CT_DDR_WORDS; ++i)
		if (ct1105_pmoc_get_le32(p->image + 4 * i) != table[i])
			return -EIO;
	return 0;
}
#endif
