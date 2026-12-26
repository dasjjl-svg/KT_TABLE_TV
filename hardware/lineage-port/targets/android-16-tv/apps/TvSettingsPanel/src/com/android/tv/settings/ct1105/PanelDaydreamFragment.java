package com.android.tv.settings.ct1105;

import android.content.ContentResolver;
import android.provider.Settings;
import androidx.preference.Preference;
import com.android.tv.settings.device.display.daydream.DaydreamFragment;

/** Keep the native picker and its timeout. "None" must not turn off a wall panel. */
public final class PanelDaydreamFragment extends DaydreamFragment {
    @Override public boolean onPreferenceChange(Preference preference, Object value) {
        boolean active = "activeDream".equals(preference.getKey());
        boolean wasClock = active && PanelBootReceiver.clockSelected(getActivity());
        boolean accepted = super.onPreferenceChange(preference, value);
        if (!accepted || !active) return accepted;
        ContentResolver resolver = getActivity().getContentResolver();
        if (PanelBootReceiver.clockSelected(getActivity())) {
            Settings.Secure.putInt(resolver, "screensaver_activate_on_sleep", 1);
            PanelBootReceiver.allowClock(resolver);
        } else if (wasClock && "NONE".equals(value) && PanelBootReceiver.stayOn(resolver) == 0) {
            Settings.Global.putInt(resolver, Settings.Global.STAY_ON_WHILE_PLUGGED_IN,
                    PanelBootReceiver.FORCED_STAY_ON);
        }
        return true;
    }
}
