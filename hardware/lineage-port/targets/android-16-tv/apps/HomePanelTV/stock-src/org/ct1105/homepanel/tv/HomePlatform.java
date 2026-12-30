package org.ct1105.homepanel.tv;

import android.view.KeyEvent;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.Drawable;
import android.net.Uri;
import android.widget.ImageView;
import android.widget.Toast;

abstract class HomePlatform extends Activity {
    final void hdmiPower(boolean idle) {}
    final void hdmiListen(Runnable standby, Runnable wake) {}
    final void hdmiStop() {}
    final void hdmiShortcut(ImageView gear) {}
    final boolean hasIrRemote() { return false; }
    final void openIrRemote(PanelActivity host) {}

    // Stock Android 5.1 has no CT1105 Display & Sound integration.
    static final boolean BRIGHTNESS_IN_HOME_MENU = true;

    @Override protected void attachBaseContext(Context base) {
        Configuration display = new Configuration(base.getResources().getConfiguration());
        display.fontScale *= 1.25f;
        super.attachBaseContext(base.createConfigurationContext(display));
    }

    final boolean supportsPanelWindow() { return false; }

    final boolean supportsQuickPanel() { return false; }
    final void quickPanelArea(int[] bounds, boolean open) {}

    final void announcePanelWindow(Intent target, int[] bounds, String title, ImageView logo) {}

    final android.os.Bundle mediaOptions(android.app.ActivityOptions options, int[] bounds, String pkg) {
        return options.toBundle();
    }

    final boolean openStockBrowserTile(int id) {
        if (id != 0 && id != 1 && id != 4) return false;
        Uri url = Uri.parse(GenieCommandPolicy.TILE_FALLBACK_URLS[id]);
        Intent open = new Intent(Intent.ACTION_VIEW, url)
                .addCategory(Intent.CATEGORY_BROWSABLE)
                .setPackage("com.android.browser");
        try {
            startActivity(open);
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            new AlertDialog.Builder(this).setTitle("내장 브라우저")
                    .setMessage("Android 설정에서 브라우저 앱의 사용 여부를 확인해 주세요.")
                    .setPositiveButton(android.R.string.ok, null).show();
        }
        return true;
    }

    final Intent mobileNetflixIntent() { return null; }
    final void bindHomeBackground(android.view.View root) { root.setBackground(new PanelBackdrop(false)); }
    final Intent appListIntent() { return null; }
    final Intent customIntent(String key) { return null; }
    final String customLabel(String key) { return ""; }
    final Drawable customIcon(String key, int size) { return null; }
    final int[] availableMediaTiles() { return new int[]{0, 1, 4}; }

    final Drawable normalizeAppIconToRoundedSquare(Drawable src, int sizePx) {
        if (src == null || sizePx <= 0) return src;
        int dim = Math.max(48, sizePx);
        Bitmap raw = Bitmap.createBitmap(dim, dim, Bitmap.Config.ARGB_8888);
        src.setBounds(0, 0, dim, dim);
        src.draw(new Canvas(raw));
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

    final boolean voiceKey(KeyEvent event) { return false; }
    final boolean dismissVoice() { return false; }

    final void registerHomeBack(Runnable action) {}
    final void unregisterHomeBack() {}

    final void registerPackageEvents(BroadcastReceiver receiver, IntentFilter filter) {
        registerReceiver(receiver, filter);
    }

    final SharedPreferences panelStoragePreferences() {
        return getPreferences(MODE_PRIVATE);
    }

    final void recordIdlePowerState(boolean idleActive) {}

    final boolean handleMuteKey(int repeat) {
        return false;
    }

    private Toast volumeToast;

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
        return true;
    }

    final Intent buildManageWriteSettingsIntent() {
        return null;
    }

    interface MediaSessionListener {
        void onMediaSessionChanged(boolean visible, boolean playing, String displayLabel, String packageName);
    }

    final void startMediaSessionTracking(MediaSessionListener listener) {
        if (listener != null) {
            listener.onMediaSessionChanged(false, false, "", "");
        }
    }

    final void stopMediaSessionTracking() {}

    final boolean toggleTrackedMediaPlayPause() {
        return false;
    }

    final boolean skipTrackedMediaPrevious() {
        return false;
    }

    final boolean skipTrackedMediaNext() {
        return false;
    }
}
