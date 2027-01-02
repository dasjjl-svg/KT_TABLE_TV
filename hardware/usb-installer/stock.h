// SPDX-License-Identifier: MIT
/*
 * Stock backup and restore of one TV: the whole internal storage, kept on the stick in
 * ct1105-stock-<id>/, where <id> comes from the TV's own MAC address.
 *
 * The helper app (button 3) writes stock-boot.txt, bootargs2.bin, misc.bin and spi-nor.bin there before
 * it changes the TV. This file adds emmc.NNN and, when all of them were read back, stock.txt. A backup
 * without stock.txt is unfinished and is never restored from. A finished one is never written again.
 *
 * The code works on an open descriptor of the whole storage and on a directory, so the tests run it on
 * ordinary files. The file that includes it provides MIB, fail(), say(), job_start(), job_add(),
 * job_detail(), full_read(), full_write() and the text of the last failure, problem[].
 */
#ifndef CT1105_USB_STOCK_H
#define CT1105_USB_STOCK_H
#include "digest.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>
#ifdef __linux__
#include <linux/fs.h>
#endif

#define STOCK_CHUNK (16 * MIB)		/* one emmc.NNN file; chunks that are all zero have no file */
#define STOCK_CHUNKS 1000
#define STOCK_HEAD 0x20000		/* what the bootloader copies from bootargs1 or bootargs2 to SPI */
#define STOCK_ENV 0x10000		/* the boot environment in it; the rest is its signature and padding */
#define STOCK_BCB 64
#define STOCK_ADVCA "Hisilicon_ADVCA_ImgHead_MagicNum"

/* Where things are on the storage, in MiB. The first 501 MiB are the same in every layout. */
enum { AT_BOOTARGS1 = 0, AT_BOOTARGS2 = 1, AT_DEVICEINFO = 2, AT_FASTPLAY = 60, AT_FASTPLAY_END = 100, AT_MISC = 140,
       AT_TRUSTED = 461, AT_TRUSTED_END = 501, AT_KERNEL1 = 541, AT_SYSTEM1 = 581, AT_KERNEL2 = 1421, AT_KERNEL2_END = 1461 };

struct stock_boot {
	char id[13], profile[8], model[32], firmware[64];
	int slot;
	uint8_t head[STOCK_HEAD], bcb[STOCK_BCB];	/* bootargs2 and misc as they were before button 3 */
	char sha[4][65];				/* of the four files, in stock_files order */
};
static const char *const stock_files[4] = { "stock-boot.txt", "bootargs2.bin", "misc.bin", "spi-nor.bin" };

/* sha[n] is empty for a chunk that is all zero. */
struct stock_list { uint64_t bytes; int count; char (*sha)[65]; };

static uint8_t *stock_want, *stock_have;
static int stock_touched;			/* set once the restore, this one or one cut short, has written to the TV */

static int stock_memory(void)
{
	if ((!stock_want && posix_memalign((void **)&stock_want, 4096, STOCK_CHUNK)) ||
	    (!stock_have && posix_memalign((void **)&stock_have, 4096, STOCK_CHUNK)))
		return fail("메모리가 부족합니다");
	return 0;
}

static int stock_zero(const uint8_t *p, size_t len)
{
	return !len || (!p[0] && !memcmp(p, p + 1, len - 1));
}

/* Writes are on the medium, and the next read comes from it. */
static int stock_flush(int fd)
{
	if (fsync(fd))
		return -1;
#ifdef BLKFLSBUF
	if (ioctl(fd, BLKFLSBUF, 0) && errno != ENOTTY)
		return -1;
#endif
	return 0;
}

static size_t stock_chunk_len(uint64_t bytes, int n)
{
	uint64_t left = bytes - (uint64_t)n * STOCK_CHUNK;

	return left < STOCK_CHUNK ? left : STOCK_CHUNK;
}

/* First 12 hex digits of SHA-256 over the lower-case MAC text at the start of deviceinfo. */
static int stock_id(int emmc, char id[13])
{
	uint8_t mac[18];
	char hex[65];

	if (full_read(emmc, mac, 17, (uint64_t)AT_DEVICEINFO * MIB))
		return fail("내장 저장소를 읽지 못했습니다: %s", strerror(errno));
	for (int i = 0; i < 17; i++) {
		if (mac[i] >= 'A' && mac[i] <= 'F')
			mac[i] += 'a' - 'A';
		if (i % 3 == 2 ? mac[i] != ':' : !((mac[i] >= '0' && mac[i] <= '9') || (mac[i] >= 'a' && mac[i] <= 'f')))
			return fail("이 TV의 기기 정보를 읽을 수 없습니다");
	}
	sha256_hex(mac, 17, hex);
	memcpy(id, hex, 12);
	id[12] = 0;
	return 0;
}

static void stock_path(char *out, size_t size, const char *root, const char *id, const char *file)
{
	snprintf(out, size, "%s/ct1105-stock-%s%s%s", root, id, file ? "/" : "", file ? file : "");
}

/* Reads a file that must have exactly this size. */
static int stock_slurp(const char *path, uint8_t *buf, size_t len)
{
	struct stat st;
	int fd = open(path, O_RDONLY | O_CLOEXEC), bad;

	if (fd < 0)
		return -1;
	bad = fstat(fd, &st) || !S_ISREG(st.st_mode) || (uint64_t)st.st_size != len || full_read(fd, buf, len, 0);
	close(fd);
	return bad ? -1 : 0;
}

/* Reads a text file into a zero-terminated buffer; returns its length or -1. */
static int stock_text(const char *path, char *buf, size_t size)
{
	struct stat st;

	if (stat(path, &st) || st.st_size <= 0 || (uint64_t)st.st_size >= size || stock_slurp(path, (uint8_t *)buf, st.st_size))
		return -1;
	buf[st.st_size] = 0;
	return strlen(buf) == (size_t)st.st_size ? (int)st.st_size : -1;
}

/* A stock boot environment: intact, signed block in place, of this slot, and not one of our USB-first ones. */
static int stock_env_ok(const uint8_t *head, int slot)
{
	uint32_t stored = head[0] | head[1] << 8 | head[2] << 16 | (uint32_t)head[3] << 24;
	char hex[65], want[65];
	int id = 0, other = 0, boot = 0;

	if (stored != crc32_of(head + 4, 0x10000 - 4) || head[0xffff] ||
	    memcmp(head + 0x10000, STOCK_ADVCA, sizeof(STOCK_ADVCA) - 1))
		return 0;
	sha256_hex(head, 0x10000, hex);
	for (int i = 0; i < 32; i++)
		sprintf(want + 2 * i, "%02x", head[0x10050 + i]);
	for (const char *p = (const char *)head + 4; *p; p += strlen(p) + 1) {
		/* A variable of its own, or a word of the kernel command line. */
		for (const char *q = p; (q = strstr(q, "bootid=")); q += 7) {
			if (q != p && q[-1] != ' ')
				continue;
			if (q[7] == '0' + slot && (!q[8] || q[8] == ' '))
				id = 1;
			else
				other = 1;
		}
		if (!strncmp(p, "bootcmd=", 8))
			boot = strstr(p, "bootm") && !strstr(p, "usb");
	}
	return !strcmp(hex, want) && id && !other && boot;
}

/* An intact boot environment that starts from a stick first. */
static int stock_env_usb(const uint8_t *head)
{
	uint32_t stored = head[0] | head[1] << 8 | head[2] << 16 | (uint32_t)head[3] << 24;

	if (stored != crc32_of(head + 4, 0x10000 - 4) || head[0xffff])
		return 0;
	for (const char *p = (const char *)head + 4; *p; p += strlen(p) + 1)
		if (!strncmp(p, "bootcmd=", 8))
			return strstr(p, "fatload usb") != NULL;
	return 0;
}

/*
 * What the helper saved before it changed this TV. The boot environment that the TV was running
 * from (SPI 0x100000) has to be the one the bootloader will copy back. The exception is a TV
 * that had been through button 3 before: that copy is then the one for the stick.
 */
static int stock_boot_load(int emmc, const char *root, const char *id, struct stock_boot *b)
{
	static uint8_t spi[4 * MIB], p1[STOCK_HEAD];
	char path[256], text[1024], again[1024], sha[2][65], hex[65];
	int len;

	memset(b, 0, sizeof(*b));
	stock_path(path, sizeof(path), root, id, stock_files[0]);
	len = stock_text(path, text, sizeof(text));
	if (len < 0)
		return fail("순정 앱의 ③ 단계에서 저장한 기록이 이 USB에 없습니다");
	if (sscanf(text, "ct1105-stock-boot 1\nprofile %7[a-z]\nid %12[0-9a-f]\nslot %d\nmodel %31[A-Za-z0-9_-]\n"
			 "firmware %63[A-Za-z0-9._-]\nbootargs2 %64[0-9a-f]\nmisc %64[0-9a-f]\n",
		   b->profile, b->id, &b->slot, b->model, b->firmware, sha[0], sha[1]) != 7)
		return fail("순정 부팅 기록이 손상됐습니다 (%s)", stock_files[0]);
	snprintf(again, sizeof(again), "ct1105-stock-boot 1\nprofile %s\nid %s\nslot %d\nmodel %s\nfirmware %s\nbootargs2 %s\nmisc %s\n",
		 b->profile, b->id, b->slot, b->model, b->firmware, sha[0], sha[1]);
	if (strcmp(text, again) || strcmp(b->id, id) || (b->slot != 1 && b->slot != 2) ||
	    (strcmp(b->profile, "sb") && strcmp(b->profile, "bw")))
		return fail("순정 부팅 기록이 손상됐습니다 (%s)", stock_files[0]);
	sha256_hex((uint8_t *)text, len, b->sha[0]);

	stock_path(path, sizeof(path), root, id, stock_files[1]);
	if (stock_slurp(path, b->head, sizeof(b->head)))
		return fail("순정 부팅 기록이 손상됐습니다 (%s)", stock_files[1]);
	sha256_hex(b->head, sizeof(b->head), b->sha[1]);
	stock_path(path, sizeof(path), root, id, stock_files[2]);
	if (stock_slurp(path, b->bcb, sizeof(b->bcb)))
		return fail("순정 부팅 기록이 손상됐습니다 (%s)", stock_files[2]);
	sha256_hex(b->bcb, sizeof(b->bcb), b->sha[2]);
	if (strcmp(b->sha[1], sha[0]) || strcmp(b->sha[2], sha[1]))
		return fail("순정 부팅 기록이 손상됐습니다 (해시가 다름)");
	stock_path(path, sizeof(path), root, id, stock_files[3]);
	if (stock_slurp(path, spi, sizeof(spi)))
		return fail("순정 부팅 기록이 손상됐습니다 (%s)", stock_files[3]);
	sha256_hex(spi, sizeof(spi), b->sha[3]);

	if (full_read(emmc, p1, sizeof(p1), AT_BOOTARGS1))
		return fail("내장 저장소를 읽지 못했습니다: %s", strerror(errno));
	sha256_hex(b->slot == 1 ? p1 : b->head, STOCK_HEAD, hex);
	if (!stock_env_ok(b->slot == 1 ? p1 : b->head, b->slot) ||
	    (memcmp(spi + MIB, b->slot == 1 ? p1 : b->head, STOCK_ENV) && !stock_env_usb(spi + MIB)))
		return fail("순정으로 켤 부팅 설정을 확인할 수 없습니다 (슬롯 %d, %.16s)", b->slot, hex);
	return 0;
}

/*
 * At the start of the boot image area, which is empty on a stock TV, from the first write of a restore until
 * everything was read back. A restore that was cut short so never passes for a TV that only went through
 * button 3, whatever stick or copy of the folder comes next.
 */
static const char stock_note[] = "CT1105 stock restore not finished";

static void stock_note_block(uint8_t block[4096])
{
	memset(block, 0, 4096);
	memcpy(block, stock_note, sizeof(stock_note));
}

static int stock_noted(int emmc)
{
	uint8_t want[4096], have[4096];

	stock_note_block(want);
	return !full_read(emmc, have, sizeof(have), (uint64_t)AT_FASTPLAY * MIB) && !memcmp(have, want, sizeof(have));
}

/* NULL when the storage still holds what the stock TV had, otherwise what was found instead. */
static const char *stock_changed(int emmc, int slot)
{
	static const int ours[] = { 501, 1461, 1717 };
	static uint8_t head[8192];

	if (full_read(emmc, head, sizeof(head), (uint64_t)AT_FASTPLAY * MIB))
		return "읽기 오류";
	if (!memcmp(head, stock_note, sizeof(stock_note)))
		return "끝나지 않은 순정 복원이 있습니다";
	if (!stock_zero(head, sizeof(head)))
		return "부팅 영역에 다른 시스템이 있습니다";
	if (full_read(emmc, head, sizeof(head), (uint64_t)AT_SYSTEM1 * MIB))
		return "읽기 오류";
	if (!memcmp(head + 4096, "gDla", 4) || !memcmp(head + 1024, "\xe2\xe1\xf5\xe0", 4))	/* super or EROFS */
		return "시스템 영역에 LineageOS가 있습니다";
	for (int i = 0; i < 3; i++) {
		if (full_read(emmc, head, sizeof(head), (uint64_t)ours[i] * MIB))
			return "읽기 오류";
		if (head[1080] == 0x53 && head[1081] == 0xef && !memcmp(head + 1144, "CT1105_", 7))
			return "LineageOS 사용자 영역이 있습니다";
	}
	if (full_read(emmc, head, sizeof(head), (uint64_t)(slot == 1 ? AT_KERNEL1 : AT_KERNEL2) * MIB))
		return "읽기 오류";
	if (memcmp(head, STOCK_ADVCA, sizeof(STOCK_ADVCA) - 1))
		return "순정 커널을 찾지 못했습니다";
	return NULL;
}

/* ---- stock.txt ---- */
static void stock_list_free(struct stock_list *l)
{
	free(l->sha);
	memset(l, 0, sizeof(*l));
}

static int stock_list_new(struct stock_list *l, uint64_t bytes)
{
	memset(l, 0, sizeof(*l));
	if (bytes < 2048ull * MIB || bytes > (uint64_t)STOCK_CHUNKS * STOCK_CHUNK || bytes % 512)
		return fail("내장 저장소 크기가 예상과 다릅니다");
	l->bytes = bytes;
	l->count = (bytes + STOCK_CHUNK - 1) / STOCK_CHUNK;
	l->sha = calloc(l->count, sizeof(*l->sha));
	return l->sha ? 0 : fail("메모리가 부족합니다");
}

/* The text of stock.txt for this backup; the last line seals the lines above it. */
static char *stock_list_text(const struct stock_boot *b, const struct stock_list *l)
{
	size_t size = 1024 + (size_t)l->count * 72, n;
	char *out = malloc(size), hex[65];

	if (!out)
		return NULL;
	n = snprintf(out, size, "ct1105-stock 1\nid %s\nprofile %s\nslot %d\nbytes %llu\nchunk %u\n", b->id, b->profile, b->slot,
		     (unsigned long long)l->bytes, STOCK_CHUNK);
	for (int i = 0; i < 4; i++)
		n += snprintf(out + n, size - n, "file %s %s\n", b->sha[i], stock_files[i]);
	for (int i = 0; i < l->count; i++)
		n += snprintf(out + n, size - n, "%03d %s\n", i, l->sha[i][0] ? l->sha[i] : "zero");
	sha256_hex((uint8_t *)out, n, hex);
	snprintf(out + n, size - n, "end %s\n", hex);
	return out;
}

static int stock_finished(const char *root, const char *id)
{
	char path[256];

	stock_path(path, sizeof(path), root, id, "stock.txt");
	return !access(path, F_OK);
}

static int stock_list_load(const char *root, const struct stock_boot *b, uint64_t bytes, struct stock_list *l)
{
	size_t size = 1024 + STOCK_CHUNKS * 72;
	char path[256], *text = malloc(size), *again = NULL, *p;
	int bad = -1;

	memset(l, 0, sizeof(*l));
	stock_path(path, sizeof(path), root, b->id, "stock.txt");
	if (!text || stock_text(path, text, size) < 0 || stock_list_new(l, bytes))
		goto out;
	/* Fill in the chunk hashes, then the whole text has to come out the same. */
	p = strstr(text, "\n000 ");
	for (int i = 0; p && i < l->count; i++) {
		int n;

		if (sscanf(p, "\n%d %64[0-9a-z]", &n, l->sha[i]) != 2 || n != i)
			goto out;
		if (!strcmp(l->sha[i], "zero"))
			l->sha[i][0] = 0;
		p = strchr(p + 1, '\n');
	}
	again = stock_list_text(b, l);
	bad = again && !strcmp(text, again) ? 0 : -1;
out:
	free(text);
	free(again);
	if (bad) {
		stock_list_free(l);
		return fail("순정 백업의 목록(stock.txt)이 손상됐거나 이 TV와 맞지 않습니다");
	}
	return 0;
}

/* ---- chunks ---- */
static void stock_chunk_path(char *out, size_t size, const char *root, const char *id, int n)
{
	char name[16];

	snprintf(name, sizeof(name), "emmc.%03d", n);
	stock_path(out, size, root, id, name);
}

/* One chunk of the backup into stock_want, checked against its hash. */
static int stock_chunk_load(const char *root, const char *id, const struct stock_list *l, int n)
{
	size_t len = stock_chunk_len(l->bytes, n);
	char path[256], hex[65];

	if (!l->sha[n][0]) {
		memset(stock_want, 0, len);
		return 0;
	}
	stock_chunk_path(path, sizeof(path), root, id, n);
	if (stock_slurp(path, stock_want, len))
		return fail("백업 파일 emmc.%03d을 읽지 못했습니다", n);
	sha256_hex(stock_want, len, hex);
	return strcmp(hex, l->sha[n]) ? fail("백업 파일 emmc.%03d이 손상됐습니다", n) : 0;
}

/* One chunk of the storage into stock_have. */
static int stock_chunk_read(int emmc, uint64_t bytes, int n)
{
	if (full_read(emmc, stock_have, stock_chunk_len(bytes, n), (uint64_t)n * STOCK_CHUNK))
		return fail("내장 저장소 읽기 오류 (%d MB 부근): %s", n * 16, strerror(errno));
	return 0;
}

/* Copies what belongs at [at, at + len) of the storage into the chunk, if it lies there. */
static void stock_overlay(uint8_t *chunk, int n, uint64_t at, const uint8_t *data, size_t len)
{
	if (at / STOCK_CHUNK == (uint64_t)n)
		memcpy(chunk + at % STOCK_CHUNK, data, len);
}

/* The chunk as the stock TV had it: button 3 and the bootloader changed only these two places. */
static void stock_original(uint8_t *chunk, int n, const struct stock_boot *b)
{
	stock_overlay(chunk, n, (uint64_t)AT_BOOTARGS2 * MIB, b->head, STOCK_HEAD);
	stock_overlay(chunk, n, (uint64_t)AT_MISC * MIB, b->bcb, STOCK_BCB);
}

/* ---- backup ---- */
static int stock_chunk_save(const char *path, const uint8_t *data, size_t len)
{
	int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644), bad;

	if (fd < 0)
		return -1;
	bad = full_write(fd, data, len, 0) || fsync(fd);
	return close(fd) || bad ? -1 : 0;
}

/* reopen() mounts the stick again so that the last check reads the stick and not the cache. */
static int stock_backup(int emmc, uint64_t bytes, const char *root, int (*reopen)(void))
{
	static struct stock_boot b;
	struct stock_list l;
	struct statvfs vfs;
	struct stat st;
	char path[256], tmp[256], hex[65], name[40], id[13], *text = NULL;
	uint64_t stored = 0, missing = 0;
	const char *why;
	int bad = -1, fd;

	if (stock_memory() || stock_id(emmc, id))
		return -1;
	if (stock_finished(root, id))
		return fail("이 USB에는 이 TV의 완성된 순정 백업이 이미 있습니다. 덮어쓰지 않습니다.");
	if (stock_boot_load(emmc, root, id, &b))
		return -1;
	if ((why = stock_changed(emmc, b.slot)))
		return fail("순정 상태가 아니어서 순정 백업을 할 수 없습니다: %s", why);
	if (stock_list_new(&l, bytes))
		return -1;

	job_start("1/3  TV 내장 저장소 읽기", bytes);
	for (int n = 0; n < l.count; n++) {
		size_t len = stock_chunk_len(bytes, n);

		if (stock_chunk_read(emmc, bytes, n))
			goto out;
		stock_original(stock_have, n, &b);
		if (!stock_zero(stock_have, len)) {
			sha256_hex(stock_have, len, l.sha[n]);
			stored += len;
			stock_chunk_path(path, sizeof(path), root, id, n);
			if (stat(path, &st) || (uint64_t)st.st_size != len)
				missing += len;
		}
		job_add(len);
	}
	if (statvfs(root, &vfs) || (uint64_t)vfs.f_bavail * vfs.f_frsize < missing + 32 * MIB) {
		fail("USB 여유 공간이 부족합니다 (%.1f GB 더 필요). 16 GB 이상의 USB를 쓰세요.", (missing + 32 * MIB) / 1e9);
		goto out;
	}

	job_start("2/3  USB로 복사", stored);
	for (int n = 0; n < l.count; n++) {
		size_t len = stock_chunk_len(bytes, n);

		stock_chunk_path(path, sizeof(path), root, id, n);
		if (!l.sha[n][0]) {
			unlink(path);		/* left over from an unfinished backup */
			continue;
		}
		snprintf(name, sizeof(name), "emmc.%03d / %03d", n, l.count - 1);
		job_detail(name);
		/* A file of an earlier, interrupted run is kept when it holds the right bytes. */
		if (!stock_slurp(path, stock_want, len)) {
			sha256_hex(stock_want, len, hex);
			if (!strcmp(hex, l.sha[n])) {
				job_add(len);
				continue;
			}
		}
		if (stock_chunk_read(emmc, bytes, n))
			goto out;
		stock_original(stock_have, n, &b);
		sha256_hex(stock_have, len, hex);
		if (strcmp(hex, l.sha[n])) {
			fail("내장 저장소를 두 번 읽은 결과가 다릅니다 (emmc.%03d)", n);
			goto out;
		}
		if (stock_chunk_save(path, stock_have, len)) {
			fail("USB 쓰기 오류 (emmc.%03d): %s", n, strerror(errno));
			goto out;
		}
		job_add(len);
	}
	if (reopen && reopen())
		goto out;

	job_start("3/3  USB에 저장된 내용 확인", stored);
	for (int n = 0; n < l.count; n++) {
		if (!l.sha[n][0])
			continue;
		snprintf(name, sizeof(name), "emmc.%03d / %03d", n, l.count - 1);
		job_detail(name);
		if (stock_chunk_load(root, id, &l, n))
			goto out;
		job_add(stock_chunk_len(bytes, n));
	}
	text = stock_list_text(&b, &l);
	stock_path(path, sizeof(path), root, id, "stock.txt");
	stock_path(tmp, sizeof(tmp), root, id, "stock.new");
	if (!text || stock_chunk_save(tmp, (uint8_t *)text, strlen(text)) || rename(tmp, path)) {
		fail("백업 목록 쓰기 오류: %s", strerror(errno));
		goto out;
	}
	stock_path(path, sizeof(path), root, id, NULL);
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd >= 0) {
		fsync(fd);
		close(fd);
	}
	say("stock backup complete");
	bad = 0;
out:
	free(text);
	stock_list_free(&l);
	return bad;
}

/* ---- restore ---- */
/*
 * Until the last step the TV starts through our boot settings, and then the bootloader insists on a
 * valid bootargs1, trustedcore and slot-2 kernel before it reads the stick. Nothing of ours ever
 * changed those three, so the restore only compares them: a power cut can not leave them half written.
 */
static const int stock_guard[][2] = { { AT_BOOTARGS1, AT_BOOTARGS1 + 1 }, { AT_TRUSTED, AT_TRUSTED_END },
				      { AT_KERNEL2, AT_KERNEL2_END } };

static int stock_guarded(uint64_t from, uint64_t to)
{
	for (unsigned i = 0; i < sizeof(stock_guard) / sizeof(*stock_guard); i++)
		if (from < (uint64_t)stock_guard[i][1] * MIB && to > (uint64_t)stock_guard[i][0] * MIB)
			return 1;
	return 0;
}

/* Chunk n of the backup and of this TV, as stock_want and stock_have hold them: may this backup go on this TV? */
static int stock_chunk_fits(const struct stock_boot *b, uint64_t bytes, int n)
{
	size_t len = stock_chunk_len(bytes, n);
	int kernel = b->slot == 1 ? AT_KERNEL1 : AT_KERNEL2;

	for (size_t at = 0; at < len; at += MIB) {
		uint64_t pos = (uint64_t)n * STOCK_CHUNK + at;
		size_t part = len - at < MIB ? len - at : MIB;

		if (stock_guarded(pos, pos + part) && memcmp(stock_want + at, stock_have + at, part))
			return fail("순정 부팅에 필요한 영역(%llu MB)이 백업과 다릅니다.%s", (unsigned long long)(pos / MIB),
				    stock_touched ? " 복원을 시작할 때 쓴 백업 폴더가 필요합니다." : "");
		if ((pos == (uint64_t)kernel * MIB || pos == (uint64_t)AT_TRUSTED * MIB) &&
		    memcmp(stock_want + at, STOCK_ADVCA, sizeof(STOCK_ADVCA) - 1))
			return fail("백업에 순정 커널이 없습니다");
		if (pos == (uint64_t)AT_FASTPLAY * MIB && !stock_zero(stock_want + at, 4096))
			return fail("백업이 순정 상태에서 만든 것이 아닙니다");
	}
	return 0;
}

/*
 * Would the restore still take the finished backup? All files have to be there, and the areas that the
 * restore only compares have to be those of this TV: an update by KT after the backup changes them.
 * The hashes of the other files are left to the restore. Reads only.
 */
static int stock_check(int emmc, uint64_t bytes, const char *root)
{
	static struct stock_boot b;
	struct stock_list l = { 0 };
	struct stat st;
	char id[13], path[256];
	int bad = -1;

	if (stock_memory() || stock_id(emmc, id) || stock_boot_load(emmc, root, id, &b) || stock_list_load(root, &b, bytes, &l))
		return -1;
	for (int n = 0; n < l.count; n++) {
		stock_chunk_path(path, sizeof(path), root, id, n);
		if (l.sha[n][0] && (stat(path, &st) || (uint64_t)st.st_size != stock_chunk_len(bytes, n))) {
			fail("백업 파일 emmc.%03d이 없거나 크기가 다릅니다", n);
			goto out;
		}
	}
	job_start("순정 백업 확인", bytes);
	for (int n = 0; n < l.count; n++) {
		uint64_t from = (uint64_t)n * STOCK_CHUNK, kernel = (uint64_t)(b.slot == 1 ? AT_KERNEL1 : AT_KERNEL2) * MIB;
		size_t len = stock_chunk_len(bytes, n);

		if ((stock_guarded(from, from + len) || (kernel >= from && kernel < from + len)) &&
		    (stock_chunk_load(root, id, &l, n) || stock_chunk_read(emmc, bytes, n) || stock_chunk_fits(&b, bytes, n)))
			goto out;
		job_add(len);
	}
	bad = 0;
out:
	stock_list_free(&l);
	return bad;
}

/* The only place where the restore writes to the TV. */
static int stock_write(int emmc, const uint8_t *data, size_t len, uint64_t at)
{
	if (stock_guarded(at, at + len))
		return fail("쓰면 안 되는 영역입니다 (%llu MB)", (unsigned long long)(at / MIB));
	stock_touched = 1;
	return full_write(emmc, data, len, at) ? fail("내장 저장소 쓰기 오류 (%llu MB 부근): %s", (unsigned long long)(at / MIB),
						       strerror(errno)) : 0;
}

/* Writes the chunk where it differs; late selects the boot image area, which has its own pass. */
static int stock_chunk_restore(int emmc, const char *root, const char *id, const struct stock_list *l, int n, int late)
{
	size_t len = stock_chunk_len(l->bytes, n);
	int first = n * 16, wrote = 0;

	if (stock_chunk_load(root, id, l, n) || stock_chunk_read(emmc, l->bytes, n))
		return -1;
	/* These three get their stock contents at the very end. */
	if (AT_FASTPLAY / 16 == n)
		stock_note_block(stock_want + AT_FASTPLAY % 16 * MIB);
	if (AT_BOOTARGS2 / 16 == n)
		memcpy(stock_want + AT_BOOTARGS2 % 16 * MIB, stock_have + AT_BOOTARGS2 % 16 * MIB, STOCK_HEAD);
	if (AT_MISC / 16 == n)
		memcpy(stock_want + AT_MISC % 16 * MIB, stock_have + AT_MISC % 16 * MIB, STOCK_BCB);
	for (size_t at = 0; at < len; at += MIB) {
		int mib = first + at / MIB;
		size_t part = len - at < MIB ? len - at : MIB;

		if (stock_guarded((uint64_t)mib * MIB, (uint64_t)mib * MIB + part) ||
		    late != (mib >= AT_FASTPLAY && mib < AT_FASTPLAY_END) || !memcmp(stock_want + at, stock_have + at, part))
			continue;
		if (stock_write(emmc, stock_want + at, part, (uint64_t)mib * MIB))
			return -1;
		wrote = 1;
	}
	return wrote && stock_flush(emmc) ? fail("내장 저장소 쓰기 오류 (%d MB 부근): %s", first, strerror(errno)) : 0;
}

static int stock_write_checked(int emmc, const uint8_t *data, size_t len, uint64_t at, const char *name)
{
	if (stock_write(emmc, data, len, at))
		return -1;
	if (stock_flush(emmc) || full_read(emmc, stock_have, len, at) || memcmp(stock_have, data, len))
		return fail("%s을 다시 읽으니 내용이 다릅니다", name);
	return 0;
}

/*
 * The boot settings. On the next start the bootloader copies those of this slot to its SPI flash and
 * clears misc. An older command goes first: it may name the other slot, and until the new one is
 * complete the TV has to start from the stick.
 */
static int stock_boot_restore(int emmc, const struct stock_boot *b)
{
	uint8_t bcb[STOCK_BCB] = { 0 };

	if (stock_write_checked(emmc, bcb, sizeof(bcb), (uint64_t)AT_MISC * MIB, "부트로더 명령"))
		return -1;
	memcpy(bcb, "boot-kernel", 11);
	snprintf((char *)bcb + 32, 32, "install-success-%d", b->slot);
	return stock_write_checked(emmc, b->head, STOCK_HEAD, (uint64_t)AT_BOOTARGS2 * MIB, "부팅 설정") ||
	       stock_write_checked(emmc, bcb, sizeof(bcb), (uint64_t)AT_MISC * MIB, "부트로더 명령") ? -1 : 0;
}

/* True when the TV only went through button 3: then the boot settings are all there is to put back. */
static int stock_only_armed(int emmc, const char *root)
{
	static struct stock_boot b;
	char id[13];

	return !stock_id(emmc, id) && !stock_boot_load(emmc, root, id, &b) && !stock_changed(emmc, b.slot);
}

static int stock_undo(int emmc, const char *root)
{
	static struct stock_boot b;
	char id[13];

	stock_touched = 0;
	if (!stock_only_armed(emmc, root))
		return problem[0] ? -1 : fail("이 TV는 이미 바뀌어서 부팅 설정만 되돌릴 수 없습니다");
	if (stock_memory() || stock_id(emmc, id) || stock_boot_load(emmc, root, id, &b) || stock_boot_restore(emmc, &b))
		return -1;
	say("stock boot settings put back, slot %d", b.slot);
	return 0;
}

static int stock_restore(int emmc, uint64_t bytes, const char *root)
{
	static struct stock_boot b;
	struct stock_list l = { 0 };
	uint8_t note[4096];
	char id[13];
	int bad = -1;

	stock_touched = stock_noted(emmc);
	if (stock_memory() || stock_id(emmc, id))
		return -1;
	if (!stock_finished(root, id))
		return fail("이 USB에는 이 TV의 완성된 순정 백업이 없습니다 (ct1105-stock-%s)", id);
	if (stock_boot_load(emmc, root, id, &b) || stock_list_load(root, &b, bytes, &l))
		return -1;

	/* 1: the whole backup is checked before the first byte goes to the TV. */
	job_start("1/3  순정 백업 확인", bytes);
	for (int n = 0; n < l.count; n++) {
		size_t len = stock_chunk_len(bytes, n);

		if (stock_chunk_load(root, id, &l, n) || stock_chunk_read(emmc, bytes, n) || stock_chunk_fits(&b, bytes, n))
			goto out;
		memcpy(stock_have, stock_want, len);
		stock_original(stock_have, n, &b);
		if (memcmp(stock_have, stock_want, len)) {
			fail("백업의 부팅 설정이 서로 다릅니다");
			goto out;
		}
		job_add(len);
	}

	/* 2: everything else, then the boot image area. This stick still starts the TV if the power goes. */
	stock_note_block(note);
	if (stock_write_checked(emmc, note, sizeof(note), (uint64_t)AT_FASTPLAY * MIB, "복원 표시"))
		goto out;
	job_start("2/3  순정 시스템 쓰기", bytes);
	for (int late = 0; late < 2; late++)
		for (int n = late ? AT_FASTPLAY / 16 : 0; n < (late ? (AT_FASTPLAY_END + 15) / 16 : l.count); n++) {
			if (stock_chunk_restore(emmc, root, id, &l, n, late))
				goto out;
			if (!late)
				job_add(stock_chunk_len(bytes, n));
		}

	job_start("3/3  TV에 쓴 내용 확인", bytes);
	if (stock_flush(emmc)) {
		fail("내장 저장소 쓰기 오류: %s", strerror(errno));
		goto out;
	}
	for (int n = 0; n < l.count; n++) {
		size_t len = stock_chunk_len(bytes, n);
		char hex[65];

		if (stock_chunk_read(emmc, bytes, n))
			goto out;
		stock_original(stock_have, n, &b);
		if (AT_FASTPLAY / 16 == n && !memcmp(stock_have + AT_FASTPLAY % 16 * MIB, note, sizeof(note)))
			memset(stock_have + AT_FASTPLAY % 16 * MIB, 0, sizeof(note));
		sha256_hex(stock_have, len, hex);
		if (l.sha[n][0] ? strcmp(hex, l.sha[n]) : !stock_zero(stock_have, len)) {
			fail("TV에 쓴 내용이 백업과 다릅니다 (%d MB 부근). 복원을 다시 해 보세요.", n * 16);
			goto out;
		}
		job_add(len);
	}

	/* 3: the TV is stock again but for the note and the boot settings, which come last. */
	memset(note, 0, sizeof(note));
	if (stock_write_checked(emmc, note, sizeof(note), (uint64_t)AT_FASTPLAY * MIB, "복원 표시") || stock_boot_restore(emmc, &b))
		goto out;
	say("stock restore complete, slot %d", b.slot);
	bad = 0;
out:
	stock_list_free(&l);
	return bad;
}

#endif
