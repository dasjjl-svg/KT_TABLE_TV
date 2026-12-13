"""Exercise actual ALSA speaker transitions using a fault-injecting I2C/GPIO bus."""
import re
import unittest

from test_tx2_playback import DRIVER, run_harness


class SpeakerLifecycleTests(unittest.TestCase):
    def test_kernel_tables_match_reviewed_stock_analog_profile(self):
        manual = (DRIVER.parents[2] / "experimental-aiao-amp/amp_core.c").read_text()
        for name, size in (("analog", 17), ("off", 4)):
            def pairs(text, symbol):
                body = text.split(symbol + "[] = {", 1)[1].split("};", 1)[0]
                return re.findall(r"\{(0x[\da-f]+), (0x[\da-f]+)\}", body)

            production = pairs(DRIVER.read_text(), "ct1105_amp_" + name)
            self.assertEqual(len(production), size)
            self.assertEqual(production, pairs(manual, " " + name))

    def test_only_hardware_progress_can_arm_and_sleep_paths_wait_for_off(self):
        src = DRIVER.read_text()

        def body(signature):
            return src.split(signature + "(", 1)[1].split("\n}", 1)[0]

        poll = body("static enum hrtimer_restart ct1105_aiao_timer_fn")
        self.assertEqual(poll.count("ct1105_speaker_tick_locked("), 1)
        self.assertLess(poll.index("delta_bytes > published"), poll.index("ct1105_speaker_stop_locked"))
        self.assertLess(poll.index("ct1105_start_primed_tx_locked"),
                        poll.index("ct1105_speaker_tick_locked(chip, delta_bytes != 0"))
        self.assertLess(poll.index("ct1105_speaker_tick_locked"), poll.index("if (!chip->hw_tx_active)"))
        trigger = body("static int ct1105_pcm_trigger")
        for stop in ("STOP", "PAUSE_PUSH", "SUSPEND"):
            self.assertLess(trigger.index("case SNDRV_PCM_TRIGGER_" + stop),
                            trigger.index("ct1105_speaker_stop_locked"))
        for fn in ("static int ct1105_pcm_close", "static int ct1105_pcm_sync_stop",
                   "static void ct1105_speaker_quiesce"):
            self.assertIn("flush_work(&chip->speaker_work)", body(fn))
        for fn in ("static void ct1105_aiao_remove", "static void ct1105_audio_shutdown",
                   "static int ct1105_audio_suspend"):
            self.assertIn("ct1105_speaker_quiesce(", body(fn))

    def test_qualification_cancel_faults_shutdown_and_rearming(self):
        src = DRIVER.read_text()
        transitions = src[src.index("static const struct reg_sequence ct1105_amp_analog[]"):
                          src.index("static enum hrtimer_restart ct1105_aiao_timer_fn(")]
        bits = "\n".join(line for line in src.splitlines() if line.startswith("#define TX_CTRL_"))
        run_harness(PRELUDE + bits + "\n" + MOCK_BUS + transitions + CASES)


PRELUDE = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <errno.h>
typedef uint32_t u32;
typedef uint64_t u64;
typedef long long ktime_t;
#define BIT(i) (1U << (i))
#define GENMASK(hi, lo) ((~0U >> (31 - (hi))) & (~0U << (lo)))
#define FIELD_PREP(m,v) (((v) << __builtin_ctz(m)) & (m))
#define FIELD_GET(m,v) (((v) & (m)) >> __builtin_ctz(m))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define READ_ONCE(v) (v)
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define spin_lock_irqsave(l,f) do { (void)(l); (f) = 0; } while (0)
#define spin_unlock_irqrestore(l,f) do { (void)(l); (void)(f); } while (0)
#define dev_err_ratelimited(...) ((void)0)
#define TX_DSP_CTRL 0
#define TX_BUFF_RPTR 1
#define AIAO_LOW24 0x00ffffffU
#define HW_RING_BYTES 65536U
#define readl(p) (*(p))
static ktime_t now;
#define ktime_get() now
#define ktime_ms_delta(a,b) ((a)-(b))
struct reg_sequence { unsigned int reg, def; };
struct regmap { unsigned char reg[256]; };
struct gpio_desc { int value; };
struct ct1105_amp { struct regmap *map; struct gpio_desc *input_select; };
struct work_struct { int pending; };
struct ct1105_aiao_chip {
    struct ct1105_amp *amp;
    struct work_struct speaker_work;
    u64 speaker_epoch, speaker_on_epoch;
    ktime_t speaker_progress;
    bool speaker_blocked, speaker_suspended, speaker_wanted, speaker_off, speaker_warm;
    bool running, hw_tx_active, hw_tx_started, master_switch;
    int pcm_vol[2], master_vol[2], lock;
    u32 *aiao;
    u32 hw_last_rptr, hw_wptr;
};
static void schedule_work(struct work_struct *work) { work->pending = 1; }
static struct ct1105_aiao_chip chip;
static void ct1105_speaker_stop_locked(struct ct1105_aiao_chip *chip);
"""

MOCK_BUS = r"""
static struct regmap map;
static struct gpio_desc gpio;
static struct ct1105_amp amp = {&map, &gpio};
static u32 regs[2];
#define tx regs[TX_DSP_CTRL]
static int transactions, fail_at, cancel_at, corrupt_at, released, powered_off;
static unsigned int settled_ms;
static bool bus_down;
static int exhaust_at;
static void ct1105_amp_settle_ms(unsigned int ms) {
    /* Cold Class-D H-bridge settle must happen while upstream TX and 0x0e=0x0f are muted. */
    assert(tx & TX_CTRL_MUTE_EN);
    assert(map.reg[0x0e] == 0x0f && map.reg[0x10] == 0x10 && gpio.value == 0);
    settled_ms += ms;
}
static int transfer(void) {
    ++transactions;
    /* I2C and GPIO transitions must never run with an open upstream path. */
    assert(tx & TX_CTRL_MUTE_EN);
    if (transactions == exhaust_at) regs[TX_BUFF_RPTR] = chip.hw_wptr;
    if (transactions == cancel_at) ct1105_speaker_stop_locked(&chip);
    return (bus_down || transactions == fail_at) ? -EIO : 0;
}
static int regmap_write(struct regmap *m, unsigned reg, unsigned value) {
    int rc = transfer();
    if (rc) return rc;
    if (reg == 0x0e && value == 0x30) {
        /* Unmuting 0x0e=0x30 is forbidden before the 250 ms cold H-bridge settle. */
        assert(settled_ms >= 250 && chip.speaker_warm);
    }
    m->reg[reg] = value;
    if (reg == 0x10 && value == 0) ++powered_off;
    return 0;
}
static int regmap_read(struct regmap *m, unsigned reg, unsigned *value) {
    int rc = transfer();
    if (rc) return rc;
    *value = m->reg[reg] ^ (transactions == corrupt_at);
    return 0;
}
static int gpiod_direction_output(struct gpio_desc *g, int v) {
    int rc = transfer();
    if (!rc) g->value = v;
    return rc;
}
static int gpiod_get_value_cansleep(struct gpio_desc *g) {
    int rc = transfer();
    return rc ? rc : (g->value ^ (transactions == corrupt_at));
}
static void ct1105_rmw(u32 *base, unsigned reg, u32 mask, u32 value) {
    base[reg] = (base[reg] & ~mask) | (value & mask);
    if (!(base[reg] & TX_CTRL_MUTE_EN)) {
        assert(chip.speaker_wanted && !chip.speaker_suspended);
        assert(settled_ms >= 250 && chip.speaker_warm);
        assert(map.reg[0x0e] == 0x30 && map.reg[0x10] == 0x10 && gpio.value == 0);
        ++released;
    }
}
"""

CASES = r"""
static void reset(void) {
    memset(&chip, 0, sizeof chip);
    memset(&map, 0, sizeof map);
    gpio.value = 1;
    chip.amp = &amp; chip.aiao = regs;
    chip.hw_wptr = 1024; regs[TX_BUFF_RPTR] = 4;
    chip.speaker_epoch = 1;
    chip.running = chip.hw_tx_active = chip.hw_tx_started = true;
    chip.master_switch = true; chip.master_vol[0] = chip.pcm_vol[0] = 1;
    chip.speaker_off = true; map.reg[0x0e] = 0xaf;
    tx = 0x10347903U;  /* enabled, muted, verified 0 dB and stock fade */
    now = 42; bus_down = false;
    transactions = fail_at = cancel_at = corrupt_at = exhaust_at = released = powered_off = 0;
    settled_ms = 0;
}
static void drain(void) {
    unsigned loops = 0;
    while (chip.speaker_work.pending) {
        assert(++loops <= 4);
        chip.speaker_work.pending = 0;
        ct1105_speaker_work(&chip.speaker_work);
    }
}
static void progress(void) {
    ct1105_speaker_tick_locked(&chip, true, now);
}
static void stopped_off(void) {
    assert(chip.speaker_off && !chip.speaker_warm && (tx & TX_CTRL_MUTE_EN));
    assert(map.reg[0x0e] == 0xaf && map.reg[0x10] == 0);
}
static void stopped_warm(void) {
    assert(chip.speaker_warm && !chip.speaker_off && (tx & TX_CTRL_MUTE_EN));
    assert(map.reg[0x0e] == 0x0f && map.reg[0x10] == 0x10 && gpio.value == 0);
}
static void stopped_quiet(void) {
    assert(tx & TX_CTRL_MUTE_EN);
    if (chip.speaker_warm)
        stopped_warm();
    else
        stopped_off();
}
static void suspend_quiesce(void) {
    if (!chip.speaker_suspended)
        ct1105_speaker_stop_locked(&chip);
    chip.speaker_suspended = true;
    schedule_work(&chip.speaker_work);
    drain();
    stopped_off();
}
int main(void) {
    reset();
    ct1105_speaker_tick_locked(&chip, false, now);
    assert(!chip.speaker_work.pending);
    for (unsigned i = 0; i < 10; ++i) {
        reset();
        switch (i) {
        case 0: chip.amp = NULL; break;
        case 1: chip.hw_tx_started = false; break;
        case 2: tx &= ~TX_CTRL_VOLUME; break;
        case 3: tx |= TX_CTRL_BYPASS; break;
        case 4: tx &= ~TX_CTRL_ENABLE; break;
        case 5: chip.master_switch = false; break;
        case 6: chip.pcm_vol[0] = 0; break;
        case 7: chip.speaker_suspended = true; break;
        case 8: tx &= ~TX_CTRL_MUTE_FADE_EN; break;
        case 9: tx &= ~TX_CTRL_FADE_IN_RATE; break;
        }
        progress(); drain(); stopped_off(); assert(transactions == 0);
    }

    /* Cold startup settles 250 ms while soft-muted; runtime stop/mute keeps H-bridge warm! */
    reset(); progress(); drain();
    int startup = transactions;
    assert(startup == 29 && settled_ms == 250 && released == 1 && !chip.speaker_off && chip.speaker_warm);
    assert(powered_off == 0);
    progress(); drain(); assert(transactions == startup);

    /* Idle stall soft-mutes (0x0e=0x0f) WITHOUT powering off Class-D H-bridge (0x10=0x10). */
    now += 201;
    ct1105_speaker_tick_locked(&chip, false, now);
    assert(tx & TX_CTRL_MUTE_EN);
    drain(); stopped_warm(); assert(powered_off == 0);

    /* Subsequent audio unmutes warmly (0x0e=0x30) with zero additional cold settle or pop. */
    progress(); drain();
    assert(released == 2 && settled_ms == 250 && powered_off == 0);

    /* Coalesced STOP + START re-arms via warm soft-mute -> warm soft-unmute without power-cycling. */
    ct1105_speaker_stop_locked(&chip);
    assert(tx & TX_CTRL_MUTE_EN);
    ++chip.speaker_epoch;
    progress(); drain();
    assert(released == 3 && powered_off == 0 && chip.speaker_warm);

    /* MasterPlaybackSwitch mute also keeps H-bridge warm (0x0e=0x0f), matching stock adacmon. */
    chip.master_switch = false;
    ct1105_speaker_tick_locked(&chip, false, now);
    drain(); stopped_warm(); assert(powered_off == 0);
    chip.master_switch = true;
    progress(); drain(); assert(released == 4 && powered_off == 0);

    /* Deep suspend/shutdown/remove quiesce executes full ct1105_amp_off (0x0e=0xaf, 0x10=0x00). */
    suspend_quiesce();
    assert(powered_off == 1);

    /* Every bus failure during cold bring-up escalates to verified OFF and blocks speaker. */
    for (int phase = 1; phase <= startup; ++phase) {
        reset(); fail_at = phase; progress(); drain();
        stopped_off(); assert(released == 0 && chip.speaker_blocked);
        progress(); drain(); assert(released == 0);
        reset(); cancel_at = phase; progress(); drain();
        stopped_quiet(); assert(released == 0);
    }

    /* Mismatched successful reads at shutdown/power/settle/unmute and GPIO selection -> verified OFF. */
    int reads[] = {1, 2, 4, 6, 24, 25, 26, 27, 29};
    for (unsigned i = 0; i < ARRAY_SIZE(reads); ++i) {
        reset(); corrupt_at = reads[i]; progress(); drain(); stopped_off();
        assert(released == 0 && chip.speaker_blocked);
    }

    /* Stream exhaustion mid-startup cancels cleanly and re-arms once new PCM frames arrive. */
    for (int phase = 1; phase <= startup; ++phase) {
        reset(); exhaust_at = phase; progress(); drain();
        stopped_quiet(); assert(released == 0 && !chip.speaker_blocked);
        chip.hw_wptr += 512; progress(); drain(); assert(released == 1);
    }

    unsigned invalid[] = {1024, 1028, 3, 65536};
    for (unsigned i = 0; i < ARRAY_SIZE(invalid); ++i) {
        reset(); regs[TX_BUFF_RPTR] = invalid[i]; progress(); drain();
        stopped_off(); assert(released == 0 && transactions == 0);
    }

    reset(); chip.hw_last_rptr = 65532; chip.hw_wptr = 12; regs[TX_BUFF_RPTR] = 0;
    progress(); drain(); assert(released == 1);
    reset(); progress(); now += 201; drain();
    stopped_off(); assert(!chip.speaker_wanted && released == 0);
    progress(); drain(); assert(released == 1);
    reset(); progress(); chip.master_switch = false; drain(); stopped_off();
    assert(released == 0);

    /* Any bus failure during warm soft-mute immediately escalates to full ct1105_amp_off. */
    reset(); progress(); drain(); ct1105_speaker_stop_locked(&chip);
    int mute_start = transactions;
    drain(); stopped_warm();
    int mute_ops = transactions - mute_start;
    for (int phase = 1; phase <= mute_ops; ++phase) {
        reset(); progress(); drain(); ct1105_speaker_stop_locked(&chip);
        fail_at = transactions + phase;
        drain(); stopped_off(); assert(released == 1 && chip.speaker_blocked);
    }

    /* Any bus failure during deep suspend power-down retries into verified OFF. */
    reset(); progress(); drain();
    chip.speaker_suspended = true; schedule_work(&chip.speaker_work);
    int off_start = transactions;
    drain(); stopped_off();
    int off_ops = transactions - off_start;
    for (int phase = 1; phase <= off_ops; ++phase) {
        reset(); progress(); drain();
        chip.speaker_suspended = true; schedule_work(&chip.speaker_work);
        fail_at = transactions + phase;
        drain(); stopped_off(); assert(released == 1);
    }

    /* A warm restart with an unknown latched amp (!speaker_off && !speaker_warm) must pass through verified OFF. */
    reset(); chip.speaker_off = false; chip.speaker_warm = false; map.reg[0x0e] = 0x30; map.reg[0x10] = 0x10;
    bus_down = true; progress(); drain();
    assert(released == 0 && !chip.speaker_off && !chip.speaker_warm && chip.speaker_blocked);
    bus_down = false; ct1105_speaker_stop_locked(&chip); drain(); stopped_off();
    ++chip.speaker_epoch; chip.speaker_blocked = false; progress(); drain();
    assert(released == 1);

    /* Total bus loss during runtime stop leaves TX muted and recovers to verified OFF once bus returns. */
    reset(); progress(); drain(); ct1105_speaker_stop_locked(&chip);
    bus_down = true; drain();
    assert(!chip.speaker_off && !chip.speaker_warm && !chip.speaker_wanted && (tx & TX_CTRL_MUTE_EN));
    bus_down = false; ct1105_speaker_stop_locked(&chip); drain(); stopped_off();
}
"""

if __name__ == "__main__":
    unittest.main()
