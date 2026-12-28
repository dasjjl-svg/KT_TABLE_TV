// SPDX-License-Identifier: GPL-2.0-only
// Private HomePanelTV QBS Multiband Audio DSP control socket.
// Accepts fixed 5-byte binary commands from HomePanelTV UID only; no shell or paths.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>
#include "ct1105_qbs.h"

#ifndef CT_QBS_TEST
#include <android/log.h>
#define LOG(...) __android_log_print(ANDROID_LOG_WARN, "CtQbs", __VA_ARGS__)
#else
#define LOG(...) ((void)0)
#endif

/*
 * Packed 29-bit payload for atomic 'A' command:
 *   bits [3:0]   : mode (0..6)
 *   bits [8:4]   : bass_db_x2 + 12 (0..24)
 *   bits [13:9]  : treble_db_x2 + 12 (0..24)
 *   bits [18:14] : vocal_db_x2 + 12 (0..24)
 *   bits [25:19] : drc_strength (0..100)
 *   bits [28:26] : user flags (CT_QBS_FLAG_USER_MASK, 0..7)
 *   bits [31:29] : reserved (must be 0)
 */
#define CT_QBS_PACK_RESERVED_MASK	0xe0000000U

static inline __attribute__((unused)) uint32_t
ct_qbs_pack_atomic(uint32_t mode, int32_t bass, int32_t treble,
                   int32_t vocal, uint32_t drc, uint32_t flags) {
    return (mode & 0xfU) |
           ((uint32_t)(bass - CT_QBS_TRIM_MIN) & 0x1fU) << 4 |
           ((uint32_t)(treble - CT_QBS_TRIM_MIN) & 0x1fU) << 9 |
           ((uint32_t)(vocal - CT_QBS_TRIM_MIN) & 0x1fU) << 14 |
           ((drc & 0x7fU) << 19) |
           (((flags & CT_QBS_FLAG_USER_MASK) & 0x7U) << 26);
}

struct qbs_control {
    int fd;
    struct ct_qbs_state state;
};

static int qbs_ioctl(int fd, unsigned long req, struct ct_qbs_state *state);

static int qbs_refresh(struct qbs_control *ctrl) {
    if (qbs_ioctl(ctrl->fd, CT_QBS_GET, &ctrl->state) < 0)
        return -errno;
    return 0;
}

static int qbs_command(struct qbs_control *ctrl, unsigned cmd, uint32_t value) {
    struct ct_qbs_state req = ctrl->state;
    int32_t sval = (int32_t)value;

    req.flags &= CT_QBS_FLAG_USER_MASK;

    switch (cmd) {
    case '?':
        if (value != 0)
            return -EINVAL;
        return 0;
    case 'M':
        if (value >= CT_QBS_MODE_COUNT)
            return -EINVAL;
        req.mode = value;
        break;
    case 'B':
        if (sval < CT_QBS_TRIM_MIN || sval > CT_QBS_TRIM_MAX)
            return -EINVAL;
        req.bass_db_x2 = sval;
        req.mode = CT_QBS_MODE_CUSTOM;
        break;
    case 'T':
        if (sval < CT_QBS_TRIM_MIN || sval > CT_QBS_TRIM_MAX)
            return -EINVAL;
        req.treble_db_x2 = sval;
        req.mode = CT_QBS_MODE_CUSTOM;
        break;
    case 'V':
        if (sval < CT_QBS_TRIM_MIN || sval > CT_QBS_TRIM_MAX)
            return -EINVAL;
        req.vocal_db_x2 = sval;
        req.mode = CT_QBS_MODE_CUSTOM;
        break;
    case 'D':
        if (value > CT_QBS_DRC_MAX)
            return -EINVAL;
        req.drc_strength = value;
        req.mode = CT_QBS_MODE_CUSTOM;
        break;
    case 'L':
        if (value > CT_QBS_VOL_MAX)
            return -EINVAL;
        req.qbs_volume = value;
        break;
    case 'F':
        if (value & ~CT_QBS_FLAG_USER_MASK)
            return -EINVAL;
        req.flags = value;
        break;
    case 'A': {
        if (value & CT_QBS_PACK_RESERVED_MASK)
            return -EINVAL;
        uint32_t mode = value & 0xfU;
        uint32_t b_enc = (value >> 4) & 0x1fU;
        uint32_t t_enc = (value >> 9) & 0x1fU;
        uint32_t v_enc = (value >> 14) & 0x1fU;
        uint32_t drc = (value >> 19) & 0x7fU;
        uint32_t flags = (value >> 26) & 0x7U;
        uint32_t span = (uint32_t)(CT_QBS_TRIM_MAX - CT_QBS_TRIM_MIN);

        if (mode >= CT_QBS_MODE_COUNT || b_enc > span || t_enc > span ||
            v_enc > span || drc > CT_QBS_DRC_MAX || (flags & ~CT_QBS_FLAG_USER_MASK))
            return -EINVAL;
        req.mode = mode;
        req.bass_db_x2 = (int32_t)b_enc + CT_QBS_TRIM_MIN;
        req.treble_db_x2 = (int32_t)t_enc + CT_QBS_TRIM_MIN;
        req.vocal_db_x2 = (int32_t)v_enc + CT_QBS_TRIM_MIN;
        req.drc_strength = drc;
        req.flags = flags;
        break;
    }
    case 'R':
        if (value != 0)
            return -EINVAL;
        memset(&req, 0, sizeof(req));
        req.mode = CT_QBS_MODE_STOCK_TV;
        req.drc_strength = 50;
        req.qbs_volume = 100;
        req.flags = CT_QBS_DEFAULT_FLAGS;
        req.version = CT_QBS_STOCK_VERSION;
        break;
    default:
        return -EINVAL;
    }

    if (qbs_ioctl(ctrl->fd, CT_QBS_SET, &req) < 0)
        return -errno;
    ctrl->state = req;
    return 0;
}

#ifndef CT_QBS_TEST
static int qbs_ioctl(int fd, unsigned long req, struct ct_qbs_state *state) {
    return ioctl(fd, (int)req, state);
}

static volatile sig_atomic_t stopping;
static void stop(int sig) {
    (void)sig;
    stopping = 1;
}

static void serve(struct qbs_control *ctrl, int client, uid_t uid) {
    struct ucred peer;
    socklen_t len = sizeof(peer);
    struct timeval limit = {.tv_usec = 350000};
    uint8_t request[5];

    if (getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &len) || peer.uid != uid ||
        setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit)) ||
        setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof(limit)) ||
        recv(client, request, sizeof(request), MSG_WAITALL) != sizeof(request))
        return;

    uint32_t arg;
    memcpy(&arg, request + 1, sizeof(arg));
    int status = qbs_refresh(ctrl);
    if (!status)
        status = qbs_command(ctrl, request[0], ntohl(arg));
    if (status && qbs_refresh(ctrl)) {
        stopping = 1;
        return;
    }
    if (status)
        LOG("command %c failed (%d)", request[0], status);

    const struct ct_qbs_state *s = &ctrl->state;
    uint32_t response[9] = {
        (uint32_t)status,
        s->mode,
        (uint32_t)s->bass_db_x2,
        (uint32_t)s->treble_db_x2,
        (uint32_t)s->vocal_db_x2,
        s->drc_strength,
        s->qbs_volume,
        s->flags,
        s->version,
    };
    for (size_t i = 0; i < sizeof(response) / sizeof(response[0]); i++)
        response[i] = htonl(response[i]);
    send(client, response, sizeof(response), MSG_NOSIGNAL);
}

int main(int argc, char **argv) {
    if (argc != 2 || getuid() || strlen(argv[1]) != 5 || argv[1][0] != '1' ||
        strspn(argv[1], "0123456789") != 5)
        return 2;
    uid_t home = (uid_t)atoi(argv[1]);
    struct qbs_control ctrl = {
        .fd = open("/dev/ct1105-qbs", O_RDWR | O_CLOEXEC | O_NOFOLLOW),
    };
    if (ctrl.fd < 0)
        return 1;

    const char name[] = "\0ct1105.qbs.v1";
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    memcpy(addr.sun_path, name, sizeof(name) - 1);
    int server = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (server < 0 ||
        bind(server, (struct sockaddr *)&addr,
             offsetof(struct sockaddr_un, sun_path) + sizeof(name) - 1) ||
        listen(server, 4)) {
        close(ctrl.fd);
        return 1;
    }

    struct sigaction sa = {.sa_handler = stop};
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGHUP, SIG_IGN);

    struct pollfd pfd = {.fd = server, .events = POLLIN};
    while (!stopping && !qbs_refresh(&ctrl)) {
        int n = poll(&pfd, 1, -1);
        if (n < 0 && errno != EINTR)
            break;
        if (n <= 0)
            continue;
        int client = accept4(server, NULL, NULL, SOCK_CLOEXEC);
        if (client < 0)
            break;
        serve(&ctrl, client, home);
        close(client);
    }
    close(server);
    close(ctrl.fd);
    return 0;
}
#endif
