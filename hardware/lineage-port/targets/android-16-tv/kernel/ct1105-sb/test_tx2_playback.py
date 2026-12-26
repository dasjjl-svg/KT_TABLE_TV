"""Exercise the driver's PCM publication and startup helpers with fake DMA and MMIO."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

DRIVER = Path(__file__).parent / "drivers/snd_ct1105_aiao.c"


def run_harness(code):
    with tempfile.TemporaryDirectory() as temporary:
        build = Path(temporary)
        source = build / "test.c"
        source.write_text(code)
        exe = build / "test"
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                        str(source), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


class TxPublicationTests(unittest.TestCase):
    def test_disconnect_drains_users_before_stopping_dma_and_freeing_card_private_data(self):
        source = DRIVER.read_text()
        cleanup = source.split("static void ct1105_aiao_remove(", 1)[1].split("\n}", 1)[0]
        disconnect = cleanup.index("snd_card_disconnect_sync(chip->card)")
        free = cleanup.index("snd_card_free(chip->card)")
        for action in ("hrtimer_cancel(&chip->timer)", "hrtimer_cancel(&chip->cap_timer)",
                       "ct1105_tx2_ensure_stopped(chip)", "ct1105_rx0_ensure_stopped(chip)"):
            self.assertLess(disconnect, cleanup.index(action))
            self.assertLess(cleanup.index(action), free)
        self.assertFalse(cleanup[free:].split(";", 1)[1].strip())
        for window in ("aiao", "crg", "peri"):
            self.assertIn(f"chip->{window} = devm_ioremap(&chip->pdev->dev,", source)

    def test_reset_gain_is_programmed_before_first_primed_start(self):
        src = DRIVER.read_text()
        def section(first, following):
            begin = src.index(first)
            return src[begin:src.index(following, begin)]

        # Compile the whole domain-init function, both programming tables, its
        # register updater and the same start helper used by the PCM trigger.
        definitions = section("#define PERI_PHYS_BASE", "static int hw_aiao_enable")
        layout = section("enum ct1105_mmio_reg", "struct ct1105_aiao_chip {")
        programming = section("static const struct ct1105_reg_step aiao_clock_steps_48k",
                              "static bool ct1105_hw_wanted")
        stopped = section("static int ct1105_tx2_ensure_stopped(", "static int ct1105_rx0_ensure_stopped(")
        setup = section("static int ct1105_aiao_domain_init_48k(", "/* The ALSA producer")
        prime = section("static void ct1105_start_primed_tx_locked(", "/*")
        hardware = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint32_t u32;
typedef uint8_t u8;
struct ct1105_aiao_chip {
    void *amp;
    void *peri, *crg, *aiao;
    bool domain_ready, domain_failed, hw_tx_started;
    u32 hw_wptr;
};
#define __iomem
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define BIT(i) (1U << (i))
#define GENMASK(hi, lo) ((~0U >> (31 - (hi))) & (~0U << (lo)))
#define FIELD_PREP(mask, v) (((v) << __builtin_ctz(mask)) & (mask))
#define readl(p) (*(u32 *)(p))
#define writel(v, p) (*(u32 *)(p) = (v))
#define devm_ioremap(...) NULL
#define ct1105_hw_wanted(chip) true
#define ct1105_poll_aiao_reset_ready(chip, value) 0
#define ct1105_cx20921_ensure_awake() ((void)0)
#define ct1105_rx0_clock_init_16k(chip) ((void)0)
#define ct1105_apply_adac_volume_locked(chip) ((void)0)
#define mb() ((void)0)
#define udelay(...) ((void)0)
#define msleep(...) ((void)0)
#define usleep_range(...) ((void)0)
#define pr_info(...) ((void)0)
#define pr_warn(...) ((void)0)
"""
        cases = r"""
int main(void) {
    u32 aiao[AIAO_PHYS_SIZE / 4] = {0};
    u32 peri[PERI_PHYS_SIZE / 4] = {0}, crg[CRG_PHYS_SIZE / 4] = {0};
    struct ct1105_aiao_chip chip = {.aiao = aiao, .peri = peri, .crg = crg};
    u32 *tx = &aiao[0x2204 / 4];
    const u32 untouched = BIT(25) | BIT(29);  /* unrelated bit + stopped acknowledgment */
    aiao[0x0c / 4] = 1;
    *tx = untouched | BIT(27);  /* zero gain, DSP bypassed */
    assert(ct1105_aiao_domain_init_48k(&chip) == 0 && chip.domain_ready);
    /* Raw independent encoding: gain=0x79, fade-in/out=4/3, fade enabled. */
    assert(*tx == (untouched | 0x00347903U));  /* disabled, muted, bypass clear */
    ct1105_start_primed_tx_locked(&chip, 0);
    assert(!chip.hw_tx_started && *tx == (untouched | 0x00347903U));
    chip.hw_wptr = 4;  /* one published S16 stereo frame */
    ct1105_start_primed_tx_locked(&chip, 0);
    assert(chip.hw_tx_started && *tx == (untouched | 0x10347902U));
    chip.amp = &chip;
    chip.hw_tx_started = false;
    *tx = untouched | 0x00347903U;
    ct1105_start_primed_tx_locked(&chip, 0);
    assert(chip.hw_tx_started && *tx == (untouched | 0x10347903U));
}
"""
        run_harness(hardware + definitions + layout + programming + stopped + setup + prime + cases)

    def test_dma_publication_and_priming(self):
        src = DRIVER.read_text()
        start = src.index("static void ct1105_feed_hw_ring_locked(")
        end = src.index("/*", src.index("static void ct1105_start_primed_tx_locked(", start))
        helpers = src[start:end]
        defines = "\n".join(
            line for line in src.splitlines()
            if line.startswith(("#define HW_RING_", "#define CT1105_FRAME_BYTES", "#define TX_CTRL_MUTE_EN"))
        )
        harness = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef int16_t s16;
typedef uint32_t u32;
typedef long long ktime_t;
typedef unsigned long snd_pcm_uframes_t;
#define BIT(n) (1U << (n))
#define smp_load_acquire(p) (*(p))
#define frames_to_bytes(rt, n) ((n) * CT1105_FRAME_BYTES)
#define min2(a,b) ((a) < (b) ? (a) : (b))
#define min3(a,b,c) min2(min2(a,b),c)
#define min_t(t,a,b) min2((t)(a),(t)(b))
#define TX_BUFF_WPTR 1
#define TX_DSP_CTRL 2
#define TX_CTRL_ENABLE BIT(28)
#define AIAO_LOW24 0xffffff
struct control { snd_pcm_uframes_t appl_ptr; };
struct snd_pcm_runtime {
    unsigned char *dma_area;
    snd_pcm_uframes_t buffer_size, boundary;
    struct control *control;
};
struct ct1105_aiao_chip {
    void *amp;
    unsigned char *hw_ring_area;
    snd_pcm_uframes_t alsa_feed_frame;
    u32 hw_wptr;
    void *aiao;
    bool hw_tx_started;
    bool has_audible_pcm;
    ktime_t last_audible_pcm_kt;
};
static int wptr_writes, starts, barriers;
static u32 published;
static void dma_wmb(void) { ++barriers; }
static void ct1105_rmw(void *mmio, u32 reg, u32 mask, u32 value) {
    (void)mmio;
    if (reg == TX_BUFF_WPTR) {
        assert(mask == AIAO_LOW24 && barriers == ++wptr_writes);
        published = value;
    } else {
        assert(reg == TX_DSP_CTRL && mask == (TX_CTRL_ENABLE | TX_CTRL_MUTE_EN) && value == TX_CTRL_ENABLE);
        ++starts;
    }
}
"""
        cases = r"""
int main(void) {
    uint32_t alsa[64], hw[HW_RING_BYTES / 4];
    struct control control = {0};
    struct snd_pcm_runtime r = {(unsigned char *)alsa, 64, 256, &control};
    struct ct1105_aiao_chip c = {.hw_ring_area = (unsigned char *)hw};
    for (unsigned i = 0; i < 64; ++i) alsa[i] = 0x12340000U + i;
    memset(hw, 0xff, sizeof(hw));
    assert(TX_CTRL_MUTE_EN == 1);

    ct1105_feed_hw_ring_locked(&c, &r, 0, HW_RING_PRIME_BYTES, 100);
    ct1105_start_primed_tx_locked(&c, 0);
    assert(!starts && !wptr_writes && !c.has_audible_pcm);
    /* Near-zero dithering (|s| <= 2) must not mark PCM audible; real samples must. */
    alsa[0] = 0x0002fffeU; /* L=-2, R=+2 */
    control.appl_ptr = 1;
    ct1105_feed_hw_ring_locked(&c, &r, 0, HW_RING_PRIME_BYTES, 111);
    assert(!c.has_audible_pcm && c.alsa_feed_frame == 1);
    alsa[0] = 0x12340000U;
    c.alsa_feed_frame = 0;
    c.hw_wptr = 0;
    wptr_writes = barriers = 0;
    memset(hw, 0xff, sizeof(hw));
    control.appl_ptr = 3;
    ct1105_feed_hw_ring_locked(&c, &r, 0, HW_RING_PRIME_BYTES, 222);
    assert(c.has_audible_pcm && c.last_audible_pcm_kt == 222);
    assert(published == 12 && c.alsa_feed_frame == 3 && hw[3] == UINT32_MAX);
    assert(!memcmp(hw, alsa, 12));
    ct1105_start_primed_tx_locked(&c, 0);
    ct1105_start_primed_tx_locked(&c, 0);
    assert(starts == 1);
    ct1105_feed_hw_ring_locked(&c, &r, 0, HW_RING_TARGET_AHEAD, 223);
    assert(wptr_writes == 1);

    /* Full ALSA buffer whose end offset equals its start; also wrap both
       rings and the ALSA absolute boundary within the same publication. */
    c.alsa_feed_frame = 248;
    c.hw_wptr = HW_RING_BYTES - 12;
    control.appl_ptr = 56;
    ct1105_feed_hw_ring_locked(&c, &r, HW_RING_BYTES - 12, HW_RING_TARGET_AHEAD, 300);
    assert(c.alsa_feed_frame == 56 && published == 244);
    for (unsigned i = 0; i < 64; ++i)
        assert(hw[(HW_RING_BYTES / 4 - 3 + i) % (HW_RING_BYTES / 4)] == alsa[(56 + i) % 64]);

    /* A 12-byte target permits just one new frame once four bytes drain. */
    c.alsa_feed_frame = 0;
    c.hw_wptr = 12;
    control.appl_ptr = 40;
    ct1105_feed_hw_ring_locked(&c, &r, 4, 12, 400);
    assert(c.hw_wptr == 16 && c.alsa_feed_frame == 1);
    int count = wptr_writes;
    control.appl_ptr = 0; /* stale or rewound behind the published cursor */
    ct1105_feed_hw_ring_locked(&c, &r, 16, 12, 401);
    assert(wptr_writes == count);
    control.appl_ptr = r.boundary + 1;
    ct1105_feed_hw_ring_locked(&c, &r, 16, 12, 402);
    assert(wptr_writes == count);

    /* Stream across multiple complete 64 KiB DMA rings. The application may
       overwrite its ring only after the corresponding samples are consumed. */
    c.alsa_feed_frame = 0;
    c.hw_wptr = 0;
    c.hw_tx_started = false;
    unsigned accepted = 0, consumed = 0, copied = 0;
    for (unsigned tick = 0; tick < 16000; ++tick) {
        unsigned produce = min2((tick * 7) % 33, 64 - (accepted - consumed));
        for (unsigned i = 0; i < produce; ++i)
            alsa[(accepted + i) % 64] = accepted + i + 0x550000U;
        accepted += produce;
        control.appl_ptr = accepted % r.boundary;
        u32 read_pos = (consumed * 4) % HW_RING_BYTES;
        u32 write_before = c.hw_wptr;
        ct1105_feed_hw_ring_locked(&c, &r, read_pos, HW_RING_TARGET_AHEAD, 500 + tick);
        copied += ((c.hw_wptr - write_before) & (HW_RING_BYTES - 1)) / 4;
        assert(consumed <= copied && copied <= accepted);
        unsigned drain = min2((tick * 11) % 27, copied - consumed);
        for (unsigned i = 0; i < drain; ++i)
            assert(hw[(consumed + i) % (HW_RING_BYTES / 4)] == consumed + i + 0x550000U);
        consumed += drain;
    }
    assert(consumed > 6 * HW_RING_BYTES / 4);
}
"""
        run_harness(defines + "\n" + harness + helpers + cases)


if __name__ == "__main__":
    unittest.main()
