package com.android.tv.settings.ct1105;

import android.content.Context;

public final class PanelTest {
    public static void main(String[] args) {
        int[] pwm = {26, 51, 77, 102, 128, 153, 179, 204, 230, 255};
        for (int i = 0; i < pwm.length; i++) {
            assert BrightnessScale.pwm(i) == pwm[i] : i;
            assert BrightnessScale.step(pwm[i]) == i : i;
            assert BrightnessScale.percent(i) == 10 * (i + 1) : i;
        }
        assert BrightnessScale.pwm(-1) == 26 && BrightnessScale.pwm(10) == 255;
        assert BrightnessScale.step(0) == 0 && BrightnessScale.step(256) == 9;
        assert BrightnessScale.step(38) == 0 && BrightnessScale.step(39) == 1;
        checkSwitch("toggle_bold_text", "font_weight_adjustment", 500);
        checkSwitch("toggle_high_text_contrast", "high_text_contrast_enabled", 1);
        checkSwitch("toggle_audio_description", "enabled_accessibility_audio_description_by_default", 1);
        checkBounceKeys();
    }

    private static void checkBounceKeys() {
        String info = "com.android.tv.settings.accessibility.AccessibilityBounceKeyInfoFragment";
        String detail = "com.android.tv.settings.accessibility.AccessibilityBounceKeyFragment";
        Context context = new Context();
        PanelSwitchPreference pref = new PanelSwitchPreference(context, () -> "toggle_bounce_key");
        pref.onAttached();
        assert !pref.persistent && !pref.checked && context.writes == 0;
        assert "accessibility_bounce_keys".equals(context.observed) && info.equals(pref.getFragment());
        assert pref.callChangeListener(true) && context.value == 500 && detail.equals(pref.getFragment());
        assert "accessibility_bounce_keys".equals(context.written);
        context.value = 1000;
        context.observer.onChange(false);
        assert pref.checked && detail.equals(pref.getFragment()) && pref.fragmentChanges == 2;
        assert pref.callChangeListener(true) && context.value == 1000 && context.writes == 1;
        assert pref.callChangeListener(false) && context.value == 0 && info.equals(pref.getFragment());
        context.observer.onChange(true);
        assert !pref.checked && pref.fragmentChanges == 3 && context.writes == 2;
        pref.onDetached();
        assert context.observer == null;
    }

    private static void checkSwitch(String key, String setting, int enabled) {
        Context context = new Context();
        context.value = enabled;
        PanelSwitchPreference pref = new PanelSwitchPreference(context, () -> key);
        pref.onAttached();
        assert !pref.persistent && pref.checked && setting.equals(context.observed) : key;
        context.value = enabled == 500 ? 1 : 0;
        context.observer.onChange(false);
        assert !pref.checked && context.writes == 0 : key;
        pref.allowed = false;
        assert !pref.callChangeListener(true) : key;
        pref.allowed = true;
        assert !pref.callChangeListener("true") && context.writes == 0 : key;
        assert pref.callChangeListener(true) : key;
        assert context.writes == 1 && setting.equals(context.written) && context.value == enabled : key;
        context.observer.onChange(true);
        assert pref.checked && context.writes == 1 : key;
        assert pref.callChangeListener(false) : key;
        assert context.writes == 2 && setting.equals(context.written) && context.value == 0 : key;
        pref.onDetached();
        assert context.observer == null && context.writes == 2 && pref.fragmentChanges == 0 : key;
    }
}
