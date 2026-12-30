/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PMOC_DMA_RAM_H
#define CT1105_PMOC_DMA_RAM_H
#include "ct1105_pmoc_dma.h"

/* Synthetic evidence for the resource-free virt fixture and host tests only. */
struct ct1105_dma_ram {
	unsigned int attempt, tick, inject;
};

static inline int ct1105_dma_ram_sample(void *arg, unsigned int attempt,
					unsigned int phase, struct ct1105_dma_view *v)
{
	struct ct1105_dma_ram *r = arg;
	unsigned int i;

	if (phase == CT_DMA_STAGE && r->attempt != attempt) {
		r->attempt++;
		r->tick = 0;
	}
	if (r->attempt != attempt || phase != r->tick / 2)
		return -ESTALE;
	*v = (struct ct1105_dma_view){
		.attempt = r->attempt, .phase = r->tick / 2, .tick = r->tick + 1,
		.topology = 1, .coverage = CT_DMA_ALL, .isolated = 1, .fabric_idle = 1,
	};
	for (i = 0; i < CT_DMA_COUNT; ++i) {
		v->ch[i].identity = i + 1;
		v->ch[i].proof = CT_DMA_REQUIRED;
		v->ch[i].generation = 100 + i;
	}
	if (++r->tick & 1)
		return 0;
	/* Invalidate the second observation, after one good sample. */
	if (r->inject == 39 && phase == CT_DMA_STAGE)
		v->fabric_writes++;
	else if (r->inject == 40 && phase == CT_DMA_STAGE)
		v->tick--;
	else if (r->inject == 33 + phase) {
		switch (phase) {
		case CT_DMA_STAGE: v->coverage &= ~(1U << CT_DMA_MMC); break;
		case CT_DMA_COMMIT: v->ch[CT_DMA_GMAC].queued++; break;
		case CT_DMA_RETURN: v->ch[CT_DMA_PCIE].proof &= ~CT_DMA_CHILD_IDLE; break;
		case CT_DMA_RESULT: v->ch[CT_DMA_XHCI1].generation++; break;
		case CT_DMA_SUPPLY: v->ch[CT_DMA_GPU].active++; break;
		case CT_DMA_RELEASE: v->ch[CT_DMA_AIAO].writes++; break;
		}
	}
	return 0;
}
#endif
