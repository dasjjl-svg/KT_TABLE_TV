// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <android/hardware_buffer.h>
#include <cutils/native_handle.h>
#include <stdint.h>

namespace ct1105 {
// Calls must be serialized. enter/leave bind this context to the calling thread;
// a preexisting caller context is never replaced.
// No DRM commit or display selection is performed by this component.
class EglClientBlit {
  public:
    struct Frame {
        uint64_t token = 0;
        AHardwareBuffer* output = nullptr;  // borrowed, immutable until replaced
        int readyFd = -1;                   // caller owns; pass as G0 IN_FENCE_FD
    };
    // Allocates and renders one private test target on an isolated initialization thread.
    // Returns a detached context or nullptr within the startup budget.
    static EglClientBlit* probe();
    static bool isNativeSize(const native_handle_t* raw);
    static bool waitReady(int fd, int timeoutMs);
    static int create(EglClientBlit** result);
    void collect();
    int enter();
    bool leave();
    // Only whole unprotected linear RGBA8888 SDR client targets; caller verifies dataspace.
    // acquireFd is borrowed. Unsuccessful draws never reach the display.
    int render(const native_handle_t* input, int acquireFd, Frame* result);
    // Call exactly once after a successful G0 commit. Takes ownership even on error.
    // Pass a duplicate of that commit's OUT_FENCE; -1 quarantines previous scanout.
    int presented(uint64_t token, int ownedReplacementFence);
    // Quarantine rejected draws until their writer fence signals.
    int cancel(uint64_t token);
    // After a successful *different* native 1080/disable commit on the same CRTC.
    int detached(int ownedReplacementFence);
    // Nonblocking, returns -EBUSY while a token is live or scanout retirement is unproven.
    // An unsuccessful destroy keeps the object, buffers and fences.
    static int destroy(EglClientBlit** engine);
    AHardwareBuffer* outputAt(unsigned index) const;  // borrowed, for DRM FB import
    int dupRetirementFence() const;                   // caller owns, or -1

  private:
    struct Impl;
    explicit EglClientBlit(Impl* impl) : m(impl) {}
    ~EglClientBlit() = default;
    EglClientBlit(const EglClientBlit&) = delete;
    EglClientBlit& operator=(const EglClientBlit&) = delete;
    Impl* m;
};
}  // namespace ct1105
