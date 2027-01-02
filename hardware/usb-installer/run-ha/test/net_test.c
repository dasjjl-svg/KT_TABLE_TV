// SPDX-License-Identifier: MIT
/*
 * The network and clock part of run-ha, unchanged, without the rest: runs until it is killed and prints
 * every change. net_test.py gives it a network namespace with a real DHCP server. The clock of the machine
 * is left alone: what would be set is printed.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <sys/timex.h>
#include <time.h>

static int set_clock(clockid_t id, const struct timespec *t)
{
	(void)id;
	printf("clock %lld\n", (long long)t->tv_sec);
	return 0;
}

static int adjust_clock(struct timex *t)
{
	printf("clock nudged by %ld us\n", (long)t->offset);
	return 0;
}

#define clock_settime set_clock
#define adjtimex adjust_clock
#define main run_ha_main
#include "../run_ha.c"
#undef main

int main(void)
{
	char text[16], ip[INET_ADDRSTRLEN], router[INET_ADDRSTRLEN];
	uint32_t shown_ip = 1;
	unsigned last;

	setvbuf(stdout, NULL, _IOLBF, 0);
	if (slurp(DATA "/state/lease", text, sizeof(text)) > 0 && sscanf(text, "%8x", &last) == 1)
		net.last = htonl(last);
	for (;;) {
		struct pollfd p[2] = { { .fd = net.raw, .events = POLLIN }, { .fd = ntp.fd, .events = POLLIN } };

		poll(p, 2, 1000);
		if (p[0].revents)
			net_receive();
		if (p[1].revents)
			ntp_receive();
		net_tick();
		ntp_tick();
		if (net.lease.ip != shown_ip)
			printf("address %s router %s lease %u\n", inet_ntop(AF_INET, &net.lease.ip, ip, sizeof(ip)),
			       inet_ntop(AF_INET, &net.lease.router, router, sizeof(router)), net.lease.seconds);
		shown_ip = net.lease.ip;
	}
}
