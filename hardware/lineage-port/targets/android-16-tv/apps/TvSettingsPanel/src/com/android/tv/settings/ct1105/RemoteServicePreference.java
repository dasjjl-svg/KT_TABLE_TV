package com.android.tv.settings.ct1105;

import android.accessibilityservice.AccessibilityServiceInfo;
import android.content.ComponentName;
import android.content.Context;
import android.content.pm.ServiceInfo;
import android.database.ContentObserver;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.AttributeSet;
import android.view.accessibility.AccessibilityManager;
import androidx.preference.Preference;
import com.android.tv.settings.accessibility.AccessibilityServiceFragment;

/** Link to the native service screen, including its policy checks and confirmation. */
public final class RemoteServicePreference extends Preference {
    private static final String PACKAGE = "org.ct1105.remotekeys.tv";
    private static final ComponentName REMOTE = new ComponentName(PACKAGE, PACKAGE + ".RemoteKeysService");
    private final ContentObserver changes = new ContentObserver(new Handler(Looper.getMainLooper())) {
        @Override public void onChange(boolean selfChange) { refresh(); }
    };

    public RemoteServicePreference(Context context, AttributeSet attrs) {
        super(context, attrs);
        AccessibilityServiceFragment.prepareArgs(getExtras(), PACKAGE, REMOTE.getClassName(),
                null, getTitle().toString());
    }

    private boolean containsRemote(Iterable<AccessibilityServiceInfo> services) {
        for (AccessibilityServiceInfo service : services) {
            ServiceInfo info = service.getResolveInfo().serviceInfo;
            if (PACKAGE.equals(info.packageName) && REMOTE.getClassName().equals(info.name)) return true;
        }
        return false;
    }

    private void refresh() {
        AccessibilityManager manager = getContext().getSystemService(AccessibilityManager.class);
        boolean installed = manager != null && containsRemote(manager.getInstalledAccessibilityServiceList());
        setVisible(installed);
        if (!installed) return;
        String enabled = Settings.Secure.getString(getContext().getContentResolver(),
                Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
        boolean active = false;
        if (enabled != null) {
            for (String name : enabled.split(":")) {
                if (REMOTE.equals(ComponentName.unflattenFromString(name))) {
                    active = true;
                    break;
                }
            }
        }
        setSummary(active ? "사용 중" : "사용 안 함");
    }

    @Override public void onAttached() {
        super.onAttached();
        getContext().getContentResolver().registerContentObserver(
                Settings.Secure.getUriFor(Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES), false, changes);
        refresh();
    }

    @Override public void onDetached() {
        getContext().getContentResolver().unregisterContentObserver(changes);
        super.onDetached();
    }
}
