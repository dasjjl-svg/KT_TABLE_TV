/* SPDX-License-Identifier: GPL-2.0-only */
/* A byte buffer only. No platform resources, SMC or code execution. */
#ifndef CT1105_PMOC_RAM_H
#define CT1105_PMOC_RAM_H

#include "ct1105_pmoc_core.h"
#ifdef __KERNEL__
#include <linux/string.h>
#else
#include <string.h>
#endif

struct pmoc_ram {
	struct ct1105_pmoc_trial t;
	unsigned char bytes[PMOC_SRAM_SIZE];
	ct1105_pmoc_u32 gen, busy;
	unsigned int writes, handoffs;
	unsigned int drift, wake_reads;
	int simulate_abort;
};

static inline int pmoc_ram_read(void *data, unsigned int off, ct1105_pmoc_u32 *v)
{
	struct pmoc_ram *ram = data;

	if (off == PMOC_GEN12)
		*v = ram->gen;
	else if (off == PMOC_MCU_BUSY)
		*v = ram->busy;
	else if (!(off & 3) && off < PMOC_SRAM_SIZE)
		*v = ct1105_pmoc_get_le32(ram->bytes + off);
	else
		return -EINVAL;
	if (ram->drift && off >= PMOC_WAKE_OFF && off < PMOC_SRAM_SIZE &&
	    ++ram->wake_reads == ram->drift)
		*v ^= 1U;
	return 0;
}

static inline int pmoc_ram_write(void *data, unsigned int off, ct1105_pmoc_u32 v)
{
	struct pmoc_ram *ram = data;

	if (ram->busy)
		return -EBUSY;
	if (off == PMOC_GEN12)
		ram->gen = v;
	else if (!(off & 3) && off < PMOC_SRAM_SIZE)
		ct1105_pmoc_put_le32(ram->bytes + off, v);
	else
		return -EINVAL;
	ram->writes++;
	return 0;
}

static inline void pmoc_ram_init(struct pmoc_ram *ram, const unsigned char *code)
{
	memset(ram, 0, sizeof(*ram));
	memset(ram->bytes, 0x5a, sizeof(ram->bytes));
	ram->t.firmware = code;
	ram->t.io = (struct ct1105_pmoc_io){
		.cookie = ram, .read = pmoc_ram_read, .write = pmoc_ram_write,
	};
}

static inline int pmoc_ram_stage_check(void *data)
{
	struct pmoc_ram *ram = data;
	unsigned char *p = ram->bytes + PMOC_PARAM_OFF;
	unsigned char *result = ram->bytes + PMOC_WAKE_OFF;
	ct1105_pmoc_u32 ir = ct1105_pmoc_get_le32(p + 0x34);

	if (memcmp(ram->bytes, ram->t.firmware, PMOC_CODE_SIZE) ||
	    ram->gen != CT1105_PMOC_GEN12 ||
	    ct1105_pmoc_get_le32(p + 0x28) != 0x5a5a5a5aU ||
	    ct1105_pmoc_get_le32(result + 8) != 0xffffffffU ||
	    ct1105_pmoc_get_le32(p + 0x1c) != 10 ||
	    (ir && ct1105_pmoc_get_le32(p + 0x38) != CT1105_PMOC_IR_CODE))
		return -EINVAL;
	ram->handoffs++;
	if (ram->simulate_abort)
		return -ECANCELED;
	return 0;
}

/* Only the standalone transaction unit test generates synthetic results. */
static inline int pmoc_ram_enter(void *data)
{
	struct pmoc_ram *ram = data;
	unsigned char *result = ram->bytes + PMOC_WAKE_OFF;
	ct1105_pmoc_u32 ir = ct1105_pmoc_get_le32(ram->bytes + PMOC_PARAM_OFF + 0x34);
	int ret = pmoc_ram_stage_check(data);

	if (ret)
		return ret;
	ct1105_pmoc_put_le32(result, ir ? CT1105_PMOC_IR_CODE : 0);
	ct1105_pmoc_put_le32(result + 4, 0);
	ct1105_pmoc_put_le32(result + 8, ir ? 0 : 2);
	ct1105_pmoc_put_le32(result + 12, ir ? 3 : 10);
	return 0;
}

/* Same checks on an ARM64 kernel boot and the host. Caller supplies scratch. */
static inline int pmoc_ram_test(struct pmoc_ram *ram, const unsigned char *code)
{
	struct ct1105_pmoc_trial *t = &ram->t;
	unsigned int i;
	int ret;

	pmoc_ram_init(ram, code);
	if (ct1105_pmoc_run(t, CT1105_PMOC_UNKNOWN, 10, CT1105_PMOC_TIMER,
			    pmoc_ram_enter, ram) != -EOPNOTSUPP || ram->writes)
		return -EINVAL;
	ram->busy = 1;
	if (ct1105_pmoc_run(t, CT1105_PMOC_NON_CA, 10, CT1105_PMOC_TIMER,
			    pmoc_ram_enter, ram) != -EBUSY || ram->writes)
		return -EINVAL;
	ram->busy = 0;
	ram->simulate_abort = 1;
	ret = ct1105_pmoc_run(t, CT1105_PMOC_NON_CA, 10, CT1105_PMOC_TIMER_IR,
			      pmoc_ram_enter, ram);
	if (ret != -ECANCELED || t->fault || t->returned || ram->handoffs != 1 || ram->gen)
		return -EIO;
	for (i = 0; i < sizeof(ram->bytes); i++)
		if (ram->bytes[i] != 0x5a)
			return -EIO;

	ram->simulate_abort = 0;
	ret = ct1105_pmoc_run(t, CT1105_PMOC_NON_CA, 10, CT1105_PMOC_TIMER,
			      pmoc_ram_enter, ram);
	if (ret || !t->returned || t->wake.reason != CT1105_PMOC_WAKE_TIMEOUT ||
	    t->wake.seconds != 10 || t->wake.ir_code)
		return -EIO;
	ret = ct1105_pmoc_run(t, CT1105_PMOC_NON_CA, 10, CT1105_PMOC_TIMER_IR,
			      pmoc_ram_enter, ram);
	if (ret || !t->returned || t->wake.reason != CT1105_PMOC_WAKE_IR ||
	    t->wake.ir_code != CT1105_PMOC_IR_CODE || t->wake.seconds != 3 ||
	    ram->handoffs != 3)
		return -EIO;
	return 0;
}
#endif
