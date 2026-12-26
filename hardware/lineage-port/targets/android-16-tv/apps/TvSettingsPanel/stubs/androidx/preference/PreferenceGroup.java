package androidx.preference;

import android.content.Context;
import android.util.AttributeSet;

public abstract class PreferenceGroup extends Preference {
    public PreferenceGroup(Context context, AttributeSet attrs, int style) { super(context, attrs); }
    public boolean addPreference(Preference preference) { throw new AssertionError(); }
    public boolean removePreference(Preference preference) { throw new AssertionError(); }
    public void removeAll() {}
}
