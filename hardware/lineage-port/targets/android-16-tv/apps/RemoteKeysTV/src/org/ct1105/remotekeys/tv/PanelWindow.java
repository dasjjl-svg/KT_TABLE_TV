package org.ct1105.remotekeys.tv;

import android.accessibilityservice.AccessibilityService;
import android.app.ActivityManager;
import android.app.ActivityManager.RunningTaskInfo;
import android.app.ActivityOptions;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.Drawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.view.KeyEvent;

import java.util.List;

/** Decorations for the foreground window requested by HomePanelTV. Never inspects app contents. */
final class PanelWindow extends BroadcastReceiver {
    private static final String ACTION = "org.ct1105.homepanel.tv.action.APP_WINDOW";
    private static final String HOME = "org.ct1105.homepanel.tv";
    private static final String TAG = "RemoteKeysTV";
    private final RemoteKeysService service;
    private final Handler main;
    private final WindowChrome chrome;
    private final Runnable checkWindow = this::refresh;
    private final Runnable resetSelection = () -> select(-1);
    private int selection = -1;
    private long consumedDown = -1;
    private long launchDeadline;
    private Rect bounds;
    private String app, title;
    private Drawable icon;
    private int task = -1;
    private int attemptedTask = -1;
    private long verifyUntil;

    PanelWindow(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
        chrome = new WindowChrome(service, this::expand, this::close);
        service.registerReceiver(this, new IntentFilter(ACTION), Context.RECEIVER_EXPORTED);
    }

    void release() {
        hide();
        service.unregisterReceiver(this);
    }

    @Override public void onReceive(Context context, Intent intent) {
        if (!HOME.equals(getSentFromPackage()) || !ACTION.equals(intent.getAction())) return;
        hide();
        int[] r = intent.getIntArrayExtra("bounds");
        if (r == null || r.length != 4) return;
        bounds = new Rect(r[0], r[1], r[2], r[3]);
        service.rememberArea(r);
        app = intent.getStringExtra("app");
        title = intent.getStringExtra("title");
        if (app == null || title == null || bounds.isEmpty()) return;
        Bitmap artwork = intent.getParcelableExtra("icon", Bitmap.class);
        if (artwork != null) {
            icon = new BitmapDrawable(service.getResources(), artwork);
        } else {
            // Compatibility with older HomePanelTV builds.
            try {
                icon = service.getPackageManager().getApplicationIcon(app);
            } catch (PackageManager.NameNotFoundException ignored) {}
        }
        launchDeadline = SystemClock.uptimeMillis() + 3000;
        refresh();
    }

    // These platform APIs are part of the system image, not the public SDK
    // stubs used by the standalone builder. Read only the current task's metadata.
    @SuppressWarnings("deprecation")
    private RunningTaskInfo current(boolean allowHandoff) throws ReflectiveOperationException {
        List<RunningTaskInfo> tasks = service.getSystemService(ActivityManager.class).getRunningTasks(1);
        if (tasks.isEmpty()) return null;
        RunningTaskInfo top = tasks.get(0);
        if (top.topActivity == null || top.baseActivity == null
                || !app.equals(top.topActivity.getPackageName())) return null;
        Object config = top.getClass().getField("configuration").get(top);
        Object win = config.getClass().getField("windowConfiguration").get(config);
        int display = top.getClass().getField("displayId").getInt(top);
        int type = (Integer) win.getClass().getMethod("getActivityType").invoke(win);
        int mode = (Integer) win.getClass().getMethod("getWindowingMode").invoke(win);
        if (!RemotePolicy.canFit(app, top.baseActivity.getPackageName(), top.topActivity.getPackageName(),
                display, type, mode)) return null;
        if (mode == 5 && bounds.equals(win.getClass().getMethod("getBounds").invoke(win))) {
            return allowHandoff || task == top.taskId ? top : null;
        }
        // A singleInstance child may not inherit its caller's launch bounds.
        // Only correct a new task, once, and confirm its geometry before showing controls.
        if (allowHandoff && top.taskId != task && top.taskId != attemptedTask
                && service.checkSelfPermission("android.permission.MANAGE_ACTIVITY_TASKS")
                        == PackageManager.PERMISSION_GRANTED) {
            attemptedTask = top.taskId;
            resize(top, bounds);
            verifyUntil = SystemClock.uptimeMillis() + 1200;
        }
        return null;
    }

    private static void resize(RunningTaskInfo top, Rect area) throws ReflectiveOperationException {
        Class<?> tokenType = Class.forName("android.window.WindowContainerToken");
        Object token = top.getClass().getField("token").get(top);
        if (token == null) return;
        Class<?> changeType = Class.forName("android.window.WindowContainerTransaction");
        Object change = changeType.getConstructor().newInstance();
        changeType.getMethod("setWindowingMode", tokenType, int.class)
                .invoke(change, token, area == null ? 1 : 5);
        changeType.getMethod("setBounds", tokenType, Rect.class)
                .invoke(change, token, area == null ? new Rect() : area);
        Class<?> organizer = Class.forName("android.window.WindowOrganizer");
        organizer.getMethod("applyTransaction", changeType)
                .invoke(organizer.getConstructor().newInstance(), change);
    }

    private boolean active() {
        if (task == -1) return false;
        try {
            if (current(false) != null) return true;
        } catch (ReflectiveOperationException | RuntimeException ignored) {}
        hide();
        return false;
    }

    private void refresh() {
        try {
            RunningTaskInfo top = current(true);
            if (top == null) {
                if (SystemClock.uptimeMillis() < Math.max(launchDeadline, verifyUntil)) {
                    if (task != -1) {
                        select(-1);
                        chrome.hide();
                        task = -1;
                    }
                    main.postDelayed(checkWindow, 100);
                } else {
                    hide();
                }
                return;
            }
            if (task != top.taskId) {
                select(-1);
                task = top.taskId;
                attemptedTask = -1;
                verifyUntil = 0;
                int barHeight = Math.round(28 * service.getResources().getDisplayMetrics().density);
                chrome.show(bounds, bounds.top - barHeight, title, icon);
            }
            // Watch the splash-to-content transition closely, then check at a lower rate.
            main.postDelayed(checkWindow, SystemClock.uptimeMillis() < launchDeadline ? 125 : 650);
        } catch (ReflectiveOperationException | RuntimeException failure) {
            Log.w(TAG, "Cannot show panel controls", failure);
            hide();
        }
    }

    void hide() {
        main.removeCallbacks(checkWindow);
        main.removeCallbacks(resetSelection);
        selection = -1;
        task = attemptedTask = -1;
        launchDeadline = verifyUntil = 0;
        icon = null;
        chrome.hide();
    }

    private void select(int which) {
        main.removeCallbacks(resetSelection);
        selection = which;
        chrome.select(which);
        if (which >= 0) main.postDelayed(resetSelection, 5000);
    }

    void clearSelection() {
        if (selection >= 0) select(-1);
    }

    boolean focusClose(String pkg, int taskId) {
        if (task != taskId || !pkg.equals(app) || !active()) return false;
        select(1);
        return true;
    }

    boolean key(KeyEvent event) {
        if (event.getDownTime() == consumedDown) {
            if (event.getAction() == KeyEvent.ACTION_UP) consumedDown = -1;
            return true;
        }
        if (selection < 0 || event.getAction() != KeyEvent.ACTION_DOWN
                || event.getRepeatCount() != 0 || event.isCanceled() || !active()) return false;
        switch (event.getKeyCode()) {
            case KeyEvent.KEYCODE_DPAD_LEFT: select(0); break;
            case KeyEvent.KEYCODE_DPAD_RIGHT: select(1); break;
            case KeyEvent.KEYCODE_DPAD_UP:
            case KeyEvent.KEYCODE_DPAD_DOWN:
            case KeyEvent.KEYCODE_BACK: select(-1); break;
            case KeyEvent.KEYCODE_DPAD_CENTER:
            case KeyEvent.KEYCODE_ENTER:
            case KeyEvent.KEYCODE_NUMPAD_ENTER:
                if (selection == 0) expand(); else close();
                break;
            default: select(-1); return false;
        }
        consumedDown = event.getDownTime();
        return true;
    }

    private void expand() {
        if (!active()) return;
        try {
            if (service.checkSelfPermission("android.permission.MANAGE_ACTIVITY_TASKS")
                    == PackageManager.PERMISSION_GRANTED) {
                RunningTaskInfo top = current(false);
                if (top == null) { hide(); return; }
                resize(top, null);
                hide();
                return;
            }
            PackageManager pm = service.getPackageManager();
            Intent open = pm.getLeanbackLaunchIntentForPackage(app);
            if (open == null) open = pm.getLaunchIntentForPackage(app);
            if (open == null) { select(-1); return; }
            Bundle options = ActivityOptions.makeBasic().toBundle();
            options.putInt("android.activity.windowingMode", 1);
            service.startActivity(open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), options);
            select(-1);
            main.removeCallbacks(checkWindow);
            main.postDelayed(checkWindow, 150);
        } catch (ReflectiveOperationException | RuntimeException failure) {
            Log.w(TAG, "Could not expand app", failure);
            select(-1);
        }
    }

    private void close() {
        if (!active()) return;
        // Close the window without destroying a music session or unsaved tab.
        hide();
        service.performGlobalAction(AccessibilityService.GLOBAL_ACTION_HOME);
    }
}
