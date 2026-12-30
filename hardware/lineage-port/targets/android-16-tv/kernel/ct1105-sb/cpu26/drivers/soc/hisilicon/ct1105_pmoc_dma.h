/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef CT1105_PMOC_DMA_H
#define CT1105_PMOC_DMA_H
#include "ct1105_pmoc_params.h"

/* Software slots follow dma/inventory.json. Each owner covers descendants
 * and all channels, including both AIAO directions. */
enum ct1105_dma_slot {
	CT_DMA_VDP, CT_DMA_GMAC, CT_DMA_GPU, CT_DMA_MMC, CT_DMA_PCIE,
	CT_DMA_OHCI, CT_DMA_EHCI, CT_DMA_XHCI0, CT_DMA_XHCI1,
	CT_DMA_VDEC, CT_DMA_AIAO, CT_DMA_COUNT
};
enum ct1105_dma_phase {
	CT_DMA_STAGE, CT_DMA_COMMIT, CT_DMA_RETURN, CT_DMA_RESULT,
	CT_DMA_SUPPLY, CT_DMA_RELEASE, CT_DMA_PHASES
};
#define CT_DMA_ALL ((1U << CT_DMA_COUNT) - 1U)
#define CT_DMA_STOPPED     1U
#define CT_DMA_NO_SUBMIT   2U
#define CT_DMA_QUEUE_EMPTY 4U
#define CT_DMA_IRQ_DRAINED 8U
#define CT_DMA_CHILD_IDLE 16U
#define CT_DMA_OBSERVED   32U
#define CT_DMA_REQUIRED   63U

struct ct1105_dma_channel {
	unsigned int identity, proof, generation;
	unsigned int queued, active, reads, writes;
};
struct ct1105_dma_view {
	unsigned int attempt, phase, tick, topology, coverage;
	unsigned int isolated, fabric_idle, foreign, fabric_reads, fabric_writes;
	struct ct1105_dma_channel ch[CT_DMA_COUNT];
};
struct ct1105_dma_guard {
	void *context;
	/* Bounded, non-sleeping. Owners must hold an exclusive freeze until
	 * release and change generation on every restart, submit or reset.
	 * The physical C01 platform has no such provider. */
	int (*sample)(void *, unsigned int, unsigned int, struct ct1105_dma_view *);
	unsigned int attempt, next, tick, topology, observed, failed;
	unsigned int generation[CT_DMA_COUNT];
	int fault;
};

static inline int ct1105_dma_accept(struct ct1105_dma_guard *g,
				    const struct ct1105_dma_view *v)
{
	unsigned int i;

	if (v->attempt != g->attempt || v->phase != g->next ||
	    v->tick <= g->tick || v->tick == ~0U ||
	    !v->topology || v->topology == ~0U ||
	    (g->observed && v->topology != g->topology))
		return -ESTALE;
	if (v->coverage != CT_DMA_ALL || v->foreign || v->isolated != 1 ||
	    v->fabric_idle != 1 || v->fabric_reads || v->fabric_writes)
		return -EBUSY;
	for (i = 0; i < CT_DMA_COUNT; i++) {
		const struct ct1105_dma_channel *c = &v->ch[i];

		g->failed = i;
		if (c->identity != i + 1 || !c->generation || c->generation == ~0U ||
		    (g->observed && c->generation != g->generation[i]))
			return -ESTALE;
		if (c->proof != CT_DMA_REQUIRED || c->queued || c->active ||
		    c->reads || c->writes)
			return -EBUSY;
	}
	if (!g->observed) {
		g->topology = v->topology;
		for (i = 0; i < CT_DMA_COUNT; ++i)
			g->generation[i] = v->ch[i].generation;
	}
	g->failed = CT_DMA_COUNT;
	g->tick = v->tick;
	g->observed++;
	return 0;
}

/* Never treat missing counters as zero. Two samples, no polling loop. */
static inline int ct1105_dma_check(struct ct1105_dma_guard *g, unsigned int phase)
{
	struct ct1105_dma_view v;
	unsigned int pass;
	int ret = 0;

	if (!g || !g->sample)
		return -EOPNOTSUPP;
	if (g->fault)
		return g->fault;
	if (!g->attempt || phase >= CT_DMA_PHASES || g->next != phase ||
	    g->observed != phase * 2)
		ret = -ESTALE;
	for (pass = 0; !ret && pass < 2; ++pass) {
		__builtin_memset(&v, 0xff, sizeof(v));
		ret = g->sample(g->context, g->attempt, phase, &v);
		if (!ret)
			ret = ct1105_dma_accept(g, &v);
	}
	if (ret) {
		g->fault = ret < 0 ? ret : -EIO;
		return g->fault;
	}
	g->next++;
	return 0;
}

static inline int ct1105_dma_begin(struct ct1105_dma_guard *g)
{
	if (!g || !g->sample)
		return -EOPNOTSUPP;
	if (g->fault)
		return g->fault;
	if (g->attempt >= ~0U - 1U) {
		g->fault = -ERANGE;
		return g->fault;
	}
	if (g->attempt && g->next != CT_DMA_PHASES && g->next > CT_DMA_RETURN) {
		g->fault = -EBUSY;
		return g->fault;
	}
	g->attempt++;
	g->next = g->tick = g->topology = g->observed = 0;
	g->failed = CT_DMA_COUNT;
	return ct1105_dma_check(g, CT_DMA_STAGE);
}
#endif
