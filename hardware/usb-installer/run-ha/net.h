/* SPDX-License-Identifier: MIT */
/*
 * The packets run-ha needs: DHCP (RFC 2131), DNS questions for an address and SNTP (RFC 4330). Only
 * building and reading bytes, no system calls, so the host tests cover all of it. Everything read here
 * comes from the network and is not trusted. Addresses are in network byte order, as in struct in_addr.
 */
#ifndef CT1105_RUN_HA_NET_H
#define CT1105_RUN_HA_NET_H
#include <stddef.h>
#include <stdint.h>
#include <string.h>

static inline uint32_t be16(const uint8_t *p) { return p[0] << 8 | p[1]; }
static inline uint32_t be32(const uint8_t *p) { return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }
static inline void put16(uint8_t *p, uint32_t v) { p[0] = v >> 8; p[1] = v; }
static inline void put32(uint8_t *p, uint32_t v) { put16(p, v >> 16); put16(p + 2, v); }
static inline uint32_t raw32(const void *p) { uint32_t v; memcpy(&v, p, 4); return v; }

/* ---- IPv4 and UDP ---- */
static uint32_t sum_add(uint32_t sum, const uint8_t *p, size_t n)
{
	for (; n > 1; p += 2, n -= 2)
		sum += be16(p);
	return n ? sum + (p[0] << 8) : sum;
}

static uint16_t sum_end(uint32_t sum)
{
	while (sum >> 16)
		sum = (sum & 0xffff) + (sum >> 16);
	return ~sum;
}

static uint32_t udp_sum(const uint8_t *ip, const uint8_t *udp, size_t n)
{
	return sum_add(17 + n + sum_add(0, ip + 12, 8), udp, n);
}

/* Puts IP and UDP headers before the n bytes that already stand at out + 28; returns the whole size. */
static size_t udp_wrap(uint8_t *out, uint32_t from, uint32_t to, uint16_t from_port, uint16_t to_port, size_t n)
{
	uint8_t *udp = out + 20;
	uint16_t sum;

	memset(out, 0, 28);
	out[0] = 0x45;
	put16(out + 2, 28 + n);
	out[8] = 64;
	out[9] = 17;
	memcpy(out + 12, &from, 4);
	memcpy(out + 16, &to, 4);
	put16(out + 10, sum_end(sum_add(0, out, 20)));
	put16(udp, from_port);
	put16(udp + 2, to_port);
	put16(udp + 4, 8 + n);
	sum = sum_end(udp_sum(out, udp, 8 + n));
	put16(udp + 6, sum ? sum : 0xffff);
	return 28 + n;
}

/* The contents of a UDP packet to that port, or NULL. */
static const uint8_t *udp_unwrap(const uint8_t *ip, size_t n, uint16_t to_port, size_t *size)
{
	size_t head, all, len;
	const uint8_t *udp;

	if (n < 28 || ip[0] >> 4 != 4)
		return NULL;
	head = (ip[0] & 15) * 4;
	all = be16(ip + 2);
	if (head < 20 || all > n || all < head + 8 || ip[9] != 17 || be16(ip + 6) & 0x3fff || sum_end(sum_add(0, ip, head)))
		return NULL;
	udp = ip + head;
	len = be16(udp + 4);
	if (len < 8 || len > all - head || be16(udp + 2) != to_port)
		return NULL;
	if (be16(udp + 6) && sum_end(udp_sum(ip, udp, len)))
		return NULL;
	*size = len - 8;
	return udp + 8;
}

/* ---- DHCP ---- */
enum { DHCP_DISCOVER = 1, DHCP_OFFER, DHCP_REQUEST, DHCP_DECLINE, DHCP_ACK, DHCP_NAK };

struct lease {
	uint32_t ip, mask, router, server;
	uint32_t dns[3], ntp[3];
	uint32_t seconds, renew, rebind;	/* 0xffffffff: without end */
};

static uint8_t *option(uint8_t *p, int code, const void *data, int n)
{
	*p++ = code;
	*p++ = n;
	memcpy(p, data, n);
	return p + n;
}

/* ciaddr is our address while it is still ours (renewal); wanted and server go into options, 0 for none. */
static size_t dhcp_build(uint8_t *out, int type, uint32_t xid, uint16_t secs, const uint8_t mac[6],
			 uint32_t ciaddr, uint32_t wanted, uint32_t server)
{
	static const uint8_t ask[] = { 1, 3, 6, 15, 42, 51, 54, 58, 59 };
	uint8_t id[7] = { 1 }, size[2] = { 1500 >> 8, 1500 & 255 }, kind = type, *p = out + 240;

	memset(out, 0, 300);
	out[0] = 1;	/* request */
	out[1] = 1;	/* Ethernet */
	out[2] = 6;
	put32(out + 4, xid);
	put16(out + 8, secs);
	if (!ciaddr)
		out[10] = 0x80;	/* answer by broadcast: we have no address yet */
	memcpy(out + 12, &ciaddr, 4);
	memcpy(out + 28, mac, 6);
	memcpy(out + 236, "\x63\x82\x53\x63", 4);
	memcpy(id + 1, mac, 6);
	p = option(p, 53, &kind, 1);
	p = option(p, 61, id, 7);
	if (wanted)
		p = option(p, 50, &wanted, 4);
	if (server)
		p = option(p, 54, &server, 4);
	p = option(p, 57, size, 2);
	p = option(p, 12, "ct1105-ha", 9);
	p = option(p, 55, ask, sizeof(ask));
	*p++ = 255;
	return p - out < 300 ? 300 : p - out;	/* old servers want the size of BOOTP */
}

static void dhcp_options(const uint8_t *p, const uint8_t *end, struct lease *l, int *type, int *overload)
{
	while (p < end && *p != 255) {
		int code = *p++, n;

		if (!code)
			continue;
		if (p >= end)
			return;
		n = *p++;
		if (n > end - p)
			return;
		if (code == 53 && n == 1)
			*type = *p;
		else if (code == 52 && n == 1)
			*overload = *p;
		else if (code == 1 && n == 4)
			l->mask = raw32(p);
		else if (code == 3 && n >= 4)
			l->router = raw32(p);
		else if (code == 54 && n == 4)
			l->server = raw32(p);
		else if (code == 51 && n == 4)
			l->seconds = be32(p);
		else if (code == 58 && n == 4)
			l->renew = be32(p);
		else if (code == 59 && n == 4)
			l->rebind = be32(p);
		else if (code == 6 || code == 42)
			for (int i = 0; i < 3 && i < n / 4; i++)
				(code == 6 ? l->dns : l->ntp)[i] = raw32(p + 4 * i);
		p += n;
	}
}

static int host_address(uint32_t ip)
{
	uint8_t a = ((uint8_t *)&ip)[0];

	return a && a != 127 && a < 224;
}

/* Returns the type of a valid answer to us, or 0. */
static int dhcp_parse(const uint8_t *m, size_t n, uint32_t xid, const uint8_t mac[6], struct lease *l)
{
	int type = 0, overload = 0, more = 0;
	uint32_t mask;

	memset(l, 0, sizeof(*l));
	if (n < 240 || m[0] != 2 || m[1] != 1 || m[2] != 6 || be32(m + 4) != xid || memcmp(m + 28, mac, 6) ||
	    memcmp(m + 236, "\x63\x82\x53\x63", 4))
		return 0;
	dhcp_options(m + 240, m + n, l, &type, &overload);
	if (overload & 1)
		dhcp_options(m + 108, m + 236, l, &type, &more);
	if (overload & 2)
		dhcp_options(m + 44, m + 108, l, &type, &more);
	if (type == DHCP_NAK)
		return type;
	if (type != DHCP_OFFER && type != DHCP_ACK)
		return 0;
	l->ip = raw32(m + 16);
	if (!host_address(l->ip))
		return 0;
	if (!l->mask)
		memcpy(&l->mask, "\xff\xff\xff\x00", 4);
	mask = be32((uint8_t *)&l->mask);
	if (~mask & (~mask + 1))	/* not ones followed by zeros */
		return 0;
	if (!host_address(l->router))
		l->router = 0;
	for (int i = 0; i < 3; i++) {
		if (!host_address(l->dns[i]))
			l->dns[i] = 0;
		if (!host_address(l->ntp[i]))
			l->ntp[i] = 0;
	}
	if (!l->dns[0])
		l->dns[0] = l->router;
	if (!l->seconds)
		l->seconds = 3600;
	if (l->seconds < 20)
		l->seconds = 20;
	if (l->seconds == 0xffffffff)
		l->renew = l->rebind = 0xffffffff;
	if (!l->rebind || l->rebind >= l->seconds)
		l->rebind = l->seconds - l->seconds / 8;
	if (!l->renew || l->renew >= l->rebind)
		l->renew = l->seconds / 2 < l->rebind ? l->seconds / 2 : l->rebind / 2;
	if (l->seconds == 0xffffffff)
		l->renew = l->rebind = 0xffffffff;
	return type;
}

/* ---- DNS ---- */
/* A question for the IPv4 address of name. out has room for 300 bytes. */
static size_t dns_query(uint8_t *out, uint16_t id, const char *name)
{
	uint8_t *p = out + 12;

	memset(out, 0, 12);
	put16(out, id);
	out[2] = 1;	/* recursion desired */
	out[5] = 1;	/* one question */
	for (;;) {
		size_t n = strcspn(name, ".");

		*p++ = n;
		memcpy(p, name, n);
		p += n;
		if (!name[n])
			break;
		name += n + 1;
	}
	memcpy(p, "\0\0\1\0\1", 5);
	return p + 5 - out;
}

/* Steps over a name; 0 if it leaves the message. */
static size_t dns_skip(const uint8_t *m, size_t n, size_t at)
{
	while (at < n) {
		if (m[at] >= 0xc0)
			return at + 2 <= n ? at + 2 : 0;
		if (m[at] >= 0x40)
			return 0;
		if (!m[at])
			return at + 1;
		at += 1 + m[at];
	}
	return 0;
}

/* The first address in the answer to query, or 0. Aliases are followed by the server, not by us. */
static uint32_t dns_answer(const uint8_t *m, size_t n, const uint8_t *query, size_t query_size)
{
	size_t at = query_size;

	if (n < query_size || m[0] != query[0] || m[1] != query[1] || !(m[2] & 0x80) || m[3] & 15 || be16(m + 4) != 1 ||
	    memcmp(m + 12, query + 12, query_size - 12))
		return 0;
	for (int left = be16(m + 6); left > 0; left--) {
		at = dns_skip(m, n, at);
		if (!at || at + 10 > n || at + 10 + be16(m + at + 8) > n)
			return 0;
		if (be16(m + at) == 1 && be16(m + at + 2) == 1 && be16(m + at + 8) == 4 && host_address(raw32(m + at + 10)))
			return raw32(m + at + 10);
		at += 10 + be16(m + at + 8);
	}
	return 0;
}

/* ---- SNTP ---- */
#define NTP_UNIX 2208988800u	/* 1970 in seconds since 1900 */

/* The cookie stands for our own time; the server sends it back, and nothing about us leaves the house. */
static void ntp_query(uint8_t out[48], uint64_t cookie)
{
	memset(out, 0, 48);
	out[0] = 4 << 3 | 3;	/* version 4, client */
	memcpy(out + 40, &cookie, 8);
}

/* Milliseconds since 1970, or 0. Seconds wrap in 2036; the earliest believable time decides the era. */
static int64_t ntp_answer(const uint8_t *m, size_t n, uint64_t cookie, int64_t earliest)
{
	int64_t t;

	if (n < 48 || (m[0] & 7) != 4 || m[0] >> 6 == 3 || !m[1] || m[1] > 15 || memcmp(m + 24, &cookie, 8) || !be32(m + 40))
		return 0;
	t = (int64_t)be32(m + 40) - NTP_UNIX;
	while (t < earliest)
		t += 1ll << 32;
	if (t > earliest + 50ll * 365 * 86400)
		return 0;
	return t * 1000 + (((uint64_t)be32(m + 44) * 1000) >> 32);
}
#endif
