package com.android.tv.settings.ct1105;

import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.os.Handler;
import androidx.preference.Preference;

public final class ClockTest {
    private static final String CLOCK = "org.ct1105.homepanel.tv/.PanelClockDreamService";

    private static void boot(Context context) {
        new PanelBootReceiver().onReceive(context, new Intent());
    }

    public static void main(String[] args) {
        Context context = new Context();
        ContentResolver r = context.resolver;
        r.component = CLOCK;
        r.mask = 15;
        boot(context);
        assert r.mask == 0 && r.writes == 1 && r.observer == null && Handler.pending == null;

        boot(context);
        assert r.observer != null && r.writes == 1;
        r.change(15);
        assert r.mask == 0 && r.writes == 2 && r.observer == null && Handler.pending == null;
        r.change(15);
        assert r.mask == 15 : "must not fight later changes";
        r.mask = 0;
        boot(context);
        Handler.pending.run();
        r.change(15);
        assert r.mask == 15 && r.observer == null : "watch expired";

        for (int mask = 1; mask < 15; mask++) {
            r.mask = mask;
            boot(context);
            assert r.mask == mask && r.observer == null : mask;
        }
        r.mask = 0;
        boot(context);
        r.enabled = 0;
        r.change(15);
        assert r.mask == 15 && r.observer == null : "disabled while waiting";
        boot(context);
        r.enabled = 1;
        r.sleep = 0;
        boot(context);
        r.sleep = 1;
        context.pm.installed = false;
        boot(context);
        context.pm.installed = true;
        context.pm.enabled = false;
        boot(context);
        context.pm.enabled = true;
        r.component = "other/.Dream";
        boot(context);
        assert r.writes == 2 && r.mask == 15 && r.observer == null;

        PanelDaydreamFragment picker = new PanelDaydreamFragment();
        picker.activity = context;
        Preference active = () -> "activeDream";
        r.component = CLOCK;
        r.mask = 0;
        assert picker.onPreferenceChange(active, "NONE");
        assert r.mask == 15 && r.writes == 3;
        r.sleep = 0;
        assert picker.onPreferenceChange(() -> "dreamTime", "300000");
        assert r.mask == 15 && r.sleep == 0;
        assert picker.onPreferenceChange(active, "org.ct1105.homepanel.tv/org.ct1105.homepanel.tv.PanelClockDreamService");
        assert r.mask == 0 && r.sleep == 1 && r.writes == 4;
        r.mask = 3;
        assert picker.onPreferenceChange(active, "NONE") && picker.onPreferenceChange(active, CLOCK);
        assert r.mask == 3 && r.writes == 4;
    }
}
