#pragma once

#include <algorithm>
#include <condition_variable>
#include <cstdint>
#include <memory>
#include <mutex>
#include <string_view>
#include <tinyalsa/mixer.h>

extern "C" {
#include <alsa_device_proxy.h>
int pcm_state(struct pcm* pcm);
}

namespace ct1105 {

// The module rounds to a power of two. Four 1024-frame periods allow
// 64 ms of scheduling delay before the last period. A busy 1080p render
// can stall the mixer for 43 ms. Always report actual ALSA progress below.
constexpr int32_t kSpeakerLatencyMs = 85;

enum class MasterAdjustment { Unchanged, Applied, Failed };

// The #30 speaker driver starts at 85/85. Leave every other setting alone,
// including lower and asymmetric levels. Write both channels in one ioctl.
inline MasterAdjustment adjustSpeakerMaster() {
    std::unique_ptr<mixer, decltype(&mixer_close)> card(mixer_open(0), mixer_close);
    if (!card) return MasterAdjustment::Failed;
    const char* name = mixer_get_name(card.get());
    if (!name || std::string_view(name) != "CT1105-SB AIAO ADAC") {
        return MasterAdjustment::Unchanged;
    }
    auto* limit = mixer_get_ctl_by_name(card.get(), "Speaker 0dB Limit");
    if (!limit || mixer_ctl_get_type(limit) != MIXER_CTL_TYPE_BOOL ||
        mixer_ctl_get_num_values(limit) != 1) return MasterAdjustment::Unchanged;

    auto* master = mixer_get_ctl_by_name(card.get(), "Master Playback Volume");
    if (!master || mixer_ctl_get_type(master) != MIXER_CTL_TYPE_INT ||
        mixer_ctl_get_num_values(master) != 2 || mixer_ctl_get_range_min(master) != 0 ||
        mixer_ctl_get_range_max(master) != 100) return MasterAdjustment::Unchanged;
    long levels[2]{};
    if (mixer_ctl_get_array(master, levels, 2) != 0) return MasterAdjustment::Failed;
    if (levels[0] != 85 || levels[1] != 85) return MasterAdjustment::Unchanged;
    const long target[] = {75, 75};
    if (mixer_ctl_set_array(master, target, 2) != 0 ||
        mixer_ctl_get_array(master, levels, 2) != 0 || levels[0] != 75 || levels[1] != 75) {
        return MasterAdjustment::Failed;
    }
    return MasterAdjustment::Applied;
}

class FadeIn {
  public:
    void apply(alsa_device_proxy* proxy, void* data, size_t frames, bool restart) {
        const auto& config = proxy->alsa_config;
        if (config.format != PCM_FORMAT_S16_LE || !config.channels) return;
        const int32_t length = std::max(1U, config.rate * 12 / 1000);
        if (restart) mRemaining = length;
        auto* samples = static_cast<int16_t*>(data);
        for (size_t i = 0; i < frames && mRemaining > 0; ++i, samples += config.channels) {
            if (mRemaining == length &&
                std::all_of(samples, samples + config.channels, [](int16_t v) { return v == 0; })) {
                continue;
            }
            const int32_t gain = length - --mRemaining;
            for (unsigned int c = 0; c < config.channels; ++c) {
                samples[c] = static_cast<int16_t>(samples[c] * gain / length);
            }
        }
    }

  private:
    int32_t mRemaining = 0;
};

// Only the built-in TX2 speaker takes this path. The HAL worker blocks on
// the actual PCM clock. The idle thread may insert silence between bursts,
// but never owns a second queue of client audio.
class SpeakerPcm {
  public:
    void reset(int64_t startFrame) {
        std::lock_guard lock(mLock);
        mPresented = startFrame;
        mLastTimeNs = 0;
        mTrailingSilence = 0;
        mRestart = true;
    }

    int write(alsa_device_proxy* proxy, void* data, size_t frames, int retries, bool fade) {
        if (!frames) return 0;
        std::unique_lock lock(mLock);
        mWriteCv.wait(lock, [this] { return !mWriting; });
        mFade.apply(proxy, data, frames, fade || mRestart);
        mWriting = true;
        lock.unlock();
        const int rc = proxy_write_with_retries(proxy, data, frames * proxy->frame_size, retries);
        lock.lock();
        mWriting = false;
        if (rc == 0) {
            mTrailingSilence = 0;
            mRestart = false;
        }
        lock.unlock();
        mWriteCv.notify_all();
        return rc;
    }

    void keepAlive(alsa_device_proxy* proxy, const void* zeros, size_t zeroFrames, int retries) {
        std::unique_lock lock(mLock, std::try_to_lock);
        if (!lock || mWriting || !proxy->pcm || !zeroFrames) return;
        const unsigned int capacity = pcm_get_buffer_size(proxy->pcm);
        const unsigned int period = proxy->alsa_config.period_size;
        unsigned int count = std::min<size_t>(capacity, zeroFrames);
        if (pcm_state(proxy->pcm) == PCM_STATE_RUNNING) {
            unsigned int avail = 0;
            timespec ts{};
            // During video playback AudioFlinger may take over 40 ms to mix
            // the next burst. Padding as soon as one period drains inserts
            // a silent gap and restarts the fade under CPU load.
            // Stay out of active writes until only one period remains.
            const unsigned int lowWater = mRestart ? 3 * period : period;
            if (pcm_get_htimestamp(proxy->pcm, &avail, &ts) != 0 || avail > capacity ||
                avail < period || capacity - avail > lowWater) return;
            count = std::min(count, period);
        }
        if (count && proxy_write_with_retries(proxy, zeros, count * proxy->frame_size, retries) == 0) {
            mTrailingSilence = std::min(capacity, mTrailingSilence + count);
            mRestart = true;
        }
    }

    bool position(alsa_device_proxy* proxy, int64_t* frames, int64_t* timeNs) {
        std::lock_guard lock(mLock);
        if (mWriting) return false;
        unsigned int avail = 0;
        timespec ts{};
        if (!proxy->pcm || pcm_get_htimestamp(proxy->pcm, &avail, &ts) != 0) return false;
        const unsigned int capacity = pcm_get_buffer_size(proxy->pcm);
        if (avail > capacity || !capacity || ts.tv_nsec < 0 || ts.tv_nsec >= 1000000000) return false;
        const int64_t timestamp = ts.tv_sec * 1000000000LL + ts.tv_nsec;
        if (timestamp <= 0 || timestamp < mLastTimeNs || *frames < mPresented) return false;

        // ALSA's hw_ptr follows TX2 RPTR, so the DMA lookahead is already
        // counted here. Silence appended *after* client PCM is not pending
        // client audio. Silence ahead of a new burst must drain first.
        const unsigned int queued = capacity - avail;
        const unsigned int pending = queued - std::min(queued, mTrailingSilence);
        mPresented = std::max(mPresented, *frames - pending);
        mLastTimeNs = timestamp;
        *frames = mPresented;
        *timeNs = timestamp;
        return true;
    }

  private:
    std::mutex mLock;
    std::condition_variable mWriteCv;
    FadeIn mFade;
    int64_t mPresented = 0;
    int64_t mLastTimeNs = 0;
    unsigned int mTrailingSilence = 0;
    bool mWriting = false;
    bool mRestart = true;
};

}  // namespace ct1105
