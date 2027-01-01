package org.ct1105.homepanel.tv;

import android.app.Activity;
import android.app.ActivityOptions;
import android.app.BroadcastOptions;
import android.graphics.Rect;
import android.os.Bundle;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageInfo;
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
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.UserManager;
import android.provider.Settings;
import android.view.KeyEvent;
import android.widget.ImageView;
import android.widget.Toast;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

abstract class HomePlatform extends Activity {
    private HomeVoice voice;

    @Override protected void onResume() {
        super.onResume();
        if (this instanceof HomeActivity) ((HomePanelApp) getApplication()).resumedHome = (HomeActivity) this;
    }

    @Override protected void onPause() {
        HomePanelApp app = (HomePanelApp) getApplication();
        if (app.resumedHome == this) app.resumedHome = null;
        dismissVoice();
        super.onPause();
    }

    final void showVoice() {
        if (voice == null && this instanceof HomeActivity) {
            ((HomeActivity) this).prepareVoice();
            voice = new HomeVoice((HomeActivity) this);
        }
    }

    final boolean voiceKey(KeyEvent event) { return voice != null && voice.key(event); }

    final boolean dismissVoice() {
        if (voice == null) return false;
        HomeVoice old = voice;
        voice = null;
        old.close();
        return true;
    }

    private final HdmiClient hdmi = new HdmiClient();
    final void hdmiPower(boolean idle) { hdmi.power(idle); }
    final void hdmiListen(Runnable standby, Runnable wake) { hdmi.listen(standby, wake); }
    final void hdmiStop() { hdmi.stop(); }
    final void hdmiShortcut(ImageView gear) {
        gear.setOnLongClickListener(view -> {
            startActivity(new Intent("org.ct1105.homepanel.tv.action.HDMI")
                    .setClass(this, HomeSettingsActivity.class));
            return true;
        });
    }
    final boolean hasIrRemote() { return true; }
    final void openIrRemote(PanelActivity host) { new IrSettings(host).show(); }

    static final boolean BRIGHTNESS_IN_HOME_MENU = false;

    final boolean openStockBrowserTile(int id) { return false; }
    final void bindHomeBackground(android.view.View root) { HomeWallpaper.bind(root); }
    final Intent appListIntent() { return new Intent(this, AppListActivity.class); }
    final Intent customIntent(String key) { return AppCatalog.intent(this, key); }
    final String customLabel(String key) { return AppCatalog.label(this, key); }
    final Drawable customIcon(String key, int size) { return AppCatalog.icon(this, key, size); }

    // LineageOS 23.2 reads the mode in ActivityOptions. Bounds alone only set the
    // restore rectangle on its default fullscreen display. Explicitly request
    // fullscreen too, so an existing freeform task can be opened in either mode.
    private static final String WINDOW_MODE = "android.activity.windowingMode";
    private static final int FULLSCREEN = 1, FREEFORM = 5;

    final boolean supportsPanelWindow() {
        if (Build.VERSION.SDK_INT < 34) return false;
        try {
            return getPackageManager().hasSystemFeature("android.software.freeform_window_management")
                    || Settings.Global.getInt(getContentResolver(), "enable_freeform_support", 0) == 1;
        } catch (SecurityException unavailable) {
            return false;
        }
    }

    final Bundle mediaOptions(ActivityOptions options, int[] bounds, String pkg) {
        Rect frame = bounds == null ? null : new Rect(bounds[0], bounds[1], bounds[2], bounds[3]);
        if (frame == null && (GenieCommandPolicy.NETFLIX_PACKAGE.equals(pkg)
                || QuickSlots.COUPANG_PACKAGE.equals(pkg))) {
            // Keep these mobile clients in a landscape multi-window task even
            // when expanded. Use the current display (LCD or HDMI), not a
            // fixed resolution. Its visible full-size mode has no panel chrome.
            Rect display = getWindowManager().getMaximumWindowMetrics().getBounds();
            if (display.width() > display.height()) frame = display;
        }
        if (frame != null) options.setLaunchBounds(frame);
        Bundle result = options.toBundle();
        result.putInt(WINDOW_MODE, frame == null ? FULLSCREEN : FREEFORM);
        return result;
    }

    private boolean windowAnnounced;

    final void announcePanelWindow(Intent target, int[] bounds, String title, ImageView logo) {
        String pkg = target.getComponent() == null ? target.getPackage() : target.getComponent().getPackageName();
        if (pkg == null) return;
        windowAnnounced = true;
        Intent event = new Intent().putExtra("app", pkg).putExtra("bounds", bounds).putExtra("title", title);
        // Send just the selected tile's artwork. The player package and service
        // brand can differ, and several services may share the same browser.
        if (logo.getWidth() > 0 && logo.getHeight() > 0) {
            int size = Math.min(logo.getWidth(), 96);
            Bitmap icon = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888);
            Canvas canvas = new Canvas(icon);
            canvas.scale((float) size / logo.getWidth(), (float) size / logo.getHeight());
            logo.draw(canvas);
            event.putExtra("icon", icon);
        }
        notifyRemote(event);
    }

    private static final String REMOTE_PACKAGE = "org.ct1105.remotekeys.tv";

    final boolean supportsQuickPanel() {
        if (Build.VERSION.SDK_INT < 34) return false;
        try {
            // RemoteKeysTV 1.12 was the first version to receive QUICK_PANEL.
            PackageInfo remote = getPackageManager().getPackageInfo(REMOTE_PACKAGE, 0);
            return remote.getLongVersionCode() >= 13 && remote.applicationInfo != null
                    && remote.applicationInfo.enabled;
        } catch (PackageManager.NameNotFoundException missing) {
            return false;
        }
    }

    final void quickPanelArea(int[] bounds, boolean open) {
        if (open || bounds != null) {
            String action = open ? "QUICK_PANEL" : "PANEL_BOUNDS";
            notifyRemote(new Intent("org.ct1105.homepanel.tv.action." + action).putExtra("bounds", bounds));
        }
    }

    private void notifyRemote(Intent event) {
        if (Build.VERSION.SDK_INT < 34) return;
        // Do not pass page URLs, extras or account data. The receiver verifies our package.
        if (event.getAction() == null) event.setAction("org.ct1105.homepanel.tv.action.APP_WINDOW");
        event.setPackage(REMOTE_PACKAGE)
                .addFlags(Intent.FLAG_RECEIVER_REGISTERED_ONLY | Intent.FLAG_RECEIVER_FOREGROUND);
        try {
            sendBroadcast(event, null, BroadcastOptions.makeBasic().setShareIdentityEnabled(true).toBundle());
        } catch (SecurityException ignored) {
            // Window decorations are optional. Do not attempt to open the app twice.
        }
    }

    private void clearPanelWindow() {
        if (!windowAnnounced) return;
        windowAnnounced = false;
        notifyRemote(new Intent());
    }

    @Override public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            clearPanelWindow();
            if (getApplication() instanceof HomePanelApp) {
                PqTuner pq = ((HomePanelApp) getApplication()).pqTuner();
                if (pq != null) pq.restoreIfDisconnected();
                SoundTuner sound = ((HomePanelApp) getApplication()).soundTuner();
                if (sound != null) sound.restoreIfDisconnected();
            }
        }
    }

    // Do not end the session in onStop: SmartTube temporarily covers Home
    // when its splash screen starts the browsing task. Focus return or a
    // different foreground package ends the session in the remote service.

    final Intent mobileNetflixIntent() {
        PackageManager pm = getPackageManager();
        String pkg = GenieCommandPolicy.NETFLIX_PACKAGE;
        try {
            Intent intent = pm.getLaunchIntentForPackage(pkg);
            if (intent == null || intent.getComponent() == null
                    || !pkg.equals(intent.getComponent().getPackageName())) return null;
            ActivityInfo info = intent.resolveActivityInfo(pm, 0);
            if (info == null || !info.enabled || !info.exported || !info.applicationInfo.enabled
                    || pm.isPackageSuspended(pkg)
                    || (info.permission != null && checkSelfPermission(info.permission)
                        != PackageManager.PERMISSION_GRANTED)) return null;
            return intent;
        } catch (PackageManager.NameNotFoundException | SecurityException unavailable) {
            return null;
        }
    }

    final int[] availableMediaTiles() {
        return GenieCommandPolicy.androidTvTileOrder(mobileNetflixIntent() != null);
    }

    private static volatile Boolean lastIdleState;
    private static final java.util.concurrent.ExecutorService IDLE_STATE_WRITER =
            java.util.concurrent.Executors.newSingleThreadExecutor(r -> {
                Thread t = new Thread(r, "HomeIdleState");
                t.setDaemon(true);
                return t;
            });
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
        // These broadcasts have no package: URI, unlike PACKAGE_ADDED and friends.
        IntentFilter availability = new IntentFilter(Intent.ACTION_USER_UNLOCKED);
        availability.addAction(Intent.ACTION_PACKAGES_SUSPENDED);
        availability.addAction(Intent.ACTION_PACKAGES_UNSUSPENDED);
        for (IntentFilter watched : new IntentFilter[]{filter, availability}) {
            if (Build.VERSION.SDK_INT >= 33) registerReceiver(receiver, watched, Context.RECEIVER_NOT_EXPORTED);
            else registerReceiver(receiver, watched);
        }
    }

    final SharedPreferences panelStoragePreferences() {
        Context deCtx = createDeviceProtectedStorageContext();
        UserManager um = getSystemService(UserManager.class);
        SharedPreferences dePrefs = deCtx.getSharedPreferences("HomeActivity", MODE_PRIVATE);
        if (um != null && um.isUserUnlocked() && !dePrefs.getBoolean("_ce_migrated", false)) {
            try {
                // Either the launcher or a Settings dialog can open the store first.
                SharedPreferences cePrefs = getSharedPreferences("HomeActivity", MODE_PRIVATE);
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

    final void recordIdlePowerState(final boolean idleActive) {
        Boolean prev = lastIdleState;
        if (prev != null && prev.booleanValue() == idleActive) {
            return;
        }
        lastIdleState = Boolean.valueOf(idleActive);
        final Context appCtx = getApplicationContext();
        IDLE_STATE_WRITER.execute(() -> {
            try {
                android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);
            } catch (RuntimeException ignored) {}
            try {
                java.io.File dir = appCtx.createDeviceProtectedStorageContext().getFilesDir();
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
        });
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

    interface MediaSessionListener {
        void onMediaSessionChanged(boolean visible, boolean playing, String displayLabel, String packageName);
    }

    private static final Handler MEDIA_MAIN_HANDLER = new Handler(Looper.getMainLooper());
    private static HomePlatform activeMediaTracker;

    private MediaSessionManager mediaSessionManager;
    private MediaSessionListener mediaSessionListener;
    private boolean mediaSessionsListenerRegistered;
    private MediaController trackedMediaController;
    private final List<MediaController> observedControllers = new ArrayList<>();
    private final List<MediaController.Callback> observedCallbacks = new ArrayList<>();
    private final MediaSessionManager.OnActiveSessionsChangedListener activeSessionsListener =
            this::onActiveControllersChanged;

    static void onMediaNoticeListenerConnected() {
        MEDIA_MAIN_HANDLER.post(() -> {
            HomePlatform tracker = activeMediaTracker;
            if (tracker != null && tracker.mediaSessionListener != null
                    && !tracker.isFinishing() && !tracker.isDestroyed()) {
                tracker.rebindAndRefreshMediaSessions();
            }
        });
    }

    final void startMediaSessionTracking(MediaSessionListener listener) {
        stopMediaSessionTracking();
        if (listener == null) return;
        mediaSessionListener = listener;
        activeMediaTracker = this;
        rebindAndRefreshMediaSessions();
    }

    final void stopMediaSessionTracking() {
        if (activeMediaTracker == this) {
            activeMediaTracker = null;
        }
        mediaSessionListener = null;
        trackedMediaController = null;
        unregisterActiveSessionsListenerOnly();
        clearObservedControllerCallbacks();
        mediaSessionManager = null;
    }

    @Override public boolean onKeyDown(int code, KeyEvent event) {
        // Older RemoteKeysTV versions only translate red/blue for streaming clients.
        if ((code == KeyEvent.KEYCODE_PROG_RED || code == KeyEvent.KEYCODE_PROG_BLUE)
                && trackedMediaController != null
                && getPackageName().equals(trackedMediaController.getPackageName())) {
            if (event.getRepeatCount() == 0) {
                if (code == KeyEvent.KEYCODE_PROG_RED) skipTrackedMediaPrevious();
                else skipTrackedMediaNext();
            }
            return true;
        }
        return super.onKeyDown(code, event);
    }

    final boolean toggleTrackedMediaPlayPause() {
        MediaController ctrl = trackedMediaController;
        if (ctrl == null) return false;
        try {
            PlaybackState ps = ctrl.getPlaybackState();
            if (ps == null) return false;
            int state = ps.getState();
            if (state == GenieCommandPolicy.PLAYBACK_STATE_NONE
                    || state == GenieCommandPolicy.PLAYBACK_STATE_STOPPED
                    || state == GenieCommandPolicy.PLAYBACK_STATE_ERROR) {
                return false;
            }
            MediaController.TransportControls controls = ctrl.getTransportControls();
            if (controls == null) return false;
            if (GenieCommandPolicy.isMediaActivelyPlayingState(state)) {
                controls.pause();
            } else {
                controls.play();
            }
            return true;
        } catch (RuntimeException ignored) {
            return false;
        }
    }

    final boolean skipTrackedMediaPrevious() {
        MediaController ctrl = trackedMediaController;
        if (ctrl == null) return false;
        try {
            PlaybackState ps = ctrl.getPlaybackState();
            if (ps == null) return false;
            int state = ps.getState();
            if (state == GenieCommandPolicy.PLAYBACK_STATE_NONE
                    || state == GenieCommandPolicy.PLAYBACK_STATE_STOPPED
                    || state == GenieCommandPolicy.PLAYBACK_STATE_ERROR) {
                return false;
            }
            MediaController.TransportControls controls = ctrl.getTransportControls();
            if (controls == null) return false;
            if (ps.getPosition() > 3000L) {
                controls.seekTo(0L);
            }
            controls.skipToPrevious();
            return true;
        } catch (RuntimeException ignored) {
            return false;
        }
    }

    final boolean skipTrackedMediaNext() {
        MediaController ctrl = trackedMediaController;
        if (ctrl == null) return false;
        try {
            PlaybackState ps = ctrl.getPlaybackState();
            if (ps == null) return false;
            int state = ps.getState();
            if (state == GenieCommandPolicy.PLAYBACK_STATE_NONE
                    || state == GenieCommandPolicy.PLAYBACK_STATE_STOPPED
                    || state == GenieCommandPolicy.PLAYBACK_STATE_ERROR) {
                return false;
            }
            MediaController.TransportControls controls = ctrl.getTransportControls();
            if (controls == null) return false;
            controls.skipToNext();
            return true;
        } catch (RuntimeException ignored) {
            return false;
        }
    }

    private void unregisterActiveSessionsListenerOnly() {
        if (mediaSessionsListenerRegistered && mediaSessionManager != null) {
            try {
                mediaSessionManager.removeOnActiveSessionsChangedListener(activeSessionsListener);
            } catch (RuntimeException ignored) {
            }
        }
        mediaSessionsListenerRegistered = false;
    }

    private void clearObservedControllerCallbacks() {
        for (int i = 0; i < observedControllers.size(); i++) {
            try {
                observedControllers.get(i).unregisterCallback(observedCallbacks.get(i));
            } catch (RuntimeException ignored) {
            }
        }
        observedControllers.clear();
        observedCallbacks.clear();
    }

    private List<MediaController> queryActiveSessionsSafe(MediaSessionManager msm, ComponentName component) {
        if (msm == null) return Collections.emptyList();
        try {
            List<MediaController> list = msm.getActiveSessions(component);
            return list != null ? list : Collections.emptyList();
        } catch (SecurityException ignored) {
            try {
                List<MediaController> fallback = msm.getActiveSessions(null);
                return fallback != null ? fallback : Collections.emptyList();
            } catch (RuntimeException ignoredFallback) {
                return Collections.emptyList();
            }
        } catch (RuntimeException ignored) {
            return Collections.emptyList();
        }
    }

    private void rebindAndRefreshMediaSessions() {
        unregisterActiveSessionsListenerOnly();
        MediaSessionManager msm = getSystemService(MediaSessionManager.class);
        mediaSessionManager = msm;
        if (msm == null) {
            onActiveControllersChanged(Collections.emptyList());
            return;
        }
        ComponentName component = new ComponentName(this, MediaNoticeListener.class);
        boolean registered = false;
        try {
            msm.addOnActiveSessionsChangedListener(activeSessionsListener, component, MEDIA_MAIN_HANDLER);
            registered = true;
        } catch (SecurityException ignored) {
            try {
                msm.addOnActiveSessionsChangedListener(activeSessionsListener, null, MEDIA_MAIN_HANDLER);
                registered = true;
            } catch (RuntimeException ignoredFallback) {
            }
        } catch (RuntimeException ignored) {
        }
        mediaSessionsListenerRegistered = registered;
        onActiveControllersChanged(queryActiveSessionsSafe(msm, component));
    }

    private void refreshCurrentActiveSessions() {
        if (mediaSessionListener == null) return;
        MediaSessionManager msm = mediaSessionManager;
        if (msm == null) {
            onActiveControllersChanged(Collections.emptyList());
            return;
        }
        ComponentName component = new ComponentName(this, MediaNoticeListener.class);
        onActiveControllersChanged(queryActiveSessionsSafe(msm, component));
    }

    private void onActiveControllersChanged(List<MediaController> controllers) {
        clearObservedControllerCallbacks();
        if (controllers != null && mediaSessionListener != null) {
            for (int i = 0; i < controllers.size(); i++) {
                MediaController ctrl = controllers.get(i);
                if (ctrl == null) continue;
                MediaController.Callback cb = new MediaController.Callback() {
                    @Override
                    public void onPlaybackStateChanged(PlaybackState state) {
                        evaluateObservedControllers();
                    }

                    @Override
                    public void onMetadataChanged(MediaMetadata metadata) {
                        evaluateObservedControllers();
                    }

                    @Override
                    public void onSessionDestroyed() {
                        refreshCurrentActiveSessions();
                    }
                };
                try {
                    ctrl.registerCallback(cb, MEDIA_MAIN_HANDLER);
                    observedControllers.add(ctrl);
                    observedCallbacks.add(cb);
                } catch (RuntimeException ignored) {
                }
            }
        }
        evaluateObservedControllers();
    }

    private static String firstNonBlankMetadata(MediaMetadata meta, String... keys) {
        if (meta == null) return "";
        for (String key : keys) {
            CharSequence value = meta.getText(key);
            if (value != null) {
                String cleaned = GenieCommandPolicy.cleanMediaText(value.toString());
                if (!cleaned.isEmpty()) return cleaned;
            }
        }
        return "";
    }

    private void evaluateObservedControllers() {
        MediaSessionListener listener = mediaSessionListener;
        if (listener == null) return;

        MediaController bestController = null;
        int bestScore = -1;
        boolean bestPlaying = false;
        String bestLabel = "";
        String bestPkg = "";

        for (int i = 0; i < observedControllers.size(); i++) {
            MediaController ctrl = observedControllers.get(i);
            String pkg = "";
            PlaybackState ps;
            MediaMetadata meta;
            try {
                String rawPkg = ctrl.getPackageName();
                if (rawPkg != null) pkg = rawPkg;
                ps = ctrl.getPlaybackState();
                meta = ctrl.getMetadata();
            } catch (RuntimeException ignored) {
                continue;
            }
            int state = ps != null ? ps.getState() : GenieCommandPolicy.PLAYBACK_STATE_NONE;
            String title = firstNonBlankMetadata(meta,
                    MediaMetadata.METADATA_KEY_TITLE,
                    MediaMetadata.METADATA_KEY_DISPLAY_TITLE);
            String artist = firstNonBlankMetadata(meta,
                    MediaMetadata.METADATA_KEY_ARTIST,
                    MediaMetadata.METADATA_KEY_ALBUM_ARTIST,
                    MediaMetadata.METADATA_KEY_DISPLAY_SUBTITLE);
            String label = GenieCommandPolicy.formatNowPlayingLabel(title, artist);
            int score = GenieCommandPolicy.scoreMediaSessionCandidate(pkg, state, label);
            if (score > bestScore) {
                bestScore = score;
                bestController = ctrl;
                bestPlaying = GenieCommandPolicy.isMediaActivelyPlayingState(state);
                bestLabel = label;
                bestPkg = pkg;
            }
        }

        trackedMediaController = bestController;
        if (bestController != null && bestScore >= 0) {
            listener.onMediaSessionChanged(true, bestPlaying, bestLabel, bestPkg);
        } else {
            listener.onMediaSessionChanged(false, false, "", "");
        }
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
