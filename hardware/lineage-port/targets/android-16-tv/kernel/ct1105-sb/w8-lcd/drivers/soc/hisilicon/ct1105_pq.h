/* SPDX-License-Identifier: GPL-2.0-only WITH Linux-syscall-note */
#ifndef CT1105_PQ_H
#define CT1105_PQ_H

#ifdef __linux__
#include <linux/ioctl.h>
#include <linux/types.h>
#else
#include <stdint.h>
#include <sys/ioccom.h>
typedef uint32_t __u32;
#endif

enum ct_pq_preset {
	CT_PQ_PRESET_STANDARD = 0, /* 표준 (원본): neutral 50/50/50/50, sharp=0 */
	CT_PQ_PRESET_CLEAR    = 1, /* 또렷한 화면 (HiPQ): 50/53/53/50, sharp=50 */
	CT_PQ_PRESET_VIVID    = 2, /* 선명한 화면: 49/56/58/50, sharp=75 */
	CT_PQ_PRESET_CINEMA   = 3, /* 영화 · 부드럽게: 50/52/48/50, sharp=20 */
	CT_PQ_PRESET_CUSTOM   = 4, /* 사용자 지정: explicit 0..100 values */
	CT_PQ_PRESET_COUNT
};

enum ct_pq_eyecare {
	CT_PQ_EYECARE_OFF     = 0, /* 꺼짐: R=100%, G=100%, B=100% */
	CT_PQ_EYECARE_SOFT    = 1, /* 약하게: R=100%, G=93%, B=84% */
	CT_PQ_EYECARE_STOCK   = 2, /* 순정 시력 보호 (KT HiPQ EyeColor): R=100%, G=86%, B=68% */
	CT_PQ_EYECARE_NIGHT   = 3, /* 강하게 · 야간 독서: R=100%, G=78%, B=52% */
	CT_PQ_EYECARE_COUNT
};

#define CT_PQ_FLAG_V0_ACTIVE		(1U << 0)
#define CT_PQ_FLAG_GCVM_ACTIVE		(1U << 1)
#define CT_PQ_FLAG_SHARPEN_ACTIVE	(1U << 2)

/* Fixed-width ABI shared by armv7 Android helpers and the arm64 VDP driver. */
struct ct_pq_state {
	__u32 preset;		/* enum ct_pq_preset (0..4) */
	__u32 eyecare;		/* enum ct_pq_eyecare (0..3) */
	__u32 brightness;	/* 0..100, neutral 50 */
	__u32 contrast;		/* 0..100, neutral 50 */
	__u32 saturation;	/* 0..100, neutral 50 */
	__u32 hue;		/* 0..100, neutral 50 */
	__u32 sharpness;	/* 0..100, 0 = bypass */
	__u32 flags;		/* CT_PQ_FLAG_* status bits on readback */
};

#define CT_PQ_GET	_IOR('P', 0x70, struct ct_pq_state)
#define CT_PQ_SET	_IOWR('P', 0x71, struct ct_pq_state)

#endif /* CT1105_PQ_H */
