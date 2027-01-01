package com.android.tv.settings.ct1105;

import android.content.Context;
import android.os.Bundle;
import android.os.Environment;
import android.os.StatFs;
import android.text.format.Formatter;
import androidx.preference.Preference;
import androidx.preference.PreferenceScreen;
import com.android.tv.settings.device.apps.AllAppsFragment;

/** Keep the native size-aware app list and its management and system-app actions. */
public final class AppsStorageFragment extends AllAppsFragment {
    private Preference capacity;

    @Override public void onCreatePreferences(Bundle state, String rootKey) {
        super.onCreatePreferences(state, rootKey);
        PreferenceScreen screen = getPreferenceScreen();
        screen.setTitle("앱 및 저장소");
        // The package loader owns (and periodically rebuilds) its child categories.
        // Place navigation rows on their parent so they survive app list updates.
        capacity = link(screen, "ct1105_storage", "내부 저장소", -100,
                "com.android.tv.settings.device.StorageSummaryFragment");
        link(screen, "ct1105_app_permissions", "앱 관리 및 권한", 1000,
                "com.android.tv.settings.device.apps.AppsFragment");
        refresh();
    }

    private static Preference link(PreferenceScreen screen, String key, String title,
                                   int order, String fragment) {
        Preference row = new Preference(screen.getContext(), null);
        row.setKey(key);
        row.setOrder(order);
        row.setTitle(title);
        row.setFragment(fragment);
        screen.addPreference(row);
        return row;
    }

    @Override public void onResume() {
        super.onResume();
        refresh();
    }

    @Override public void onArriveAtMainPanel(boolean forward) {
        super.onArriveAtMainPanel(forward);
        refresh();
    }

    private void refresh() {
        if (capacity == null) return;
        Context context = capacity.getContext();
        StatFs data = new StatFs(Environment.getDataDirectory().getPath());
        long total = data.getTotalBytes();
        if (total <= 0) return;
        long used = total - data.getFreeBytes();
        int percent = (int) Math.round(100.0 * used / total);
        capacity.setSummary(Formatter.formatFileSize(context, total) + " 중 "
                + Formatter.formatFileSize(context, used) + " 사용 (" + percent + "%)");
    }
}
