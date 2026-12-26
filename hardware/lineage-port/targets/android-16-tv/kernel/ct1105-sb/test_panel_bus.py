"""Drive the actual panel bus header with an in-memory, clocked GPIO peer."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HEADER = Path(os.environ.get('PANEL_BUS_HEADER', Path(__file__).resolve().parent /
                              'drivers/ct1105_panel_bus.h')).resolve()

HARNESS = r"""
#include <assert.h>
#include <stddef.h>
#include <string.h>
#define CLK PANEL_SCL
#define DATA PANEL_SDA
#define Z PANEL_INPUT
static struct {
    int line[2], start, stop, clocks, ack_clocks, address, bits, polls;
    int len, stretch, nack, busy, busy_after, calls, fail, ack_call, driven;
    unsigned t, started, ack_wait, fell;
    unsigned char payload[5];
} s;

static void reset(int len)
{
    memset(&s, 0, sizeof(s));
    s.line[CLK] = s.line[DATA] = Z;
    s.len = len;
    memcpy(s.payload, "\xa5\x04\x80\x01\x5a", 5);
}

static void delay(unsigned us) { s.t += us; assert(s.t < 5000); }

static int drive(struct panel_bus *bus, enum panel_wire wire, enum panel_level level)
{
    (void)bus;
    int clock = s.line[CLK], data = s.line[DATA];
    if (++s.calls == s.fail) return -EIO;
    if (level != Z) {
        s.driven++;
        assert(!s.stop);
        if (s.start && clock == Z)
            assert(wire == CLK && level == PANEL_LOW && s.ack_clocks == 1);
    }
    if (wire == DATA && level != Z && clock == PANEL_HIGH) {
        if (level == PANEL_LOW) {
            assert(!s.start && data == PANEL_HIGH);
            s.start++;
            s.started = s.t;
        } else {
            assert(s.start && !s.stop && data == PANEL_LOW);
            s.stop++;
        }
    }
    if (s.start && !s.stop && wire == DATA && level != Z && clock == PANEL_LOW) {
        // Address bits, a master ACK/NACK slot or STOP. No data contention.
        assert(s.clocks < 8 || (s.clocks >= 9 &&
            ((s.clocks - 9) % 9 == 8 || s.clocks == 9 + 9*s.len || s.nack)));
    }
    if (wire == CLK && level == PANEL_LOW) {
        if (!s.clocks) assert(s.t - s.started >= 50);
        s.fell = s.t;
    }
    if (wire == CLK && level == PANEL_HIGH && s.start) {
        assert(clock == PANEL_LOW);
        int n = ++s.clocks;
        if (n <= 8) {
            assert(data == 0 || data == 1);
            s.address = (s.address << 1) | data;
        } else if (s.nack || n == 10 + 9*s.len) {
            assert(data == 0);  // STOP
        } else {
            assert(n >= 10 && s.ack_clocks == 1);
            int slot = (n - 10) % 9;
            if (!slot) assert(s.t - s.fell >= 50);
            if (slot == 8) assert(data == (n == 9 + 9*s.len));
            else assert(data == Z);
        }
    }
    if (wire == CLK && level == Z && s.start && !s.stop && s.clocks == 8) {
        assert(data == Z);
        if (!s.polls) s.ack_wait = s.t;
    }
    s.line[wire] = level;
    return 0;
}

static int sample(struct panel_bus *bus, enum panel_wire wire)
{
    (void)bus;
    if (++s.calls == s.fail) {
        if (wire == DATA && s.clocks == 9) s.nack = -EIO;
        return -EIO;
    }
    assert(s.line[wire] == Z);
    if (!s.start || s.stop) return !((s.stop ? s.busy_after : s.busy) & (1 << wire));
    if (wire == CLK) {
        assert(s.clocks == 8 && s.line[DATA] == Z);
        if (s.polls++ < s.stretch) return 0;
        s.ack_clocks++;
        s.clocks++;
        return 1;
    }
    if (s.clocks == 9) {
        assert(s.ack_clocks == 1 && s.line[CLK] == Z);
        s.ack_call = s.calls;
        return s.nack;
    }
    assert(s.line[CLK] == PANEL_HIGH && s.bits < 8*s.len);
    assert(s.clocks == 10 + s.bits + s.bits / 8);
    int i = s.bits++;
    return (s.payload[i/8] >> (7 - i%8)) & 1;
}

static struct panel_bus bus = { .set = drive, .get = sample, .delay_us = delay };

static void released(void)
{
    assert(s.line[CLK] == Z && s.line[DATA] == Z);
}
static void good(void)
{
    assert(s.address == 0x15 && s.start == 1 && s.stop == 1);
    assert(s.bits == s.len*8 && s.clocks == 10 + 9*s.len && s.ack_clocks == 1);
    released();
}

static void reads(void)
{
    unsigned char dst[6] = {0};
    reset(5);
    assert(!panel_transfer(&bus, dst, 5) && !memcmp(dst, s.payload, 5) && !dst[5]);
    good();
    reset(5);
    assert(!panel_identify(&bus));
    good();
    for (int key = 0; key < 256; key++) {
        reset(2);
        s.stretch = key == 255 ? 499 : key % 5;
        s.payload[1] = key;
        assert(panel_key_id(&bus) == key && s.polls == s.stretch + 1);
        good();
    }
}

static void faults(void)
{
    for (int mask = 1; mask <= 3; mask++) {
        reset(2);
        s.busy = mask;
        assert(panel_key_id(&bus) == -EBUSY && !s.driven);
        released();
        reset(2);
        s.busy_after = mask;
        assert(panel_key_id(&bus) == -EBUSY);
        good();
    }
    reset(2);
    s.stretch = 500;
    assert(panel_key_id(&bus) == -ETIMEDOUT && s.polls == 500);
    assert(s.t - s.ack_wait == 2000 && s.clocks == 8 && !s.stop && !s.bits);
    released();
    reset(2);
    s.nack = 1;
    assert(panel_key_id(&bus) == -ENXIO);
    assert(s.stop == 1 && s.address == 0x15 && !s.bits && s.clocks == 10);
    released();

    // Preserve an earlier NACK/read error when lowering SCL, STOP or release also fails.
    int ack = s.ack_call;
    for (int error = 0; error <= 1; error++) {
        int status = error ? -EAGAIN : 1;
        for (int extra = 1; extra <= 6; extra++) {
            reset(2);
            s.nack = status;
            s.fail = ack + extra;
            assert(panel_key_id(&bus) == (status < 0 ? status : -ENXIO));
            assert(s.calls >= s.fail);
            if (extra <= 4) released();
        }
    }

    // Fail each callback in turn, including ACK, data, STOP, release and final idle.
    reset(2);
    assert(panel_key_id(&bus) == 4);
    int calls = s.calls;
    for (int i = 1; i <= calls; i++) {
        reset(2);
        s.fail = i;
        assert(panel_key_id(&bus) == -EIO);
        // If the GPIO release itself failed, the other pin must still be released.
        if (i == calls-3) assert(s.line[CLK] == Z);
        else if (i == calls-2) assert(s.line[DATA] == Z);
        else released();
    }
}

static void invalid(void)
{
    unsigned char bytes[8] = {0};
    reset(2);
    for (unsigned n = 0; n <= 8; n++)
        if (n != 2 && n != 5) assert(panel_transfer(&bus, bytes, n) == -EINVAL);
    assert(panel_transfer(&bus, bytes, ~0U) == -EINVAL);
    assert(panel_transfer(&bus, NULL, 2) == -EINVAL);
    assert(panel_transfer(&bus, NULL, 5) == -EINVAL);
    assert(!s.calls && !s.t);
    for (int fill = 0; fill <= 255; fill+=255) {
        reset(5);
        memset(s.payload + 2, fill, 3);
        assert(panel_identify(&bus) == -ENODEV);
        good();
    }
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    if (!strcmp(argv[1], "reads")) reads();
    else if (!strcmp(argv[1], "faults")) faults();
    else invalid();
    return 0;
}
"""


class PanelBus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / 'panel'
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra',
                        '-Werror', '-include', str(HEADER), '-x', 'c', '-', '-o', str(cls.exe)],
                       input=HARNESS, text=True, check=True)

    def test_direct_reads_and_stretch(self):
        subprocess.run([str(self.exe), 'reads'], check=True, timeout=5)

    def test_bus_faults_cleanup_and_contention(self):
        subprocess.run([str(self.exe), 'faults'], check=True, timeout=5)

    def test_invalid_frames(self):
        subprocess.run([str(self.exe), 'invalid'], check=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
