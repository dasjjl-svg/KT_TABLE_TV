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
#define QBS_COMP_BUF_LEN		2656
#define QBS_COMP_DEFAULT_WIN		384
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

struct ct1105_qbs_ctx {
	bool initialized;
	s32 sample_rate;
	s32 muted;
	s32 qbs_vol;
	s32 saved_vol;
	s32 genie_offset[2];
	s32 slew_state[4]; /* [0]=L_WF, [1]=R_WF, [2]=L_TW, [3]=R_TW */
	s32 pregain_wf_q27;
	s32 pregain_tw_q27;
	s32 post_eq2_coefs[20];
	s32 latency_idx;
	s16 latency_l[QBS_LATENCY_FRAMES];
	s16 latency_r[QBS_LATENCY_FRAMES];
	struct ct1105_qbs_inst inst[2];
	struct ct_qbs_state cfg;
};

/* Matches ARMv7: lsr lo, lo, #27 ; orr res, lo, hi, lsl #5 */
static inline s32 ct1105_qbs_shr27_s64(s64 v)
{
	u64 u = (u64)v;
	u32 lo = (u32)u;
	u32 hi = (u32)(u >> 32);

	return (s32)((lo >> 27) | (hi << 5));
}

static inline s32 ct1105_qbs_mul_q27(s32 a, s32 b)
{
	return ct1105_qbs_shr27_s64((s64)a * (s64)b);
}

/* Bit-exact QBS_Biquad @ 0xa0baee4c */
static inline void ct1105_qbs_biquad(s32 *buf, s32 *state, const s32 *coef,
				     int frames, int num_stages)
{
	int s, i;

	if (num_stages <= 0)
		return;

	for (s = 0; s < num_stages; ++s, state += 4, coef += 5) {
		s32 x1 = state[0];
		s32 x2 = state[1];
		s32 y1 = state[2];
		s32 y2 = state[3];
		s32 b0 = coef[0];
		s32 b1 = coef[1];
		s32 b2 = coef[2];
		s32 a1 = coef[3];
		s32 a2 = coef[4];

		if (frames > 0) {
			for (i = 0; i < frames; ++i) {
				s32 x0 = buf[i];
				s64 acc = (s64)x0 * (s64)b0;

				acc += (s64)b1 * (s64)x1;
				acc += (s64)b2 * (s64)x2;
				acc += (s64)a1 * (s64)y1;
				acc += (s64)a2 * (s64)y2;
				y2 = y1;
				x2 = x1;
				y1 = ct1105_qbs_shr27_s64(acc);
				x1 = x0;
				buf[i] = y1;
			}
		}
		state[0] = x1;
		state[1] = x2;
		state[2] = y1;
		state[3] = y2;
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

/* Bit-exact adiFunc_Xover2 @ 0xa0baf108 */
static inline void ct1105_qbs_xover2(s32 *wf_buf, s32 *tw_buf,
				     s32 *lp_state, s32 *hp_state,
				     const s32 *xover_coef, int frames)
{
	s32 gain = xover_coef[0];

	if (frames > 0)
		memcpy(tw_buf, wf_buf, (size_t)frames * sizeof(s32));

	ct1105_qbs_biquad(wf_buf, lp_state, &xover_coef[1], frames, 2);
	ct1105_qbs_biquad(tw_buf, hp_state, &xover_coef[11], frames, 2);

	if (frames > 0 && gain != QBS_ONE_Q27)
		ct1105_qbs_fixed_gain(wf_buf, gain, frames);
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
	s32 idx = ctx->latency_idx;
	int i;

	if (frames <= 0)
		return;

	for (i = 0; i < frames; ++i) {
		s16 in_l = pcm[2 * i];
		s16 in_r = pcm[2 * i + 1];
		s16 out_l = ctx->latency_l[idx];
		s16 out_r = ctx->latency_r[idx];

		ctx->latency_l[idx] = in_l;
		ctx->latency_r[idx] = in_r;
		idx++;
		if (idx > (QBS_LATENCY_FRAMES - 1))
			idx = 0;
		pcm[2 * i] = out_l;
		pcm[2 * i + 1] = out_r;
	}
	ctx->latency_idx = idx;
}

/* Bit-exact QBS_Clear @ 0xa0baf6a4 */
static inline void ct1105_qbs_clear_instance(struct ct1105_qbs_ctx *ctx, int idx)
{
	struct ct1105_qbs_inst *in = &ctx->inst[idx & 1];
	int ch;

	memset(ctx->slew_state, 0, sizeof(ctx->slew_state));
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
	ctx->latency_idx = 0;
	memset(ctx->latency_l, 0, sizeof(ctx->latency_l));
	memset(ctx->latency_r, 0, sizeof(ctx->latency_r));
}

static inline void ct1105_qbs_set_volume(struct ct1105_qbs_ctx *ctx, s32 vol)
{
	if (vol < 0)
		vol = 0;
	else if (vol > 100)
		vol = 100;
	ctx->qbs_vol = vol;
}

/* Bit-exact QBS_Set_Mute @ 0xa0baf218 */
static inline void ct1105_qbs_set_mute(struct ct1105_qbs_ctx *ctx, int mute)
{
	mute &= 1;
	if (ctx->muted == mute)
		return;
	ctx->muted = mute;
	if (mute) {
		ctx->saved_vol = ctx->qbs_vol;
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

	ctx->genie_offset[0] = QBS_GENIE_VOL_OFFSET;
	ctx->genie_offset[1] = QBS_GENIE_VOL_OFFSET;

	for (k = 0; k < 2; ++k) {
		struct ct1105_qbs_inst *in = &ctx->inst[k];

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
	s32 bass_trim, treble_trim, thresh, band_attack;
	int enable_mode, k, ch;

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
	if (!ctx->muted)
		ct1105_qbs_set_volume(ctx, (s32)s.qbs_volume);
	else
		ctx->saved_vol = (s32)s.qbs_volume;

	bass_trim = ct1105_qbs_trim_q27[s.bass_db_x2 - CT_QBS_TRIM_MIN];
	treble_trim = ct1105_qbs_trim_q27[s.treble_db_x2 - CT_QBS_TRIM_MIN];
	ctx->pregain_wf_q27 = (s.bass_db_x2 == 0) ? QBS_PREGAIN_WF_STOCK :
			      ct1105_qbs_mul_q27(QBS_PREGAIN_WF_STOCK, bass_trim);
	ctx->pregain_tw_q27 = (s.treble_db_x2 == 0) ? QBS_PREGAIN_TW_STOCK :
			      ct1105_qbs_mul_q27(QBS_PREGAIN_TW_STOCK, treble_trim);

	memcpy(ctx->post_eq2_coefs, ct1105_adicoef_post_eq2, sizeof(ctx->post_eq2_coefs));
	memcpy(&ctx->post_eq2_coefs[15],
	       &ct1105_qbs_vocal_biquad[(s.vocal_db_x2 - CT_QBS_TRIM_MIN) * 5],
	       5 * sizeof(s32));

	if (s.mode == CT_QBS_MODE_STOCK_TV) {
		ct1105_qbs_set_genie_music(ctx, 0);
		for (k = 0; k < 2; ++k)
			for (ch = 0; ch < 2; ++ch) {
				ctx->inst[k].comp_wf[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
				ctx->inst[k].comp_tw[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
				ctx->inst[k].comp_post[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
			}
		return;
	}
	if (s.mode == CT_QBS_MODE_STOCK_MUSIC) {
		ct1105_qbs_set_genie_music(ctx, 1);
		for (k = 0; k < 2; ++k)
			for (ch = 0; ch < 2; ++ch) {
				ctx->inst[k].comp_wf[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
				ctx->inst[k].comp_tw[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
				ctx->inst[k].comp_post[ch].enable_mode = QBS_COMP_ACTIVE_MODE;
			}
		return;
	}

	ctx->genie_offset[0] = QBS_GENIE_VOL_OFFSET;
	ctx->genie_offset[1] = QBS_GENIE_VOL_OFFSET;
	enable_mode = (s.drc_strength == 0) ? 0 : QBS_COMP_ACTIVE_MODE;
	thresh = ct1105_qbs_drc_thresh_q27[s.drc_strength];
	band_attack = (s.drc_strength >= 65) ? QBS_ATTACK_GENIE_BAND : QBS_ATTACK_TV;

	for (k = 0; k < 2; ++k) {
		struct ct1105_qbs_inst *in = &ctx->inst[k];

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
	ctx->pregain_wf_q27 = QBS_PREGAIN_WF_STOCK;
	ctx->pregain_tw_q27 = QBS_PREGAIN_TW_STOCK;
	memcpy(ctx->post_eq2_coefs, ct1105_adicoef_post_eq2, sizeof(ctx->post_eq2_coefs));

	for (k = 0; k < 2; ++k) {
		struct ct1105_qbs_inst *in = &ctx->inst[k];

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
}

/* Bit-exact QBS_Run @ 0xa0baf950 (frames <= QBS_MAX_BLOCK_FRAMES) */
static inline void ct1105_qbs_run_core(struct ct1105_qbs_ctx *ctx, int frames, int inst_idx)
{
	struct ct1105_qbs_inst *in = &ctx->inst[inst_idx & 1];
	bool use_sub_hpf = (ctx->cfg.flags & CT_QBS_FLAG_SUB_HPF) != 0;
	s32 *l = in->work_l;
	s32 *r = in->work_r;
	s32 *tw_l = in->work_tw_l;
	s32 *tw_r = in->work_tw_r;

	/* Left channel */
	if (use_sub_hpf)
		ct1105_qbs_biquad(l, in->hpf_state[0], ct1105_adicoef_pre_hpf, frames, 1);
	ct1105_qbs_biquad(l, in->pre_eq1_state[0], ct1105_adicoef_pre_eq1, frames, 3);
	ct1105_qbs_biquad(l, in->pre_eq_state[0], ct1105_adicoef_pre_eq, frames, 9);
	ct1105_qbs_xover2(l, tw_l, in->xover_lp_state[0], in->xover_hp_state[0],
			  ct1105_adicoef_crossover, frames);
	ct1105_qbs_fixed_gain(l, ctx->pregain_wf_q27, frames);
	ct1105_qbs_fixed_gain(tw_l, ctx->pregain_tw_q27, frames);
	if (inst_idx == 0) {
		s32 vol_q27 = ct1105_coef_qbs_vol[ctx->qbs_vol];

		ct1105_qbs_fixed_gain_slew_offset(l, &ctx->slew_state[0],
						  vol_q27, ctx->genie_offset[0], frames);
		ct1105_qbs_fixed_gain_slew_offset(tw_l, &ctx->slew_state[2],
						  vol_q27, ctx->genie_offset[0], frames);
	}
	ct1105_qbs_comp_run(l, &in->comp_wf[0], frames);
	ct1105_qbs_comp_run(tw_l, &in->comp_tw[0], frames);
	ct1105_qbs_2x1_mixer(l, tw_l, QBS_ONE_Q27, QBS_ONE_Q27, frames);
	ct1105_qbs_biquad(l, in->post_eq2_state[0], ctx->post_eq2_coefs, frames, 4);
	ct1105_qbs_comp_run(l, &in->comp_post[0], frames);

	/* Right channel */
	if (use_sub_hpf)
		ct1105_qbs_biquad(r, in->hpf_state[1], ct1105_adicoef_pre_hpf, frames, 1);
	ct1105_qbs_biquad(r, in->pre_eq1_state[1], ct1105_adicoef_pre_eq1, frames, 3);
	ct1105_qbs_biquad(r, in->pre_eq_state[1], ct1105_adicoef_pre_eq, frames, 9);
	ct1105_qbs_xover2(r, tw_r, in->xover_lp_state[1], in->xover_hp_state[1],
			  ct1105_adicoef_crossover, frames);
	ct1105_qbs_fixed_gain(r, ctx->pregain_wf_q27, frames);
	ct1105_qbs_fixed_gain(tw_r, ctx->pregain_tw_q27, frames);
	if (inst_idx == 0) {
		s32 vol_q27 = ct1105_coef_qbs_vol[ctx->qbs_vol];

		ct1105_qbs_fixed_gain_slew_offset(r, &ctx->slew_state[1],
						  vol_q27, ctx->genie_offset[1], frames);
		ct1105_qbs_fixed_gain_slew_offset(tw_r, &ctx->slew_state[3],
						  vol_q27, ctx->genie_offset[1], frames);
	}
	ct1105_qbs_comp_run(r, &in->comp_wf[1], frames);
	ct1105_qbs_comp_run(tw_r, &in->comp_tw[1], frames);
	ct1105_qbs_2x1_mixer(r, tw_r, QBS_ONE_Q27, QBS_ONE_Q27, frames);
	ct1105_qbs_biquad(r, in->post_eq2_state[1], ctx->post_eq2_coefs, frames, 4);
	ct1105_qbs_comp_run(r, &in->comp_post[1], frames);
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
 * Bit-exact QBS_run_A @ 0xa0bb02e0 (ADAC / Built-in Speaker path), chunked
 * safely into <= 256-frame blocks for arbitrary ALSA DMA period sizes.
 * Supports distinct src_pcm / dst_pcm (or in-place src_pcm == dst_pcm) so
 * callers writing into non-cacheable DMA rings never read back from dst_pcm.
 */
static inline void ct1105_qbs_process_s16_to(struct ct1105_qbs_ctx *ctx,
					     const s16 *src_pcm, s16 *dst_pcm,
					     int total_frames)
{
	struct ct1105_qbs_inst *in;
	bool invert_r, use_latency;

	if (!ctx->initialized)
		ct1105_qbs_init(ctx);
	if (total_frames <= 0)
		return;
	if (ctx->cfg.mode == CT_QBS_MODE_BYPASS) {
		if (dst_pcm != src_pcm)
			memcpy(dst_pcm, src_pcm,
			       (size_t)total_frames * 2U * sizeof(s16));
		return;
	}

	in = &ctx->inst[0];
	invert_r = (ctx->cfg.flags & CT_QBS_FLAG_INVERT_R) != 0;
	use_latency = (ctx->cfg.flags & CT_QBS_FLAG_STOCK_LATENCY) != 0;

	while (total_frames > 0) {
		int n = (total_frames > QBS_MAX_BLOCK_FRAMES) ?
			QBS_MAX_BLOCK_FRAMES : total_frames;
		s32 idx = ctx->latency_idx;
		int i;

		for (i = 0; i < n; ++i) {
			in->work_l[i] = (s32)src_pcm[2 * i] << 12;
			in->work_r[i] = (s32)src_pcm[2 * i + 1] << 12;
		}

		ct1105_qbs_run_core(ctx, n, 0);

		for (i = 0; i < n; ++i) {
			s32 raw_l = in->work_l[i] >> 12;
			s32 raw_r = in->work_r[i] >> 12;
			s16 out_l, out_r;

			if (invert_r)
				raw_r = -raw_r;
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

		src_pcm += 2 * n;
		dst_pcm += 2 * n;
		total_frames -= n;
	}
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

	in = &ctx->inst[1];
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

		ct1105_qbs_run_core(ctx, n, 1);

		for (i = 0; i < n; ++i) {
			pcm[2 * i] = ct1105_qbs_sat_s16(in->work_l[i] >> 12);
			pcm[2 * i + 1] = ct1105_qbs_sat_s16(in->work_r[i] >> 12);
		}

		pcm += 2 * n;
		total_frames -= n;
	}
}

#endif /* CT1105_QBS_DSP_H */
