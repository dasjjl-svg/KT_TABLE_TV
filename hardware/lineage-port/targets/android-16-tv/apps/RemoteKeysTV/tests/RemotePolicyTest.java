package org.ct1105.remotekeys.tv;

public final class RemotePolicyTest {
    public static void main(String[] args) {
        quickControls();
        RemotePolicy p = new RemotePolicy();
        String app = "org.smarttube.stable";
        assert RemotePolicy.canFit(app, app, app, 0, 1, 1);
        assert RemotePolicy.canFit(app, app, app, 0, 1, 5);
        assert !RemotePolicy.canFit(app, "home", app, 0, 1, 1);
        assert !RemotePolicy.canFit(app, app, "settings", 0, 1, 1);
        assert !RemotePolicy.canFit(null, app, app, 0, 1, 5);
        assert !RemotePolicy.canFit(app, app, app, 1, 1, 5);
        assert !RemotePolicy.canFit(app, app, app, 0, 2, 1);
        assert !RemotePolicy.canFit(app, app, app, 0, 1, 2);
        assert !RemotePolicy.canFit(app, app, app, 0, 1, 6);
        assert !RemotePolicy.handles("hix5hd2-ir", 158); // back
        assert !RemotePolicy.handles("hix5hd2-ir", 61);  // native HOME on other remotes
        assert !RemotePolicy.handles("hix5hd2-ir", 102); // global Genie -> home settings
        assert !RemotePolicy.handles("usb keyboard", 174);
        assert !RemotePolicy.handles("usb keyboard", 139);
        assert !RemotePolicy.handles("usb keyboard", 399);
        assert RemotePolicy.TV_SCREEN == 139;
        assert RemotePolicy.SETTINGS == 399;
        assert RemotePolicy.handles("hix5hd2-ir", 139);
        assert RemotePolicy.handles("hix5hd2-ir", 399);
        assert RemotePolicy.handles("hix5hd2-ir", 174);
        assert RemotePolicy.PREVIOUS == 398;
        assert RemotePolicy.NEXT == 401;
        for (int scan : new int[]{398, 401}) {
            assert RemotePolicy.isTrackKey(scan);
            assert RemotePolicy.handles("hix5hd2-ir", scan);
            assert !RemotePolicy.handles("usb keyboard", scan);
        }
        assert !RemotePolicy.isTrackKey(399);
        assert !RemotePolicy.handles("hix5hd2-ir", 400);
        assert RemotePolicy.isMusicApp("com.metrolist.music");
        assert RemotePolicy.isMusicApp("com.metrolist.music.ct1105");
        assert !RemotePolicy.isMusicApp("com.metrolist.music.ct1105.other");
        assert RemotePolicy.isMusicApp("com.google.android.apps.youtube.music");
        assert !RemotePolicy.isMusicApp("org.smarttube.stable");
        assert !RemotePolicy.isMusicApp("com.google.android.youtube.tv");
        assert !RemotePolicy.isMusicApp("com.metrolist.music.other");
        assert !RemotePolicy.isMusicApp(null);
        String player = "net.laftel.tvapp.gts";
        assert !p.confirm(player, 1, 100);
        assert !p.confirm(player, 1, 100); // duplicate
        assert !p.confirm(player, 1, 2101); // expired
        assert !p.confirm(player, 2, 2350); // new task
        assert !p.confirm("other", 2, 2600); // new app
        p.cancel();
        assert !p.confirm("other", 2, 2800);
        assert p.confirm("other", 2, 4800);
        assert !p.confirm(player, 1, 5200);
        assert p.confirm(player, 1, 5600);
        assert !p.confirm(player, 1, 6000); // third press
        System.out.println("Remote key and double-exit tests passed");
    }

    private static void quickControls() {
        QuickPolicy q = new QuickPolicy();
        String home = "org.ct1105.homepanel.tv";
        assert QuickPolicy.isSettingsScreen("com.android.tv.settings", "com.android.tv.settings.MainSettings");
        assert QuickPolicy.isSettingsScreen("com.android.tv.settings", "com.android.tv.settings.connectivity.NetworkActivity");
        assert QuickPolicy.isSettingsScreen("com.android.settings", "com.android.settings.Settings");
        assert QuickPolicy.isSettingsScreen(home, home + ".HomeSettingsActivity");
        assert QuickPolicy.isSettingsScreen(home, home + ".SystemNoticeActivity");
        assert !QuickPolicy.isSettingsScreen(home, home + ".HomeActivity");
        assert !QuickPolicy.isSettingsScreen(home, home + ".AppListActivity");
        assert !QuickPolicy.isSettingsScreen("other", "other.HomeSettingsActivity");
        assert !QuickPolicy.isSettingsScreen(null, null);
        // One physical press produces a down, possibly many repeats, and an up.
        assert QuickPolicy.settingsPress(true, false, false) == QuickPolicy.OPEN_PANEL;
        assert QuickPolicy.settingsPress(false, false, true) == QuickPolicy.IGNORE;
        assert QuickPolicy.settingsPress(true, false, true) == QuickPolicy.OPEN_SETTINGS;
        assert QuickPolicy.settingsPress(false, false, false) == QuickPolicy.IGNORE;
        for (boolean visible : new boolean[]{false, true}) {
            assert QuickPolicy.settingsPress(true, true, visible) == QuickPolicy.IGNORE;
            assert QuickPolicy.settingsPress(false, true, visible) == QuickPolicy.IGNORE;
        }
        // A closed or expired panel always starts the sequence over.
        assert QuickPolicy.settingsPress(true, false, false) == QuickPolicy.OPEN_PANEL;
        q.reset();
        assert q.focus == QuickPolicy.SETTINGS;
        q.vertical(1);
        assert q.focus == QuickPolicy.WIFI;
        q.horizontal(1);
        q.reset();
        assert q.focus == QuickPolicy.SETTINGS;
        q.horizontal(1);
        assert q.focus == QuickPolicy.CLOSE;
        q.reset();
        q.vertical(1);
        assert q.focus == QuickPolicy.WIFI;
        q.vertical(-1);
        assert q.focus == QuickPolicy.SETTINGS;
        q.horizontal(1);
        assert q.focus == QuickPolicy.CLOSE;
        q.vertical(1);
        assert q.focus == QuickPolicy.BLUETOOTH;
        q.horizontal(1);
        assert q.focus == QuickPolicy.SOUND;
        q.horizontal(1);
        assert q.focus == QuickPolicy.PICTURE;
        q.horizontal(1);
        assert q.focus == QuickPolicy.PICTURE;
        for (int tile = QuickPolicy.PICTURE; tile >= QuickPolicy.WIFI; --tile) {
            assert q.focus == tile;
            q.vertical(-1);
            assert q.focus == QuickPolicy.CLOSE || q.focus == QuickPolicy.SETTINGS;
            q.vertical(1);
            assert q.focus == tile;
            q.vertical(1);
            assert q.focus == QuickPolicy.BRIGHTNESS;
            q.horizontal(-1);
            assert q.focus == QuickPolicy.BRIGHTNESS;
            q.vertical(1);
            q.vertical(1);
            q.horizontal(1);
            assert q.focus == QuickPolicy.VOLUME;
            q.vertical(-1);
            q.vertical(-1);
            assert q.focus == tile;
            q.horizontal(-1);
        }
        assert q.focus == QuickPolicy.WIFI;
        for (int invalid : new int[]{Integer.MIN_VALUE, -127, 0, 1}) assert QuickPolicy.signalBars(invalid) == 0;
        assert QuickPolicy.signalBars(-90) == 1 && QuickPolicy.signalBars(-78) == 1;
        assert QuickPolicy.signalBars(-77) == 2 && QuickPolicy.signalBars(-67) == 2;
        assert QuickPolicy.signalBars(-66) == 3 && QuickPolicy.signalBars(-56) == 3;
        assert QuickPolicy.signalBars(-55) == 4 && QuickPolicy.signalBars(-42) == 4;
        assert QuickPolicy.pwm(-10) == 26 && QuickPolicy.pwm(999) == 255;
        assert QuickPolicy.percent(0) == 10 && QuickPolicy.percent(999) == 100;
        for (int i = 10; i <= 100; i += 10) assert QuickPolicy.percent(QuickPolicy.pwm(i)) == i;
        System.out.println("Settings key sequence, repeat suppression, quick panel navigation and brightness passed");
    }
}
