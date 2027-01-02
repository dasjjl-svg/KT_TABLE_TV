/* SPDX-License-Identifier: MIT */
#ifndef CT1105_FAT_MARK_H
#define CT1105_FAT_MARK_H

/*
 * The kernel marks a mounted FAT as "in use" and takes the mark away when it is unmounted. This one stays mounted
 * until the power goes, so Windows would want to repair the stick after every use. The mark is not needed here: all
 * files have their final size, and nothing allocates or frees a cluster while the system runs. An older mark, from a
 * stick that was pulled out while a PC wrote to it, stays.
 */
static int fat_mark(const char *device, int clear)
{
	uint8_t sector[512];
	int fd = open(device, (clear ? O_RDWR : O_RDONLY) | O_CLOEXEC), mark = -1;

	if (fd < 0)
		return -1;
	if (pread(fd, sector, sizeof(sector), 0) == sizeof(sector) && sector[510] == 0x55 && sector[511] == 0xaa &&
	    !sector[22] && !sector[23]) {		/* FAT32: no 16-bit FAT size */
		mark = sector[65] & 1;
		if (mark && clear) {
			sector[65] &= ~1;
			mark = pwrite(fd, sector, sizeof(sector), 0) != sizeof(sector) || fsync(fd);
		}
	}
	close(fd);
	return mark;
}
#endif
