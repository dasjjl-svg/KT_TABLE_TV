// SPDX-License-Identifier: GPL-2.0-only
/*
 * HiSilicon Hi3798CV200 Stateless Hardware JPEG (JPGD) & PNG (PNGD) Decoder
 * Driver for Kaonmedia CT1105-SB (Linux 6.12 ARM64)
 *
 * Hardware map (Hi3798CV200):
 *   - PERI_CRG: 0xf8a22000
 *       PERI_CRG31  (+0x007c): JPGD clock (bit 0) & soft reset (bit 4)
 *       PERI_CRG33  (+0x0084): PNGD clock (bit 0) & soft reset (bit 4)
 *       PERI_CRG205 (+0x0334): JPGD SMMU clock (bit 0) & soft reset (bit 4)
 *       PERI_CRG210 (+0x0348): PNGD SMMU clock (bit 0) & soft reset (bit 4)
 *   - JPGD MMIO: 0xf8c40000..0xf8c4ffff (SMMU +0xf000), GIC SPI 97 (hwirq 129)
 *   - PNGD MMIO: 0xf8c70000..0xf8c7ffff (SMMU +0xf000), GIC SPI 96 (hwirq 128)
 *
 * Design & Power/Memory Hygiene:
 *   - Both engines remain completely clock-gated (0 mW) and allocate 0 bytes of
 *     CMA at boot.
 *   - Cached contiguous CMA workspaces (dma_alloc_noncoherent) are allocated
 *     lazily on first decode, synced via explicit ARM64 DMA cache maintenance,
 *     reused across gallery/UI decode bursts for >2 GB/s cached CPU readback,
 *     and automatically freed back to CMA after 5 seconds of idle (or
 *     immediately on system suspend).
 *   - SMMU is bypassed in hardware (physical contiguous CMA < 2 GiB); userspace
 *     never supplies physical addresses or raw MMIO offsets.
 */

#include <linux/atomic.h>
#include <linux/build_bug.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/device.h>
#include <linux/dma-mapping.h>
#include <linux/errno.h>
#include <linux/fs.h>
#include <linux/init.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/irq.h>
#include <linux/irqdomain.h>
#include <linux/jiffies.h>
#include <linux/kernel.h>
#include <linux/ktime.h>
#include <linux/miscdevice.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/of_irq.h>
#include <linux/overflow.h>
#include <linux/platform_device.h>
#include <linux/pm.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>
#include <linux/workqueue.h>

#include "ct1105_gfxdec.h"

#define DRV_NAME			"hisi-ct1105-gfxdec"
#define JPGD_DEV_NAME			"ct1105-jpgd"
#define PNGD_DEV_NAME			"ct1105-pngd"

#define GFXDEC_TIMEOUT_MS		500U
#define GFXDEC_IDLE_RELEASE_MS		5000U
#define GFXDEC_MIN_ARENA_BYTES		(4U * 1024U * 1024U)
#define GFXDEC_MAX_ARENA_BYTES		(56U * 1024U * 1024U)
#define GFXDEC_MAX_DMA_PHYS		0x80000000ULL

/* Hi3798CV200 PERI_CRG */
#define PERI_CRG_PHYS_BASE		0xf8a22000UL
#define PERI_CRG_MAP_SIZE		0x00001000UL
#define PERI_CRG31			0x007cU
#define CRG31_JPGD_CKEN			BIT(0)
#define CRG31_JPGD_SRST_REQ		BIT(4)
#define CRG31_JPGD_CLK_SEL		BIT(8)
#define PERI_CRG33			0x0084U
#define CRG33_PGD_CKEN			BIT(0)
#define CRG33_PGD_SRST_REQ		BIT(4)
#define PERI_CRG205			0x0334U
#define CRG205_JPGD_SMMU_CKEN		BIT(0)
#define CRG205_JPGD_SMMU_SRST_REQ	BIT(4)
#define PERI_CRG210			0x0348U
#define CRG210_PGD_SMMU_CKEN		BIT(0)
#define CRG210_PGD_SMMU_SRST_REQ	BIT(4)

/* Shared GFX SMMU offsets (+0xf000 from engine base) */
#define GFX_SMMU_OFF			0xf000U
#define GFX_SMMU_SCR			(GFX_SMMU_OFF + 0x0000U)
#define GFX_SMMU_INTMASK_S		(GFX_SMMU_OFF + 0x0010U)
#define GFX_SMMU_INTCLR_S		(GFX_SMMU_OFF + 0x001cU)
#define GFX_SMMU_INTMASK_NS		(GFX_SMMU_OFF + 0x0020U)
#define GFX_SMMU_INTCLR_NS		(GFX_SMMU_OFF + 0x002cU)

/* Hi3798CV200 JPGD MMIO (0xf8c40000, GIC SPI 97) */
#define JPGD_PHYS_BASE			0xf8c40000UL
#define JPGD_MAP_SIZE			0x00010000UL
#define JPGD_GIC_SPI			97U

#define JPGD_REG_START			0x0000U
#define JPGD_START_TRIGGER		0x1U
#define JPGD_START_RST_BUSY		BIT(1)
#define JPGD_REG_RESUME			0x0004U
#define JPGD_RESUME_EOF			0x2U
#define JPGD_REG_STRIDE			0x000cU
#define JPGD_REG_PICSIZE		0x0010U
#define JPGD_REG_PICTYPE		0x0014U
#define JPGD_REG_ARGBOUTSTRIDE		0x001cU
#define JPGD_REG_STADDR			0x0020U
#define JPGD_REG_ENDADDR		0x0024U
#define JPGD_REG_STADD			0x0028U
#define JPGD_REG_ENDADD			0x002cU
#define JPGD_REG_YSTADDR		0x0030U
#define JPGD_REG_UVSTADDR		0x0034U
#define JPGD_REG_SCALE			0x0040U
#define JPGD_REG_OUTTYPE		0x0044U
#define JPGD_REG_ALPHA			0x0048U
#define JPGD_REG_MINADDR		0x00c8U
#define JPGD_REG_MINADDR1		0x00ccU
#define JPGD_REG_OUTSTARTPOS		0x00d8U
#define JPGD_REG_OUTENDPOS		0x00dcU
#define JPGD_REG_INT			0x0100U
#define JPGD_INT_FINISH			BIT(0)
#define JPGD_INT_ERROR			BIT(1)
#define JPGD_INT_CONTINUE		BIT(2)
#define JPGD_INT_ALL_MASK		0x7U
#define JPGD_REG_INTMASK		0x0104U
#define JPGD_INTMASK_ENABLE		0x20U
#define JPGD_INTMASK_DISABLE		0x3fU
#define JPGD_REG_SAMPLINGFACTOR		0x0124U
#define JPGD_REG_DRI			0x0128U
#define JPGD_REG_MMU_BYPASS		0x0134U
#define JPGD_MMU_BYPASS_ALL		0xffU
#define JPGD_REG_QUANT			0x0200U
#define JPGD_REG_HDCTABLE		0x0300U
#define JPGD_REG_HACMINTABLE		0x0340U
#define JPGD_REG_HACBASETABLE		0x0360U
#define JPGD_REG_HACSYMTABLE		0x0400U

/* Hi3798CV200 PNGD MMIO (0xf8c70000, GIC SPI 96) */
#define PNGD_PHYS_BASE			0xf8c70000UL
#define PNGD_MAP_SIZE			0x00010000UL
#define PNGD_GIC_SPI			96U
#define PNGD_RDC_WINDOW_BYTES		0x8000U /* 32 KiB LZ77 sliding window */

#define PNGD_REG_DEC_START		0x0000U
#define PNGD_REG_RESUME_START		0x0004U
#define PNGD_REG_STRIDE			0x0008U
#define PNGD_REG_SIZE			0x000cU
#define PNGD_REG_TYPE			0x0010U
#define PNGD_REG_TRANSFORM		0x0014U
#define PNGD_REG_BITBUF_STADDR		0x0020U
#define PNGD_REG_BITBUF_ENDADDR		0x0024U
#define PNGD_REG_BITSTREAM_STADDR	0x0028U
#define PNGD_REG_BITSTREAM_ENDADDR	0x002cU
#define PNGD_REG_FINAL_STADDR		0x004cU
#define PNGD_REG_TRANS_COLOR0		0x0078U
#define PNGD_REG_TRANS_COLOR1		0x007cU
#define PNGD_REG_RDC_STADDR		0x0080U
#define PNGD_REG_FLT_STADDR		0x0088U
#define PNGD_REG_FLT_ENDADDR		0x008cU
#define PNGD_REG_AXI_CONFIG		0x0090U
#define PNGD_AXI_DEFAULT		0x00020441U
#define PNGD_REG_TIMEOUT		0x0094U
#define PNGD_TIMEOUT_DEFAULT		0x00080008U
#define PNGD_REG_MMU_BYPASS		0x0098U
#define PNGD_MMU_BYPASS_ALL		0x3fU
#define PNGD_REG_INT			0x0100U
#define PNGD_INT_FINISH			BIT(0)
#define PNGD_INT_RESUME			BIT(1)
#define PNGD_INT_ERROR			BIT(2)
#define PNGD_INT_HIGH_ERR_MASK		0xffff0000U
#define PNGD_REG_INT_MASK		0x0104U
#define PNGD_REG_ERR_MODE		0x0108U
#define PNGD_REG_RST_BUSY		0x0110U

#define PNGD_VALID_TRANSFORM_MASK \
	(CT1105_PNGD_TF_PIXEL_ORDER | CT1105_PNGD_TF_GRAY124_TO_8 | \
	 CT1105_PNGD_TF_GRAY_TO_RGB | CT1105_PNGD_TF_ADD_ALPHA | \
	 CT1105_PNGD_TF_STRIP_ALPHA | CT1105_PNGD_TF_SWAP_RB | \
	 CT1105_PNGD_TF_SWAP_ALPHA | CT1105_PNGD_TF_STRIP_16_TO_8 | \
	 CT1105_PNGD_TF_8_TO_4 | CT1105_PNGD_TF_124_ACCURATE | \
	 CT1105_PNGD_TF_16_ROUND | CT1105_PNGD_TF_TRNS_EN | \
	 CT1105_PNGD_TF_PREMULTI_ALPHA | (0x7U << 19) | (0x3U << 23))

struct ct1105_gfx_engine {
	struct ct1105_gfxdec_dev *parent;
	const char *name;
	void __iomem *base;
	int irq;
	struct mutex lock;
	spinlock_t irq_lock;
	bool clock_on;
	bool suspended;
	struct completion done;
	u32 last_int;
	void *arena_virt;
	dma_addr_t arena_phys;
	size_t arena_size;
	struct delayed_work idle_work;
	atomic64_t calls;
	atomic64_t ok;
	atomic64_t err;
	atomic64_t irqs;
	atomic64_t hw_ns;
	struct miscdevice misc;
};

struct ct1105_gfxdec_dev {
	struct device *dev;
	void __iomem *crg;
	spinlock_t crg_lock;
	bool hw_present;
	bool stats_sysfs;
	struct ct1105_gfx_engine jpgd;
	struct ct1105_gfx_engine pngd;
};

static struct ct1105_gfxdec_dev *g_gfxdec;
static struct platform_device *g_gfxdec_pdev;

static inline void ct1105_smmu_bypass(void __iomem *base)
{
	writel(0x1U, base + GFX_SMMU_SCR);
	writel(0xfU, base + GFX_SMMU_INTMASK_S);
	writel(0xfU, base + GFX_SMMU_INTMASK_NS);
	writel(0xfU, base + GFX_SMMU_INTCLR_S);
	writel(0xfU, base + GFX_SMMU_INTCLR_NS);
}

static void ct1105_jpgd_clock_on_reset(struct ct1105_gfxdec_dev *g)
{
	unsigned long flags;
	unsigned int i;
	u32 v;

	spin_lock_irqsave(&g->crg_lock, flags);
	v = readl(g->crg + PERI_CRG205);
	v |= CRG205_JPGD_SMMU_CKEN;
	writel(v, g->crg + PERI_CRG205);

	v = readl(g->crg + PERI_CRG31);
	v = (v & ~CRG31_JPGD_CLK_SEL) | CRG31_JPGD_CKEN | CRG31_JPGD_SRST_REQ;
	writel(v, g->crg + PERI_CRG31);

	v = readl(g->crg + PERI_CRG205) | CRG205_JPGD_SMMU_SRST_REQ;
	writel(v, g->crg + PERI_CRG205);
	spin_unlock_irqrestore(&g->crg_lock, flags);

	udelay(5);

	spin_lock_irqsave(&g->crg_lock, flags);
	v = readl(g->crg + PERI_CRG205) & ~CRG205_JPGD_SMMU_SRST_REQ;
	writel(v, g->crg + PERI_CRG205);
	spin_unlock_irqrestore(&g->crg_lock, flags);

	for (i = 0; i < 400U; i++) {
		if (!(readl(g->jpgd.base + JPGD_REG_START) & JPGD_START_RST_BUSY))
			break;
		udelay(50);
	}

	spin_lock_irqsave(&g->crg_lock, flags);
	v = readl(g->crg + PERI_CRG31) & ~CRG31_JPGD_SRST_REQ;
	writel(v, g->crg + PERI_CRG31);
	spin_unlock_irqrestore(&g->crg_lock, flags);

	udelay(2);
	ct1105_smmu_bypass(g->jpgd.base);
	writel(JPGD_MMU_BYPASS_ALL, g->jpgd.base + JPGD_REG_MMU_BYPASS);
	writel(JPGD_INTMASK_DISABLE, g->jpgd.base + JPGD_REG_INTMASK);
	writel(JPGD_INT_ALL_MASK, g->jpgd.base + JPGD_REG_INT);

	spin_lock_irqsave(&g->jpgd.irq_lock, flags);
	g->jpgd.clock_on = true;
	spin_unlock_irqrestore(&g->jpgd.irq_lock, flags);
}

static void ct1105_jpgd_clock_off(struct ct1105_gfxdec_dev *g)
{
	unsigned long flags;
	unsigned int i;
	u32 v;

	if (!g->hw_present)
		return;

	spin_lock_irqsave(&g->jpgd.irq_lock, flags);
	if (g->jpgd.clock_on) {
		writel_relaxed(JPGD_INTMASK_DISABLE, g->jpgd.base + JPGD_REG_INTMASK);
		writel_relaxed(JPGD_INT_ALL_MASK, g->jpgd.base + JPGD_REG_INT);
		g->jpgd.clock_on = false;
	}
	spin_unlock_irqrestore(&g->jpgd.irq_lock, flags);

	spin_lock_irqsave(&g->crg_lock, flags);
	v = readl(g->crg + PERI_CRG31);
	if (v & CRG31_JPGD_CKEN) {
		writel(v | CRG31_JPGD_SRST_REQ, g->crg + PERI_CRG31);
		spin_unlock_irqrestore(&g->crg_lock, flags);
		for (i = 0; i < 400U; i++) {
			if (!(readl(g->jpgd.base + JPGD_REG_START) & JPGD_START_RST_BUSY))
				break;
			udelay(50);
		}
		spin_lock_irqsave(&g->crg_lock, flags);
	}
	v = (readl(g->crg + PERI_CRG31) | CRG31_JPGD_SRST_REQ) & ~CRG31_JPGD_CKEN;
	writel(v, g->crg + PERI_CRG31);
	v = (readl(g->crg + PERI_CRG205) | CRG205_JPGD_SMMU_SRST_REQ) & ~CRG205_JPGD_SMMU_CKEN;
	writel(v, g->crg + PERI_CRG205);
	spin_unlock_irqrestore(&g->crg_lock, flags);
}

static void ct1105_pngd_clock_on_reset(struct ct1105_gfxdec_dev *g)
{
	unsigned long flags;
	unsigned int i;
	u32 v;

	spin_lock_irqsave(&g->crg_lock, flags);
	v = readl(g->crg + PERI_CRG210) | CRG210_PGD_SMMU_CKEN | CRG210_PGD_SMMU_SRST_REQ;
	writel(v, g->crg + PERI_CRG210);

	v = readl(g->crg + PERI_CRG33) | CRG33_PGD_CKEN;
	writel(v, g->crg + PERI_CRG33);
	spin_unlock_irqrestore(&g->crg_lock, flags);

	udelay(5);

	spin_lock_irqsave(&g->crg_lock, flags);
	v = readl(g->crg + PERI_CRG210) & ~CRG210_PGD_SMMU_SRST_REQ;
	writel(v, g->crg + PERI_CRG210);

	v = readl(g->crg + PERI_CRG33) | CRG33_PGD_SRST_REQ;
	writel(v, g->crg + PERI_CRG33);
	spin_unlock_irqrestore(&g->crg_lock, flags);

	for (i = 0; i < 400U; i++) {
		if (!(readl(g->pngd.base + PNGD_REG_RST_BUSY) & 0x1U))
			break;
		udelay(50);
	}

	spin_lock_irqsave(&g->crg_lock, flags);
	v = readl(g->crg + PERI_CRG33) & ~CRG33_PGD_SRST_REQ;
	writel(v, g->crg + PERI_CRG33);
	spin_unlock_irqrestore(&g->crg_lock, flags);

	udelay(2);
	ct1105_smmu_bypass(g->pngd.base);
	writel(PNGD_MMU_BYPASS_ALL, g->pngd.base + PNGD_REG_MMU_BYPASS);
	writel(PNGD_AXI_DEFAULT, g->pngd.base + PNGD_REG_AXI_CONFIG);
	writel(PNGD_TIMEOUT_DEFAULT, g->pngd.base + PNGD_REG_TIMEOUT);
	writel(0U, g->pngd.base + PNGD_REG_INT_MASK);
	writel(0xffffffffU, g->pngd.base + PNGD_REG_INT);

	spin_lock_irqsave(&g->pngd.irq_lock, flags);
	g->pngd.clock_on = true;
	spin_unlock_irqrestore(&g->pngd.irq_lock, flags);
}

static void ct1105_pngd_clock_off(struct ct1105_gfxdec_dev *g)
{
	unsigned long flags;
	unsigned int i;
	u32 v;

	if (!g->hw_present)
		return;

	spin_lock_irqsave(&g->pngd.irq_lock, flags);
	if (g->pngd.clock_on) {
		writel_relaxed(0U, g->pngd.base + PNGD_REG_INT_MASK);
		writel_relaxed(0xffffffffU, g->pngd.base + PNGD_REG_INT);
		g->pngd.clock_on = false;
	}
	spin_unlock_irqrestore(&g->pngd.irq_lock, flags);

	spin_lock_irqsave(&g->crg_lock, flags);
	v = readl(g->crg + PERI_CRG33);
	if (v & CRG33_PGD_CKEN) {
		writel(v | CRG33_PGD_SRST_REQ, g->crg + PERI_CRG33);
		spin_unlock_irqrestore(&g->crg_lock, flags);
		for (i = 0; i < 400U; i++) {
			if (!(readl(g->pngd.base + PNGD_REG_RST_BUSY) & 0x1U))
				break;
			udelay(50);
		}
		spin_lock_irqsave(&g->crg_lock, flags);
	}
	v = (readl(g->crg + PERI_CRG33) | CRG33_PGD_SRST_REQ) & ~CRG33_PGD_CKEN;
	writel(v, g->crg + PERI_CRG33);
	v = (readl(g->crg + PERI_CRG210) | CRG210_PGD_SMMU_SRST_REQ) & ~CRG210_PGD_SMMU_CKEN;
	writel(v, g->crg + PERI_CRG210);
	spin_unlock_irqrestore(&g->crg_lock, flags);
}

static irqreturn_t ct1105_jpgd_isr(int irq, void *data)
{
	struct ct1105_gfx_engine *eng = data;
	unsigned long flags;
	u32 status;

	(void)irq;
	spin_lock_irqsave(&eng->irq_lock, flags);
	if (!eng->clock_on) {
		spin_unlock_irqrestore(&eng->irq_lock, flags);
		return IRQ_NONE;
	}
	status = readl_relaxed(eng->base + JPGD_REG_INT);
	if (!(status & JPGD_INT_ALL_MASK)) {
		spin_unlock_irqrestore(&eng->irq_lock, flags);
		return IRQ_NONE;
	}
	eng->last_int = status;
	writel_relaxed(JPGD_INTMASK_DISABLE, eng->base + JPGD_REG_INTMASK);
	writel_relaxed(status, eng->base + JPGD_REG_INT);
	spin_unlock_irqrestore(&eng->irq_lock, flags);

	atomic64_inc(&eng->irqs);
	complete(&eng->done);
	return IRQ_HANDLED;
}

static irqreturn_t ct1105_pngd_isr(int irq, void *data)
{
	struct ct1105_gfx_engine *eng = data;
	unsigned long flags;
	u32 status;

	(void)irq;
	spin_lock_irqsave(&eng->irq_lock, flags);
	if (!eng->clock_on) {
		spin_unlock_irqrestore(&eng->irq_lock, flags);
		return IRQ_NONE;
	}
	status = readl_relaxed(eng->base + PNGD_REG_INT);
	if (!status) {
		spin_unlock_irqrestore(&eng->irq_lock, flags);
		return IRQ_NONE;
	}
	writel_relaxed(status, eng->base + PNGD_REG_INT);
	/*
	 * PNGD raises PNGD_INT_RESUME (bit 1) as soon as its stream DMA prefetcher
	 * finishes pulling the single contiguous IDAT buffer into the internal FIFO,
	 * while zlib inflate + unfilter + output DMA continue running to completion
	 * (PNGD_INT_FINISH, bit 0). Match stock PngOsiIntHandle: ignore RESUME-only
	 * status and wait for FINISH or ERROR.
	 */
	if (!(status & (PNGD_INT_FINISH | PNGD_INT_ERROR | PNGD_INT_HIGH_ERR_MASK))) {
		writel_relaxed((u32)~PNGD_INT_RESUME, eng->base + PNGD_REG_INT_MASK);
		spin_unlock_irqrestore(&eng->irq_lock, flags);
		return IRQ_HANDLED;
	}
	eng->last_int = status;
	writel_relaxed(0U, eng->base + PNGD_REG_INT_MASK);
	spin_unlock_irqrestore(&eng->irq_lock, flags);

	atomic64_inc(&eng->irqs);
	complete(&eng->done);
	return IRQ_HANDLED;
}

static void ct1105_gfx_arena_free_locked(struct ct1105_gfx_engine *eng)
{
	if (eng->arena_virt) {
		dma_free_noncoherent(eng->parent->dev, eng->arena_size,
				     eng->arena_virt, eng->arena_phys,
				     DMA_BIDIRECTIONAL);
		eng->arena_virt = NULL;
		eng->arena_phys = 0;
		eng->arena_size = 0;
	}
}

static void ct1105_gfx_idle_work_fn(struct work_struct *work)
{
	struct ct1105_gfx_engine *eng =
		container_of(to_delayed_work(work), struct ct1105_gfx_engine, idle_work);

	mutex_lock(&eng->lock);
	ct1105_gfx_arena_free_locked(eng);
	mutex_unlock(&eng->lock);
}

static int ct1105_gfx_arena_ensure_locked(struct ct1105_gfx_engine *eng, size_t needed)
{
	size_t alloc_sz;
	dma_addr_t phys = 0;
	void *virt;

	if (needed == 0 || needed > GFXDEC_MAX_ARENA_BYTES)
		return -ENOMEM;
	if (eng->arena_virt && eng->arena_size >= needed)
		return 0;

	alloc_sz = PAGE_ALIGN(max_t(size_t, needed, GFXDEC_MIN_ARENA_BYTES));
	if (alloc_sz > GFXDEC_MAX_ARENA_BYTES)
		return -ENOMEM;

	ct1105_gfx_arena_free_locked(eng);
	virt = dma_alloc_noncoherent(eng->parent->dev, alloc_sz, &phys,
				     DMA_BIDIRECTIONAL, GFP_KERNEL);
	if (!virt)
		return -ENOMEM;
	if ((u64)phys + alloc_sz > GFXDEC_MAX_DMA_PHYS) {
		dma_free_noncoherent(eng->parent->dev, alloc_sz, virt, phys,
				     DMA_BIDIRECTIONAL);
		return -ERANGE;
	}
	eng->arena_virt = virt;
	eng->arena_phys = phys;
	eng->arena_size = alloc_sz;
	return 0;
}

static int ct1105_copy_rows_to_user(void __user *dst, u32 dst_stride,
				    const u8 *src, u32 src_stride,
				    u32 row_bytes, u32 rows)
{
	u32 r;

	if (dst_stride == row_bytes && src_stride == row_bytes) {
		if (copy_to_user(dst, src, (size_t)row_bytes * rows))
			return -EFAULT;
		return 0;
	}
	for (r = 0; r < rows; r++) {
		if (copy_to_user((u8 __user *)dst + (size_t)r * dst_stride,
				 src + (size_t)r * src_stride, row_bytes))
			return -EFAULT;
	}
	return 0;
}

static int ct1105_jpgd_validate(const struct ct1105_jpgd_req *req,
				u32 *mcu_w_out, u32 *mcu_h_out,
				u32 *out_w_out, u32 *out_h_out,
				u32 *crop_w_out, u32 *crop_h_out,
				u32 *bpp_out, u32 *xrgb_code_out)
{
	u32 y_h, y_v, u_h, u_v, v_h, v_v;
	u32 out_w, out_h, crop_w, crop_h, bpp = 0, xrgb_code = 0;
	unsigned int i;

	if (req->reserved0[0] || req->reserved0[1] || req->reserved0[2] || req->reserved1)
		return -EINVAL;
	if (!req->stream_ptr || !req->dst_y_ptr)
		return -EINVAL;
	if (req->stream_len < 2U || req->stream_len > CT1105_JPGD_MAX_STREAM_BYTES)
		return -EINVAL;
	if (req->width < CT1105_JPGD_MIN_DIM || req->width > CT1105_JPGD_MAX_DIM ||
	    req->height < CT1105_JPGD_MIN_DIM || req->height > CT1105_JPGD_MAX_DIM)
		return -EINVAL;
	if (req->scale_shift > 3U || req->restart_interval > 0xffffU)
		return -EINVAL;

	y_h = (req->sampling_factors >> 20) & 0xfU;
	y_v = (req->sampling_factors >> 16) & 0xfU;
	u_h = (req->sampling_factors >> 12) & 0xfU;
	u_v = (req->sampling_factors >> 8) & 0xfU;
	v_h = (req->sampling_factors >> 4) & 0xfU;
	v_v = req->sampling_factors & 0xfU;
	if ((req->sampling_factors >> 24) != 0U)
		return -EINVAL;
	if ((y_h != 1U && y_h != 2U) || (y_v != 1U && y_v != 2U))
		return -EINVAL;

	switch (req->src_fmt) {
	case CT1105_JPGD_SRC_YUV400:
		if (u_h || u_v || v_h || v_v || y_h != y_v)
			return -EINVAL;
		break;
	case CT1105_JPGD_SRC_YUV420:
	case CT1105_JPGD_SRC_YUV422_21:
	case CT1105_JPGD_SRC_YUV422_12:
	case CT1105_JPGD_SRC_YUV444:
		if (!u_h || u_h > 2U || !u_v || u_v > 2U || u_h != v_h || u_v != v_v)
			return -EINVAL;
		/* Hi3798CV200 JPGD silicon erratum: Y=2x2, U=1x2, V=1x2 unsupported */
		if (y_h == 2U && y_v == 2U && u_h == 1U && u_v == 2U)
			return -EOPNOTSUPP;
		if (req->src_fmt == CT1105_JPGD_SRC_YUV444 && u_h == 1U && u_v == 2U)
			return -EOPNOTSUPP;
		break;
	default:
		return -EINVAL;
	}

	out_w = req->width >> req->scale_shift;
	out_h = req->height >> req->scale_shift;
	if (!out_w || !out_h)
		return -EINVAL;

	switch (req->out_fmt) {
	case CT1105_JPGD_OUT_RGBA8888:
		bpp = 4U;
		xrgb_code = 0x100U;
		break;
	case CT1105_JPGD_OUT_BGRA8888:
		bpp = 4U;
		xrgb_code = 0x000U;
		break;
	case CT1105_JPGD_OUT_RGB565:
		bpp = 2U;
		xrgb_code = 0x400U;
		break;
	case CT1105_JPGD_OUT_RGB888:
		bpp = 3U;
		xrgb_code = 0x700U;
		break;
	case CT1105_JPGD_OUT_BGR888:
		bpp = 3U;
		xrgb_code = 0x600U;
		break;
	case CT1105_JPGD_OUT_NV21:
		if (req->src_fmt == CT1105_JPGD_SRC_YUV400 || req->scale_shift > 2U)
			return -EOPNOTSUPP;
		if (out_w < 2U || out_h < 2U || !req->dst_uv_ptr)
			return -EINVAL;
		if (req->crop_x || req->crop_y ||
		    (req->crop_w && req->crop_w != out_w) ||
		    (req->crop_h && req->crop_h != out_h))
			return -EINVAL;
		crop_w = out_w & ~1U;
		crop_h = out_h & ~1U;
		if (req->dst_y_stride < crop_w || req->dst_uv_stride < crop_w)
			return -EINVAL;
		bpp = 1U;
		break;
	case CT1105_JPGD_OUT_GRAY8:
		if (req->src_fmt != CT1105_JPGD_SRC_YUV400)
			return -EOPNOTSUPP;
		if (req->crop_x || req->crop_y ||
		    (req->crop_w && req->crop_w != out_w) ||
		    (req->crop_h && req->crop_h != out_h))
			return -EINVAL;
		crop_w = out_w;
		crop_h = out_h;
		if (req->dst_y_stride < crop_w)
			return -EINVAL;
		bpp = 1U;
		break;
	default:
		return -EINVAL;
	}

	if (req->out_fmt <= CT1105_JPGD_OUT_BGR888) {
		if (req->src_fmt == CT1105_JPGD_SRC_YUV400 || req->scale_shift != 0U)
			return -EOPNOTSUPP;
		if (req->crop_x >= out_w || req->crop_y >= out_h)
			return -EINVAL;
		crop_w = req->crop_w ? req->crop_w : (out_w - req->crop_x);
		crop_h = req->crop_h ? req->crop_h : (out_h - req->crop_y);
		if (!crop_w || !crop_h ||
		    crop_w > out_w - req->crop_x || crop_h > out_h - req->crop_y)
			return -EINVAL;
		if (req->dst_y_stride < crop_w * bpp)
			return -EINVAL;
	}

	for (i = 0; i < ARRAY_SIZE(req->quant_tab); i++) {
		u32 q = req->quant_tab[i];

		if ((q >> 24) != 0U || !(q & 0xffU) ||
		    !((q >> 8) & 0xffU) || !((q >> 16) & 0xffU))
			return -EINVAL;
	}

	*mcu_w_out = (y_h == 1U) ? DIV_ROUND_UP(req->width, 8U) : DIV_ROUND_UP(req->width, 16U);
	*mcu_h_out = (y_v == 1U) ? DIV_ROUND_UP(req->height, 8U) : DIV_ROUND_UP(req->height, 16U);
	*out_w_out = out_w;
	*out_h_out = out_h;
	*crop_w_out = crop_w;
	*crop_h_out = crop_h;
	*bpp_out = bpp;
	*xrgb_code_out = xrgb_code;
	return 0;
}

static int ct1105_jpgd_decode(struct ct1105_gfx_engine *eng, struct ct1105_jpgd_req *req)
{
	struct ct1105_gfxdec_dev *g = eng->parent;
	u32 mcu_w, mcu_h, out_w, out_h, crop_w, crop_h, bpp, xrgb_code;
	u32 min_single, y_hw_stride, y_mcu_h, uv_mcu_h;
	size_t off_min, off_stream, off_y, off_uv;
	size_t min_slot, stream_slot, y_bytes, uv_bytes = 0, total_arena;
	bool is_xrgb;
	ktime_t t0;
	u64 elapsed_ns;
	unsigned long wait_rc;
	unsigned int i;
	int ret;

	atomic64_inc(&eng->calls);
	req->out_hw_us = 0;
	req->out_int_status = 0;

	ret = ct1105_jpgd_validate(req, &mcu_w, &mcu_h, &out_w, &out_h,
				   &crop_w, &crop_h, &bpp, &xrgb_code);
	if (ret) {
		atomic64_inc(&eng->err);
		return ret;
	}
	if (!g->hw_present) {
		atomic64_inc(&eng->err);
		return -ENODEV;
	}

	is_xrgb = req->out_fmt <= CT1105_JPGD_OUT_BGR888;
	min_single = mcu_w * 128U;
	min_slot = is_xrgb ? ALIGN((size_t)min_single * 2U, 256UL) : 0UL;
	stream_slot = ALIGN((size_t)req->stream_len + 256UL, 256UL);

	if (is_xrgb) {
		y_hw_stride = ALIGN(crop_w * bpp, 64U);
		y_bytes = (size_t)y_hw_stride * crop_h;
	} else {
		y_hw_stride = ALIGN(out_w, 64U);
		y_mcu_h = ALIGN(out_h, 16U);
		y_bytes = (size_t)y_hw_stride * y_mcu_h;
		if (req->out_fmt == CT1105_JPGD_OUT_NV21) {
			uv_mcu_h = y_mcu_h / 2U;
			uv_bytes = (size_t)y_hw_stride * uv_mcu_h;
		}
	}
	if (y_bytes + uv_bytes > CT1105_JPGD_MAX_OUTPUT_BYTES) {
		atomic64_inc(&eng->err);
		return -ENOMEM;
	}

	off_min = 0;
	off_stream = off_min + min_slot;
	off_y = off_stream + stream_slot;
	off_uv = off_y + ALIGN(y_bytes, 256UL);
	total_arena = off_uv + ALIGN(uv_bytes, 256UL);

	cancel_delayed_work(&eng->idle_work);
	mutex_lock(&eng->lock);
	if (eng->suspended) {
		ret = -EBUSY;
		goto out_unlock;
	}

	ret = ct1105_gfx_arena_ensure_locked(eng, total_arena);
	if (ret)
		goto out_unlock;

	if (copy_from_user((u8 *)eng->arena_virt + off_stream,
			   u64_to_user_ptr(req->stream_ptr), req->stream_len)) {
		ret = -EFAULT;
		goto out_unlock;
	}
	/* Trailing EOI + zero guard so JPGD prefetch never reads uninitialized bytes */
	memset((u8 *)eng->arena_virt + off_stream + req->stream_len, 0,
	       stream_slot - req->stream_len);

	if (min_slot)
		dma_sync_single_for_device(g->dev, eng->arena_phys + off_min,
					   min_slot, DMA_BIDIRECTIONAL);
	dma_sync_single_for_device(g->dev, eng->arena_phys + off_stream,
				   stream_slot, DMA_TO_DEVICE);
	dma_sync_single_for_device(g->dev, eng->arena_phys + off_y,
				   total_arena - off_y, DMA_FROM_DEVICE);

	reinit_completion(&eng->done);
	eng->last_int = 0;
	t0 = ktime_get();

	ct1105_jpgd_clock_on_reset(g);

	writel(req->src_fmt, eng->base + JPGD_REG_PICTYPE);
	writel(mcu_w | (mcu_h << 16), eng->base + JPGD_REG_PICSIZE);
	writel(req->sampling_factors, eng->base + JPGD_REG_SAMPLINGFACTOR);
	writel(req->restart_interval, eng->base + JPGD_REG_DRI);

	for (i = 0; i < 64U; i++)
		writel_relaxed(req->quant_tab[i], eng->base + JPGD_REG_QUANT + i * 4U);
	for (i = 0; i < 12U; i++)
		writel_relaxed(req->huff_dc_tab[i], eng->base + JPGD_REG_HDCTABLE + i * 4U);
	for (i = 0; i < 8U; i++)
		writel_relaxed(req->huff_ac_min[i], eng->base + JPGD_REG_HACMINTABLE + i * 4U);
	for (i = 0; i < 8U; i++)
		writel_relaxed(req->huff_ac_base[i], eng->base + JPGD_REG_HACBASETABLE + i * 4U);
	for (i = 0; i < 176U; i++)
		writel_relaxed(req->huff_ac_sym[i], eng->base + JPGD_REG_HACSYMTABLE + i * 4U);

	/* Stream DMA window (64B-aligned STADDR..ENDADDR enclosing STADD..ENDADD) */
	writel((u32)(eng->arena_phys + off_stream), eng->base + JPGD_REG_STADDR);
	writel((u32)(eng->arena_phys + off_stream + stream_slot), eng->base + JPGD_REG_ENDADDR);
	writel((u32)(eng->arena_phys + off_stream), eng->base + JPGD_REG_STADD);
	writel((u32)(eng->arena_phys + off_stream + req->stream_len), eng->base + JPGD_REG_ENDADD);

	writel((u32)(eng->arena_phys + off_y), eng->base + JPGD_REG_YSTADDR);
	if (is_xrgb) {
		u32 dummy_stride = ALIGN(out_w, 64U);
		u32 end_x = req->crop_x + crop_w - 1U;
		u32 end_y = req->crop_y + crop_h - 1U;

		writel((dummy_stride << 16) | dummy_stride, eng->base + JPGD_REG_STRIDE);
		writel(y_hw_stride, eng->base + JPGD_REG_ARGBOUTSTRIDE);
		writel(req->crop_x | (req->crop_y << 16), eng->base + JPGD_REG_OUTSTARTPOS);
		writel(end_x | (end_y << 16), eng->base + JPGD_REG_OUTENDPOS);
		writel((u32)req->alpha, eng->base + JPGD_REG_ALPHA);
		writel((u32)(eng->arena_phys + off_min), eng->base + JPGD_REG_MINADDR);
		writel((u32)(eng->arena_phys + off_min + min_single), eng->base + JPGD_REG_MINADDR1);
		writel(0x38U, eng->base + JPGD_REG_SCALE);
		writel(xrgb_code, eng->base + JPGD_REG_OUTTYPE);
	} else {
		writel((y_hw_stride << 16) | y_hw_stride, eng->base + JPGD_REG_STRIDE);
		if (req->out_fmt == CT1105_JPGD_OUT_NV21) {
			writel((u32)(eng->arena_phys + off_uv), eng->base + JPGD_REG_UVSTADDR);
			writel(0x4U, eng->base + JPGD_REG_OUTTYPE);
		} else {
			writel(0x0U, eng->base + JPGD_REG_OUTTYPE);
		}
		writel(0x3cU | req->scale_shift, eng->base + JPGD_REG_SCALE);
	}

	writel(JPGD_INT_ALL_MASK, eng->base + JPGD_REG_INT);
	writel(JPGD_INTMASK_ENABLE, eng->base + JPGD_REG_INTMASK);
	writel(JPGD_RESUME_EOF, eng->base + JPGD_REG_RESUME);
	wmb();
	writel(JPGD_START_TRIGGER, eng->base + JPGD_REG_START);

	wait_rc = wait_for_completion_timeout(&eng->done, msecs_to_jiffies(GFXDEC_TIMEOUT_MS));
	elapsed_ns = ktime_to_ns(ktime_sub(ktime_get(), t0));
	req->out_int_status = eng->last_int;
	req->out_hw_us = (u32)div_u64(elapsed_ns + 500ULL, 1000ULL);

	ct1105_jpgd_clock_off(g);

	if (!wait_rc) {
		ret = -ETIMEDOUT;
		goto out_unlock;
	}
	if (!(eng->last_int & JPGD_INT_FINISH) || (eng->last_int & (JPGD_INT_ERROR | JPGD_INT_CONTINUE))) {
		ret = -EIO;
		goto out_unlock;
	}

	dma_sync_single_for_cpu(g->dev, eng->arena_phys + off_y,
				total_arena - off_y, DMA_FROM_DEVICE);
	ret = ct1105_copy_rows_to_user(u64_to_user_ptr(req->dst_y_ptr), req->dst_y_stride,
				       (const u8 *)eng->arena_virt + off_y, y_hw_stride,
				       crop_w * bpp, crop_h);
	if (!ret && req->out_fmt == CT1105_JPGD_OUT_NV21) {
		ret = ct1105_copy_rows_to_user(u64_to_user_ptr(req->dst_uv_ptr), req->dst_uv_stride,
					       (const u8 *)eng->arena_virt + off_uv, y_hw_stride,
					       crop_w, crop_h / 2U);
	}

out_unlock:
	if (!eng->suspended && eng->arena_virt)
		mod_delayed_work(system_wq, &eng->idle_work,
				 msecs_to_jiffies(GFXDEC_IDLE_RELEASE_MS));
	mutex_unlock(&eng->lock);

	if (!ret) {
		atomic64_inc(&eng->ok);
		atomic64_add(elapsed_ns, &eng->hw_ns);
	} else {
		atomic64_inc(&eng->err);
	}
	return ret;
}

static int ct1105_pngd_validate(const struct ct1105_pngd_req *req, u32 *raw_bpp_bits_out)
{
	u32 raw_bits = 0;

	if (req->reserved0 || req->reserved1)
		return -EINVAL;
	if (!req->stream_ptr || !req->dst_ptr)
		return -EINVAL;
	if (req->stream_len < 12U || req->stream_len > CT1105_PNGD_MAX_STREAM_BYTES)
		return -EINVAL;
	if (req->width < CT1105_PNGD_MIN_DIM || req->width > CT1105_PNGD_MAX_DIM ||
	    req->height < CT1105_PNGD_MIN_DIM || req->height > CT1105_PNGD_MAX_DIM)
		return -EINVAL;
	if (req->transform & ~PNGD_VALID_TRANSFORM_MASK)
		return -EINVAL;

	switch (req->color_fmt) {
	case CT1105_PNGD_COLOR_GRAY:
		if (req->bit_depth != 1U && req->bit_depth != 2U && req->bit_depth != 4U &&
		    req->bit_depth != 8U && req->bit_depth != 16U)
			return -EINVAL;
		raw_bits = req->bit_depth;
		break;
	case CT1105_PNGD_COLOR_RGB:
		if (req->bit_depth != 8U && req->bit_depth != 16U)
			return -EINVAL;
		raw_bits = (u32)req->bit_depth * 3U;
		break;
	case CT1105_PNGD_COLOR_CLUT:
		if (req->bit_depth != 1U && req->bit_depth != 2U &&
		    req->bit_depth != 4U && req->bit_depth != 8U)
			return -EINVAL;
		raw_bits = req->bit_depth;
		break;
	case CT1105_PNGD_COLOR_GRAY_ALPHA:
		if (req->bit_depth != 8U && req->bit_depth != 16U)
			return -EINVAL;
		raw_bits = (u32)req->bit_depth * 2U;
		break;
	case CT1105_PNGD_COLOR_RGBA:
		if (req->bit_depth != 8U && req->bit_depth != 16U)
			return -EINVAL;
		raw_bits = (u32)req->bit_depth * 4U;
		break;
	default:
		return -EINVAL;
	}

	if (!req->out_row_bytes || req->out_row_bytes > req->width * 8U ||
	    req->dst_stride < req->out_row_bytes)
		return -EINVAL;

	*raw_bpp_bits_out = raw_bits;
	return 0;
}

static int ct1105_pngd_decode(struct ct1105_gfx_engine *eng, struct ct1105_pngd_req *req)
{
	struct ct1105_gfxdec_dev *g = eng->parent;
	u32 raw_bpp_bits = 0, flt_bytes, hw_stride;
	u16 trns_r, trns_g, trns_b;
	size_t off_rdc, off_flt, off_stream, off_out;
	size_t flt_slot, stream_slot, out_bytes, total_arena;
	ktime_t t0;
	u64 elapsed_ns;
	unsigned long wait_rc;
	int ret;

	atomic64_inc(&eng->calls);
	req->out_hw_us = 0;
	req->out_int_status = 0;

	ret = ct1105_pngd_validate(req, &raw_bpp_bits);
	if (ret) {
		atomic64_inc(&eng->err);
		return ret;
	}
	if (!g->hw_present) {
		atomic64_inc(&eng->err);
		return -ENODEV;
	}

	flt_bytes = ALIGN(DIV_ROUND_UP(req->width * raw_bpp_bits, 8U), 16U);
	if (flt_bytes < 64U)
		flt_bytes = 64U;
	flt_slot = ALIGN((size_t)flt_bytes, 256UL);
	stream_slot = ALIGN((size_t)req->stream_len + 256UL, 256UL);
	hw_stride = ALIGN(req->out_row_bytes, 64U);
	out_bytes = (size_t)hw_stride * req->height;
	if (out_bytes > CT1105_PNGD_MAX_OUTPUT_BYTES) {
		atomic64_inc(&eng->err);
		return -ENOMEM;
	}

	off_rdc = 0;
	off_flt = off_rdc + PNGD_RDC_WINDOW_BYTES;
	off_stream = off_flt + flt_slot;
	off_out = off_stream + stream_slot;
	total_arena = off_out + ALIGN(out_bytes, 256UL);

	trns_r = req->trns_r;
	trns_g = req->trns_g;
	trns_b = req->trns_b;
	if (req->color_fmt == CT1105_PNGD_COLOR_GRAY) {
		if (req->bit_depth < 8U && (req->transform & CT1105_PNGD_TF_GRAY124_TO_8)) {
			if (req->bit_depth == 1U)
				trns_b *= 0xffU;
			else if (req->bit_depth == 2U)
				trns_b *= 0x55U;
			else
				trns_b *= 0x11U;
		}
		trns_r = trns_b;
		trns_g = trns_b;
	}

	cancel_delayed_work(&eng->idle_work);
	mutex_lock(&eng->lock);
	if (eng->suspended) {
		ret = -EBUSY;
		goto out_unlock;
	}

	ret = ct1105_gfx_arena_ensure_locked(eng, total_arena);
	if (ret)
		goto out_unlock;

	if (copy_from_user((u8 *)eng->arena_virt + off_stream,
			   u64_to_user_ptr(req->stream_ptr), req->stream_len)) {
		ret = -EFAULT;
		goto out_unlock;
	}
	memset((u8 *)eng->arena_virt + off_stream + req->stream_len, 0,
	       stream_slot - req->stream_len);
	memset((u8 *)eng->arena_virt + off_flt, 0, flt_bytes);

	dma_sync_single_for_device(g->dev, eng->arena_phys + off_rdc,
				   PNGD_RDC_WINDOW_BYTES + flt_slot,
				   DMA_BIDIRECTIONAL);
	dma_sync_single_for_device(g->dev, eng->arena_phys + off_stream,
				   stream_slot, DMA_TO_DEVICE);
	dma_sync_single_for_device(g->dev, eng->arena_phys + off_out,
				   total_arena - off_out, DMA_FROM_DEVICE);

	reinit_completion(&eng->done);
	eng->last_int = 0;
	t0 = ktime_get();

	ct1105_pngd_clock_on_reset(g);

	/* Note: PNG_SIZE_U packs height in bits [12:0] and width in bits [28:16] */
	writel((req->height & 0x1fffU) | ((req->width & 0x1fffU) << 16),
	       eng->base + PNGD_REG_SIZE);
	writel(((u32)req->bit_depth & 0x1fU) | (((u32)req->color_fmt & 0x7U) << 8),
	       eng->base + PNGD_REG_TYPE);
	writel(req->transform, eng->base + PNGD_REG_TRANSFORM);
	writel(((u32)trns_r << 16) | trns_g, eng->base + PNGD_REG_TRANS_COLOR0);
	writel(((u32)req->filler << 16) | trns_b, eng->base + PNGD_REG_TRANS_COLOR1);

	writel((u32)(eng->arena_phys + off_rdc), eng->base + PNGD_REG_RDC_STADDR);
	writel((u32)(eng->arena_phys + off_flt), eng->base + PNGD_REG_FLT_STADDR);
	writel((u32)(eng->arena_phys + off_flt + flt_bytes - 1U), eng->base + PNGD_REG_FLT_ENDADDR);

	writel((u32)(eng->arena_phys + off_out), eng->base + PNGD_REG_FINAL_STADDR);
	writel(hw_stride, eng->base + PNGD_REG_STRIDE);

	writel((u32)(eng->arena_phys + off_stream), eng->base + PNGD_REG_BITBUF_STADDR);
	writel((u32)(eng->arena_phys + off_stream + stream_slot - 1U),
	       eng->base + PNGD_REG_BITBUF_ENDADDR);
	writel((u32)(eng->arena_phys + off_stream), eng->base + PNGD_REG_BITSTREAM_STADDR);
	writel((u32)(eng->arena_phys + off_stream + req->stream_len - 1U),
	       eng->base + PNGD_REG_BITSTREAM_ENDADDR);

	writel(PNGD_MMU_BYPASS_ALL, eng->base + PNGD_REG_MMU_BYPASS);
	writel(0xffff0000U, eng->base + PNGD_REG_ERR_MODE);
	writel(0xffffffffU, eng->base + PNGD_REG_INT);
	writel((u32)~PNGD_INT_RESUME, eng->base + PNGD_REG_INT_MASK);
	wmb();
	writel(0x1U, eng->base + PNGD_REG_DEC_START);

	wait_rc = wait_for_completion_timeout(&eng->done, msecs_to_jiffies(GFXDEC_TIMEOUT_MS));
	elapsed_ns = ktime_to_ns(ktime_sub(ktime_get(), t0));
	req->out_int_status = eng->last_int;
	req->out_hw_us = (u32)div_u64(elapsed_ns + 500ULL, 1000ULL);

	ct1105_pngd_clock_off(g);

	if (!wait_rc) {
		ret = -ETIMEDOUT;
		goto out_unlock;
	}
	if (!(eng->last_int & PNGD_INT_FINISH) ||
	    (eng->last_int & (PNGD_INT_ERROR | PNGD_INT_HIGH_ERR_MASK))) {
		ret = -EIO;
		goto out_unlock;
	}

	dma_sync_single_for_cpu(g->dev, eng->arena_phys + off_out,
				total_arena - off_out, DMA_FROM_DEVICE);
	ret = ct1105_copy_rows_to_user(u64_to_user_ptr(req->dst_ptr), req->dst_stride,
				       (const u8 *)eng->arena_virt + off_out, hw_stride,
				       req->out_row_bytes, req->height);

out_unlock:
	if (!eng->suspended && eng->arena_virt)
		mod_delayed_work(system_wq, &eng->idle_work,
				 msecs_to_jiffies(GFXDEC_IDLE_RELEASE_MS));
	mutex_unlock(&eng->lock);

	if (!ret) {
		atomic64_inc(&eng->ok);
		atomic64_add(elapsed_ns, &eng->hw_ns);
	} else {
		atomic64_inc(&eng->err);
	}
	return ret;
}

static void ct1105_gfxdec_fill_stats(struct ct1105_gfxdec_dev *g,
				     struct ct1105_gfxdec_stats *st)
{
	memset(st, 0, sizeof(*st));
	st->jpgd_calls = (u64)atomic64_read(&g->jpgd.calls);
	st->jpgd_ok = (u64)atomic64_read(&g->jpgd.ok);
	st->jpgd_err = (u64)atomic64_read(&g->jpgd.err);
	st->jpgd_irqs = (u64)atomic64_read(&g->jpgd.irqs);
	st->jpgd_hw_ns = (u64)atomic64_read(&g->jpgd.hw_ns);
	st->pngd_calls = (u64)atomic64_read(&g->pngd.calls);
	st->pngd_ok = (u64)atomic64_read(&g->pngd.ok);
	st->pngd_err = (u64)atomic64_read(&g->pngd.err);
	st->pngd_irqs = (u64)atomic64_read(&g->pngd.irqs);
	st->pngd_hw_ns = (u64)atomic64_read(&g->pngd.hw_ns);
	st->jpgd_cma_bytes = READ_ONCE(g->jpgd.arena_size);
	st->pngd_cma_bytes = READ_ONCE(g->pngd.arena_size);
}

static long ct1105_gfxdec_common_ioctl(struct ct1105_gfxdec_dev *g,
				       unsigned int cmd, void __user *uarg)
{
	switch (cmd) {
	case CT1105_GFXDEC_IOC_GET_CAPS: {
		struct ct1105_gfxdec_caps caps = {
			.abi_version = CT1105_GFXDEC_ABI_VERSION,
			.engine_mask = 0x3U | (g->hw_present ? BIT(31) : 0U),
			.jpgd_max_width = CT1105_JPGD_MAX_DIM,
			.jpgd_max_height = CT1105_JPGD_MAX_DIM,
			.pngd_max_width = CT1105_PNGD_MAX_DIM,
			.pngd_max_height = CT1105_PNGD_MAX_DIM,
			.max_stream_bytes = CT1105_JPGD_MAX_STREAM_BYTES,
			.max_output_bytes = CT1105_JPGD_MAX_OUTPUT_BYTES,
		};

		if (copy_to_user(uarg, &caps, sizeof(caps)))
			return -EFAULT;
		return 0;
	}
	case CT1105_GFXDEC_IOC_GET_STATS: {
		struct ct1105_gfxdec_stats st;

		ct1105_gfxdec_fill_stats(g, &st);
		if (copy_to_user(uarg, &st, sizeof(st)))
			return -EFAULT;
		return 0;
	}
	default:
		return -ENOTTY;
	}
}

static long ct1105_jpgd_ioctl(struct file *filp, unsigned int cmd, unsigned long arg)
{
	struct ct1105_gfxdec_dev *g = g_gfxdec;
	void __user *uarg = (void __user *)arg;
	struct ct1105_jpgd_req *req;
	int ret;

	(void)filp;
	if (!g)
		return -ENODEV;
	if (cmd == CT1105_JPGD_IOC_DECODE) {
		req = memdup_user(uarg, sizeof(*req));
		if (IS_ERR(req))
			return PTR_ERR(req);
		ret = ct1105_jpgd_decode(&g->jpgd, req);
		if (copy_to_user(uarg, req, sizeof(*req)) && !ret)
			ret = -EFAULT;
		kfree(req);
		return ret;
	}
	return ct1105_gfxdec_common_ioctl(g, cmd, uarg);
}

static long ct1105_pngd_ioctl(struct file *filp, unsigned int cmd, unsigned long arg)
{
	struct ct1105_gfxdec_dev *g = g_gfxdec;
	void __user *uarg = (void __user *)arg;
	struct ct1105_pngd_req *req;
	int ret;

	(void)filp;
	if (!g)
		return -ENODEV;
	if (cmd == CT1105_PNGD_IOC_DECODE) {
		req = memdup_user(uarg, sizeof(*req));
		if (IS_ERR(req))
			return PTR_ERR(req);
		ret = ct1105_pngd_decode(&g->pngd, req);
		if (copy_to_user(uarg, req, sizeof(*req)) && !ret)
			ret = -EFAULT;
		kfree(req);
		return ret;
	}
	return ct1105_gfxdec_common_ioctl(g, cmd, uarg);
}

static const struct file_operations ct1105_jpgd_fops = {
	.owner = THIS_MODULE,
	.unlocked_ioctl = ct1105_jpgd_ioctl,
	.compat_ioctl = compat_ptr_ioctl,
};

static const struct file_operations ct1105_pngd_fops = {
	.owner = THIS_MODULE,
	.unlocked_ioctl = ct1105_pngd_ioctl,
	.compat_ioctl = compat_ptr_ioctl,
};

static ssize_t stats_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct ct1105_gfxdec_dev *g = dev_get_drvdata(dev);
	struct ct1105_gfxdec_stats st;

	(void)attr;
	ct1105_gfxdec_fill_stats(g, &st);
	return sysfs_emit(buf,
			  "hw_present=%u\n"
			  "jpgd_calls=%llu jpgd_ok=%llu jpgd_err=%llu jpgd_irqs=%llu jpgd_hw_ns=%llu jpgd_cma=%llu\n"
			  "pngd_calls=%llu pngd_ok=%llu pngd_err=%llu pngd_irqs=%llu pngd_hw_ns=%llu pngd_cma=%llu\n",
			  g->hw_present ? 1U : 0U,
			  st.jpgd_calls, st.jpgd_ok, st.jpgd_err, st.jpgd_irqs, st.jpgd_hw_ns, st.jpgd_cma_bytes,
			  st.pngd_calls, st.pngd_ok, st.pngd_err, st.pngd_irqs, st.pngd_hw_ns, st.pngd_cma_bytes);
}
static DEVICE_ATTR_RO(stats);

static int ct1105_gfxdec_map_gic_spi(u32 spi)
{
	struct device_node *gic;
	struct irq_fwspec fwspec = {};
	unsigned int virq;

	gic = of_find_compatible_node(NULL, NULL, "arm,gic-400");
	if (!gic)
		gic = of_find_compatible_node(NULL, NULL, "arm,cortex-a15-gic");
	if (!gic)
		return -ENODEV;

	fwspec.fwnode = of_fwnode_handle(gic);
	fwspec.param_count = 3;
	fwspec.param[0] = 0U; /* GIC_SPI */
	fwspec.param[1] = spi;
	fwspec.param[2] = IRQ_TYPE_LEVEL_HIGH;
	virq = irq_create_fwspec_mapping(&fwspec);
	of_node_put(gic);
	return virq ? (int)virq : -EINVAL;
}

static void ct1105_gfx_engine_init(struct ct1105_gfxdec_dev *g,
				   struct ct1105_gfx_engine *eng,
				   const char *name,
				   const struct file_operations *fops)
{
	eng->parent = g;
	eng->name = name;
	eng->irq = -1;
	mutex_init(&eng->lock);
	spin_lock_init(&eng->irq_lock);
	init_completion(&eng->done);
	INIT_DELAYED_WORK(&eng->idle_work, ct1105_gfx_idle_work_fn);
	eng->misc.minor = MISC_DYNAMIC_MINOR;
	eng->misc.name = name;
	eng->misc.fops = fops;
	eng->misc.parent = g->dev;
	eng->misc.mode = 0666;
}

static int ct1105_gfxdec_suspend(struct device *dev)
{
	struct ct1105_gfxdec_dev *g = dev_get_drvdata(dev);

	if (!g)
		return 0;
	cancel_delayed_work_sync(&g->jpgd.idle_work);
	cancel_delayed_work_sync(&g->pngd.idle_work);

	mutex_lock(&g->jpgd.lock);
	g->jpgd.suspended = true;
	ct1105_jpgd_clock_off(g);
	ct1105_gfx_arena_free_locked(&g->jpgd);
	mutex_unlock(&g->jpgd.lock);

	mutex_lock(&g->pngd.lock);
	g->pngd.suspended = true;
	ct1105_pngd_clock_off(g);
	ct1105_gfx_arena_free_locked(&g->pngd);
	mutex_unlock(&g->pngd.lock);
	return 0;
}

static int ct1105_gfxdec_resume(struct device *dev)
{
	struct ct1105_gfxdec_dev *g = dev_get_drvdata(dev);

	if (!g)
		return 0;
	mutex_lock(&g->jpgd.lock);
	g->jpgd.suspended = false;
	mutex_unlock(&g->jpgd.lock);

	mutex_lock(&g->pngd.lock);
	g->pngd.suspended = false;
	mutex_unlock(&g->pngd.lock);
	return 0;
}

static DEFINE_SIMPLE_DEV_PM_OPS(ct1105_gfxdec_pm, ct1105_gfxdec_suspend, ct1105_gfxdec_resume);

static int ct1105_gfxdec_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct ct1105_gfxdec_dev *g;
	int ret;

	BUILD_BUG_ON(sizeof(struct ct1105_gfxdec_caps) != 32);
	BUILD_BUG_ON(sizeof(struct ct1105_gfxdec_stats) != 96);
	BUILD_BUG_ON(sizeof(struct ct1105_jpgd_req) != 1168);
	BUILD_BUG_ON(sizeof(struct ct1105_pngd_req) != 64);

	g = devm_kzalloc(dev, sizeof(*g), GFP_KERNEL);
	if (!g)
		return -ENOMEM;

	g->dev = dev;
	spin_lock_init(&g->crg_lock);
	g->hw_present = of_machine_is_compatible("kaonmedia,ct1105-sb");

	ret = dma_coerce_mask_and_coherent(dev, DMA_BIT_MASK(30));
	if (ret)
		ret = dma_coerce_mask_and_coherent(dev, DMA_BIT_MASK(32));
	if (ret)
		return ret;

	ct1105_gfx_engine_init(g, &g->jpgd, JPGD_DEV_NAME, &ct1105_jpgd_fops);
	ct1105_gfx_engine_init(g, &g->pngd, PNGD_DEV_NAME, &ct1105_pngd_fops);

	if (g->hw_present) {
		g->crg = devm_ioremap(dev, PERI_CRG_PHYS_BASE, PERI_CRG_MAP_SIZE);
		g->jpgd.base = devm_ioremap(dev, JPGD_PHYS_BASE, JPGD_MAP_SIZE);
		g->pngd.base = devm_ioremap(dev, PNGD_PHYS_BASE, PNGD_MAP_SIZE);
		if (!g->crg || !g->jpgd.base || !g->pngd.base)
			return -ENOMEM;

		/* Enforce idle clock-gating before requesting GIC SPI lines */
		ct1105_jpgd_clock_off(g);
		ct1105_pngd_clock_off(g);

		g->jpgd.irq = ct1105_gfxdec_map_gic_spi(JPGD_GIC_SPI);
		if (g->jpgd.irq < 0)
			return g->jpgd.irq;
		g->pngd.irq = ct1105_gfxdec_map_gic_spi(PNGD_GIC_SPI);
		if (g->pngd.irq < 0)
			return g->pngd.irq;

		ret = devm_request_irq(dev, g->jpgd.irq, ct1105_jpgd_isr, 0,
				       JPGD_DEV_NAME, &g->jpgd);
		if (ret)
			return ret;
		ret = devm_request_irq(dev, g->pngd.irq, ct1105_pngd_isr, 0,
				       PNGD_DEV_NAME, &g->pngd);
		if (ret)
			return ret;
	}

	g_gfxdec = g;
	platform_set_drvdata(pdev, g);

	ret = misc_register(&g->jpgd.misc);
	if (ret) {
		g_gfxdec = NULL;
		return ret;
	}
	ret = misc_register(&g->pngd.misc);
	if (ret) {
		misc_deregister(&g->jpgd.misc);
		g_gfxdec = NULL;
		return ret;
	}
	if (device_create_file(dev, &dev_attr_stats) == 0)
		g->stats_sysfs = true;

	dev_info(dev,
		 "Hi3798CV200 JPGD+PNGD stateless decoders ready (/dev/%s irq=%d, /dev/%s irq=%d, hw=%d, idle clock gated)\n",
		 JPGD_DEV_NAME, g->jpgd.irq, PNGD_DEV_NAME, g->pngd.irq, g->hw_present ? 1 : 0);
	return 0;
}

static void ct1105_gfxdec_remove(struct platform_device *pdev)
{
	struct ct1105_gfxdec_dev *g = platform_get_drvdata(pdev);

	if (!g)
		return;
	if (g->stats_sysfs) {
		device_remove_file(&pdev->dev, &dev_attr_stats);
		g->stats_sysfs = false;
	}
	misc_deregister(&g->pngd.misc);
	misc_deregister(&g->jpgd.misc);
	g_gfxdec = NULL;

	cancel_delayed_work_sync(&g->jpgd.idle_work);
	cancel_delayed_work_sync(&g->pngd.idle_work);

	mutex_lock(&g->jpgd.lock);
	ct1105_jpgd_clock_off(g);
	ct1105_gfx_arena_free_locked(&g->jpgd);
	mutex_unlock(&g->jpgd.lock);

	mutex_lock(&g->pngd.lock);
	ct1105_pngd_clock_off(g);
	ct1105_gfx_arena_free_locked(&g->pngd);
	mutex_unlock(&g->pngd.lock);
}

static void ct1105_gfxdec_shutdown(struct platform_device *pdev)
{
	(void)ct1105_gfxdec_suspend(&pdev->dev);
}

static struct platform_driver ct1105_gfxdec_driver = {
	.probe = ct1105_gfxdec_probe,
	.remove = ct1105_gfxdec_remove,
	.shutdown = ct1105_gfxdec_shutdown,
	.driver = {
		.name = DRV_NAME,
		.pm = pm_sleep_ptr(&ct1105_gfxdec_pm),
	},
};

static int __init ct1105_gfxdec_init(void)
{
	struct platform_device_info info = {
		.name = DRV_NAME,
		.id = PLATFORM_DEVID_NONE,
		.dma_mask = DMA_BIT_MASK(30),
	};
	int ret;

	if (!of_machine_is_compatible("kaonmedia,ct1105-sb") &&
	    !of_machine_is_compatible("linux,dummy-virt"))
		return 0;

	ret = platform_driver_register(&ct1105_gfxdec_driver);
	if (ret)
		return ret;

	g_gfxdec_pdev = platform_device_register_full(&info);
	if (IS_ERR(g_gfxdec_pdev)) {
		ret = PTR_ERR(g_gfxdec_pdev);
		g_gfxdec_pdev = NULL;
		platform_driver_unregister(&ct1105_gfxdec_driver);
		return ret;
	}
	return 0;
}
device_initcall(ct1105_gfxdec_init);

MODULE_DESCRIPTION("Kaonmedia CT1105-SB Hi3798CV200 Stateless JPGD & PNGD Hardware Decoder Driver");
MODULE_LICENSE("GPL");
