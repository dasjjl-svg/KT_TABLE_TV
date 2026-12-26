"""Run the primary speaker HAL logic against a 48 kHz simulated ALSA FIFO."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

HERE = Path(__file__).parent

ALSA = r"""
#pragma once
#include <time.h>
#include <stddef.h>
#define PCM_FORMAT_S16_LE 0
#define PCM_STATE_RUNNING 3
struct pcm_config { unsigned int rate, channels, period_size, format; };
struct pcm {
    unsigned int capacity, queued;
    int state, write_error, ts_error;
    long long nowNs;
};
struct alsa_device_proxy {
    struct pcm_config alsa_config;
    struct pcm *pcm;
    size_t frame_size;
};
unsigned int pcm_get_buffer_size(const struct pcm*);
int pcm_get_htimestamp(struct pcm*, unsigned int*, struct timespec*);
int proxy_write_with_retries(alsa_device_proxy*, const void*, unsigned int, int);
"""

MIXER = r"""
#pragma once
#include <cassert>
#include <cstring>
enum mixer_ctl_type { MIXER_CTL_TYPE_BOOL, MIXER_CTL_TYPE_INT };
struct mixer_ctl { mixer_ctl_type type; unsigned count; int min, max; };
struct mixer {
    const char *name = "CT1105-SB AIAO ADAC";
    mixer_ctl limit{MIXER_CTL_TYPE_BOOL, 1, 0, 1}, master{MIXER_CTL_TYPE_INT, 2, 0, 100};
    bool missingLimit = false, missingMaster = false, writeError = false, mismatch = false;
    int reads = 0, writes = 0, failRead = 0;
    long levels[2] = {85, 85};
};
inline mixer device;
inline int opens, closes;
inline mixer* mixer_open(unsigned card) { assert(card == 0); ++opens; return &device; }
inline void mixer_close(mixer *m) { assert(m == &device); ++closes; }
inline const char* mixer_get_name(const mixer *m) { return m->name; }
inline mixer_ctl* mixer_get_ctl_by_name(mixer *m, const char *name) {
    if (!strcmp(name, "Speaker 0dB Limit")) return m->missingLimit ? nullptr : &m->limit;
    assert(!strcmp(name, "Master Playback Volume"));
    return m->missingMaster ? nullptr : &m->master;
}
inline mixer_ctl_type mixer_ctl_get_type(const mixer_ctl *c) { return c->type; }
inline unsigned mixer_ctl_get_num_values(const mixer_ctl *c) { return c->count; }
inline int mixer_ctl_get_range_min(const mixer_ctl *c) { return c->min; }
inline int mixer_ctl_get_range_max(const mixer_ctl *c) { return c->max; }
inline int mixer_ctl_get_array(const mixer_ctl *c, void *array, size_t count) {
    assert(c == &device.master && count == 2);
    if (++device.reads == device.failRead) return -1;
    memcpy(array, device.levels, sizeof(device.levels));
    return 0;
}
inline int mixer_ctl_set_array(mixer_ctl *c, const void *array, size_t count) {
    const auto* levels = static_cast<const long*>(array);
    assert(c == &device.master && count == 2 && levels[0] == 75 && levels[1] == 75);
    assert(device.levels[0] == 85 && device.levels[1] == 85);
    ++device.writes;
    if (device.writeError) return -1;
    memcpy(device.levels, array, sizeof(device.levels));
    if (device.mismatch) device.levels[1] = 74;
    return 0;
}
"""

MASTER_HARNESS = r"""
#include <iostream>
#include "ct1105_speaker_pcm.h"
#define LOG(level) std::cerr
namespace android::base {
static std::string_view property;
std::string_view GetProperty(std::string_view name, std::string_view fallback) {
    assert(name == "persist.ct1105.audio.amp_limit" && fallback.empty());
    return property;
}
}
static void coldOpen() {
    /* COLD_OPEN_POLICY */
}
int main() {
    using ct1105::MasterAdjustment;
    using ct1105::adjustSpeakerMaster;
    for (const char* value : {"", "false", "1", "TRUE", "on"}) {
        android::base::property = value;
        coldOpen();
    }
    assert(opens == 0);
    for (int i = 0; i < 13; ++i) {
        device = mixer{};
        switch (i) {
            case 0: device.name = "USB Audio"; break;
            case 1: device.missingLimit = true; break;
            case 2: device.missingMaster = true; break;
            case 3: device.limit.type = MIXER_CTL_TYPE_INT; break;
            case 4: device.limit.count = 2; break;
            case 5: device.master.type = MIXER_CTL_TYPE_BOOL; break;
            case 6: device.master.count = 1; break;
            case 7: device.master.min = 1; break;
            case 8: device.master.max = 101; break;
            case 9: device.levels[0] = 70; break;
            case 10: device.levels[1] = 84; break;
            case 11: device.levels[0] = device.levels[1] = 75; break;
            case 12: device.levels[0] = device.levels[1] = 90; break;
        }
        assert(adjustSpeakerMaster() == MasterAdjustment::Unchanged && !device.writes);
    }
    for (int i = 0; i < 4; ++i) {
        device = mixer{};
        device.failRead = i < 2 ? i + 1 : 0;
        device.writeError = i == 2;
        device.mismatch = i == 3;
        assert(adjustSpeakerMaster() == MasterAdjustment::Failed);
        assert(device.writes == (i == 0 ? 0 : 1));
    }
    device = mixer{};
    android::base::property = "true";
    coldOpen();
    assert(device.reads == 2 && device.writes == 1);
    assert(device.levels[0] == 75 && device.levels[1] == 75);
    device.levels[0] = device.levels[1] = 85;
    coldOpen();
    assert(device.reads == 2 && device.writes == 1 && closes == opens);
}
"""

HARNESS = r"""
#include <array>
#include <cassert>
#include <cerrno>
#include "ct1105_speaker_pcm.h"

static unsigned int writes;
static int64_t consumed, played;
static std::array<bool, 4096> fifo;
static size_t head;
static void advance(pcm* p, unsigned int count) {
    assert(count <= p->queued);
    p->nowNs += count * 1000000000LL / 48000;
    p->queued -= count;
    consumed += count;
    while (count--) played += fifo[head++ % fifo.size()];
}
int pcm_state(pcm* p) { return p->state; }
unsigned int pcm_get_buffer_size(const pcm* p) { return p->capacity; }
int pcm_get_htimestamp(pcm* p, unsigned int* avail, timespec* ts) {
    if (p->ts_error) return p->ts_error;
    *avail = p->capacity - p->queued;
    ts->tv_sec = p->nowNs / 1000000000LL;
    ts->tv_nsec = p->nowNs % 1000000000LL;
    return 0;
}
static int16_t zeros[8192];
int proxy_write_with_retries(alsa_device_proxy* proxy, const void* data,
                             unsigned int bytes, int tries) {
    auto* p = proxy->pcm;
    const unsigned int n = bytes / proxy->frame_size;
    ++writes;
    assert(n <= p->capacity && tries == 3);
    if (p->write_error) return p->write_error;
    if (p->queued + n > p->capacity) advance(p, p->queued + n - p->capacity);
    for (unsigned int i = 0; i < n; ++i)
        fifo[(head + p->queued + i) % fifo.size()] = data != zeros;
    p->queued += n;
    p->state = PCM_STATE_RUNNING;
    return 0;
}
int main() {
    unsigned int capacity = 1;
    while (capacity < ct1105::kSpeakerLatencyMs * 48U) capacity *= 2;
    assert(capacity == 4096);
    pcm hw{capacity, 0, 0, 0, 0, 1000000000LL};
    alsa_device_proxy proxy{{48000, 2, 1024, PCM_FORMAT_S16_LE}, &hw, 4};
    ct1105::SpeakerPcm speaker;
    int64_t submitted = 0;
    auto check = [&] {
        int64_t frames = submitted, timeNs = -1;
        assert(speaker.position(&proxy, &frames, &timeNs));
        assert(frames == played && timeNs == hw.nowNs);
    };
    auto idle = [&] { speaker.keepAlive(&proxy, zeros, capacity, 3); };
    std::array<int16_t, 8192> audio;
    auto write = [&] {
        audio.fill(12000);
        assert(speaker.write(&proxy, audio.data(), capacity, 3, false) == 0);
        submitted += capacity;
    };
    speaker.reset(0);
    idle();
    assert(writes == 1 && hw.queued == capacity);
    idle();
    assert(writes == 1);
    check();  // The amp prime never counts as client playback.
    write();
    assert(audio[0] == 12000 / 576 && audio[1] == audio[0] && audio[1150] == 12000);
    check();
    advance(&hw, 1536);
    check();
    idle();
    assert(writes == 2);  // A busy mixer must not trigger padding or fade.
    advance(&hw, 1536);
    idle();  // Keepalive behind PCM must not subtract twice.
    assert(writes == 3);
    check();
    advance(&hw, 1024);
    check();
    assert(played == 4096);
    for (int n = 0; n < 8; ++n) {
        idle();
        advance(&hw, 1024);
        check();
    }
    // Hardware-paced writes with varying scheduling delays and no cumulative
    // drift. Cross the signed 32-bit frame boundary without simulating 12 h.
    submitted = played = (1LL << 31) - 1024;
    speaker.reset(submitted);
    for (unsigned int i = 0; i < 5000; ++i) {
        write();
        if (i != 0) assert(audio[0] == 12000);
        check();
        advance(&hw, (117 * i) % 2880);  // Up to 60 ms of mixer scheduling delay.
        check();
        const auto activeWrites = writes;
        idle();
        assert(writes == activeWrites);
    }
    assert(played > (1LL << 31) && consumed > 5000LL * 4096);
    auto badTimestamp = [&] {
        int64_t frames = submitted, ts = 0;
        assert(!speaker.position(&proxy, &frames, &ts));
        assert(frames == submitted && ts == 0);
    };
    hw.ts_error = -EIO;
    badTimestamp();
    hw.ts_error = 0;
    const auto saved = hw;
    hw.nowNs = 0;
    badTimestamp();
    hw.nowNs = saved.nowNs - 1;
    badTimestamp();
    hw = saved;
    hw.queued = capacity + 1;
    badTimestamp();
    hw = saved;
    check();
    hw.write_error = -EIO;
    assert(speaker.write(&proxy, audio.data(), capacity, 3, false) == -EIO);
    check();
    hw = saved;
    // Reopen after standby. Caller-supplied frame origin and new clock apply.
    speaker.reset(0);
    played = submitted = 0;
    hw.nowNs = 20000000;
    hw.state = 0;
    hw.queued = 0;
    idle();
    check();
    write();
    advance(&hw, capacity);
    check();
}
"""


class SpeakerPcmTests(unittest.TestCase):
    def run_harness(self, harness):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "alsa_device_proxy.h").write_text(ALSA)
            (directory / "tinyalsa").mkdir()
            (directory / "tinyalsa/mixer.h").write_text(MIXER)
            source = directory / "test.cpp"
            source.write_text(harness)
            executable = directory / "test"
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-pthread",
                            "-Wall", "-Wextra", "-Werror", "-O2", "-I", str(directory),
                            "-I", str(HERE / "tools"), str(source), "-o", str(executable)],
                           check=True)
            subprocess.run([str(executable)], check=True, timeout=15)

    def test_actual_clock_and_keepalive(self):
        self.run_harness(HARNESS)

    def test_cold_open_adjusts_only_opted_in_factory_master(self):
        script = (HERE / "build_ct1105_v6_hals.sh").read_text()
        cold = script.split("if (coldSpeakerOpen) {", 1)[1].split(
            "\n    }\n    ::android::status_t startStatus", 1)[0]
        policy = cold[cold.index("if (::android::base::GetProperty("):]
        self.assertEqual(script.count("ct1105::adjustSpeakerMaster()"), 1)
        self.run_harness(MASTER_HARNESS.replace("/* COLD_OPEN_POLICY */", policy))

    def test_build_uses_patched_primary_module_and_pcm(self):
        script = (HERE / "build_ct1105_v6_hals.sh").read_text()
        self.assertIn('"$SB_K/tools/ct1105_speaker_pcm.h"', script)
        sources = script.split("AUDIO_CXX_SRCS=(", 1)[1].split("\n)", 1)[0]
        for filename in ("ModulePrimary.cpp", "alsa/StreamAlsa.cpp", "primary/StreamPrimary.cpp"):
            self.assertIn(f'"$W/patched/audio/{filename}"', sources)
        self.assertIn("mSpeaker.reset(mContext.getFrameCount())", script)
        self.assertIn("return refineSpeakerPosition(position)", script)
        self.assertIn("*actualFrameCount = rc == 0 ? frameCount : 0", script)


if __name__ == "__main__":
    unittest.main()
