// SPDX-License-Identifier: MIT
/* Tests of net.h and policy.h with any host compiler: cc -fsanitize=address,undefined host_test.c && ./a.out */
#include "../net.h"
#include "../policy.h"
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static const uint8_t mac[6] = { 2, 0, 0, 0, 0, 1 };

static uint32_t ip(int a, int b, int c, int d) { uint8_t x[4] = { a, b, c, d }; return raw32(x); }

/* An answer as dnsmasq sends it. */
static size_t answer(uint8_t *m, int type, uint32_t xid, const uint8_t *more, size_t n)
{
	uint32_t you = ip(192, 168, 0, 10), server = ip(192, 168, 0, 1);

	memset(m, 0, 240);
	m[0] = 2; m[1] = 1; m[2] = 6;
	put32(m + 4, xid);
	memcpy(m + 16, &you, 4);
	memcpy(m + 28, mac, 6);
	memcpy(m + 236, "\x63\x82\x53\x63", 4);
	m[240] = 53; m[241] = 1; m[242] = type;
	m[243] = 54; m[244] = 4;
	memcpy(m + 245, &server, 4);
	memcpy(m + 249, more, n);
	m[249 + n] = 255;
	return 250 + n;
}

static void dhcp(void)
{
	uint8_t out[700], m[700];
	struct lease l;
	size_t n, size;
	const uint8_t *p;

	n = dhcp_build(out + 28, DHCP_DISCOVER, 0x11223344, 3, mac, 0, ip(10, 0, 0, 5), 0);
	CHECK(n == 300 && out[28] == 1 && out[28 + 10] == 0x80 && be32(out + 28 + 4) == 0x11223344);
	n = udp_wrap(out, 0, 0xffffffff, 68, 67, n);
	CHECK(n == 328 && (p = udp_unwrap(out, n, 67, &size)) == out + 28 && size == 300);
	CHECK(!udp_unwrap(out, n, 68, &size) && !udp_unwrap(out, n - 1, 67, &size));
	for (size_t i = 0; i < n; i++) {	/* every changed bit is seen, apart from a checksum of 0 */
		out[i] ^= 4;
		CHECK(!udp_unwrap(out, n, 67, &size));
		out[i] ^= 4;
	}
	static const uint8_t full[] = { 1, 4, 255, 255, 255, 0, 3, 4, 192, 168, 0, 1, 6, 8, 192, 168, 0, 1, 8, 8, 8, 8,
		51, 4, 0, 0, 0x0e, 0x10, 42, 4, 192, 168, 0, 2, 0, 0, 15, 3, 'l', 'a', 'n' };
	n = answer(m, DHCP_ACK, 7, full, sizeof(full));
	CHECK(dhcp_parse(m, n, 7, mac, &l) == DHCP_ACK);
	CHECK(l.ip == ip(192, 168, 0, 10) && l.mask == ip(255, 255, 255, 0) && l.router == ip(192, 168, 0, 1) && l.server == l.router);
	CHECK(l.dns[0] == l.router && l.dns[1] == ip(8, 8, 8, 8) && !l.dns[2] && l.ntp[0] == ip(192, 168, 0, 2));
	CHECK(l.seconds == 3600 && l.renew == 1800 && l.rebind == 3150);
	CHECK(!dhcp_parse(m, n, 8, mac, &l) && !dhcp_parse(m, n, 7, (const uint8_t *)"\2\0\0\0\0\2", &l) && !dhcp_parse(m, 200, 7, mac, &l));
	for (size_t i = 240; i < n; i++)		/* cut off anywhere */
		dhcp_parse(m, i, 7, mac, &l);
	n = answer(m, DHCP_OFFER, 7, NULL, 0);		/* nothing but an address */
	CHECK(dhcp_parse(m, n, 7, mac, &l) == DHCP_OFFER && l.mask == ip(255, 255, 255, 0) && l.seconds == 3600 && !l.router);
	n = answer(m, DHCP_ACK, 7, (const uint8_t *)"\x33\4\xff\xff\xff\xff", 6);
	CHECK(dhcp_parse(m, n, 7, mac, &l) && l.seconds == 0xffffffff && l.renew == 0xffffffff && l.rebind == 0xffffffff);
	n = answer(m, DHCP_ACK, 7, (const uint8_t *)"\x33\4\0\0\0\1", 6);
	CHECK(dhcp_parse(m, n, 7, mac, &l) && l.seconds == 20 && l.renew < l.rebind && l.rebind < l.seconds && l.renew);
	n = answer(m, DHCP_ACK, 7, (const uint8_t *)"\1\4\xff\0\xff\0", 6);
	CHECK(!dhcp_parse(m, n, 7, mac, &l));		/* a mask with holes */
	n = answer(m, DHCP_NAK, 7, NULL, 0);
	memset(m + 16, 0, 4);
	CHECK(dhcp_parse(m, n, 7, mac, &l) == DHCP_NAK);
	n = answer(m, DHCP_ACK, 7, NULL, 0);
	m[16] = 224;
	CHECK(!dhcp_parse(m, n, 7, mac, &l));
	n = answer(m, DHCP_ACK, 7, (const uint8_t *)"\x34\1\1", 3);	/* more options in the file field */
	memcpy(m + 108, "\3\4\xc0\xa8\0\xfe\xff", 7);
	CHECK(dhcp_parse(m, n, 7, mac, &l) && l.router == ip(192, 168, 0, 254));
	srand(1);
	for (int i = 0; i < 300000; i++) {		/* noise after a good beginning */
		n = answer(m, DHCP_ACK, 7, full, sizeof(full));
		for (int j = 0; j < 4; j++)
			m[240 + rand() % (n - 240)] = rand();
		dhcp_parse(m, 240 + rand() % (n - 240), 7, mac, &l);
	}
}

static void dns(void)
{
	uint8_t q[300], m[400];
	size_t n = dns_query(q, 0xbeef, "time.example.org"), size;

	CHECK(n == 12 + 18 + 4 && !memcmp(q + 12, "\4time\7example\3org\0\0\1\0\1", 22));
	memcpy(m, q, n);
	m[2] = 0x81; m[3] = 0x80; m[7] = 2;
	memcpy(m + n, "\xc0\x0c\0\5\0\1\0\0\0\x3c\0\4\1a\xc0\x11" "\1a\xc0\x11\0\1\0\1\0\0\0\x3c\0\4\xcb\0\x71\7", 16 + 18);
	size = n + 34;
	CHECK(dns_answer(m, size, q, n) == ip(203, 0, 113, 7));
	for (size_t i = 0; i < size; i++)
		CHECK(!dns_answer(m, i, q, n));
	m[1] ^= 1;
	CHECK(!dns_answer(m, size, q, n));
	m[1] ^= 1;
	m[3] |= 3;					/* no such name */
	CHECK(!dns_answer(m, size, q, n));
	m[3] &= 0xf0;
	srand(2);
	for (int i = 0; i < 300000; i++) {
		uint8_t x[400], *tight;
		size_t cut = n + rand() % (size - n + 1);

		memcpy(x, m, size);
		for (int j = 0; j < 3; j++)
			x[n + rand() % (size - n)] = rand();
		tight = malloc(cut);
		memcpy(tight, x, cut);
		dns_answer(tight, cut, q, n);
		free(tight);
	}
}

static void ntp(void)
{
	uint8_t q[48], m[48] = { 0 };
	uint64_t cookie = 0x0123456789abcdefull;
	const int64_t floor = 1796083200;

	ntp_query(q, cookie);
	CHECK(q[0] == 0x23 && !memcmp(q + 40, &cookie, 8));
	m[0] = 4 << 3 | 4;
	m[1] = 2;
	memcpy(m + 24, &cookie, 8);
	put32(m + 40, (uint32_t)(1800000000u + NTP_UNIX));
	put32(m + 44, 0x80000000);
	CHECK(ntp_answer(m, 48, cookie, floor) == 1800000000500ll);
	CHECK(!ntp_answer(m, 47, cookie, floor) && !ntp_answer(m, 48, cookie + 1, floor));
	put32(m + 40, 1000);				/* after February 2036 */
	CHECK(ntp_answer(m, 48, cookie, floor) == (1000ll - NTP_UNIX + (1ll << 32)) * 1000 + 500);
	put32(m + 40, NTP_UNIX + 1000);			/* 1970: a server without a clock */
	CHECK(!ntp_answer(m, 48, cookie, floor));
	put32(m + 40, (uint32_t)(1800000000u + NTP_UNIX));
	m[1] = 0;					/* "kiss of death" */
	CHECK(!ntp_answer(m, 48, cookie, floor));
	m[1] = 2;
	m[0] |= 0xc0;					/* not synchronized */
	CHECK(!ntp_answer(m, 48, cookie, floor));
}

static void policy(void)
{
	static const char sum[] = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
	struct ha_info info;
	char text[600], bad[600];
	int crashes = 0, exits = 1 << 8, size;
	static const int want[] = { 5, 10, 20, 40, 80, 160, 300, 300 };

	size = snprintf(text, sizeof(text), "ct1105-ha 1\nversion 2026.12.4\nimage sha256:%s\nmade 1767312000\nrootfs.img 2000000000 %s\n"
			"data.000 4290772992\ndata.001 4290772992\n", sum, sum);
	CHECK(!ha_info_parse(text, &info) && info.parts == 2 && info.data[1] == 4290772992ll && info.root == 2000000000);
	CHECK(!strcmp(info.version, "2026.12.4") && !strcmp(info.image, sum) && info.made == 1767312000);
	for (int i = 0; i < size; i++) {		/* only whole files count; one part is a whole file too */
		snprintf(bad, sizeof(bad), "%.*s", i, text);
		CHECK(ha_info_parse(bad, &info) || (info.parts == 1 && i == size - 20));
	}
	snprintf(bad, sizeof(bad), "%sx\n", text);
	CHECK(ha_info_parse(bad, &info));
	snprintf(bad, sizeof(bad), "%s", text);
	bad[10] = '2';
	CHECK(ha_info_parse(bad, &info));

	for (int i = 0; i < 8; i++)
		CHECK(restart_delay(exits, 3, &crashes) == want[i]);
	CHECK(restart_delay(exits, STEADY_SECONDS, &crashes) == 5 && restart_delay(9, 3, &crashes) == 10);
	CHECK(restart_delay(HA_RESTART << 8, 3, &crashes) == 0 && crashes == 0 && restart_delay(0, 3, &crashes) == 5);
}

static void dates(void)
{
	int y, m, d;

	for (int i = 0; i < 200000; i++) {		/* to the year 2517, against the C library */
		time_t t = i * 86400ll;
		struct tm *tm = gmtime(&t);

		date_of(i, &y, &m, &d);
		CHECK(y == tm->tm_year + 1900 && m == tm->tm_mon + 1 && d == tm->tm_mday);
	}
}

int main(void)
{
	dates();
	dhcp();
	dns();
	ntp();
	policy();
	puts("host tests passed");
	return 0;
}
