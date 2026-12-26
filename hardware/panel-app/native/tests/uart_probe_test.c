#include <unistd.h>
#include <stddef.h>
static ssize_t tracked_read(int fd, void *buffer, size_t length);
#define read tracked_read
#define UART_PROBE_TEST
#include "../uart_probe.c"
#undef read
#include <assert.h>
#include <pthread.h>
#include <stdlib.h>
#ifdef __APPLE__
#include <util.h>
#else
#include <pty.h>
#endif

static const char *NONCE = "0123456789abcdef";
static size_t probe_read_bytes, probe_read_lines;

static ssize_t tracked_read(int fd, void *buffer, size_t length) {
    ssize_t count = read(fd, buffer, length);
    if (count > 0) {
        probe_read_bytes += (size_t)count;
        const unsigned char *input = buffer;
        for (ssize_t i = 0; i < count; ++i) if (input[i] == '\n') probe_read_lines++;
    }
    return count;
}

struct trial {
    int slave, milliseconds;
    struct probe_result result;
};

static void *run_trial(void *opaque) {
    struct trial *trial = opaque;
    trial->result = probe_fd(trial->slave, NONCE, trial->milliseconds);
    return NULL;
}

static int read_line(int fd, char *output, size_t capacity, int timeout) {
    size_t used = 0;
    int64_t deadline = now_ms() + timeout;
    while (used + 1 < capacity) {
        struct pollfd p = {fd, POLLIN, 0};
        int64_t left = deadline - now_ms();
        if (left <= 0 || poll(&p, 1, (int)left) <= 0) break;
        ssize_t count = read(fd, output + used, 1);
        if (count != 1) break;
        used++;
        if (output[used - 1] == '\n') break;
    }
    output[used] = 0;
    return (int)used;
}

static void expect_ready(int fd, int timeout) {
    char line[128];
    assert(read_line(fd, line, sizeof(line), timeout) == 2);
    assert(strcmp(line, "\r\n") == 0);
    assert(read_line(fd, line, sizeof(line), 100) > 0);
    assert(strcmp(line, "CT1105_UART_READY:0123456789abcdef\r\n") == 0);
}

static void equal_termios(const struct termios *a, const struct termios *b) {
    tcflag_t local_mask = (tcflag_t)~0;
#ifdef __APPLE__
    local_mask &= ~PENDIN;
#endif
    assert(a->c_iflag == b->c_iflag && a->c_oflag == b->c_oflag);
    assert((a->c_lflag & local_mask) == (b->c_lflag & local_mask) && a->c_cflag == b->c_cflag);
    assert(memcmp(a->c_cc, b->c_cc, sizeof(a->c_cc)) == 0);
    assert(cfgetispeed(a) == cfgetispeed(b) && cfgetospeed(a) == cfgetospeed(b));
}

static void test_trial(int mode) {
    int master, slave;
    assert(openpty(&master, &slave, NULL, NULL, NULL) == 0);
    assert(fcntl(slave, F_SETFL, fcntl(slave, F_GETFL) | O_NONBLOCK) == 0);
    struct termios before, during, after;
    assert(tcgetattr(slave, &before) == 0);
    int duration = mode == 6 ? 3500 : mode == 8 ? 6500 : mode == 0 || mode == 4 || mode == 7 ? 1000 : 250;
    struct trial trial = {slave, duration, {0}};
    pthread_t thread;
    probe_read_bytes = 0; probe_read_lines = 0;
    int64_t started = now_ms();
    assert(pthread_create(&thread, NULL, run_trial, &trial) == 0);
    char line[128];
    expect_ready(master, 1000);
    assert(tcgetattr(slave, &during) == 0);
    assert(cfgetispeed(&during) == B115200 && cfgetospeed(&during) == B115200);
    assert((during.c_cflag & (CSIZE | PARENB | CSTOPB | CRTSCTS)) == CS8);
    assert((during.c_iflag & (IXON | IXOFF | IXANY)) == 0);
    assert((during.c_lflag & (ECHO | ICANON | ISIG)) == 0);
    if (mode == 0) {
        const char *payload = "CT1105_UART_PING:0123456789abcdef\r\n";
        for (size_t i = 0; i < strlen(payload); ++i) assert(write(master, payload + i, 1) == 1);
    } else if (mode == 1) {
        const char *payload = "CT1105_UART_PING:ffffffffffffffff\r\n$(id)\r\nCT1105_UART_PING:0123456789abcdef\n";
        assert(write(master, payload, strlen(payload)) == (ssize_t)strlen(payload));
    } else if (mode == 2) {
        assert(pthread_kill(thread, SIGTERM) == 0);
    } else if (mode == 3) {
        char flood[4159]; memset(flood, 'x', sizeof(flood));
        size_t sent = 0;
        while (sent < sizeof(flood)) {
            ssize_t count = write(master, flood + sent, sizeof(flood) - sent);
            assert(count > 0); sent += (size_t)count;
        }
    } else if (mode == 4) {
        char garbage[100]; memset(garbage, 'x', sizeof(garbage));
        assert(write(master, garbage, sizeof(garbage)) == sizeof(garbage));
        const char *payload = "\nCT1105_UART_PING:0123456789abcdef\r\n";
        assert(write(master, payload, strlen(payload)) == (ssize_t)strlen(payload));
    } else if (mode == 6 || mode == 7) {
        if (mode == 6) {
            expect_ready(master, 3000);
            assert(now_ms() - started >= 1900);
        }
        const char *payload = "\r\nCT1105_UART_PING:0123456789abcdef\r\n";
        assert(write(master, payload, strlen(payload)) == (ssize_t)strlen(payload));
    } else if (mode == 8) {
        expect_ready(master, 3000);
        assert(now_ms() - started >= 1900);
        expect_ready(master, 3000);
        assert(now_ms() - started >= 3900);
    }
    assert(pthread_join(thread, NULL) == 0);
    assert(probe_read_bytes <= INPUT_LIMIT);
    assert(trial.result.received_bytes == (int)probe_read_bytes);
    assert(trial.result.received_lines == (int)probe_read_lines);
    const int expected_bytes[] = {35, 76, 0, 4096, 136, 0, 37, 37, 0};
    const int expected_lines[] = {1, 3, 0, 0, 2, 0, 2, 2, 0};
    assert(trial.result.received_bytes == expected_bytes[mode]);
    assert(trial.result.received_lines == expected_lines[mode]);
    if (mode == 3) assert(probe_read_bytes == INPUT_LIMIT);
    assert(now_ms() - started < duration + 750);
    assert(trial.result.ready_written && trial.result.termios_changed && trial.result.termios_restored);
    assert(tcgetattr(slave, &after) == 0); equal_termios(&before, &after);
    if (mode == 0 || mode == 4 || mode == 6 || mode == 7) {
        assert(trial.result.matched && trial.result.ack_written);
        assert(strcmp(trial.result.reason, "uart_roundtrip_confirmed") == 0);
        assert(read_line(master, line, sizeof(line), 100) > 0);
        assert(strcmp(line, "CT1105_UART_ACK:0123456789abcdef\r\n") == 0);
    } else {
        assert(!trial.result.matched && !trial.result.ack_written);
        assert(strcmp(trial.result.reason, mode == 2 ? "uart_cancelled" : mode == 3 ? "uart_input_limit" : "uart_timeout") == 0);
        assert(read_line(master, line, sizeof(line), 20) == 0);
    }
    close(master); close(slave);
}

int main(void) {
    assert(valid_nonce(NONCE));
    assert(!valid_nonce(NULL) && !valid_nonce("short") && !valid_nonce("0123456789abcdeG"));
    struct probe_result bad = probe_fd(-1, NONCE, 100);
    assert(!bad.termios_changed && !bad.ready_written && !bad.termios_restored);
    assert(bad.received_bytes == 0 && bad.received_lines == 0);
    assert(strcmp(bad.reason, "uart_termios_read") == 0);
    struct sigaction before, after;
    assert(sigaction(SIGTERM, NULL, &before) == 0);
    for (int mode = 0; mode <= 8; ++mode) test_trial(mode);
    assert(sigaction(SIGTERM, NULL, &after) == 0);
    assert(before.sa_handler == after.sa_handler);
    puts("uart_probe_test: nine PTY scenarios and guards passed");
    return 0;
}
