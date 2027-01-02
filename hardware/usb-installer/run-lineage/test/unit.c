// SPDX-License-Identifier: MIT
/*
 * Tests of lp.h and setup.h on a PC.
 *   unit table IMAGE   prints the logical partitions of a system.img
 *   unit test IMAGE    runs the tests; IMAGE is the release's system.img, or its first 536576 bytes
 */
#include <assert.h>
#include <stdlib.h>

#include "../lp.h"
#include "../setup.h"

static uint8_t good[LP_HEAD_BYTES], *bad;
static size_t good_bytes;
static uint32_t room, slots;
static struct lp_table table;
static int checks;

static void load(const char *path)
{
	FILE *f = fopen(path, "rb");

	assert(f);
	good_bytes = fread(good, 1, sizeof(good), f);
	fclose(f);
	room = lp_u32(good + LP_GEOMETRY_AT + 40);
	slots = lp_u32(good + LP_GEOMETRY_AT + 44);
}

static void p32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = v >> 8 * i; }
static void p64(uint8_t *p, uint64_t v) { p32(p, v); p32(p + 4, v >> 32); }

static void sum(const uint8_t *data, size_t size, uint8_t out[32])
{
	char hex[65];

	sha256_hex(data, size, hex);
	for (int i = 0; i < 32; i++) {
		unsigned v;

		sscanf(hex + 2 * i, "%2x", &v);
		out[i] = v;
	}
}

/* Copies of both the geometry and the metadata, so that an edit can not be repaired from the other one. */
static void geometry_seal(void)
{
	uint8_t *g = bad + LP_GEOMETRY_AT;

	memset(g + 8, 0, 32);
	sum(g, LP_GEOMETRY_BYTES, g + 8);
	memcpy(g + LP_GEOMETRY_ROOM, g, LP_GEOMETRY_BYTES);
}

static uint8_t *meta(void) { return bad + LP_GEOMETRY_AT + 2 * LP_GEOMETRY_ROOM; }
static uint8_t *entry(int list, int i) { return meta() + 128 + lp_u32(meta() + 80 + 12 * list) + i * lp_u32(meta() + 88 + 12 * list); }

static void meta_copy(void) { memcpy(meta() + (size_t)room * slots, meta(), room); }

static void meta_seal(void)
{
	uint8_t *m = meta();
	uint32_t tables = lp_u32(m + 44);

	if (tables <= room - 128)
		sum(m + 128, tables, m + 48);
	memset(m + 12, 0, 32);
	sum(m, 128, m + 12);
	meta_copy();
}

/* The parser gets a block of exactly this size, so that the address sanitizer sees a read behind it. */
static const char *parse(size_t size)
{
	uint8_t *exact = malloc(size);
	const char *why;

	memcpy(exact, bad, size);
	why = lp_parse(exact, size, &table);
	free(exact);
	checks++;
	return why;
}

static void fresh(void) { memcpy(bad, good, good_bytes); }

static void expect(const char *want)
{
	const char *why = parse(good_bytes);

	if (!why != !want || (want && strcmp(why, want))) {
		fprintf(stderr, "check %d: got \"%s\", not \"%s\"\n", checks, why ? why : "fine", want ? want : "fine");
		exit(1);
	}
	fresh();
}

static void lp_tests(void)
{
	bad = malloc(good_bytes);
	fresh();
	expect(NULL);

	/* Checksums: every byte of the geometry and of the metadata in use counts. */
	for (unsigned i = 0; i < LP_GEOMETRY_BYTES; i++) {
		bad[LP_GEOMETRY_AT + i] ^= 1;
		expect(NULL);			/* the copy */
		bad[LP_GEOMETRY_AT + i] ^= 1;
		bad[LP_GEOMETRY_AT + LP_GEOMETRY_ROOM + i] ^= 0x80;
		expect("geometry");
	}
	for (unsigned i = 0; i < 128 + lp_u32(good + LP_GEOMETRY_AT + 2 * LP_GEOMETRY_ROOM + 44); i++) {
		meta()[i] ^= 4;
		expect(NULL);
		meta()[i] ^= 4;
		meta_copy();
		assert(parse(good_bytes));
		fresh();
	}

	/* Values that lie, with checksums that fit. */
	p32(bad + LP_GEOMETRY_AT + 4, 4096), geometry_seal(), expect("geometry");
	p32(bad + LP_GEOMETRY_AT + 40, 0), geometry_seal(), expect("geometry values");
	p32(bad + LP_GEOMETRY_AT + 40, 0xfffffe00), geometry_seal(), expect("geometry values");
	p32(bad + LP_GEOMETRY_AT + 44, 0), geometry_seal(), expect("geometry values");
	p32(bad + LP_GEOMETRY_AT + 44, 0x80000001), geometry_seal(), expect("geometry values");
	p32(bad + LP_GEOMETRY_AT + 48, 512), geometry_seal(), expect("geometry values");
	p32(meta(), 0), meta_seal(), expect("metadata magic");
	meta()[4] = 11, meta_seal(), expect("metadata version");
	p32(meta() + 8, 0xffffffff), meta_seal(), expect("metadata header size");
	p32(meta() + 44, 0xffffffff), meta_seal(), expect("metadata table size");
	for (int list = 0; list < 4; list++) {
		p32(meta() + 80 + 12 * list, 0xffffff00), meta_seal(), expect("metadata table bounds");
		p32(meta() + 84 + 12 * list, 0xffffffff), meta_seal(), expect("metadata table bounds");
		p32(meta() + 88 + 12 * list, 0), meta_seal(), expect("metadata table bounds");
	}
	p64(entry(3, 0), 0), meta_seal(), expect("block device");
	p64(entry(3, 0) + 16, 0), meta_seal(), expect("block device");
	p64(entry(3, 0) + 16, 0xfffffffffffff000), meta_seal(), expect("block device");
	p64(entry(1, 0), 0), meta_seal(), expect("extent bounds");
	p64(entry(1, 0), 0xffffffffffffffff), meta_seal(), expect("extent bounds");
	p64(entry(1, 0) + 12, 0), meta_seal(), expect("extent bounds");
	p64(entry(1, 0) + 12, 0xffffffffffffffff), meta_seal(), expect("extent bounds");
	p32(entry(1, 0) + 8, 1), meta_seal(), expect("extent bounds");		/* a zero extent */
	p32(entry(1, 0) + 20, 1), meta_seal(), expect("extent bounds");	/* on another disk */
	memcpy(entry(1, 1) + 12, entry(1, 0) + 12, 8), meta_seal(), expect("overlapping extents");
	p32(entry(0, 0) + 40, 1), meta_seal(), expect("partition extents");
	p32(entry(0, 0) + 44, 0xffffffff), meta_seal(), expect("partition extents");
	p32(entry(0, 0) + 48, 99), meta_seal(), expect("partition entry");
	entry(0, 0)[0] = '/', meta_seal(), expect("partition entry");
	entry(0, 0)[0] = 0, meta_seal(), expect("partition entry");
	entry(0, 0)[35] = 'x', meta_seal(), expect("partition entry");
	memset(entry(0, 0), 'x', 36), meta_seal(), expect(NULL);		/* 36 letters and no end */
	memcpy(entry(0, 1), entry(0, 0), 36), meta_seal(), expect("partition name twice");

	/* Cut off anywhere, and random bytes with and without checksums that fit. */
	for (size_t size = 0; size < good_bytes; size += size < 20000 ? 97 : 4099)
		if (size < LP_GEOMETRY_AT + 2 * LP_GEOMETRY_ROOM + 2ull * room * slots)
			assert(parse(size));
	srandom(1105);
	for (int i = 0; i < 20000; i++) {
		uint32_t used = 128 + lp_u32(meta() + 44);

		for (int n = 1 + random() % 4; n; n--)
			meta()[random() % used] = random();
		if (i % 4)
			meta_seal();
		if (!parse(good_bytes))
			for (int k = 0; k < table.extents; k++)
				assert(table.extent[k].first + table.extent[k].sectors <= table.bytes / 512);
		fresh();
	}
	free(bad);
}

static void set_tests(void)
{
	static const struct { const char *text; int ok; } tests[] = {
		{ "ct1105-usb 1\nuserdata.000 4290772992\nuserdata.001 1727004672\nmetadata.000 83886080\ncache.000 268435456\n", 1 },
		{ "ct1105-usb 1\r\nuserdata.000 4096\r\nmetadata.000 4096\r\ncache.000 4096\r\n", 1 },
		{ "ct1105-usb 1\nuserdata.000 4096\nmetadata.000 4096\ncache.000 4096", 1 },
		{ "", 0 },
		{ "ct1105-usb 2\nuserdata.000 4096\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4096\nmetadata.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.001 4096\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4096\nuserdata.002 4096\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4096\nuserdata.000 4096\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4096\nmetadata.000 4096\nmetadata.001 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4097\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 0\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4294967296\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 99999999999999999999\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 -4096\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4096 x\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\n../ct1105/x 4096\nuserdata.000 4096\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4096\n\nmetadata.000 4096\ncache.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000 4096\nmetadata.000 4096\ncache.000 4096\nmmcblk0.000 4096\n", 0 },
		{ "ct1105-usb 1\nuserdata.000000000000000000000000000000000000000000000000000000000000000000000000000000000000 1\n", 0 },
	};
	struct set s;

	for (unsigned i = 0; i < sizeof(tests) / sizeof(*tests); i++, checks++)
		if ((set_parse(tests[i].text, &s) == NULL) != tests[i].ok) {
			fprintf(stderr, "usb.txt test %u\n", i);
			exit(1);
		}
	assert(!set_parse(tests[0].text, &s) && s.count == 4 && s.file[0].bytes == 4290772992 && !strcmp(s.file[3].name, "cache.000"));
}

#define SYSTEM "system /system f2fs ro wait,logical,first_stage_mount\n"
#define DATA "/dev/block/by-name/userdata /data ext4 noatime,errors=panic wait,check,formattable\n"

static void fstab_tests(void)
{
	static const char *const bad_tabs[] = {
		"", SYSTEM, DATA,
		SYSTEM DATA "/dev/block/mmcblk0p3 /x ext4 ro wait\n",
		SYSTEM DATA "/dev/block/by-name/misc /misc emmc defaults defaults\n",
		SYSTEM DATA "/devices/platform/*.usb auto vfat defaults voldmanaged=usb:auto\n",
		SYSTEM DATA "overlay /x overlay ro\n",
		SYSTEM DATA "overlay /x overlay ro wait more\n",
		SYSTEM DATA "vendor /vendor ext4 ro wait,logical\n",
		SYSTEM DATA "/dev/block/by-name/system /vendor ext4 ro wait,logical,first_stage_mount\n",
	};
	static const struct { const char *list, *word, *left; } drops[] = {
		{ "wait,logical,first", "logical", "wait,first" }, { "logical", "logical", "" }, { "logical,a", "logical", "a" },
		{ "a,logical", "logical", "a" }, { "a,logicals,xlogical", "logical", NULL }, { "", "logical", NULL },
	};
	struct fstab f;

	assert(!fstab_parse("# text\n\n  \t\n" SYSTEM DATA, &f) && f.count == 2);
	assert(f.entry[0].logical && !strcmp(f.entry[0].device, "system") && !strcmp(f.entry[0].flags, "wait,first_stage_mount"));
	assert(!f.entry[1].logical && !strcmp(f.entry[1].device, "userdata") && !strcmp(f.entry[1].flags, "wait,check,formattable"));
	for (unsigned i = 0; i < sizeof(bad_tabs) / sizeof(*bad_tabs); i++, checks++)
		if (!fstab_parse(bad_tabs[i], &f)) {
			fprintf(stderr, "fstab test %u\n", i);
			exit(1);
		}
	for (unsigned i = 0; i < sizeof(drops) / sizeof(*drops); i++, checks++) {
		char list[40];

		strcpy(list, drops[i].list);
		assert(list_drop(list, drops[i].word) == !!drops[i].left);
		assert(!strcmp(list, drops[i].left ? drops[i].left : drops[i].list));
	}
}

int main(int argc, char **argv)
{
	const char *why;

	if (argc != 3)
		return 2;
	load(argv[2]);
	why = lp_parse(good, good_bytes, &table);
	if (why) {
		fprintf(stderr, "%s: %s\n", argv[2], why);
		return 1;
	}
	if (!strcmp(argv[1], "table")) {
		for (int i = 0; i < table.partitions; i++) {
			const struct lp_partition *p = &table.partition[i];

			printf("%s %u", p->name, p->attributes);
			for (int k = p->first; k < p->first + p->count; k++)
				printf(" %llu+%llu", (unsigned long long)table.extent[k].first, (unsigned long long)table.extent[k].sectors);
			putchar('\n');
		}
		return 0;
	}
	lp_tests();
	set_tests();
	fstab_tests();
	printf("%d checks\n", checks);
	return 0;
}
