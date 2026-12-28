// SPDX-License-Identifier: GPL-2.0-only
// One lease per visible StandbyClockView. Never expose a general I2C interface.
#define _GNU_SOURCE
#include <signal.h>
#include <stdbool.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/time.h>
#include "rtk_scaler.h"

#define LEASE_SECONDS 18
static volatile sig_atomic_t stopping;

static bool has_clock(const uint8_t date[3]) {
    unsigned version = 0;
    for (int i = 0; i < 3; i++) {
        if ((date[i] & 15) > 9 || (date[i] >> 4) > 9) return false;
        version = (version << 8) | date[i];
    }
    return version > 0x190530 && date[1] && date[1] <= 0x12 && date[2] && date[2] <= 0x31;
}

#ifndef CT1105_CLOCK_TEST
#include <android/log.h>
#include <grp.h>
#include <stddef.h>
#include <sys/system_properties.h>
#include <sys/un.h>
#define LOG(...) __android_log_print(ANDROID_LOG_INFO, "CtLcdClock", __VA_ARGS__)
#define SYSTEM_UID 1000
static int bus;

static bool transfer(struct i2c_msg *msg, unsigned count) {
    struct i2c_rdwr_ioctl_data op = {.msgs = msg, .nmsgs = count};
    return ioctl(bus, I2C_RDWR, &op) == (int)count;
}

static bool read_register(uint8_t addr, uint8_t reg, uint8_t *data, uint16_t length) {
    struct i2c_msg msgs[] = {
        {.addr = addr, .len = 1, .buf = &reg},
        {.addr = addr, .flags = I2C_M_RD, .len = length, .buf = data}
    };
    return transfer(msgs, 2);
}

static int query_once(uint8_t op) {
    uint8_t request[5], reply[10];
    rtk_build_get_vcp(op, request);
    struct i2c_msg msg = {.addr = RTK_SLAVE_ADDR7, .len = sizeof request, .buf = request};
    if (!transfer(&msg, 1)) return -EIO;
    usleep(20000);
    if (!read_register(RTK_SLAVE_ADDR7, 0x6e, reply, sizeof reply)) return -EIO;
    return rtk_vcp_reply(reply, op);
}

static int query(uint8_t op) {
    int value = query_once(op);
    if (value >= 0) return value;
    // The scaler can briefly return all zeros during a brightness ramp.
    // Retry the read first, to avoid toggling the OSD a second time.
    usleep(70000);
    return query_once(op);
}

static bool set_checked(uint8_t op, uint16_t value) {
    // Use the same spacing as stock rtk_ctl. The lights HAL still owns backlight PWM.
    for (int retry = 0; retry < 3; retry++) {
        usleep(50000);
        if (rtk_i2c_set_vcp_bus(RTK_DEFAULT_I2C_BUS, op, value, NULL)) continue;
        usleep(100000);
        int readback = query(op);
        if (readback < 0) LOG("VCP %02x readback failed (%d)", op, readback);
        else LOG("VCP %02x set=%04x read=%04x", op, value, readback);
        if (readback == value) return true;
    }
    return false;
}

static bool enabled(void) {
    char value[PROP_VALUE_MAX];
    __system_property_get("persist.ct1105.lcd_clock", value);
    return strcmp(value, "0") != 0;
}
#endif

static bool serve(int client) {
    bool attempted = false;
    int last = -1;
    while (!stopping && enabled()) {
        uint8_t hhmm[2];
        if (recv(client, hhmm, sizeof hhmm, MSG_WAITALL) != sizeof hhmm || stopping) break;
        int current = rtk_clock_time(hhmm[0], hhmm[1]);
        if (current < 0 || !enabled()) break;
        if (current != last) {
            if (!set_checked(RTK_VCP_OSD_TIME, current) || stopping) break;
            if (!attempted) {
                attempted = true;
                if (!set_checked(RTK_VCP_OSD_CLOCK, 1)) break;
            } else if (query(RTK_VCP_OSD_CLOCK) != 1) {
                break;
            }
            last = current;
        }
        if (send(client, "1", 1, 0) != 1) break;
    }
    // Even a failed readback can follow a successful ON write.
    return !attempted || set_checked(RTK_VCP_OSD_CLOCK, 0);
}

#ifndef CT1105_CLOCK_TEST
static void stop(int signal_number) {
    (void)signal_number;
    stopping = 1;
}

int main(int argc, char **argv) {
    if (argc != 2 || strlen(argv[1]) != 5 || argv[1][0] != '1' ||
        strspn(argv[1], "0123456789") != 5) return 2;
    uid_t home = (uid_t)atoi(argv[1]);
    if (getuid() == 0 && (setgroups(0, NULL) || setgid(SYSTEM_UID) || setuid(SYSTEM_UID))) return 1;
    if (getuid() != SYSTEM_UID) return 1;
    int server = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    const char name[] = "\0ct1105.lcd-clock.v1";
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    memcpy(addr.sun_path, name, sizeof name - 1);
    if (server < 0 || bind(server, (struct sockaddr *)&addr,
            offsetof(struct sockaddr_un, sun_path) + sizeof name - 1) || listen(server, 2)) return 1;

    struct sigaction sa = {.sa_handler = stop};
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    signal(SIGHUP, SIG_IGN);
    bus = open("/dev/i2c-3", O_RDWR | O_CLOEXEC);
    uint8_t date[3];
    if (bus < 0 || !read_register(0x50, 0, date, sizeof date) || !has_clock(date)) {
        LOG("Unsupported scaler, keeping Android clock");
        return 1;
    }
    int initial = query(RTK_VCP_OSD_CLOCK);
    LOG("Scaler %02x%02x%02x clock=%d", date[0], date[1], date[2], initial);
    if (initial != 0 && initial != 1) return 1;
    bool clear = initial == 1;
    while (!stopping) {
        if (clear && !set_checked(RTK_VCP_OSD_CLOCK, 0)) {
            sleep(2);
            continue;
        }
        clear = false;
        int client = accept4(server, NULL, NULL, SOCK_CLOEXEC);
        if (client < 0) {
            if (errno == EINTR) continue;
            return 1;
        }
        struct ucred peer;
        socklen_t length = sizeof peer;
        struct timeval timeout = {.tv_sec = LEASE_SECONDS};
        if (!getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &length) && peer.uid == home &&
            !setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout) &&
            !setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout)) {
            clear = !serve(client);
        }
        close(client);
    }
    if (clear) set_checked(RTK_VCP_OSD_CLOCK, 0);
    return 0;
}
#endif
