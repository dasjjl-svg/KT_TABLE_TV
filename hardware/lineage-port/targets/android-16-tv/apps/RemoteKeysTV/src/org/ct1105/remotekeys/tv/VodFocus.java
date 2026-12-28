package org.ct1105.remotekeys.tv;

import android.graphics.Rect;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;

import java.util.concurrent.Executor;
import java.util.concurrent.Executors;

/** Track only SOOP's selected control. No text, chat messages or media are read. */
final class VodFocus {
    private static final String APP = "kr.co.afreecatv.atv";
    private static final String MAIN = APP + ":id/main_container";
    private static final String BAR = APP + ":id/seek_bar";
    private static final String CHAT = APP + ":id/iv_chat_icon";
    private static final String TAG = "VodFocus";
    private static final Executor LOOKUP = Executors.newSingleThreadExecutor();
    private final RemoteKeysService service;
    private final Handler main;
    private int observed = -1, revision;
    private long focusTime, nextLookup, openedAt;
    private int waitingWindow = -1;
    private String control;
    private boolean busy;

    VodFocus(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
    }

    void event(AccessibilityEvent e) {
        if (e == null || !APP.equals(e.getPackageName())) return;
        int type = e.getEventType();
        if (type != AccessibilityEvent.TYPE_VIEW_FOCUSED
                && type != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) return;
        if (e.getEventTime() < focusTime) return;
        revision++;
        observed = e.getWindowId();
        focusTime = e.getEventTime();
        control = null;
        if (type == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            waitingWindow = -1;
            return;
        }
        CharSequence cls = e.getClassName();
        if (e.isEnabled() && !e.isPassword()) {
            if ("android.widget.SeekBar".equals(cls) && observed == waitingWindow
                    && focusTime >= openedAt && focusTime - openedAt <= 900) {
                control = BAR;
                waitingWindow = -1;
            }
            if ("android.view.ViewGroup".equals(cls)
                    || "androidx.constraintlayout.widget.ConstraintLayout".equals(cls)) control = MAIN;
        }
        // No event.getSource(): that would synchronously query the remote view.
        Log.d(TAG, "Focus " + (BAR.equals(control) ? "timeline" : MAIN.equals(control) ? "container" : "other")
                + " window=" + observed);
    }

    void opening(int window) {
        revision++;
        waitingWindow = window;
        openedAt = SystemClock.uptimeMillis();
    }

    int activeWindow() {
        Rect area = service.panelArea();
        Rect bounds = new Rect();
        for (AccessibilityWindowInfo w : service.getWindows()) {
            if (!w.isFocused() || !w.isActive() || w.getDisplayId() != 0
                    || w.getType() != AccessibilityWindowInfo.TYPE_APPLICATION) continue;
            w.getBoundsInScreen(bounds);
            if (area.equals(bounds)) return w.getId();
        }
        return -1;
    }

    // null = still waiting, empty = unrelated or unsafe control.
    String focused(int window) {
        long now = SystemClock.uptimeMillis();
        if (window == observed && control != null) {
            long age = now - focusTime;
            if (age >= 0 && age < (MAIN.equals(control) ? 120000 : 2100)) return control;
        }
        if (!busy && now >= nextLookup) {
            busy = true;
            int ticket = revision;
            LOOKUP.execute(() -> {
                String result = lookup(window);
                main.post(() -> {
                    busy = false;
                    long end = SystemClock.uptimeMillis();
                    if (ticket != revision || end - now > 450) return;
                    nextLookup = end + 70;
                    if (result == null) return;
                    observed = window;
                    focusTime = now;
                    control = result;
                });
            });
        }
        return null;
    }

    private String lookup(int window) {
        try {
            AccessibilityNodeInfo n = service.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (n == null) return null;
            if (!APP.equals(n.getPackageName()) || n.getWindowId() != window
                    || !n.isFocused() || !n.isEnabled() || n.isEditable() || n.isPassword()) return "";
            String id = n.getViewIdResourceName();
            if (BAR.equals(id)) return BAR; // clipped track can still have D-pad focus
            if (MAIN.equals(id) && n.isFocusable() && n.isVisibleToUser()) return MAIN;
            if (CHAT.equals(id)) return CHAT;
            return "";
        } catch (RuntimeException gone) { return null; }
    }

    void cancel() {
        revision++;
        waitingWindow = -1;
        nextLookup = 0;
    }

    void reset() {
        cancel();
        control = null;
        observed = -1;
        focusTime = 0;
    }
}
