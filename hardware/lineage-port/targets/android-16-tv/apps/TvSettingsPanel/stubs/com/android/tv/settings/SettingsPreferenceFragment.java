package com.android.tv.settings;

/** Compile-only signatures inherited by the platform TV Settings fragments. */
public abstract class SettingsPreferenceFragment extends androidx.fragment.app.Fragment {
    public abstract void onCreatePreferences(android.os.Bundle state, String rootKey);
    public void setPreferencesFromResource(int xml, String rootKey) { throw new AssertionError(); }
}
