// SPDX-License-Identifier: GPL-2.0-only
// Private HomePanelTV HiPQ & Eye-Care control socket. No shell or file paths from clients.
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
#include "ct1105_pq.h"

#ifndef CT_PQ_TEST
#include <android/log.h>
#define LOG(...) __android_log_print(ANDROID_LOG_WARN, "CtPq", __VA_ARGS__)
#else
#define LOG(...) ((void)0)
#endif

struct pq_control {
    int fd;
    struct ct_pq_state state;
};

static int pq_ioctl(int fd, unsigned long req, struct ct_pq_state *state);

static int pq_refresh(struct pq_control *ctrl) {
    if (pq_ioctl(ctrl->fd, CT_PQ_GET, &ctrl->state) < 0)
        return -errno;
    return 0;
}

static int pq_command(struct pq_control *ctrl, unsigned cmd, uint32_t value) {
    struct ct_pq_state req = ctrl->state;

    switch (cmd) {
    case '?':
        if (value != 0)
            return -EINVAL;
        return 0;
    case 'P':
        if (value > CT_PQ_PRESET_CINEMA)
            return -EINVAL;
        req.preset = value;
        break;
    case 'E':
        if (value >= CT_PQ_EYECARE_COUNT)
            return -EINVAL;
        req.eyecare = value;
        break;
    case 'B': {
        uint32_t preset = value & 0xffU;
        uint32_t eyecare = (value >> 8) & 0xffU;
        if ((value & ~0xffffU) || preset > CT_PQ_PRESET_CINEMA ||
            eyecare >= CT_PQ_EYECARE_COUNT)
            return -EINVAL;
        req.preset = preset;
        req.eyecare = eyecare;
        break;
    }
    case 'R':
        if (value != 0)
            return -EINVAL;
        memset(&req, 0, sizeof(req));
        req.preset = CT_PQ_PRESET_STANDARD;
        req.eyecare = CT_PQ_EYECARE_OFF;
        break;
    default:
        return -EINVAL;
    }

    if (pq_ioctl(ctrl->fd, CT_PQ_SET, &req) < 0)
        return -errno;
    ctrl->state = req;
    return 0;
}

#ifndef CT_PQ_TEST
static int pq_ioctl(int fd, unsigned long req, struct ct_pq_state *state) {
    return ioctl(fd, (int)req, state);
}

static volatile sig_atomic_t stopping;
static void stop(int sig) {
    (void)sig;
    stopping = 1;
}

static void serve(struct pq_control *ctrl, int client, uid_t uid) {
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
    int status = pq_refresh(ctrl);
    if (!status)
        status = pq_command(ctrl, request[0], ntohl(arg));
    if (status && pq_refresh(ctrl)) {
        stopping = 1;
        return;
    }
    if (status)
        LOG("command %c failed (%d)", request[0], status);

    const struct ct_pq_state *s = &ctrl->state;
    uint32_t response[9] = {
        (uint32_t)status,
        s->preset,
        s->eyecare,
        s->brightness,
        s->contrast,
        s->saturation,
        s->hue,
        s->sharpness,
        s->flags,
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
    struct pq_control ctrl = {
        .fd = open("/dev/ct1105-pq", O_RDWR | O_CLOEXEC | O_NOFOLLOW),
    };
    if (ctrl.fd < 0)
        return 1;

    const char name[] = "\0ct1105.pq.v1";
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
    while (!stopping && !pq_refresh(&ctrl)) {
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
