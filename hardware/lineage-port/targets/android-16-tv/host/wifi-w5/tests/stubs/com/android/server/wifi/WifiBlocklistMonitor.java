package com.android.server.wifi;

import java.util.HashSet;
import java.util.Set;

public class WifiBlocklistMonitor {
    public Set<Integer> reasons = new HashSet<>();

    public Set<Integer> getFailureReasonsForSsid(String ssid) {
        return reasons;
    }
}
