package androidx.preference;

import android.content.Context;
import android.os.Bundle;
import android.util.AttributeSet;

// Compile-only ABI of the target TV Settings. These types are excluded from D8.
public class Preference {
    public interface OnPreferenceClickListener {
        boolean onPreferenceClick(Preference preference);
    }
    public Preference(Context context, AttributeSet attrs) {}
    public PreferenceManager getPreferenceManager() { throw new AssertionError(); }
    public void setOnPreferenceClickListener(OnPreferenceClickListener listener) {}
    public void setSelectable(boolean selectable) {}
    public Context getContext() { throw new AssertionError(); }
    public String getKey() { throw new AssertionError(); }
    public void setIntent(android.content.Intent intent) {}
    public android.content.Intent getIntent() { throw new AssertionError(); }
    public String getFragment() { throw new AssertionError(); }
    public void setFragment(String fragment) {}
    public Bundle getExtras() { throw new AssertionError(); }
    public CharSequence getTitle() { throw new AssertionError(); }
    public void setOrder(int order) {}
    public void setKey(String value) {}
    public void setTitle(CharSequence value) {}
    public void setIcon(android.graphics.drawable.Drawable icon) {}
    public void setIcon(int icon) {}
    public void setVisible(boolean value) {}
    public void setPersistent(boolean value) {}
    public void setSummary(CharSequence summary) {}
    public boolean callChangeListener(Object value) { throw new AssertionError(); }
    public void onAttached() {}
    public void onDetached() {}
}
