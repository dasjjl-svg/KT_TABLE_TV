package org.ct1105.homepanel.tv;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.drawable.AdaptiveIconDrawable;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.Drawable;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Build;
import android.os.UserManager;
import android.provider.Settings;
import android.widget.Toast;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;

abstract class HomePlatform extends Activity {
    static final boolean SHOW_LAUNCHER_TOOLS = true;
    final boolean openStockBrowserTile(int id) { return false; }

    /** Main screen 6 media tiles: 유튜브 (0), 라프텔 (2), 치지직 (6), SOOP (7), 유튜브 뮤직 (4), 인터넷 (5). */
    static final int[] MEDIA_TILES = {0, 2, 6, 7, 4, 5};
    private Runnable removeBackCallback;
    private Toast volumeToast;

    @Override
    protected void attachBaseContext(Context base) {
        if (base != null && base.getResources() != null) {
            Configuration config = new Configuration(base.getResources().getConfiguration());
            float clamped = Math.min(config.fontScale, 1.05f);
            if (config.fontScale != clamped) {
                config.fontScale = clamped;
                super.attachBaseContext(base.createConfigurationContext(config));
                return;
            }
        }
        super.attachBaseContext(base);
    }

    final void showVolumeToast(String text) {
        if (volumeToast != null) {
            volumeToast.cancel();
        }
        volumeToast = Toast.makeText(getApplicationContext(), text, Toast.LENGTH_SHORT);
        volumeToast.show();
    }

    final void cancelVolumeToast() {
        if (volumeToast != null) {
            volumeToast.cancel();
            volumeToast = null;
        }
    }

    final boolean canWriteSystemSettings() {
        return Settings.System.canWrite(this);
    }

    final Intent buildManageWriteSettingsIntent() {
        return new Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS,
                Uri.parse("package:" + getPackageName()));
    }

    final Drawable normalizeAppIconToRoundedSquare(Drawable src, int sizePx) {
        if (src == null || sizePx <= 0) return src;
        int dim = Math.max(48, sizePx);
        Bitmap raw = Bitmap.createBitmap(dim, dim, Bitmap.Config.ARGB_8888);
        Canvas rawCanvas = new Canvas(raw);
        if (src instanceof AdaptiveIconDrawable) {
            AdaptiveIconDrawable ad = (AdaptiveIconDrawable) src;
            int inset = Math.round(dim * 0.25f);
            Drawable bg = ad.getBackground();
            if (bg != null) {
                bg.setBounds(-inset, -inset, dim + inset, dim + inset);
                bg.draw(rawCanvas);
            }
            Drawable fg = ad.getForeground();
            if (fg != null) {
                fg.setBounds(-inset, -inset, dim + inset, dim + inset);
                fg.draw(rawCanvas);
            }
        } else {
            src.setBounds(0, 0, dim, dim);
            src.draw(rawCanvas);
        }
        Bitmap out = Bitmap.createBitmap(dim, dim, Bitmap.Config.ARGB_8888);
        Paint mask = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
        mask.setShader(new BitmapShader(raw, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP));
        float r = dim * 0.22f;
        new Canvas(out).drawRoundRect(new RectF(0f, 0f, dim, dim), r, r, mask);
        raw.recycle();
        return new BitmapDrawable(getResources(), out);
    }

    static String mediaLabel(int id) {
        return GenieCommandPolicy.TILE_LABELS[id];
    }

    final void registerHomeBack(Runnable action) {
        if (Build.VERSION.SDK_INT >= 33) removeBackCallback = Api33.registerBack(this, action);
    }

    final void unregisterHomeBack() {
        if (removeBackCallback != null) removeBackCallback.run();
    }

    final void registerPackageEvents(BroadcastReceiver receiver, IntentFilter filter) {
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(receiver, filter);
    }

    final boolean matchesSigningCertificate(String pkg, byte[] fingerprint) {
        return getPackageManager().hasSigningCertificate(pkg, fingerprint, PackageManager.CERT_INPUT_SHA256);
    }

    final SharedPreferences panelStoragePreferences() {
        Context deCtx = createDeviceProtectedStorageContext();
        UserManager um = getSystemService(UserManager.class);
        SharedPreferences dePrefs = deCtx.getSharedPreferences("HomeActivity", MODE_PRIVATE);
        if (um != null && um.isUserUnlocked() && !dePrefs.getBoolean("_ce_migrated", false)) {
            try {
                SharedPreferences cePrefs = getPreferences(MODE_PRIVATE);
                SharedPreferences.Editor ed = dePrefs.edit().putBoolean("_ce_migrated", true);
                String ceUrl = cePrefs.getString("panel_url", null);
                String ceTok = cePrefs.getString("panel_token", null);
                if (ceUrl != null && !dePrefs.contains("panel_url")) ed.putString("panel_url", ceUrl);
                if (ceTok != null && !dePrefs.contains("panel_token")) ed.putString("panel_token", ceTok);
                ed.apply();
            } catch (IllegalStateException ignored) {}
        }
        return dePrefs;
    }

    // HOME starts before user 0 is unlocked; until then package queries only list direct-boot-aware apps.
    final boolean userUnlocked() {
        UserManager um = getSystemService(UserManager.class);
        return um == null || um.isUserUnlocked();
    }

    final void recordIdlePowerState(boolean idleActive) {
        try {
            java.io.File dir = createDeviceProtectedStorageContext().getFilesDir();
            if (dir == null) return;
            java.io.File marker = new java.io.File(dir, "idle_power_state");
            if (idleActive) {
                if (!marker.exists()) {
                    try (java.io.FileOutputStream out = new java.io.FileOutputStream(marker)) {
                        out.write('1');
                    }
                    marker.setReadable(true, false);
                }
            } else if (marker.exists()) {
                marker.delete();
            }
        } catch (Exception ignored) {}
    }

    final boolean handleMuteKey(int repeat) {
        if (repeat == 0) {
            AudioManager audio = (AudioManager) getSystemService(AUDIO_SERVICE);
            if (audio == null) return false;
            audio.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_TOGGLE_MUTE, AudioManager.FLAG_SHOW_UI);
            showVolumeToast(audio.isStreamMute(AudioManager.STREAM_MUSIC) ? "음소거됨" : "음소거 해제됨");
        }
        return true;
    }

    private static final class Api33 {
        static Runnable registerBack(Activity activity, Runnable action) {
            OnBackInvokedCallback callback = action::run;
            OnBackInvokedDispatcher dispatcher = activity.getOnBackInvokedDispatcher();
            dispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, callback);
            return () -> dispatcher.unregisterOnBackInvokedCallback(callback);
        }
    }
}
