// SPDX-License-Identifier: MIT
#ifndef CT1105_RUN_LINEAGE_SETUP_H
#define CT1105_RUN_LINEAGE_SETUP_H
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* The two text files: usb.txt of the stick, and the fstab of the ramdisk. No system calls, so that a PC can test it. */

/* ---- ct1105-usb/usb.txt: "ct1105-usb 1", then "<name> <bytes>" per file ---- */
#define SET_FILES 8
struct set_file { char name[16]; uint64_t bytes; };
struct set { struct set_file file[SET_FILES]; int count; };

static const char *const set_images[] = { "userdata", "metadata", "cache" };

/* Cuts one line off *text, without its end. */
static int line_next(const char **text, char *line, size_t size)
{
	size_t n = strcspn(*text, "\n"), keep = n;

	if (!**text)
		return 0;
	if (keep && (*text)[keep - 1] == '\r')
		keep--;
	if (keep >= size)
		keep = size - 1;	/* a line this long matches nothing we know */
	memcpy(line, *text, keep);
	line[keep] = 0;
	*text += n + ((*text)[n] == '\n');
	return 1;
}

/* Number of the part when name is "<image>.NNN", or -1. */
static int set_part(const char *name, const char *image)
{
	size_t n = strlen(image);

	if (strncmp(name, image, n) || name[n] != '.' || strlen(name + n + 1) != 3 || strspn(name + n + 1, "0123456789") != 3)
		return -1;
	return (name[n + 1] - '0') * 100 + (name[n + 2] - '0') * 10 + name[n + 3] - '0';
}

static const char *set_parse(const char *text, struct set *s)
{
	char line[80];
	int parts[3] = { 0 };

	memset(s, 0, sizeof(*s));
	if (!line_next(&text, line, sizeof(line)) || strcmp(line, "ct1105-usb 1"))
		return "first line";
	while (line_next(&text, line, sizeof(line))) {
		char *space = strchr(line, ' ');
		struct set_file *f = &s->file[s->count];
		int image;

		if (!space || s->count == SET_FILES || space - line >= (int)sizeof(f->name))
			return "line";
		*space++ = 0;
		strcpy(f->name, line);
		for (image = 0; image < 3 && set_part(line, set_images[image]) < 0; image++)
			;
		/* Only userdata is larger than one FAT32 file. Parts are in order and without a gap. */
		if (image == 3 || set_part(line, set_images[image]) != parts[image] || (image && parts[image]))
			return "file name";
		parts[image]++;
		if (!*space || strlen(space) > 10 || strspn(space, "0123456789") != strlen(space))
			return "size";
		for (; *space; space++)
			f->bytes = f->bytes * 10 + (*space - '0');
		if (!f->bytes || f->bytes % 4096 || f->bytes >> 32)
			return "size";
		s->count++;
	}
	return parts[0] && parts[1] && parts[2] ? NULL : "missing file";
}

/* ---- fstab ---- */
#define FSTAB_ENTRIES 16
struct fstab_entry { char device[40], where[40], type[12], options[96], flags[96]; int logical; };
struct fstab { struct fstab_entry entry[FSTAB_ENTRIES]; int count; };

/* Takes word out of a comma-separated list. */
static int list_drop(char *list, const char *word)
{
	size_t n = strlen(word);

	for (char *p = list; p; p = strchr(p, ','), p = p ? p + 1 : p) {
		if (strncmp(p, word, n) || (p[n] && p[n] != ','))
			continue;
		if (p[n])
			memmove(p, p + n + 1, strlen(p + n + 1) + 1);
		else if (p > list)
			p[-1] = 0;
		else
			*p = 0;
		return 1;
	}
	return 0;
}

/*
 * Reads the fstab of the shipped ramdisk. device becomes the name of the device-mapper device to use: the logical
 * partition itself, or the image on the stick in place of an eMMC partition. Anything else in the file is refused,
 * so that no line can lead to another disk.
 */
static const char *fstab_parse(const char *text, struct fstab *f)
{
	static const struct { const char *partition, *image; } map[] = {
		{ "/dev/block/by-name/tmpdata", "metadata" },
		{ "/dev/block/by-name/userdata", "userdata" },
		{ "/dev/block/by-name/cache", "cache" },
	};
	int system = 0, data = 0;
	char line[400], more[2];

	memset(f, 0, sizeof(*f));
	while (line_next(&text, line, sizeof(line))) {
		struct fstab_entry *e = &f->entry[f->count];
		const char *start = line + strspn(line, " \t");
		char device[40];

		if (!*start || *start == '#')
			continue;
		if (f->count == FSTAB_ENTRIES ||
		    sscanf(start, "%39s %39s %11s %95s %95s %1s", device, e->where, e->type, e->options, e->flags, more) != 5)
			return "line";
		if (strstr(e->flags, "voldmanaged"))
			return "removable disk";
		e->logical = list_drop(e->flags, "logical");
		if (e->logical) {
			if (strchr(device, '/') || !strstr(e->flags, "first_stage_mount"))
				return "logical partition";
			strcpy(e->device, device);
		}
		for (unsigned i = 0; i < sizeof(map) / sizeof(*map) && !e->logical; i++)
			if (!strcmp(device, map[i].partition))
				strcpy(e->device, map[i].image);
		if (!e->device[0])
			return "device";
		system |= e->logical && !strcmp(e->where, "/system");
		data |= !strcmp(e->device, "userdata") && !strcmp(e->where, "/data");
		f->count++;
	}
	return system && data ? NULL : "/system or /data is missing";
}

#endif
