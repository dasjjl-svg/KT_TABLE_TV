package com.android.server.wifi.util;

import android.net.wifi.WifiConfiguration;

public class WifiPermissionsUtil {
    public boolean restricted;

    public boolean isAdminRestrictedNetwork(WifiConfiguration config) {
        return restricted;
    }
}
