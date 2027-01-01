package org.ct1105.remotekeys.tv;

/** D-pad routing for two header actions, four tiles and two full-width sliders. */
final class QuickPolicy {
    static final int SETTINGS = 0, CLOSE = 1, WIFI = 2, BLUETOOTH = 3,
            SOUND = 4, PICTURE = 5, BRIGHTNESS = 6, VOLUME = 7;
    static final int IGNORE = 0, OPEN_SETTINGS = 1, OPEN_PANEL = 2;
    int focus = SETTINGS;
    private int tile = WIFI;

    static boolean isSettingsScreen(String pkg, String activity) {
        if ("com.android.tv.settings".equals(pkg) || "com.android.settings".equals(pkg)) return true;
        return "org.ct1105.homepanel.tv".equals(pkg)
                && ((pkg + ".HomeSettingsActivity").equals(activity)
                    || (pkg + ".SystemNoticeActivity").equals(activity));
    }

    static int settingsPress(boolean firstDown, boolean canceled, boolean panelVisible) {
        if (!firstDown || canceled) return IGNORE;
        return panelVisible ? OPEN_SETTINGS : OPEN_PANEL;
    }

    void reset() {
        tile = WIFI;
        focus = SETTINGS;
    }

    void vertical(int step) {
        if (focus < WIFI) {
            if (step > 0) focus = tile;
        } else if (focus <= PICTURE) {
            tile = focus;
            if (step > 0) focus = BRIGHTNESS;
            else focus = tile == BLUETOOTH || tile == PICTURE ? CLOSE : SETTINGS;
        } else if (focus == BRIGHTNESS) {
            focus = step < 0 ? tile : VOLUME;
        } else if (step < 0) {
            focus = BRIGHTNESS;
        }
    }

    void horizontal(int step) {
        if (focus < WIFI) {
            int next = step < 0 ? SETTINGS : CLOSE;
            if (focus != next) tile = next == SETTINGS ? WIFI : BLUETOOTH;
            focus = next;
        } else if (focus <= PICTURE) {
            focus = Math.max(WIFI, Math.min(PICTURE, focus + step));
        }
    }

    // Zero bars means no sample. Never treat Android's invalid RSSI (-127) as a weak signal.
    static int signalBars(int rssi) {
        if (rssi <= -127 || rssi >= 0) return 0;
        if (rssi >= -55) return 4;
        if (rssi >= -66) return 3;
        if (rssi >= -77) return 2;
        return 1;
    }

    static int percent(int pwm) {
        return 10 + Math.round((Math.max(26, Math.min(255, pwm)) - 26) * 9f / 229f) * 10;
    }

    static int pwm(int percent) {
        return Math.round(26f + (Math.max(10, Math.min(100, percent)) - 10) * 229f / 90f);
    }
}
