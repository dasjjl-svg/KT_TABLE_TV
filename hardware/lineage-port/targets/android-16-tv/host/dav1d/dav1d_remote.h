#pragma once
// One instance per decoder. The C2 processing thread owns the instance.
// A shared I420 picture is borrowed until the next operation.
#include "dav1d_wire.h"
#include <signal.h>
#include <spawn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#ifdef __ANDROID__
#include <sys/pidfd.h>
#endif

#ifndef AV1D_WORKER_PATH
#define AV1D_WORKER_PATH "/data/local/tmp/ct1105-dav1d64"
#endif
namespace ct1105 {
class Dav1dRemote {
public:
    struct Frame {
        const uint8_t *y, *u, *v;
        uint32_t width, height, stride, uvStride;
        uint64_t index;
        int64_t pts;
        uint8_t primaries, transfer, coeffs, fullRange;
    };

    Dav1dRemote() = default;
    ~Dav1dRemote() { close(); }
    Dav1dRemote(const Dav1dRemote&) = delete;
    Dav1dRemote& operator=(const Dav1dRemote&) = delete;

    bool open(unsigned delay = 4) {
        close();
        if (delay < 1 || delay > 4) { errno = EINVAL; return false; }
        if (!start()) {
            const int saved = errno;
            close();
            errno = saved;
            return false;
        }
        Av1dMsg m = {};
        m.delay = delay;
        return command(AV1D_OPEN, m) == 0;
    }
    bool flush() {
        Av1dMsg m = {};
        if (command(AV1D_FLUSH, m)) return false;
        resetTags();
        return true;
    }
    void close() {
        if (socket_.fd >= 0) {
            ::shutdown(socket_.fd, SHUT_RDWR);
            socket_.reset();
        }
        if (pid_ > 0 && !reap()) {
            // Only cancel the owned worker if the socket shutdown didn't suffice.
#ifdef __ANDROID__
            if (child_.fd >= 0) ::pidfd_send_signal(child_.fd, SIGKILL, nullptr, 0);
#else
            ::kill(pid_, SIGKILL);
#endif
            reap();
        }
        pid_ = -1;
        child_.reset();
        if (in_ != MAP_FAILED) ::munmap(in_, AV1D_INPUT);
        if (out_ != MAP_FAILED) ::munmap(out_, AV1D_OUTPUT);
        in_ = out_ = static_cast<uint8_t *>(MAP_FAILED);
        seq_ = 0;
        resetTags();
    }
    // 0 means consumed. On -EAGAIN receive a frame and retry the very same
    // packet. Input must be one AV1 temporal unit with at most one shown frame.
    int push(const uint8_t *packet, size_t size, uint64_t index, int64_t pts) {
        if (socket_.fd < 0) return -ENOTCONN;
        if (!packet || !av1d_valid_input(index, pts, size)) return fail(-EINVAL);
        Av1dMsg m = {};
        m.index = index;
        m.pts = pts;
        m.size = static_cast<uint32_t>(size);
        memcpy(in_, packet, size);
        int rc = command(AV1D_PUSH, m);
        if (!rc) {
            tags_[next_] = {index, pts, true};
            next_ = (next_+1) % kTags;
        }
        return rc;
    }
    // 0 means valid I420, -EAGAIN means no pending frame. Drain to -EAGAIN
    // at EOS. All other errors invalidate the session.
    int receive(Frame& frame) {
        frame = {};
        Av1dMsg m = {};
        int rc = command(AV1D_RECEIVE, m);
        if (rc) return rc;
        if (!av1d_valid_size(m.width, m.height) || m.slot >= AV1D_SLOTS ||
            m.stride != av1d_stride(m.width) ||
            m.size != m.width*m.height*3/2 || m.fullRange > 1) return fail(-EPROTO);
        for (auto& tag : tags_) {
            if (!tag.live || tag.index != m.index || tag.pts != m.pts) continue;
            tag.live = false;
            const uint8_t *y = out_ + m.slot * AV1D_SLOT_SIZE, *u = y + AV1D_Y_CAP;
            frame = {y, u, u + AV1D_UV_CAP, m.width, m.height, m.stride,
                     av1d_uv_stride(m.width), m.index, m.pts,
                     m.primaries, m.transfer, m.coeffs, m.fullRange};
            return 0;
        }
        return fail(-EPROTO);
    }

private:
    struct Fd {
        int fd = -1;
        Fd() = default;
        ~Fd() { reset(); }
        Fd(const Fd&) = delete;
        Fd& operator=(const Fd&) = delete;
        void reset(int value = -1) {
            if (fd >= 0) ::close(fd);
            fd = value;
        }
    };
    // Some temporal units don't show a frame. Bound their tracking window.
    struct Tag {uint64_t index; int64_t pts; bool live;};
    static constexpr unsigned kTags = 96;
    Tag tags_[kTags] = {};
    unsigned next_ = 0;
    uint32_t seq_ = 0;
    pid_t pid_ = -1;
    Fd socket_, child_;
    uint8_t *in_ = static_cast<uint8_t *>(MAP_FAILED);
    uint8_t *out_ = static_cast<uint8_t *>(MAP_FAILED);

    void resetTags() {
        for (auto& t : tags_) t.live = false;
        next_ = 0;
    }
    bool reap() {
        for (int i = 0; i < 60; ++i) {
            int status;
            const pid_t pid = ::waitpid(pid_, &status, WNOHANG);
            if (pid == pid_ || (pid < 0 && errno == ECHILD)) return true;
            ::usleep(2000);
        }
        return false;
    }
    int fail(int rc) {
        close();
        errno = -rc;
        return rc;
    }
    int command(uint32_t op, Av1dMsg& m) {
        if (socket_.fd < 0) return -ENOTCONN;
        m.magic = AV1D_MAGIC;
        m.version = AV1D_VERSION;
        m.op = op;
        m.seq = ++seq_;
        const int64_t deadline = av1d_now_ms()+AV1D_TIMEOUT_MS;
        int rc = av1d_transfer(socket_.fd, 1, &m, deadline);
        if (!rc) rc = av1d_transfer(socket_.fd, 0, &m, deadline);
        if (rc) return fail(rc);
        if (m.magic != AV1D_MAGIC || m.version != AV1D_VERSION ||
            m.op != op || m.seq != seq_ || (op != AV1D_RECEIVE && m.slot) || m.rc > 0 ||
            m.rc < -4095) return fail(-EPROTO);
        if (!m.rc || (m.rc == -EAGAIN && (op == AV1D_PUSH || op == AV1D_RECEIVE)))
            return m.rc;
        return fail(m.rc);
    }
    bool start() {
        Fd mem, peer, executable;
        int pair[2];
#ifdef __ANDROID__
        // Open and pin before spawning: the parent directory may be writable
        // by shell. The final file itself must be root-owned and immutable to shell.
        executable.reset(::open(AV1D_WORKER_PATH,
                                O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK));
        struct stat st;
        if (executable.fd < 0 || ::fstat(executable.fd, &st)) return false;
        if (!S_ISREG(st.st_mode) || st.st_uid != 0 ||
            (st.st_mode & (S_ISUID|S_ISGID|0022)) || !(st.st_mode & 0001)) {
            errno = EACCES;
            return false;
        }
        mem.reset(::memfd_create("ct1105-av1", MFD_CLOEXEC|MFD_ALLOW_SEALING));
        if (mem.fd < 0 || ::ftruncate(mem.fd, AV1D_TOTAL) ||
            ::fcntl(mem.fd, F_ADD_SEALS, AV1D_SEALS)) return false;
        if (::socketpair(AF_UNIX, AV1D_SOCKET_TYPE|SOCK_CLOEXEC, 0, pair)) return false;
#else
        char path[] = "./ct1105-shm.XXXXXX";
        mem.reset(::mkstemp(path));
        if (mem.fd < 0 || ::unlink(path) || ::ftruncate(mem.fd, AV1D_TOTAL)) return false;
        if (::socketpair(AF_UNIX, AV1D_SOCKET_TYPE, 0, pair)) return false;
#endif
        socket_.reset(pair[0]);
        peer.reset(pair[1]);
        in_ = static_cast<uint8_t *>(::mmap(nullptr, AV1D_INPUT, PROT_READ|PROT_WRITE,
                                            MAP_SHARED, mem.fd, 0));
        out_ = static_cast<uint8_t *>(::mmap(nullptr, AV1D_OUTPUT, PROT_READ,
                                             MAP_SHARED, mem.fd, AV1D_INPUT));
        if (in_ == MAP_FAILED || out_ == MAP_FAILED) return false;
        // Scratch descriptors are outside the destination fd range. No inherited
        // Binder, gralloc, driver, log, host environment or directory descriptors.
        Fd socketCopy, memCopy, exeCopy;
        socketCopy.reset(::fcntl(peer.fd, F_DUPFD_CLOEXEC, 6));
        memCopy.reset(::fcntl(mem.fd, F_DUPFD_CLOEXEC, 6));
        if (socketCopy.fd < 0 || memCopy.fd < 0) return false;
#ifdef __ANDROID__
        exeCopy.reset(::fcntl(executable.fd, F_DUPFD_CLOEXEC, 6));
        if (exeCopy.fd < 0) return false;
        const char *program = "/proc/self/fd/5";
#else
        const char *program = "./host-worker";
#endif
        posix_spawn_file_actions_t actions;
        posix_spawnattr_t attr;
        int rc = posix_spawn_file_actions_init(&actions);
        if (rc) {errno = rc; return false;}
        rc = posix_spawnattr_init(&attr);
        if (rc) {posix_spawn_file_actions_destroy(&actions); errno = rc; return false;}
        rc = posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT);
        if (!rc) rc = posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDWR, 0);
        if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, 0, 1);
        if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, 0, 2);
        if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, socketCopy.fd, AV1D_SOCKET);
        if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, memCopy.fd, AV1D_MEMORY);
#ifdef __ANDROID__
        if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, exeCopy.fd, AV1D_EXE);
#endif
        char name[] = "ct1105-dav1d64";
        char *argv[] = {name, nullptr};
        char *env[] = {nullptr};
        pid_t pid = -1;
        if (!rc) rc = posix_spawn(&pid, program, &actions, &attr, argv, env);
        posix_spawnattr_destroy(&attr);
        posix_spawn_file_actions_destroy(&actions);
        if (rc || pid <= 0) {errno = rc ? rc : ECHILD; return false;}
        pid_ = pid;
#ifdef __ANDROID__
        child_.reset(::pidfd_open(pid_, 0));
        if (child_.fd < 0) return false;
#endif
        return true;
    }
};
} // namespace ct1105
