package com.android.tv.settings.ct1105;

import android.content.Context;
import android.os.Bundle;
import com.android.tv.settings.SettingsPreferenceFragment;

/** The display-only page uses the panel overlay's previously empty advanced_display layout. */
public final class PanelDisplayFragment extends SettingsPreferenceFragment {
    @Override public void onCreatePreferences(Bundle state, String rootKey) {
        Context context = getActivity();
        int xml = context.getResources().getIdentifier("advanced_display", "xml", context.getPackageName());
        setPreferencesFromResource(xml, null);
    }
}
