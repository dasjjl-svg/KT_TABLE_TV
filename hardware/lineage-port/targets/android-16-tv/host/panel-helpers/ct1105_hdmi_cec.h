// SPDX-License-Identifier: GPL-2.0-only
/* Single-owner playback client for /dev/cec0 on CT1105-SB.
 * Zero-initialize before first use, open only after switching to the rear
 * port and reading its HDMI VSDB. Close before changing the display route.
 */
#ifndef CT1105_HDMI_CEC_H
#define CT1105_HDMI_CEC_H

#include <errno.h>
#include <fcntl.h>
#include <linux/cec.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

struct ct_hdmi_cec {
    int fd;
    uint16_t physical;
    uint8_t logical;
    bool opened, active;
};

enum {
    CT_CEC_STANDBY_REQUEST = 1,
    CT_CEC_WAKE_REQUEST = 2,
};

static inline void ct_cec_close(struct ct_hdmi_cec *c)
{
    struct cec_log_addrs none = {0};
    uint16_t invalid = CEC_PHYS_ADDR_INVALID;

    if (!c->opened)
        return;
    /* Kernel CEC addresses persist after closing the last file handle. */
    ioctl(c->fd, CEC_ADAP_S_PHYS_ADDR, &invalid);
    ioctl(c->fd, CEC_ADAP_S_LOG_ADDRS, &none);
    close(c->fd);
    memset(c, 0, sizeof(*c));
}

static inline bool ct_cec_valid_pa(uint16_t pa)
{
    if (pa < 0x1000 || pa == CEC_PHYS_ADDR_INVALID)
        return false;
    /* The nonzero nibbles must form a prefix, e.g. 2.1.0.0. */
    while (pa) {
        if (!(pa & 0xf000))
            return false;
        pa <<= 4;
    }
    return true;
}

static inline int ct_cec_open(struct ct_hdmi_cec *c, uint16_t physical)
{
    struct cec_caps caps = {0};
    struct cec_log_addrs none = {0};
    struct cec_log_addrs la = {
        .num_log_addrs = 1,
        .cec_version = CEC_OP_CEC_VERSION_1_4,
        .vendor_id = CEC_VENDOR_ID_NONE,
        .osd_name = "CT1105-SB",
        .primary_device_type = { CEC_OP_PRIM_DEVTYPE_PLAYBACK },
        .log_addr_type = { CEC_LOG_ADDR_TYPE_PLAYBACK },
        .all_device_types = { CEC_OP_ALL_DEVTYPE_PLAYBACK },
    };
    uint32_t mode = CEC_MODE_EXCL_INITIATOR | CEC_MODE_EXCL_FOLLOWER;
    int fd, err;

    if (c->opened)
        return -EBUSY;
    if (!ct_cec_valid_pa(physical))
        return -EINVAL;

    fd = open("/dev/cec0", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -errno;
    if (ioctl(fd, CEC_ADAP_G_CAPS, &caps) < 0) {
        err = -errno;
        goto fail;
    }
    if (strncmp(caps.driver, "ct1105-cec", sizeof(caps.driver)) ||
        strncmp(caps.name, "ct1105-hdmi", sizeof(caps.name))) {
        err = -ENODEV;
        goto fail;
    }
    if (ioctl(fd, CEC_S_MODE, &mode) < 0) {
        err = -errno;
        goto fail;
    }
    c->fd = fd;
    c->opened = true;
    /* Clear stale settings after a service restart. Blocking address
     * allocation lets the core poll playback slots 4, 8, 11 in order. */
    if (ioctl(fd, CEC_ADAP_S_LOG_ADDRS, &none) < 0 ||
        ioctl(fd, CEC_ADAP_S_PHYS_ADDR, &physical) < 0 ||
        ioctl(fd, CEC_ADAP_S_LOG_ADDRS, &la) < 0) {
        err = -errno;
        ct_cec_close(c);
        return err;
    }
    if (la.log_addr[0] >= 15 ||
        la.log_addr_mask != (1u << la.log_addr[0]) ||
        !(la.log_addr_mask & CEC_LOG_ADDR_MASK_PLAYBACK)) {
        ct_cec_close(c);
        return -EADDRNOTAVAIL;
    }
    c->physical = physical;
    c->logical = la.log_addr[0];
    c->active = false;
    return 0;

fail:
    close(fd);
    return err;
}

static inline int ct_cec_tx(struct ct_hdmi_cec *c, uint8_t dest, uint8_t opcode,
                            uint8_t count, uint8_t first, uint8_t second)
{
    struct cec_msg msg = {0};

    if (!c->opened)
        return -ENOLINK;
    if (dest > 15 || count > 2)
        return -EINVAL;
    msg.len = 2 + count;
    msg.msg[0] = (c->logical << 4) | dest;
    msg.msg[1] = opcode;
    msg.msg[2] = first;
    msg.msg[3] = second;
    if (ioctl(c->fd, CEC_TRANSMIT, &msg) < 0)
        return -errno;
    /* A successful retry can leave the NACK bit set. */
    if (msg.tx_status & CEC_TX_STATUS_OK)
        return 0;
    if (msg.tx_status & CEC_TX_STATUS_ABORTED)
        return -ENOLINK;
    if (msg.tx_status & CEC_TX_STATUS_TIMEOUT)
        return -ETIMEDOUT;
    return msg.tx_status & CEC_TX_STATUS_NACK ? -ENXIO : -EIO;
}

static inline int ct_cec_active(struct ct_hdmi_cec *c)
{
    int ret = ct_cec_tx(c, CEC_LOG_ADDR_BROADCAST, CEC_MSG_ACTIVE_SOURCE,
                        2, c->physical >> 8, c->physical & 255);
    if (!ret)
        c->active = true;
    return ret;
}

static inline int ct_cec_wake(struct ct_hdmi_cec *c)
{
    int ret = ct_cec_tx(c, CEC_LOG_ADDR_TV, CEC_MSG_IMAGE_VIEW_ON, 0, 0, 0);
    return ret ? ret : ct_cec_active(c);
}

static inline int ct_cec_standby(struct ct_hdmi_cec *c)
{
    /* Never broadcast standby to other devices attached to the TV. */
    int ret = ct_cec_tx(c, CEC_LOG_ADDR_TV, CEC_MSG_STANDBY, 0, 0, 0);
    if (!ret)
        c->active = false;
    return ret;
}

/* Only the TV may request local power changes. The caller decides whether
 * to honor the request, and must avoid reflecting it back to the TV. */
static inline int ct_cec_handle(struct ct_hdmi_cec *c, const struct cec_msg *msg,
                                bool awake)
{
    uint8_t src = msg->msg[0] >> 4, dest = msg->msg[0] & 15;
    bool broadcast = dest == CEC_LOG_ADDR_BROADCAST;

    if (!(msg->rx_status & CEC_RX_STATUS_OK) ||
        msg->len < 2 || msg->len > CEC_MAX_MSG_SIZE ||
        (!broadcast && dest != c->logical) || src == c->logical)
        return 0;

    switch (msg->msg[1]) {
    case CEC_MSG_ACTIVE_SOURCE:
        if (broadcast && msg->len == 4)
            c->active = false;
        break;
    case CEC_MSG_REQUEST_ACTIVE_SOURCE:
        if (broadcast && msg->len == 2 && awake && c->active)
            return ct_cec_active(c);
        break;
    case CEC_MSG_GIVE_DEVICE_POWER_STATUS:
        if (!broadcast && msg->len == 2 && src != CEC_LOG_ADDR_UNREGISTERED)
            return ct_cec_tx(c, src, CEC_MSG_REPORT_POWER_STATUS, 1,
                             awake ? CEC_OP_POWER_STATUS_ON : CEC_OP_POWER_STATUS_STANDBY, 0);
        break;
    case CEC_MSG_SET_STREAM_PATH:
        if (src == CEC_LOG_ADDR_TV && broadcast && msg->len == 4) {
            if (((msg->msg[2] << 8) | msg->msg[3]) == c->physical)
                return awake ? ct_cec_active(c) : CT_CEC_WAKE_REQUEST;
            c->active = false;
        }
        break;
    case CEC_MSG_STANDBY:
        if (src == CEC_LOG_ADDR_TV && msg->len == 2) {
            c->active = false;
            return awake ? CT_CEC_STANDBY_REQUEST : 0;
        }
        break;
    }
    return 0;
}

static inline int ct_cec_poll(struct ct_hdmi_cec *c, bool awake)
{
    struct pollfd pfd = { .fd = c->fd, .events = POLLIN };
    uint16_t pa;

    if (!c->opened)
        return -ENOLINK;
    if (ioctl(c->fd, CEC_ADAP_G_PHYS_ADDR, &pa) < 0)
        return -errno;
    if (pa != c->physical)
        return -ENOLINK;

    /* Bound work per iteration so a busy bus cannot starve hotplug and
     * display confirmation timeouts. The device remains blocking for TX. */
    for (int i = 0; i < 4; ++i) {
        struct cec_msg msg = { .timeout = 1 };
        int ret = poll(&pfd, 1, 0);
        if (ret < 0)
            return -errno;
        if (pfd.revents & (POLLERR | POLLHUP | POLLNVAL))
            return -ENOLINK;
        if (!ret || !(pfd.revents & POLLIN))
            return 0;
        if (ioctl(c->fd, CEC_RECEIVE, &msg) < 0)
            return (errno == EAGAIN || errno == ETIMEDOUT) ? 0 : -errno;
        ret = ct_cec_handle(c, &msg, awake);
        if (ret)
            return ret;
    }
    return 0;
}

#endif /* CT1105_HDMI_CEC_H */
