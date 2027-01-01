package org.ct1105.remotekeys.tv;

import android.accessibilityservice.GestureDescription;
import android.app.ActivityManager;
import android.app.ActivityManager.RunningTaskInfo;
import android.graphics.Path;
import android.graphics.Rect;
import android.os.Handler;
import android.os.SystemClock;
import android.util.SparseLongArray;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import java.util.List;
import java.util.Locale;

import static android.view.KeyEvent.*;
import static org.ct1105.remotekeys.tv.MobileNavigationPolicy.*;

/** Navigation for the unmodified mobile apps. Validates task AND active window before acting. */
final class MobileNavigator {
    private final RemoteKeysService service;
    private final Handler main;
    private final MusicFocusRing ring;
    private final NetflixPlayback playback;
    private final SparseLongArray owned = new SparseLongArray();
    private final Rect selection = new Rect();
    private final Rect confirmArea = new Rect();
    private final int unit;
    private final Runnable recheck = this::refresh;
    private final Runnable watch = this::watchForeground;
    private final Runnable hold = this::togglePointer;
    private final Runnable fit = this::fitWindow;
    private int task = -1, window = -1, x, y, pendingKey = -1;
    private long lastMove, settleUntil;
    private boolean pointer, selectedProfile, profileFromFocus;
    private int selectedId;
    private int attemptedTask = -1;
    private String attemptedActivity, activePackage, pendingFitPackage;

    MobileNavigator(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
        ring = new MusicFocusRing(service);
        playback = new NetflixPlayback(service, main, this::stillPlayingHere);
        unit = Math.max(1, Math.round(8 * service.getResources().getDisplayMetrics().density));
    }

    private static final class Frame {
        final AccessibilityNodeInfo root;
        final Rect area;
        final String pkg;
        final boolean netflixPlayer;
        final int task;
        Frame(RunningTaskInfo top, AccessibilityNodeInfo root, Rect area) {
            this.root = root;
            this.area = area;
            task = top.taskId;
            pkg = top.topActivity.getPackageName();
            String name = top.topActivity.getClassName().toLowerCase(Locale.ROOT);
            // Only Netflix uses the custom transport. A Coupang player must
            // never resume a Netflix session left running in the background.
            netflixPlayer = NETFLIX.equals(pkg) && (name.contains("player") || name.contains("playback"));
        }
        MobileTargets targets() { return new MobileTargets(pkg, root, area); }
    }

    @SuppressWarnings("deprecation")
    private RunningTaskInfo top() {
        if (service.navigationBlocked() || !service.isUnlocked()) return null;
        List<RunningTaskInfo> list = service.getSystemService(ActivityManager.class).getRunningTasks(1);
        if (list.isEmpty()) return null;
        RunningTaskInfo t = list.get(0);
        return t.topActivity != null && supported(t.topActivity.getPackageName()) ? t : null;
    }

    private Frame frame() {
        RunningTaskInfo t = top();
        if (t == null) return null;
        AccessibilityNodeInfo root = service.getRootInActiveWindow(
                AccessibilityNodeInfo.FLAG_PREFETCH_DESCENDANTS_HYBRID);
        if (root == null || root.getPackageName() == null
                || !accepts(t.topActivity.getPackageName(), root.getPackageName().toString(),
                        service.isUnlocked(), service.keyboardOpen(), service.navigationBlocked())) return null;
        AccessibilityNodeInfo input = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (input != null && (input.isPassword() || input.isEditable())) return null;
        Rect area = new Rect();
        root.getBoundsInScreen(area);
        if (!area.intersect(service.getSystemService(WindowManager.class)
                .getMaximumWindowMetrics().getBounds()) || area.width() < 4 || area.height() < 4) return null;
        return new Frame(t, root, area);
    }

    private boolean same(Frame f) {
        return f != null && f.pkg.equals(activePackage) && f.task == task && f.root.getWindowId() == window;
    }

    private void bind(Frame f) {
        reset();
        activePackage = f.pkg;
        task = f.task;
        window = f.root.getWindowId();
    }

    private boolean stillPlayingHere() {
        Frame f = frame();
        return same(f) && f.netflixPlayer && !pointer && selection.isEmpty();
    }

    private void fitWindow() {
        try {
            String expected = pendingFitPackage;
            pendingFitPackage = null;
            RunningTaskInfo t = top();
            if (t == null || !t.topActivity.getPackageName().equals(expected)) return;
            String name = t.topActivity.getClassName();
            if (t.taskId == attemptedTask && name.equals(attemptedActivity)) return;
            if (service.fitMobile(t)) {
                attemptedTask = t.taskId;
                attemptedActivity = name;
            }
        } catch (RuntimeException ignored) { /* The foreground task may have exited. */ }
    }

    void event(AccessibilityEvent e) {
        if (e == null || !supported(e.getPackageName())) return;
        int type = e.getEventType();
        if (type == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            if (window != e.getWindowId() || activePackage == null
                    || !activePackage.contentEquals(e.getPackageName())) reset();
            main.removeCallbacks(fit);
            pendingFitPackage = e.getPackageName().toString();
            main.postDelayed(fit, 90);
        }
        if (window != -1 && !main.hasCallbacks(recheck) && (!selection.isEmpty() || pointer)) {
            main.postAtTime(recheck, Math.max(settleUntil, SystemClock.uptimeMillis() + 145));
        }
    }

    private void watchForeground() {
        try {
            RunningTaskInfo t = top();
            if (t != null && t.taskId == task && !service.keyboardOpen()
                    && t.topActivity.getPackageName().equals(activePackage)) {
                main.postDelayed(watch, 360);
                return;
            }
        } catch (RuntimeException ignored) {}
        reset();
    }

    private void refresh() {
        try {
            Frame f = frame();
            if (same(f)) {
                // A scroll or asynchronous content change must not retarget a held OK.
                if (pendingKey >= 0) return;
                if (pointer) drawPointer(f);
                else if (!selection.isEmpty()) select(f.targets().nearest(selection));
                return;
            }
        } catch (RuntimeException ignored) {}
        reset();
    }

    private void cancelPress() {
        main.removeCallbacks(hold);
        pendingKey = -1;
        profileFromFocus = false;
    }

    private void reset() {
        playback.cancel();
        cancelPress();
        main.removeCallbacks(recheck);
        main.removeCallbacks(watch);
        select(null);
        window = task = -1;
        activePackage = null;
        pointer = false;
        settleUntil = lastMove = 0;
    }

    void clear() {
        reset();
        main.removeCallbacks(fit);
        pendingFitPackage = null;
        owned.clear();
    }

    private void select(MobileTargets.Item item) {
        selectedProfile = item != null && item.isProfile();
        if (item == null) {
            selection.setEmpty();
            ring.hide();
            return;
        }
        selection.set(item.bounds);
        selectedId = item.node.hashCode();
        ring.show(selection);
    }

    private void drawPointer(Frame f) {
        x = clamp(x, f.area.left, f.area.right);
        y = clamp(y, f.area.top, f.area.bottom);
        ring.show(new Rect(x - 2, y - 2, x + 2, y + 2));
    }

    private void pointerOn(Frame f) {
        playback.cancel();
        x = selection.isEmpty() ? f.area.centerX() : selection.centerX();
        y = selection.isEmpty() ? f.area.centerY() : selection.centerY();
        selection.setEmpty();
        selectedProfile = false;
        pointer = true;
        drawPointer(f);
        service.musicHint("포인터 모드 · 확인을 길게 누르면 항목 이동");
    }

    private void togglePointer() {
        if (pendingKey < 0) return;
        cancelPress();
        try {
            Frame f = frame();
            if (!same(f)) { reset(); return; }
            if (!pointer) pointerOn(f);
            else {
                pointer = false;
                select(f.targets().nearest(new Rect(x, y, x + 1, y + 1)));
                service.musicHint("항목 이동 모드");
            }
        } catch (RuntimeException stale) { reset(); }
    }

    private void gesture(Frame f, int sx, int sy, int ex, int ey) {
        // A transient dialog or another app must never receive a stale tap.
        Frame live = frame();
        if (!same(live) || !live.area.equals(f.area) || !f.area.contains(sx, sy)
                || !f.area.contains(ex, ey) || !ring.isShowing()) return;
        Path path = new Path();
        path.moveTo(sx, sy);
        boolean tap = sx == ex && sy == ey;
        if (!tap) path.lineTo(ex, ey);
        GestureDescription gesture = new GestureDescription.Builder()
                .addStroke(new GestureDescription.StrokeDescription(path, 0, tap ? 65 : 260))
                .build();
        if (service.dispatchGesture(gesture, null, null)) {
            settleUntil = SystemClock.uptimeMillis() + (tap ? 160 : 340);
        }
    }

    private void movePointer(Frame f, int dir, int repeats) {
        int step = unit * (repeats > 6 ? 5 : repeats > 1 ? 3 : 1) * sign(dir);
        boolean horizontal = horizontal(dir);
        int oldX = x, oldY = y;
        if (horizontal) x += step; else y += step;
        drawPointer(f);
        // An extra press at an edge scrolls inside the current app, never across the home panel.
        if (oldX == x && oldY == y && repeats == 0) {
            int dx = horizontal ? f.area.width() / 4 * sign(dir) : 0;
            int dy = horizontal ? 0 : f.area.height() / 4 * sign(dir);
            int cx = horizontal ? f.area.centerX() : x, cy = horizontal ? y : f.area.centerY();
            gesture(f, cx + dx, cy + dy, cx - dx, cy - dy);
        }
    }

    private void beginConfirm(Frame f) {
        confirmArea.set(f.area);
        // With no remote selection, only an already focused existing profile
        // can be activated on the first short press. No action until key-up.
        if (!pointer && NETFLIX.equals(f.pkg) && !f.netflixPlayer && selection.isEmpty()) {
            MobileTargets.Item first = f.targets().first();
            if (first != null && first.node.isFocused() && first.isProfile()) {
                select(first);
                profileFromFocus = true;
            }
        }
    }

    private void confirm(int key) {
        boolean requireFocus = profileFromFocus;
        cancelPress();
        Frame f = frame();
        if (!same(f) || !confirmArea.equals(f.area)) { reset(); return; }
        if (pointer) {
            gesture(f, x, y, x, y);
            return;
        }
        if (selection.isEmpty() && f.netflixPlayer && playback.handle(key)) return;
        MobileTargets.Item item = f.targets().nearest(selection);
        if (selectedProfile && (item == null || !item.isProfile() || f.netflixPlayer
                || (requireFocus && !item.node.isFocused()))) {
            select(null);
            return;
        }
        if (item == null) {
            if (f.netflixPlayer) {
                // No exposed transport controls. Reveal the native player UI.
                pointerOn(f);
                gesture(f, x, y, x, y);
            } else pointerOn(f);
            return;
        }
        // An item that appeared or moved between DOWN and UP must be selected first.
        if (!selection.equals(item.bounds) || item.node.hashCode() != selectedId
                || selectedProfile != item.isProfile() || !ring.isShowing()) {
            select(item);
            return;
        }
        // On the profile gate an accepted accessibility click may leave the
        // gate open. Send exactly one touch, never a click followed by a retry.
        if (selectedProfile || !item.node.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
            gesture(f, selection.centerX(), selection.centerY(), selection.centerX(), selection.centerY());
        }
        select(null);
        main.removeCallbacks(recheck);
    }

    private static int direction(int key) {
        switch (key) {
            case KEYCODE_DPAD_LEFT: return LEFT;
            case KEYCODE_DPAD_RIGHT: return RIGHT;
            case KEYCODE_DPAD_UP: return UP;
            case KEYCODE_DPAD_DOWN: return DOWN;
            default: return 0;
        }
    }

    private boolean move(Frame f, KeyEvent event, int dir) {
        if (pointer) {
            movePointer(f, dir, event.getRepeatCount());
            return true;
        }
        // Only one transport step per physical press. Directional repeats
        // still move the pointer and browse rows as before.
        if (f.netflixPlayer && selection.isEmpty() && horizontal(dir)) {
            if (event.getRepeatCount() > 0 || playback.handle(event.getKeyCode())) return true;
        }
        playback.cancel();
        MobileTargets targets = f.targets();
        MobileTargets.Item from = targets.nearest(selection);
        if (from == null) {
            if (f.netflixPlayer) return false;
            pointerOn(f);
        } else if (selection.isEmpty()) {
            select(from);
        } else {
            MobileTargets.Item next = targets.move(from, dir);
            if (next != null) select(next);
            else if (targets.scroll(from, dir)) {
                ring.hide();
                settleUntil = SystemClock.uptimeMillis() + 310;
                main.removeCallbacks(recheck);
                main.postAtTime(recheck, settleUntil);
            } else {
                // Let the client handle a D-pad direction its accessibility tree cannot resolve.
                select(null);
                return false;
            }
        }
        return true;
    }

    // MiniPlayback owns the physical press. Keep the same seek transaction
    // as the D-pad so mixed presses stack and paused playback stays paused.
    boolean miniMedia(int key) {
        Frame f = frame();
        if (f == null || !f.netflixPlayer) return false;
        cancelPress();
        if (!same(f)) bind(f);
        if (!main.hasCallbacks(watch)) main.postDelayed(watch, 360);
        return playback.handle(key);
    }

    boolean key(KeyEvent event) {
        int key = event.getKeyCode();
        int dir = direction(key);
        boolean ok = key == KEYCODE_DPAD_CENTER || key == KEYCODE_ENTER || key == KEYCODE_NUMPAD_ENTER;
        boolean media = key == KEYCODE_MEDIA_PLAY_PAUSE || key == KEYCODE_MEDIA_PAUSE
                || key == KEYCODE_MEDIA_PLAY || key == KEYCODE_MEDIA_FAST_FORWARD || key == KEYCODE_MEDIA_REWIND;
        if (dir == 0 && !ok && !media && key != KEYCODE_BACK) return false;
        InputDevice device = event.getDevice();
        if (device == null || (!"hix5hd2-ir".equals(device.getName())
                && !event.isFromSource(InputDevice.SOURCE_DPAD))) return false;
        boolean press = event.getAction() == ACTION_DOWN && event.getRepeatCount() == 0;
        boolean ours = owned.get(key, -1) == event.getDownTime();
        if (press) owned.delete(key);
        try {
            if (event.isCanceled() || event.getAction() == ACTION_UP) {
                if (ours) {
                    owned.delete(key);
                    if (ok && pendingKey == key) {
                        if (event.isCanceled()) cancelPress();
                        else if (event.getEventTime() - event.getDownTime() >= HOLD_MS) togglePointer();
                        else confirm(key);
                    }
                }
                return ours;
            }
            if (!press && (!ours || dir == 0)) return ours;
            if (press) cancelPress();
            if (key == KEYCODE_BACK) {
                if (task < 0) return false;
                Frame current = frame();
                boolean handled = same(current) && (pointer || (!selection.isEmpty() && current.netflixPlayer));
                reset();
                if (handled) owned.put(key, event.getDownTime());
                return handled;
            }
            long now = SystemClock.uptimeMillis();
            if (!press && now - lastMove < (pointer ? 40 : REPEAT_MS)) return true;
            Frame f = frame();
            if (f == null) {
                if (task >= 0) reset();
                return !press && ours;
            }
            if (!same(f)) {
                if (!press) { reset(); return true; }
                bind(f);
            }
            if (!main.hasCallbacks(watch)) main.postDelayed(watch, 360);
            boolean handled;
            if (now < settleUntil) handled = true;
            else if (ok) {
                beginConfirm(f);
                pendingKey = key;
                main.postAtTime(hold, event.getDownTime() + HOLD_MS);
                handled = true;
            } else if (media) {
                handled = NETFLIX.equals(f.pkg) && playback.handle(key);
            } else {
                lastMove = now;
                handled = move(f, event, dir);
            }
            if (handled && press) owned.put(key, event.getDownTime());
            return handled || (!press && ours);
        } catch (RuntimeException stale) {
            reset();
            return !press && ours;
        }
    }

}
