package org.ct1105.remotekeys.tv;

import android.app.Notification;
import android.os.Process;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Bound only after the user enables notification access. No history, text or actions are retained. */
public final class QuickNotifications extends NotificationListenerService {
    private static QuickNotifications listener;
    static Runnable onChange;

    static final class Item {
        final String app;
        final long posted;

        Item(String app, long posted) {
            this.app = app;
            this.posted = posted;
        }
    }

    // Null means that access is off or the listener is currently disconnected.
    static List<Item> active() {
        QuickNotifications current = listener;
        if (current == null) return null;
        try {
            StatusBarNotification[] entries = current.getActiveNotifications();
            if (entries == null) return null;
            ArrayList<Item> result = new ArrayList<>();
            for (StatusBarNotification entry : entries) {
                if (entry == null || !Process.myUserHandle().equals(entry.getUser())) continue;
                Notification notification = entry.getNotification();
                if (notification == null || notification.visibility == Notification.VISIBILITY_SECRET
                        || (notification.flags & Notification.FLAG_GROUP_SUMMARY) != 0) continue;
                result.add(new Item(entry.getPackageName(), entry.getPostTime()));
            }
            Collections.sort(result, (a, b) -> Long.compare(b.posted, a.posted));
            return result;
        } catch (RuntimeException disconnected) {
            return null;
        }
    }

    @Override public void onListenerConnected() {
        listener = this;
        changed();
    }

    @Override public void onListenerDisconnected() {
        if (listener == this) {
            listener = null;
            changed();
        }
    }

    @Override public void onDestroy() {
        onListenerDisconnected();
        super.onDestroy();
    }

    @Override public void onNotificationPosted(StatusBarNotification entry) { changed(); }
    @Override public void onNotificationRemoved(StatusBarNotification entry) { changed(); }

    private static void changed() {
        if (onChange != null) onChange.run();
    }
}
