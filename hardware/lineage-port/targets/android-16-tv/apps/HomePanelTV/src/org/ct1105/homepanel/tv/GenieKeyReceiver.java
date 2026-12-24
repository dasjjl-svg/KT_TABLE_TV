package org.ct1105.homepanel.tv;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.view.KeyEvent;

public final class GenieKeyReceiver extends BroadcastReceiver {
    private static final String ACTION_GLOBAL_BUTTON = "android.intent.action.GLOBAL_BUTTON";

    @Override
    @SuppressWarnings("deprecation")
    public void onReceive(Context context, Intent intent) {
        if (intent != null && intent.getAction() != null
                && !ACTION_GLOBAL_BUTTON.equals(intent.getAction())) {
            return;
        }
        KeyEvent event = intent != null ? intent.getParcelableExtra(Intent.EXTRA_KEY_EVENT) : null;
        if (!GenieKeyPolicy.isGlobalHomePress(event)) {
            return;
        }
        HomeActivity.leaveClockScreen();
        if (!HomeActivity.onGlobalHomeButton() && context != null) {
            Intent home = new Intent(context, HomeActivity.class);
            home.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                    | Intent.FLAG_ACTIVITY_SINGLE_TOP
                    | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            try {
                context.startActivity(home);
            } catch (RuntimeException ex) {
                android.util.Log.w("HomePanelTV", "Failed to bring HomeActivity to foreground", ex);
            }
        }
    }
}
