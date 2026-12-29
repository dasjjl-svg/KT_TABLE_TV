// SPDX-License-Identifier: GPL-2.0-only
// Pure-C UEI QuickSet Mini (347904347905000101 / S3F80P5) waveform encoder,
// decoder, 3-byte codeset mapper, and standard appliance IR protocol builders.
// Bit-exact match to stock com.uei.d.f (buildLearnerBuffer) and com.uei.control.core.j.
#ifndef CT1105_IR_CODEC_H
#define CT1105_IR_CODEC_H

#include <ctype.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CT_IR_MAX_PULSES       512
#define CT_IR_MAX_PAIRS        256
#define CT_IR_MAX_UEI_PALETTE  16
#define CT_IR_MAX_UEI_BUF      261  // 4-byte hdr + <=255 payload + 2-byte xor/inv
#define CT_IR_DEFAULT_CARRIER  38000U
#define CT_IR_MIN_CARRIER      15000U
#define CT_IR_MAX_CARRIER      65000U
#define CT_IR_DEFAULT_GAP_US   30000U
#define CT_IR_MAX_SPACE_US     131070U

// Golden 93-byte AX85N4020WWD fan-up buffer produced by stock QuickSet com.uei.d.f.
static const uint8_t ct_ir_ax85_fan_up_uei[93] = {
    0x00, 0x00, 0x01, 0x57, 0x00, 0xd3, 0x06, 0x01, 0x4a, 0x23, 0x0f, 0x05,
    0xdc, 0x11, 0x94, 0x00, 0xfa, 0x00, 0xfa, 0x00, 0xfa, 0x02, 0xee, 0x00,
    0xfa, 0x05, 0xdc, 0x00, 0xfa, 0x3a, 0x98, 0x75, 0x01, 0x23, 0x22, 0x22,
    0x22, 0x33, 0x23, 0x33, 0x32, 0x33, 0x33, 0x22, 0x22, 0x22, 0x22, 0x22,
    0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x33,
    0x33, 0x41, 0x32, 0x22, 0x22, 0x22, 0x33, 0x23, 0x23, 0x22, 0x33, 0x33,
    0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x22, 0x23, 0x22, 0x33, 0x23,
    0x32, 0x22, 0x22, 0x22, 0x33, 0x33, 0x50, 0xa0, 0x5f,
};

// Map UEI device letter ('T', 'H', 'C', 'N', 'S', 'V', 'Y', 'R', 'M', 'A', 'D', 'E', 'U', 'G')
// + 4 decimal digits (e.g. "T1860", "T2051", "H3571") or "0xHHHHHH" to 24-bit UEI Mini ID.
static inline int ct_ir_parse_codeset_any(const char *s, uint32_t *out_code) {
    if (!s || !out_code)
        return -EINVAL;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X') && strlen(s) == 8) {
        for (size_t i = 2; i < 8; i++) {
            if (!isxdigit((unsigned char)s[i]))
                return -EINVAL;
        }
        *out_code = (uint32_t)strtoul(s + 2, NULL, 16) & 0xffffffU;
        return 0;
    }
    if (strlen(s) != 5 || strspn(s + 1, "0123456789") != 4)
        return -EINVAL;
    int type = -1;
    switch (toupper((unsigned char)s[0])) {
    case 'T': type = 0; break;
    case 'C': type = 1; break;
    case 'N': type = 2; break;
    case 'S': type = 3; break;
    case 'V': type = 4; break;
    case 'Y': type = 6; break;
    case 'R':
    case 'M': type = 7; break;
    case 'A': type = 8; break;
    case 'D': type = 9; break;
    case 'H': type = 10; break;
    case 'E': type = 11; break;
    case 'U': type = 14; break;
    case 'G': type = 15; break;
    default: return -EINVAL;
    }
    unsigned num = (unsigned)atoi(s + 1);
    if (num > 9999U)
        return -EINVAL;
    *out_code = ((uint32_t)type << 16) | (num & 0xffffU);
    return 0;
}

static inline void ct_ir_format_codeset(uint32_t code, char out[12]) {
    static const char prefixes[16] = {
        'T', 'C', 'N', 'S', 'V',  0,  'Y', 'R',
        'A', 'D', 'H', 'E',  0,   0,  'U', 'G'
    };
    unsigned type = (code >> 16) & 0xfU;
    unsigned num = code & 0xffffU;
    if (((code >> 20) == 0) && prefixes[type] && num <= 9999U) {
        snprintf(out, 12, "%c%04u", prefixes[type], num);
    } else {
        snprintf(out, 12, "0x%06x", code & 0xffffffU);
    }
}

// Compute UEI com.uei.d.f 8 MHz (125 ns) carrier divider word exactly as Java:
//   gVar.f22a = 1000000.0 / carrier_hz;
//   h = (int)(gVar.f22a * 1000.0);
//   div = (h + 62) / 125;
static inline uint16_t ct_ir_carrier_to_div(uint32_t carrier_hz) {
    if (carrier_hz < CT_IR_MIN_CARRIER || carrier_hz > CT_IR_MAX_CARRIER)
        return 0;
    double period_us = 1000000.0 / (double)carrier_hz;
    int h = (int)(period_us * 1000.0);
    int div = (h + 62) / 125;
    if (div <= 0 || div > 0x7fff)
        return 0;
    return (uint16_t)div;
}

static inline uint32_t ct_ir_div_to_carrier(uint16_t div) {
    uint32_t d = div & 0x7fffU;
    return d ? (uint32_t)((8000000ULL + d / 2U) / d) : 0;
}

static inline uint16_t ct_ir_us_to_tick2(uint32_t us) {
    if (us > CT_IR_MAX_SPACE_US)
        us = CT_IR_MAX_SPACE_US;
    return (uint16_t)(((uint64_t)us * 1000ULL + 1000ULL) / 2000ULL);
}

struct ct_ir_cluster {
    uint64_t sum_m;
    uint64_t sum_s;
    uint32_t rep_m;
    uint32_t rep_s;
    uint32_t count;
};

static inline uint32_t ct_ir_abs_diff(uint32_t a, uint32_t b) {
    return a > b ? a - b : b - a;
}

static inline bool ct_ir_within_tol(uint32_t val, uint32_t ref, uint32_t abs_us, uint32_t pct) {
    uint32_t limit = (ref * pct) / 100U;
    if (limit < abs_us)
        limit = abs_us;
    return ct_ir_abs_diff(val, ref) <= limit;
}

// Encode alternating mark/space durations (in microseconds) into UEI com.uei.d.f
// compressed learner buffer.
// - pattern_us: [mark0, space0, mark1, space1, ..., markN] (odd count) or [..., spaceN] (even)
// - count: number of elements in pattern_us (1 <= pairs <= CT_IR_MAX_PAIRS)
// - trailing_space_us: appended when count is odd (default 30000 us if 0)
// - repeat_flag: sets bit 7 (0x80) on chunk count byte(s)
// Returns encoded byte length (<= CT_IR_MAX_UEI_BUF) or negative errno.
static inline int ct_ir_encode_uei_df(const uint32_t *pattern_us, size_t count,
                                      uint32_t carrier_hz, uint32_t trailing_space_us,
                                      bool repeat_flag, uint8_t *out, size_t out_cap) {
    if (!pattern_us || count == 0 || !out)
        return -EINVAL;
    if (carrier_hz == 0)
        carrier_hz = CT_IR_DEFAULT_CARRIER;
    uint16_t div = ct_ir_carrier_to_div(carrier_hz);
    if (!div)
        return -EINVAL;
    if (trailing_space_us == 0)
        trailing_space_us = CT_IR_DEFAULT_GAP_US;

    size_t npairs = (count + 1U) / 2U;
    if (npairs == 0 || npairs > CT_IR_MAX_PAIRS)
        return -E2BIG;

    uint32_t marks[CT_IR_MAX_PAIRS];
    uint32_t spaces[CT_IR_MAX_PAIRS];
    for (size_t i = 0; i < npairs; i++) {
        uint32_t m = pattern_us[2U * i];
        uint32_t s = (2U * i + 1U < count) ? pattern_us[2U * i + 1U] : trailing_space_us;
        if (m == 0 || s == 0)
            return -EINVAL;
        if (m > CT_IR_MAX_SPACE_US)
            m = CT_IR_MAX_SPACE_US;
        if (s > CT_IR_MAX_SPACE_US)
            s = CT_IR_MAX_SPACE_US;
        marks[i] = m;
        spaces[i] = s;
    }

    // Pass 1: exact com.uei.d.f 2us-tick palette in first-seen order.
    uint32_t palette[CT_IR_MAX_UEI_PALETTE];
    uint8_t pair_idx[CT_IR_MAX_PAIRS];
    size_t ntab = 0;
    bool exact_fits = true;
    for (size_t i = 0; i < npairs; i++) {
        uint32_t packed = ((uint32_t)ct_ir_us_to_tick2(marks[i]) << 16) |
                          (uint32_t)ct_ir_us_to_tick2(spaces[i]);
        size_t found = ntab;
        for (size_t j = 0; j < ntab; j++) {
            if (palette[j] == packed) {
                found = j;
                break;
            }
        }
        if (found == ntab) {
            if (ntab >= CT_IR_MAX_UEI_PALETTE) {
                exact_fits = false;
                break;
            }
            palette[ntab++] = packed;
        }
        pair_idx[i] = (uint8_t)found;
    }

    // Pass 2: if raw LIRC jitter created >16 distinct pairs, cluster within bounded tolerance.
    if (!exact_fits) {
        static const uint32_t tols[][2] = {
            {80, 10}, {110, 13}, {140, 16}, {180, 20}, {240, 24}
        };
        bool clustered = false;
        for (size_t t = 0; t < sizeof(tols) / sizeof(tols[0]); t++) {
            struct ct_ir_cluster cl[CT_IR_MAX_UEI_PALETTE];
            size_t ncl = 0;
            bool ok = true;
            for (size_t i = 0; i < npairs; i++) {
                size_t best = ncl;
                for (size_t j = 0; j < ncl; j++) {
                    if (ct_ir_within_tol(marks[i], cl[j].rep_m, tols[t][0], tols[t][1]) &&
                        ct_ir_within_tol(spaces[i], cl[j].rep_s, tols[t][0], tols[t][1])) {
                        best = j;
                        break;
                    }
                }
                if (best == ncl) {
                    if (ncl >= CT_IR_MAX_UEI_PALETTE) {
                        ok = false;
                        break;
                    }
                    cl[ncl].sum_m = marks[i];
                    cl[ncl].sum_s = spaces[i];
                    cl[ncl].rep_m = marks[i];
                    cl[ncl].rep_s = spaces[i];
                    cl[ncl].count = 1;
                    pair_idx[i] = (uint8_t)ncl;
                    ncl++;
                } else {
                    cl[best].sum_m += marks[i];
                    cl[best].sum_s += spaces[i];
                    cl[best].count++;
                    cl[best].rep_m = (uint32_t)((cl[best].sum_m + cl[best].count / 2U) / cl[best].count);
                    cl[best].rep_s = (uint32_t)((cl[best].sum_s + cl[best].count / 2U) / cl[best].count);
                    pair_idx[i] = (uint8_t)best;
                }
            }
            if (ok) {
                ntab = ncl;
                for (size_t j = 0; j < ncl; j++) {
                    palette[j] = ((uint32_t)ct_ir_us_to_tick2(cl[j].rep_m) << 16) |
                                 (uint32_t)ct_ir_us_to_tick2(cl[j].rep_s);
                }
                clustered = true;
                break;
            }
        }
        if (!clustered)
            return -E2BIG;
    }

    // Build nibble stream with com.uei.d.f 127-pair chunk headers.
    uint8_t stream[CT_IR_MAX_UEI_BUF];
    size_t slen = 0;
    size_t pos = 0;
    while (pos < npairs) {
        size_t chunk = npairs - pos;
        if (chunk > 127U)
            chunk = 127U;
        size_t nbytes = (chunk + 1U) / 2U;
        if (slen + 1U + nbytes > sizeof(stream))
            return -E2BIG;
        stream[slen++] = (uint8_t)((repeat_flag ? 0x80U : 0U) | (chunk & 0x7fU));
        for (size_t k = 0; k < chunk; k++) {
            uint8_t nib = (uint8_t)(pair_idx[pos + k] & 0x0fU);
            if ((k & 1U) == 0) {
                stream[slen++] = (uint8_t)(nib << 4);
            } else {
                stream[slen - 1U] |= nib;
            }
        }
        pos += chunk;
    }

    size_t pre_cksum_len = 7U + 4U * ntab + slen;
    if (pre_cksum_len - 4U > 255U)
        return -E2BIG;
    size_t total_len = pre_cksum_len + 2U;
    if (total_len > out_cap)
        return -ENOSPC;

    size_t w = 0;
    out[w++] = 0x00;
    out[w++] = 0x00;
    out[w++] = 0x01;
    out[w++] = (uint8_t)(pre_cksum_len - 4U);
    out[w++] = (uint8_t)((div >> 8) & 0x7fU);
    out[w++] = (uint8_t)(div & 0xffU);
    out[w++] = (uint8_t)ntab;
    for (size_t j = 0; j < ntab; j++) {
        out[w++] = (uint8_t)((palette[j] >> 24) & 0xffU);
        out[w++] = (uint8_t)((palette[j] >> 16) & 0xffU);
        out[w++] = (uint8_t)((palette[j] >> 8) & 0xffU);
        out[w++] = (uint8_t)(palette[j] & 0xffU);
    }
    memcpy(out + w, stream, slen);
    w += slen;

    uint8_t x = 0;
    for (size_t i = 1; i < w; i++)
        x ^= out[i];
    out[w++] = x;
    out[w++] = (uint8_t)(~x & 0xffU);
    return (int)w;
}

// Validate & decode a UEI com.uei.d.f buffer back into carrier_hz and microsecond durations.
// Returns total duration count (2 * total_pairs) or negative errno.
static inline int ct_ir_decode_uei_df(const uint8_t *buf, size_t len,
                                      uint32_t *out_carrier_hz, bool *out_repeat,
                                      uint32_t *out_pattern_us, size_t max_pulses) {
    if (!buf || len < 14 || buf[0] != 0x00 || buf[1] != 0x00 || buf[2] != 0x01)
        return -EINVAL;
    if ((size_t)buf[3] + 6U != len)
        return -EINVAL;
    uint8_t x = 0;
    for (size_t i = 1; i < len - 2U; i++)
        x ^= buf[i];
    if (buf[len - 2U] != x || buf[len - 1U] != (uint8_t)(~x & 0xffU))
        return -EBADMSG;

    uint16_t div = (uint16_t)(((buf[4] & 0x7fU) << 8) | buf[5]);
    if (div == 0)
        return -EINVAL;
    if (out_carrier_hz)
        *out_carrier_hz = ct_ir_div_to_carrier(div);

    size_t ntab = buf[6];
    if (ntab == 0 || ntab > CT_IR_MAX_UEI_PALETTE || 7U + 4U * ntab >= len - 2U)
        return -EINVAL;

    uint32_t tab_m[CT_IR_MAX_UEI_PALETTE];
    uint32_t tab_s[CT_IR_MAX_UEI_PALETTE];
    for (size_t j = 0; j < ntab; j++) {
        size_t o = 7U + 4U * j;
        tab_m[j] = (uint32_t)(((buf[o] << 8) | buf[o + 1U]) * 2U);
        tab_s[j] = (uint32_t)(((buf[o + 2U] << 8) | buf[o + 3U]) * 2U);
    }

    size_t idx = 7U + 4U * ntab;
    size_t end = len - 2U;
    size_t out_n = 0;
    bool rep = false;
    while (idx < end) {
        uint8_t hdr = buf[idx++];
        size_t chunk = hdr & 0x7fU;
        if (hdr & 0x80U)
            rep = true;
        size_t nbytes = (chunk + 1U) / 2U;
        if (chunk == 0 || idx + nbytes > end)
            return -EINVAL;
        for (size_t k = 0; k < chunk; k++) {
            uint8_t b = buf[idx + k / 2U];
            uint8_t tib = (k & 1U) ? (b & 0x0fU) : (uint8_t)(b >> 4);
            if (tib >= ntab)
                return -EINVAL;
            if (out_pattern_us) {
                if (out_n + 2U > max_pulses)
                    return -ENOSPC;
                out_pattern_us[out_n] = tab_m[tib];
                out_pattern_us[out_n + 1U] = tab_s[tib];
            }
            out_n += 2U;
        }
        idx += nbytes;
    }
    if (out_repeat)
        *out_repeat = rep;
    return (int)out_n;
}

// Build Samsung 56-bit x N-section appliance waveform (Air Purifier AX85 / WindFree AC):
//   Burst lead:  +660, -17950
//   Per section: +3000, -9000, 56 bits LSB-first per byte (+500, -500/-1500),
//                +500, -3000 (between sections) or -30000 (after last section).
static inline int ct_ir_build_samsung_sections(const uint8_t (*sections)[7], size_t nsections,
                                               uint32_t *out_us, size_t max_pulses) {
    if (!sections || nsections == 0 || nsections > 3 || !out_us)
        return -EINVAL;
    size_t needed = 2U + nsections * (2U + 56U * 2U + 2U);
    if (needed > max_pulses)
        return -ENOSPC;
    size_t w = 0;
    out_us[w++] = 660;
    out_us[w++] = 17950;
    for (size_t s = 0; s < nsections; s++) {
        out_us[w++] = 3000;
        out_us[w++] = 9000;
        for (size_t byte_i = 0; byte_i < 7U; byte_i++) {
            uint8_t v = sections[s][byte_i];
            for (unsigned bit = 0; bit < 8U; bit++) {
                out_us[w++] = 500;
                out_us[w++] = ((v >> bit) & 1U) ? 1500U : 500U;
            }
        }
        out_us[w++] = 500;
        out_us[w++] = (s + 1U < nsections) ? 3000U : 30000U;
    }
    return (int)w;
}

// Build standard NEC 32-bit waveform (used by Winix/Shinil/Hanil/Cuckoo fans & purifiers):
//   +9000, -4500, 32 bits LSB-first per byte (+560, -560/-1690), +560, -40000.
static inline int ct_ir_build_nec32(uint8_t addr, uint8_t addr_inv, uint8_t cmd, uint8_t cmd_inv,
                                    uint32_t *out_us, size_t max_pulses) {
    if (!out_us || max_pulses < 68U)
        return -ENOSPC;
    const uint8_t bytes[4] = {addr, addr_inv, cmd, cmd_inv};
    size_t w = 0;
    out_us[w++] = 9000;
    out_us[w++] = 4500;
    for (size_t i = 0; i < 4U; i++) {
        for (unsigned bit = 0; bit < 8U; bit++) {
            out_us[w++] = 560;
            out_us[w++] = ((bytes[i] >> bit) & 1U) ? 1690U : 560U;
        }
    }
    out_us[w++] = 560;
    out_us[w++] = 40000;
    return (int)w;
}

// Build Samsung 32-bit TV/appliance frame (+4500, -4500, 32 bits LSB-first +560/-560|-1690, +560, -46000).
static inline int ct_ir_build_samsung32(uint8_t addr1, uint8_t addr2, uint8_t cmd,
                                        uint32_t *out_us, size_t max_pulses) {
    if (!out_us || max_pulses < 68U)
        return -ENOSPC;
    const uint8_t bytes[4] = {addr1, addr2, cmd, (uint8_t)(~cmd & 0xffU)};
    size_t w = 0;
    out_us[w++] = 4500;
    out_us[w++] = 4500;
    for (size_t i = 0; i < 4U; i++) {
        for (unsigned bit = 0; bit < 8U; bit++) {
            out_us[w++] = 560;
            out_us[w++] = ((bytes[i] >> bit) & 1U) ? 1690U : 560U;
        }
    }
    out_us[w++] = 560;
    out_us[w++] = 46000;
    return (int)w;
}

// Build LG 28-bit AC / Air Purifier frame (+8400, -4200, 28 bits MSB-first +540/-540|-1600, +540, -40000).
static inline int ct_ir_build_lg28(uint32_t code28, uint32_t *out_us, size_t max_pulses) {
    if (!out_us || max_pulses < 60U || (code28 >> 28) != 0)
        return -EINVAL;
    size_t w = 0;
    out_us[w++] = 8400;
    out_us[w++] = 4200;
    for (int bit = 27; bit >= 0; bit--) {
        out_us[w++] = 540;
        out_us[w++] = ((code28 >> bit) & 1U) ? 1600U : 540U;
    }
    out_us[w++] = 540;
    out_us[w++] = 40000;
    return (int)w;
}

// Parse Pronto Hex ("0000 006D 0022 0000 ...") into carrier_hz and pattern_us[].
static inline int ct_ir_parse_pronto(const char *text, uint32_t *out_carrier_hz,
                                     uint32_t *out_us, size_t max_pulses) {
    if (!text || !out_carrier_hz || !out_us)
        return -EINVAL;
    uint16_t words[4 + CT_IR_MAX_PULSES];
    size_t nw = 0;
    const char *p = text;
    while (*p) {
        while (*p && (isspace((unsigned char)*p) || *p == ','))
            p++;
        if (!*p)
            break;
        char *end = NULL;
        unsigned long v = strtoul(p, &end, 16);
        if (end == p || v > 0xffffUL || nw >= sizeof(words) / sizeof(words[0]))
            return -EINVAL;
        words[nw++] = (uint16_t)v;
        p = end;
    }
    if (nw < 6 || words[0] != 0x0000 || words[1] == 0)
        return -EINVAL;
    size_t pairs = (size_t)words[2] + (size_t)words[3];
    if (pairs == 0 || 4U + pairs * 2U > nw || pairs * 2U > max_pulses)
        return -EINVAL;
    // Pronto clock is 1 / (words[1] * 0.241246 us) = 4145146 / words[1] Hz
    uint32_t carrier = (uint32_t)((4145146ULL + words[1] / 2U) / words[1]);
    if (carrier < CT_IR_MIN_CARRIER || carrier > CT_IR_MAX_CARRIER)
        return -EINVAL;
    double unit_us = (double)words[1] * 0.241246;
    for (size_t i = 0; i < pairs * 2U; i++) {
        uint32_t us = (uint32_t)(words[4U + i] * unit_us + 0.5);
        if (us == 0)
            us = 1;
        out_us[i] = us;
    }
    *out_carrier_hz = carrier;
    return (int)(pairs * 2U);
}

// Parse JSON ("pattern_us": [660, 17950, ...], optional "carrier_hz": 38000) or raw LIRC/+mark -space text.
static inline int ct_ir_parse_pattern_text(const char *text, uint32_t *io_carrier_hz,
                                           uint32_t *out_us, size_t max_pulses) {
    if (!text || !out_us || max_pulses == 0)
        return -EINVAL;
    if (io_carrier_hz) {
        const char *ck = strstr(text, "\"carrier_hz\"");
        if (ck) {
            ck = strchr(ck, ':');
            if (ck) {
                unsigned long hz = strtoul(ck + 1, NULL, 10);
                if (hz >= CT_IR_MIN_CARRIER && hz <= CT_IR_MAX_CARRIER)
                    *io_carrier_hz = (uint32_t)hz;
            }
        }
    }
    const char *arr = strstr(text, "\"pattern_us\"");
    if (arr) {
        arr = strchr(arr, '[');
        if (!arr)
            return -EINVAL;
        arr++;
        size_t n = 0;
        while (*arr && *arr != ']') {
            while (*arr && (isspace((unsigned char)*arr) || *arr == ','))
                arr++;
            if (*arr == ']')
                break;
            char *end = NULL;
            unsigned long v = strtoul(arr, &end, 10);
            if (end == arr || v == 0 || v > 500000UL || n >= max_pulses)
                return -EINVAL;
            out_us[n++] = (uint32_t)v;
            arr = end;
        }
        return (*arr == ']' && n >= 2U) ? (int)n : -EINVAL;
    }

    // Raw LIRC ("+660 -17950 ...") or comma/space-separated positive microsecond list.
    size_t n = 0;
    const char *p = text;
    while (*p) {
        if (strncmp(p, "raw ", 4) == 0) {
            p += 4;
            while (*p && isdigit((unsigned char)*p))
                p++;
            continue;
        }
        if (*p == '!') {
            while (*p && !isspace((unsigned char)*p))
                p++;
            continue;
        }
        if (*p == '+' || *p == '-' || isdigit((unsigned char)*p)) {
            char sign = (*p == '+' || *p == '-') ? *p++ : 0;
            if (!isdigit((unsigned char)*p))
                continue;
            char *end = NULL;
            unsigned long v = strtoul(p, &end, 10);
            p = end;
            // Skip initial LIRC idle timeout space (-16777215) before first mark.
            if (n == 0 && sign == '-')
                continue;
            if (v == 0 || v > 500000UL)
                return -EINVAL;
            if (sign == '+' && (n & 1U) != 0)
                return -EINVAL;
            if (sign == '-' && (n & 1U) != 1U)
                return -EINVAL;
            if (n >= max_pulses)
                return -E2BIG;
            out_us[n++] = (uint32_t)v;
            continue;
        }
        while (*p && !isspace((unsigned char)*p) && *p != ',')
            p++;
        while (*p && (isspace((unsigned char)*p) || *p == ','))
            p++;
    }
    return n >= 2U ? (int)n : -EINVAL;
}

#endif
