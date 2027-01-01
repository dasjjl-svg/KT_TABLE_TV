package org.ct1105.remotekeys.tv;

import android.accessibilityservice.AccessibilityService;
import android.app.ActivityManager;
import android.app.KeyguardManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.drawable.GradientDrawable;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.widget.TextView;

import java.util.List;

/**
 * IR and cabinet shortcuts have separate device filters.
 */
public final class RemoteKeysService extends AccessibilityService {
    static final String HOME = "org.ct1105.homepanel.tv";
    private static final String TAG = "RemoteKeysTV";
    private final RemotePolicy policy = new RemotePolicy();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final CabinetKeys cabinet = new CabinetKeys(this, main);
    private final Runnable dismissHint = this::hideHint;
    private TextView hint;
    private int heldTrackKeys;
    private MusicFocusNavigator musicFocus;
    private PanelWindow panelWindow;
    private MobileNavigator mobile;
    private final MiniPlayerKeys playerKeys = new MiniPlayerKeys(this, main);
    private final LivePanel live = new LivePanel(this, main);
    private final MiniPlayback mini = new MiniPlayback(this, this::mediaOwner,
            key -> mobile != null && mobile.miniMedia(key),
            (pkg, command, event) -> live.handle(pkg, command) || playerKeys.handle(pkg, command, event));
    private VolumeKeys volume;
    private QuickPanel quick;
    private static final String QUICK_PANEL = HOME + ".action.QUICK_PANEL";
    private static final String PANEL_BOUNDS = HOME + ".action.PANEL_BOUNDS";
    private Rect panelBounds;
    private final BroadcastReceiver quickRequest = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (!HOME.equals(getSentFromPackage())) return;
            rememberArea(intent.getIntArrayExtra("bounds"));
            if (QUICK_PANEL.equals(intent.getAction())) showQuick();
        }
    };

    @Override protected void onServiceConnected() {
        super.onServiceConnected();
        if (panelWindow == null) panelWindow = new PanelWindow(this, main);
        if (volume == null) volume = new VolumeKeys(this, main);
        if (quick == null) {
            quick = new QuickPanel(this, main);
            IntentFilter filter = new IntentFilter(QUICK_PANEL);
            filter.addAction(PANEL_BOUNDS);
            registerReceiver(quickRequest, filter, Context.RECEIVER_EXPORTED);
        }
        if (musicFocus != null) musicFocus.clear();
        musicFocus = new MusicFocusNavigator(this);
        if (mobile != null) mobile.clear();
        mobile = new MobileNavigator(this, main);
        musicFocus.refreshSoon();
    }
    @Override public void onAccessibilityEvent(AccessibilityEvent event) {
        playerKeys.event(event);
        if (musicFocus != null) musicFocus.onEvent(event);
        if (mobile != null) mobile.event(event);
    }
    @Override public void onInterrupt() {
        cancelExit();
        cabinet.cancel();
        heldTrackKeys = 0;
        mini.clear();
        playerKeys.reset();
        live.clear();
        if (mobile != null) mobile.clear();
        if (quick != null) quick.hide();
        if (volume != null) volume.hide();
        if (panelWindow != null) panelWindow.hide();
        if (musicFocus != null) musicFocus.clear();
    }
    @Override public boolean onUnbind(Intent intent) {
        onInterrupt();
        if (quick != null) unregisterReceiver(quickRequest);
        quick = null;
        if (panelWindow != null) panelWindow.release();
        panelWindow = null;
        musicFocus = null;
        return super.onUnbind(intent);
    }
    @Override public void onDestroy() {
        onInterrupt();
        if (quick != null) unregisterReceiver(quickRequest);
        quick = null;
        if (panelWindow != null) panelWindow.release();
        panelWindow = null;
        musicFocus = null;
        super.onDestroy();
    }

    private void cancelExit() {
        policy.cancel();
        hideHint();
    }

    private void hideHint() {
        main.removeCallbacks(dismissHint);
        TextView view = hint;
        hint = null;
        if (view == null) return;
        try {
            getSystemService(WindowManager.class).removeViewImmediate(view);
        } catch (IllegalArgumentException alreadyDetached) {
            // Android can detach accessibility windows when the service unbinds.
        }
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void showHint(long eventTime, String message) {
        hideHint();
        // Background service toasts are suppressed on this TV. Use the bound
        // service's own window token. Never take focus or intercept touches.
        WindowManager.LayoutParams params = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
                PixelFormat.TRANSLUCENT);
        params.setTitle("RemoteKeysExitHint");
        params.gravity = Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
        params.y = dp(50);
        params.windowAnimations = 0;
        TextView label = new TextView(this);
        label.setText(message);
        label.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        label.setTextColor(0xffffffff);
        label.setGravity(Gravity.CENTER);
        label.setPadding(dp(22), dp(10), dp(22), dp(10));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xff191c24);
        bg.setCornerRadius(dp(25));
        bg.setStroke(dp(1), 0xff323948);
        label.setBackground(bg);
        getSystemService(WindowManager.class).addView(label, params);
        hint = label;
        main.postAtTime(dismissHint, eventTime + RemotePolicy.EXIT_WINDOW_MS);
    }

    void musicProgress(String text) {
        if (hint != null) hint.setText(text);
        else musicHint(text);
        main.removeCallbacks(dismissHint);
        main.postDelayed(dismissHint, 12500);
    }

    void musicHint(String text) {
        showStatus(text);
    }

    void showStatus(String text) {
        try {
            if (text == null) hideHint();
            else showHint(SystemClock.uptimeMillis(), text);
        } catch (RuntimeException unavailable) {
            Log.w(TAG, "Status hint unavailable");
        }
    }

    private void armHint(long eventTime) {
        try {
            showHint(eventTime, "X를 한 번 더 누르면 앱이 종료됩니다");
        } catch (RuntimeException unavailable) {
            // A display change must never turn a single X press into HOME.
            Log.w(TAG, "Exit hint unavailable", unavailable);
        }
    }

    // Decide on DOWN, then route repeats and UP the same way even if the player
    // enters BUFFERING. Do not wake a paused session or skip the foreground video.
    private boolean trackKey(KeyEvent event, int scan, boolean first) {
        final int bit = scan == RemotePolicy.PREVIOUS ? 1 : 2;
        if (!first || event.isCanceled()) {
            boolean consumed = (heldTrackKeys & bit) != 0;
            if (event.getAction() == KeyEvent.ACTION_UP || event.isCanceled()) heldTrackKeys &= ~bit;
            return consumed;
        }
        cancelExit();
        heldTrackKeys &= ~bit;
        if (!isUnlocked()) return false;
        try {
            MediaSessionManager sessions = getSystemService(MediaSessionManager.class);
            for (MediaController player : sessions.getActiveSessions(null)) {
                if (!RemotePolicy.isMusicApp(player.getPackageName())) continue;
                PlaybackState state = player.getPlaybackState();
                if (state == null || state.getState() != PlaybackState.STATE_PLAYING) continue;
                heldTrackKeys |= bit;
                long action = scan == RemotePolicy.PREVIOUS ? PlaybackState.ACTION_SKIP_TO_PREVIOUS
                        : PlaybackState.ACTION_SKIP_TO_NEXT;
                if ((state.getActions() & action) == 0) return true;
                MediaController.TransportControls controls = player.getTransportControls();
                if (scan == RemotePolicy.PREVIOUS) {
                    // Players may interpret Previous as restart after several seconds.
                    if ((state.getActions() & PlaybackState.ACTION_SEEK_TO) != 0
                            && state.getPosition() > 3000L) controls.seekTo(0L);
                    controls.skipToPrevious();
                } else {
                    controls.skipToNext();
                }
                return true;
            }
        } catch (RuntimeException unavailable) {
            Log.w(TAG, "Music shortcut unavailable", unavailable);
        }
        return (heldTrackKeys & bit) != 0;
    }

    void rememberArea(int[] coords) {
        if (coords == null || coords.length != 4) return;
        Rect rect = new Rect(coords[0], coords[1], coords[2], coords[3]);
        if (!rect.isEmpty() && (long) rect.width() * 9 == (long) rect.height() * 16) panelBounds = rect;
    }

    Rect panelArea() {
        Rect screen = getSystemService(WindowManager.class).getMaximumWindowMetrics().getBounds();
        if (panelBounds != null && screen.contains(panelBounds)) return new Rect(panelBounds);
        // The remote service can restart while Home is covered. Fit the same
        // 704 by 396 content slot in the TV's 960 by 540 reference layout.
        float scale = Math.min(screen.width() / 960f, screen.height() / 540f);
        int right = screen.right - Math.round(20 * scale);
        int bottom = screen.bottom - Math.round(13 * scale);
        int unit = Math.max(1, Math.round(44 * scale));
        return new Rect(right - 16 * unit, bottom - 9 * unit, right, bottom);
    }

    boolean refreshQuickVolume() {
        if (quick == null || !quick.visible()) return false;
        quick.volumeChanged();
        return true;
    }

    @SuppressWarnings("deprecation")
    private ActivityManager.RunningTaskInfo topTask() {
        List<ActivityManager.RunningTaskInfo> tasks = getSystemService(ActivityManager.class).getRunningTasks(1);
        return tasks.isEmpty() ? null : tasks.get(0);
    }

    private void showQuick() {
        if (quick == null || quick.visible() || !isUnlocked()) return;
        // HomeSettingsActivity shares the launcher's package. Check the foreground
        // component at key-down so returning home immediately restores the shortcut.
        ActivityManager.RunningTaskInfo top = topTask();
        if (top != null && top.topActivity != null && QuickPolicy.isSettingsScreen(
                top.topActivity.getPackageName(), top.topActivity.getClassName())) return;
        cancelExit();
        if (volume != null) volume.hide();
        if (musicFocus != null) musicFocus.clear();
        if (panelWindow != null) panelWindow.clearSelection();
        if (mobile != null) mobile.clear();
        quick.show();
    }

    void openSettings() {
        if (quick != null) quick.hide();
        try {
            startActivity(new Intent(Settings.ACTION_SETTINGS)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP));
        } catch (RuntimeException unavailable) {
            Log.w(TAG, "Settings unavailable", unavailable);
        }
    }

    private boolean settings(KeyEvent event, boolean first) {
        if (!isUnlocked() || quick == null) return event.isCanceled();
        // Act once per press, even when the overlay changes before key-up.
        switch (QuickPolicy.settingsPress(first, event.isCanceled(), quick.visible())) {
            case QuickPolicy.OPEN_PANEL: showQuick(); break;
            case QuickPolicy.OPEN_SETTINGS: openSettings(); break;
        }
        return true;
    }

    boolean keyboardOpen() { return panelWindow != null && panelWindow.keyboardOpen(); }

    String mediaOwner() {
        if (panelWindow == null || navigationBlocked() || keyboardOpen() || !isUnlocked()) return null;
        return panelWindow.mediaOwner();
    }

    boolean navigationBlocked() {
        return (quick != null && quick.visible()) || (panelWindow != null && panelWindow.selecting());
    }

    boolean fitMobile(ActivityManager.RunningTaskInfo task) {
        return panelWindow != null && panelWindow.fitMobile(task);
    }

    boolean isUnlocked() {
        return getSystemService(PowerManager.class).isInteractive()
                && !getSystemService(KeyguardManager.class).isKeyguardLocked();
    }

    void prepareCabinetKey() {
        cancelExit();
        if (quick != null) quick.hide();
        if (panelWindow != null) panelWindow.clearSelection();
        if (musicFocus != null) musicFocus.cancelShuffle();
    }

    @Override
    protected boolean onKeyEvent(KeyEvent event) {
        if (MiniPlayerKeys.translated(event)) return false;
        if (cabinet.key(event)) return true;
        final boolean first = event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0;
        final int scan = event.getScanCode();
        if (first) playerKeys.userPress(event);
        if (volume != null && volume.key(event)) return true;
        if (live.beforeKey(event, first)) return true;
        if (mini.key(event)) {
            if (first) {
                cancelExit();
                if (musicFocus != null) musicFocus.cancelShuffle();
            }
            return true;
        }
        if (scan == RemotePolicy.SETTINGS) {
            InputDevice source = event.getDevice();
            if (source != null && RemotePolicy.handles(source.getName(), scan)) {
                return settings(event, first);
            }
        }
        if (quick != null && quick.key(event)) return true;
        if (panelWindow != null && panelWindow.key(event)) {
            if (first) cancelExit();
            return true;
        }
        // An impatient second OK must not activate a button of the temporary
        // album menu. Other presses stop the sequence and keep their normal action.
        if (musicFocus != null && event.getKeyCode() == KeyEvent.KEYCODE_DPAD_CENTER
                && musicFocus.guardConfirmation(event)) return true;
        if (first && musicFocus != null) musicFocus.cancelShuffle();
        if (first && mobile != null && RemotePolicy.isShortcut(scan)) mobile.clear();
        if (!RemotePolicy.isShortcut(scan)) {
            if (first) cancelExit();
            if (mobile != null && mobile.key(event)) return true;
            if (musicFocus != null && MusicFocusNavigator.isNavigationKey(event.getKeyCode())) {
                InputDevice input = event.getDevice();
                if (input != null && "hix5hd2-ir".equals(input.getName())) {
                    return musicFocus.onKey(event);
                }
            }
            return false;
        }
        InputDevice device = event.getDevice();
        if (device == null || !RemotePolicy.handles(device.getName(), scan)) return false;
        if (RemotePolicy.isTrackKey(scan)) return trackKey(event, scan, first);
        if (first && musicFocus != null && scan != RemotePolicy.EXIT) musicFocus.clear();
        if (event.isCanceled()) {
            cancelExit();
            return true;
        }
        if (!first) return true;
        if (!isUnlocked()) {
            cancelExit();
            return false;
        }
        try {
            if (scan == RemotePolicy.TV_SCREEN) {
                cancelExit();
                // Deliver a fresh MAIN intent even with the launcher's dialog open.
                startActivity(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
                        .setClassName(HOME, HOME + ".HomeActivity")
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP
                                | Intent.FLAG_ACTIVITY_SINGLE_TOP));
            } else {
                exitPressed(event.getEventTime());
            }
        } catch (RuntimeException ex) {
            Log.w(TAG, "Remote shortcut unavailable", ex);
            cancelExit();
            performGlobalAction(GLOBAL_ACTION_HOME);
        }
        return true;
    }

    private void exitPressed(long time) {
        ActivityManager am = getSystemService(ActivityManager.class);
        ActivityManager.RunningTaskInfo top = topTask();
        String pkg = top == null || top.topActivity == null ? null : top.topActivity.getPackageName();
        if (pkg == null || top.baseActivity == null || !pkg.equals(top.baseActivity.getPackageName())
                || !mayClose(pkg)) {
            cancelExit();
            if (musicFocus != null) musicFocus.clear();
            performGlobalAction(GLOBAL_ACTION_HOME);
            return;
        }
        if (!policy.confirm(pkg, top.taskId, time)) {
            if (panelWindow == null || !panelWindow.focusClose(pkg, top.taskId)) armHint(time);
            return;
        }
        cancelExit();
        if (musicFocus != null) musicFocus.clear();
        // Never send BACK into a player. Switch to the launcher before tearing
        // down the video surface, and stop only the task owner confirmed above.
        performGlobalAction(GLOBAL_ACTION_HOME);
        try {
            // Platform API on this system image, absent from the standalone SDK stubs.
            ActivityManager.class.getMethod("forceStopPackage", String.class).invoke(am, pkg);
        } catch (ReflectiveOperationException | SecurityException failure) {
            Log.w(TAG, "App returned home but could not be stopped", failure);
        }
    }

    private boolean mayClose(String pkg) {
        if (HOME.equals(pkg) || getPackageName().equals(pkg)) return false;
        if ("org.ct1105.homebrowser.tv".equals(pkg) || "org.ct1105.netflix.tv".equals(pkg)
                || "com.android.tv.settings".equals(pkg)) return true;
        try {
            PackageManager pm = getPackageManager();
            ApplicationInfo info = pm.getApplicationInfo(pkg, 0);
            return (info.flags & ApplicationInfo.FLAG_SYSTEM) == 0
                    && (pm.getLeanbackLaunchIntentForPackage(pkg) != null
                        || pm.getLaunchIntentForPackage(pkg) != null);
        } catch (PackageManager.NameNotFoundException ignored) {
            return false;
        }
    }
}
