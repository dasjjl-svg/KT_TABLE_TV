package androidx.preference;

public class PreferenceManager {
    public interface OnPreferenceTreeClickListener {
        boolean onPreferenceTreeClick(Preference preference);
    }
    public OnPreferenceTreeClickListener getOnPreferenceTreeClickListener() { throw new AssertionError(); }
}
