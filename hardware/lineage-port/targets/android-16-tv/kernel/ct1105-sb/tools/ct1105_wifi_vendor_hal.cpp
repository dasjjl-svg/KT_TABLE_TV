// SPDX-License-Identifier: Apache-2.0
/*
 * Kaonmedia CT1105-SB (Hi3798CV200 + QCA6174A ath10k_pci / USB cfg80211)
 * Standard Linux nl80211 + rtnetlink Vendor Wi-Fi Legacy HAL for Android 16 (IWifi V3).
 *
 * Design principles:
 * - Implements ONLY operations backed by real Linux kernel cfg80211/nl80211, rtnetlink,
 *   and ethtool calls (interface discovery, event loop, wiphy channel enumeration,
 *   regulatory country code, link-layer stats with clearable baseline, driver/fw version,
 *   radio combinations).
 * - Leaves all firmware-only offloads unsupported by upstream Linux 6.12 mac80211
 *   (APF bytecode packet filter, periodic keepalive packet offload, ND offload, GSCAN,
 *   RTT, NAN, TWT, firmware ring-buffer logging, packet fate monitoring) at the
 *   WIFI_ERROR_NOT_SUPPORTED stubs populated by initHalFuncTableWithStubs(), so Android
 *   ConnectivityService / IpClient / wpa_supplicant use host-side kernel filtering and
 *   software keepalives instead of silently dropping offloaded work.
 */

#define LOG_TAG "ct1105_wifi_hal"

#include <hardware_legacy/wifi_hal.h>
#include <log/log.h>

#include <algorithm>
#include <atomic>
#include <cctype>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <functional>
#include <linux/ethtool.h>
#include <linux/nl80211.h>
#include <linux/rtnetlink.h>
#include <linux/sockios.h>
#include <memory>
#include <mutex>
#include <net/if.h>
#include <netlink/attr.h>
#include <netlink/genl/ctrl.h>
#include <netlink/genl/genl.h>
#include <netlink/msg.h>
#include <netlink/netlink.h>
#include <poll.h>
#include <string>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#include <unordered_map>
#include <vector>

namespace {

constexpr int kDriverReadyMaxPolls = 100;  // 100 * 100ms = 10.0s max wait for async ath10k fw
constexpr useconds_t kDriverReadyPollUs = 100 * 1000;

struct ChannelInfo {
    wifi_channel freq_mhz;
    bool is_dfs;
};

constexpr wifi_channel kFallback2gChannels[] = {
    2412, 2417, 2422, 2427, 2432, 2437, 2442, 2447, 2452, 2457, 2462, 2467, 2472,
};
constexpr wifi_channel kFallback5gNonDfs[] = {
    5180, 5200, 5220, 5240, 5745, 5765, 5785, 5805, 5825,
};
constexpr wifi_channel kFallback5gDfs[] = {
    5260, 5280, 5300, 5320, 5500, 5520, 5540, 5560, 5580, 5600, 5620, 5640, 5660, 5680, 5700, 5720,
};

bool isWirelessNetdev(const std::string& ifname) {
    if (ifname.empty() || ifname[0] == '.') {
        return false;
    }
    struct stat st {};
    std::string phy_path = "/sys/class/net/" + ifname + "/phy80211";
    if (stat(phy_path.c_str(), &st) == 0) {
        return true;
    }
    std::string wireless_path = "/sys/class/net/" + ifname + "/wireless";
    if (stat(wireless_path.c_str(), &st) == 0) {
        return true;
    }
    return false;
}

std::vector<std::string> discoverWirelessInterfaces() {
    std::vector<std::string> names;
    DIR* dir = opendir("/sys/class/net");
    if (!dir) {
        return names;
    }
    while (struct dirent* ent = readdir(dir)) {
        std::string name(ent->d_name);
        if (isWirelessNetdev(name)) {
            names.push_back(std::move(name));
        }
    }
    closedir(dir);

    std::sort(names.begin(), names.end(), [](const std::string& a, const std::string& b) {
        if (a == "wlan0") return true;
        if (b == "wlan0") return false;
        return a < b;
    });
    return names;
}

void closeIfOpen(int* fd) {
    if (*fd >= 0) {
        ::close(*fd);
        *fd = -1;
    }
}

struct Nl80211Socket {
    struct nl_sock* sock = nullptr;
    int family_id = -1;

    Nl80211Socket() {
        sock = nl_socket_alloc();
        if (!sock) {
            return;
        }
        if (genl_connect(sock) != 0) {
            nl_socket_free(sock);
            sock = nullptr;
            return;
        }
        family_id = genl_ctrl_resolve(sock, "nl80211");
        if (family_id < 0) {
            nl_socket_free(sock);
            sock = nullptr;
        }
    }

    ~Nl80211Socket() {
        if (sock) {
            nl_socket_free(sock);
        }
    }

    bool valid() const { return sock != nullptr && family_id >= 0; }
};

int nlErrorCallback(struct sockaddr_nl* /*nla*/, struct nlmsgerr* err, void* arg) {
    if (arg && err) {
        *static_cast<int*>(arg) = err->error;
    }
    return NL_STOP;
}

int wiphyFreqDumpCallback(struct nl_msg* msg, void* arg) {
    auto* out = static_cast<std::vector<ChannelInfo>*>(arg);
    auto* gnlh = static_cast<struct genlmsghdr*>(nlmsg_data(nlmsg_hdr(msg)));
    struct nlattr* tb_msg[NL80211_ATTR_MAX + 1] = {};
    nla_parse(tb_msg, NL80211_ATTR_MAX, genlmsg_attrdata(gnlh, 0), genlmsg_attrlen(gnlh, 0), nullptr);

    if (!tb_msg[NL80211_ATTR_WIPHY_BANDS]) {
        return NL_SKIP;
    }

    struct nlattr* nl_band = nullptr;
    int rem_band = 0;
    nla_for_each_nested(nl_band, tb_msg[NL80211_ATTR_WIPHY_BANDS], rem_band) {
        struct nlattr* tb_band[NL80211_BAND_ATTR_MAX + 1] = {};
        nla_parse(tb_band, NL80211_BAND_ATTR_MAX, static_cast<struct nlattr*>(nla_data(nl_band)),
                  nla_len(nl_band), nullptr);
        if (!tb_band[NL80211_BAND_ATTR_FREQS]) {
            continue;
        }
        struct nlattr* nl_freq = nullptr;
        int rem_freq = 0;
        nla_for_each_nested(nl_freq, tb_band[NL80211_BAND_ATTR_FREQS], rem_freq) {
            struct nlattr* tb_freq[NL80211_FREQUENCY_ATTR_MAX + 1] = {};
            nla_parse(tb_freq, NL80211_FREQUENCY_ATTR_MAX,
                      static_cast<struct nlattr*>(nla_data(nl_freq)), nla_len(nl_freq), nullptr);
            if (!tb_freq[NL80211_FREQUENCY_ATTR_FREQ] || tb_freq[NL80211_FREQUENCY_ATTR_DISABLED]) {
                continue;
            }
            uint32_t freq = nla_get_u32(tb_freq[NL80211_FREQUENCY_ATTR_FREQ]);
            if (freq < 2412 || freq > 7125) {
                continue;
            }
            bool is_dfs = (tb_freq[NL80211_FREQUENCY_ATTR_RADAR] != nullptr);
            bool exists = false;
            for (const auto& existing : *out) {
                if (static_cast<uint32_t>(existing.freq_mhz) == freq) {
                    exists = true;
                    break;
                }
            }
            if (!exists) {
                out->push_back(ChannelInfo{static_cast<wifi_channel>(freq), is_dfs});
            }
        }
    }
    return NL_SKIP;
}

std::vector<ChannelInfo> queryHardwareChannels(uint32_t ifindex) {
    std::vector<ChannelInfo> channels;
    Nl80211Socket nl;
    if (nl.valid() && ifindex > 0) {
        struct nl_msg* msg = nlmsg_alloc();
        if (msg) {
            if (genlmsg_put(msg, NL_AUTO_PORT, NL_AUTO_SEQ, nl.family_id, 0, NLM_F_DUMP,
                            NL80211_CMD_GET_WIPHY, 0) != nullptr) {
                nla_put_flag(msg, NL80211_ATTR_SPLIT_WIPHY_DUMP);
                nla_put_u32(msg, NL80211_ATTR_IFINDEX, ifindex);
                nl_socket_modify_cb(nl.sock, NL_CB_VALID, NL_CB_CUSTOM, wiphyFreqDumpCallback, &channels);
                if (nl_send_auto(nl.sock, msg) >= 0) {
                    nl_recvmsgs_default(nl.sock);
                }
            }
            nlmsg_free(msg);
        }
    }

    if (channels.empty()) {
        for (auto f : kFallback2gChannels) channels.push_back({f, false});
        for (auto f : kFallback5gNonDfs) channels.push_back({f, false});
        for (auto f : kFallback5gDfs) channels.push_back({f, true});
    } else {
        std::sort(channels.begin(), channels.end(),
                  [](const ChannelInfo& a, const ChannelInfo& b) { return a.freq_mhz < b.freq_mhz; });
    }
    return channels;
}

struct StationStats {
    bool connected = false;
    int8_t rssi_dbm = -127;
    uint32_t tx_pkts = 0;
    uint32_t tx_failed = 0;
    uint32_t rx_pkts = 0;
    uint32_t beacon_rx = 0;
};

int stationDumpCallback(struct nl_msg* msg, void* arg) {
    auto* st = static_cast<StationStats*>(arg);
    auto* gnlh = static_cast<struct genlmsghdr*>(nlmsg_data(nlmsg_hdr(msg)));
    struct nlattr* tb[NL80211_ATTR_MAX + 1] = {};
    nla_parse(tb, NL80211_ATTR_MAX, genlmsg_attrdata(gnlh, 0), genlmsg_attrlen(gnlh, 0), nullptr);
    if (!tb[NL80211_ATTR_STA_INFO]) {
        return NL_SKIP;
    }

    struct nlattr* sinfo[NL80211_STA_INFO_MAX + 1] = {};
    nla_parse_nested(sinfo, NL80211_STA_INFO_MAX, tb[NL80211_ATTR_STA_INFO], nullptr);
    st->connected = true;
    if (sinfo[NL80211_STA_INFO_SIGNAL_AVG]) {
        st->rssi_dbm = static_cast<int8_t>(nla_get_u8(sinfo[NL80211_STA_INFO_SIGNAL_AVG]));
    } else if (sinfo[NL80211_STA_INFO_SIGNAL]) {
        st->rssi_dbm = static_cast<int8_t>(nla_get_u8(sinfo[NL80211_STA_INFO_SIGNAL]));
    }
    if (sinfo[NL80211_STA_INFO_TX_PACKETS]) {
        st->tx_pkts = nla_get_u32(sinfo[NL80211_STA_INFO_TX_PACKETS]);
    }
    if (sinfo[NL80211_STA_INFO_TX_FAILED]) {
        st->tx_failed = nla_get_u32(sinfo[NL80211_STA_INFO_TX_FAILED]);
    }
    if (sinfo[NL80211_STA_INFO_RX_PACKETS]) {
        st->rx_pkts = nla_get_u32(sinfo[NL80211_STA_INFO_RX_PACKETS]);
    }
    if (sinfo[NL80211_STA_INFO_BEACON_RX]) {
        st->beacon_rx = static_cast<uint32_t>(nla_get_u64(sinfo[NL80211_STA_INFO_BEACON_RX]));
    }
    return NL_SKIP;
}

bool queryStationStatsOnSocket(struct nl_sock* sock, int family_id, uint32_t ifindex,
                               StationStats* out) {
    if (!sock || family_id < 0 || ifindex == 0 || !out) {
        return false;
    }
    *out = StationStats{};
    struct nl_msg* msg = nlmsg_alloc();
    if (!msg) {
        return false;
    }
    bool ok = false;
    if (genlmsg_put(msg, NL_AUTO_PORT, NL_AUTO_SEQ, family_id, 0, NLM_F_DUMP,
                    NL80211_CMD_GET_STATION, 0) != nullptr) {
        nla_put_u32(msg, NL80211_ATTR_IFINDEX, ifindex);
        int nl_err = 0;
        nl_socket_modify_cb(sock, NL_CB_VALID, NL_CB_CUSTOM, stationDumpCallback, out);
        nl_socket_modify_err_cb(sock, NL_CB_CUSTOM, nlErrorCallback, &nl_err);
        if (nl_send_auto(sock, msg) >= 0) {
            int rc = nl_recvmsgs_default(sock);
            if (rc >= 0 && nl_err == 0) {
                ok = true;
            }
        }
        nl_socket_modify_cb(sock, NL_CB_VALID, NL_CB_DEFAULT, nullptr, nullptr);
        nl_socket_modify_err_cb(sock, NL_CB_DEFAULT, nullptr, nullptr);
    }
    nlmsg_free(msg);
    return ok;
}

bool queryEthtoolDrvInfo(const std::string& ifname, struct ethtool_drvinfo* drvinfo) {
    int fd = ::socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0) {
        return false;
    }
    memset(drvinfo, 0, sizeof(*drvinfo));
    drvinfo->cmd = ETHTOOL_GDRVINFO;
    struct ifreq ifr {};
    strlcpy(ifr.ifr_name, ifname.c_str(), sizeof(ifr.ifr_name));
    ifr.ifr_data = reinterpret_cast<char*>(drvinfo);
    int rc = ::ioctl(fd, SIOCETHTOOL, &ifr);
    ::close(fd);
    return rc == 0;
}

class RouteNetlink {
public:
    using ReplyHandler = std::function<void(const uint8_t*, size_t)>;
    using StopHandler = std::function<void()>;

    RouteNetlink() : mSeq(1), mSock(-1) {
        mPipe[0] = -1;
        mPipe[1] = -1;
    }

    ~RouteNetlink() {
        closeIfOpen(&mSock);
        closeIfOpen(&mPipe[0]);
        closeIfOpen(&mPipe[1]);
    }

    bool init() {
        if (mSock >= 0) {
            return false;
        }
        if (::pipe2(mPipe, O_CLOEXEC) != 0) {
            ALOGE("pipe2 failed: %s", strerror(errno));
            return false;
        }
        mSock = ::socket(AF_NETLINK, SOCK_DGRAM | SOCK_CLOEXEC, NETLINK_ROUTE);
        if (mSock < 0) {
            ALOGE("NETLINK_ROUTE socket failed: %s", strerror(errno));
            closeIfOpen(&mPipe[0]);
            closeIfOpen(&mPipe[1]);
            return false;
        }
        struct sockaddr_nl addr {};
        addr.nl_family = AF_NETLINK;
        if (::bind(mSock, reinterpret_cast<struct sockaddr*>(&addr), sizeof(addr)) != 0) {
            ALOGE("NETLINK_ROUTE bind failed: %s", strerror(errno));
            closeIfOpen(&mSock);
            closeIfOpen(&mPipe[0]);
            closeIfOpen(&mPipe[1]);
            return false;
        }
        return true;
    }

    void stop(StopHandler handler) {
        {
            std::lock_guard<std::mutex> lk(mStopMutex);
            mStopHandler = std::move(handler);
        }
        char wake = 1;
        (void)::write(mPipe[1], &wake, sizeof(wake));
    }

    void eventLoop() {
        struct pollfd fds[2] = {};
        fds[0].fd = mSock;
        fds[0].events = POLLIN;
        fds[1].fd = mPipe[0];
        fds[1].events = POLLIN;

        for (;;) {
            int rc = ::poll(fds, 2, -1);
            if (rc < 0) {
                if (errno == EINTR) continue;
                ALOGE("eventLoop poll error: %s", strerror(errno));
                break;
            }
            if (fds[0].revents & POLLIN) {
                readNetlink();
            }
            if (fds[1].revents & POLLIN) {
                char buf[16];
                while (::read(mPipe[0], buf, sizeof(buf)) < 0 && errno == EINTR) {
                }
                break;
            }
        }

        StopHandler cb;
        {
            std::lock_guard<std::mutex> lk(mStopMutex);
            cb = std::move(mStopHandler);
        }
        if (cb) {
            cb();
        }
    }

    bool queryLinkStats(uint32_t ifindex, uint64_t* tx_pkts, uint64_t* rx_pkts) {
        struct Req {
            struct nlmsghdr nlh;
            struct ifinfomsg ifi;
        } req {};
        uint32_t seq = mSeq++;
        req.nlh.nlmsg_len = NLMSG_LENGTH(sizeof(struct ifinfomsg));
        req.nlh.nlmsg_type = RTM_GETLINK;
        req.nlh.nlmsg_flags = NLM_F_REQUEST;
        req.nlh.nlmsg_seq = seq;
        req.nlh.nlmsg_pid = static_cast<uint32_t>(getpid());
        req.ifi.ifi_family = AF_UNSPEC;
        req.ifi.ifi_index = static_cast<int>(ifindex);
        req.ifi.ifi_change = 0xFFFFFFFFU;

        struct LinkStatsWaitState {
            std::mutex mutex;
            std::condition_variable cv;
            bool completed = false;
            bool ok = false;
            uint64_t tx_pkts = 0;
            uint64_t rx_pkts = 0;
        };
        auto state = std::make_shared<LinkStatsWaitState>();
        {
            std::lock_guard<std::mutex> lk(mHandlersMutex);
            mHandlers[seq] = [state](const uint8_t* msg, size_t len) {
                bool ok = false;
                uint64_t parsed_tx = 0;
                uint64_t parsed_rx = 0;
                const auto* nlh = reinterpret_cast<const struct nlmsghdr*>(msg);
                if (len >= NLMSG_SPACE(sizeof(struct ifinfomsg)) && nlh->nlmsg_type == RTM_NEWLINK) {
                    auto* attr = nlmsg_find_attr(const_cast<struct nlmsghdr*>(nlh),
                                                 sizeof(struct ifinfomsg), IFLA_STATS64);
                    if (attr && nla_len(attr) >= static_cast<int>(sizeof(struct rtnl_link_stats64))) {
                        struct rtnl_link_stats64 s64 {};
                        memcpy(&s64, nla_data(attr), sizeof(s64));
                        parsed_tx = s64.tx_packets;
                        parsed_rx = s64.rx_packets;
                        ok = true;
                    } else {
                        attr = nlmsg_find_attr(const_cast<struct nlmsghdr*>(nlh),
                                               sizeof(struct ifinfomsg), IFLA_STATS);
                        if (attr && nla_len(attr) >= static_cast<int>(sizeof(struct rtnl_link_stats))) {
                            struct rtnl_link_stats s32 {};
                            memcpy(&s32, nla_data(attr), sizeof(s32));
                            parsed_tx = s32.tx_packets;
                            parsed_rx = s32.rx_packets;
                            ok = true;
                        }
                    }
                }
                {
                    std::lock_guard<std::mutex> slk(state->mutex);
                    state->tx_pkts = parsed_tx;
                    state->rx_pkts = parsed_rx;
                    state->ok = ok;
                    state->completed = true;
                }
                state->cv.notify_all();
            };
        }

        ssize_t sent;
        do {
            sent = ::send(mSock, &req, req.nlh.nlmsg_len, 0);
        } while (sent < 0 && errno == EINTR);

        if (sent != static_cast<ssize_t>(req.nlh.nlmsg_len)) {
            std::lock_guard<std::mutex> lk(mHandlersMutex);
            mHandlers.erase(seq);
            return false;
        }

        std::unique_lock<std::mutex> slk(state->mutex);
        if (!state->cv.wait_for(slk, std::chrono::milliseconds(500),
                                [&state]() { return state->completed; })) {
            slk.unlock();
            std::lock_guard<std::mutex> lk(mHandlersMutex);
            mHandlers.erase(seq);
            return false;
        }
        if (!state->ok) {
            return false;
        }
        if (tx_pkts) {
            *tx_pkts = state->tx_pkts;
        }
        if (rx_pkts) {
            *rx_pkts = state->rx_pkts;
        }
        return true;
    }

private:
    void readNetlink() {
        uint8_t buf[8192];
        ssize_t n;
        do {
            n = ::recv(mSock, buf, sizeof(buf), 0);
        } while (n < 0 && errno == EINTR);
        if (n <= 0) {
            return;
        }
        size_t off = 0;
        size_t total = static_cast<size_t>(n);
        while (off + sizeof(struct nlmsghdr) <= total) {
            const auto* hdr = reinterpret_cast<const struct nlmsghdr*>(buf + off);
            if (hdr->nlmsg_len < sizeof(struct nlmsghdr) || off + hdr->nlmsg_len > total) {
                break;
            }
            ReplyHandler cb;
            {
                std::lock_guard<std::mutex> lk(mHandlersMutex);
                auto it = mHandlers.find(hdr->nlmsg_seq);
                if (it != mHandlers.end()) {
                    cb = std::move(it->second);
                    mHandlers.erase(it);
                }
            }
            if (cb) {
                cb(buf + off, hdr->nlmsg_len);
            }
            off += NLMSG_ALIGN(hdr->nlmsg_len);
        }
    }

    std::atomic<uint32_t> mSeq;
    int mSock;
    int mPipe[2];
    std::mutex mHandlersMutex;
    std::unordered_map<uint32_t, ReplyHandler> mHandlers;
    std::mutex mStopMutex;
    StopHandler mStopHandler;
};

class WifiIface {
public:
    WifiIface(RouteNetlink& rt, std::string name)
        : mRt(rt), mName(std::move(name)), mIfIndex(0) {}

    ~WifiIface() {
        std::lock_guard<std::mutex> lk(nl_mutex_);
        closeNl80211Locked();
    }

    bool init() {
        mIfIndex = if_nametoindex(mName.c_str());
        if (mIfIndex == 0) {
            ALOGE("if_nametoindex(%s) failed", mName.c_str());
            return false;
        }
        return true;
    }

    uint32_t ifIndex() const { return mIfIndex; }

    wifi_error getName(char* name, size_t size) const {
        if (!name || size < mName.size() + 1) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        strlcpy(name, mName.c_str(), size);
        return WIFI_SUCCESS;
    }

    wifi_error getSupportedFeatureSet(feature_set* set) const {
        if (!set) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        // Only advertise capabilities genuinely backed by mac80211/ath10k_pci + wpa_supplicant.
        // APF, MKEEP_ALIVE, NDO, GSCAN, NAN, and RTT remain unset so framework uses host stack.
        *set = WIFI_FEATURE_INFRA | WIFI_FEATURE_INFRA_5G | WIFI_FEATURE_P2P |
               WIFI_FEATURE_SOFT_AP | WIFI_FEATURE_LINK_LAYER_STATS;
        return WIFI_SUCCESS;
    }

    wifi_error getDriverVersion(char* buf, int size) const {
        if (!buf || size <= 0) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        struct ethtool_drvinfo drv {};
        if (!queryEthtoolDrvInfo(mName, &drv) || drv.driver[0] == '\0') {
            return WIFI_ERROR_NOT_SUPPORTED;
        }
        snprintf(buf, static_cast<size_t>(size), "%s %s", drv.driver,
                 drv.version[0] ? drv.version : "");
        return WIFI_SUCCESS;
    }

    wifi_error getFirmwareVersion(char* buf, int size) const {
        if (!buf || size <= 0) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        struct ethtool_drvinfo drv {};
        if (!queryEthtoolDrvInfo(mName, &drv) || drv.fw_version[0] == '\0') {
            return WIFI_ERROR_NOT_SUPPORTED;
        }
        strlcpy(buf, drv.fw_version, static_cast<size_t>(size));
        return WIFI_SUCCESS;
    }

    wifi_error getValidChannels(int band, int max_channels, wifi_channel* channels,
                                int* num_channels) const {
        if (!channels || !num_channels || max_channels < 0) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        bool want_2g = (band == WIFI_BAND_BG || band == WIFI_BAND_ABG ||
                        band == WIFI_BAND_ABG_WITH_DFS);
        bool want_5g = (band == WIFI_BAND_A || band == WIFI_BAND_A_WITH_DFS ||
                        band == WIFI_BAND_ABG || band == WIFI_BAND_ABG_WITH_DFS);
        bool want_dfs = (band == WIFI_BAND_A_DFS || band == WIFI_BAND_A_WITH_DFS ||
                         band == WIFI_BAND_ABG_WITH_DFS);
        if (!want_2g && !want_5g && !want_dfs) {
            return WIFI_ERROR_NOT_SUPPORTED;
        }

        auto hw_chans = queryHardwareChannels(mIfIndex);
        int count = 0;
        for (const auto& ch : hw_chans) {
            if (count >= max_channels) {
                break;
            }
            bool is_2g = (ch.freq_mhz >= 2412 && ch.freq_mhz <= 2484);
            bool is_5g = (ch.freq_mhz >= 5170 && ch.freq_mhz <= 5895);
            bool include = false;
            if (is_2g && want_2g) {
                include = true;
            } else if (is_5g) {
                if (ch.is_dfs && want_dfs) include = true;
                if (!ch.is_dfs && want_5g) include = true;
            }
            if (include) {
                channels[count++] = ch.freq_mhz;
            }
        }
        *num_channels = count;
        return WIFI_SUCCESS;
    }

    wifi_error setCountryCode(const char* country_code) const {
        if (!country_code || std::strlen(country_code) < 2) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        char alpha2[3] = {
            static_cast<char>(std::toupper(static_cast<unsigned char>(country_code[0]))),
            static_cast<char>(std::toupper(static_cast<unsigned char>(country_code[1]))),
            '\0',
        };
        if (!std::isalpha(static_cast<unsigned char>(alpha2[0])) ||
            !std::isalpha(static_cast<unsigned char>(alpha2[1]))) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        Nl80211Socket nl;
        if (!nl.valid()) {
            return WIFI_ERROR_NOT_SUPPORTED;
        }
        struct nl_msg* msg = nlmsg_alloc();
        if (!msg) {
            return WIFI_ERROR_OUT_OF_MEMORY;
        }
        if (genlmsg_put(msg, NL_AUTO_PORT, NL_AUTO_SEQ, nl.family_id, 0, 0,
                        NL80211_CMD_REQ_SET_REG, 0) == nullptr) {
            nlmsg_free(msg);
            return WIFI_ERROR_UNKNOWN;
        }
        nla_put_string(msg, NL80211_ATTR_REG_ALPHA2, alpha2);
        int nl_err = 0;
        nl_socket_modify_err_cb(nl.sock, NL_CB_CUSTOM, nlErrorCallback, &nl_err);
        int sent = nl_send_auto(nl.sock, msg);
        nlmsg_free(msg);
        if (sent < 0) {
            ALOGE("NL80211_CMD_REQ_SET_REG(%s) send failed: %d", alpha2, sent);
            return WIFI_ERROR_UNKNOWN;
        }
        int rc = nl_recvmsgs_default(nl.sock);
        if (rc < 0 || nl_err != 0) {
            ALOGE("NL80211_CMD_REQ_SET_REG(%s) failed: rc=%d err=%d", alpha2, rc, nl_err);
            return WIFI_ERROR_UNKNOWN;
        }
        return WIFI_SUCCESS;
    }

    wifi_error setLinkStats(wifi_link_layer_params params) {
        std::lock_guard<std::mutex> lk(mStatsMutex);
        mLastLinkParams = params;
        mLinkStatsEnabled = true;
        return WIFI_SUCCESS;
    }

    wifi_error clearLinkStats(u32 req_mask, u32* rsp_mask, u8 stop_req, u8* stop_rsp) {
        if (!rsp_mask || !stop_rsp) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        uint64_t rt_tx = 0;
        uint64_t rt_rx = 0;
        bool rt_ok = mRt.queryLinkStats(mIfIndex, &rt_tx, &rt_rx);
        StationStats st = queryStationStatsCached();
        if (!rt_ok && !st.connected) {
            return WIFI_ERROR_UNKNOWN;
        }

        std::lock_guard<std::mutex> lk(mStatsMutex);
        mBaseTxPkts = st.connected ? st.tx_pkts : rt_tx;
        mBaseRxPkts = st.connected ? st.rx_pkts : rt_rx;
        mBaseTxFailed = st.tx_failed;
        mBaseBeaconRx = st.beacon_rx;
        if (stop_req) {
            mLinkStatsEnabled = false;
            *stop_rsp = 1;
        } else {
            *stop_rsp = 0;
        }
        *rsp_mask = req_mask;
        return WIFI_SUCCESS;
    }

    wifi_error getLinkStats(wifi_request_id id, wifi_stats_result_handler handler) {
        if (!handler.on_link_stats_results) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        uint64_t rt_tx = 0;
        uint64_t rt_rx = 0;
        bool rt_ok = mRt.queryLinkStats(mIfIndex, &rt_tx, &rt_rx);
        StationStats st = queryStationStatsCached();
        if (!rt_ok && !st.connected) {
            return WIFI_ERROR_UNKNOWN;
        }

        uint64_t raw_tx = st.connected ? st.tx_pkts : rt_tx;
        uint64_t raw_rx = st.connected ? st.rx_pkts : rt_rx;
        uint32_t raw_lost = st.tx_failed;
        uint32_t raw_bcn = st.beacon_rx;

        uint64_t base_tx, base_rx;
        uint32_t base_lost, base_bcn;
        {
            std::lock_guard<std::mutex> lk(mStatsMutex);
            base_tx = mBaseTxPkts <= raw_tx ? mBaseTxPkts : 0;
            base_rx = mBaseRxPkts <= raw_rx ? mBaseRxPkts : 0;
            base_lost = mBaseTxFailed <= raw_lost ? mBaseTxFailed : 0;
            base_bcn = mBaseBeaconRx <= raw_bcn ? mBaseBeaconRx : 0;
        }

        wifi_radio_stat radio {};
        radio.radio = 0;

        wifi_iface_stat ifstat {};
        ifstat.iface = reinterpret_cast<wifi_interface_handle>(this);
        ifstat.beacon_rx = raw_bcn - base_bcn;
        ifstat.rssi_mgmt = st.connected ? st.rssi_dbm : -127;
        ifstat.ac[WIFI_AC_BE].tx_mpdu = static_cast<u32>(raw_tx - base_tx);
        ifstat.ac[WIFI_AC_BE].rx_mpdu = static_cast<u32>(raw_rx - base_rx);
        ifstat.ac[WIFI_AC_BE].mpdu_lost = raw_lost - base_lost;

        handler.on_link_stats_results(id, &ifstat, 1, &radio);
        return WIFI_SUCCESS;
    }

private:
    bool ensureNl80211Locked() {
        if (nl_sock_ && nl_family_id_ >= 0) {
            return true;
        }
        closeNl80211Locked();
        nl_sock_ = nl_socket_alloc();
        if (!nl_sock_) {
            return false;
        }
        if (genl_connect(nl_sock_) != 0) {
            closeNl80211Locked();
            return false;
        }
        nl_family_id_ = genl_ctrl_resolve(nl_sock_, "nl80211");
        if (nl_family_id_ < 0) {
            closeNl80211Locked();
            return false;
        }
        return true;
    }

    void closeNl80211Locked() {
        if (nl_sock_) {
            nl_socket_free(nl_sock_);
            nl_sock_ = nullptr;
        }
        nl_family_id_ = -1;
    }

    StationStats queryStationStatsCached() {
        std::lock_guard<std::mutex> lk(nl_mutex_);
        StationStats st;
        if (mIfIndex == 0) {
            return st;
        }
        for (int attempt = 0; attempt < 2; ++attempt) {
            if (!ensureNl80211Locked()) {
                return StationStats{};
            }
            if (queryStationStatsOnSocket(nl_sock_, nl_family_id_, mIfIndex, &st)) {
                return st;
            }
            closeNl80211Locked();
        }
        return StationStats{};
    }

    RouteNetlink& mRt;
    std::string mName;
    uint32_t mIfIndex;
    std::mutex nl_mutex_;
    struct nl_sock* nl_sock_ = nullptr;
    int nl_family_id_ = -1;
    std::mutex mStatsMutex;
    wifi_link_layer_params mLastLinkParams {};
    bool mLinkStatsEnabled = false;
    uint64_t mBaseTxPkts = 0;
    uint64_t mBaseRxPkts = 0;
    uint32_t mBaseTxFailed = 0;
    uint32_t mBaseBeaconRx = 0;
};

class WifiHalContext {
public:
    using StopHandler = std::function<void()>;

    bool init() {
        std::lock_guard<std::mutex> lk(mMutex);
        if (mState != State::Constructed && mState != State::Stopped) {
            return false;
        }
        mNetlink = std::make_unique<RouteNetlink>();
        if (!mNetlink->init()) {
            mNetlink.reset();
            return false;
        }

        mIfaces.clear();
        mIfaceHandles.clear();
        auto names = discoverWirelessInterfaces();
        if (names.empty()) {
            ALOGE("No cfg80211 wireless interfaces present in /sys/class/net");
            mNetlink.reset();
            return false;
        }

        mIfaces.reserve(names.size());
        for (const auto& n : names) {
            auto iface = std::make_unique<WifiIface>(*mNetlink, n);
            if (iface->init()) {
                mIfaceHandles.push_back(reinterpret_cast<wifi_interface_handle>(iface.get()));
                mIfaces.push_back(std::move(iface));
            }
        }
        if (mIfaceHandles.empty()) {
            mNetlink.reset();
            return false;
        }

        mState = State::Initialized;
        return true;
    }

    void eventLoop() {
        RouteNetlink* nl = nullptr;
        {
            std::lock_guard<std::mutex> lk(mMutex);
            if (mState != State::Initialized || !mNetlink) {
                return;
            }
            mState = State::Running;
            nl = mNetlink.get();
        }
        nl->eventLoop();
    }

    bool stop(StopHandler on_stopped) {
        RouteNetlink* nl = nullptr;
        {
            std::lock_guard<std::mutex> lk(mMutex);
            if (mState == State::Stopping || mState == State::Stopped) {
                return false;
            }
            if (mState != State::Running || !mNetlink) {
                mIfaces.clear();
                mIfaceHandles.clear();
                mNetlink.reset();
                mState = State::Stopped;
                return false;
            }
            mState = State::Stopping;
            nl = mNetlink.get();
        }

        nl->stop([this, cb = std::move(on_stopped)]() {
            cb();
            std::lock_guard<std::mutex> lk(mMutex);
            mIfaces.clear();
            mIfaceHandles.clear();
            mNetlink.reset();
            mState = State::Stopped;
        });
        return true;
    }

    wifi_error getInterfaces(int* num, wifi_interface_handle** interfaces) {
        std::lock_guard<std::mutex> lk(mMutex);
        if (!num || !interfaces) {
            return WIFI_ERROR_INVALID_ARGS;
        }
        *num = static_cast<int>(mIfaceHandles.size());
        *interfaces = mIfaceHandles.data();
        return WIFI_SUCCESS;
    }

    uint32_t primaryIfIndex() {
        std::lock_guard<std::mutex> lk(mMutex);
        return mIfaces.empty() ? 0 : mIfaces[0]->ifIndex();
    }

private:
    enum class State { Constructed, Initialized, Running, Stopping, Stopped };

    std::mutex mMutex;
    State mState = State::Constructed;
    std::unique_ptr<RouteNetlink> mNetlink;
    std::vector<std::unique_ptr<WifiIface>> mIfaces;
    std::vector<wifi_interface_handle> mIfaceHandles;
};

WifiHalContext* asCtx(wifi_handle h) { return reinterpret_cast<WifiHalContext*>(h); }
WifiIface* asIface(wifi_interface_handle h) { return reinterpret_cast<WifiIface*>(h); }

wifi_error hal_wait_for_driver_ready() {
    for (int i = 0; i < kDriverReadyMaxPolls; ++i) {
        if (!discoverWirelessInterfaces().empty()) {
            return WIFI_SUCCESS;
        }
        usleep(kDriverReadyPollUs);
    }
    ALOGE("Timed out waiting for cfg80211 wireless interface in /sys/class/net");
    return WIFI_ERROR_TIMED_OUT;
}

wifi_error hal_initialize(wifi_handle* handle) {
    if (!handle) {
        return WIFI_ERROR_INVALID_ARGS;
    }
    static WifiHalContext* sCtx = new WifiHalContext();
    if (!sCtx->init()) {
        return WIFI_ERROR_UNKNOWN;
    }
    *handle = reinterpret_cast<wifi_handle>(sCtx);
    return WIFI_SUCCESS;
}

void hal_cleanup(wifi_handle handle, wifi_cleaned_up_handler handler) {
    if (!handle) {
        return;
    }
    struct CleanupWaitState {
        std::mutex m;
        std::condition_variable cv;
        bool stopped = false;
    };
    auto state = std::make_shared<CleanupWaitState>();
    auto notify = [state]() {
        std::lock_guard<std::mutex> lk(state->m);
        state->stopped = true;
        state->cv.notify_all();
    };
    std::unique_lock<std::mutex> lk(state->m);
    if (asCtx(handle)->stop(notify)) {
        state->cv.wait(lk, [&state]() { return state->stopped; });
    }
    lk.unlock();
    if (handler) {
        handler(handle);
    }
}

void hal_event_loop(wifi_handle handle) {
    if (handle) {
        asCtx(handle)->eventLoop();
    }
}

wifi_error hal_get_ifaces(wifi_handle handle, int* num, wifi_interface_handle** interfaces) {
    return handle ? asCtx(handle)->getInterfaces(num, interfaces) : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_get_iface_name(wifi_interface_handle handle, char* name, size_t size) {
    return handle ? asIface(handle)->getName(name, size) : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_get_supported_feature_set(wifi_interface_handle handle, feature_set* set) {
    return handle ? asIface(handle)->getSupportedFeatureSet(set) : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_get_driver_version(wifi_interface_handle handle, char* buffer, int buffer_size) {
    return handle ? asIface(handle)->getDriverVersion(buffer, buffer_size)
                  : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_get_firmware_version(wifi_interface_handle handle, char* buffer, int buffer_size) {
    return handle ? asIface(handle)->getFirmwareVersion(buffer, buffer_size)
                  : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_get_valid_channels(wifi_interface_handle handle, int band, int max_channels,
                                  wifi_channel* channels, int* num_channels) {
    return handle ? asIface(handle)->getValidChannels(band, max_channels, channels, num_channels)
                  : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_get_usable_channels(wifi_handle handle, u32 band_mask, u32 iface_mode_mask,
                                   u32 /*filter_mask*/, u32 max_size, u32* size,
                                   wifi_usable_channel* channels) {
    if (!handle || !size || (!channels && max_size > 0)) {
        return WIFI_ERROR_INVALID_ARGS;
    }
    auto hw_chans = queryHardwareChannels(asCtx(handle)->primaryIfIndex());
    u32 modes = iface_mode_mask != 0
                    ? iface_mode_mask
                    : static_cast<u32>((1U << WIFI_INTERFACE_STA) | (1U << WIFI_INTERFACE_SOFTAP) |
                                       (1U << WIFI_INTERFACE_P2P_CLIENT) |
                                       (1U << WIFI_INTERFACE_P2P_GO));
    u32 count = 0;
    for (const auto& ch : hw_chans) {
        if (count >= max_size) {
            break;
        }
        bool is_2g = (ch.freq_mhz >= 2412 && ch.freq_mhz <= 2484);
        bool is_5g = (ch.freq_mhz >= 5170 && ch.freq_mhz <= 5895);
        if ((is_2g && (band_mask & WLAN_MAC_2_4_BAND)) ||
            (is_5g && (band_mask & WLAN_MAC_5_0_BAND))) {
            channels[count].freq = ch.freq_mhz;
            channels[count].width = is_5g ? WIFI_CHAN_WIDTH_80 : WIFI_CHAN_WIDTH_40;
            u32 ch_modes = modes;
            if (ch.is_dfs) {
                ch_modes &= ~(1U << WIFI_INTERFACE_SOFTAP);
            }
            channels[count].iface_mode_mask = ch_modes;
            ++count;
        }
    }
    *size = count;
    return WIFI_SUCCESS;
}

wifi_error hal_set_country_code(wifi_interface_handle handle, const char* country_code) {
    return handle ? asIface(handle)->setCountryCode(country_code) : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_get_link_stats(wifi_request_id id, wifi_interface_handle handle,
                              wifi_stats_result_handler handler) {
    return handle ? asIface(handle)->getLinkStats(id, handler) : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_set_link_stats(wifi_interface_handle handle, wifi_link_layer_params params) {
    return handle ? asIface(handle)->setLinkStats(params) : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_clear_link_stats(wifi_interface_handle handle, u32 req_mask, u32* rsp_mask,
                                u8 stop_req, u8* stop_rsp) {
    return handle ? asIface(handle)->clearLinkStats(req_mask, rsp_mask, stop_req, stop_rsp)
                  : WIFI_ERROR_INVALID_ARGS;
}

wifi_error hal_get_logger_supported_feature_set(wifi_interface_handle handle,
                                                unsigned int* support) {
    if (!handle || !support) {
        return WIFI_ERROR_INVALID_ARGS;
    }
    *support = 0;
    return WIFI_SUCCESS;
}

wifi_error hal_get_chip_capabilities(wifi_handle handle, wifi_chip_capabilities* caps) {
    if (!handle || !caps) {
        return WIFI_ERROR_INVALID_ARGS;
    }
    memset(caps, 0, sizeof(*caps));
    caps->max_mlo_association_link_count = 0;
    caps->max_mlo_str_link_count = 0;
    caps->max_concurrent_tdls_session_count = 0;
    return WIFI_SUCCESS;
}

wifi_error hal_get_supported_radio_combinations_matrix(
    wifi_handle handle, u32 max_size, u32* size, wifi_radio_combination_matrix* matrix) {
    if (!handle || !size) {
        return WIFI_ERROR_INVALID_ARGS;
    }
    // Single dual-band 2x2 802.11ac radio (QCA6174A: 2.4 GHz or 5 GHz, 2x2 MIMO)
    const u32 needed = sizeof(wifi_radio_combination_matrix) +
                       2 * (sizeof(wifi_radio_combination) + sizeof(wifi_radio_configuration));
    *size = needed;
    if (!matrix || max_size < needed) {
        return max_size == 0 ? WIFI_SUCCESS : WIFI_ERROR_OUT_OF_MEMORY;
    }
    memset(matrix, 0, needed);
    matrix->num_radio_combinations = 2;
    auto* ptr = reinterpret_cast<uint8_t*>(matrix->radio_combinations);

    auto* comb0 = reinterpret_cast<wifi_radio_combination*>(ptr);
    comb0->num_radio_configurations = 1;
    comb0->radio_configurations[0].band = WLAN_MAC_2_4_BAND;
    comb0->radio_configurations[0].antenna_cfg = WIFI_ANTENNA_2X2;
    ptr += sizeof(wifi_radio_combination) + sizeof(wifi_radio_configuration);

    auto* comb1 = reinterpret_cast<wifi_radio_combination*>(ptr);
    comb1->num_radio_configurations = 1;
    comb1->radio_configurations[0].band = WLAN_MAC_5_0_BAND;
    comb1->radio_configurations[0].antenna_cfg = WIFI_ANTENNA_2X2;
    return WIFI_SUCCESS;
}

}  // namespace

extern "C" __attribute__((visibility("default"))) wifi_error
init_wifi_vendor_hal_func_table(wifi_hal_fn* fn) {
    if (!fn) {
        return WIFI_ERROR_INVALID_ARGS;
    }
    fn->wifi_wait_for_driver_ready = hal_wait_for_driver_ready;
    fn->wifi_initialize = hal_initialize;
    fn->wifi_cleanup = hal_cleanup;
    fn->wifi_event_loop = hal_event_loop;
    fn->wifi_get_ifaces = hal_get_ifaces;
    fn->wifi_get_iface_name = hal_get_iface_name;
    fn->wifi_get_supported_feature_set = hal_get_supported_feature_set;
    fn->wifi_get_driver_version = hal_get_driver_version;
    fn->wifi_get_firmware_version = hal_get_firmware_version;
    fn->wifi_get_valid_channels = hal_get_valid_channels;
    fn->wifi_get_usable_channels = hal_get_usable_channels;
    fn->wifi_set_country_code = hal_set_country_code;
    fn->wifi_get_link_stats = hal_get_link_stats;
    fn->wifi_set_link_stats = hal_set_link_stats;
    fn->wifi_clear_link_stats = hal_clear_link_stats;
    fn->wifi_get_logger_supported_feature_set = hal_get_logger_supported_feature_set;
    fn->wifi_get_chip_capabilities = hal_get_chip_capabilities;
    fn->wifi_get_supported_radio_combinations_matrix = hal_get_supported_radio_combinations_matrix;
    return WIFI_SUCCESS;
}
