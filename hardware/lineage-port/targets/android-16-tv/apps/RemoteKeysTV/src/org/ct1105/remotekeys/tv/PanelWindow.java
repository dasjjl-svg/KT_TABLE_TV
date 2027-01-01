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
    private static final String IME = "org.ct1105.input.tv";
    private static final String IME_WINDOW = IME + ".action.WINDOW_VISIBILITY";
    private static final String HOME = "org.ct1105.homepanel.tv";
    private static final String TAG = "RemoteKeysTV";
    private final RemoteKeysService service;
    private final Handler main;
    private final WindowChrome chrome;
    private final Runnable checkWindow = this::refresh;
    private final Runnable resetSelection = () -> select(-1);
    private int selection = -1;
    private boolean imeVisible;

    boolean keyboardOpen() { return imeVisible; }
    boolean selecting() { return selection >= 0; }
    private long consumedDown = -1;
    private long launchDeadline;
    private Rect bounds;
    private String app, title;
    private Drawable icon;
    private int task = -1;
    private int attemptedTask = -1;
    private long verifyUntil;
    private boolean expanding;

    PanelWindow(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
        chrome = new WindowChrome(service, this::expand, this::close);
        IntentFilter filter = new IntentFilter(ACTION);
        filter.addAction(IME_WINDOW);
        service.registerReceiver(this, filter, Context.RECEIVER_EXPORTED);
    }

    void release() {
        hide();
        service.unregisterReceiver(this);
    }

    @Override public void onReceive(Context context, Intent intent) {
        if (IME_WINDOW.equals(intent.getAction())) {
            if (IME.equals(getSentFromPackage()) && intent.hasExtra("visible")) {
                imeVisible = intent.getBooleanExtra("visible", false);
            }
            return;
        }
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
        if (expanding) return null;
        WindowState window = foreground();
        if (window == null) return null;
        RunningTaskInfo top = window.task;
        if (window.mode == 5 && bounds.equals(window.frame)) {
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

    private static final class WindowState {
        final RunningTaskInfo task;
        final int mode;
        final Rect frame;

        WindowState(RunningTaskInfo task, int mode, Rect frame) {
            this.task = task;
            this.mode = mode;
            this.frame = frame;
        }
    }

    @SuppressWarnings("deprecation")
    private WindowState foreground() throws ReflectiveOperationException {
        List<RunningTaskInfo> tasks = service.getSystemService(ActivityManager.class).getRunningTasks(1);
        return tasks.isEmpty() ? null : inspect(tasks.get(0), app);
    }

    private static WindowState inspect(RunningTaskInfo top, String app) throws ReflectiveOperationException {
        if (top.topActivity == null || top.baseActivity == null
                || !app.equals(top.topActivity.getPackageName())) return null;
        Object config = top.getClass().getField("configuration").get(top);
        Object win = config.getClass().getField("windowConfiguration").get(config);
        int display = top.getClass().getField("displayId").getInt(top);
        int type = (Integer) win.getClass().getMethod("getActivityType").invoke(win);
        int mode = (Integer) win.getClass().getMethod("getWindowingMode").invoke(win);
        if (!RemotePolicy.canFit(app, top.baseActivity.getPackageName(), top.topActivity.getPackageName(),
                display, type, mode)) return null;
        return new WindowState(top, mode, (Rect) win.getClass().getMethod("getBounds").invoke(win));
    }

    private static void resize(RunningTaskInfo top, Rect area) throws ReflectiveOperationException {
        Class<?> tokenType = Class.forName("android.window.WindowContainerToken");
        Object token = top.getClass().getField("token").get(top);
        if (token == null) throw new IllegalStateException("Missing task token");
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

    // A phone splash or a separate player task can disregard the launch bounds.
    // Apply only to the foreground mobile client, never to the display or other apps.
    boolean fitMobile(RunningTaskInfo top) {
        if (top == null || top.topActivity == null) return false;
        final String pkg = top.topActivity.getPackageName();
        if (!MobileNavigationPolicy.supported(pkg)) return false;
        if (expanding || service.checkSelfPermission("android.permission.MANAGE_ACTIVITY_TASKS")
                   != PackageManager.PERMISSION_GRANTED) return false;
        try {
            WindowState window = inspect(top, pkg);
            if (window == null) return false;
            Rect actual = window.frame;
            Rect screen = screen();
            if (!MobileNavigationPolicy.correctBounds(window.mode, actual.width(), actual.height(),
                    screen.width(), screen.height())) return false;
            boolean mini = pkg.equals(app) && bounds != null && screen.contains(bounds)
                    && (task == top.taskId || SystemClock.uptimeMillis() < launchDeadline);
            resize(top, mini ? bounds : screen);
            return true;
        } catch (ReflectiveOperationException | RuntimeException ignored) {
            return false;
        }
    }

    private Rect screen() {
        return service.getSystemService(android.view.WindowManager.class)
                .getMaximumWindowMetrics().getBounds();
    }

    // A full-display mobile task may also be freeform. Require the exact task
    // and rectangle announced by Home. Never resize or dismiss a window on a key.
    @SuppressWarnings("deprecation")
    String mediaOwner() {
        try {
            if (task != -1 && current(false) != null && !bounds.equals(screen())) return app;
            // Home's USB viewer is an internal activity, without APP_WINDOW.
            // Only its dedicated local video session may handle transport keys.
            List<RunningTaskInfo> tasks = service.getSystemService(ActivityManager.class).getRunningTasks(1);
            if (tasks.isEmpty()) return null;
            RunningTaskInfo top = tasks.get(0);
            if (top.topActivity == null || top.getClass().getField("displayId").getInt(top) != 0)
                return null;
            String owner = top.topActivity.getPackageName();
            if (HOME.equals(owner))
                return (HOME + ".UsbMediaActivity").equals(top.topActivity.getClassName()) ? HOME : null;
            // The service can reconnect with the player already covering Home.
            // Recover only the exact 16:9 slot, without recreating the chrome.
            if (task != -1 || top.baseActivity == null || !owner.equals(top.baseActivity.getPackageName()))
                return null;
            Object config = top.getClass().getField("configuration").get(top);
            Object win = config.getClass().getField("windowConfiguration").get(config);
            if ((Integer) win.getClass().getMethod("getActivityType").invoke(win) != 1
                    || (Integer) win.getClass().getMethod("getWindowingMode").invoke(win) != 5)
                return null;
            Rect slot = service.panelArea();
            if (!slot.equals(screen()) && slot.equals(win.getClass().getMethod("getBounds").invoke(win)))
                return owner;
        } catch (ReflectiveOperationException | RuntimeException ignored) {}
        return null;
    }

    private boolean active() {
        if (task == -1 || expanding) return false;
        try {
            if (current(false) != null) return true;
        } catch (ReflectiveOperationException | RuntimeException ignored) {}
        hide();
        return false;
    }

    private void refresh() {
        try {
            if (expanding) {
                finishExpansion();
                return;
            }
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
        expanding = false;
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
                // A direct mode change resizes the activity but can leave the video
                // clipped at the old position. While the task is still freeform,
                // ask ActivityTaskManager to coordinate the surface resize with Shell.
                Class<?> manager = Class.forName("android.app.ActivityTaskManager");
                manager.getMethod("resizeTask", int.class, Rect.class)
                        .invoke(manager.getMethod("getInstance").invoke(null), top.taskId, screen());
                expanding = true;
                select(-1);
                chrome.hide();
                verifyUntil = SystemClock.uptimeMillis() + 1200;
                main.removeCallbacks(checkWindow);
                main.postDelayed(checkWindow, 100);
                return;
            }
            PackageManager pm = service.getPackageManager();
            Intent open = pm.getLeanbackLaunchIntentForPackage(app);
            if (open == null) open = pm.getLaunchIntentForPackage(app);
            if (open == null) { select(-1); return; }
            boolean mobile = MobileNavigationPolicy.supported(app);
            ActivityOptions launch = ActivityOptions.makeBasic();
            if (mobile) launch.setLaunchBounds(screen());
            Bundle options = launch.toBundle();
            options.putInt("android.activity.windowingMode", mobile ? 5 : 1);
            service.startActivity(open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), options);
            select(-1);
            main.removeCallbacks(checkWindow);
            main.postDelayed(checkWindow, 150);
        } catch (ReflectiveOperationException | RuntimeException failure) {
            Log.w(TAG, "Could not expand app", failure);
            select(-1);
        }
    }

    private void finishExpansion() throws ReflectiveOperationException {
        WindowState window = foreground();
        if (window == null || window.task.taskId != task || window.mode != 5) {
            hide();
        } else if (window.frame.equals(screen())) {
            // The surface already fills the display. Clear freeform overrides
            // without moving it again. Mobile clients need landscape freeform.
            if (!MobileNavigationPolicy.supported(app)) resize(window.task, null);
            hide();
        } else if (SystemClock.uptimeMillis() < verifyUntil) {
            main.postDelayed(checkWindow, 100);
        } else if (window.frame.equals(bounds)) {
            // A rejected resize must leave the original controls usable.
            expanding = false;
            task = -1;
            main.post(checkWindow);
        } else {
            hide();
        }
    }

    private void close() {
        if (!active()) return;
        // Close the window without destroying a music session or unsaved tab.
        hide();
        service.performGlobalAction(AccessibilityService.GLOBAL_ACTION_HOME);
    }
}
