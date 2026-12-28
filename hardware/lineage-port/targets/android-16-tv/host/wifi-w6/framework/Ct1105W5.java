package com.android.server.wifi;

import android.net.wifi.ScanResult;
import android.net.wifi.WifiConfiguration;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiScanner;
import android.os.Build;
import android.os.SystemClock;
import com.android.server.wifi.util.WifiPermissionsUtil;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** W6. Keep the W5 hook ABI. Wi-Fi handler thread only. No timers, connect calls or modifications to selection policy. */
public final class Ct1105W5 {
    private Ct1105W5() {}
    private static final String PATH = "/sys/module/mac80211/parameters/ct1105_auth30";
    private static final Pattern LINE = Pattern.compile(
            "v1 ([1-9][0-9]{0,17}) ((?:[0-9a-f]{2}:){5}[0-9a-f]{2}) ([1-9][0-9]{3})\\n");
    private static final long PROOF_MS = 500, HISTORY_MS = 1_800_000, SCAN_MS = 10_000;
    private static Object manager, reporting, pending, scope, listener;
    private static int id, frequency;
    private static String ssid, bssid;
    private static long connectedAt, proof, consumed;
    private static boolean used, inConnection;
    private static WifiScanner.ScanSettings restricted;

    private static boolean recent(long now, long then, long max) {
        return then > 0 && then <= now && now - then <= max;
    }

    // Fixed labels only. None of the event fields or IO exception text are logged.
    private static boolean skip(String label) {
        android.util.Log.i("Ct1105W6", label);
        return false;
    }

    private static long noEvidence(String label) {
        skip(label);
        return 0;
    }

    /** The two reads have the same AP, channel and age requirements as W5. */
    private static long evidence() {
        try (FileInputStream in = new FileInputStream(PATH)) {
            byte[] data = new byte[96];
            int n = in.read(data);
            if (n <= 0 || n >= data.length || in.read() != -1) return noEvidence("read_size");
            String line = new String(data, 0, n, StandardCharsets.US_ASCII);
            if ("none\n".equals(line)) return noEvidence("read_none");
            Matcher m = LINE.matcher(line);
            if (!m.matches()) return noEvidence("read_format");
            if (!m.group(2).equalsIgnoreCase(bssid)
                    || Integer.parseInt(m.group(3)) != frequency) return noEvidence("read_identity");
            long t = Long.parseLong(m.group(1));
            if (t <= consumed || t <= connectedAt) return noEvidence("read_prior");
            if (!recent(SystemClock.elapsedRealtime(), t, PROOF_MS)) return noEvidence("read_stale");
            return t;
        } catch (IOException | RuntimeException ignored) {
            return noEvidence("read_io");
        }
    }

    public static void clear() {
        pending = reporting = listener = scope = null;
        restricted = null;
        proof = 0;
    }

    /** Called on primary L3 connected, not on scan sightings or just an association. */
    public static void remember(Object w, WifiInfo info) {
        clear();
        manager = null;
        inConnection = false;
        ssid = bssid = null;
        if (!"ct1105_sb_android16".equals(Build.DEVICE) || info == null || w == null) return;
        int f = info.getFrequency();
        if (!((f >= 2412 && f <= 2472 && (f - 2412) % 5 == 0)
                || (f >= 5180 && f <= 5885 && f % 5 == 0))) return;
        String s = info.getSSID(), b = info.getBSSID();
        if (s == null || s.isEmpty() || "<unknown ssid>".equals(s)
                || b == null || b.equals("02:00:00:00:00:00") || b.equals("00:00:00:00:00:00")
                || !b.matches("(?i)[0-9a-f][02468ace](:[0-9a-f]{2}){5}")
                || info.getNetworkId() < 0) return;
        manager = w;
        id = info.getNetworkId();
        ssid = s;
        bssid = b;
        frequency = f;
        connectedAt = SystemClock.elapsedRealtime();
        used = false;
        inConnection = true;
    }

    /** Keep long-lived connections eligible, but never refresh on a second failed attempt. */
    public static void leave(Object w, int next) {
        if (w == manager && inConnection && next != 1) {
            inConnection = false;
            connectedAt = SystemClock.elapsedRealtime();
        }
    }

    /** Synchronous scope of the platform L2 rejection report only. */
    public static void reject(Object cm, int network, AssocRejectEventInfo e) {
        pending = reporting = null;
        proof = 0;
        if (e == null || e.statusCode != 30) return;
        if (e.timedOut || e.mboAssocDisallowedInfo != null || e.oceRssiBasedAssocRejectInfo != null) {
            skip("event_constraint");
        } else if (manager == null || cm == null) {
            skip("no_history");
        } else if (used) {
            skip("already_used");
        } else if (network != id || !ssid.equals(e.ssid) || !bssid.equalsIgnoreCase(e.bssid)) {
            skip("event_identity");
        } else if (!recent(SystemClock.elapsedRealtime(), connectedAt, HISTORY_MS)) {
            skip("history_age");
        } else {
            proof = evidence();
            if (proof != 0) {
                reporting = cm;
                android.util.Log.i("Ct1105W6", "read_matched");
            }
        }
    }

    public static boolean waiting() { return pending != null; }
    public static void cancelPending() { pending = null; }

    public static void endReport() {
        reporting = null;
    }

    /** Save the actual pre-filter condition. Never edit WCM's candidate list. */
    public static boolean before(Object cm, int failure, int reason, List<?> list) {
        pending = null;
        if (reporting == null) return false;
        if (reporting != cm || failure != 2 || reason != 5) return skip("report_mismatch");
        if (list == null || list.isEmpty()) return skip("candidates_empty");
        if (list.size() != 1) return skip("candidates_multiple");
        return true;
    }

    private static boolean eligible(WifiConfiguration c) {
        if (c == null || c.networkId != id || !ssid.equals(c.SSID) || !c.trusted || c.ephemeral
                || !c.allowAutojoin || c.isPasspoint() || c.fromWifiNetworkSpecifier
                || c.fromWifiNetworkSuggestion || c.getNetworkSelectionStatus() == null
                || !c.getNetworkSelectionStatus().hasEverConnected()
                || !c.getNetworkSelectionStatus().isNetworkEnabled()) return skip("config_policy");
        ScanResult r = c.getNetworkSelectionStatus().getCandidate();
        if (r == null || !bssid.equalsIgnoreCase(r.BSSID) || frequency != r.frequency)
            return skip("candidate_changed");
        return recent(SystemClock.elapsedRealtime(), r.timestamp / 1000, SCAN_MS)
                || skip("candidate_age");
    }

    public static void after(Object w, Object cm, String ap, WifiConfiguration c, List<?> remaining) {
        if (reporting == null) return;
        if (reporting != cm || manager != w || proof == 0 || !bssid.equalsIgnoreCase(ap)) {
            skip("filter_identity");
        } else if (remaining == null || !remaining.isEmpty()) {
            skip("filter_retained");
        } else if (eligible(c)) {
            pending = cm;
            android.util.Log.i("Ct1105W6", "pending");
        }
    }

    /** Only called from the original fallback branches with a constant reason. */
    public static void platform(String reason) {
        if (pending != null) skip(reason);
    }

    public static boolean begin(Object w, Object cm, WifiConfigManager config,
            WifiBlocklistMonitor blocks, WifiPermissionsUtil permissions) {
        Object expected = pending;
        pending = null;
        if (expected == null) return false;
        if (cm == null || expected != cm || w != manager || used || proof == 0
                || reporting != null || scope != null || listener != null) return skip("scan_context");
        WifiConfiguration c = config.getConfiguredNetwork(id);
        if (!eligible(c)) return false;
        if (permissions.isAdminRestrictedNetwork(c)
                || config.isNetworkTemporarilyDisabledByUser(ssid)) return skip("network_policy");
        if (!blocks.getFailureReasonsForSsid(ssid).isEmpty()) return skip("blocklist");
        if (!recent(SystemClock.elapsedRealtime(), connectedAt, HISTORY_MS)) return skip("history_age");
        if (evidence() != proof) return skip("recheck_failed");
        used = true;
        consumed = proof;
        scope = w;
        return true;
    }

    /** Restrict only the initial partial scan, preserving the platform's ChannelSpec. */
    public static boolean narrow(Object w, WifiScanner.ScanSettings scan, boolean original) {
        if (scope == null || w != scope || restricted != null) return original;
        if (original && scan.channels != null) {
            for (WifiScanner.ChannelSpec channel : scan.channels) {
                if (channel != null && channel.frequency == frequency) {
                    scan.channels = new WifiScanner.ChannelSpec[] {channel};
                    restricted = scan;
                    return true;
                }
            }
        }
        skip("channel_absent");
        scan.channels = null; // W4 handles false by setting state 2 and selecting its normal full band.
        return false;
    }

    public static void track(Object w, WifiScanner.ScanSettings scan, Object callback) {
        if (scope != null && w == scope && restricted != null && restricted == scan) {
            listener = callback;
        }
    }

    public static boolean finish() {
        scope = null;
        restricted = null;
        android.util.Log.i("Ct1105W6", listener != null ? "prior_requested" : "deferred");
        return listener != null;
    }

    public static void scanState(int state) {
        if (state != 1) listener = null;
    }

    public static boolean failed(Object callback) {
        if (callback == null || callback != listener) return false;
        listener = null;
        return true;
    }
}
