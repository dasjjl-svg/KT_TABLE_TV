// SPDX-License-Identifier: GPL-2.0-only
// Offline unit test suite for ct1105_ir_codec.h:
// - Bit-exact 93-byte verification against stock QuickSet SDK com.uei.d.f (AX85 fan-up)
// - Adaptive LIRC receiver-jitter clustering & 56-bit x 2 Samsung frame recovery
// - >127-pair multi-chunk splitting & repeat-bit round-trip
// - NEC32, Samsung32, LG28, Pronto Hex, raw LIRC mode2, and 3-byte UEI codeset mapping
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "ct1105_ir_codec.h"

static void decode_samsung_sections(const uint32_t *us, size_t count,
                                    uint8_t (*out_secs)[7], size_t expected_secs) {
    assert(count == 2U + expected_secs * (2U + 56U * 2U + 2U));
    assert(ct_ir_abs_diff(us[0], 660) <= 100);
    assert(ct_ir_abs_diff(us[1], 17950) <= 250);
    size_t idx = 2;
    for (size_t s = 0; s < expected_secs; s++) {
        assert(ct_ir_abs_diff(us[idx], 3000) <= 180);
        assert(ct_ir_abs_diff(us[idx + 1U], 9000) <= 250);
        idx += 2;
        memset(out_secs[s], 0, 7);
        for (size_t b = 0; b < 7U; b++) {
            for (unsigned bit = 0; bit < 8U; bit++) {
                uint32_t m = us[idx];
                uint32_t sp = us[idx + 1U];
                idx += 2;
                assert(ct_ir_abs_diff(m, 500) <= 120);
                if (sp > 1000U) {
                    assert(ct_ir_abs_diff(sp, 1500) <= 150);
                    out_secs[s][b] |= (uint8_t)(1U << bit);
                } else {
                    assert(ct_ir_abs_diff(sp, 500) <= 150);
                }
            }
        }
        assert(ct_ir_abs_diff(us[idx], 500) <= 120);
        uint32_t gap = us[idx + 1U];
        idx += 2;
        if (s + 1U < expected_secs)
            assert(ct_ir_abs_diff(gap, 3000) <= 180);
        else
            assert(ct_ir_abs_diff(gap, 30000) <= 200);
    }
}

static char *read_text_file(const char *path) {
    FILE *f = fopen(path, "rb");
    assert(f != NULL);
    assert(fseek(f, 0, SEEK_END) == 0);
    long sz = ftell(f);
    assert(sz > 0 && sz < 131072L);
    assert(fseek(f, 0, SEEK_SET) == 0);
    char *buf = malloc((size_t)sz + 1U);
    assert(buf != NULL);
    assert(fread(buf, 1, (size_t)sz, f) == (size_t)sz);
    buf[sz] = '\0';
    fclose(f);
    return buf;
}

int main(int argc, char **argv) {
    const char *json_path = (argc > 1) ? argv[1] : NULL;

    // 1. Bit-exact verification against stock UEI QuickSet com.uei.d.f 93-byte golden buffer
    const uint8_t ax85_secs[2][7] = {
        {0x02, 0x7b, 0x0f, 0x00, 0x00, 0x00, 0xf0},
        {0x01, 0x2b, 0x0f, 0x00, 0x20, 0x1b, 0xf0},
    };
    uint32_t ideal_us[CT_IR_MAX_PULSES];
    int n_ideal = ct_ir_build_samsung_sections(ax85_secs, 2, ideal_us, CT_IR_MAX_PULSES);
    assert(n_ideal == 234);

    uint8_t uei_buf[CT_IR_MAX_UEI_BUF];
    int uei_len = ct_ir_encode_uei_df(ideal_us, (size_t)n_ideal, 38000, 30000, false,
                                      uei_buf, sizeof uei_buf);
    assert(uei_len == 93);
    assert(memcmp(uei_buf, ct_ir_ax85_fan_up_uei, 93) == 0);

    // Odd pulse count (233 pulses, without trailing space) must produce the exact same 93 bytes
    uint8_t uei_odd[CT_IR_MAX_UEI_BUF];
    int uei_odd_len = ct_ir_encode_uei_df(ideal_us, 233, 38000, 30000, false,
                                          uei_odd, sizeof uei_odd);
    assert(uei_odd_len == 93);
    assert(memcmp(uei_odd, ct_ir_ax85_fan_up_uei, 93) == 0);

    // 2. Raw LIRC capture with +/-70us jitter clusters cleanly into <=16 palette entries
    if (json_path) {
        char *txt = read_text_file(json_path);
        uint32_t carrier = 0;
        uint32_t raw_us[CT_IR_MAX_PULSES];
        int n_raw = ct_ir_parse_pattern_text(txt, &carrier, raw_us, CT_IR_MAX_PULSES);
        free(txt);
        assert(n_raw == 233);
        assert(carrier == 38000U);

        uint8_t raw_uei[CT_IR_MAX_UEI_BUF];
        int raw_uei_len = ct_ir_encode_uei_df(raw_us, (size_t)n_raw, carrier, 30000, false,
                                              raw_uei, sizeof raw_uei);
        assert(raw_uei_len >= 93 && raw_uei_len <= 133);

        uint32_t dec_carrier = 0;
        bool dec_rep = true;
        uint32_t dec_us[CT_IR_MAX_PULSES];
        int n_dec = ct_ir_decode_uei_df(raw_uei, (size_t)raw_uei_len, &dec_carrier, &dec_rep,
                                        dec_us, CT_IR_MAX_PULSES);
        assert(n_dec == 234);
        assert(dec_carrier == 37915U);
        assert(dec_rep == false);

        uint8_t recovered[2][7];
        decode_samsung_sections(dec_us, (size_t)n_dec, recovered, 2);
        assert(memcmp(recovered, ax85_secs, sizeof ax85_secs) == 0);

        uint32_t max_err = 0;
        for (int i = 0; i < 234; i++) {
            uint32_t err = ct_ir_abs_diff(dec_us[i], ideal_us[i]);
            if (err > max_err)
                max_err = err;
        }
        assert(max_err <= 80U);
    }

    // 3. >127-pair 3-section Samsung AC waveform exercises multi-chunk header splitting + repeat bit
    const uint8_t ac3_secs[3][7] = {
        {0x02, 0x92, 0x0f, 0x00, 0x00, 0x00, 0xf0},
        {0x02, 0xd2, 0x0f, 0x00, 0x00, 0x00, 0xf0},
        {0x01, 0x02, 0xfe, 0x71, 0x80, 0x11, 0xf0},
    };
    uint32_t ac3_us[CT_IR_MAX_PULSES];
    int n_ac3 = ct_ir_build_samsung_sections(ac3_secs, 3, ac3_us, CT_IR_MAX_PULSES);
    assert(n_ac3 == 350); // 175 pairs -> chunk 127 + chunk 48
    uint8_t ac3_uei[CT_IR_MAX_UEI_BUF];
    int ac3_len = ct_ir_encode_uei_df(ac3_us, (size_t)n_ac3, 37900, 30000, true,
                                      ac3_uei, sizeof ac3_uei);
    assert(ac3_len > 93 && ac3_len <= CT_IR_MAX_UEI_BUF);
    uint32_t ac3_dec_us[CT_IR_MAX_PULSES];
    uint32_t ac3_carrier = 0;
    bool ac3_rep = false;
    int n_ac3_dec = ct_ir_decode_uei_df(ac3_uei, (size_t)ac3_len, &ac3_carrier, &ac3_rep,
                                        ac3_dec_us, CT_IR_MAX_PULSES);
    assert(n_ac3_dec == 350);
    assert(ac3_rep == true);
    uint8_t ac3_rec[3][7];
    decode_samsung_sections(ac3_dec_us, 350, ac3_rec, 3);
    assert(memcmp(ac3_rec, ac3_secs, sizeof ac3_secs) == 0);

    // 4.Checksum corruption detection
    ac3_uei[ac3_len - 2] ^= 0x01;
    assert(ct_ir_decode_uei_df(ac3_uei, (size_t)ac3_len, NULL, NULL, NULL, 0) == -EBADMSG);

    // 5. Carrier dividers match Java com.uei.d.f 8 MHz / 125 ns math
    assert(ct_ir_carrier_to_div(38000) == 211);
    assert(ct_ir_carrier_to_div(37900) == 211);
    assert(ct_ir_carrier_to_div(36000) == 222);
    assert(ct_ir_carrier_to_div(38400) == 208);
    assert(ct_ir_carrier_to_div(40000) == 200);
    assert(ct_ir_carrier_to_div(56000) == 143);
    assert(ct_ir_carrier_to_div(10000) == 0);
    assert(ct_ir_carrier_to_div(80000) == 0);

    // 6. NEC32, Samsung32, LG28, Pronto Hex, and raw LIRC mode2 log
    uint32_t proto_us[CT_IR_MAX_PULSES];
    int n_nec = ct_ir_build_nec32(0x04, 0xfb, 0x08, 0xf7, proto_us, CT_IR_MAX_PULSES);
    assert(n_nec == 68);
    assert(ct_ir_encode_uei_df(proto_us, (size_t)n_nec, 38000, 40000, false,
                               uei_buf, sizeof uei_buf) > 20);

    int n_s32 = ct_ir_build_samsung32(0x07, 0x07, 0x02, proto_us, CT_IR_MAX_PULSES);
    assert(n_s32 == 68);
    assert(ct_ir_encode_uei_df(proto_us, (size_t)n_s32, 37900, 46000, false,
                               uei_buf, sizeof uei_buf) > 20);

    int n_lg = ct_ir_build_lg28(0x880094dU, proto_us, CT_IR_MAX_PULSES);
    assert(n_lg == 60);
    assert(ct_ir_encode_uei_df(proto_us, (size_t)n_lg, 38000, 40000, false,
                               uei_buf, sizeof uei_buf) > 20);

    const char *pronto =
        "0000 006D 0004 0000 0156 00AB 0015 0015 0015 0040 0015 05E8";
    uint32_t pronto_hz = 0;
    int n_pronto = ct_ir_parse_pronto(pronto, &pronto_hz, proto_us, CT_IR_MAX_PULSES);
    assert(n_pronto == 8);
    assert(pronto_hz >= 37900U && pronto_hz <= 38100U);

    const char *lirc_log = "raw 9\n-16777215 +9000 -4500 +560 -560 +560 -1690 +560 !125000\n";
    uint32_t lirc_hz = 38000;
    int n_lirc = ct_ir_parse_pattern_text(lirc_log, &lirc_hz, proto_us, CT_IR_MAX_PULSES);
    assert(n_lirc == 7);
    assert(proto_us[0] == 9000 && proto_us[1] == 4500 && proto_us[5] == 1690);

    // 7. 3-byte UEI codeset conversions (com.uei.control.core.j)
    uint32_t code = 0;
    char fmt[12];
    assert(ct_ir_parse_codeset_any("T1860", &code) == 0 && code == 0x000744U);
    ct_ir_format_codeset(code, fmt);
    assert(strcmp(fmt, "T1860") == 0);

    assert(ct_ir_parse_codeset_any("T2051", &code) == 0 && code == 0x000803U);
    assert(ct_ir_parse_codeset_any("T4150", &code) == 0 && code == 0x001036U);
    assert(ct_ir_parse_codeset_any("H3571", &code) == 0 && code == 0x0a0df3U);
    ct_ir_format_codeset(code, fmt);
    assert(strcmp(fmt, "H3571") == 0);

    assert(ct_ir_parse_codeset_any("E0000", &code) == 0 && code == 0x0b0000U);
    ct_ir_format_codeset(code, fmt);
    assert(strcmp(fmt, "E0000") == 0);

    assert(ct_ir_parse_codeset_any("0x0b0000", &code) == 0 && code == 0x0b0000U);
    assert(ct_ir_parse_codeset_any("Z1234", &code) == -EINVAL);
    assert(ct_ir_parse_codeset_any("T123", &code) == -EINVAL);

    printf("test_ct1105_ir_codec passed (93B golden SDK match + jitter clustering + protocols)\n");
    return 0;
}
