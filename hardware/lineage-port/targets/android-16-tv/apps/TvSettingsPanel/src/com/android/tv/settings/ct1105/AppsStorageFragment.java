package com.android.tv.settings.ct1105;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.BitmapDrawable;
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
    private int displayedPercent = -1;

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
        displayedPercent = -1;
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
                + Formatter.formatFileSize(context, used) + " 사용");
        if (displayedPercent == percent) return;
        displayedPercent = percent;
        int size = Math.round(40 * context.getResources().getDisplayMetrics().density);
        Bitmap icon = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(icon);
        canvas.scale(size / 40f, size / 40f);
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setColor(0xFF112F43);
        canvas.drawCircle(20, 20, 20, paint);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(3);
        paint.setColor(0xFF3D596B);
        canvas.drawCircle(20, 20, 18, paint);
        paint.setColor(0xFF90D1FF);
        paint.setStrokeCap(Paint.Cap.ROUND);
        canvas.drawArc(2, 2, 38, 38, -90, 3.6f * percent, false, paint);
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0xFFE4F3FF);
        paint.setTextAlign(Paint.Align.CENTER);
        paint.setTypeface(Typeface.DEFAULT_BOLD);
        paint.setTextSize(percent >= 100 ? 10 : 12);
        canvas.drawText(percent + "%", 20, 20 - (paint.ascent() + paint.descent()) / 2, paint);
        capacity.setIcon(new BitmapDrawable(context.getResources(), icon));
    }
}
