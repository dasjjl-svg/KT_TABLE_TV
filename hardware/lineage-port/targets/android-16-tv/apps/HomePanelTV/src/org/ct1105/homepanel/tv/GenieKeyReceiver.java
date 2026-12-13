package org.ct1105.homepanel.tv;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class GenieKeyReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        HomeActivity.leaveClockScreen();
    }
}
