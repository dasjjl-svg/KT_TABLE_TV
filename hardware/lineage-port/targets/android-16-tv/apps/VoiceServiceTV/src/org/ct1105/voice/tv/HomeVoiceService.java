package org.ct1105.voice.tv;

import android.app.Service;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Messenger;
import android.os.ResultReceiver;

/** Bound only while a foreground HomeActivity owns a popup. No activity or overlay window. */
public final class HomeVoiceService extends Service {
    private VoiceSession session;

    @Override public IBinder onBind(Intent intent) {
        final int homeUid;
        try {
            homeUid = getPackageManager().getPackageUid("org.ct1105.homepanel.tv", 0);
        } catch (PackageManager.NameNotFoundException unavailable) {
            return null;
        }
        final VoiceSession current = new VoiceSession(this, true, null);
        session = current;
        return new Messenger(new Handler(Looper.getMainLooper(), message -> {
            if (message.sendingUid != homeUid || session != current || message.what == VoicePopup.EXAMPLE) return true;
            @SuppressWarnings("deprecation")
            ResultReceiver receiver = message.getData().getParcelable(VoicePopup.REPLY);
            if (receiver != null) current.action(message.what, receiver);
            return true;
        })).getBinder();
    }

    @Override public boolean onUnbind(Intent intent) {
        release();
        return false;
    }

    @Override public void onDestroy() {
        release();
        super.onDestroy();
    }

    private void release() {
        if (session != null) session.close();
        session = null;
    }
}
