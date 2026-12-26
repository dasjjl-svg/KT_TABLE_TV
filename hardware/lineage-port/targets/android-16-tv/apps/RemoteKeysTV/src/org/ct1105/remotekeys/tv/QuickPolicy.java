package org.ct1105.remotekeys.tv;

/** D-pad routing for the two-column connectivity tiles and the two horizontal sliders. */
final class QuickPolicy {
    static final int SETTINGS = 0, CLOSE = 1, WIFI = 2, BLUETOOTH = 3,
            BRIGHTNESS = 4, VOLUME = 5, NOTICES = 6;
    static final int IGNORE = 0, OPEN_SETTINGS = 1, OPEN_PANEL = 2;
    int focus = SETTINGS;
    private int column;

    static int settingsPress(boolean firstDown, boolean canceled, boolean panelVisible) {
        if (!firstDown || canceled) return IGNORE;
        return panelVisible ? OPEN_SETTINGS : OPEN_PANEL;
    }

    void reset() {
        column = 0;
        focus = SETTINGS;
    }

    void vertical(int step) {
        if (step < 0) {
            if (focus == WIFI || focus == BLUETOOTH) focus = SETTINGS + column;
            else if (focus == BRIGHTNESS) focus = WIFI + column;
            else if (focus > BRIGHTNESS) focus--;
        } else {
            if (focus == SETTINGS || focus == CLOSE) focus = WIFI + column;
            else if (focus == WIFI || focus == BLUETOOTH) focus = BRIGHTNESS;
            else if (focus < NOTICES) focus++;
        }
    }

    void horizontal(int step) {
        if (focus == BLUETOOTH && step > 0) {
            focus = NOTICES;
            return;
        }
        if (focus == NOTICES && step < 0) {
            focus = BLUETOOTH;
            column = 1;
            return;
        }
        if (focus > BLUETOOTH) return;
        column = step < 0 ? 0 : 1;
        focus = (focus < WIFI ? SETTINGS : WIFI) + column;
    }

    static int percent(int pwm) {
        return 10 + Math.round((Math.max(26, Math.min(255, pwm)) - 26) * 9f / 229f) * 10;
    }

    static int pwm(int percent) {
        return Math.round(26f + (Math.max(10, Math.min(100, percent)) - 10) * 229f / 90f);
    }
}
