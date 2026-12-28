package org.ct1105.remotekeys.tv;

import android.app.ActivityManager;
import android.app.ActivityManager.RunningTaskInfo;
import android.hardware.input.InputManager;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.view.InputDevice;
import android.view.InputEvent;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import java.lang.reflect.Method;
import java.util.ArrayDeque;

import static android.view.KeyEvent.*;

/** Only the two TV players without a usable media session. No labels or video data. */
final class MiniPlayerKeys implements MiniPlayback.LocalPlayer {
    private static final String TAG = "MiniPlayerKeys";
    private static final String SOOP = "kr.co.afreecatv.atv";
    private static final String LAFTEL = "net.laftel.tvapp.gts";
    private static final String VOD = "ui.activity.vod.VodVideoActivity";
    private static final String EPISODE = LAFTEL + ".ui.player.PlayerActivity";
    // Give the last valid 900 ms focus event one more UI poll before dropping the key.
    private static final long OPEN_TIMEOUT_MS = 1000;
    private final RemoteKeysService service;
    private final Handler main;
    private final VodFocus vod;
    private final ArrayDeque<Integer> commands = new ArrayDeque<>();
    private final Runnable pump = this::step;
    private final Runnable restore = this::pauseIfNeeded;
    private String owner;
    private int task, window, uid;
    private long deadline;
    private boolean opening, movingFromChat;
    private Method inject;

    MiniPlayerKeys(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
        this.vod = new VodFocus(service, main);
    }

    void event(AccessibilityEvent event) { vod.event(event); }

    void reset() { cancel(); vod.reset(); }

    static boolean translated(KeyEvent event) {
        return event.getDeviceId() == KeyCharacterMap.VIRTUAL_KEYBOARD
                && event.getScanCode() == 0 && (event.getFlags() & FLAG_FALLBACK) != 0;
    }

    void cancel() {
        vod.cancel();
        main.removeCallbacks(pump);
        main.removeCallbacks(restore);
        commands.clear();
        opening = false;
        movingFromChat = false;
        owner = null;
    }

    void userPress(KeyEvent event) {
        if (owner == null) return;
        switch (event.getKeyCode()) {
            case KEYCODE_MEDIA_PLAY_PAUSE:
                if (!SOOP.equals(owner)) cancel();
                return;
            case KEYCODE_MEDIA_REWIND: case KEYCODE_MEDIA_FAST_FORWARD:
            case KEYCODE_MEDIA_PREVIOUS: case KEYCODE_MEDIA_NEXT:
            case KEYCODE_VOLUME_UP: case KEYCODE_VOLUME_DOWN: return;
            default:
                if (!RemotePolicy.isTrackKey(event.getScanCode())) cancel();
        }
    }

    // A pending key must not follow a task, popup, display, or window change.
    @SuppressWarnings("deprecation")
    private boolean player(String pkg, boolean start) {
        if (!pkg.equals(service.mediaOwner())) return false;
        ActivityManager am = service.getSystemService(ActivityManager.class);
        java.util.List<RunningTaskInfo> tasks = am.getRunningTasks(1);
        if (tasks.isEmpty()) return false;
        RunningTaskInfo top = tasks.get(0);
        if (top.topActivity == null || !pkg.equals(top.topActivity.getPackageName())
                || !(SOOP.equals(pkg) ? VOD : EPISODE).equals(top.topActivity.getClassName())) return false;
        if (start) {
            try {
                uid = service.getPackageManager().getApplicationInfo(pkg, 0).uid;
            } catch (android.content.pm.PackageManager.NameNotFoundException missing) {
                return false;
            }
            if (uid < 10000) return false;
            owner = pkg;
            task = top.taskId;
        }
        return pkg.equals(owner) && task == top.taskId;
    }

    private AccessibilityNodeInfo frame(String pkg, boolean start) {
        if (!player(pkg, start)) return null;
        service.clearCache();
        AccessibilityNodeInfo root = service.getRootInActiveWindow(0);
        if (root == null || !pkg.equals(root.getPackageName())) return null;
        if (start) window = root.getWindowId();
        return window == root.getWindowId() ? root : null;
    }

    private static AccessibilityNodeInfo button(AccessibilityNodeInfo root, String id) {
        for (AccessibilityNodeInfo node : root.findAccessibilityNodeInfosByViewId(LAFTEL + ":id/" + id)) {
            if (node.isVisibleToUser() && node.isEnabled() && !node.isEditable() && !node.isPassword()
                    && node.getWindowId() == root.getWindowId() && LAFTEL.equals(node.getPackageName()))
                return node;
        }
        return null;
    }

    @Override public boolean handle(String pkg, int command, KeyEvent original) {
        if (!SOOP.equals(pkg) && !LAFTEL.equals(pkg)) return false;
        if (LAFTEL.equals(pkg) && command == KEYCODE_MEDIA_PLAY_PAUSE) return false;
        try {
            if (!pkg.equals(owner)) cancel();
            if (SOOP.equals(pkg)) {
                boolean start = owner == null;
                if (!player(pkg, start)) { cancel(); return false; }
                if (start) {
                    window = vod.activeWindow();
                    if (window < 0) { cancel(); return false; }
                    deadline = SystemClock.uptimeMillis() + 1300;
                }
                if (commands.size() < 8) commands.addLast(command);
                if (!main.hasCallbacks(pump)) main.post(pump);
                return true;
            }
            AccessibilityNodeInfo root = frame(pkg, owner == null);
            if (root == null) {
                Log.d(TAG, "Player frame unavailable");
                cancel();
                return false;
            }
            // Laftel starts playing again on READY, even after a paused seek.
            if (main.hasCallbacks(restore) || button(root, "exo_play") != null) {
                deadline = SystemClock.uptimeMillis() + 4500;
                main.removeCallbacks(restore);
                main.postDelayed(restore, 55);
            } else {
                cancel();
            }
            if (original.getKeyCode() == command) return false;
            return send(command, 1);
        } catch (RuntimeException gone) {
            Log.w(TAG, "Player no longer available", gone);
            cancel();
            return false;
        }
    }

    private void pauseIfNeeded() {
        try {
            if (SystemClock.uptimeMillis() < deadline && LAFTEL.equals(owner)) {
                AccessibilityNodeInfo root = frame(LAFTEL, false);
                if (root != null) {
                    AccessibilityNodeInfo pause = button(root, "exo_pause");
                    if (pause != null) {
                        // This is a dedicated pause button, never a toggle.
                        if (!pause.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                            send(KEYCODE_MEDIA_PAUSE, 1);
                        }
                    }
                    // Check closely while buffering, then back off once settled.
                    // Allow the pause action to reach the player before checking it again.
                    long delay = deadline - SystemClock.uptimeMillis() > 3000 ? 65 : 140;
                    main.postDelayed(restore, pause != null ? 210 : delay);
                    return;
                }
            }
        } catch (RuntimeException gone) { /* player closed */ }
        cancel();
    }

    private void step() {
        try {
            if (!SOOP.equals(owner) || commands.isEmpty()) { cancel(); return; }
            if (SystemClock.uptimeMillis() >= deadline || !player(SOOP, false)
                    || window != vod.activeWindow()) {
                Log.d(TAG, "VOD window changed");
                cancel();
                return;
            }
            String id = vod.focused(window);
            if (id == null) {
                main.postDelayed(pump, 50);
                return;
            }
            boolean chatButton = (SOOP + ":id/iv_chat_icon").equals(id);
            if (chatButton && !movingFromChat) {
                // Down from the chat icon moves to the timeline without changing chat visibility.
                opening = movingFromChat = true;
                deadline = SystemClock.uptimeMillis() + OPEN_TIMEOUT_MS;
                vod.opening(window);
                if (!send(KEYCODE_DPAD_DOWN, 1)) { cancel(); return; }
                main.postDelayed(pump, 180);
                return;
            }
            if ((SOOP + ":id/main_container").equals(id) && !opening) {
                Log.d(TAG, "Opening VOD controls");
                // Open controls separately. A first OK on the video only reveals them.
                opening = true;
                deadline = SystemClock.uptimeMillis() + OPEN_TIMEOUT_MS;
                vod.opening(window);
                if (!send(KEYCODE_DPAD_UP, 1)) { cancel(); return; }
                main.postDelayed(pump, 235);
                return;
            }
            if (!(SOOP + ":id/seek_bar").equals(id)) {
                if (opening && SystemClock.uptimeMillis() < deadline
                        && (chatButton || (SOOP + ":id/main_container").equals(id))) {
                    main.postDelayed(pump, 65);
                    return;
                }
                Log.d(TAG, "VOD timeline not focused");
                cancel();
                return;
            }
            opening = false;
            movingFromChat = false;
            int key = commands.removeFirst();
            Log.d(TAG, "VOD timeline focused");
            boolean ok = key == KEYCODE_MEDIA_PLAY_PAUSE
                    ? send(KEYCODE_DPAD_CENTER, 1)
                    : send(key == KEYCODE_MEDIA_REWIND ? KEYCODE_DPAD_LEFT : KEYCODE_DPAD_RIGHT, 2);
            if (ok && !commands.isEmpty()) {
                deadline = SystemClock.uptimeMillis() + 1300;
                main.postDelayed(pump, 150);
            } else cancel();
        } catch (RuntimeException gone) {
            Log.w(TAG, "VOD controls unavailable", gone);
            cancel();
        }
    }

    // The platform API restricts delivery to the verified foreground UID. Never
    // fall back to an untargeted event. Do not block the accessibility key filter.
    private boolean send(int key, int downs) {
        long t = SystemClock.uptimeMillis();
        try {
            if (inject == null) inject = InputManager.class.getMethod("injectInputEvent",
                    InputEvent.class, int.class, int.class);
            InputManager im = service.getSystemService(InputManager.class);
            boolean pressed = false;
            boolean ok = true;
            try {
                for (int i = 0; i < downs; ++i) {
                    if (!put(im, t, key, ACTION_DOWN, i)) { ok = false; break; }
                    pressed = true;
                }
            } finally {
                if (pressed) ok &= put(im, t, key, ACTION_UP, 0);
            }
            return ok;
        } catch (ReflectiveOperationException | RuntimeException unavailable) {
            Log.w(TAG, "Targeted player key unavailable", unavailable);
            return false;
        }
    }

    private boolean put(InputManager im, long down, int key, int action, int repeat)
            throws ReflectiveOperationException {
        KeyEvent event = new KeyEvent(down, SystemClock.uptimeMillis(), action, key, repeat,
                0, KeyCharacterMap.VIRTUAL_KEYBOARD, 0, FLAG_FALLBACK, InputDevice.SOURCE_DPAD);
        return Boolean.TRUE.equals(inject.invoke(im, event, 0, uid));
    }
}
