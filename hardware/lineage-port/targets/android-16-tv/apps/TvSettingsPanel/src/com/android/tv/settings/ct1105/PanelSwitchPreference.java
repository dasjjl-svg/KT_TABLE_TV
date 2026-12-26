package com.android.tv.settings.ct1105;

import android.content.Context;
import android.database.ContentObserver;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.AttributeSet;
import com.android.tv.settings.widget.SwitchWithSoundPreference;

/** Apply the same secure settings as AccessibilityFragment from Display & Sound and Keyboard. */
public final class PanelSwitchPreference extends SwitchWithSoundPreference {
    private static final String BOUNCE_KEYS = "accessibility_bounce_keys";
    private final String setting;
    private final int enabledValue;
    private final ContentObserver changes = new ContentObserver(new Handler(Looper.getMainLooper())) {
        @Override public void onChange(boolean selfChange) { refresh(); }
    };

    public PanelSwitchPreference(Context context, AttributeSet attrs) {
        super(context, attrs);
        setPersistent(false);
        switch (getKey()) {
            case "toggle_bold_text":
                setting = "font_weight_adjustment";
                enabledValue = 500;
                break;
            case "toggle_high_text_contrast":
                setting = "high_text_contrast_enabled";
                enabledValue = 1;
                break;
            case "toggle_audio_description":
                setting = "enabled_accessibility_audio_description_by_default";
                enabledValue = 1;
                break;
            case "toggle_bounce_key":
                setting = BOUNCE_KEYS;
                enabledValue = 500;
                break;
            default:
                throw new IllegalArgumentException("Unknown panel preference " + getKey());
        }
    }

    private void refresh() {
        int current = Settings.Secure.getInt(getContext().getContentResolver(), setting, 0);
        boolean enabled = BOUNCE_KEYS.equals(setting) ? current != 0 : current == enabledValue;
        updateBounceFragment(enabled);
        setChecked(enabled);
    }

    private void updateBounceFragment(boolean enabled) {
        if (!BOUNCE_KEYS.equals(setting)) return;
        String fragment = enabled
                ? "com.android.tv.settings.accessibility.AccessibilityBounceKeyFragment"
                : "com.android.tv.settings.accessibility.AccessibilityBounceKeyInfoFragment";
        if (!fragment.equals(getFragment())) setFragment(fragment);
    }

    @Override public void onAttached() {
        super.onAttached();
        getContext().getContentResolver().registerContentObserver(
                Settings.Secure.getUriFor(setting), false, changes);
        refresh();
    }

    @Override public void onDetached() {
        getContext().getContentResolver().unregisterContentObserver(changes);
        super.onDetached();
    }

    // AndroidX calls this for D-pad clicks and direct switch touches. Initial binding
    // and ContentObserver refreshes use setChecked directly and must never write.
    @Override public boolean callChangeListener(Object value) {
        if (!(value instanceof Boolean) || !super.callChangeListener(value)) return false;
        boolean enabled = (Boolean) value;
        // The detail page may already have set a non-default delay.
        if (enabled && BOUNCE_KEYS.equals(setting)
                && Settings.Secure.getInt(getContext().getContentResolver(), setting, 0) != 0) return true;
        if (!Settings.Secure.putInt(getContext().getContentResolver(), setting,
                enabled ? enabledValue : 0)) return false;
        updateBounceFragment(enabled);
        return true;
    }
}
