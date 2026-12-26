package org.ct1105.remotekeys.tv;

import android.app.ActivityManager;
import android.app.KeyguardManager;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.SparseBooleanArray;
import android.view.KeyEvent;
import android.view.InputDevice;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import java.util.ArrayList;
import java.util.ArrayDeque;
import java.util.Comparator;
import java.util.List;

/**
 * Keep native keyboard focus on the album/artist card. A nested button is a
 * short-lived selection inside that card, never a tap at a saved coordinate.
 * No node, label, song name or search query is retained between events.
 */
final class MusicFocusNavigator {
    private static final String MUSIC = "com.metrolist.music";
    private final RemoteKeysService service;
    private final ArtistShuffle shuffle;
    private final MusicFocusRing ring;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final SparseBooleanArray consumed = new SparseBooleanArray();
    private final Rect owner = new Rect();
    private final Rect target = new Rect();
    private int window = -1;
    private long lastSync;
    private final Runnable refresh = this::sync;
    private final Runnable settled = this::sync;
    private final Runnable checkWindow = this::checkForeground;

    MusicFocusNavigator(RemoteKeysService service) {
        this.service = service;
        ring = new MusicFocusRing(service);
        shuffle = new ArtistShuffle(service, this::musicRoot, this::inMusic, this::refreshSoon);
    }

    static boolean isNavigationKey(int key) {
        return key == KeyEvent.KEYCODE_DPAD_LEFT || key == KeyEvent.KEYCODE_DPAD_RIGHT
                || key == KeyEvent.KEYCODE_DPAD_UP || key == KeyEvent.KEYCODE_DPAD_DOWN
                || key == KeyEvent.KEYCODE_DPAD_CENTER || key == KeyEvent.KEYCODE_BACK;
    }

    @SuppressWarnings("deprecation")
    private boolean inMusic() {
        if (!service.getSystemService(PowerManager.class).isInteractive()
                || service.getSystemService(KeyguardManager.class).isKeyguardLocked()) return false;
        List<ActivityManager.RunningTaskInfo> tasks =
                service.getSystemService(ActivityManager.class).getRunningTasks(1);
        return !tasks.isEmpty() && tasks.get(0).topActivity != null
                && MUSIC.equals(tasks.get(0).topActivity.getPackageName());
    }

    private boolean valid(AccessibilityNodeInfo n) {
        return n != null && MUSIC.contentEquals(n.getPackageName() == null ? "" : n.getPackageName())
                && n.isVisibleToUser() && n.isEnabled();
    }

    private AccessibilityNodeInfo musicRoot() {
        if (!inMusic()) return null;
        // Compose does not consistently resolve findFocus() on a virtual child.
        // Discard old row positions and prefetch the current hierarchy together.
        service.clearCache();
        AccessibilityNodeInfo root = service.getRootInActiveWindow(
                AccessibilityNodeInfo.FLAG_PREFETCH_DESCENDANTS_HYBRID
                | AccessibilityNodeInfo.FLAG_PREFETCH_UNINTERRUPTIBLE);
        return valid(root) ? root : null;
    }

    private AccessibilityNodeInfo focused() {
        AccessibilityNodeInfo root = musicRoot();
        if (root == null) return null;
        AccessibilityNodeInfo active = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (!valid(active) || !active.isFocused()
                || (!active.isClickable() && bounds(active).equals(bounds(root)))) {
            active = findVirtualFocus(root);
        }
        if (!valid(active) || !active.isFocused() || active.isPassword()) return null;
        Rect r = bounds(active);
        if (r.isEmpty() || (!active.isClickable() && r.equals(bounds(root)))) return null;
        return active;
    }

    private AccessibilityNodeInfo findVirtualFocus(AccessibilityNodeInfo root) {
        ArrayDeque<AccessibilityNodeInfo> pending = new ArrayDeque<>();
        pending.add(root);
        int budget = 100;
        while (!pending.isEmpty() && budget > 0) {
            AccessibilityNodeInfo n = pending.removeLast();
            if (!valid(n)) continue;
            if (n.isFocused() && (n.isClickable() || n.isFocusable())
                    && !bounds(n).equals(bounds(root))) return n;
            for (int i = n.getChildCount() - 1; i >= 0 && budget-- > 0; i--) {
                AccessibilityNodeInfo child = n.getChild(i);
                if (child != null) pending.add(child);
            }
        }
        return null;
    }

    private static Rect bounds(AccessibilityNodeInfo n) {
        Rect result = new Rect();
        n.getBoundsInScreen(result);
        return result;
    }

    private static final class Button {
        final AccessibilityNodeInfo node;
        final Rect rect;
        Button(AccessibilityNodeInfo node, Rect rect) {
            this.node = node;
            this.rect = rect;
        }
    }

    private List<Button> children(AccessibilityNodeInfo card) {
        List<Button> result = new ArrayList<>();
        if (card.isEditable() || !card.isClickable() || card.isScrollable()) return result;
        Rect box = bounds(card);
        int minSize = Math.round(18 * service.getResources().getDisplayMetrics().density);
        for (int i = 0, n = Math.min(card.getChildCount(), 20); i < n; ++i) {
            AccessibilityNodeInfo child = card.getChild(i);
            if (!valid(child) || !child.isClickable() || child.isEditable()) continue;
            Rect r = bounds(child);
            if (r.width() < minSize || r.height() < minSize ||
                    !box.contains(r) || r.equals(box)) continue;
            result.add(new Button(child, r));
        }
        result.sort(Comparator.comparingInt(button -> button.rect.left));
        return result;
    }

    private int matching(AccessibilityNodeInfo card, List<Button> buttons) {
        if (window != card.getWindowId() || !owner.equals(bounds(card))) return -1;
        for (int i = 0; i < buttons.size(); ++i) {
            if (target.equals(buttons.get(i).rect)) return i;
        }
        return -1;
    }

    private void leaveCard() {
        window = -1;
        owner.setEmpty();
        target.setEmpty();
    }

    private int heldConfirmation = -1;

    boolean guardConfirmation(KeyEvent event) {
        if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
            heldConfirmation = -1;
            if (!shuffle.running() || !inMusic()) return false;
            InputDevice input = event.getDevice();
            if (input == null || !"hix5hd2-ir".equals(input.getName())) return false;
            heldConfirmation = event.getDeviceId();
        }
        if (heldConfirmation < 0 || heldConfirmation != event.getDeviceId()) return false;
        if (event.getAction() == KeyEvent.ACTION_UP || event.isCanceled()) {
            heldConfirmation = -1;
            consumed.delete(KeyEvent.KEYCODE_DPAD_CENTER);
        }
        return true;
    }

    void cancelShuffle() {
        shuffle.cancel();
    }

    void clear() {
        cancelShuffle();
        resetFocus();
    }

    private void resetFocus() {
        main.removeCallbacks(refresh);
        main.removeCallbacks(settled);
        main.removeCallbacks(checkWindow);
        leaveCard();
        ring.hide();
    }

    // The XML event filter excludes other apps. Detect departure without
    // subscribing to their events or reading anything from their windows.
    private void checkForeground() {
        try {
            if (inMusic()) {
                if (ring.isShowing() || shuffle.running()) main.postDelayed(checkWindow, 320);
                return;
            }
        } catch (RuntimeException ignored) { }
        clear();
    }

    private void display(Rect rect) {
        ring.show(rect);
        if (ring.isShowing() && !main.hasCallbacks(checkWindow)) {
            main.postDelayed(checkWindow, 320);
        }
    }

    private void sync() {
        if (shuffle.running()) {
            leaveCard();
            ring.hide();
            if (!main.hasCallbacks(checkWindow)) main.postDelayed(checkWindow, 320);
            return;
        }
        lastSync = SystemClock.uptimeMillis();
        try {
            AccessibilityNodeInfo card = focused();
            if (card != null) {
                if (window != -1 && matching(card, children(card)) >= 0) {
                    display(target);
                } else {
                    leaveCard();
                    display(bounds(card));
                }
                return;
            }
        } catch (RuntimeException stale) { }
        ring.hide();
        leaveCard();
    }

    void refreshSoon() {
        main.removeCallbacks(refresh);
        main.removeCallbacks(settled);
        main.postDelayed(refresh, 65);
        main.postDelayed(settled, 360);
    }

    void onEvent(AccessibilityEvent event) {
        if (shuffle.running() || event == null || event.getPackageName() == null
                || !MUSIC.contentEquals(event.getPackageName())) return;
        if (event.getEventType() == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            resetFocus();
        } else if (event.getEventType() == AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED) {
            if (!ring.isShowing() || main.hasCallbacks(refresh)
                    || (event.getContentChangeTypes() & AccessibilityEvent.CONTENT_CHANGE_TYPE_SUBTREE) == 0) return;
            main.postAtTime(refresh, Math.max(SystemClock.uptimeMillis() + 55, lastSync + 450));
            return;
        }
        refreshSoon();
    }

    boolean onKey(KeyEvent event) {
        int key = event.getKeyCode();
        if (event.getAction() != KeyEvent.ACTION_DOWN || event.isCanceled()) {
            boolean handled = consumed.get(key);
            consumed.delete(key);
            return handled;
        }
        if (event.getRepeatCount() != 0) return consumed.get(key);
        consumed.delete(key);
        boolean wasInside = window != -1;
        boolean handled;
        try {
            handled = move(key);
        } catch (RuntimeException stale) {
            clear();
            handled = wasInside && key == KeyEvent.KEYCODE_DPAD_CENTER;
        }
        if (handled) consumed.put(key, true);
        return handled;
    }

    private boolean move(int key) {
        if (window == -1 && key != KeyEvent.KEYCODE_DPAD_CENTER
                && key != KeyEvent.KEYCODE_DPAD_RIGHT
                && key != KeyEvent.KEYCODE_DPAD_DOWN) {
            if (ring.isShowing()) refreshSoon();
            return false;
        }
        AccessibilityNodeInfo card = focused();
        if (card == null) {
            boolean cancelSelection = window != -1 && key == KeyEvent.KEYCODE_DPAD_CENTER
                    && inMusic();
            clear();
            return cancelSelection;
        }
        List<Button> buttons = children(card);
        int index = matching(card, buttons);
        boolean stale = window != -1 && index < 0;
        if (stale) leaveCard();
        if (index < 0) {
            if (stale && key == KeyEvent.KEYCODE_DPAD_CENTER) {
                sync();
                return true;
            }
            if (key == KeyEvent.KEYCODE_DPAD_CENTER && shuffle.start(card, null)) {
                refreshSoon();
                return true;
            }
            boolean enter = key == KeyEvent.KEYCODE_DPAD_RIGHT
                    || (key == KeyEvent.KEYCODE_DPAD_DOWN && buttons.size() > 1
                    && buttons.get(0).rect.centerY() > bounds(card).centerY());
            if (!enter || buttons.isEmpty()) {
                refreshSoon();
                return false;
            }
            index = 0;
        } else if (key == KeyEvent.KEYCODE_DPAD_CENTER) {
            // Re-read the live focus and bounds above, then invoke the node's
            // own click. A stale control must never activate the outer album.
            AccessibilityNodeInfo choice = buttons.get(index).node;
            boolean accepted = shuffle.start(choice, card)
                    || choice.performAction(AccessibilityNodeInfo.ACTION_CLICK);
            if (!accepted) android.util.Log.w("RemoteKeysTV", "Nested control rejected click");
            refreshSoon();
            return true;
        } else if (key == KeyEvent.KEYCODE_DPAD_DOWN) {
            leaveCard();
            refreshSoon();
            return false;  // let the list scroll normally
        } else if (key == KeyEvent.KEYCODE_DPAD_RIGHT) {
            index = Math.min(index + 1, buttons.size() - 1);
        } else if (key == KeyEvent.KEYCODE_DPAD_LEFT && index > 0) {
            index--;
        } else {
            leaveCard();
            display(bounds(card));
            return true;
        }
        window = card.getWindowId();
        owner.set(bounds(card));
        target.set(buttons.get(index).rect);
        display(target);
        return true;
    }
}
