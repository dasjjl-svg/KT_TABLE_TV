/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Kaonmedia CT1105-SB (KT GiGA Genie TableTV) QBS Multiband Audio DSP Engine
 *
 * Bit-exact Q5.27 fixed-point reproduction of KT stock kernel 3.18.24_hi3798cv2x
 * QBS pipeline (0xa0baee4c..0xa0bb0528, coefficients @ 0xa0c65ea8..0xa0c664e0):
 *   1. Pre-HPF (1 biquad @ 48.1 Hz)
 *   2. Pre-EQ1 (3 biquads: 278 Hz +4.9 dB, 242 Hz -3.4 dB, 6.4 kHz +2.0 dB)
 *   3. Pre-EQ  (9 biquads: 4th-order 45.5 Hz HPF, 76.5 Hz +13.0 dB bass resonance,
 *               141/388/1400/4441/11462/14746 Hz cabinet & horn compensation)
 *   4. Linkwitz-Riley 4th-order (24 dB/oct) 2-way Crossover @ 300.0 Hz (WF / TW)
 *   5. Band PreGain (WF +4.50 dB, TW +2.50 dB) + user Bass/Treble dB trim
 *   6. Volume curve (coef_qbs_Vol[0..100] * -3.50 dB offset) with 10.8 ms gain slew
 *   7. 384-sample (8.0 ms @ 48 kHz) lookahead peak DRC on WF and TW independently
 *   8. 2x1 Band Recombination Mixer (unity WF + TW sum)
 *   9. Post-EQ2 (3 stock biquads: 212.4 Hz -4.0 dB + 4th-order 48.3 Hz sub-cut,
 *                plus stage 3 slot used for optional 2.5 kHz Vocal Clarity trim)
 *  10. Post-Compressor 384-sample lookahead peak limiter + S16 saturation
 *  11. Stock QBS_run_A Right-channel phase inversion (-R for SMA1502 0x14=0x5c)
 *      and optional 432-frame (9.0 ms @ 48 kHz) QBS_Latency delay line.
 */
#ifndef CT1105_QBS_DSP_H
#define CT1105_QBS_DSP_H

#ifdef __KERNEL__
#include <linux/kernel.h>
#include <linux/string.h>
#include <linux/types.h>
#else
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef int8_t   s8;
typedef uint8_t  u8;
typedef int16_t  s16;
typedef uint16_t u16;
typedef int32_t  s32;
typedef uint32_t u32;
typedef int64_t  s64;
typedef uint64_t u64;
#endif

#include "ct1105_qbs.h"

#define QBS_ONE_Q27			0x08000000
#define QBS_MAX_BLOCK_FRAMES		256
#define QBS_COMP_DEFAULT_WIN		384
/* At each call count < window and at most one block is appended. */
#define QBS_COMP_BUF_LEN		(QBS_COMP_DEFAULT_WIN + QBS_MAX_BLOCK_FRAMES)
#define QBS_COMP_DEFAULT_REL		10550
#define QBS_COMP_ACTIVE_MODE		100
#define QBS_SLEW_ALPHA			259101
#define QBS_SLEW_DECAY			0x07fc0be3
#define QBS_GENIE_VOL_OFFSET		0x0558c4b2
#define QBS_THRESH_TV			0x04026e74
#define QBS_THRESH_GENIE		0x0144960c
#define QBS_ATTACK_TV			0x000ab1ca
#define QBS_ATTACK_GENIE_BAND		0x0010fee9
#define QBS_PREGAIN_WF_STOCK		0x0d6e30cd
#define QBS_PREGAIN_TW_STOCK		0x0aab0d49
#define QBS_RUN_B_INPUT_SCALE		0x00e5ca15
#define QBS_LATENCY_FRAMES		432
#define QBS_FADE_FRAMES			156  /* 3.25 ms bypass fade */
#define QBS_PROBE_FRAMES		300  /* 6.25 ms observation window */
#define QBS_BASS_FADE_FRAMES		(7 * QBS_PROBE_FRAMES) /* 43.75 ms */
#define QBS_EQ_FADE_FRAMES		2048 /* Let new filters settle, 42.67 ms */
#define QBS_WARMUP_FRAMES		(6 * QBS_PROBE_FRAMES) /* 37.5 ms under dry audio */

/* Exact stock coef_qbs_Vol[0..100] @ 0xa0c65ea8 */
static const s32 ct1105_coef_qbs_vol[101] = {
	0x00000000, 0x00020c4a, 0x00041618, 0x0007443e, 0x0007b278,
	0x0008a2e7, 0x000925e9, 0x0009b0ad, 0x000a43aa, 0x000adf5d,
	0x000b844a, 0x000c32fc, 0x000cec09, 0x000db00c, 0x000e7fad,
	0x000f5b9b, 0x00104491, 0x00113b55, 0x001240b9, 0x00135599,
	0x00147ae1, 0x0015b18a, 0x0016fa9c, 0x0018572d, 0x0019c865,
	0x001b4f7e, 0x001cedc4, 0x001ea496, 0x00207568, 0x002261c5,
	0x00246b4e, 0x002693bf, 0x0028dcec, 0x002b48c5, 0x002dd959,
	0x003090d4, 0x00337185, 0x00367ddd, 0x0039b872, 0x003d2401,
	0x0040c371, 0x004499d6, 0x0048aa71, 0x004cf8b4, 0x00518848,
	0x00565d0b, 0x005b7b16, 0x0060e6c1, 0x0066a4a5, 0x006cb9a2,
	0x00732ae2, 0x0079fdda, 0x00813856, 0x0088e078, 0x0090fcbf,
	0x0099940e, 0x00a2adad, 0x00ac5156, 0x00b68738, 0x00c157fb,
	0x00cccccd, 0x00d8ef67, 0x00e5ca15, 0x00f367bf, 0x0101d3f3,
	0x01111aee, 0x012149a6, 0x01326dd7, 0x0144960c, 0x0157d1ae,
	0x016c310e, 0x0181c576, 0x0198a135, 0x01b0d7b2, 0x01ca7d76,
	0x01e5a847, 0x02026f31, 0x0220ea9f, 0x0241346f, 0x02636807,
	0x0287a26c, 0x02ae025c, 0x02d6a867, 0x0301b70b, 0x032f52d0,
	0x035fa26b, 0x0392ced9, 0x03c90387, 0x04026e74, 0x043f4058,
	0x047faccf, 0x04c3ea84, 0x050c335d, 0x0558c4b2, 0x05a9df7b,
	0x05ffc889, 0x065ac8c3, 0x06bb2d60, 0x0721482c, 0x078d6fca,
	0x08000000,
};

/* Exact stock DAC0 volume-step map @ 0xa1152ab0 */
static const s32 ct1105_qbs_stock_vol_map[101] = {
	0x00000000, 0x00000000, 0x00000000, 0x00000001, 0x00000000, 0x00000000, 0x00000002, 0x00000000, 0x00000000, 0x00000000,
	0x00000003, 0x00000000, 0x00000000, 0x00000000, 0x0000000c, 0x00000000, 0x00000014, 0x00000000, 0x00000000, 0x00000000,
	0x00000000, 0x0000001c, 0x00000000, 0x00000000, 0x00000022, 0x00000000, 0x00000000, 0x00000026, 0x00000000, 0x00000000,
	0x0000002a, 0x00000000, 0x00000000, 0x0000002d, 0x00000000, 0x00000000, 0x00000030, 0x00000000, 0x00000000, 0x00000000,
	0x00000000, 0x00000032, 0x00000000, 0x00000000, 0x00000034, 0x00000000, 0x00000036, 0x00000000, 0x00000000, 0x00000000,
	0x00000000, 0x00000038, 0x0000003c, 0x00000000, 0x00000000, 0x00000000, 0x00000000, 0x0000003f, 0x00000000, 0x00000000,
	0x00000000, 0x00000043, 0x00000000, 0x00000046, 0x00000000, 0x00000000, 0x00000000, 0x00000000, 0x0000004a, 0x00000000,
	0x00000000, 0x0000004d, 0x00000000, 0x00000051, 0x00000000, 0x00000000, 0x00000000, 0x00000000, 0x00000055, 0x00000000,
	0x00000000, 0x00000000, 0x00000058, 0x00000000, 0x00000000, 0x0000005b, 0x00000000, 0x00000000, 0x00000000, 0x0000005d,
	0x00000000, 0x0000005f, 0x00000000, 0x00000000, 0x00000061, 0x00000000, 0x00000000, 0x00000063, 0x00000000, 0x00000000,
	0x00000064,
};

/* Exact stock adiCoef_Pre_HPF (1 stage) @ 0xa0c664cc */
static const s32 ct1105_adicoef_pre_hpf[5] = {
	0x07f32673, (s32)0xf019b31aU, 0x07f32673, 0x0fe63843, (s32)0xf8199e77U,
};

/* Exact stock adiCoef_Pre_EQ1 (3 stages) @ 0xa0c66490 */
static const s32 ct1105_adicoef_pre_eq1[15] = {
	0x08171f65, (s32)0xf03e882fU, 0x07ad751d, 0x0fc177d2, (s32)0xf83b6b7fU,
	0x07fa9b37, (s32)0xf022b395U, 0x07e4de2b, 0x0fdd4c6c, (s32)0xf820869fU,
	0x084c1610, (s32)0xf6f6d26bU, 0x056834da, 0x09092d96, (s32)0xfa4bb517U,
};

/* Exact stock adiCoef_Pre_EQ (9 active stages) @ 0xa0c66328 */
static const s32 ct1105_adicoef_pre_eq[45] = {
	0x07f39780, (s32)0xf018d100U, 0x07f39780, 0x0fe71c24, (s32)0xf818be23U,
	0x07f39780, (s32)0xf018d100U, 0x07f39780, 0x0fe71c24, (s32)0xf818be23U,
	0x080e4346, (s32)0xf00870f3U, 0x07e98253, 0x0ff78f0e, (s32)0xf8083a68U,
	0x07f769d2, (s32)0xf03952a4U, 0x07d4ce69, 0x0fc6ad5d, (s32)0xf833c7c5U,
	0x07e2378e, (s32)0xf3ea91a8U, 0x06a6388b, 0x0c156e59, (s32)0xf9778fe8U,
	0x07ea7f0b, (s32)0xf158a78aU, 0x070657af, 0x0ea75877, (s32)0xf90f2948U,
	0x02d293bd, 0x05a5277a, 0x02d293bd, (s32)0xfddcf8d9U, (s32)0xfed8b836U,
	0x070e1a93, (s32)0xff3c67f5U, 0x04a07c67, 0x00c3980c, (s32)0xfc516907U,
	0x07fdc3ba, (s32)0xf0129c51U, 0x07f05c03, 0x0fed63b0, (s32)0xf811e044U,
};

/* Exact stock adiCoef_Crossover_L / R (gain + 2 LP stages + 2 HP stages) @ 0xa0c66280 */
static const s32 ct1105_adicoef_crossover[21] = {
	0x08000000, 0x0000c4a5, 0x0001894a, 0x0000c4a5, 0x0f8e4a4d,
	(s32)0xf86ea320U, 0x0000c4a5, 0x0001894a, 0x0000c4a5, 0x0f8e4a4d,
	(s32)0xf86ea320U, 0x07c7e9cc, (s32)0xf0702c6aU, 0x07c7e9cc, 0x0f8e4a4d,
	(s32)0xf86ea320U, 0x07c7e9cc, (s32)0xf0702c6aU, 0x07c7e9cc, 0x0f8e4a4d,
	(s32)0xf86ea320U,
};

/* Exact stock adiCoef_Post_EQ2 (4 stages; stage 3 is unity bypass) @ 0xa0c660d8 */
static const s32 ct1105_adicoef_post_eq2[20] = {
	0x07e4702e, (s32)0xf0719511U, 0x07ad0d5d, 0x0f8e6af0, (s32)0xf86e8277U,
	0x07f333bb, (s32)0xf019988bU, 0x07f333bb, 0x0fe652d2, (s32)0xf81983e8U,
	0x07f333bb, (s32)0xf019988bU, 0x07f333bb, 0x0fe652d2, (s32)0xf81983e8U,
	0x08000000, 0x00000000, 0x00000000, 0x00000000, 0x00000000,
};

/* User extension: -6.0..+6.0 dB in 0.5 dB steps (-12..+12), [12] = 0x08000000 */
static const s32 ct1105_qbs_trim_q27[25] = {
	0x04026e74, 0x043f4058, 0x047faccf, 0x04c3ea84, 0x050c335d,
	0x0558c4b2, 0x05a9df7b, 0x05ffc889, 0x065ac8c3, 0x06bb2d60,
	0x0721482c, 0x078d6fca, 0x08000000, 0x08795a04, 0x08f9e4d0,
	0x09820d75, 0x0a12477c, 0x0aab0d49, 0x0b4ce07c, 0x0bf84a66,
	0x0caddc7b, 0x0d6e30cd, 0x0e39ea8e, 0x0f11b69d, 0x0ff64c17,
};

/* User extension: 2.5 kHz Q=1.0 Vocal Clarity peaking biquad (-12..+12), [12] = stock unity */
static const s32 ct1105_qbs_vocal_biquad[25 * 5] = {
	0x0742fd83, (s32)0xf3a6fe80U, 0x05c72be0, 0x0c590180, (s32)0xfaf5d69dU,
	0x07526002, (s32)0xf3965033U, 0x05c96701, 0x0c69afcd, (s32)0xfae438fdU,
	0x0761cd5e, (s32)0xf385efaaU, 0x05cb4526, 0x0c7a1056, (s32)0xfad2ed7cU,
	0x0771474a, (s32)0xf375dc7bU, 0x05ccc50b, 0x0c8a2385, (s32)0xfac1f3abU,
	0x0780cf8b, (s32)0xf366162eU, 0x05cde569, 0x0c99e9d2, (s32)0xfab14b0cU,
	0x079067f6, (s32)0xf3569c42U, 0x05cea4f5, 0x0ca963be, (s32)0xfaa0f315U,
	0x07a01272, (s32)0xf3476e2aU, 0x05cf025c, 0x0cb891d6, (s32)0xfa90eb32U,
	0x07afd0f9, (s32)0xf3388b4cU, 0x05cefc46, 0x0cc774b4, (s32)0xfa8132c1U,
	0x07bfa594, (s32)0xf329f309U, 0x05ce9153, 0x0cd60cf7, (s32)0xfa71c919U,
	0x07cf925f, (s32)0xf31ba4b6U, 0x05cdc01c, 0x0ce45b4a, (s32)0xfa62ad84U,
	0x07df9988, (s32)0xf30d9f9eU, 0x05cc8731, 0x0cf26062, (s32)0xfa53df47U,
	0x07efbd4d, (s32)0xf2ffe307U, 0x05cae519, 0x0d001cf9, (s32)0xfa455d9aU,
	0x08000000, 0x00000000, 0x00000000, 0x00000000, 0x00000000,
	0x08106404, (s32)0xf2e54046U, 0x05c65f4a, 0x0d1abfba, (s32)0xfa293cb2U,
	0x0820ebcd, (s32)0xf2d85881U, 0x05c3786e, 0x0d27a77f, (s32)0xfa1b9bc5U,
	0x083199e4, (s32)0xf2cbb608U, 0x05c02215, 0x0d3449f8, (s32)0xfa0e4407U,
	0x084270e2, (s32)0xf2bf5800U, 0x05bc5a90, 0x0d40a800, (s32)0xfa01348eU,
	0x08537374, (s32)0xf2b33d85U, 0x05b8201f, 0x0d4cc27b, (s32)0xf9f46c6dU,
	0x0864a45a, (s32)0xf2a765b4U, 0x05b370f5, 0x0d589a4c, (s32)0xf9e7eab2U,
	0x08760666, (s32)0xf29bcfa3U, 0x05ae4b35, 0x0d64305d, (s32)0xf9dbae65U,
	0x08879c7f, (s32)0xf2907a63U, 0x05a8acf5, 0x0d6f859d, (s32)0xf9cfb68dU,
	0x0899699f, (s32)0xf2856506U, 0x05a29437, 0x0d7a9afa, (s32)0xf9c4022aU,
	0x08ab70d3, (s32)0xf27a8e96U, 0x059bfeef, 0x0d85716a, (s32)0xf9b8903dU,
	0x08bdb540, (s32)0xf26ff620U, 0x0594eafe, 0x0d9009e0, (s32)0xf9ad5fc3U,
	0x08d03a1a, (s32)0xf2659aabU, 0x058d5631, 0x0d9a6555, (s32)0xf9a26fb4U,
};

/* User extension: DRC strength 0..100 -> Q5.27 threshold (50 = stock TV, 75 = stock GenieMusic) */
static const s32 ct1105_qbs_drc_thresh_q27[101] = {
	0x08000000, 0x07e3e680, 0x07c82fb2, 0x07acda3d, 0x0791e4ca,
	0x07774e08, 0x075d14aa, 0x07433769, 0x0729b501, 0x07108c32,
	0x06f7bbc2, 0x06df427b, 0x06c71f2b, 0x06af50a3, 0x0697d5b9,
	0x0680ad49, 0x0669d630, 0x06534f51, 0x063d1792, 0x06272ddc,
	0x0611911f, 0x05fc404b, 0x05e73a55, 0x05d27e38, 0x05be0aef,
	0x05a9df7b, 0x0595fadf, 0x05825c23, 0x056f0250, 0x055bec76,
	0x054919a5, 0x053688f3, 0x05243975, 0x05122a48, 0x05005a8a,
	0x04eec95c, 0x04dd75e2, 0x04cc5f44, 0x04bb84ab, 0x04aae544,
	0x049a8041, 0x048a54d3, 0x047a6232, 0x046aa794, 0x045b2435,
	0x044bd754, 0x043cc030, 0x042dde0e, 0x041f3032, 0x0410b5e6,
	0x04026e74, 0x03d43c04, 0x03a81dda, 0x037dfc03, 0x0355bf9e,
	0x032f52d0, 0x030aa0bd, 0x02e79578, 0x02c61df8, 0x02a62813,
	0x0287a26c, 0x026a7c72, 0x024ea650, 0x023410e8, 0x021aadcb,
	0x02026f31, 0x01eb47ee, 0x01d52b71, 0x01c00db7, 0x01abe34a,
	0x0198a135, 0x01863d05, 0x0174acbb, 0x0163e6d0, 0x0153e226,
	0x0144960c, 0x013d3299, 0x0135fa33, 0x012eebe1, 0x012806ac,
	0x012149a6, 0x011ab3e4, 0x01144481, 0x010dfa9e, 0x0107d561,
	0x0101d3f3, 0x00fbf584, 0x00f63948, 0x00f09e78, 0x00eb2451,
	0x00e5ca15, 0x00e08f09, 0x00db7279, 0x00d673b1, 0x00d19206,
	0x00cccccd, 0x00c82360, 0x00c3951e, 0x00bf2167, 0x00bac7a2,
	0x00b68738,
};

struct ct1105_qbs_comp {
	s32 count;
	s32 env_gain;
	s32 abs_buf[QBS_COMP_BUF_LEN];
	s32 threshold;
	s32 attack_coef;
	s32 window_len;
	s32 release_coef;
	s32 enable_mode;
};

struct ct1105_qbs_inst {
	s32 hpf_state[2][4];
	s32 pre_eq1_state[2][3 * 4];
	s32 pre_eq_state[2][9 * 4];
	s32 xover_lp_state[2][2 * 4];
	s32 xover_hp_state[2][2 * 4];
	s32 post_eq2_state[2][4 * 4];
	struct ct1105_qbs_comp comp_wf[2];
	struct ct1105_qbs_comp comp_tw[2];
	struct ct1105_qbs_comp comp_post[2];
	s32 work_l[QBS_MAX_BLOCK_FRAMES];
	s32 work_r[QBS_MAX_BLOCK_FRAMES];
	s32 work_tw_l[QBS_MAX_BLOCK_FRAMES];
	s32 work_tw_r[QBS_MAX_BLOCK_FRAMES];
};

/* Render state for one speaker path. Never place this on the kernel stack. */
struct ct1105_qbs_path {
	struct ct_qbs_state cfg;
	s32 qbs_vol;
	s32 genie_offset[2];
	s32 slew_state[4]; /* [0]=L_WF, [1]=R_WF, [2]=L_TW, [3]=R_TW */
	s32 pregain_wf_q27;
	s32 pregain_tw_q27;
	s32 post_eq2_coefs[20];
	s32 voice_reduction_q16;
	s32 latency_idx;
	s16 latency_l[QBS_LATENCY_FRAMES];
	s16 latency_r[QBS_LATENCY_FRAMES];
	struct ct1105_qbs_inst inst;
};

struct ct1105_qbs_blend {
	s64 xx, xy, yy;
	s32 from, to, next_from, next_to;
	s32 last, older, oldest;
};

struct ct1105_qbs_raw {
	struct ct1105_qbs_blend band[2];
	s64 power, changes;
	bool bass;
	bool armed;
	int crossing;
	int wait;
	int prev_diff;
};

struct ct1105_qbs_ctx {
	struct ct1105_qbs_raw raw;
	bool initialized;
	s32 sample_rate;
	s32 muted;
	s32 saved_vol;
	struct ct_qbs_state cfg; /* Most recent request, including during a fade. */
	struct ct1105_qbs_path live;
	struct ct1105_qbs_inst hdmi;
	struct ct1105_qbs_path outgoing;
	s16 mix_from[QBS_MAX_BLOCK_FRAMES * 2];
	s16 mix_to[QBS_MAX_BLOCK_FRAMES * 2];
	int fade_left;
	bool playing;
	bool last_nonzero;
	bool pending;
};

/* Matches ARMv7: lsr lo, lo, #27 ; orr res, lo, hi, lsl #5 */
static inline s32 ct1105_qbs_shr27_s64(s64 v)
{
	return (s32)((u64)v >> 27);
}

static inline s32 ct1105_qbs_mul_q27(s32 a, s32 b)
{
	return ct1105_qbs_shr27_s64((s64)a * (s64)b);
}

/*
 * Bit-exact QBS_Biquad @ 0xa0baee4c. Interleave independent left and
 * right accumulators so the filter feedback can overlap. Coefficients
 * are shared, histories and Q27 truncation stay per channel.
 */
static inline void ct1105_qbs_biquad_pair(s32 *left, s32 *right,
					 s32 *ls, s32 *rs,
					 const s32 *c, int frames, int stages)
{
	int i;

	for (; stages > 0; --stages, ls += 4, rs += 4, c += 5) {
		s32 l1 = ls[0], l2 = ls[1], yl1 = ls[2], yl2 = ls[3];
		s32 r1 = rs[0], r2 = rs[1], yr1 = rs[2], yr2 = rs[3];
		s32 b0 = c[0], b1 = c[1], b2 = c[2], a1 = c[3], a2 = c[4];

		for (i = 0; i < frames; ++i) {
			s32 l = left[i], r = right[i];
			s64 al = (s64)b0 * l + (s64)b1 * l1 + (s64)b2 * l2;
			s64 ar = (s64)b0 * r + (s64)b1 * r1 + (s64)b2 * r2;

			al += (s64)a1 * yl1;
			ar += (s64)a1 * yr1;
			al += (s64)a2 * yl2;
			ar += (s64)a2 * yr2;
			l2 = l1;
			l1 = l;
			yl2 = yl1;
			r2 = r1;
			r1 = r;
			yr2 = yr1;
			left[i] = yl1 = ct1105_qbs_shr27_s64(al);
			right[i] = yr1 = ct1105_qbs_shr27_s64(ar);
		}
		ls[0] = l1;
		ls[1] = l2;
		ls[2] = yl1;
		ls[3] = yl2;
		rs[0] = r1;
		rs[1] = r2;
		rs[2] = yr1;
		rs[3] = yr2;
	}
}

/* Bit-exact adiFunc_FixedGain @ 0xa0baef84 */
static inline void ct1105_qbs_fixed_gain(s32 *buf, s32 gain_q27, int frames)
{
	int i;

	for (i = 0; i < frames; ++i)
		buf[i] = ct1105_qbs_mul_q27(buf[i], gain_q27);
}

/* Bit-exact adiFunc_FixedGainSlew_Offset @ 0xa0baf034 */
static inline void ct1105_qbs_fixed_gain_slew_offset(s32 *buf, s32 *slew_state,
						     s32 vol_q27, s32 offset_q27,
						     int frames)
{
	s32 target = ct1105_qbs_mul_q27(vol_q27, offset_q27);
	s32 cur = *slew_state;
	int i;

	if (frames > 0) {
		s64 step_term = (s64)target * (s64)QBS_SLEW_ALPHA;

		for (i = 0; i < frames; ++i) {
			s64 acc = step_term + (s64)QBS_SLEW_DECAY * (s64)cur;
			s64 gain_ext = acc >> 27;

			cur = ct1105_qbs_shr27_s64(acc);
			buf[i] = ct1105_qbs_shr27_s64(gain_ext * (s64)buf[i]);
		}
	}
	*slew_state = cur;
}

/* Bit-exact adiFunc_2x1Mixer @ 0xa0baf0c0 */
static inline void ct1105_qbs_2x1_mixer(s32 *in_out_a, const s32 *in_b,
					s32 gain_a, s32 gain_b, int frames)
{
	int i;

	for (i = 0; i < frames; ++i) {
		s64 acc = (s64)in_out_a[i] * (s64)gain_a + (s64)in_b[i] * (s64)gain_b;

		in_out_a[i] = ct1105_qbs_shr27_s64(acc);
	}
}

/*
 * Bit-exact QBS_iDiv @ 0xa0baf2fc (with 64-bit r3 guard so extreme >2^30 peaks
 * cannot wrap signed 32-bit shift while producing identical LSB results).
 */
static inline s32 ct1105_qbs_idiv(s32 num, s32 den)
{
	s64 r3 = num;
	s32 r12 = QBS_ONE_Q27;
	s32 q = 0;
	int guard;

	if (num <= 0 || den <= 0)
		return 0;

	for (guard = 0; guard < 32; ++guard) {
		u32 shift = 0;

		if ((s64)den >= r3) {
			do {
				r3 <<= 1;
				shift++;
			} while ((s64)den >= r3 && shift < 32);
		}
		r12 = (shift >= 32) ? 0 : (r12 >> shift);
		q += r12;
		r3 = r3 - (s64)den;
		if (r12 <= 0 || r3 <= 0)
			break;
	}
	return q;
}

static inline void ct1105_qbs_comp_clear(struct ct1105_qbs_comp *c)
{
	c->count = 0;
	c->env_gain = 0;
	memset(c->abs_buf, 0, sizeof(c->abs_buf));
}

static inline void ct1105_qbs_comp_set(struct ct1105_qbs_comp *c,
				       s32 win, s32 rel, s32 mode)
{
	c->window_len = win;
	c->release_coef = rel;
	c->enable_mode = mode;
}

/* Bit-exact QBS_Comp @ 0xa0baf33c */
static inline void ct1105_qbs_comp_run(s32 *buf, struct ct1105_qbs_comp *c, int frames)
{
	s32 win = c->window_len;
	int i;

	if (c->enable_mode <= 1)
		return;

	if (win < frames) {
		int pos = 0, scan_start = 0;

		if (frames <= 0 || frames > QBS_COMP_BUF_LEN)
			return;

		for (i = 0; i < frames; ++i) {
			s32 v = buf[i];

			c->abs_buf[i] = (v < 0) ? -v : v;
		}

		while (pos < frames) {
			int scan_end = scan_start + win;
			int blk_end;
			s32 peak = 0, target, alpha, decay, env;
			s64 step_term;

			if (frames < scan_end) {
				scan_start = frames - win;
				scan_end = frames;
			}
			if (scan_start < scan_end) {
				for (i = scan_start; i < scan_end; ++i) {
					if (peak < c->abs_buf[i])
						peak = c->abs_buf[i];
				}
			}
			if (c->threshold < peak) {
				target = ct1105_qbs_idiv(c->threshold, peak);
				alpha = c->attack_coef;
			} else {
				target = QBS_ONE_Q27;
				alpha = c->release_coef;
			}
			decay = QBS_ONE_Q27 - alpha;

			blk_end = pos + win;
			if (frames < blk_end) {
				win = frames - win;
				blk_end = pos + win;
			}
			env = c->env_gain;
			if (pos < blk_end) {
				step_term = (s64)alpha * (s64)target;
				for (i = pos; i < blk_end; ++i) {
					env = ct1105_qbs_shr27_s64(step_term + (s64)decay * (s64)env);
					buf[i] = ct1105_qbs_mul_q27(buf[i], env);
				}
			}
			c->env_gain = env;
			if (frames <= blk_end)
				break;
			pos = blk_end;
			scan_start = scan_end;
		}
	} else {
		s32 cnt = c->count;
		s32 peak = 0, target, alpha, decay, env;

		if (frames > 0) {
			if (cnt + frames > QBS_COMP_BUF_LEN)
				cnt = QBS_COMP_BUF_LEN - frames;
			for (i = 0; i < frames; ++i) {
				s32 v = buf[i];

				c->abs_buf[cnt + i] = (v < 0) ? -v : v;
			}
			cnt += frames;
		}
		if (win <= cnt) {
			cnt -= win;
			if (cnt > 0) {
				for (i = 0; i < cnt; ++i)
					c->abs_buf[i] = c->abs_buf[i + win];
			}
		}
		c->count = cnt;

		if (win > 0) {
			int lim = (win <= QBS_COMP_BUF_LEN) ? win : QBS_COMP_BUF_LEN;

			for (i = 0; i < lim; ++i) {
				if (peak < c->abs_buf[i])
					peak = c->abs_buf[i];
			}
		}
		if (c->threshold < peak) {
			target = ct1105_qbs_idiv(c->threshold, peak);
			alpha = c->attack_coef;
		} else {
			target = QBS_ONE_Q27;
			alpha = c->release_coef;
		}
		decay = QBS_ONE_Q27 - alpha;
		env = c->env_gain;
		if (frames > 0) {
			s64 step_term = (s64)alpha * (s64)target;

			for (i = 0; i < frames; ++i) {
				env = ct1105_qbs_shr27_s64(step_term + (s64)decay * (s64)env);
				buf[i] = ct1105_qbs_mul_q27(buf[i], env);
			}
		}
		c->env_gain = env;
	}
}

/* Bit-exact QBS_Latency @ 0xa0baf618 (432 stereo frames = 9.0 ms @ 48 kHz) */
static inline void ct1105_qbs_latency(struct ct1105_qbs_ctx *ctx, s16 *pcm, int frames)
{
	s32 idx = ctx->live.latency_idx;
	int i;

	if (frames <= 0)
		return;

	for (i = 0; i < frames; ++i) {
		s16 in_l = pcm[2 * i];
		s16 in_r = pcm[2 * i + 1];
		s16 out_l = ctx->live.latency_l[idx];
		s16 out_r = ctx->live.latency_r[idx];

		ctx->live.latency_l[idx] = in_l;
		ctx->live.latency_r[idx] = in_r;
		idx++;
		if (idx > (QBS_LATENCY_FRAMES - 1))
			idx = 0;
		pcm[2 * i] = out_l;
		pcm[2 * i + 1] = out_r;
	}
	ctx->live.latency_idx = idx;
}

/* Bit-exact QBS_Clear @ 0xa0baf6a4 */
static inline void ct1105_qbs_clear_filters(struct ct1105_qbs_ctx *ctx, int idx)
{
	struct ct1105_qbs_inst *in = (idx & 1) ? &ctx->hdmi : &ctx->live.inst;
	int ch;

	memset(ctx->live.slew_state, 0, sizeof(ctx->live.slew_state));
	memset(in->hpf_state, 0, sizeof(in->hpf_state));
	memset(in->pre_eq1_state, 0, sizeof(in->pre_eq1_state));
	memset(in->pre_eq_state, 0, sizeof(in->pre_eq_state));
	memset(in->xover_lp_state, 0, sizeof(in->xover_lp_state));
	memset(in->xover_hp_state, 0, sizeof(in->xover_hp_state));
	memset(in->post_eq2_state, 0, sizeof(in->post_eq2_state));
	for (ch = 0; ch < 2; ++ch) {
		ct1105_qbs_comp_clear(&in->comp_wf[ch]);
		ct1105_qbs_comp_clear(&in->comp_tw[ch]);
		ct1105_qbs_comp_clear(&in->comp_post[ch]);
	}
	if (idx == 0)
		ctx->live.voice_reduction_q16 = 0;
	ctx->live.latency_idx = 0;
	memset(ctx->live.latency_l, 0, sizeof(ctx->live.latency_l));
	memset(ctx->live.latency_r, 0, sizeof(ctx->live.latency_r));
}

static inline void ct1105_qbs_set_volume(struct ct1105_qbs_ctx *ctx, s32 vol)
{
	if (vol < 0)
		vol = 0;
	else if (vol > 100)
		vol = 100;
	ctx->live.qbs_vol = vol;
}

/* Bit-exact QBS_Set_Mute @ 0xa0baf218 */
static inline void ct1105_qbs_set_mute(struct ct1105_qbs_ctx *ctx, int mute)
{
	mute &= 1;
	if (ctx->muted == mute)
		return;
	ctx->muted = mute;
	if (mute) {
		ctx->saved_vol = ctx->live.qbs_vol;
		ct1105_qbs_set_volume(ctx, 0);
	} else {
		ct1105_qbs_set_volume(ctx, ctx->saved_vol);
	}
}

/* Bit-exact QBS_Set_GenieMusic @ 0xa0bafdec */
static inline void ct1105_qbs_set_genie_music(struct ct1105_qbs_ctx *ctx, int enable)
{
	s32 thresh = (enable & 1) ? QBS_THRESH_GENIE : QBS_THRESH_TV;
	s32 band_attack = (enable & 1) ? QBS_ATTACK_GENIE_BAND : QBS_ATTACK_TV;
	int k, ch;

	ctx->live.genie_offset[0] = QBS_GENIE_VOL_OFFSET;
	ctx->live.genie_offset[1] = QBS_GENIE_VOL_OFFSET;

	for (k = 0; k < 2; ++k) {
		struct ct1105_qbs_inst *in = k ? &ctx->hdmi : &ctx->live.inst;

		for (ch = 0; ch < 2; ++ch) {
			in->comp_wf[ch].threshold = thresh;
			in->comp_tw[ch].threshold = thresh;
			in->comp_post[ch].threshold = thresh;
			in->comp_wf[ch].attack_coef = band_attack;
			in->comp_tw[ch].attack_coef = band_attack;
		}
	}
}

static inline void ct1105_qbs_fill_preset_defaults(struct ct_qbs_state *s)
{
	switch (s->mode) {
	case CT_QBS_MODE_BYPASS:
	case CT_QBS_MODE_STOCK_TV:
		s->bass_db_x2 = 0;
		s->treble_db_x2 = 0;
		s->vocal_db_x2 = 0;
		s->drc_strength = 50;
		break;
	case CT_QBS_MODE_STOCK_MUSIC:
		s->bass_db_x2 = 0;
		s->treble_db_x2 = 0;
		s->vocal_db_x2 = 0;
		s->drc_strength = 75;
		break;
	case CT_QBS_MODE_CLEAR_VOICE:
		s->bass_db_x2 = -4;  /* -2.0 dB WF */
		s->treble_db_x2 = 3; /* +1.5 dB TW */
		s->vocal_db_x2 = 7;  /* +3.5 dB @ 2.5 kHz */
		s->drc_strength = 55;
		break;
	case CT_QBS_MODE_DYNAMIC_BASS:
		s->bass_db_x2 = 6;   /* +3.0 dB WF (on top of +4.5 dB stock) */
		s->treble_db_x2 = 2; /* +1.0 dB TW */
		s->vocal_db_x2 = 0;
		s->drc_strength = 55;
		break;
	case CT_QBS_MODE_NIGHT_DRC:
		s->bass_db_x2 = -6;  /* -3.0 dB sub-bass neighbor friendly */
		s->treble_db_x2 = 0;
		s->vocal_db_x2 = 4;  /* +2.0 dB quiet dialogue intelligibility */
		s->drc_strength = 85;
		break;
	case CT_QBS_MODE_CUSTOM:
	default:
		break;
	}
}

static inline s32 ct1105_qbs_clamp_s32(s32 v, s32 lo, s32 hi)
{
	if (v < lo)
		return lo;
	if (v > hi)
		return hi;
	return v;
}

static inline void ct1105_qbs_apply_state(struct ct1105_qbs_ctx *ctx,
					  const struct ct_qbs_state *req)
{
	struct ct_qbs_state s = *req;

	if (s.mode >= CT_QBS_MODE_COUNT)
		s.mode = CT_QBS_MODE_STOCK_TV;
	s.bass_db_x2 = ct1105_qbs_clamp_s32(s.bass_db_x2, CT_QBS_TRIM_MIN, CT_QBS_TRIM_MAX);
	s.treble_db_x2 = ct1105_qbs_clamp_s32(s.treble_db_x2, CT_QBS_TRIM_MIN, CT_QBS_TRIM_MAX);
	s.vocal_db_x2 = ct1105_qbs_clamp_s32(s.vocal_db_x2, CT_QBS_TRIM_MIN, CT_QBS_TRIM_MAX);
	if (s.drc_strength > CT_QBS_DRC_MAX)
		s.drc_strength = CT_QBS_DRC_MAX;
	if (s.qbs_volume > CT_QBS_VOL_MAX)
		s.qbs_volume = CT_QBS_VOL_MAX;
	s.flags &= CT_QBS_FLAG_USER_MASK;
	s.version = CT_QBS_STOCK_VERSION;

	/* Stock presets pin their canonical parameters; CUSTOM uses explicit user values. */
	if (s.mode != CT_QBS_MODE_CUSTOM)
		ct1105_qbs_fill_preset_defaults(&s);

	/* Stock modes always preserve the 48 Hz sub-bass protection HPF. */
	if (s.mode == CT_QBS_MODE_STOCK_TV || s.mode == CT_QBS_MODE_STOCK_MUSIC)
		s.flags |= CT_QBS_FLAG_SUB_HPF;

	ctx->cfg = s;
	ctx->pending = true;
}

/* All changes take effect between input blocks under the existing PCM lock. */
static inline void ct1105_qbs_configure(struct ct1105_qbs_ctx *ctx)
{
	struct ct_qbs_state s = ctx->cfg;
	s32 bass_trim, treble_trim, thresh, band_attack;
	int enable_mode, k, ch;

	ctx->pending = false;
	if (s.mode == CT_QBS_MODE_BYPASS && ctx->live.cfg.mode != CT_QBS_MODE_BYPASS)
		ct1105_qbs_clear_filters(ctx, 0);
	if ((s.flags ^ ctx->live.cfg.flags) & CT_QBS_FLAG_STOCK_LATENCY) {
		ctx->live.latency_idx = 0;
		memset(ctx->live.latency_l, 0, sizeof(ctx->live.latency_l));
		memset(ctx->live.latency_r, 0, sizeof(ctx->live.latency_r));
	}
	if (s.mode != CT_QBS_MODE_CLEAR_VOICE)
		ctx->live.voice_reduction_q16 = 0;

	ctx->live.cfg = s;
	if (!ctx->muted)
		ct1105_qbs_set_volume(ctx, (s32)s.qbs_volume);
	else
		ctx->saved_vol = (s32)s.qbs_volume;

	bass_trim = ct1105_qbs_trim_q27[s.bass_db_x2 - CT_QBS_TRIM_MIN];
	treble_trim = ct1105_qbs_trim_q27[s.treble_db_x2 - CT_QBS_TRIM_MIN];
	ctx->live.pregain_wf_q27 = (s.bass_db_x2 == 0) ? QBS_PREGAIN_WF_STOCK :
			      ct1105_qbs_mul_q27(QBS_PREGAIN_WF_STOCK, bass_trim);
	ctx->live.pregain_tw_q27 = (s.treble_db_x2 == 0) ? QBS_PREGAIN_TW_STOCK :
			      ct1105_qbs_mul_q27(QBS_PREGAIN_TW_STOCK, treble_trim);

	memcpy(ctx->live.post_eq2_coefs, ct1105_adicoef_post_eq2, sizeof(ctx->live.post_eq2_coefs));
	memcpy(&ctx->live.post_eq2_coefs[15],
	       &ct1105_qbs_vocal_biquad[(s.vocal_db_x2 - CT_QBS_TRIM_MIN) * 5],
	       5 * sizeof(s32));

	if (s.mode == CT_QBS_MODE_STOCK_TV || s.mode == CT_QBS_MODE_STOCK_MUSIC) {
		ct1105_qbs_set_genie_music(ctx, s.mode == CT_QBS_MODE_STOCK_MUSIC);
		for (k = 0; k < 2; ++k) {
			struct ct1105_qbs_inst *in = k ? &ctx->hdmi : &ctx->live.inst;

			for (ch = 0; ch < 2; ++ch) {
				in->comp_wf[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
				in->comp_tw[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
				in->comp_post[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
			}
		}
		return;
	}

	ctx->live.genie_offset[0] = QBS_GENIE_VOL_OFFSET;
	ctx->live.genie_offset[1] = QBS_GENIE_VOL_OFFSET;
	enable_mode = (s.drc_strength == 0) ? 0 : QBS_COMP_ACTIVE_MODE;
	thresh = ct1105_qbs_drc_thresh_q27[s.drc_strength];
	band_attack = (s.drc_strength >= 65) ? QBS_ATTACK_GENIE_BAND : QBS_ATTACK_TV;

	for (k = 0; k < 2; ++k) {
		struct ct1105_qbs_inst *in = k ? &ctx->hdmi : &ctx->live.inst;

		for (ch = 0; ch < 2; ++ch) {
			in->comp_wf[ch].enable_mode = enable_mode;
			in->comp_tw[ch].enable_mode = enable_mode;
			in->comp_post[ch].enable_mode = enable_mode;
			in->comp_wf[ch].threshold = thresh;
			in->comp_tw[ch].threshold = thresh;
			in->comp_post[ch].threshold = thresh;
			in->comp_wf[ch].attack_coef = band_attack;
			in->comp_tw[ch].attack_coef = band_attack;
		}
	}
}

/* PCM prepare starts a new stream. Do not blend in a previous stream. */
static inline void ct1105_qbs_clear_instance(struct ct1105_qbs_ctx *ctx, int idx)
{
	if (idx == 0) {
		ctx->playing = false;
		ctx->last_nonzero = false;
		ctx->fade_left = 0;
		if (ctx->pending)
			ct1105_qbs_configure(ctx);
	}
	ct1105_qbs_clear_filters(ctx, idx);
}

/* Bit-exact ini_QBS @ 0xa0bb00fc */
static inline void ct1105_qbs_init(struct ct1105_qbs_ctx *ctx)
{
	struct ct_qbs_state def;
	int k, ch;

	memset(ctx, 0, sizeof(*ctx));
	ctx->initialized = true;
	ctx->sample_rate = 48000;
	ct1105_qbs_clear_instance(ctx, 0);
	ct1105_qbs_clear_instance(ctx, 1);
	ctx->muted = 0;
	ct1105_qbs_set_volume(ctx, 100);
	ctx->saved_vol = 100;
	ctx->live.pregain_wf_q27 = QBS_PREGAIN_WF_STOCK;
	ctx->live.pregain_tw_q27 = QBS_PREGAIN_TW_STOCK;
	memcpy(ctx->live.post_eq2_coefs, ct1105_adicoef_post_eq2, sizeof(ctx->live.post_eq2_coefs));

	for (k = 0; k < 2; ++k) {
		struct ct1105_qbs_inst *in = k ? &ctx->hdmi : &ctx->live.inst;

		for (ch = 0; ch < 2; ++ch) {
			ct1105_qbs_comp_set(&in->comp_wf[ch], QBS_COMP_DEFAULT_WIN,
					    QBS_COMP_DEFAULT_REL, QBS_COMP_ACTIVE_MODE);
			ct1105_qbs_comp_set(&in->comp_tw[ch], QBS_COMP_DEFAULT_WIN,
					    QBS_COMP_DEFAULT_REL, QBS_COMP_ACTIVE_MODE);
			ct1105_qbs_comp_set(&in->comp_post[ch], QBS_COMP_DEFAULT_WIN,
					    QBS_COMP_DEFAULT_REL, QBS_COMP_ACTIVE_MODE);
			in->comp_post[ch].attack_coef = QBS_ATTACK_TV;
		}
	}
	ct1105_qbs_set_genie_music(ctx, 0);

	memset(&def, 0, sizeof(def));
	def.mode = CT_QBS_MODE_STOCK_TV;
	def.drc_strength = 50;
	def.qbs_volume = 100;
	def.flags = CT_QBS_DEFAULT_FLAGS;
	def.version = CT_QBS_STOCK_VERSION;
	ctx->cfg = def;
	ctx->live.cfg = def;
}

/* The input EQ and crossover are identical for all modes with the same HPF. */
static inline void ct1105_qbs_split(struct ct1105_qbs_path *ctx,
				    struct ct1105_qbs_inst *in, int frames)
{
	s32 *l = in->work_l, *r = in->work_r;
	s32 *tl = in->work_tw_l, *tr = in->work_tw_r;

	if (ctx->cfg.flags & CT_QBS_FLAG_SUB_HPF)
		ct1105_qbs_biquad_pair(l, r, in->hpf_state[0], in->hpf_state[1],
				       ct1105_adicoef_pre_hpf, frames, 1);
	ct1105_qbs_biquad_pair(l, r, in->pre_eq1_state[0], in->pre_eq1_state[1],
			       ct1105_adicoef_pre_eq1, frames, 3);
	ct1105_qbs_biquad_pair(l, r, in->pre_eq_state[0], in->pre_eq_state[1],
			       ct1105_adicoef_pre_eq, frames, 9);

	/* adiFunc_Xover2 @ 0xa0baf108 */
	memcpy(tl, l, (size_t)frames * sizeof(s32));
	memcpy(tr, r, (size_t)frames * sizeof(s32));
	ct1105_qbs_biquad_pair(l, r, in->xover_lp_state[0], in->xover_lp_state[1],
			       ct1105_adicoef_crossover + 1, frames, 2);
	ct1105_qbs_biquad_pair(tl, tr, in->xover_hp_state[0], in->xover_hp_state[1],
			       ct1105_adicoef_crossover + 11, frames, 2);
	if (ct1105_adicoef_crossover[0] != QBS_ONE_Q27) {
		ct1105_qbs_fixed_gain(l, ct1105_adicoef_crossover[0], frames);
		ct1105_qbs_fixed_gain(r, ct1105_adicoef_crossover[0], frames);
	}
}

static inline void ct1105_qbs_finish(struct ct1105_qbs_path *ctx,
				     struct ct1105_qbs_inst *in, int frames)
{
	int ch;

	for (ch = 0; ch < 2; ++ch) {
		s32 *lo = ch ? in->work_r : in->work_l;
		s32 *hi = ch ? in->work_tw_r : in->work_tw_l;

		ct1105_qbs_fixed_gain(lo, ctx->pregain_wf_q27, frames);
		ct1105_qbs_fixed_gain(hi, ctx->pregain_tw_q27, frames);
		if (in == &ctx->inst) {
			s32 vol_q27 = ct1105_coef_qbs_vol[ctx->qbs_vol];

			ct1105_qbs_fixed_gain_slew_offset(lo, &ctx->slew_state[ch],
							  vol_q27, ctx->genie_offset[ch], frames);
			ct1105_qbs_fixed_gain_slew_offset(hi, &ctx->slew_state[ch + 2],
							  vol_q27, ctx->genie_offset[ch], frames);
		}
		ct1105_qbs_comp_run(lo, &in->comp_wf[ch], frames);
		ct1105_qbs_comp_run(hi, &in->comp_tw[ch], frames);
		ct1105_qbs_2x1_mixer(lo, hi, QBS_ONE_Q27, QBS_ONE_Q27, frames);
	}
	ct1105_qbs_biquad_pair(in->work_l, in->work_r, in->post_eq2_state[0],
			       in->post_eq2_state[1], ctx->post_eq2_coefs, frames, 4);
	for (ch = 0; ch < 2; ++ch)
		ct1105_qbs_comp_run(ch ? in->work_r : in->work_l, &in->comp_post[ch], frames);
}

static inline s16 ct1105_qbs_sat_s16(s32 v)
{
	if (v < -32768)
		return -32768;
	if (v > 32767)
		return 32767;
	return (s16)v;
}

/*
 * The extra speech EQ can overshoot before the stock compressor attacks.
 * Above 30000, map the stereo peak through a soft knee approaching 32500.
 * Both channels share one immediate gain reduction. Release by 1/1024
 * per frame (~21 ms at 48 kHz), rounding up so unity is reached exactly.
 * Inputs here are s32 >> 12, so absolute values and limit << 16 fit s32.
 */
static inline void ct1105_qbs_limit_voice(struct ct1105_qbs_path *ctx,
					  s32 *left, s32 *right)
{
	const s32 knee = 30000, room = 2500;
	const s32 unity = 1 << 16;
	s32 l = *left < 0 ? -*left : *left;
	s32 r = *right < 0 ? -*right : *right;
	s32 peak = l > r ? l : r;
	s32 reduction = ctx->voice_reduction_q16;

	reduction -= (reduction + 1023) >> 10;
	if (peak > knee) {
		s32 limit = knee + room - (room * room) / (room + peak - knee);
		s32 needed = unity - (limit << 16) / peak;

		if (needed > reduction)
			reduction = needed;
	}
	ctx->voice_reduction_q16 = reduction;
	if (reduction) {
		s32 gain = unity - reduction;

		*left = (s32)(((s64)*left * gain) / unity);
		*right = (s32)(((s64)*right * gain) / unity);
	}
}

static inline void ct1105_qbs_load_bands(struct ct1105_qbs_path *ctx, const s16 *src, int n)
{
	struct ct1105_qbs_inst *in = &ctx->inst;
	int i;

	for (i = 0; i < n; ++i) {
		in->work_l[i] = (s32)src[2 * i] * 4096;
		in->work_r[i] = (s32)src[2 * i + 1] * 4096;
	}
	ct1105_qbs_split(ctx, in, n);
}

static inline void ct1105_qbs_output(struct ct1105_qbs_path *ctx, s16 *dst_pcm, int n)
{
	struct ct1105_qbs_inst *in = &ctx->inst;
	bool invert_r = (ctx->cfg.flags & CT_QBS_FLAG_INVERT_R) != 0;
	bool use_latency = (ctx->cfg.flags & CT_QBS_FLAG_STOCK_LATENCY) != 0;
	s32 idx = ctx->latency_idx;
	int i;

	ct1105_qbs_finish(ctx, in, n);
	for (i = 0; i < n; ++i) {
		s32 raw_l = in->work_l[i] >> 12;
		s32 raw_r = in->work_r[i] >> 12;
		s16 out_l, out_r;

		if (invert_r)
			raw_r = -raw_r;
		if (ctx->cfg.mode == CT_QBS_MODE_CLEAR_VOICE)
			ct1105_qbs_limit_voice(ctx, &raw_l, &raw_r);
		out_l = ct1105_qbs_sat_s16(raw_l);
		out_r = ct1105_qbs_sat_s16(raw_r);

		if (use_latency) {
			s16 del_l = ctx->latency_l[idx];
			s16 del_r = ctx->latency_r[idx];

			ctx->latency_l[idx] = out_l;
			ctx->latency_r[idx] = out_r;
			idx++;
			if (idx > (QBS_LATENCY_FRAMES - 1))
				idx = 0;
			out_l = del_l;
			out_r = del_r;
		}
		dst_pcm[2 * i] = out_l;
		dst_pcm[2 * i + 1] = out_r;
	}

	if (use_latency)
		ctx->latency_idx = idx;
}

/* QBS_run_A accepts distinct or in-place buffers and never reads DMA output. */
static inline void ct1105_qbs_render(struct ct1105_qbs_path *ctx,
				     const s16 *src_pcm, s16 *dst_pcm,
				     int total_frames)
{
	if (ctx->cfg.mode == CT_QBS_MODE_BYPASS) {
		if (dst_pcm != src_pcm)
			memcpy(dst_pcm, src_pcm, (size_t)total_frames * 2U * sizeof(s16));
		return;
	}
	while (total_frames > 0) {
		int n = (total_frames > QBS_MAX_BLOCK_FRAMES) ?
			QBS_MAX_BLOCK_FRAMES : total_frames;

		ct1105_qbs_load_bands(ctx, src_pcm, n);
		ct1105_qbs_output(ctx, dst_pcm, n);
		src_pcm += 2 * n;
		dst_pcm += 2 * n;
		total_frames -= n;
	}
}

/* The two paths start from the same snapshot. Keep only the live front
 * end advancing until this fade ends. Changes cannot interrupt a fade.
 */
static inline void ct1105_qbs_render_pair(struct ct1105_qbs_ctx *ctx, const s16 *src, int n)
{
	struct ct1105_qbs_inst *to = &ctx->live.inst;
	struct ct1105_qbs_inst *from = &ctx->outgoing.inst;
	size_t len = (size_t)n * sizeof(s32);

	if (ctx->live.cfg.mode == CT_QBS_MODE_BYPASS ||
	    ctx->outgoing.cfg.mode == CT_QBS_MODE_BYPASS ||
	    ((ctx->live.cfg.flags ^ ctx->outgoing.cfg.flags) & CT_QBS_FLAG_SUB_HPF)) {
		ct1105_qbs_render(&ctx->outgoing, src, ctx->mix_from, n);
		ct1105_qbs_render(&ctx->live, src, ctx->mix_to, n);
		return;
	}

	ct1105_qbs_load_bands(&ctx->live, src, n);
	memcpy(from->work_l, to->work_l, len);
	memcpy(from->work_r, to->work_r, len);
	memcpy(from->work_tw_l, to->work_tw_l, len);
	memcpy(from->work_tw_r, to->work_tw_r, len);
	ct1105_qbs_output(&ctx->outgoing, ctx->mix_from, n);
	ct1105_qbs_output(&ctx->live, ctx->mix_to, n);
}

/*
 * When moving to stronger compression the band compressors need one
 * window to settle. Dropping the final threshold at the same instant
 * would measure the old peaks twice and keep both stages attenuated
 * long after the fade. Ramp down only the incoming final threshold.
 */
static inline void ct1105_qbs_fade_block(struct ct1105_qbs_ctx *ctx,
					 const s16 *src, int n)
{
	struct ct1105_qbs_comp *post = ctx->live.inst.comp_post;
	s32 target = post[0].threshold;
	s32 old = ctx->outgoing.inst.comp_post[0].threshold;
	int left = ctx->fade_left;

	if (ctx->live.cfg.flags & CT_QBS_FLAG_STOCK_LATENCY)
		left -= QBS_LATENCY_FRAMES;
	if (ctx->outgoing.cfg.mode != CT_QBS_MODE_BYPASS &&
	    ctx->live.cfg.mode != CT_QBS_MODE_BYPASS && old > target &&
	    left > QBS_EQ_FADE_FRAMES / 4 && post[0].enable_mode > 1) {
		int remaining = left - QBS_EQ_FADE_FRAMES / 4;

		if (remaining > QBS_EQ_FADE_FRAMES / 2)
			remaining = QBS_EQ_FADE_FRAMES / 2;
		post[0].threshold = target + (s64)(old - target) * remaining /
					     (QBS_EQ_FADE_FRAMES / 2);
		post[1].threshold = post[0].threshold;
	}
	ct1105_qbs_render_pair(ctx, src, n);
	post[0].threshold = target;
	post[1].threshold = target;
}

/*
 * Short bypass fade, t = frame / 156. Keep the endpoints flat but
 * spend less time near equal weights where opposite phases cancel.
 * Blend cubic and quintic smoothstep before rounding once to Q16.
 * The quintic weight 15/16 + t*(1-t)*(1-2*t)^2 stays in [15/16, 1].
 * It keeps a small cubic contribution at the ends and midpoint.
 * The final unity sample is handled by the unmixed path.
 */
static const u16 ct1105_qbs_raw_weight[QBS_FADE_FRAMES] = {
	    0,     1,     3,     8,    15,    27,    43,    64,    91,   125,
	  167,   216,   275,   342,   420,   509,   609,   720,   844,   980,
	 1130,  1294,  1471,  1663,  1870,  2091,  2328,  2580,  2848,  3131,
	 3431,  3746,  4077,  4424,  4787,  5166,  5560,  5971,  6397,  6838,
	 7295,  7766,  8253,  8754,  9270,  9800, 10343, 10900, 11471, 12054,
	12649, 13257, 13877, 14508, 15150, 15803, 16466, 17138, 17821, 18512,
	19212, 19920, 20635, 21358, 22088, 22824, 23566, 24314, 25066, 25823,
	26584, 27349, 28117, 28888, 29662, 30437, 31213, 31990, 32768, 33546,
	34323, 35099, 35874, 36648, 37419, 38187, 38952, 39713, 40470, 41222,
	41970, 42712, 43448, 44178, 44901, 45616, 46324, 47024, 47715, 48398,
	49070, 49733, 50386, 51028, 51659, 52279, 52887, 53482, 54065, 54636,
	55193, 55736, 56266, 56782, 57283, 57770, 58241, 58698, 59139, 59565,
	59976, 60370, 60749, 61112, 61459, 61790, 62105, 62405, 62688, 62956,
	63208, 63445, 63666, 63873, 64065, 64242, 64406, 64556, 64692, 64816,
	64927, 65027, 65116, 65194, 65261, 65320, 65369, 65411, 65445, 65472,
	65493, 65509, 65521, 65528, 65533, 65535,
};

/* Preset-to-preset changes retain the original cubic smoothstep. */
static inline s32 ct1105_qbs_weight(int left, bool raw)
{
	int n = QBS_EQ_FADE_FRAMES;
	int t = n - left;
	s64 cube = (s64)n * n * n;

	if (raw) {
		if (left <= 0)
			return 65536;
		return left >= QBS_FADE_FRAMES ? 0 : ct1105_qbs_raw_weight[QBS_FADE_FRAMES - left];
	}
	if (t <= 0)
		return 0;
	return ((s64)t * t * (3 * n - 2 * t) * 65536 + cube / 2) / cube;
}

static inline s16 ct1105_qbs_mix(s16 from, s16 to, s32 weight)
{
	return (s16)(from + (((s64)(to - from) * weight + 32768) >> 16));
}

/* Floor square root for positive, bounded sums of 300 squared S16 samples.
 * Only used at segment boundaries. No floating point in the audio path.
 */
static inline s32 ct1105_qbs_root(u64 value)
{
	u64 bit = 1ULL << 38;
	u64 root = 0;

	for (; bit; bit >>= 2) {
		if (value >= root + bit) {
			value -= root + bit;
			root = (root >> 1) + bit;
		} else {
			root >>= 1;
		}
	}
	return (s32)root;
}

#define QBS_BLEND_ONE 16384

/*
 * Q14 progress and headroom at the eight boundaries of the bass fade.
 * Tune progress and attenuation together for phase cancellation. The
 * incoming filter needs more early headroom while its state settles.
 * Both channels share the schedule, independent of preset and input.
 */
struct ct1105_qbs_knot {
	u16 progress;
	u16 margin;
};

static const struct ct1105_qbs_knot ct1105_qbs_arc_knots[2][8] = {
	{ /* QBS to bypass */
		{ 0, 0 }, { 2712, 624 }, { 4896, 336 }, { 7064, 352 },
		{ 9112, 392 }, { 11400, 304 }, { 13480, 472 }, { QBS_BLEND_ONE, 0 },
	},
	/* Bypass to QBS. Reserve extra headroom at the second boundary. */
	{
		{ 0, 0 }, { 2194, 495 }, { 4130, 1162 }, { 6345, 367 },
		{ 8712, 698 }, { 10779, 383 }, { 12480, 650 }, { QBS_BLEND_ONE, 0 },
	},
};

/*
 * A line between two out-of-phase signals can run close to zero. For
 * slowly varying PCM, take a circular arc between unit-energy signals
 * instead. Evaluate its rational quadratic Bezier weights once per
 * segment, using only the completed segment's norms and dot product.
 * Each side uses its own level. Limit extrapolation near silence and
 * opposite polarity. Keep a small margin at the middle of the arc.
 */
static inline void ct1105_qbs_arc(struct ct1105_qbs_blend *b, int end, bool entering)
{
	const struct ct1105_qbs_knot *knot = &ct1105_qbs_arc_knots[entering][end / QBS_PROBE_FRAMES];
	const s32 one = QBS_BLEND_ONE;
	s32 a = ct1105_qbs_root(b->xx);
	s32 d = ct1105_qbs_root(b->yy);
	s32 v = knot->progress;
	s32 u = one - v;
	s32 uv = u * v >> 14;
	s32 c2, c, common, norm, level;
	s32 x, y;

	b->from = b->next_from;
	b->to = b->next_to;
	if (end == QBS_BASS_FADE_FRAMES || a < 128 || d < 128) {
		x = u;
		y = v;
	} else {
		/* cos(angle / 2)^2 = (1 + correlation) / 2. */
		c2 = one / 2 + b->xy * (one / 2) / ((s64)a * d);
		c = ct1105_qbs_root(ct1105_qbs_clamp_s32(c2, one / 8, one) * one);
		common = uv * one / c;
		norm = one - ((2 * uv * (one - c)) >> 14);
		level = (one - knot->margin) * one / norm;
		x = (((u * u >> 14) + common) * level) >> 14;
		y = (((v * v >> 14) + common) * level) >> 14;
		x = (s64)x * (u + (s64)v * d / a) >> 14;
		y = (s64)y * (v + (s64)u * a / d) >> 14;
	}
	b->next_from = ct1105_qbs_clamp_s32(x, 0, 3 * one);
	b->next_to = ct1105_qbs_clamp_s32(y, 0, 3 * one);
	b->xx = b->xy = b->yy = 0;
}

/* Interpolate endpoint gains. Smooth rounding noise in the compensated
 * section with a four-sample mean. Taper it out at both edges over 4 ms.
 */
static inline s16 ct1105_qbs_bass_sample(struct ct1105_qbs_blend *b,
					 s32 x, s32 y, int pos, int left)
{
	const int n = QBS_PROBE_FRAMES;
	int k = pos % n;
	int edge = pos < left ? pos : left;
	int ramp = 120 - edge;
	/* Ease the first and last 2.5 ms with a zero endpoint slope.
	 * Keep six fractional bits in the time offset and eight in the PCM.
	 */
	int bias = ramp > 0 ? 64 * edge * ramp * ramp / (120 * 120) : 0;
	int dk = left < pos ? bias : -bias;
	s32 g = b->from * (n - k) + b->next_from * k + (b->next_from - b->from) * dk / 64;
	s32 h = b->to * (n - k) + b->next_to * k + (b->next_to - b->to) * dk / 64;
	s32 z = ((s64)g * x + (s64)h * y) / (n * (QBS_BLEND_ONE / 256));
	s32 filtered, peak;

	if (!pos)
		b->last = b->older = b->oldest = x * 256;
	if (edge > 192)
		edge = 192;
	filtered = (z + (s64)(b->oldest + b->older + b->last - 3 * z) * edge / 768 + 128) >> 8;
	b->oldest = b->older;
	b->older = b->last;
	b->last = z;

	/* An unexpected loud transient may invalidate the previous power
	 * estimate. Keep a soft knee above the larger endpoint sample.
	 */
	peak = filtered < 0 ? -filtered : filtered;
	if (peak > 30000) {
		s32 limit = ct1105_qbs_clamp_s32(x < 0 ? -x : x, 30000, 32767);
		s32 room;

		limit = ct1105_qbs_clamp_s32(y < 0 ? -y : y, limit, 32767);
		if (peak > limit) {
			room = 32767 - limit;
			peak = limit + room * (peak - limit) / (room + peak - limit);
			filtered = filtered < 0 ? -peak : peak;
		}
	}
	return ct1105_qbs_sat_s16(filtered);
}

/* Use the last 6.25 ms of filter warmup (or the start of the outgoing
 * path) to measure PCM roughness, with identical timing on both channels.
 * Continue on the short fade for ordinary content.
 */
static inline void ct1105_qbs_raw_frame(struct ct1105_qbs_ctx *ctx,
					const s16 *x, const s16 *y, s16 *dst)
{
	struct ct1105_qbs_raw *r = &ctx->raw;
	bool entering = ctx->live.cfg.mode != CT_QBS_MODE_BYPASS;
	int left = ctx->fade_left;
	int pos = QBS_BASS_FADE_FRAMES - left;
	int probe = left - QBS_FADE_FRAMES;
	bool collect = !r->bass && probe > 0 && probe <= QBS_PROBE_FRAMES;
	int ch;

	/* Near opposite polarity there is no stable short arc. Start a
	 * short fade as the paths converge. Require a fresh approach,
	 * and bound the wait to one probe without reading ahead.
	 */
	if (r->wait) {
		int c = r->crossing;
		int d = (int)x[c] - y[c];
		int delta = d - r->prev_diff;
		bool approaching = (s64)d * delta < 0 &&
			(d < 0 ? -d : d) <= 125 * (delta < 0 ? -delta : delta);

		r->prev_diff = d;
		if (!approaching)
			r->armed = true;
		if (r->armed && approaching)
			r->wait = 0;
		else {
			--r->wait;
			dst[0] = x[0];
			dst[1] = x[1];
			return;
		}
	}
	for (ch = 0; ch < 2; ++ch) {
		struct ct1105_qbs_blend *b = &r->band[ch];
		s32 a = x[ch], d = y[ch];

		if (collect || r->bass) {
			b->xx += a * a;
			b->yy += d * d;
			b->xy += a * d;
		}
		if (collect) {
			s32 sample = entering ? a : d;
			s32 delta = sample - b->last;

			if (probe < QBS_PROBE_FRAMES)
				r->changes += (s64)delta * delta;
			r->power += sample * sample;
			b->last = sample;
		}
		if (r->bass)
			dst[ch] = ct1105_qbs_bass_sample(b, a, d, pos, left);
		else if (probe > 0)
			dst[ch] = a;
		else
			dst[ch] = ct1105_qbs_mix(a, d, ct1105_qbs_weight(left, true));
	}
	--ctx->fade_left;
	if (collect && probe == 1 && r->changes * 1024 < r->power) {
		for (ch = 0; ch < 2; ++ch) {
			struct ct1105_qbs_blend *b = &r->band[ch];
			s64 norm = (s64)ct1105_qbs_root(b->xx) * ct1105_qbs_root(b->yy);

			if (b->xy * 8 < -7 * norm) {
				r->wait = QBS_PROBE_FRAMES;
				r->crossing = ch;
				r->prev_diff = (int)x[ch] - y[ch];
				return;
			}
		}
		r->bass = true;
		ctx->fade_left = QBS_BASS_FADE_FRAMES;
		for (ch = 0; ch < 2; ++ch)
			r->band[ch].next_from = QBS_BLEND_ONE;
	}
	if (r->bass && ctx->fade_left && ctx->fade_left % QBS_PROBE_FRAMES == 0) {
		int end = QBS_BASS_FADE_FRAMES - ctx->fade_left + QBS_PROBE_FRAMES;

		for (ch = 0; ch < 2; ++ch)
			ct1105_qbs_arc(&r->band[ch], end, entering);
	}
}

/*
 * Both paths consume the same new PCM. Only the outgoing path can see
 * pre-bypass filter history. Coalesce requests until the fade completes
 * so at most two paths run, even when the user cycles modes rapidly.
 */
static inline void ct1105_qbs_begin_change(struct ct1105_qbs_ctx *ctx,
					   bool silent)
{
	if (!memcmp(&ctx->cfg, &ctx->live.cfg, sizeof(ctx->cfg))) {
		ctx->pending = false;
		return;
	}
	if (ctx->playing && !silent &&
	    (ctx->live.cfg.mode != CT_QBS_MODE_BYPASS ||
	     ctx->cfg.mode != CT_QBS_MODE_BYPASS)) {
		if (ctx->live.cfg.mode == CT_QBS_MODE_BYPASS)
			ctx->outgoing.cfg = ctx->live.cfg;
		else
			ctx->outgoing = ctx->live;
		if (ctx->cfg.mode == CT_QBS_MODE_BYPASS ||
		    ctx->live.cfg.mode == CT_QBS_MODE_BYPASS)
			memset(&ctx->raw, 0, sizeof(ctx->raw));
		if (ctx->cfg.mode == CT_QBS_MODE_BYPASS)
			ctx->fade_left = QBS_PROBE_FRAMES + QBS_FADE_FRAMES;
		else {
			ctx->fade_left = ctx->live.cfg.mode == CT_QBS_MODE_BYPASS ?
				QBS_WARMUP_FRAMES + QBS_FADE_FRAMES : QBS_EQ_FADE_FRAMES;
			if (ctx->cfg.flags & CT_QBS_FLAG_STOCK_LATENCY)
				ctx->fade_left += QBS_LATENCY_FRAMES;
		}
	}
	ct1105_qbs_configure(ctx);
	if (ctx->fade_left && ctx->outgoing.cfg.mode == CT_QBS_MODE_BYPASS) {
		/*
		 * An already running stream needs no cold-start attenuation.
		 * Begin at unity gain, with fresh filters and delay lines.
		 * Keep the normal gain slew and compressor attack active.
		 */
		int ch;

		for (ch = 0; ch < 2; ++ch) {
			ctx->live.inst.comp_wf[ch].env_gain = QBS_ONE_Q27;
			ctx->live.inst.comp_tw[ch].env_gain = QBS_ONE_Q27;
			ctx->live.inst.comp_post[ch].env_gain = QBS_ONE_Q27;
		}
	}
}

static inline void ct1105_qbs_process_frames(struct ct1105_qbs_ctx *ctx,
					     const s16 *src, s16 *dst, int frames,
					     const s16 *next_frame)
{
	bool audible, last;

	if (!ctx->initialized)
		ct1105_qbs_init(ctx);
	if (frames <= 0)
		return;

	/* Capture the tail before rendering, since src and dst can alias. */
	last = src[2 * frames - 2] || src[2 * frames - 1];
	audible = last;
	if (frames > 1)
		audible |= src[2 * frames - 4] || src[2 * frames - 3];
	else
		audible |= ctx->last_nonzero;

	if (!ctx->playing && !ctx->pending && !ctx->fade_left)
		ctx->live.cfg = ctx->cfg;
	while (frames > 0) {
		int n = frames > QBS_MAX_BLOCK_FRAMES ? QBS_MAX_BLOCK_FRAMES : frames;
		int i, count;

		if (ctx->pending || ctx->fade_left) {
			/*
			 * A ring split can leave one frame in this chunk. Check
			 * the next committed frame to distinguish a zero crossing
			 * from digital silence. Never read past the ALSA producer.
			 */
			const s16 *next = n >= 2 ? src + 2 : next_frame;
			bool silent = !(src[0] | src[1]) &&
				(next ? !(next[0] | next[1]) : !ctx->last_nonzero);

			if (silent && ctx->fade_left &&
			    (ctx->cfg.mode == CT_QBS_MODE_BYPASS ||
			     ctx->live.cfg.mode == CT_QBS_MODE_BYPASS ||
			     ctx->outgoing.cfg.mode == CT_QBS_MODE_BYPASS))
				ctx->fade_left = 0;
			if (ctx->pending && !ctx->fade_left)
				ct1105_qbs_begin_change(ctx, silent);
		}
		if (!ctx->fade_left) {
			ct1105_qbs_render(&ctx->live, src, dst, frames);
			break;
		}

		ct1105_qbs_fade_block(ctx, src, n);
		if (ctx->live.cfg.mode == CT_QBS_MODE_BYPASS ||
		    ctx->outgoing.cfg.mode == CT_QBS_MODE_BYPASS) {
			for (count = 0; count < n && ctx->fade_left; ++count) {
				int j = count * 2;

				ct1105_qbs_raw_frame(ctx, ctx->mix_from + j,
						      ctx->mix_to + j, dst + j);
			}
		} else {
			count = n < ctx->fade_left ? n : ctx->fade_left;
			for (i = 0; i < count; ++i) {
				s32 w = ct1105_qbs_weight(ctx->fade_left - i, false);
				int j = 2 * i;

				dst[j] = ct1105_qbs_mix(ctx->mix_from[j], ctx->mix_to[j], w);
				dst[j + 1] = ct1105_qbs_mix(ctx->mix_from[j + 1], ctx->mix_to[j + 1], w);
			}
			ctx->fade_left -= count;
		}
		if (n > count)
			memcpy(dst + 2 * count, ctx->mix_to + 2 * count,
			       (size_t)(n - count) * 2 * sizeof(*dst));
		src += 2 * n;
		dst += 2 * n;
		frames -= n;
	}
	ctx->playing = audible;
	ctx->last_nonzero = last;
}

static inline void ct1105_qbs_process_s16_to(struct ct1105_qbs_ctx *ctx,
					     const s16 *src, s16 *dst, int frames)
{
	ct1105_qbs_process_frames(ctx, src, dst, frames, NULL);
}

static inline void ct1105_qbs_process_s16(struct ct1105_qbs_ctx *ctx,
					  s16 *pcm, int total_frames)
{
	ct1105_qbs_process_s16_to(ctx, pcm, pcm, total_frames);
}

/* Bit-exact QBS_run_B @ 0xa0bb03f4 (Secondary / HDMI AOP 4 path) */
static inline void ct1105_qbs_process_run_b_s16(struct ct1105_qbs_ctx *ctx,
						s16 *pcm, int total_frames)
{
	struct ct1105_qbs_inst *in;

	if (!ctx->initialized)
		ct1105_qbs_init(ctx);
	if (total_frames <= 0)
		return;

	if (ctx->pending && !ctx->fade_left && !ctx->playing)
		ct1105_qbs_configure(ctx);
	in = &ctx->hdmi;
	while (total_frames > 0) {
		int n = (total_frames > QBS_MAX_BLOCK_FRAMES) ?
			QBS_MAX_BLOCK_FRAMES : total_frames;
		int i;

		for (i = 0; i < n; ++i) {
			in->work_l[i] = ct1105_qbs_mul_q27((s32)pcm[2 * i] << 12,
							   QBS_RUN_B_INPUT_SCALE);
			in->work_r[i] = ct1105_qbs_mul_q27((s32)pcm[2 * i + 1] << 12,
							   QBS_RUN_B_INPUT_SCALE);
		}

		ct1105_qbs_split(&ctx->live, in, n);
		ct1105_qbs_finish(&ctx->live, in, n);

		for (i = 0; i < n; ++i) {
			pcm[2 * i] = ct1105_qbs_sat_s16(in->work_l[i] >> 12);
			pcm[2 * i + 1] = ct1105_qbs_sat_s16(in->work_r[i] >> 12);
		}

		pcm += 2 * n;
		total_frames -= n;
	}
}

#endif /* CT1105_QBS_DSP_H */
