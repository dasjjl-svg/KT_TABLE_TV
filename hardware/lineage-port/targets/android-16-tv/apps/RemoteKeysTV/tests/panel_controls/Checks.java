package org.ct1105.remotekeys.tv;

import android.app.ActivityManager.RunningTaskInfo;
import android.app.ActivityTaskManager;
import android.content.ComponentName;
import android.content.Intent;
import android.media.AudioManager;
import android.os.Handler;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.window.WindowContainerTransaction;
import android.window.WindowOrganizer;

import static android.view.KeyEvent.*;

public final class Checks {
    private final Handler clock = new Handler();
    private final RemoteKeysService service = new RemoteKeysService();
    private final AudioManager audio = service.audio;
    private final VolumeKeys volume = new VolumeKeys(service, clock);

    private KeyEvent press(int key) {
        KeyEvent event = new KeyEvent(key, SystemClock.uptimeMillis());
        assert volume.key(event);
        return event;
    }

    private void release(KeyEvent event) {
        event.action = ACTION_UP;
        assert volume.key(event);
    }

    private void levels(int key, int step) {
        KeyEvent tap = press(key);
        assert audio.level == 10 + step;
        clock.advance(399);
        release(tap);
        clock.advance(700);
        assert audio.calls == 1 && clock.idle();

        KeyEvent held = press(key);
        clock.advance(400);
        assert audio.level == 10 + 3 * step;
        for (int i = 1; i <= 10; i++) {
            held.count = i;
            assert volume.key(held);
            clock.advance(55);
        }
        assert audio.calls == 8 : "native repeats combined with timer";
        release(held);
        clock.advance(900);
        assert clock.idle() && audio.level == 10 + 8 * step;

        press(key);
        clock.advance(6000);
        assert audio.level == (step > 0 ? 25 : 0) && clock.idle();
        assert audio.calls == (step > 0 ? 15 : 10);
    }

    private void cancel() {
        KeyEvent down = press(KEYCODE_VOLUME_DOWN);
        clock.advance(50);
        KeyEvent up = press(KEYCODE_VOLUME_UP);
        release(down);
        clock.advance(410);
        assert audio.level == 11;
        up.canceled = true;
        assert volume.key(up) && clock.idle();

        KeyEvent mute = press(KEYCODE_VOLUME_MUTE);
        assert volume.key(mute);
        mute.count = 1;
        assert volume.key(mute);
        clock.advance(1200);
        assert audio.muted && audio.calls == 4 && clock.idle();
        release(mute);

        KeyEvent other = new KeyEvent(KEYCODE_VOLUME_UP, SystemClock.uptimeMillis());
        other.device = 4;
        assert !volume.key(other);
        press(KEYCODE_VOLUME_DOWN);
        assert !volume.key(new KeyEvent(KEYCODE_BACK, SystemClock.uptimeMillis()));
        assert clock.idle();
        press(KEYCODE_VOLUME_UP);
        volume.hide();
        assert clock.idle();
        for (int i = 0; i < 5; i++) {
            int initial = audio.calls;
            audio.blocked = i == 4;
            press(KEYCODE_VOLUME_DOWN);
            audio.fixed = i == 0;
            audio.mode = i == 1 ? 2 : 0;
            service.unlocked = i != 2;
            InputDevice.connected = i != 3;
            clock.advance(1200);
            assert audio.calls == initial + 1 && clock.idle();
            audio.fixed = false;
            audio.mode = 0;
            service.unlocked = InputDevice.connected = true;
        }
    }

    private KeyEvent cabinet(int key, int scan) {
        KeyEvent event = new KeyEvent(key, SystemClock.uptimeMillis());
        event.device = 4;
        event.scan = scan;
        return event;
    }

    private void cabinetLevels(int key, int scan, int step) {
        KeyEvent event = cabinet(key, scan);
        assert !new CabinetKeys(service, clock).key(event);
        int feedback = VolumeHud.changes;
        assert volume.key(event) && volume.key(event);
        clock.advance(1500);
        assert audio.calls == 1 && audio.level == 10 + step && clock.idle();
        event.count = 1;
        event.flags = FLAG_FALLBACK;
        assert !volume.key(event) && audio.calls == 1;
        event.flags = 0;
        assert volume.key(event) && volume.key(event);
        assert audio.calls == 2 && audio.level == 10 + 2 * step;
        assert VolumeHud.changes == feedback + 2;
        release(event);
        event.action = ACTION_DOWN;
        event.count = 2;
        assert !volume.key(event) && audio.calls == 2;

        event = cabinet(key, scan);
        assert volume.key(event);
        event.canceled = true;
        assert volume.key(event);
        clock.advance(1500);
        assert audio.calls == 3 && clock.idle();
    }

    private void cabinetFilter() {
        KeyEvent event = cabinet(KEYCODE_VOLUME_UP, 115);
        for (int id : new int[]{-1, 5, 6, 7, 8, 9, 10}) {
            event.device = id;
            assert !volume.key(event);
        }
        event.device = 4;
        event.flags = FLAG_VIRTUAL_HARD_KEY;
        assert !volume.key(event);
        assert !volume.key(cabinet(KEYCODE_VOLUME_MUTE, 113));
        assert !volume.key(cabinet(KEYCODE_VOLUME_UP, 114));
        assert !volume.key(cabinet(KEYCODE_VOLUME_DOWN, 115));
        for (int scan : new int[]{116, 237, 241, 248})
            assert !volume.key(cabinet(KEYCODE_VOLUME_UP, scan));
        event.flags = 0;
        service.unlocked = false;
        assert !volume.key(event);
        service.unlocked = true;
        audio.fixed = true;
        assert !volume.key(event);
        audio.fixed = false;
        event.action = ACTION_UP;
        assert !volume.key(event) && audio.calls == 0;

        // An IR timer cannot keep changing the stream across a cabinet press.
        KeyEvent ir = press(KEYCODE_VOLUME_DOWN);
        event = cabinet(KEYCODE_VOLUME_UP, 115);
        assert volume.key(event);
        release(ir);
        release(event);
        clock.advance(1500);
        assert clock.idle() && audio.level == 10 && audio.calls == 2;
    }

    private void expand(String pkg, boolean switchTask, boolean click) {
        WindowOrganizer.change = null;
        ActivityTaskManager manager = ActivityTaskManager.getInstance();
        manager.task = -1;
        RunningTaskInfo top = service.am.top;
        top.baseActivity = top.topActivity = new ComponentName(pkg, "Player");
        PanelWindow panel = new PanelWindow(service, clock);
        panel.onReceive(null, new Intent(pkg));
        assert pkg.equals(panel.mediaOwner());
        if (switchTask) top.taskId++;
        if (click) WindowChrome.expand.run();
        else {
            assert panel.focusClose(pkg, top.taskId);
            assert panel.key(new KeyEvent(KEYCODE_DPAD_LEFT, 1));
            assert panel.key(new KeyEvent(KEYCODE_DPAD_CENTER, 2));
        }
        clock.advance(300);
        assert WindowOrganizer.change == null : "mode changed before surface resize";
        if (switchTask) {
            assert manager.task == -1 && clock.idle() : "stale controls resized a different task";
            return;
        }
        assert manager.task == top.taskId && manager.frame.equals(service.wm.getBounds());
        assert panel.mediaOwner() == null;
        top.frame = manager.frame;
        clock.advance(4000);
        assert clock.idle() && !panel.selecting();
        WindowContainerTransaction change = WindowOrganizer.change;
        if (MobileNavigationPolicy.NETFLIX.equals(pkg) || MobileNavigationPolicy.COUPANG.equals(pkg)) {
            assert change == null && top.mode == 5;
        } else {
            assert change != null && change.token == top.token;
            assert change.mode == 1 && change.bounds.isEmpty();
        }
    }

    private void fitCoupang(boolean mini) {
        String pkg = MobileNavigationPolicy.COUPANG;
        WindowOrganizer.change = null;
        RunningTaskInfo top = service.am.top;
        top.baseActivity = top.topActivity = new ComponentName(pkg, "MainActivity");
        PanelWindow panel = new PanelWindow(service, clock);
        android.graphics.Rect original = top.frame;
        if (mini) panel.onReceive(null, new Intent(pkg));
        assert !panel.fitMobile(top); // Already landscape.
        top.frame = new android.graphics.Rect(0, 0, 490, 960);
        top.displayId = 1;
        assert !panel.fitMobile(top);
        top.displayId = 0;
        top.baseActivity = new ComponentName(MobileNavigationPolicy.NETFLIX, "Player");
        assert !panel.fitMobile(top);
        top.baseActivity = top.topActivity = new ComponentName(pkg + ".tv", "MainActivity");
        assert !panel.fitMobile(top);
        top.baseActivity = top.topActivity = new ComponentName(pkg, "MainActivity");
        assert panel.fitMobile(top);
        WindowContainerTransaction change = WindowOrganizer.change;
        assert change.mode == 5 && change.token == top.token;
        assert change.bounds.equals(mini ? original : service.wm.getBounds());
    }

    private void pendingExpansion() {
        String pkg = "org.smarttube.stable";
        WindowOrganizer.change = null;
        ActivityTaskManager manager = ActivityTaskManager.getInstance();
        manager.task = -1;
        RunningTaskInfo top = service.am.top;
        top.baseActivity = top.topActivity = new ComponentName(pkg, "Player");
        PanelWindow panel = new PanelWindow(service, clock);
        panel.onReceive(null, new Intent(pkg));
        WindowChrome.expand.run();
        clock.advance(1400);
        assert panel.focusClose(pkg, top.taskId) : "unapplied expansion must restore controls";
        manager.task = -1;
        WindowChrome.expand.run();
        top.taskId++;
        top.frame = manager.frame;
        clock.advance(4000);
        assert clock.idle() && WindowOrganizer.change == null;
    }

    public static void main(String[] args) {
        new Checks().levels(KEYCODE_VOLUME_DOWN, -1);
        new Checks().levels(KEYCODE_VOLUME_UP, 1);
        new Checks().cancel();
        System.out.println("PASS IR tap, hold, native repeat, release, reversal, mute and cancellation");
        new Checks().cabinetLevels(KEYCODE_VOLUME_UP, 115, 1);
        new Checks().cabinetLevels(KEYCODE_VOLUME_DOWN, 114, -1);
        new Checks().cabinetFilter();
        System.out.println("PASS ct1105-keys taps, HUD, repeats, release, identity, Android fallback and IR handoff");
        new Checks().expand("org.ct1105.homebrowser.tv", false, false);
        new Checks().expand("org.smarttube.stable", false, true);
        new Checks().expand(MobileNavigationPolicy.NETFLIX, false, false);
        new Checks().expand(MobileNavigationPolicy.COUPANG, false, false);
        new Checks().expand(MobileNavigationPolicy.COUPANG, false, true);
        new Checks().fitCoupang(true);
        new Checks().fitCoupang(false);
        System.out.println("PASS Coupang expansion, portrait correction for full/mini and task ownership");
        new Checks().expand("net.laftel.tvapp.gts", true, true);
        new Checks().pendingExpansion();
        System.out.println("PASS surface resize before fullscreen, Netflix bounds, timeout and task switch");
    }
}
