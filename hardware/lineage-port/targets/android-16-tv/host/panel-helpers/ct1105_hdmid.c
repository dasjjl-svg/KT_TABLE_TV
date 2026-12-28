// SPDX-License-Identifier: GPL-2.0-only
// Private HomePanelTV control socket. No shell, paths or raw CEC messages from clients.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <signal.h>
#include <stddef.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <time.h>
#include "ct1105_hdmi.h"
#include "ct1105_hdmi_cec.h"

#ifndef CT_HDMI_TEST
#include <android/log.h>
#define LOG(...) __android_log_print(ANDROID_LOG_WARN, "CtHdmi", __VA_ARGS__)
#endif

struct control {
    int fd;
    struct ct_hdmi_state display;
    struct ct_hdmi_cec cec;
    bool sync, sleeping;
    int event;
    time_t event_expiry;
};

static time_t elapsed(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec;
}

static void unsync(struct control *ctrl) {
    ct_cec_close(&ctrl->cec);
    ctrl->sync = false;
    ctrl->event = 0;
}

static int refresh(struct control *ctrl) {
    struct ct_hdmi_state *s = &ctrl->display;
    if (ioctl(ctrl->fd, CT_HDMI_STATUS, s) < 0) return -errno;
    if (!s->vic || s->trial || (ctrl->cec.opened && s->physical != ctrl->cec.physical))
        unsync(ctrl);
    return 0;
}

static int start_cec(struct control *ctrl) {
    if (!ctrl->display.vic || ctrl->display.trial ||
        !ct_cec_valid_pa(ctrl->display.physical)) return -ENOLINK;
    return ctrl->cec.opened ? 0 : ct_cec_open(&ctrl->cec, ctrl->display.physical);
}

static int command(struct control *ctrl, unsigned cmd, uint32_t value, int *event) {
    int ret;
    struct ct_hdmi_state *s = &ctrl->display;
    switch (cmd) {
    case '?': return 0;
    case 'L':
        unsync(ctrl);
        return ioctl(ctrl->fd, CT_HDMI_LCD) < 0 ? -errno : 0;
    case 'T': {
        if (s->trial) return -EBUSY;
        if (value && (value >= 32 || !s->vic || !(s->supported & (1U << value))))
            return -EINVAL;
        // A new EDID may describe a different TV. Require fresh opt-in after the trial.
        unsync(ctrl);
        if (ioctl(ctrl->fd, CT_HDMI_TRY, &value) < 0) return -errno;
        return 0;
    }
    case 'K':
        if (!value || value != s->trial) return -ESTALE;
        return ioctl(ctrl->fd, CT_HDMI_KEEP, &value) < 0 ? -errno : 0;
    case 'S':
        if (value > 1) return -EINVAL;
        if (!value) {
            unsync(ctrl);
            return 0;
        }
        ret = start_cec(ctrl);
        if (!ret) ctrl->sync = true;
        return ret;
    case 'E': // Only the foreground launcher consumes TV power requests.
        if (ctrl->sync && elapsed() <= ctrl->event_expiry) *event = ctrl->event;
        ctrl->event = 0;
        return 0;
    case 'P': // Local standby clock, independent of transient window focus.
    case 'R': // Launcher accepted a power request from the TV. Don't echo it.
        if (value > 1) return -EINVAL;
        if (ctrl->sleeping == !!value) return 0;
        ctrl->sleeping = !!value;
        ctrl->event = 0;
        if (!ctrl->sync) return 0;
        if (cmd == 'R') return value ? 0 : ct_cec_active(&ctrl->cec);
        return value ? ct_cec_standby(&ctrl->cec) : ct_cec_wake(&ctrl->cec);
    case 'W':
    case 'B':
    case 'A':
        ret = start_cec(ctrl);
        if (ret) return ret;
        if (cmd == 'W') ret = ct_cec_wake(&ctrl->cec);
        else if (cmd == 'B') ret = ct_cec_standby(&ctrl->cec);
        else ret = ct_cec_active(&ctrl->cec);
        if (!ctrl->sync) ct_cec_close(&ctrl->cec);
        return ret;
    default: return -EINVAL;
    }
}

static void poll_tv(struct control *ctrl) {
    if (!ctrl->sync) return;
    int ret = ct_cec_poll(&ctrl->cec, !ctrl->sleeping);
    if (ret == CT_CEC_WAKE_REQUEST || ret == CT_CEC_STANDBY_REQUEST) {
        ctrl->event = ret;
        ctrl->event_expiry = elapsed() + 2;
    } else if (ret == -ENOLINK || ret == -ENODEV) {
        unsync(ctrl);
    }
}

#ifndef CT_HDMI_TEST
static volatile sig_atomic_t stopping;
static void stop(int sig) {
    (void)sig;
    stopping = 1;
}

static void serve(struct control *ctrl, int client, uid_t uid) {
    struct ucred peer;
    socklen_t len = sizeof peer;
    struct timeval limit = {.tv_usec = 350000};
    uint8_t request[5];
    if (getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &len) || peer.uid != uid ||
        setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit) ||
        setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof limit) ||
        recv(client, request, sizeof request, MSG_WAITALL) != sizeof request) return;

    uint32_t arg;
    memcpy(&arg, request + 1, sizeof arg);
    int event = 0;
    int status = refresh(ctrl);
    if (!status) status = command(ctrl, request[0], ntohl(arg), &event);
    if (refresh(ctrl)) {
        stopping = 1;
        return;
    }
    struct ct_hdmi_state *s = &ctrl->display;
    if (status) LOG("command %c failed (%d)", request[0], status);
    uint32_t response[] = {status, s->vic, s->supported, s->automatic, s->trial, s->seconds,
                           ct_cec_valid_pa(s->physical), ctrl->sync, event, s->error};
    for (size_t i = 0; i < sizeof response / sizeof response[0]; i++)
        response[i] = htonl(response[i]);
    send(client, response, sizeof response, MSG_NOSIGNAL);
}

int main(int argc, char **argv) {
    if (argc != 2 || getuid() || strlen(argv[1]) != 5 || argv[1][0] != '1' ||
        strspn(argv[1], "0123456789") != 5) return 2;
    uid_t home = (uid_t)atoi(argv[1]);
    struct control ctrl = {.fd = open("/dev/ct1105-hdmi", O_RDWR | O_CLOEXEC | O_NOFOLLOW)};
    if (ctrl.fd < 0) return 1;
    const char name[] = "\0ct1105.hdmi.v1";
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    memcpy(addr.sun_path, name, sizeof name - 1);
    int server = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (server < 0 || bind(server, (struct sockaddr *)&addr,
            offsetof(struct sockaddr_un, sun_path) + sizeof name - 1) || listen(server, 4)) return 1;
    struct sigaction sa = {.sa_handler = stop};
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGHUP, SIG_IGN);
    struct pollfd pfd = {.fd = server, .events = POLLIN};
    while (!stopping && !refresh(&ctrl)) {
        poll_tv(&ctrl);
        int n = poll(&pfd, 1, ctrl.sync ? 150 : ctrl.display.vic ? 750 : -1);
        if (n < 0 && errno != EINTR) break;
        if (n <= 0) continue;
        int client = accept4(server, NULL, NULL, SOCK_CLOEXEC);
        if (client < 0) break;
        serve(&ctrl, client, home);
        close(client);
    }
    unsync(&ctrl);
    close(ctrl.fd); // The kernel restores panel timing and route.
    return 0;
}
#endif
