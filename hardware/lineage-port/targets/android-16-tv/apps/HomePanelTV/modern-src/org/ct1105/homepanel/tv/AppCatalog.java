package org.ct1105.homepanel.tv;

import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Shader;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.Drawable;
import java.text.Collator;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** Shared identities for the app drawer and home shortcuts. No intent URIs in preferences. */
final class AppCatalog {
    private static final String[] MEDIA = {"video", "music", "photo"};

    static final class Entry {
        final String key, title;
        final Drawable icon;

        Entry(PanelActivity home, String key, int size) {
            this.key = key;
            title = label(home, key);
            int tile = QuickSlots.tileId(key);
            icon = tile < 0 ? icon(home, key, size) : home.resolveTileIcon(tile, size);
        }
    }

    static String label(HomePlatform home, String key) {
        int id = QuickSlots.tileId(key);
        if (id >= 0) return HomePlatform.mediaLabel(id);
        if (QuickSlots.COUPANG.equals(key)) return "쿠팡플레이";
        switch (key) {
            case "video": return "동영상";
            case "music": return "음악";
            case "photo": return "사진";
        }
        PackageManager pm = home.getPackageManager();
        try {
            return pm.getApplicationLabel(pm.getApplicationInfo(key.substring(4), 0)).toString().trim();
        } catch (PackageManager.NameNotFoundException | RuntimeException missing) {
            return "사용 불가";
        }
    }

    static Drawable icon(HomePlatform home, String key, int size) {
        PackageManager pm = home.getPackageManager();
        if (!key.startsWith("pkg:")) return mediaIcon(home, key, size);
        if ("pkg:com.android.tv.settings".equals(key) || "pkg:com.android.settings".equals(key))
            return new SettingsIcon(size);
        if (home instanceof PanelActivity) {
            Drawable raw = ((PanelActivity) home).loadRawPackageIcon(pm, key.substring(4));
            if (raw != null) return home.normalizeAppIconToRoundedSquare(raw, size);
        }
        try {
            return home.normalizeAppIconToRoundedSquare(pm.getApplicationIcon(key.substring(4)), size);
        } catch (PackageManager.NameNotFoundException | RuntimeException missing) {
            return pm.getDefaultActivityIcon();
        }
    }

    static Intent intent(HomePlatform home, String key) {
        if ("photo".equals(key)) return PhotoGalleryActivity.intent(home, false);
        if (!key.startsWith("pkg:")) return UsbMediaActivity.intent(home, key);
        String pkg = key.substring(4);
        if (pkg.equals(home.getPackageName())) return null;
        PackageManager pm = home.getPackageManager();
        try {
            for (String category : new String[]{Intent.CATEGORY_LEANBACK_LAUNCHER, Intent.CATEGORY_LAUNCHER}) {
                Intent query = new Intent(Intent.ACTION_MAIN).addCategory(category).setPackage(pkg);
                for (ResolveInfo info : pm.queryIntentActivities(query, 0)) {
                    if (launchable(home, info.activityInfo))
                        return query.setClassName(pkg, info.activityInfo.name);
                }
            }
        } catch (SecurityException unavailable) {}
        return null;
    }

    private static boolean launchable(HomePlatform home, ActivityInfo info) {
        return info != null && info.enabled && info.exported && info.applicationInfo.enabled
                && !info.packageName.equals(home.getPackageName())
                && (info.permission == null || home.checkSelfPermission(info.permission)
                    == PackageManager.PERMISSION_GRANTED)
                && (info.applicationInfo.flags & android.content.pm.ApplicationInfo.FLAG_SUSPENDED) == 0;
    }

    static List<Entry> installed(PanelActivity home, int size) {
        List<Entry> result = new ArrayList<>();
        Set<String> represented = new HashSet<>();
        for (String key : MEDIA) result.add(new Entry(home, key, size));
        // Reuse the home identity for installed clients, without adding web shortcuts.
        for (int id : home.availableMediaTiles()) {
            for (Intent launch : home.nativeAppLaunchIntents(id)) {
                if (launch.getComponent() == null ||
                        !launchable(home, launch.resolveActivityInfo(home.getPackageManager(), 0))) continue;
                if (represented.add(launch.getComponent().getPackageName()))
                    result.add(new Entry(home, QuickSlots.tile(id), size));
                break;
            }
        }
        // Some CT1105 images retain the web launcher and both legacy TV clients.
        // Prefer the same working Netflix entry as Home when it is available.
        if (represented.contains(GenieCommandPolicy.NETFLIX_PACKAGE)) {
            represented.add("org.ct1105.netflix.tv");
            represented.add("com.netflix.ninja");
            represented.add("com.netflix.bolt");
        }
        represented.add(GenieCommandPolicy.NETFLIX_PACKAGE);
        for (String category : new String[]{Intent.CATEGORY_LEANBACK_LAUNCHER, Intent.CATEGORY_LAUNCHER}) {
            Intent query = new Intent(Intent.ACTION_MAIN).addCategory(category);
            for (ResolveInfo resultInfo : home.getPackageManager().queryIntentActivities(query, 0)) {
                ActivityInfo info = resultInfo.activityInfo;
                if (launchable(home, info) && represented.add(info.packageName)) {
                    result.add(new Entry(home, "pkg:" + info.packageName, size));
                }
            }
        }
        Collator order = Collator.getInstance(Locale.KOREAN);
        Collections.sort(result, (a, b) -> {
            int byName = order.compare(a.title, b.title);
            return byName != 0 ? byName : a.key.compareTo(b.key);
        });
        return result;
    }

    private static Drawable mediaIcon(HomePlatform home, String key, int size) {
        Bitmap image = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(image);
        c.scale(size / 64f, size / 64f);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        boolean video = key.equals("video"), music = key.equals("music");
        int top = video ? 0xFF8DAFFF : music ? 0xFFFF9273 : 0xFF4FDBB7;
        int bottom = video ? 0xFF5640D7 : music ? 0xFFDE2867 : 0xFF0787A7;
        p.setShader(new LinearGradient(5, 0, 53, 64, top, bottom, Shader.TileMode.CLAMP));
        Path plate = new Path();
        plate.moveTo(32, 0);
        plate.cubicTo(57, 0, 64, 7, 64, 32);
        plate.cubicTo(64, 57, 57, 64, 32, 64);
        plate.cubicTo(7, 64, 0, 57, 0, 32);
        plate.cubicTo(0, 7, 7, 0, 32, 0);
        c.drawPath(plate, p);
        p.setShader(null);
        p.setColor(Color.WHITE);
        Path path = new Path();
        if (video) {
            path.moveTo(23, 17);
            path.quadTo(23, 14, 26, 16);
            path.lineTo(49, 30);
            path.quadTo(52, 32, 49, 34);
            path.lineTo(26, 48);
            path.quadTo(23, 50, 23, 47);
            path.close();
        } else if (music) {
            c.drawOval(13, 40, 29, 53, p);
            c.drawOval(36, 35, 52, 48, p);
            path.moveTo(24, 47);
            path.lineTo(24, 17);
            path.lineTo(52, 11);
            path.lineTo(52, 42);
            path.lineTo(47, 42);
            path.lineTo(47, 21);
            path.lineTo(29, 25);
            path.lineTo(29, 47);
            path.close();
        } else {
            p.setStrokeWidth(3.5f);
            p.setStyle(Paint.Style.STROKE);
            c.drawRoundRect(12, 14, 52, 50, 5, 5, p);
            p.setStyle(Paint.Style.FILL);
            c.drawCircle(23, 25, 4, p);
            path.moveTo(14, 44);
            path.lineTo(25, 33);
            path.lineTo(31, 39);
            path.lineTo(42, 26);
            path.lineTo(51, 36);
            path.lineTo(51, 48);
            path.lineTo(14, 48);
            path.close();
        }
        c.drawPath(path, p);
        return new BitmapDrawable(home.getResources(), image);
    }

    private AppCatalog() {}
}
