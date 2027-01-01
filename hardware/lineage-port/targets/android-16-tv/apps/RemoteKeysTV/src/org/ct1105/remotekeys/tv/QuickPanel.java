package org.ct1105.remotekeys.tv;

import static org.ct1105.remotekeys.tv.QuickPolicy.*;

import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.media.AudioManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.net.wifi.SupplicantState;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.SystemClock;
import android.os.UserManager;
import android.provider.Settings;
import android.util.Log;
import android.util.SparseLongArray;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.WindowManager;
import android.view.animation.DecelerateInterpolator;

import java.util.concurrent.CompletableFuture;

/** A non-focusable accessibility window. The underlying media app keeps its task and focus. */
final class QuickPanel {
    private static final int STREAM = AudioManager.STREAM_MUSIC;
    private static final String HOME = RemoteKeysService.HOME;
    private static final Uri PREVIEW = Uri.parse("content://" + HOME + ".settingspreview");
    private static final String SOUND_MODE = "SOUND_MODE", PICTURE_MODE = "PICTURE_MODE";
    private final RemoteKeysService service;
    private final WindowManager windows;
    private final AudioManager audio;
    private final Handler main;
    private final QuickPolicy policy = new QuickPolicy();
    private final SparseLongArray consumed = new SparseLongArray();
    private final Runnable dismiss = this::hide;
    private final Runnable tick = this::update;
    private QuickSurface view;
    private long lastStep;

    QuickPanel(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
        windows = service.getSystemService(WindowManager.class);
        audio = service.getSystemService(AudioManager.class);
    }

    boolean visible() { return view != null; }

    void show() {
        if (view != null) return;
        try {
            policy.reset();
            Rect area = service.panelArea();
            WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                    area.width(), area.height(),
                    WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                            | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                            | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                    PixelFormat.TRANSLUCENT);
            lp.setFitInsetsTypes(0);
            lp.gravity = Gravity.TOP | Gravity.LEFT;
            lp.x = area.left;
            lp.y = area.top;
            lp.windowAnimations = 0;
            lp.setTitle("RemoteKeysQuickPanel");
            view = new QuickSurface(service, policy);
            update();
            if (view == null) return;
            windows.addView(view, lp);
            view.setTranslationY(lp.height * .045f);
            view.animate().translationY(0f).setDuration(185).setInterpolator(new DecelerateInterpolator()).start();
            readModes(view);
            keepOpen();
        } catch (RuntimeException unavailable) {
            Log.w("RemoteKeysTV", "Cannot show quick panel", unavailable);
            hide();
        }
    }

    void hide() {
        main.removeCallbacks(dismiss);
        main.removeCallbacks(tick);
        QuickSurface old = view;
        view = null;
        if (old == null) return;
        old.animate().cancel();
        try {
            windows.removeViewImmediate(old);
        } catch (IllegalArgumentException detached) {
            // The service may be shutting down.
        }
    }

    void volumeChanged() {
        if (view != null) {
            keepOpen();
            update();
        }
    }

    private void keepOpen() {
        main.removeCallbacks(dismiss);
        main.postDelayed(dismiss, 45000);
    }

    private void update() {
        main.removeCallbacks(tick);
        if (view == null) return;
        if (!service.isUnlocked()) { hide(); return; }
        try {
            int pwm = Settings.System.getInt(service.getContentResolver(), Settings.System.SCREEN_BRIGHTNESS, 204);
            view.brightness = QuickPolicy.percent(pwm);
            view.volume = audio.getStreamVolume(STREAM);
            view.maxVolume = Math.max(1, audio.getStreamMaxVolume(STREAM));
            view.muted = audio.isStreamMute(STREAM);
            updateWifi();
            view.bluetooth = bluetooth();
            view.invalidate();
            main.postDelayed(tick, 1800);
        } catch (RuntimeException unavailable) {
            Log.w("RemoteKeysTV", "Quick controls unavailable", unavailable);
            hide();
        }
    }

    @SuppressWarnings("deprecation")
    private void updateWifi() {
        view.rssi = 0;
        try {
            WifiManager wifi = service.getSystemService(WifiManager.class);
            if (wifi == null || !wifi.isWifiEnabled()) {
                view.wifi = wifi == null ? "사용 불가" : "꺼짐";
                return;
            }
            ConnectivityManager cm = service.getSystemService(ConnectivityManager.class);
            Network network = cm.getActiveNetwork();
            NetworkCapabilities caps = network == null ? null : cm.getNetworkCapabilities(network);
            boolean active = caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
            WifiInfo info = active && caps.getTransportInfo() instanceof WifiInfo
                    ? (WifiInfo) caps.getTransportInfo() : null;
            // The table TV may have Ethernet as its default route while Wi-Fi is associated.
            if (info == null) info = wifi.getConnectionInfo();
            boolean linked = info != null && info.getSupplicantState() == SupplicantState.COMPLETED;
            view.wifi = active || linked ? "연결됨" : "연결 안 됨";
            if (active || linked) {
                view.rssi = info == null ? 0 : info.getRssi();
                if (active && signalBars(view.rssi) == 0) view.rssi = caps.getSignalStrength();
            }
        } catch (RuntimeException unavailable) {
            view.wifi = "상태 확인 불가";
        }
    }

    private String bluetooth() {
        try {
            UserManager users = service.getSystemService(UserManager.class);
            if (users.hasUserRestriction(UserManager.DISALLOW_BLUETOOTH)) return "사용 제한";
            if (!service.getPackageManager().hasSystemFeature(PackageManager.FEATURE_BLUETOOTH)) return "사용 불가";
            return Settings.Global.getInt(service.getContentResolver(), "bluetooth_on", 0) == 1 ? "켜짐" : "꺼짐";
        } catch (RuntimeException unavailable) {
            return "상태 확인 불가";
        }
    }

    // Use the same read-only snapshots as TvSettings. A slow response must not update a reopened panel.
    private void readModes(QuickSurface target) {
        CompletableFuture.runAsync(() -> {
            String sound = selectedMode(SOUND_MODE, "음향 모드");
            String picture = selectedMode(PICTURE_MODE, "화질 모드");
            main.post(() -> {
                if (view != target) return;
                target.sound = sound;
                target.picture = picture;
                target.invalidate();
            });
        });
    }

    private String selectedMode(String action, String fallback) {
        try {
            Bundle result = service.getContentResolver().call(PREVIEW, "preview", action, null);
            if (result != null) {
                String[] labels = result.getStringArray("labels");
                int selected = result.getInt("selected", -1);
                if (labels != null && selected >= 0 && selected < labels.length
                        && labels[selected] != null) return labels[selected];
            }
        } catch (RuntimeException unavailable) {
            // An older HomePanel can still provide the editor without the preview provider.
        }
        return fallback;
    }

    private void move(int key) {
        int step = key == KeyEvent.KEYCODE_DPAD_LEFT || key == KeyEvent.KEYCODE_DPAD_UP ? -1 : 1;
        if (key == KeyEvent.KEYCODE_DPAD_UP || key == KeyEvent.KEYCODE_DPAD_DOWN) {
            policy.vertical(step);
        } else if (policy.focus == BRIGHTNESS) {
            adjustBrightness(step);
        } else if (policy.focus == VOLUME) {
            adjustVolume(step);
        } else {
            policy.horizontal(step);
        }
    }

    private void adjustBrightness(int step) {
        int percent = Math.min(100, Math.max(10, view.brightness + 10 * step));
        if (percent == view.brightness) return;
        try {
            android.content.ContentResolver resolver = service.getContentResolver();
            if (Settings.System.canWrite(service)) {
                boolean manual = Settings.System.getInt(resolver, Settings.System.SCREEN_BRIGHTNESS_MODE, 0)
                        == Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL;
                if ((manual || Settings.System.putInt(resolver, Settings.System.SCREEN_BRIGHTNESS_MODE,
                        Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL))
                        && Settings.System.putInt(resolver, Settings.System.SCREEN_BRIGHTNESS, QuickPolicy.pwm(percent))) {
                    view.brightness = percent;
                    return;
                }
            }
        } catch (RuntimeException denied) {
            // Write access is an explicit user or platform grant.
        }
        view.feedback = "확인을 눌러 밝기 권한 설정 열기";
    }

    private void adjustVolume(int step) {
        try {
            if (!audio.isVolumeFixed() && audio.getMode() == AudioManager.MODE_NORMAL) {
                audio.adjustStreamVolume(STREAM, step > 0 ? AudioManager.ADJUST_RAISE : AudioManager.ADJUST_LOWER, 0);
                view.volume = audio.getStreamVolume(STREAM);
                view.muted = audio.isStreamMute(STREAM);
                return;
            }
        } catch (RuntimeException ignored) {}
        view.feedback = "현재 음량을 변경할 수 없습니다.";
    }

    private void accept() {
        switch (policy.focus) {
            case SETTINGS: service.openSettings(); break;
            case CLOSE: hide(); break;
            case WIFI:
            case BLUETOOTH:
                // Both rows are on the same page in the two-panel TV Settings overlay.
                open(new Intent(Settings.ACTION_WIFI_SETTINGS));
                break;
            case SOUND:
            case PICTURE:
                String action = policy.focus == SOUND ? SOUND_MODE : PICTURE_MODE;
                // Isolate the translucent editor from the singleTask launcher and the playing app.
                open(new Intent(HOME + ".action." + action)
                        .setClassName(HOME, HOME + ".HomeSettingsActivity")
                        .addFlags(Intent.FLAG_ACTIVITY_MULTIPLE_TASK | Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS));
                break;
            case BRIGHTNESS:
                if (!Settings.System.canWrite(service)) {
                    open(new Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS,
                            Uri.parse("package:" + service.getPackageName())));
                    break;
                }
                // The slider is live. OK returns to the content.
            case VOLUME: hide(); break;
        }
    }

    private void open(Intent intent) {
        hide();
        try {
            service.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP));
        } catch (RuntimeException unsupported) {
            service.openSettings();
        }
    }

    boolean key(KeyEvent event) {
        int key = event.getKeyCode();
        boolean first = event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0;
        if (!first && consumed.get(key, -1L) == event.getDownTime()) {
            if (event.getAction() == KeyEvent.ACTION_UP || event.isCanceled()) {
                consumed.delete(key);
                return true;
            }
            if (view == null) return true;
        }
        if (view == null) return false;
        boolean arrow = key == KeyEvent.KEYCODE_DPAD_UP || key == KeyEvent.KEYCODE_DPAD_DOWN
                || key == KeyEvent.KEYCODE_DPAD_LEFT || key == KeyEvent.KEYCODE_DPAD_RIGHT;
        boolean enter = key == KeyEvent.KEYCODE_DPAD_CENTER || key == KeyEvent.KEYCODE_ENTER
                || key == KeyEvent.KEYCODE_NUMPAD_ENTER;
        boolean back = key == KeyEvent.KEYCODE_BACK || key == KeyEvent.KEYCODE_ESCAPE
                || event.getScanCode() == RemotePolicy.EXIT;
        if (!arrow && !enter && !back) {
            if (first && event.getScanCode() != RemotePolicy.SETTINGS) hide();
            return false;
        }
        if (event.getAction() != KeyEvent.ACTION_DOWN || event.isCanceled()) return true;
        if (first) consumed.put(key, event.getDownTime());
        long now = SystemClock.uptimeMillis();
        if (!first && (!arrow || consumed.get(key, -1L) != event.getDownTime()
                || now - lastStep < 115 || now - event.getEventTime() > 120)) return true;
        if (!service.isUnlocked()) { hide(); return true; }
        lastStep = now;
        keepOpen();
        view.feedback = null;
        if (back) hide();
        else if (enter) accept();
        else move(key);
        if (view != null) view.invalidate();
        return true;
    }
}
