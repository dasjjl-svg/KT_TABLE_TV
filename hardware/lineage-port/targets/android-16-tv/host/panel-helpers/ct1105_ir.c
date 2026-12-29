// SPDX-License-Identifier: GPL-2.0-only
// CT1105-SB UEI QuickSet Mini IR Blaster CLI & Diagnostics Tool (LineageOS 23.2).
// Preserves 100% backward compatibility with existing ct1105_ir commands while adding:
// - General UEI com.uei.d.f waveform encoding (JSON / LIRC / Pronto / Samsung 56bx2 / NEC32 / Samsung32 / LG28)
// - Configurable repeat count (1..5, matching stock /bin/irblaster 3x) & timed continuous hold + stopIR
// - Explicit opt-in stock FDRA codeset installation (T2051 Samsung TV, T1860 LG TV) & removal
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#include "ct1105_ir_codec.h"
#include "ct1105_ir_proto.h"

#ifndef CT_IR_TEST
#include <ctype.h>
#include <dirent.h>
#include <linux/lirc.h>
#include <signal.h>
#include <sys/sysmacros.h>
#include <sys/system_properties.h>
#endif

#define PORT "/dev/ttyAMA2"
#define SYS "/sys/class/tty/ttyAMA2/"
static int uart = -1;
#ifndef CT_IR_TEST
static struct termios saved;
static int restore;
static void cleanup(void) {
    if (uart < 0)
        return;
    if (restore && tcsetattr(uart, TCSANOW, &saved))
        perror("restore termios");
    close(uart);
    uart = -1;
}
#else
// Offline tests use an inherited socketpair descriptor only, with zero hardware access.
static void open_ir(void) { uart = STDIN_FILENO; }
#endif

static _Noreturn void fail(const char *s) {
    fprintf(stderr, "IR: %s\n", s);
    exit(1);
}
static void check(int rc, const char *s) {
    if (rc < 0) {
        perror(s);
        exit(1);
    }
}

#ifndef CT_IR_TEST
static unsigned long number(const char *path) {
    char buf[40];
    FILE *f = fopen(path, "r");
    if (!f || !fgets(buf, sizeof buf, f))
        fail("cannot verify UART");
    fclose(f);
    return strtoul(buf, NULL, 0);
}

static void check_users(dev_t dev) {
    DIR *proc = opendir("/proc");
    if (!proc)
        fail("cannot check users");
    struct dirent *pid, *fd;
    while ((pid = readdir(proc))) {
        if (!isdigit((unsigned char)pid->d_name[0]) || atoi(pid->d_name) == getpid())
            continue;
        char path[64];
        snprintf(path, sizeof path, "/proc/%d/fd", atoi(pid->d_name));
        DIR *fds = opendir(path);
        if (!fds) {
            if (errno == ENOENT || errno == ESRCH)
                continue;
            fail("cannot check process descriptors");
        }
        while ((fd = readdir(fds))) {
            if (!isdigit((unsigned char)fd->d_name[0]))
                continue;
            struct stat st;
            if (fstatat(dirfd(fds), fd->d_name, &st, 0) == 0 && S_ISCHR(st.st_mode) &&
                st.st_rdev == dev)
                fail("UART already in use");
        }
        closedir(fds);
    }
    closedir(proc);
}

static void protect_transaction(void) {
    sigset_t set;
    sigemptyset(&set);
    sigaddset(&set, SIGINT);
    sigaddset(&set, SIGHUP);
    sigaddset(&set, SIGTERM);
    sigaddset(&set, SIGPIPE);
    sigaddset(&set, SIGQUIT);
    check(sigprocmask(SIG_BLOCK, &set, NULL), "sigprocmask");
}

static void open_ir(void) {
    protect_transaction();
    char device[PROP_VALUE_MAX];
    __system_property_get("ro.product.device", device);
    if (strcmp(device, "ct1105_sb_android16") || number(SYS "iomem_base") != 0xf8b02000UL)
        fail("wrong device or UART");
    uart = open(PORT, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    check(uart, PORT);
    atexit(cleanup);
    struct stat st;
    check(fstat(uart, &st), "fstat");
    if (!S_ISCHR(st.st_mode) || major(st.st_rdev) != 204 || minor(st.st_rdev) != 66)
        fail("unexpected device node");
    check(flock(uart, LOCK_EX | LOCK_NB), "port lock");
    check_users(st.st_rdev);
    int busy = 0;
    check(ioctl(uart, TIOCGEXCL, &busy), "TIOCGEXCL");
    if (busy)
        fail("port busy");
    check(ioctl(uart, TIOCGETD, &busy), "TIOCGETD");
    if (busy)
        fail("port in use");
    if (number(SYS "uartclk") != 75000000UL)
        fail("unexpected clock");
    check(tcgetattr(uart, &saved), "tcgetattr");
    struct termios t = saved;
    cfmakeraw(&t);
    t.c_cflag = CREAD | CLOCAL | CS8;
    t.c_cc[VMIN] = 1;
    t.c_cc[VTIME] = 0;
    check(cfsetspeed(&t, B19200), "speed");
    check(tcsetattr(uart, TCSANOW, &t), "tcsetattr");
    restore = 1;
    struct pollfd p = {uart, POLLIN, 0};
    if (poll(&p, 1, 30) != 0)
        fail("unexpected input, abort");
}
#endif

static int64_t ms(void) {
    struct timespec ts;
    check(clock_gettime(CLOCK_MONOTONIC, &ts), "clock");
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void sleep_ms(unsigned delay_ms) {
#ifdef CT_IR_TEST
    (void)delay_ms;
#else
    usleep((useconds_t)delay_ms * 1000U);
#endif
}

static void take(uint8_t *out, size_t len, int64_t deadline) {
    while (len) {
        int timeout = (int)(deadline - ms());
        if (timeout <= 0)
            fail("incomplete response");
        struct pollfd d = {uart, POLLIN, 0};
        int r = poll(&d, 1, timeout);
        if (r < 0 && errno == EINTR)
            continue;
        check(r, "poll");
        if (!r)
            fail("response timeout");
        ssize_t n = read(uart, out, len);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            continue;
        if (n <= 0)
            fail("UART read error");
        out += n;
        len -= n;
    }
}

static size_t frame(uint8_t *data, size_t cap, int64_t deadline) {
    uint8_t head[2];
    take(head, 2, deadline);
    size_t n = head[0] * 256U + head[1];
    if (!n || n > cap)
        fail("invalid response size");
    take(data, n, deadline);
    if (data[0]) {
        fprintf(stderr, "UEI status=0x%02x\n", data[0]);
        fail("controller rejected request");
    }
    return n;
}

static void write_once(const uint8_t *pkt, size_t len) {
    struct pollfd idle = {uart, POLLIN, 0};
    if (poll(&idle, 1, 0) != 0)
        fail("unexpected input before request");
    if (write(uart, "\0", 1) != 1)
        fail("wake failed");
#ifndef CT_IR_TEST
    usleep(20000);
#endif
    if (write(uart, pkt, len) != (ssize_t)len)
        fail("incomplete request");
}

static void send_stop_ir(void) {
    uint8_t r[16];
    if (write(uart, "\0", 1) != 1)
        fail("stopIR write failed");
    size_t n = frame(r, sizeof r, ms() + 1000);
    if (n != 1)
        fail("unexpected stopIR response");
}

enum { KEY = 1, MAP = 2, VERSION = 11, DELETE_CODE = 12, PATTERN = 16, LIST = 17, DOWNLOAD = 34 };

static void request_ex(int command, uint32_t code, int key, uint8_t flag) {
    uint8_t pkt[14] = {'M', 'i', 'n', 'i', 0, 0};
    pkt[6] = (uint8_t)command;
    pkt[7] = (uint8_t)(code >> 16);
    pkt[8] = (uint8_t)(code >> 8);
    pkt[9] = (uint8_t)code;
    pkt[10] = (uint8_t)key;
    pkt[11] = flag;
    switch (command) {
    case VERSION:
    case LIST:
        pkt[5] = 1;
        break;
    case MAP:
    case DELETE_CODE:
        pkt[5] = 4;
        break;
    case KEY:
        pkt[5] = 8;
        break;
    default:
        fail("unsupported command");
    }
    write_once(pkt, (size_t)pkt[5] + 6U);
}

static void request(int command, unsigned code, int key) {
    request_ex(command, code, key, 0x80);
}

static size_t query(int cmd, unsigned code, uint8_t *reply, size_t cap) {
    if (cmd == KEY)
        fail("a key is not a query");
    request(cmd, code, 0);
    int64_t deadline = ms() + 1400;
    size_t n = frame(reply, cap, deadline);
    if (n == 1)
        n = frame(reply, cap, deadline);
    if (n <= 1)
        fail("missing query data");
    return n - 1;
}

static void expect_two_stage_ok(const char *label) {
    uint8_t r[64];
    int64_t t0 = ms();
    size_t n = frame(r, sizeof r, t0 + 1500);
    if (n != 1)
        fail("unexpected ACK size");
    int64_t t_ack = ms() - t0;
    printf("%sUEI ACK status=0 length=%zu (%lldms)\n", label, n, (long long)t_ack);
    fflush(stdout);
    struct pollfd p = {uart, POLLIN, 0};
    int rc = poll(&p, 1, 2000);
    check(rc, "second response");
    if (!rc)
        fail("missing completion status");
    n = frame(r, sizeof r, ms() + 400);
    if (n != 1)
        fail("unexpected completion size");
    printf("UEI final status=0 length=%zu (%lldms)\n", n, (long long)(ms() - t0));
}

struct binding {
    const char *name;
    int id;
};
static const struct binding keys[] = {
    {"info", 46},      {"power", 1},      {"on", 2},         {"off", 3},
    {"vol+", 6},       {"vol-", 7},       {"mute", 8},       {"ch+", 4},
    {"ch-", 5},        {"input", 22},     {"hdmi1", 73},     {"hdmi2", 74},
    {"hdmi3", 75},     {"hdmi4", 76},     {"up", 38},        {"down", 39},
    {"left", 40},      {"right", 41},     {"ok", 42},        {"back", 37},
    {"home", 121},     {"menu", 33},      {"exit", 36},      {"guide", 35},
    {"play", 24},      {"pause", 26},     {"stop", 25},      {"0", 18},
    {"1", 9},          {"2", 10},         {"3", 11},         {"4", 12},
    {"5", 13},         {"6", 14},         {"7", 15},         {"8", 16},
    {"9", 17},         {"temp+", 30},     {"temp-", 31},     {"fan+", 44},
    {"fan-", 45},      {"fan-mode", 77},  {"fan-speed", 80}, {"swing-ud", 53},
    {"swing-lr", 58},  {NULL, 0}};

static int key_id_ext(const char *s, bool allow_appliance_names) {
    for (const struct binding *k = keys; k->name; k++) {
        if (!allow_appliance_names && k->id == 30)
            break;
        if (!strcmp(k->name, s))
            return k->id;
    }
    if (s[0] == '#' && strlen(s) >= 2 && strlen(s) <= 4 &&
        strspn(s + 1, "0123456789") == strlen(s + 1)) {
        int id = atoi(s + 1);
        if (id > 0 && id <= 255)
            return id;
    }
    fail("unknown TV key (numeric key IDs use # followed by decimal digits)");
}

static int key_id(const char *s) { return key_id_ext(s, false); }

static unsigned tv_code(const char *s) {
    if (strlen(s) != 5 || s[0] != 'T' || strspn(s + 1, "0123456789") != 4)
        fail("expected TV code Tnnnn");
    return (unsigned)atoi(s + 1);
}

static void version(int show) {
    uint8_t r[32];
    size_t n = query(VERSION, 0, r, sizeof r);
    if (n != CT_IR_EXPECTED_FW_LEN || memcmp(r + 1, CT_IR_EXPECTED_FW, CT_IR_EXPECTED_FW_LEN))
        fail("unrecognized UEI firmware; check hardware before sending");
    if (show)
        printf("UEI Mini %.*s\n", (int)n, r + 1);
}

static int list_check(int show, uint32_t wanted, bool must_exist) {
    uint8_t r[768];
    size_t n = query(LIST, 0, r, sizeof r);
    unsigned count = r[1];
    if (n != 1 + count * 3)
        fail("invalid code list");
    int found = 0;
    for (unsigned i = 0; i < count; i++) {
        const uint8_t *p = &r[2 + 3 * i];
        uint32_t v = ((uint32_t)p[0] << 16) | ((uint32_t)p[1] << 8) | p[2];
        if (show) {
            if (v <= 9999U)
                printf("T%04u\n", v);
            else
                printf("0x%06x\n", v);
        }
        if (v == wanted)
            found = 1;
    }
    if (!show && must_exist && !found)
        fail("TV code not installed");
    return found;
}

static void list(int show, unsigned wanted) { (void)list_check(show, wanted, true); }

static void keymap_ext(uint32_t code, int wanted, int ids, bool allow_appliance_names) {
    uint8_t r[257];
    size_t n = query(MAP, code, r, sizeof r);
    if (wanted) {
        if (!memchr(r + 1, wanted, n))
            fail("key not supported by this TV code");
        return;
    }
    int first = 1;
    if (ids) {
        for (size_t i = 1; i <= n; i++)
            printf("%s%u", i == 1 ? "" : " ", r[i]);
    } else {
        for (const struct binding *k = keys; k->name; k++) {
            if (!allow_appliance_names && k->id == 30)
                break;
            if (!memchr(r + 1, k->id, n))
                continue;
            printf("%s%s", first ? "" : " ", k->name);
            first = 0;
        }
    }
    puts("");
}

static void keymap(unsigned code, int wanted, int ids) { keymap_ext(code, wanted, ids, false); }

#ifndef CT_IR_TEST
static int arm_receiver(void) {
    int fd = open("/dev/lirc0", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    check(fd, "lirc0");
    uint32_t mode;
    check(ioctl(fd, LIRC_GET_REC_MODE, &mode), "LIRC_GET_REC_MODE");
    if (mode != LIRC_MODE_MODE2)
        fail("receiver does not report pulses");
    struct pollfd p = {fd, POLLIN, 0};
    if (poll(&p, 1, 220) != 0)
        fail("receiver is busy; no signal sent");
    return fd;
}
static void capture(int fd) {
    uint32_t data[512];
    ssize_t len = read(fd, data, sizeof data);
    if (len < 0 && errno == EAGAIN)
        len = 0;
    if (len < 0) {
        perror("LIRC read");
        close(fd);
        return;
    }
    printf("LIRC samples=%d\n", (int)(len / 4));
    for (int i = 0; i < len / 4; i++)
        printf("%c%u ",
               LIRC_IS_PULSE(data[i])   ? '+'
               : LIRC_IS_SPACE(data[i]) ? '-'
                                        : '!',
               LIRC_VALUE(data[i]));
    puts("");
    close(fd);
}
#else
static int arm_receiver(void) { return STDIN_FILENO; }
static void capture(int fd) {
    (void)fd;
    puts("mock LIRC capture");
}
#endif

static void build_pattern_packet(const uint8_t *uei_buf, size_t uei_len, uint8_t flag,
                                 uint8_t *pkt, size_t *pkt_len) {
    if (uei_len + 4U > 512U)
        fail("pattern too large");
    size_t plen = uei_len + 4U;
    pkt[0] = 'M';
    pkt[1] = 'i';
    pkt[2] = 'n';
    pkt[3] = 'i';
    pkt[4] = (uint8_t)(plen >> 8);
    pkt[5] = (uint8_t)(plen & 0xffU);
    pkt[6] = PATTERN;
    pkt[7] = 0x00;
    pkt[8] = 0x01;
    pkt[9] = flag;
    memcpy(pkt + 10, uei_buf, uei_len);
    *pkt_len = 10U + uei_len;
}

static void send_once(int fan, unsigned code, int key, int watch) {
    uint8_t r[256];
    int fd = watch ? arm_receiver() : -1;
    if (fan) {
        uint8_t pkt[16 + sizeof(ct_ir_ax85_fan_up_uei)];
        size_t pkt_len = 0;
        build_pattern_packet(ct_ir_ax85_fan_up_uei, sizeof(ct_ir_ax85_fan_up_uei),
                             0x90, pkt, &pkt_len);
        write_once(pkt, pkt_len);
    } else {
        request(KEY, code, key);
    }
    size_t n = frame(r, sizeof r, ms() + 1500);
    if (n != 1)
        fail("unexpected ACK size");
    if (fan)
        printf("AX85 fan-up (experimental, appliance unverified) ");
    else
        printf("T%04u key=%d ", code, key);
    printf("UEI ACK status=0 length=%zu\n", n);
    fflush(stdout);
    struct pollfd p = {uart, POLLIN, 0};
    int rc = poll(&p, 1, 1200);
    check(rc, "second response");
    if (rc) {
        n = frame(r, sizeof r, ms() + 300);
        if (n != 1)
            fail("unexpected completion size");
        printf("UEI final status=0 length=%zu\n", n);
    } else {
        fail("missing second response");
    }
    if (watch) {
        sleep_ms(350);
        capture(fd);
    }
}

struct tx_opts {
    unsigned repeats;      // 1..5
    unsigned interval_ms;  // 80..2000 (default 250)
    unsigned hold_ms;      // 0 = macro (0x80/0x90), 80..2000 = continuous + stopIR
    uint32_t carrier_hz;   // 15000..65000 (default 38000)
    bool repeat_bit;       // set 0x80 on com.uei.d.f chunk header
    bool observe;          // arm /dev/lirc0
    bool dry_run;          // encode & verify without transmitting
};

static void init_tx_opts(struct tx_opts *o) {
    o->repeats = 1;
    o->interval_ms = 250;
    o->hold_ms = 0;
    o->carrier_hz = CT_IR_DEFAULT_CARRIER;
    o->repeat_bit = false;
    o->observe = false;
    o->dry_run = false;
}

static size_t parse_tx_opts(int argc, char **argv, size_t start, struct tx_opts *o) {
    size_t i = start;
    while (i < (size_t)argc && strncmp(argv[i], "--", 2) == 0) {
        if (!strcmp(argv[i], "--repeats") && i + 1U < (size_t)argc) {
            unsigned long v = strtoul(argv[++i], NULL, 10);
            if (v < 1UL || v > 5UL)
                fail("--repeats must be 1..5");
            o->repeats = (unsigned)v;
        } else if (!strcmp(argv[i], "--interval-ms") && i + 1U < (size_t)argc) {
            unsigned long v = strtoul(argv[++i], NULL, 10);
            if (v < 50UL || v > 2000UL)
                fail("--interval-ms must be 50..2000");
            o->interval_ms = (unsigned)v;
        } else if (!strcmp(argv[i], "--hold-ms") && i + 1U < (size_t)argc) {
            unsigned long v = strtoul(argv[++i], NULL, 10);
            if (v != 0UL && (v < 80UL || v > 2000UL))
                fail("--hold-ms must be 0 or 80..2000");
            o->hold_ms = (unsigned)v;
        } else if (!strcmp(argv[i], "--carrier") && i + 1U < (size_t)argc) {
            unsigned long v = strtoul(argv[++i], NULL, 10);
            if (v < CT_IR_MIN_CARRIER || v > CT_IR_MAX_CARRIER)
                fail("--carrier must be 15000..65000 Hz");
            o->carrier_hz = (uint32_t)v;
        } else if (!strcmp(argv[i], "--repeat-bit")) {
            o->repeat_bit = true;
        } else if (!strcmp(argv[i], "--observe")) {
            o->observe = true;
        } else if (!strcmp(argv[i], "--dry-run")) {
            o->dry_run = true;
        } else {
            fail("unknown option");
        }
        i++;
    }
    return i;
}

static char *slurp_file(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f)
        fail("cannot open pattern file");
    if (fseek(f, 0, SEEK_END) != 0)
        fail("fseek failed");
    long sz = ftell(f);
    if (sz <= 0 || sz > 262144L || fseek(f, 0, SEEK_SET) != 0)
        fail("invalid pattern file size");
    char *buf = malloc((size_t)sz + 1U);
    if (!buf)
        fail("out of memory");
    if (fread(buf, 1, (size_t)sz, f) != (size_t)sz)
        fail("fread failed");
    buf[sz] = '\0';
    fclose(f);
    return buf;
}

static int parse_hex_bytes(const char *hex, uint8_t *out, size_t expected_len) {
    if (strlen(hex) != expected_len * 2U)
        return -EINVAL;
    for (size_t i = 0; i < expected_len; i++) {
        char pair[3] = {hex[2U * i], hex[2U * i + 1U], '\0'};
        if (!isxdigit((unsigned char)pair[0]) || !isxdigit((unsigned char)pair[1]))
            return -EINVAL;
        out[i] = (uint8_t)strtoul(pair, NULL, 16);
    }
    return 0;
}

static int load_waveform_spec(const char *kind, const char *spec, struct tx_opts *opts,
                              uint8_t *uei_out, size_t uei_cap) {
    uint32_t pulses[CT_IR_MAX_PULSES];
    int npulses = -EINVAL;

    if (!strcmp(kind, "ax85") && !strcmp(spec, "fan-up") &&
        opts->carrier_hz == CT_IR_DEFAULT_CARRIER && !opts->repeat_bit) {
        memcpy(uei_out, ct_ir_ax85_fan_up_uei, sizeof(ct_ir_ax85_fan_up_uei));
        return (int)sizeof(ct_ir_ax85_fan_up_uei);
    }
    if (!strcmp(kind, "ax85") && !strcmp(spec, "fan-up")) {
        uint8_t secs[2][7];
        parse_hex_bytes("027b0f000000f0", secs[0], 7);
        parse_hex_bytes("012b0f00201bf0", secs[1], 7);
        npulses = ct_ir_build_samsung_sections(secs, 2, pulses, CT_IR_MAX_PULSES);
    } else if (!strcmp(kind, "samsung-ac")) {
        uint8_t secs[3][7];
        size_t nsec = 0;
        const char *p = spec;
        while (*p && nsec < 3U) {
            const char *comma = strchr(p, ',');
            size_t slen = comma ? (size_t)(comma - p) : strlen(p);
            if (slen != 14U)
                fail("samsung-ac requires 14-hex-char (7-byte) section(s)");
            char tmp[15];
            memcpy(tmp, p, 14);
            tmp[14] = '\0';
            if (parse_hex_bytes(tmp, secs[nsec], 7) != 0)
                fail("invalid hex in samsung-ac section");
            nsec++;
            if (!comma)
                break;
            p = comma + 1;
        }
        npulses = ct_ir_build_samsung_sections(secs, nsec, pulses, CT_IR_MAX_PULSES);
    } else if (!strcmp(kind, "nec")) {
        unsigned a = 0, c = 0;
        uint32_t raw32 = 0;
        if (sscanf(spec, "%x:%x", &a, &c) == 2 && a <= 0xffffU && c <= 0xffU) {
            uint8_t a_lo = (uint8_t)(a & 0xffU);
            uint8_t a_hi = (a > 0xffU) ? (uint8_t)(a >> 8) : (uint8_t)(~a_lo & 0xffU);
            npulses = ct_ir_build_nec32(a_lo, a_hi, (uint8_t)c, (uint8_t)(~c & 0xffU),
                                        pulses, CT_IR_MAX_PULSES);
        } else if (strlen(spec) == 8U && sscanf(spec, "%x", &raw32) == 1) {
            npulses = ct_ir_build_nec32((uint8_t)(raw32 >> 24), (uint8_t)(raw32 >> 16),
                                        (uint8_t)(raw32 >> 8), (uint8_t)raw32,
                                        pulses, CT_IR_MAX_PULSES);
        } else {
            fail("nec expects ADDR:CMD (hex) or 8-digit hex");
        }
    } else if (!strcmp(kind, "samsung32")) {
        unsigned a = 0, c = 0;
        if (sscanf(spec, "%x:%x", &a, &c) != 2 || a > 0xffU || c > 0xffU)
            fail("samsung32 expects ADDR:CMD (2-digit hex each)");
        npulses = ct_ir_build_samsung32((uint8_t)a, (uint8_t)a, (uint8_t)c,
                                        pulses, CT_IR_MAX_PULSES);
    } else if (!strcmp(kind, "lg28")) {
        if (strlen(spec) != 7U || strspn(spec, "0123456789abcdefABCDEF") != 7U)
            fail("lg28 expects 7 hex digits");
        uint32_t code28 = (uint32_t)strtoul(spec, NULL, 16);
        npulses = ct_ir_build_lg28(code28, pulses, CT_IR_MAX_PULSES);
    } else if (!strcmp(kind, "pronto")) {
        npulses = ct_ir_parse_pronto(spec, &opts->carrier_hz, pulses, CT_IR_MAX_PULSES);
    } else if (!strcmp(kind, "file")) {
        char *txt = slurp_file(spec);
        npulses = ct_ir_parse_pattern_text(txt, &opts->carrier_hz, pulses, CT_IR_MAX_PULSES);
        free(txt);
    } else if (!strcmp(kind, "raw")) {
        npulses = ct_ir_parse_pattern_text(spec, &opts->carrier_hz, pulses, CT_IR_MAX_PULSES);
    } else {
        fail("unknown waveform kind");
    }

    if (npulses < 2)
        fail("failed to parse or build IR waveform");
    int uei_len = ct_ir_encode_uei_df(pulses, (size_t)npulses, opts->carrier_hz,
                                      CT_IR_DEFAULT_GAP_US, opts->repeat_bit,
                                      uei_out, uei_cap);
    if (uei_len < 0)
        fail("failed to compress IR waveform into UEI format");
    return uei_len;
}

static void blast_key_cmd(int argc, char **argv) {
    struct tx_opts opts;
    init_tx_opts(&opts);
    size_t idx = parse_tx_opts(argc, argv, 2, &opts);
    if (idx + 2U != (size_t)argc)
        fail("usage: blast-key [--repeats 1..5] [--interval-ms N] [--hold-ms N] [--observe] CODE KEY");
    uint32_t code = 0;
    if (ct_ir_parse_codeset_any(argv[idx], &code) != 0)
        fail("invalid codeset (expected T/H/C/N/S/V/Y/R/A/D/E + 4 digits or 0xHHHHHH)");
    int key = key_id_ext(argv[idx + 1U], true);
    char cname[12];
    ct_ir_format_codeset(code, cname);
    if (opts.dry_run) {
        printf("%s key=%d repeats=%u hold_ms=%u dry-run ok\n",
               cname, key, opts.repeats, opts.hold_ms);
        return;
    }
    open_ir();
    version(0);
    list_check(0, code, true);
    keymap_ext(code, key, 0, true);
    int fd = opts.observe ? arm_receiver() : -1;
    for (unsigned r_i = 0; r_i < opts.repeats; r_i++) {
        if (r_i > 0)
            sleep_ms(opts.interval_ms);
        char label[64];
        snprintf(label, sizeof label, "%s key=%d [%u/%u] ", cname, key, r_i + 1U, opts.repeats);
        if (opts.hold_ms > 0) {
            uint8_t ack[16];
            request_ex(KEY, code, key, 0x00);
            if (frame(ack, sizeof ack, ms() + 1500) != 1)
                fail("unexpected continuous ACK");
            sleep_ms(opts.hold_ms);
            send_stop_ir();
            printf("%shold=%ums stopIR status=0\n", label, opts.hold_ms);
        } else {
            request_ex(KEY, code, key, 0x80);
            expect_two_stage_ok(label);
        }
    }
    if (opts.observe) {
        sleep_ms(350);
        capture(fd);
    }
}

static void blast_pattern_cmd(int argc, char **argv, bool encode_only) {
    struct tx_opts opts;
    init_tx_opts(&opts);
    size_t idx = parse_tx_opts(argc, argv, 2, &opts);
    if (idx + 2U != (size_t)argc)
        fail("usage: blast-pattern [options] <ax85|samsung-ac|nec|samsung32|lg28|pronto|file|raw> <SPEC>");
    uint8_t uei_buf[CT_IR_MAX_UEI_BUF];
    int uei_len = load_waveform_spec(argv[idx], argv[idx + 1U], &opts, uei_buf, sizeof uei_buf);

    uint32_t dec_carrier = 0;
    bool dec_rep = false;
    int dec_pulses = ct_ir_decode_uei_df(uei_buf, (size_t)uei_len, &dec_carrier, &dec_rep, NULL, 0);
    if (dec_pulses < 2)
        fail("internal encoder verification failed");

    if (encode_only || opts.dry_run) {
        printf("UEI com.uei.d.f bytes=%d carrier=%uHz pairs=%d repeat=%d hex=",
               uei_len, dec_carrier, dec_pulses / 2, dec_rep ? 1 : 0);
        for (int i = 0; i < uei_len; i++)
            printf("%02x", uei_buf[i]);
        puts("");
        return;
    }

    open_ir();
    version(0);
    int fd = opts.observe ? arm_receiver() : -1;
    uint8_t pkt[16 + CT_IR_MAX_UEI_BUF];
    size_t pkt_len = 0;
    uint8_t flag = (opts.hold_ms > 0) ? 0x10 : 0x90;
    build_pattern_packet(uei_buf, (size_t)uei_len, flag, pkt, &pkt_len);

    for (unsigned r_i = 0; r_i < opts.repeats; r_i++) {
        if (r_i > 0)
            sleep_ms(opts.interval_ms);
        char label[96];
        snprintf(label, sizeof label, "pattern(%s,%uHz,%dB) [%u/%u] ",
                 argv[idx], dec_carrier, uei_len, r_i + 1U, opts.repeats);
        write_once(pkt, pkt_len);
        if (opts.hold_ms > 0) {
            uint8_t ack[16];
            if (frame(ack, sizeof ack, ms() + 1500) != 1)
                fail("unexpected continuous pattern ACK");
            sleep_ms(opts.hold_ms);
            send_stop_ir();
            printf("%shold=%ums stopIR status=0\n", label, opts.hold_ms);
        } else {
            expect_two_stage_ok(label);
        }
    }
    if (opts.observe) {
        sleep_ms(350);
        capture(fd);
    }
}

static void install_codeset_cmd(const char *name) {
    (void)name;
    fail("proprietary FDRA codeset blobs are not bundled in open-source builds; use blast-pattern or preinstalled NVRAM codesets");
}

static void remove_codeset_cmd(const char *name) {
    uint32_t code = 0;
    if (ct_ir_parse_codeset_any(name, &code) != 0)
        fail("invalid codeset");
    open_ir();
    version(0);
    if (!list_check(0, code, false)) {
        printf("%s not present\n", name);
        return;
    }
    request_ex(DELETE_CODE, code, 0, 0);
    char label[48];
    snprintf(label, sizeof label, "remove %s ", name);
    expect_two_stage_ok(label);
}

int main(int argc, char **argv) {
    const char *cmd = argc > 1 ? argv[1] : "";
    if (argc == 2 && !strcmp(cmd, "rx-check")) {
        close(arm_receiver());
        puts("LIRC MODE2 ready");
        return 0;
    }
    if (argc == 2 && !strcmp(cmd, "version")) {
        open_ir();
        version(1);
        return 0;
    }
    if (argc == 2 && !strcmp(cmd, "list")) {
        open_ir();
        version(0);
        list(1, 0);
        return 0;
    }
    if (argc == 3 && (!strcmp(cmd, "keys") || !strcmp(cmd, "ids"))) {
        uint32_t code = 0;
        bool any = (argv[2][0] != 'T');
        if (any) {
            if (ct_ir_parse_codeset_any(argv[2], &code) != 0)
                fail("invalid codeset");
        } else {
            code = tv_code(argv[2]);
        }
        open_ir();
        version(0);
        list(0, code);
        keymap_ext(code, 0, !strcmp(cmd, "ids"), any);
        return 0;
    }
    if (argc == 4 && (!strcmp(cmd, "check") || !strcmp(cmd, "send") || !strcmp(cmd, "observe"))) {
        int fan = !strcmp(argv[2], "AX85");
        if (fan && strcmp(argv[3], "fan-up"))
            fail("only fan-up was captured for AX85");
        unsigned code = fan ? 0 : tv_code(argv[2]);
        int key = fan ? 0 : key_id(argv[3]);
        open_ir();
        version(0);
        if (!fan) {
            list(0, code);
            keymap(code, key, 0);
        }
        if (!strcmp(cmd, "check")) {
            if (fan)
                puts("AX85 fan-up experimental (no IR sent, appliance unverified)");
            else
                printf("T%04u key=%d supported (no IR sent)\n", code, key);
            return 0;
        }
        send_once(fan, code, key, !strcmp(cmd, "observe"));
        return 0;
    }
    if (!strcmp(cmd, "blast-key")) {
        blast_key_cmd(argc, argv);
        return 0;
    }
    if (!strcmp(cmd, "blast-pattern")) {
        blast_pattern_cmd(argc, argv, false);
        return 0;
    }
    if (!strcmp(cmd, "encode")) {
        blast_pattern_cmd(argc, argv, true);
        return 0;
    }
    if (argc == 3 && !strcmp(cmd, "install-codeset")) {
        install_codeset_cmd(argv[2]);
        return 0;
    }
    if (argc == 3 && !strcmp(cmd, "remove-codeset")) {
        remove_codeset_cmd(argv[2]);
        return 0;
    }
    fail("usage: version | list | keys Tnnnn | ids Tnnnn | check|send|observe <Tnnnn KEY | AX85 fan-up> | "
         "blast-key [opts] CODE KEY | blast-pattern [opts] KIND SPEC | encode [opts] KIND SPEC | "
         "install-codeset <T2051|T1860> | remove-codeset CODE");
}
