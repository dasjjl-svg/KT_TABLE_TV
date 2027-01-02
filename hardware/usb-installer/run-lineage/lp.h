// SPDX-License-Identifier: MIT
#ifndef CT1105_RUN_LINEAGE_LP_H
#define CT1105_RUN_LINEAGE_LP_H
#include <stdint.h>
#include <string.h>

#include "../digest.h"

/*
 * Reader for the liblp metadata at the start of ct1105/system.img (Android's "dynamic partitions").
 *
 *   4096            geometry, 52 bytes, and a copy at 8192
 *   12288           metadata of slot 0, 1, ..., then the same slots again as a backup
 *   metadata        header (128 or 256 bytes), then the tables: partitions, extents, groups, block devices
 *
 * Only what the release uses is accepted: one block device and extents that lie in it. All numbers are
 * little-endian. Nothing outside head[0..head_bytes) is read, whatever the numbers say.
 */
#define LP_GEOMETRY_AT 4096u
#define LP_GEOMETRY_ROOM 4096u
#define LP_GEOMETRY_BYTES 52u
#define LP_METADATA_LIMIT 65536u	/* the largest metadata slot we accept */
#define LP_SLOT_LIMIT 4u
#define LP_HEAD_BYTES (LP_GEOMETRY_AT + 2 * LP_GEOMETRY_ROOM + 2 * LP_SLOT_LIMIT * LP_METADATA_LIMIT)
#define LP_PARTITIONS 16
#define LP_EXTENTS 64
#define LP_READONLY 1u

struct lp_extent { uint64_t first, sectors; };	/* 512-byte sectors of the image */
struct lp_partition { char name[37]; uint32_t attributes; int first, count; uint64_t sectors; };
struct lp_table {
	uint64_t bytes;				/* of the partition the image belongs to */
	int partitions, extents;
	struct lp_partition partition[LP_PARTITIONS];
	struct lp_extent extent[LP_EXTENTS];
};

static uint32_t lp_u32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint64_t lp_u64(const uint8_t *p) { return lp_u32(p) | (uint64_t)lp_u32(p + 4) << 32; }

/* SHA-256 of a block whose own 32-byte checksum field counts as zeros. skip == size: there is no such field. */
static int lp_sum_ok(const uint8_t *data, uint32_t size, uint32_t skip, const uint8_t want[32])
{
	static const uint8_t zero[32];
	char hex[65], expect[65];
	struct sha c;

	sha_init(&c);
	sha_update(&c, data, skip);
	if (skip < size) {
		sha_update(&c, zero, 32);
		sha_update(&c, data + skip + 32, size - skip - 32);
	}
	sha_final(&c, hex);
	for (int i = 0; i < 32; i++)
		sprintf(expect + 2 * i, "%02x", want[i]);
	return !strcmp(hex, expect);
}

/* A name as the format stores it: 36 bytes, padded with zeros. */
static int lp_name(const uint8_t *p, char out[37])
{
	static const char good[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-.";
	size_t n;

	memcpy(out, p, 36);
	out[36] = 0;
	n = strlen(out);
	for (size_t i = n; i < 36; i++)
		if (out[i])
			return 0;
	return n && strspn(out, good) == n;
}

struct lp_list { const uint8_t *at; uint32_t count, step; };

/* One table descriptor: offset from the end of the header, number of entries, bytes per entry. */
static int lp_list(const uint8_t *desc, const uint8_t *tables, uint32_t tables_bytes, uint32_t entry_bytes,
		   struct lp_list *out)
{
	uint32_t offset = lp_u32(desc);

	out->count = lp_u32(desc + 4);
	out->step = lp_u32(desc + 8);
	out->at = tables + offset;
	return out->step == entry_bytes && offset <= tables_bytes &&
	       (uint64_t)out->count * out->step <= tables_bytes - offset;
}

static const char *lp_tables(const uint8_t *meta, uint32_t room, uint64_t meta_end, struct lp_table *t)
{
	struct lp_list parts, extents, groups, devices;
	uint32_t header, tables_bytes, next = 0;
	const uint8_t *tables;
	uint64_t first;
	char name[37];

	memset(t, 0, sizeof(*t));
	if (lp_u32(meta) != 0x414c5030)
		return "metadata magic";
	if ((meta[4] | meta[5] << 8) != 10 || (meta[6] | meta[7] << 8) > 2)
		return "metadata version";
	header = lp_u32(meta + 8);
	if ((header != 128 && header != 256) || header > room)
		return "metadata header size";
	if (!lp_sum_ok(meta, header, 12, meta + 12))
		return "metadata header checksum";
	tables_bytes = lp_u32(meta + 44);
	if (tables_bytes > room - header)
		return "metadata table size";
	tables = meta + header;
	if (!lp_sum_ok(tables, tables_bytes, tables_bytes, meta + 48))
		return "metadata table checksum";
	if (!lp_list(meta + 80, tables, tables_bytes, 52, &parts) || !lp_list(meta + 92, tables, tables_bytes, 24, &extents) ||
	    !lp_list(meta + 104, tables, tables_bytes, 48, &groups) || !lp_list(meta + 116, tables, tables_bytes, 64, &devices))
		return "metadata table bounds";
	if (devices.count != 1 || !parts.count || parts.count > LP_PARTITIONS || extents.count > LP_EXTENTS)
		return "number of entries";

	/* Block device: u64 first sector, u32 alignment, u32 offset, u64 bytes, name[36], u32 flags. */
	first = lp_u64(devices.at);
	t->bytes = lp_u64(devices.at + 16);
	if (!lp_name(devices.at + 24, name) || !t->bytes || t->bytes % 4096 || t->bytes >> 40 ||
	    first > t->bytes / 512 || first * 512 < meta_end)
		return "block device";

	/* Extent: u64 sectors, u32 type (0 is linear), u64 first sector, u32 block device. */
	t->extents = extents.count;
	for (int i = 0; i < t->extents; i++) {
		const uint8_t *p = extents.at + i * extents.step;
		struct lp_extent *e = &t->extent[i];

		e->sectors = lp_u64(p);
		e->first = lp_u64(p + 12);
		if (lp_u32(p + 8) || lp_u32(p + 20) || !e->sectors || e->first < first || e->first > t->bytes / 512 ||
		    e->sectors > t->bytes / 512 - e->first)
			return "extent bounds";
		for (int k = 0; k < i; k++)
			if (e->first < t->extent[k].first + t->extent[k].sectors && t->extent[k].first < e->first + e->sectors)
				return "overlapping extents";
	}

	/* Partition: name[36], u32 attributes, u32 first extent, u32 extents, u32 group. */
	t->partitions = parts.count;
	for (int i = 0; i < t->partitions; i++) {
		const uint8_t *p = parts.at + i * parts.step;
		struct lp_partition *q = &t->partition[i];
		uint32_t count = lp_u32(p + 44);

		q->attributes = lp_u32(p + 36);
		q->first = next;
		q->count = count;
		if (!lp_name(p, q->name) || lp_u32(p + 48) >= groups.count)
			return "partition entry";
		/* Every extent belongs to one partition, in order. */
		if (count > extents.count - next || (count && lp_u32(p + 40) != next))
			return "partition extents";
		for (uint32_t k = 0; k < count; k++)
			q->sectors += t->extent[next + k].sectors;
		next += count;
		for (int k = 0; k < i; k++)
			if (!strcmp(q->name, t->partition[k].name))
				return "partition name twice";
	}
	return next == extents.count ? NULL : "extent without a partition";
}

/* head: the first LP_HEAD_BYTES of the image (or all of it). Returns NULL, or what is wrong. */
static const char *lp_parse(const uint8_t *head, size_t head_bytes, struct lp_table *t)
{
	const char *why = "geometry";

	for (int copy = 0; copy < 2; copy++) {
		const uint8_t *g = head + LP_GEOMETRY_AT + copy * LP_GEOMETRY_ROOM;
		uint32_t room, slots;
		uint64_t start = LP_GEOMETRY_AT + 2 * LP_GEOMETRY_ROOM, end;

		if (head_bytes < start)
			return "too short";
		if (lp_u32(g) != 0x616c4467 || lp_u32(g + 4) != LP_GEOMETRY_BYTES ||
		    !lp_sum_ok(g, LP_GEOMETRY_BYTES, 8, g + 8))
			continue;
		room = lp_u32(g + 40);
		slots = lp_u32(g + 44);
		if (!room || room % 512 || room > LP_METADATA_LIMIT || !slots || slots > LP_SLOT_LIMIT || lp_u32(g + 48) != 4096)
			return "geometry values";
		end = start + 2ull * room * slots;
		if (head_bytes < end)
			return "too short";
		/* This TV has no second slot: slot 0, then its backup. */
		why = lp_tables(head + start, room, end, t);
		if (why && !lp_tables(head + start + (uint64_t)room * slots, room, end, t))
			why = NULL;
		return why;
	}
	return why;
}

static const struct lp_partition *lp_find(const struct lp_table *t, const char *name)
{
	for (int i = 0; i < t->partitions; i++)
		if (!strcmp(t->partition[i].name, name))
			return &t->partition[i];
	return NULL;
}

#endif
