// SPDX-License-Identifier: MIT
#ifndef CT1105_USB_LAYOUT_H
#define CT1105_USB_LAYOUT_H
#include <stdint.h>
#include <string.h>

/* The USB kernel and the installed kernel both use this blkdevparts layout.
 * These are NOT the stock Android partition numbers. */
static inline int ct1105_target_ok(const char *name, int number, uint64_t start,
				   uint64_t size, uint64_t need)
{
	static const struct { const char *name; int number; unsigned start, size; } map[] = {
		{ "bootargs2", 2, 1, 1 }, { "fastplay", 8, 60, 40 },
		{ "fastplaybak", 9, 100, 40 }, { "misc", 10, 140, 20 },
		{ "tmpdata", 14, 501, 80 }, { "system", 15, 581, 800 },
		{ "cache", 18, 1461, 256 }, { "userdata", 19, 1717, 0 }
	};
	if (!name || !need || size < need)
		return 0;
	for (unsigned i = 0; i < sizeof(map) / sizeof(map[0]); ++i)
		if (!strcmp(name, map[i].name))
			return number == map[i].number && start == (uint64_t)map[i].start << 20 &&
			       (!map[i].size || size == (uint64_t)map[i].size << 20);
	return 0;
}

#endif
