from pathlib import Path
import subprocess
import tempfile
import unittest


class VblankTests(unittest.TestCase):
    def test_hardware_watchdog_cadence_and_resynchronization(self):
        driver = (Path(__file__).parent / "drivers/drm_ct1105_vdp.c").read_text()
        start = driver.index("#define VDP_VBLANK_NS")
        end = driver.index("struct ct1105_vdp_device {", start)
        clock = driver[start:end]
        # Drive the same clock used under the IRQ/timer spinlock, with nanosecond input.
        harness = """
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint64_t u64;
""" + clock + """
int main(void)
{
    struct ct1105_vblank_clock clock = {0};
    const u64 period = VDP_VBLANK_NS;
    u64 t = 1000000000ULL;

    assert(ct1105_vdp_vblank_tick(&clock, t, false));
    assert(!ct1105_vdp_vblank_tick(&clock, t + 1, true));
    t += period;
    assert(ct1105_vdp_vblank_tick(&clock, t, true));
    assert(!ct1105_vdp_vblank_tick(&clock, t, false));
    assert(!ct1105_vdp_vblank_tick(&clock, t + 1000, true));
    assert(!ct1105_vdp_vblank_tick(&clock, t + period, false));
    t += 2 * period;
    for (int i = 0; i < 60; ++i) {
        assert(ct1105_vdp_vblank_tick(&clock, t, false));
        t += period;
    }

    /* A real edge too close to the last timer report only restores IRQ priority. */
    assert(!ct1105_vdp_vblank_tick(&clock, t - 1, true));
    assert(!ct1105_vdp_vblank_tick(&clock, t, false));
    t += period;
    assert(ct1105_vdp_vblank_tick(&clock, t - 1, true));
    assert(!ct1105_vdp_vblank_tick(&clock, t, false));
    t += period;
    assert(ct1105_vdp_vblank_tick(&clock, t, true));
    assert(!ct1105_vdp_vblank_tick(&clock, t + VDP_IRQ_TIMEOUT_NS - 1, false));
    assert(ct1105_vdp_vblank_tick(&clock, t + VDP_IRQ_TIMEOUT_NS, false));
    /* Timer wins a same-instant race at takeover. Its report stands on its own. */
    t += VDP_IRQ_TIMEOUT_NS;
    assert(!ct1105_vdp_vblank_tick(&clock, t, true));
    assert(ct1105_vdp_vblank_tick(&clock, t + period, true));
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "check-vblank"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-x", "c",
                            "-", "-o", str(binary)], input=harness, text=True, check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
