#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
#ifndef UART_PROBE_TEST
#include <jni.h>
#include <sys/sysmacros.h>
#endif

#define PROBE_MILLISECONDS 25000
#define INPUT_LIMIT 4096
#define READY_INTERVAL_MS 2000
#define READY_LIMIT 3
#define UART_PATH "/dev/ttyAMA0"

struct probe_result {
    const char *reason;
    int ready_written, matched, ack_written, termios_changed, termios_restored, device_verified;
    int received_bytes, received_lines;
};

static volatile sig_atomic_t cancelled;

static void cancel_probe(int signal_number) {
    (void)signal_number;
    cancelled = 1;
}

static int64_t now_ms(void) {
    struct timespec value;
    if (clock_gettime(CLOCK_MONOTONIC, &value) != 0) return -1;
    return (int64_t)value.tv_sec * 1000 + value.tv_nsec / 1000000;
}

static int valid_nonce(const char *nonce) {
    if (!nonce || strlen(nonce) != 16) return 0;
    for (int i = 0; i < 16; ++i)
        if (!((nonce[i] >= '0' && nonce[i] <= '9') || (nonce[i] >= 'a' && nonce[i] <= 'f'))) return 0;
    return 1;
}

static int wait_fd(int fd, short event, int64_t deadline) {
    for (;;) {
        int64_t now = now_ms();
        if (now < 0 || now >= deadline || cancelled) return 0;
        int64_t remaining = deadline - now;
        struct pollfd p = {fd, event, 0};
        int result = poll(&p, 1, remaining < 100 ? (int)remaining : 100);
        if (result < 0) { if (errno == EINTR) continue; return -1; }
        if (p.revents & (POLLERR | POLLHUP | POLLNVAL)) return -1;
        if (result > 0 && (p.revents & event)) return 1;
    }
}

static int send_marker(int fd, const char *marker, int64_t deadline) {
    size_t left = strlen(marker);
    while (left) {
        if (wait_fd(fd, POLLOUT, deadline) != 1) return 0;
        ssize_t count = write(fd, marker, left);
        if (count < 0) { if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) continue; return 0; }
        if (count == 0) return 0;
        marker += count; left -= (size_t)count;
    }
    return 1;
}

static int restore_termios(int fd, const struct termios *saved) {
    for (int attempt = 0; attempt < 3; ++attempt) {
        if (tcsetattr(fd, TCSANOW, saved) == 0) {
            struct termios observed;
            tcflag_t local_mask = (tcflag_t)~0;
#ifdef __APPLE__
            local_mask &= ~PENDIN;
#endif
            return tcgetattr(fd, &observed) == 0 && observed.c_iflag == saved->c_iflag
                && observed.c_oflag == saved->c_oflag && observed.c_cflag == saved->c_cflag
                && (observed.c_lflag & local_mask) == (saved->c_lflag & local_mask)
                && memcmp(observed.c_cc, saved->c_cc, sizeof(saved->c_cc)) == 0
                && cfgetispeed(&observed) == cfgetispeed(saved)
                && cfgetospeed(&observed) == cfgetospeed(saved);
        }
        if (errno != EINTR) return 0;
    }
    return 0;
}

static struct probe_result probe_fd(int fd, const char *nonce, int milliseconds) {
    struct probe_result result = {"uart_preflight", 0, 0, 0, 0, 0, 1, 0, 0};
    struct termios saved, raw;
    struct sigaction handler, old_int, old_term;
    int saved_valid = 0, int_set = 0, term_set = 0;
    int64_t started = now_ms();
    if (!valid_nonce(nonce) || started < 0 || milliseconds < 1 || milliseconds > PROBE_MILLISECONDS) return result;
    int64_t deadline = started + milliseconds;
    cancelled = 0;
    memset(&handler, 0, sizeof(handler));
    handler.sa_handler = cancel_probe;
    sigemptyset(&handler.sa_mask);
    if (sigaction(SIGINT, &handler, &old_int) != 0) { result.reason = "uart_signal_guard"; goto cleanup; }
    int_set = 1;
    if (sigaction(SIGTERM, &handler, &old_term) != 0) { result.reason = "uart_signal_guard"; goto cleanup; }
    term_set = 1;
    if (tcgetattr(fd, &saved) != 0) { result.reason = "uart_termios_read"; goto cleanup; }
    saved_valid = 1;
    raw = saved;
    cfmakeraw(&raw);
    raw.c_iflag &= ~(IXON | IXOFF | IXANY);
    raw.c_cflag &= ~(CSIZE | PARENB | PARODD | CSTOPB | CRTSCTS | HUPCL);
    raw.c_cflag |= CS8 | CLOCAL | CREAD;
    raw.c_cc[VMIN] = 0;
    raw.c_cc[VTIME] = 0;
    if (cfsetispeed(&raw, B115200) != 0 || cfsetospeed(&raw, B115200) != 0) {
        result.reason = "uart_baud_set"; goto cleanup;
    }
    if (tcsetattr(fd, TCSANOW, &raw) != 0) { result.reason = "uart_termios_set"; goto cleanup; }
    result.termios_changed = 1;
    struct termios observed;
    if (tcgetattr(fd, &observed) != 0 || cfgetispeed(&observed) != B115200 || cfgetospeed(&observed) != B115200
            || (observed.c_cflag & (CSIZE | PARENB | PARODD | CSTOPB | CRTSCTS)) != CS8
            || (observed.c_iflag & (IXON | IXOFF | IXANY | ICRNL | INLCR | IGNCR)) != 0
            || (observed.c_oflag & OPOST) != 0 || (observed.c_lflag & (ECHO | ICANON | ISIG | IEXTEN)) != 0
            || observed.c_cc[VMIN] != 0 || observed.c_cc[VTIME] != 0) {
        result.reason = "uart_termios_readback"; goto cleanup;
    }
    char ready[64], expected[64], ack[64], line[64];
    snprintf(ready, sizeof(ready), "\r\nCT1105_UART_READY:%s\r\n", nonce);
    snprintf(expected, sizeof(expected), "CT1105_UART_PING:%s\r\n", nonce);
    snprintf(ack, sizeof(ack), "CT1105_UART_ACK:%s\r\n", nonce);
    if (!send_marker(fd, ready, deadline)) { result.reason = "uart_ready_write"; goto cleanup; }
    result.ready_written = 1;
    size_t used = 0, received = 0;
    int overflow = 0, ready_count = 1;
    int64_t next_ready = started + READY_INTERVAL_MS;
    result.reason = "uart_timeout";
    while (received < INPUT_LIMIT) {
        int64_t current = now_ms();
        if (current < 0 || current >= deadline || cancelled) {
            if (cancelled) result.reason = "uart_cancelled";
            break;
        }
        if (ready_count < READY_LIMIT && current >= next_ready) {
            if (!send_marker(fd, ready, deadline)) { result.reason = "uart_ready_write"; goto cleanup; }
            ready_count++;
            next_ready = started + ready_count * READY_INTERVAL_MS;
        }
        int64_t receive_deadline = deadline;
        if (ready_count < READY_LIMIT && next_ready < receive_deadline) receive_deadline = next_ready;
        int available = wait_fd(fd, POLLIN, receive_deadline);
        if (available == 0) { if (cancelled) { result.reason = "uart_cancelled"; break; } continue; }
        if (available < 0) { result.reason = "uart_read_poll"; break; }
        unsigned char input[64];
        size_t capacity = INPUT_LIMIT - received;
        if (capacity > sizeof(input)) capacity = sizeof(input);
        ssize_t count = read(fd, input, capacity);
        if (count < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) continue;
            result.reason = "uart_read"; break;
        }
        if (count == 0) continue;
        received += (size_t)count;
        result.received_bytes = (int)received;
        for (ssize_t i = 0; i < count; ++i) if (input[i] == '\n') result.received_lines++;
        if (received > INPUT_LIMIT) { result.reason = "uart_input_limit"; break; }
        for (ssize_t i = 0; i < count; ++i) {
            if (used < sizeof(line)) line[used++] = (char)input[i]; else overflow = 1;
            if (input[i] != '\n') continue;
            if (!overflow && used == strlen(expected) && memcmp(line, expected, used) == 0) {
                result.matched = 1;
                result.ack_written = send_marker(fd, ack, deadline);
                result.reason = result.ack_written ? "uart_roundtrip_confirmed" : "uart_ack_write";
                goto cleanup;
            }
            used = 0; overflow = 0;
        }
        if (received == INPUT_LIMIT) result.reason = "uart_input_limit";
    }
cleanup:
    if (saved_valid) {
        result.termios_restored = restore_termios(fd, &saved);
        if (!result.termios_restored) result.reason = "uart_termios_restore_failed";
    }
    if (term_set && sigaction(SIGTERM, &old_term, NULL) != 0) result.reason = "uart_signal_restore_failed";
    if (int_set && sigaction(SIGINT, &old_int, NULL) != 0) result.reason = "uart_signal_restore_failed";
    return result;
}

#ifndef UART_PROBE_TEST
static int same_node(const struct stat *a, const struct stat *b) {
    return a->st_dev == b->st_dev && a->st_ino == b->st_ino && a->st_mode == b->st_mode
        && a->st_uid == b->st_uid && a->st_gid == b->st_gid && a->st_rdev == b->st_rdev;
}

JNIEXPORT jstring JNICALL
Java_net_quber_afactorymode_UartProbe_runNative(JNIEnv *env, jclass type, jstring value) {
    (void)type;
    struct probe_result result = {"uart_native_preflight", 0, 0, 0, 0, 0, 0, 0, 0};
    int fd = -1, locked = 0;
    const char *nonce = NULL;
    struct stat before, opened, after;
    if (getuid() != 0 || geteuid() != 0 || !value) goto finish;
    nonce = (*env)->GetStringUTFChars(env, value, NULL);
    if (!nonce || !valid_nonce(nonce)) goto finish;
    if (lstat(UART_PATH, &before) != 0 || !S_ISCHR(before.st_mode)
            || major(before.st_rdev) != 204 || minor(before.st_rdev) != 64) {
        result.reason = "uart_device_identity"; goto finish;
    }
    fd = open(UART_PATH, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) { result.reason = "uart_open"; goto finish; }
    if (fstat(fd, &opened) != 0 || lstat(UART_PATH, &after) != 0
            || !same_node(&before, &opened) || !same_node(&opened, &after) || !isatty(fd)) {
        result.reason = "uart_device_changed"; goto finish;
    }
    result.device_verified = 1;
    if (flock(fd, LOCK_EX | LOCK_NB) != 0) { result.reason = "uart_probe_busy"; goto finish; }
    locked = 1;
    result = probe_fd(fd, nonce, PROBE_MILLISECONDS);
finish:
    if (locked) flock(fd, LOCK_UN);
    if (fd >= 0) close(fd);
    if (nonce) (*env)->ReleaseStringUTFChars(env, value, nonce);
    char report[512];
    int ok = result.matched && result.ack_written && result.termios_restored
        && strcmp(result.reason, "uart_roundtrip_confirmed") == 0;
    snprintf(report, sizeof(report),
        "{\"schema\":1,\"status\":\"%s\",\"reason\":\"%s\",\"readyWritten\":%s,"
        "\"matched\":%s,\"ackWritten\":%s,\"termiosChanged\":%s,\"termiosRestored\":%s,\"deviceVerified\":%s,"
        "\"receivedBytes\":%d,\"receivedLines\":%d,\"maximumMs\":25000}",
        ok ? "ok" : "error", result.reason, result.ready_written ? "true" : "false",
        result.matched ? "true" : "false", result.ack_written ? "true" : "false",
        result.termios_changed ? "true" : "false", result.termios_restored ? "true" : "false",
        result.device_verified ? "true" : "false", result.received_bytes, result.received_lines);
    return (*env)->NewStringUTF(env, report);
}
#endif
