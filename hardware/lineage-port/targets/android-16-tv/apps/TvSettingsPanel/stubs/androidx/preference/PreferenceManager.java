package androidx.preference;

public class PreferenceManager {
    public PreferenceManager(android.content.Context context) {}
    public PreferenceScreen createPreferenceScreen(android.content.Context context) { throw new AssertionError(); }
    public interface OnPreferenceTreeClickListener {
        boolean onPreferenceTreeClick(Preference preference);
    }
    public OnPreferenceTreeClickListener getOnPreferenceTreeClickListener() { throw new AssertionError(); }
}
