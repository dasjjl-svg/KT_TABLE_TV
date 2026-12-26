package com.android.tv.settings.ct1105;

/** Same 10..100% scale and backlight limits as HomePanelTV. */
final class BrightnessScale {
    static int step(int pwm) {
        return Math.max(0, Math.min(9, Math.round((pwm - 26f) * 9f / 229f)));
    }

    static int pwm(int step) {
        return Math.round(26f + Math.max(0, Math.min(9, step)) * 229f / 9f);
    }

    static int percent(int step) {
        return (step + 1) * 10;
    }
}
