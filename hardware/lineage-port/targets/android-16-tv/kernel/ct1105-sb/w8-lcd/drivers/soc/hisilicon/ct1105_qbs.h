/* SPDX-License-Identifier: GPL-2.0-only WITH Linux-syscall-note */
#ifndef CT1105_QBS_H
#define CT1105_QBS_H

#if defined(__KERNEL__) || defined(__linux__)
#include <linux/ioctl.h>
#include <linux/types.h>
#else
#include <stdint.h>
#include <sys/ioctl.h>
typedef uint32_t __u32;
typedef int32_t  __s32;
#endif

/*
 * KT Stock Kernel (3.18.24_hi3798cv2x, mmcblk0p18) get_QBS_Version() @ 0xa0baf1ec
 */
#define CT_QBS_STOCK_VERSION		0x19100101U

enum ct_qbs_mode {
	CT_QBS_MODE_BYPASS       = 0, /* 원음 (효과 끄기): bit-transparent PCM passthrough */
	CT_QBS_MODE_STOCK_TV     = 1, /* 순정 QBS · 표준 (TV): stock GenieMusic=0 (-6.0 dB DRC) */
	CT_QBS_MODE_STOCK_MUSIC  = 2, /* 순정 QBS · 지니뮤직: stock GenieMusic=1 (-16.0 dB DRC) */
	CT_QBS_MODE_CLEAR_VOICE  = 3, /* 순정 확장 · 또렷한 음성: 2.5 kHz +3.5 dB, WF -2.0, TW +1.5 */
	CT_QBS_MODE_DYNAMIC_BASS = 4, /* 순정 확장 · 풍부한 저음: WF +3.0 dB, TW +1.0 dB */
	CT_QBS_MODE_NIGHT_DRC    = 5, /* 순정 확장 · 야간 볼륨 평준화: DRC 85 (-18 dB), WF -3.0, Vocal +2.0 */
	CT_QBS_MODE_CUSTOM       = 6, /* 사용자 조절 (커스텀 QBS): explicit user parameters */
	CT_QBS_MODE_COUNT
};

#define CT_QBS_TRIM_MIN			(-12) /* -6.0 dB in 0.5 dB steps */
#define CT_QBS_TRIM_MAX			12    /* +6.0 dB in 0.5 dB steps */
#define CT_QBS_DRC_MAX			100U
#define CT_QBS_VOL_MAX			100U

/* User / stock behavior flags */
#define CT_QBS_FLAG_INVERT_R		(1U << 0) /* Stock QBS_run_A Right-channel phase invert (-R) */
#define CT_QBS_FLAG_STOCK_LATENCY	(1U << 1) /* Stock QBS_Latency 432-frame (9.0 ms @ 48k) buffer */
#define CT_QBS_FLAG_SUB_HPF		(1U << 2) /* 48 Hz sub-bass excursion protection HPF */
#define CT_QBS_FLAG_USER_MASK		(CT_QBS_FLAG_INVERT_R | \
					 CT_QBS_FLAG_STOCK_LATENCY | \
					 CT_QBS_FLAG_SUB_HPF)

/* Readback status bits */
#define CT_QBS_FLAG_DSP_ACTIVE		(1U << 16)
#define CT_QBS_FLAG_TX2_RUNNING		(1U << 17)

#define CT_QBS_DEFAULT_FLAGS		(CT_QBS_FLAG_INVERT_R | CT_QBS_FLAG_SUB_HPF)

/*
 * Fixed-width 32-byte ABI shared by 32-bit armv7 Android helpers (ct1105_qbsd)
 * and the 64-bit arm64 Linux 6.12 ALSA driver (snd_ct1105_aiao).
 */
struct ct_qbs_state {
	__u32 mode;		/* enum ct_qbs_mode (0..6) */
	__s32 bass_db_x2;	/* -12..+12 (-6.0..+6.0 dB on < 300 Hz Woofer band) */
	__s32 treble_db_x2;	/* -12..+12 (-6.0..+6.0 dB on > 300 Hz Tweeter band) */
	__s32 vocal_db_x2;	/* -12..+12 (-6.0..+6.0 dB @ 2.5 kHz Post_EQ2[3]) */
	__u32 drc_strength;	/* 0..100 (0=off, 50=stock TV -6dB, 75=GenieMusic -16dB) */
	__u32 qbs_volume;	/* 0..100 -> coef_qbs_Vol[0..100] (default 100) */
	__u32 flags;		/* CT_QBS_FLAG_* */
	__u32 version;		/* Readback: CT_QBS_STOCK_VERSION (0x19100101) */
};

#define CT_QBS_GET	_IOR('Q', 0x40, struct ct_qbs_state)
#define CT_QBS_SET	_IOWR('Q', 0x41, struct ct_qbs_state)

#endif /* CT1105_QBS_H */
