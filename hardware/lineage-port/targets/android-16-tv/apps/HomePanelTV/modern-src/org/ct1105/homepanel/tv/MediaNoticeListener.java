package org.ct1105.homepanel.tv;

import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;

/**
 * Minimal direct-boot-aware NotificationListenerService that authorizes event-driven
 * {@link android.media.session.MediaSessionManager} active-session callbacks with 0% idle CPU.
 */
public final class MediaNoticeListener extends NotificationListenerService {
    @Override
    public void onListenerConnected() {
        HomePlatform.onMediaNoticeListenerConnected();
    }

    @Override
    public void onNotificationPosted(StatusBarNotification sbn) {
        // Intentionally empty: notifications are ignored so background binder work stays zero.
    }

    @Override
    public void onNotificationRemoved(StatusBarNotification sbn) {
        // Intentionally empty.
    }
}
