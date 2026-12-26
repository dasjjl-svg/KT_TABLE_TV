"""Exercise the front-panel filter compiled from the real kernel source on a host."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
DRIVER = (HERE / 'drivers/hisi_ct1105_usb_init.c').read_text()
LAYOUT = (HERE.parents[1] / 'device/kaon/ct1105_sb_android16/hw/ct1105-keys.kl').read_text()
STUBS = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;
enum { KEY_RESERVED=0, KEY_VOLUMEUP=115, KEY_VOLUMEDOWN=114,
       KEY_POWER=116, KEY_VIDEO_NEXT=241 };
struct input_dev { int events[8]; int n; int syncs; };
static void input_report_key(struct input_dev *in, int code, int value) {
    assert(in->n < 8 && in->n == in->syncs);
    in->events[in->n++] = value ? code : -code;
}
static void input_sync(struct input_dev *in) { ++in->syncs; }
"""
HARNESS = r"""
int main(void) {
    struct panel_button b = {0};
    struct panel_msp m = {0};
    struct input_dev in = {0};
    #define tick(t,irq,id,blocked) panel_step(&m, &in, irq, id, blocked, (u32)(t))
    #define reset() do { m = (struct panel_msp){0}; in = (struct input_dev){0}; } while(0)
    #define idle() do { tick(0,0,0,0); tick(24,0,0,0); } while(0)
    #define press(id) do { tick(40,1,id,0); tick(52,1,0,0); tick(64,1,0,0); } while(0)
    #define release() do { tick(90,0,0,0); tick(114,0,0,0); } while(0)
    #define pair(code) assert(in.n==2 && in.syncs==2 && in.events[0]==code && in.events[1]==-(code))

    // Idle must be stable, debounce contact bounce and survive a millisecond wrap.
    assert(!panel_edge(&b,1,0) && !panel_edge(&b,1,40));
    assert(!panel_edge(&b,0,50) && !panel_edge(&b,0,74));
    assert(!panel_edge(&b,1,86) && !panel_edge(&b,0,98));
    assert(!panel_edge(&b,1,UINT32_MAX-10));
    assert(!panel_edge(&b,1,2) && panel_edge(&b,1,14)==1);
    assert(!panel_edge(&b,1,1000) && panel_edge(&b,-1,1010)==-1);
    assert(!panel_edge(&b,1,1020) && !panel_edge(&b,1,1050));

    // No synthetic power key on initial boot, a glitch, or a stuck INT#.
    press(1); release(); assert(!in.n);
    reset(); idle(); tick(40,1,1,0); tick(52,0,0,0); release(); assert(!in.n);
    reset(); idle(); tick(40,1,2,0); tick(52,0,0,0); release(); pair(KEY_VOLUMEDOWN);
    reset(); idle(); tick(40,1,4,0); tick(52,0,0,0); release(); pair(KEY_VOLUMEUP);
    reset(); idle(); tick(40,1,4,0); tick(52,-1,0,0); release(); assert(!in.n);
    reset(); idle(); tick(40,1,2,0); tick(52,0,0,1); release(); assert(!in.n);
    reset(); idle(); press(1); tick(2000,0,0,0); tick(2030,0,0,0); assert(!in.n);
    reset(); idle(); press(1); tick(10000,1,0,0); tick(10021,0,0,0); tick(10042,0,0,0); assert(!in.n);
    reset(); idle(); press(1); assert(!in.n); release(); pair(KEY_POWER);

    // No power event if any direct button overlaps even briefly, or INT# fails.
    reset(); idle(); tick(40,1,1,1); tick(64,1,1,0); release(); assert(!in.n);
    reset(); idle(); press(1); tick(70,1,0,1); release(); assert(!in.n);
    reset(); idle(); press(1); tick(70,-1,0,0); release(); assert(!in.n);
    for (int id=0; id<256; id++) {
        if (id==1 || id==2 || id==4 || id==8) continue;
        reset(); idle(); press(id); release(); assert(!in.n);
    }
    reset(); idle(); press(3); tick(80,1,1,0); release(); assert(!in.n);
    reset(); idle(); press(8); release(); pair(KEY_VIDEO_NEXT);

    // Only volume stays down. A release, a failed read or 5 seconds clears it once.
    reset(); idle(); press(2); assert(in.n==1 && in.events[0]==114); release(); pair(114);
    reset(); idle(); press(4); tick(80,-1,0,0); release(); pair(115);
    reset(); idle(); press(4); tick(5070,1,0,0); tick(5090,1,1,0);
    tick(5110,0,0,0); tick(5134,0,0,0); pair(115);
    reset(); idle(); press(-1); tick(81,1,2,0); release(); pair(114);
    return 0;
}
"""


class FrontKeys(unittest.TestCase):
    def test_filter(self):
        segment = DRIVER.split('/* Start of host-tested input filter. */')[1].split(
            '/* End of host-tested input filter. */')[0]
        constants = '\n'.join(re.findall(r'^#define PANEL_\w+_MS .+$', DRIVER, re.M))
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'panel'
            subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra',
                            '-Werror', '-x', 'c', '-', '-o', str(exe)],
                           text=True, input=STUBS+constants+'\n'+segment+HARNESS, check=True)
            subprocess.run([str(exe)], check=True)

    def test_board_wiring(self):
        self.assertIn('#define PANEL_NAME "ct1105-keys"', DRIVER)
        for pin, name, code in [(5, 'video', 'KEY_VIDEO_NEXT'), (6, 'mic', 'KEY_MICMUTE'),
                                (7, 'pair', 'KEY_BLUETOOTH')]:
            self.assertIn(f'GPIO_LOOKUP("f8b22000.gpio", {pin}, "{name}", GPIO_ACTIVE_LOW)', DRIVER)
            self.assertIn('{ "' + name + '", ' + code + ' }', DRIVER)
        self.assertIn('GPIO_LOOKUP("f8004000.gpio", 2, "interrupt", GPIO_ACTIVE_LOW)', DRIVER)
        for pin, name in enumerate(('scl', 'sda')):
            self.assertIn(f'GPIO_LOOKUP("f8004000.gpio", {pin}, "{name}", GPIO_ACTIVE_HIGH)', DRIVER)
            self.assertIn(f'devm_gpiod_get(dev, "{name}", GPIOD_IN)', DRIVER)
        self.assertIn('IRQF_TRIGGER_RISING | IRQF_TRIGGER_FALLING', DRIVER)
        self.assertIn('panel_identify(&st->bus)', DRIVER)
        self.assertIn('irq > 0 && st->identified', DRIVER)
        self.assertIn('regmap_read(sc, 0x44, &sel)', DRIVER)
        self.assertNotIn('regmap_write(', DRIVER)
        self.assertNotIn('regmap_update_bits(', DRIVER)
        self.assertNotIn('if (!msp_ok)', DRIVER)
        self.assertNotIn('kernel_restart(', DRIVER)

    def test_android_layout(self):
        entries = [line.split()[1:3] for line in LAYOUT.splitlines() if line.startswith('key ')]
        self.assertEqual(len(entries), 6)
        self.assertEqual(dict(entries), {'114': 'VOLUME_DOWN', '115': 'VOLUME_UP',
                                        '116': 'POWER', '248': 'MUTE',
                                        '237': 'PAIRING', '241': 'HOME'})


if __name__ == '__main__':
    unittest.main()
