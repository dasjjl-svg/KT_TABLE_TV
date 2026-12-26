// SPDX-License-Identifier: GPL-2.0
/*
 * CT1105-SB IR Remote Repeat & Responsiveness Tuner (hix5hd2-ir)
 * Configures Linux input EVIOCSREP (delay=260ms, period=65ms) on hix5hd2-ir
 * so directional D-pad hold navigation glides smoothly at ~15.4 steps/sec
 * without accidental double-taps on single presses.
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/input.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

int main(int argc, char **argv) {
    int delay_ms = (argc >= 2) ? atoi(argv[1]) : 260;
    int period_ms = (argc >= 3) ? atoi(argv[2]) : 65;
    if (delay_ms < 120 || delay_ms > 1000) delay_ms = 260;
    if (period_ms < 30 || period_ms > 500) period_ms = 65;

    int tuned = 0;
    for (int i = 0; i < 12; i++) {
        char path[64];
        snprintf(path, sizeof(path), "/dev/input/event%d", i);
        int fd = open(path, O_RDWR | O_CLOEXEC);
        if (fd < 0) continue;
        char name[128] = {0};
        if (ioctl(fd, EVIOCGNAME(sizeof(name) - 1), name) >= 0) {
            if (strstr(name, "hix5hd2-ir") || strstr(name, "ir") || strstr(name, "IR")) {
                unsigned int rep[2] = {(unsigned int)delay_ms, (unsigned int)period_ms};
                if (ioctl(fd, EVIOCSREP, rep) == 0) {
                    printf("[ct1105-ir-tune] %s (%s): repeat delay=%dms period=%dms\n",
                           path, name, delay_ms, period_ms);
                    tuned++;
                }
            }
        }
        close(fd);
    }
    return (tuned > 0) ? 0 : 1;
}
