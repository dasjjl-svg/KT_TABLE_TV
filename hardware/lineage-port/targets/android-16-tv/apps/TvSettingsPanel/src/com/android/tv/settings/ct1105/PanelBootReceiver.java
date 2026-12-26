package com.android.tv.settings.ct1105;

import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.ContentObserver;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;

/** Older CT1105 boot images call 'svc power stayon true' after sys.boot_completed. */
public final class PanelBootReceiver extends BroadcastReceiver {
    static final int FORCED_STAY_ON = 15;
    private static final ComponentName CLOCK = new ComponentName(
            "org.ct1105.homepanel.tv", "org.ct1105.homepanel.tv.PanelClockDreamService");
    private static final String STAY_ON = Settings.Global.STAY_ON_WHILE_PLUGGED_IN;

    static boolean clockSelected(Context context) {
        ContentResolver resolver = context.getContentResolver();
        String selected = Settings.Secure.getString(resolver, "screensaver_components");
        if (Settings.Secure.getInt(resolver, "screensaver_enabled", 0) != 1
                || selected == null || !CLOCK.equals(ComponentName.unflattenFromString(selected))) {
            return false;
        }
        try {
            return context.getPackageManager().getServiceInfo(CLOCK, 0).enabled;
        } catch (PackageManager.NameNotFoundException missing) {
            return false;
        }
    }

    static int stayOn(ContentResolver resolver) {
        return Settings.Global.getInt(resolver, STAY_ON, -1);
    }

    static void allowClock(ContentResolver resolver) {
        // Preserve deliberately selected power-source masks, including developer settings.
        if (stayOn(resolver) == FORCED_STAY_ON) Settings.Global.putInt(resolver, STAY_ON, 0);
    }

    @Override public void onReceive(Context context, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction()) || !clockSelected(context)) return;
        Context app = context.getApplicationContext();
        ContentResolver resolver = app.getContentResolver();
        if (Settings.Secure.getInt(resolver, "screensaver_activate_on_sleep", 0) != 1) return;
        Handler handler = new Handler(Looper.getMainLooper());
        // The old script can run before or just after BOOT_COMPLETED. Observe only the
        // first change at boot, never an ongoing override of the user's settings.
        class BootWatch extends ContentObserver implements Runnable {
            private boolean finished;
            BootWatch() { super(handler); }
            @Override public void run() {
                finished = true;
                resolver.unregisterContentObserver(this);
                handler.removeCallbacks(this);
            }
            @Override public void onChange(boolean selfChange) {
                if (finished) return;
                run();
                if (clockSelected(app)
                        && Settings.Secure.getInt(resolver, "screensaver_activate_on_sleep", 0) == 1) {
                    allowClock(resolver);
                }
            }
        }
        BootWatch watch = new BootWatch();
        resolver.registerContentObserver(Settings.Global.getUriFor(STAY_ON), false, watch);
        handler.postDelayed(watch, 120_000);
        if (stayOn(resolver) != 0) watch.onChange(false);
    }
}
