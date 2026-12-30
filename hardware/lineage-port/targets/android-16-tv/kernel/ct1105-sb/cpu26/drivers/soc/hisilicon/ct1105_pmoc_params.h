/* SPDX-License-Identifier: GPL-2.0-only */
/* CT1105-SB p18 C51 parameter and status layouts. Ordinary RAM only. */
#ifndef CT1105_PMOC_PARAMS_H
#define CT1105_PMOC_PARAMS_H

#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/types.h>
typedef u32 ct1105_pmoc_u32;
typedef u64 ct1105_pmoc_u64;
#else
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
typedef uint32_t ct1105_pmoc_u32;
typedef uint64_t ct1105_pmoc_u64;
#endif

#define CT1105_PMOC_PARAM_BYTES 64U
#define CT1105_PMOC_WAKE_BYTES  16U
#define CT1105_PMOC_IR_CODE     0xff001539U
/* p18 HI_DRV_SYS_GetChipVersion for 0x37980200, type 33, version 0x200. */
#define CT1105_PMOC_GEN12       ((0x200U << 16) | 33U)
/* Limit for a bounded experiment, independent of the 32-bit field width. */
#define CT1105_PMOC_MAX_SECONDS 60U

enum ct1105_pmoc_ca {
	CT1105_PMOC_UNKNOWN = 0,
	CT1105_PMOC_NON_CA,
	CT1105_PMOC_CA,
};

enum ct1105_pmoc_mode {
	CT1105_PMOC_TIMER = 1,
	CT1105_PMOC_TIMER_IR,
};

enum ct1105_pmoc_reason {
	CT1105_PMOC_WAKE_IR = 0,
	CT1105_PMOC_WAKE_KEYLED = 1,
	CT1105_PMOC_WAKE_TIMEOUT = 2,
	CT1105_PMOC_WAKE_ETH = 3,
	CT1105_PMOC_WAKE_USB = 4,
	CT1105_PMOC_WAKE_GPIO = 5,
	CT1105_PMOC_WAKE_INVALID = 6,
};

struct ct1105_pmoc_packet {
	unsigned char data[CT1105_PMOC_PARAM_BYTES]; /* little endian */
	ct1105_pmoc_u32 valid_words; /* bit i covers data[4*i..4*i+3] */
	ct1105_pmoc_u32 gen12;       /* separate host-order SC_GEN12 value */
};

struct ct1105_pmoc_wake {
	enum ct1105_pmoc_reason reason;
	ct1105_pmoc_u32 seconds;
	ct1105_pmoc_u64 ir_code;
};

static inline ct1105_pmoc_u32 ct1105_pmoc_get_le32(const unsigned char *p)
{
	return (ct1105_pmoc_u32)p[0] |
	       ((ct1105_pmoc_u32)p[1] << 8) |
	       ((ct1105_pmoc_u32)p[2] << 16) |
	       ((ct1105_pmoc_u32)p[3] << 24);
}

static inline void ct1105_pmoc_put_le32(unsigned char *p, ct1105_pmoc_u32 v)
{
	p[0] = (unsigned char)v;
	p[1] = (unsigned char)(v >> 8);
	p[2] = (unsigned char)(v >> 16);
	p[3] = (unsigned char)(v >> 24);
}

/*
 * Reconstruct the p18 c51_loadPara fields for a bounded wake trial.
 * A mask bit of zero means absent, even if the placeholder bytes are zero.
 * A valid packet does not establish that suspend or resume is safe.
 */
static inline int ct1105_pmoc_pack(struct ct1105_pmoc_packet *out,
				   enum ct1105_pmoc_ca ca,
				   unsigned int timeout_s,
				   enum ct1105_pmoc_mode mode)
{
	if (!out)
		return -EINVAL;
	*out = (struct ct1105_pmoc_packet){ .valid_words = 0 };
	if (ca != CT1105_PMOC_NON_CA)
		return -EOPNOTSUPP;
	if (mode != CT1105_PMOC_TIMER && mode != CT1105_PMOC_TIMER_IR)
		return -EINVAL;
	if (!timeout_s || timeout_s > CT1105_PMOC_MAX_SECONDS)
		return -ERANGE;

	out->gen12 = CT1105_PMOC_GEN12;
	ct1105_pmoc_put_le32(out->data + 0x00, out->gen12); /* no USB or ETH */
	/* +04 resume-reset = 0, +0c and +10 power GPIO pair = 0,0. */
	ct1105_pmoc_put_le32(out->data + 0x08, 1); /* p18 debug default */
	ct1105_pmoc_put_le32(out->data + 0x14, 2); /* p18 front-panel time mode */
	ct1105_pmoc_put_le32(out->data + 0x18, 0x00093a00U);
	ct1105_pmoc_put_le32(out->data + 0x1c, timeout_s);
	ct1105_pmoc_put_le32(out->data + 0x20, 2); /* CT1642 */
	/* +24 key value = 0, +28 omitted on non-CA, +2c wake GPIO = 0. */
	ct1105_pmoc_put_le32(out->data + 0x30, 4); /* raw IR */
	out->valid_words = 0x3fffU & ~(1U << 10);
	/* p18 accepts an IR count of zero and then omits both key words. */
	if (mode == CT1105_PMOC_TIMER_IR) {
		ct1105_pmoc_put_le32(out->data + 0x34, 1);
		ct1105_pmoc_put_le32(out->data + 0x38, CT1105_PMOC_IR_CODE);
		/* +3c high word = 0. */
		out->valid_words |= 3U << 14;
	}
	return 0;
}

/* Decode only the 16-byte C51 result at data-page offset 0xff0.
 * A caller must independently establish that this result is fresh.
 */
static inline int ct1105_pmoc_parse(struct ct1105_pmoc_wake *out,
				    const unsigned char *bytes, size_t size)
{
	ct1105_pmoc_u32 reason, seconds;
	ct1105_pmoc_u64 key = 0;

	if (!out)
		return -EINVAL;
	*out = (struct ct1105_pmoc_wake){ .reason = CT1105_PMOC_WAKE_INVALID };
	if (!bytes)
		return -EINVAL;
	if (size != CT1105_PMOC_WAKE_BYTES)
		return -EMSGSIZE;
	reason = ct1105_pmoc_get_le32(bytes + 8);
	seconds = ct1105_pmoc_get_le32(bytes + 12);
	if (reason > CT1105_PMOC_WAKE_GPIO || seconds == 0xffffffffU)
		return -EBADMSG;
	if (reason == CT1105_PMOC_WAKE_IR) {
		key = ((ct1105_pmoc_u64)ct1105_pmoc_get_le32(bytes + 4) << 32) |
		      ct1105_pmoc_get_le32(bytes);
		/* An empty or erased result must never count as IR success. */
		if (!key || key == ~(ct1105_pmoc_u64)0)
			return -EBADMSG;
	}
	out->reason = (enum ct1105_pmoc_reason)reason;
	out->seconds = seconds;
	out->ir_code = key;
	return 0;
}

#endif /* CT1105_PMOC_PARAMS_H */
