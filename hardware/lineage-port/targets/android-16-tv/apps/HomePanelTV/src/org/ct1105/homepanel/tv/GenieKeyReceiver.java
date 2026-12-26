package org.ct1105.homepanel.tv;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.provider.Settings;
import android.util.Log;
import android.view.KeyEvent;

public final class GenieKeyReceiver extends BroadcastReceiver {
    @Override
    @SuppressWarnings("deprecation")
    public void onReceive(Context context, Intent intent) {
        if (intent == null || !"android.intent.action.GLOBAL_BUTTON".equals(intent.getAction())) return;
        KeyEvent event = intent.getParcelableExtra(Intent.EXTRA_KEY_EVENT);
        if (!GenieKeyPolicy.isShortcutPress(event)) return;
        GenieKeyPolicy.Target shortcut = GenieKeyPolicy.target(event.getScanCode());
        if (shortcut == GenieKeyPolicy.Target.RESERVED) return;
        try {
            Intent target = shortcut == GenieKeyPolicy.Target.CLOCK
                    ? new Intent(context, HomeActivity.class).setAction(HomeActivity.ACTION_STANDBY)
                    : new Intent(Settings.ACTION_SETTINGS);
            context.startActivity(target.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP));
        } catch (RuntimeException ex) {
            Log.w("HomePanelTV", "Cannot open TV shortcut", ex);
        }
    }
}
