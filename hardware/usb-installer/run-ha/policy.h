/* SPDX-License-Identifier: MIT */
/* Decisions of run-ha that need no system call: reading ha.txt, when to start Home Assistant again. */
#ifndef CT1105_RUN_HA_POLICY_H
#define CT1105_RUN_HA_POLICY_H
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>

/*
 * ct1105-ha/ha.txt, written last by the PC tool (tools/usb-oneclick/hausb):
 *   ct1105-ha 1
 *   version 2026.12.4
 *   image sha256:<64 hex digits>
 *   made <seconds since 1970>
 *   rootfs.img <bytes> <SHA-256>
 *   data.000 <bytes>
 *   data.001 <bytes>             (only when the data image has two parts)
 */
struct ha_info {
	char version[41], image[65];
	long long made, root, data[2];
	int parts;
};

static int word_of(const char *s, size_t n, const char *allowed)
{
	return strlen(s) == n && strspn(s, allowed) == n;
}

static int ha_info_parse(const char *s, struct ha_info *info)
{
	static const char hex[] = "0123456789abcdef";
	char sum[65];
	int n = 0;

	memset(info, 0, sizeof(*info));
	if (!*s || s[strlen(s) - 1] != '\n')	/* cut off */
		return -1;
	if (sscanf(s, "ct1105-ha 1\nversion %40s\nimage sha256:%64s\nmade %12lld\nrootfs.img %12lld %64s\ndata.000 %12lld\n%n",
		   info->version, info->image, &info->made, &info->root, sum, &info->data[0], &n) != 6 || !n ||
	    !word_of(info->image, 64, hex) || !word_of(sum, 64, hex) || info->root <= 0 || info->data[0] <= 0 || info->made < 0)
		return -1;
	s += n;
	info->parts = 1;
	if (*s) {
		n = 0;
		if (sscanf(s, "data.001 %12lld\n%n", &info->data[1], &n) != 1 || !n || s[n] || info->data[1] <= 0)
			return -1;
		info->parts = 2;
	}
	return 0;
}

#define HA_RESTART 100		/* exit code of Home Assistant: "start me again", after an update of settings */
#define STEADY_SECONDS 600	/* ran this long: earlier crashes are forgotten */

/* Seconds to wait before the next start; *crashes counts the ones in a row. */
static int restart_delay(int status, long long ran, int *crashes)
{
	int delay = 5;

	if (ran >= STEADY_SECONDS)
		*crashes = 0;
	if (WIFEXITED(status) && WEXITSTATUS(status) == HA_RESTART) {
		*crashes = 0;
		return 0;
	}
	for (int i = 0; i < *crashes && delay < 300; i++)
		delay *= 2;
	++*crashes;
	return delay < 300 ? delay : 300;
}

/* The date of a day counted from 1970. gmtime() of a static program looks for time zone files first. */
static void date_of(long long days, int *year, int *month, int *day)
{
	static const int length[] = { 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31 };
	int leap;

	for (*year = 1970;; ++*year) {
		leap = (*year % 4 == 0 && *year % 100) || *year % 400 == 0;
		if (days < 365 + leap)
			break;
		days -= 365 + leap;
	}
	for (*month = 0; days >= length[*month] + (*month == 1 && leap); ++*month)
		days -= length[*month] + (*month == 1 && leap);
	++*month;
	*day = days + 1;
}
#endif
