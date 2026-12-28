package com.android.server.wifi;

import android.net.wifi.WifiConfiguration;

public class WifiConfigManager {
    public WifiConfiguration config;
    public boolean disabled;

    public WifiConfiguration getConfiguredNetwork(int id) {
        return config != null && config.networkId == id ? config : null;
    }

    public boolean isNetworkTemporarilyDisabledByUser(String ssid) {
        return disabled;
    }
}
