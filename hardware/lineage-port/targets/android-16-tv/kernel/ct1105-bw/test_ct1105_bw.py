#!/usr/bin/env python3
"""Host tests for the CT1105-BW device tree, boot images and key driver.

  python3 test_ct1105_bw.py

Most tests use small made-up files. Tests with real files need these variables and are skipped without:
  CT1105_SB_BOOT       ct1105/boot.img of the release
  CT1105_SB_INSTALLER  the ct1105.img that CT1105_BW_INSTALLER was made from
  CT1105_BW_BOOT       boot-bw.img built by make_bw_image.py
  CT1105_BW_INSTALLER  kttvboot.img built by make_bw_image.py
"""
import contextlib
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[5] / "hardware/usb-installer")]
import build_dtb as dt  # noqa: E402
import build_kernel  # noqa: E402
import make_boot_image  # noqa: E402
import make_bw_image as bw  # noqa: E402

ELF = b"\x7fELF" + bytes(14) + b"\xb7\x00" + b"program" * 9


def real(name):
    path = os.environ.get(name)
    if not path:
        raise unittest.SkipTest(f"{name} is not set, no real file to check")
    return Path(path).read_bytes()


def small_tree():
    """A device tree with the nodes that the conversion touches and a few that it must keep."""
    root = dt.Node("")
    root.props.update({"compatible": dt.text(*dt.COMPATIBLE[1:]), "model": dt.text("SB")})
    soc = dt.add(root, "soc@f0000000", {})
    dt.add(soc, "clock-reset-controller@8a22000", {"phandle": dt.cells(3)})
    dt.add(soc, "gpio@8b22000", {"gpio-ranges": dt.cells(7, 0, 16, 5)})
    dt.add(soc, "gpio@8004000", {"status": dt.text("okay")})
    dt.add(soc, "gpio@8b23000", {"phandle": dt.cells(0x17)})
    dt.add(soc, "i2c@8b11000", {"clock-frequency": dt.cells(100000)})
    dt.add(soc, "gpu@9200000", {"reg": dt.cells(0x9200000, 0x4000)})
    dt.add(root, "chosen", {"bootargs": dt.text("mem=1983M blkdevparts=mmcblk0:1M(bootargs1)"),
                            "linux,initrd-start": dt.cells(0x9800000), "linux,initrd-end": dt.cells(0x9800001)})
    dt.add(root, "reserved-memory", {})
    dt.add(root, "cpufreq-ct1105", {"status": dt.text("okay")})
    leds = dt.add(root, "rear-status-leds", {"compatible": dt.text("gpio-leds")})
    for color in ("green", "red"):
        dt.add(leds, "led-" + color, {"label": b"x\0", "gpios": dt.cells(0x17, 6, 0), "default-state": b"on\0",
                                      "retain-state-suspended": b""})
    return dt.serialize(root, [(0, 0x10000)], 0)


def small_ramdisk(body=b"archive!"):
    config = b'androidboot.hardware = "x"\n\0'
    return body + config + struct.pack("<2I", len(config), sum(config)) + bw.BOOTCONFIG_MAGIC


def small_kernel(fill=b"k"):
    return struct.pack("<2I5Q", 0, 0, 0, 1 << 20, 0, 0, 0) + bytes(8) + b"ARMd" + bytes(4) + fill * 5000


def quiet(function, *args):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args)


class DeviceTree(unittest.TestCase):
    def test_serialize_keeps_everything(self):
        blob = small_tree()
        root, memory, cpu = dt.parse(blob)
        self.assertEqual(dt.serialize(root, memory, cpu), blob)
        self.assertEqual(memory, [(0, 0x10000)])

    def test_only_listed_paths_change(self):
        old = small_tree()
        new = dt.build(old)
        self.assertEqual(dt.differences(old, new), (dt.CHANGED, dt.REMOVED, dt.ADDED))
        tree = dt.flatten(dt.parse(new)[0])
        self.assertEqual(tree["/model"], b"Kaonmedia CT1105-BW (Hi3798CV200)\0")
        self.assertEqual(tree["/model"], bw.MODEL)
        self.assertEqual(tree["/i2c-front-panel/scl-gpios"][:4], tree["/soc@f0000000/gpio@8004000/phandle"])
        self.assertEqual(tree["/i2c-front-panel/keys@a/mic-mute-gpios"][:4], tree["/soc@f0000000/gpio@8b22000/phandle"])
        handles = [v for p, v in tree.items() if p.endswith("/phandle")]
        self.assertEqual(len(handles), len(set(handles)))

    def test_another_change_is_refused(self):
        convert = dt.convert

        def careless(root):
            convert(root)
            root.nodes["chosen"].props["bootargs"] = b"mem=2048M\0"

        with mock.patch.object(dt, "convert", careless), self.assertRaises(ValueError):
            dt.build(small_tree())

    def test_released_tree(self):
        old = dt.device_tree_of(real("CT1105_SB_BOOT"))
        self.assertEqual(dt.hashlib.sha256(old).hexdigest(), dt.SB_DTB)
        new = dt.build(old)
        before, after = (dt.flatten(dt.parse(x)[0]) for x in (old, new))
        keep = ("/cpus/", "/cpufreq-ct1105/", "/thermal-zones/", "/opp-table-gpu/", "/regulator-mali-fixed/",
                "/clock-gpu/", "/soc@f0000000/tsensor@8a23000/", "/soc@f0000000/mmc@9830000/", "/chosen/", "/memory@0/")
        for start in keep:
            part = {p: v for p, v in before.items() if p.startswith(start)}
            self.assertTrue(part, start)
            self.assertEqual(part, {p: v for p, v in after.items() if p.startswith(start)})
        self.assertIn(b"blkdevparts=", after["/chosen/bootargs"])

    def test_released_tree_read_by_dtc(self):
        if not shutil.which("dtc"):
            self.skipTest("dtc is not installed on this computer")
        new = dt.build(dt.device_tree_of(real("CT1105_SB_BOOT")))
        subprocess.run(["dtc", "-q", "-I", "dtb", "-O", "dtb", "-o", os.devnull, "-"], input=new, check=True)


class Images(unittest.TestCase):
    def setUp(self):
        self.tree = dt.build(small_tree())
        self.system = bw.boot_image(b"system", small_kernel(), self.tree, bw.system_ramdisk(small_ramdisk()))
        self.installer = bw.boot_image(b"installer", small_kernel(), self.tree,
                                       make_boot_image.installer_ramdisk(small_ramdisk(), ELF))
        self.bl31, self.wifi = b"\x31" * bw.BL31_SIZE, b"\x0f" * bw.STOCK["wifi"][0]
        stock = {"bl31": (len(self.bl31), bw.sha256(self.bl31)), "wifi": (len(self.wifi), bw.sha256(self.wifi))}
        patcher = mock.patch.dict(bw.STOCK, stock)
        patcher.start()
        self.addCleanup(patcher.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def file(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def refused(self, text, image):
        with self.assertRaisesRegex(bw.BadImage, text):
            bw.check(bytes(image))

    def test_layout(self):
        for image, names in ((self.system, ["bl31", "wifi"]), (self.installer, ["bl31"])):
            empty, states = bw.check(image)
            self.assertEqual(empty, image)
            self.assertEqual(list(states), names)
            self.assertEqual(states["bl31"], (16520, "empty"))
            self.assertFalse(any(image[16520:16520 + 36904]))
            self.assertEqual(len(image) % bw.PAGE, 0)
        offset, state = bw.check(self.system)[1]["wifi"]
        self.assertEqual((offset % 4, state), (0, "empty"))
        self.assertTrue(self.system[:offset].endswith(b"board-ct1105-bw.bin\0") or
                        self.system[:offset].rstrip(b"\0").endswith(b"board-ct1105-bw.bin"))
        # The SB part of the ramdisk stays in front, the bootconfig block at the end.
        _, _, start, size = bw.sections(self.system)
        self.assertEqual(self.system[start:start + 8], b"archive!")
        self.assertTrue(self.system[:start + size].endswith(bw.BOOTCONFIG_MAGIC))

    def test_damage_is_found(self):
        kstart, ksize, rstart, rsize = bw.sections(self.system)
        linux = kstart + bw.BL33_AT + 64
        for at in (20, 577, kstart + 40, kstart + bw.BL33_AT + 40, linux + 3000, kstart + ksize - 3, rstart + 2,
                   rstart + rsize - 30):
            image = bytearray(self.system)
            image[at] ^= 1
            with self.subTest(at=at), self.assertRaises(bw.BadImage):
                bw.check(bytes(image))
        for at in (16520, 16520 + 36903, bw.stock_ranges(self.system)["wifi"] + 5):
            image = bytearray(self.system)
            image[at] = 1
            self.refused("holds something else", image)
        self.refused("cut short", self.system[:-bw.PAGE])
        self.refused("32 MiB", self.system.ljust(bw.LIMIT + bw.PAGE, b"\0"))
        self.refused("unexpected data", self.system + b"\1" * bw.PAGE)
        sb = bw.boot_image(b"x", small_kernel(), small_tree(), small_ramdisk())
        self.refused("not an image for CT1105-BW", sb)

    def test_wrong_initrd_end_is_found(self):
        kernel = bw.kernel_section(small_kernel(), self.tree, 5)
        ramdisk = small_ramdisk()
        image = bytearray(bw.boot_image(b"x", small_kernel(), self.tree, ramdisk))
        image[bw.PAGE:bw.PAGE + len(kernel)] = kernel
        image[576:608] = bw.header_id(kernel, ramdisk)
        self.refused("initrd-end", image)

    def test_fill_writes_only_its_range(self):
        path = self.file("boot-bw.img", self.system)
        places = bw.stock_ranges(self.system)
        want = bytearray(self.system)
        for name, data in (("bl31", self.bl31), ("wifi", self.wifi)):
            source = self.file(name + ".bin", data)
            quiet(bw.fill, source, path)
            want[places[name]:places[name] + len(data)] = data
            self.assertEqual(path.read_bytes(), bytes(want))
            quiet(bw.fill, source, path)        # again: nothing changes
            self.assertEqual(path.read_bytes(), bytes(want))
        empty, states = bw.check(path.read_bytes())
        self.assertEqual(empty, self.system)
        self.assertEqual({s for _, s in states.values()}, {"filled"})

    def test_fill_refusals(self):
        good = self.file("bl31.bin", self.bl31)
        cases = [
            (self.file("one-bit.bin", b"\x30" + self.bl31[1:]), self.system, "not a stock file"),
            (self.file("short.bin", self.bl31[:-1]), self.system, "not a stock file"),
            (self.file("zero.bin", bytes(bw.BL31_SIZE)), self.system, "not a stock file"),
            (self.file("wifi.bin", self.wifi), self.installer, "has no place"),
            (good, self.system[:16520] + b"\2" + self.system[16521:], "holds something else"),
            (good, bw.boot_image(b"x", small_kernel(), small_tree(), small_ramdisk()), "not an image for"),
            (good, b"something else", "not an Android boot image"),
        ]
        for source, image, text in cases:
            path = self.file("target.img", image)
            with self.subTest(text=text), self.assertRaisesRegex(bw.BadImage, text):
                quiet(bw.fill, source, path)
            self.assertEqual(path.read_bytes(), image)

    def test_command_line(self):
        sb = self.file("boot.img", bw.boot_image(b"ct1105-emmc", small_kernel(b"s"), small_tree(), small_ramdisk()))
        files = [self.file("Image", small_kernel()), self.file("bw.dtb", self.tree), self.file("installer", ELF)]
        tool = [sys.executable, "-B", bw.__file__]
        out = subprocess.run([*tool, sb, *files, self.folder], stdout=subprocess.PIPE, check=True, text=True).stdout
        self.assertIn("wifi: offset", out)
        self.assertEqual((self.folder / "boot-bw.img").stat().st_size, bw.LIMIT)
        again = subprocess.run([*tool, "--check", self.folder / "boot-bw.img", self.folder / "kttvboot.img"],
                               stdout=subprocess.PIPE, check=True, text=True).stdout
        self.assertEqual(out, again)
        # The stand-in BL31 of these tests is not the pinned one.
        before = (self.folder / "kttvboot.img").read_bytes()
        bad = subprocess.run([*tool, "--fill", self.file("b", self.bl31), self.folder / "kttvboot.img"],
                             stderr=subprocess.PIPE, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("error:", bad.stderr)
        self.assertEqual((self.folder / "kttvboot.img").read_bytes(), before)

    def test_installer_image_or_program(self):
        sb = self.file("boot.img", bw.boot_image(b"ct1105-emmc", small_kernel(b"s"), small_tree(), small_ramdisk()))
        linux, tree = self.file("Image", small_kernel()), self.file("bw.dtb", self.tree)
        program, extra = self.file("installer", ELF), self.file("run-ha", b"other program")
        made = self.folder / "ct1105.img"
        for more in ([], [f"/ct1105/run-ha={extra}"]):
            with mock.patch.object(sys, "argv", ["", str(sb), str(program), str(made), *more]):
                quiet(make_boot_image.main)
            quiet(bw.build, sb, linux, tree, made, self.folder)
            image = (self.folder / "kttvboot.img").read_bytes()
            self.assertEqual(bw.ramdisk_of(image), bw.ramdisk_of(made.read_bytes()))
            if not more:
                quiet(bw.build, sb, linux, tree, program, self.folder)
                self.assertEqual((self.folder / "kttvboot.img").read_bytes(), image)
        with self.assertRaises(AssertionError):
            quiet(bw.build, sb, linux, tree, extra, self.folder)


class RealImages(unittest.TestCase):
    def test_boot_bw(self):
        sb, image = real("CT1105_SB_BOOT"), real("CT1105_BW_BOOT")
        _, states = bw.check(image)
        self.assertEqual({n: s for n, (_, s) in states.items()}, {"bl31": "empty", "wifi": "empty"})
        self.assertEqual(len(image), len(sb))
        archives, bootconfig = bw.split_bootconfig(bw.ramdisk_of(sb))
        self.assertTrue(bw.ramdisk_of(image).startswith(archives))
        self.assertTrue(bw.ramdisk_of(image).endswith(bootconfig))
        want = dt.parse(dt.build(dt.device_tree_of(sb)))[0]
        got = dt.parse(dt.device_tree_of(image))[0]
        want.nodes["chosen"].props["linux,initrd-end"] = got.nodes["chosen"].props["linux,initrd-end"]
        self.assertEqual(dt.flatten(got), dt.flatten(want))

    def test_kttvboot(self):
        old, image = real("CT1105_SB_INSTALLER"), real("CT1105_BW_INSTALLER")
        self.assertEqual({n: s for n, (_, s) in bw.check(image)[1].items()}, {"bl31": "empty"})
        self.assertEqual(bw.ramdisk_of(image), bw.ramdisk_of(old))


class Patches(unittest.TestCase):
    def test_guest_program_edit(self):
        source = ('x\ncp "$O/.config" "$T/config"\nBUILD\ncd /tmp/test\n'
                  'runuser -u "$builder" -- tar -cf - led.dtb Image\n')
        program = build_kernel.guest_program(source)
        self.assertIn('source "$T/bw-source/build_bw.sh"\nBUILD\n', program)
        self.assertNotIn("led.dtb", program)

    def test_front_keys_node_matches_driver(self):
        driver = (HERE / "drivers/ct1105_bw_keys.c").read_text()
        tree = dt.flatten(dt.parse(dt.build(small_tree()))[0])
        node = "/i2c-front-panel/keys@a/"
        self.assertIn(tree[node + "compatible"].rstrip(b"\0").decode(), driver)
        for name in ("mic-mute", "bluetooth"):
            self.assertIn(f'"{name}"', driver)
            self.assertIn(node + name + "-gpios", tree)


STUB = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
typedef unsigned char u8;
#define BIT(n) (1UL << (n))
#define GENMASK(h, l) ((BIT((h) - (l) + 1) - 1) << (l))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define GFP_KERNEL 0
#define IS_ERR(p) ((long)(p) < 0 && (long)(p) > -4096)
#define PTR_ERR(p) ((long)(p))
#define MODULE_DEVICE_TABLE(a, b)
#define MODULE_DESCRIPTION(a)
#define MODULE_LICENSE(a)
#define module_i2c_driver(d) struct i2c_driver *the_driver = &d
#define IRQF_TRIGGER_RISING 1
#define IRQF_TRIGGER_FALLING 2
#define BUS_HOST 0x19
enum { EV_KEY = 1, EV_REP = 20 };
enum { KEY_VOLUMEDOWN = 114, KEY_VOLUMEUP, KEY_POWER, KEY_BLUETOOTH = 237, KEY_VIDEO_NEXT = 241, KEY_MICMUTE = 248 };
typedef enum { IRQ_HANDLED = 1 } irqreturn_t;
struct device { int unused; };
struct i2c_client { struct device dev; int irq; };
struct input_id { int bustype, vendor, product, version; };
struct input_dev { const char *name, *phys; struct input_id id; unsigned long evbit[1]; bool key[256], can[256]; };
struct gpio_desc { int value; int irq; };
struct work_struct { int unused; };
struct delayed_work { struct work_struct work; void (*run)(struct work_struct *); bool pending; int delay; };
struct of_device_id { const char *compatible; };
struct i2c_driver { struct { const char *name; const struct of_device_id *of_match_table; } driver;
	int (*probe)(struct i2c_client *); };
static struct input_dev dev_input;
static struct gpio_desc mic = { 0, 21 }, bluetooth = { 0, 22 };
static u8 answer[2];
static int fault, reads, irqs, system_freezable_wq;
static struct delayed_work *queued;
static irqreturn_t (*handler)(int, void *);
static void *handler_data;
#define devm_kzalloc(d, n, g) calloc(1, n)
#define devm_input_allocate_device(d) (&dev_input)
#define INIT_DELAYED_WORK(w, f) ((w)->run = (f))
#define to_delayed_work(w) container_of(w, struct delayed_work, work)
#define __set_bit(n, p) ((p)[0] |= BIT(n))
#define dev_err_probe(d, e, ...) (e)
#define dev_warn_ratelimited(d, ...) ((void)(d))
#define dev_name(d) "keys"
#define msecs_to_jiffies(x) (x)
#define input_sync(i) ((void)(i))
#define cancel_delayed_work_sync(w) ((w)->pending = false)
#define devm_add_action_or_reset(d, f, p) ((void)(f), 0)
#define input_register_device(i) 0
static void input_set_capability(struct input_dev *i, int type, unsigned int code) { assert(type == EV_KEY); i->can[code] = true; }
static void input_report_key(struct input_dev *i, unsigned int code, int value) { assert(i->can[code]); i->key[code] = !!value; }
static int i2c_master_recv(struct i2c_client *c, u8 *b, int n) { reads++; if (fault) return -ENXIO; b[0] = answer[0]; b[1] = answer[1]; return n; }
static struct gpio_desc *devm_gpiod_get(struct device *d, const char *name, int flags) { return name[0] == 'm' ? &mic : &bluetooth; }
#define GPIOD_IN 1
static int gpiod_get_value_cansleep(struct gpio_desc *g) { return g->value; }
static int gpiod_to_irq(struct gpio_desc *g) { return g->irq; }
static int devm_request_irq(struct device *d, int irq, irqreturn_t (*h)(int, void *), unsigned long f, const char *n, void *p)
{ assert(f == 3 && irq > 0); handler = h; handler_data = p; irqs++; return 0; }
static bool queue_delayed_work(int wq, struct delayed_work *w, int delay)
{ if (w->pending) return false; w->pending = true; w->delay = delay; queued = w; return true; }
static bool mod_delayed_work(int wq, struct delayed_work *w, int delay) { w->pending = false; return !queue_delayed_work(wq, w, delay); }
'''

HARNESS = r'''
#include "ct1105_bw_keys.c"
static int run(void)
{
	if (!queued || !queued->pending)
		return -1;
	queued->pending = false;
	queued->run(&queued->work);
	return queued->pending ? queued->delay : 0;
}
static int held(void) { int i, n = 0; for (i = 0; i < 256; i++) n += dev_input.key[i]; return n; }
static int edge(void) { handler(1, handler_data); assert(queued->delay == KEYS_SETTLE_MS); return run(); }
int main(void)
{
	struct i2c_client client = { .irq = 20 };
	static const int codes[] = { KEY_POWER, KEY_VOLUMEDOWN, KEY_VOLUMEUP, KEY_VIDEO_NEXT };
	int i;

	/* A key that is down while the TV starts is ignored until it is released. */
	answer[0] = 0xff; /* LED state, not a key */
	answer[1] = 1;
	assert(the_driver->probe(&client) == 0 && irqs == 3);
	assert(dev_input.id.product == 0x1105 && dev_input.id.vendor == 1);
	assert(run() == KEYS_HOLD_MS && held() == 0);
	answer[1] = 0;
	assert(run() == 0 && held() == 0);

	for (i = 0; i < 4; i++) {
		answer[1] = 1 << i;
		assert(edge() == KEYS_HOLD_MS && dev_input.key[codes[i]] && held() == 1);
		assert(run() == KEYS_HOLD_MS && held() == 1);
		answer[1] = 0; /* released, and the edge got lost */
		assert(run() == 0 && held() == 0);
	}

	mic.value = 1;
	assert(edge() == KEYS_HOLD_MS && dev_input.key[KEY_MICMUTE] && held() == 1);
	mic.value = 0;
	assert(edge() == 0 && held() == 0);
	bluetooth.value = 1;
	assert(edge() == KEYS_HOLD_MS && dev_input.key[KEY_BLUETOOTH]);
	bluetooth.value = 0;
	assert(edge() == 0 && held() == 0);

	/* One bad read keeps the key, a dead bus releases it and ends the polling. */
	answer[1] = 4;
	edge();
	fault = 1;
	assert(run() == KEYS_HOLD_MS && dev_input.key[KEY_VOLUMEUP]);
	fault = 0;
	assert(run() == KEYS_HOLD_MS && dev_input.key[KEY_VOLUMEUP]);
	answer[1] = 0xff; /* not a possible answer */
	while (run())
		assert(reads < 100);
	assert(held() == 0);
	answer[1] = 2;
	assert(edge() == KEYS_HOLD_MS && dev_input.key[KEY_VOLUMEDOWN]);
	return 0;
}
'''


class KeyDriver(unittest.TestCase):
    def test_key_states(self):
        compiler = shutil.which("cc")
        if not compiler:
            self.skipTest("no C compiler")
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            driver = HERE / "drivers/ct1105_bw_keys.c"
            for line in driver.read_text().splitlines():
                if line.startswith("#include <"):
                    header = folder / line[10:-1]
                    header.parent.mkdir(parents=True, exist_ok=True)
                    header.write_text('#include "stub.h"\n')
            (folder / "stub.h").write_text("#pragma once\n" + STUB)
            (folder / "main.c").write_text(HARNESS)
            subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wno-unused-variable", "-Wno-int-conversion", "-Werror",
                            "-isystem", folder, "-I", driver.parent, folder / "main.c", "-o", folder / "keys"], check=True)
            subprocess.run([folder / "keys"], check=True)


if __name__ == "__main__":
    unittest.main()
