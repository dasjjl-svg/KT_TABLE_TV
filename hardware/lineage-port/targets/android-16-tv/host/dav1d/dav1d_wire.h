#pragma once
// Private, same-machine ARMv7 <-> AArch64 ABI. No native pointers or size_t.
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifdef __ANDROID__
#include <linux/memfd.h>
#define AV1D_SOCKET_TYPE SOCK_SEQPACKET
#define AV1D_SEALS (F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL)
#else
// Native macOS integration tests only.
#define AV1D_SOCKET_TYPE SOCK_STREAM
#endif

enum {
    AV1D_SOCKET = 3, AV1D_MEMORY = 4, AV1D_EXE = 5,
    AV1D_MAX_WIDTH = 1920, AV1D_MAX_HEIGHT = 1088,
    AV1D_INPUT = 2 * 1024 * 1024,
    // Slots replace dav1d's private reference buffers. Only touched pages
    // consume memory. A 128-row-rounded plane gets an extra 64 byte pad.
    AV1D_SLOTS = 24, AV1D_Y_CAP = AV1D_MAX_WIDTH * 1152 + 64,
    AV1D_UV_CAP = 960 * 576 + 64,
    AV1D_SLOT_SIZE = AV1D_Y_CAP + AV1D_UV_CAP * 2,
    AV1D_OUTPUT = AV1D_SLOT_SIZE * AV1D_SLOTS,
    AV1D_TOTAL = AV1D_INPUT + AV1D_OUTPUT,
    AV1D_MAGIC = 0x31445641, AV1D_VERSION = 2,
    AV1D_OPEN = 1, AV1D_PUSH, AV1D_RECEIVE, AV1D_FLUSH,
    AV1D_TIMEOUT_MS = 1500
};
typedef struct Av1dMsg {
    uint32_t magic, version, op, seq;
    uint64_t index;
    int64_t pts;
    uint32_t size, width, height, stride;
    int32_t rc;
    uint8_t primaries, transfer, coeffs, fullRange;
    uint32_t delay, slot;
} Av1dMsg;
#ifdef __cplusplus
static_assert(sizeof(Av1dMsg) == 64, "bad IPC layout");
#else
_Static_assert(sizeof(Av1dMsg) == 64, "bad IPC layout");
#endif
static inline int av1d_valid_input(uint64_t index, int64_t pts, size_t size) {
    // INT64_MIN is dav1d's "no timestamp" sentinel. Negative pre-roll is OK.
    return size && size <= AV1D_INPUT && index <= INT64_MAX && pts != INT64_MIN;
}
static inline int av1d_valid_size(uint32_t w, uint32_t h) {
    return w && h && !((w | h) & 1) && w <= AV1D_MAX_WIDTH && h <= AV1D_MAX_HEIGHT;
}
static inline unsigned av1d_stride(unsigned w) {
    unsigned aligned = (w+127u) & ~127u;
    return aligned + ((aligned & 1023u) ? 0u : 64u);
}
static inline unsigned av1d_uv_stride(unsigned w) {
    return ((w+127u) & ~127u)/2u;
}
static inline int64_t av1d_now_ms(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return -1;
    return now.tv_sec * INT64_C(1000) + now.tv_nsec / 1000000;
}
// deadline = -1 only for an idle worker. The client always sets an absolute
// deadline for both request and response. Errors are fatal to this session.
static inline int av1d_transfer(int fd, int sending, Av1dMsg *msg, int64_t deadline) {
    unsigned char *data = (unsigned char *)msg;
    size_t left = sizeof(*msg);
    if (sending) __atomic_thread_fence(__ATOMIC_RELEASE);
    while (left) {
        int wait = -1;
        if (deadline >= 0) {
            int64_t now = av1d_now_ms();
            if (now < 0 || now >= deadline) return -ETIMEDOUT;
            wait = (int)(deadline - now);
        }
        struct pollfd pfd = {fd, (short)(sending ? POLLOUT : POLLIN), 0};
        int n = poll(&pfd, 1, wait);
        if (!n) return -ETIMEDOUT;
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) return -errno;
        if (!(pfd.revents & pfd.events)) return -EPIPE;
        ssize_t r;
        if (sending) {
            r = send(fd, data, left, MSG_DONTWAIT | MSG_NOSIGNAL);
        } else {
#ifdef __ANDROID__
            // MSG_TRUNC reports actual packet size even for oversized records.
            r = recv(fd, data, left, MSG_DONTWAIT | MSG_TRUNC);
#else
            r = recv(fd, data, left, MSG_DONTWAIT);
#endif
        }
        if (r < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (r < 0) return -errno;
        if (!r) return -EPIPE;
#ifdef __ANDROID__
        if ((size_t)r != left) return -EPROTO;
#endif
        data += r;
        left -= (size_t)r;
    }
    if (!sending) __atomic_thread_fence(__ATOMIC_ACQUIRE);
    return 0;
}
