package org.ct1105.remotekeys.tv;

import android.os.Handler;
import android.os.SystemClock;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;

/** Exercise the real lookup executor. Only the Android main queue and clock are simulated. */
final class Checks {
    static final String APP = "kr.co.afreecatv.atv";
    static final String BAR = APP + ":id/seek_bar", MAIN = APP + ":id/main_container";
    static final String CHAT = APP + ":id/iv_chat_icon";
    static final String GROUP = "android.view.ViewGroup", SEEK = "android.widget.SeekBar";
    static final int W = 12;
    final RemoteKeysService service = new RemoteKeysService();
    final Handler main = new Handler();
    final VodFocus vod = new VodFocus(service, main);
    final AccessibilityWindowInfo window = new AccessibilityWindowInfo();

    Checks() {
        service.windows.add(window);
        tick(1);
    }

    static void tick(long ms) { SystemClock.now += ms; }
    AccessibilityNodeInfo node(String name) {
        return service.node = new AccessibilityNodeInfo(name);
    }
    void lookup(String expected) throws Exception {
        int before = service.calls;
        String cached = vod.focused(W);
        assert cached == null : "unexpected fast path " + cached;
        main.complete();
        assert service.calls == before + 1;
        String result = vod.focused(W);
        assert expected.equals(result) : "expected " + expected + ", got " + result;
    }

    static void windows() {
        for (int i=0; i<5; i++) {
            Checks c = new Checks();
            assert c.vod.activeWindow() == W;
            switch (i) {
                case 0: c.window.active=false; break;
                case 1: c.window.focused=false; break;
                case 2: c.window.type=4; break;
                case 3: c.window.display=1; break;
                case 4: c.window.bounds.left++; break;
            }
            assert c.vod.activeWindow() == -1 : "accepted wrong window " + i;
            AccessibilityWindowInfo target = new AccessibilityWindowInfo();
            target.id=77;
            c.service.windows.add(target);
            assert c.vod.activeWindow() == 77;
            c.service.windows.clear();
            assert c.vod.activeWindow() == -1;
        }
        System.out.println("PASS active, focused, app, display and exact mini-panel bounds");
    }

    static void nodeGuards() throws Exception {
        for (int i=0; i<12; i++) {
            Checks c = new Checks();
            AccessibilityNodeInfo n = c.node("seek_bar");
            switch (i) {
                case 0: n.editable=true; break;
                case 1: n.password=true; break;
                case 2: n.enabled=false; break;
                case 3: n.focused=false; break;
                case 4: n.pkg="other.app"; break;
                case 5: n.window++; break;
                case 6: n.id="other.app:id/seek_bar"; break;
                case 7: n.id=null; break;
                case 8: c.node("ad_install_button").clickable=true; break;
                case 9: c.node("chat_input").editable=true; break;
                case 10: c.node("main_container").focusable=false; break;
                case 11: c.node("main_container").visible=false; break;
            }
            c.lookup("");
        }
        Checks c = new Checks();
        c.node("seek_bar").visible=false;
        c.lookup(BAR);
        c.vod.reset();
        c.node("main_container");
        c.lookup(MAIN);
        c.vod.reset();
        c.node("iv_chat_icon").clickable=true;
        c.lookup(CHAT);
        System.out.println("PASS async exact IDs, clipped timeline, chat, ad, edit/password, package and window checks");
    }

    static void eventGuards() throws Exception {
        for (int i=0; i<13; i++) {
            Checks c = new Checks();
            c.node("ad_button").clickable=true;
            if (i!=0) c.vod.opening(W);
            AccessibilityEvent e = new AccessibilityEvent(SEEK);
            switch (i) {
                case 0: break; // SeekBar alone must not target an ad.
                case 1: e.window++; break;
                case 2: e.time--; break;
                case 3: tick(901); e.time+=901; break;
                case 4: e.enabled=false; break;
                case 5: e.password=true; break;
                case 6: e.pkg="other.app"; break;
                case 7: e.type=1; break;
                case 8: e.cls="android.widget.Button"; break;
                case 9: e.cls="android.widget.EditText"; c.node("seek_bar").editable=true; break;
                case 10: c.vod.cancel(); break;
                case 11: c.vod.reset(); break;
                case 12:
                    AccessibilityEvent change = new AccessibilityEvent(GROUP);
                    change.type=AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED;
                    c.vod.event(change);
                    break;
            }
            c.vod.event(e);
            c.lookup("");
        }
        Checks c = new Checks();
        c.vod.event(new AccessibilityEvent(SEEK));
        c.node("seek_bar");
        c.lookup(BAR);
        System.out.println("PASS seek class requires same-window opening within 900 ms, otherwise async ID verification");
    }

    static void fastPath() throws Exception {
        for (String cls : new String[]{GROUP,"androidx.constraintlayout.widget.ConstraintLayout"}) {
            Checks c = new Checks();
            c.vod.event(new AccessibilityEvent(cls));
            tick(119999);
            assert MAIN.equals(c.vod.focused(W));
            tick(1);
            c.node("ad_button");
            c.lookup("");
        }
        Checks c = new Checks();
        c.vod.event(new AccessibilityEvent(GROUP));
        c.vod.opening(W);
        tick(900);
        c.vod.event(new AccessibilityEvent(SEEK));
        assert BAR.equals(c.vod.focused(W));
        AccessibilityEvent old = new AccessibilityEvent(GROUP);
        old.time--;
        c.vod.event(old);
        c.vod.event(null);
        tick(2099);
        assert BAR.equals(c.vod.focused(W));
        assert c.service.calls==0;
        tick(1);
        c.node("chat_input").editable=true;
        c.lookup("");

        c = new Checks();
        c.vod.opening(W);
        c.vod.event(new AccessibilityEvent(SEEK));
        assert BAR.equals(c.vod.focused(W));
        tick(1);
        c.vod.event(new AccessibilityEvent(SEEK)); // one opening cannot authorize two events
        c.node("ad_button");
        c.lookup("");
        System.out.println("PASS single-use timeline event, stale event rejection and cache expiry");
    }

    static void races() throws Exception {
        for (int i=0; i<6; i++) {
            Checks c = new Checks();
            c.node("seek_bar");
            c.service.block();
            assert c.vod.focused(W)==null;
            c.service.awaitStart();
            for (int j=0; j<20; j++) assert c.vod.focused(W)==null;
            tick(1);
            switch (i) {
                case 0: c.vod.cancel(); break;
                case 1: c.vod.reset(); break;
                case 2: c.vod.event(new AccessibilityEvent(GROUP)); break;
                case 3: c.vod.opening(W); break;
                case 4: tick(450); break; // result is now 451 ms old
                case 5:
                    AccessibilityEvent change = new AccessibilityEvent(GROUP);
                    change.type=AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED;
                    change.window++;
                    c.vod.event(change);
                    break;
            }
            c.node("ad_button");
            c.service.unblock();
            c.main.complete();
            assert c.service.calls==1;
            if (i==2) assert MAIN.equals(c.vod.focused(W));
            else c.lookup("");
        }
        System.out.println("PASS nonblocking single lookup, cancellation, reset, newer event, window, opening and timeout");
    }

    static void retry() throws Exception {
        for (boolean gone : new boolean[]{false,true}) {
            Checks c = new Checks();
            c.service.gone=gone;
            assert c.vod.focused(W)==null;
            c.main.complete();
            c.service.gone=false;
            c.node("seek_bar");
            tick(69);
            assert c.vod.focused(W)==null;
            tick(1);
            c.lookup(BAR);
            assert c.service.calls==2;
        }
        System.out.println("PASS null and closed-window recovery, 70 ms retry delay");
    }

    public static void main(String[] args) {
        // The app owns a process-lifetime executor. Exit this test JVM only.
        try {
            windows(); nodeGuards(); eventGuards(); fastPath(); races(); retry();
        } catch (Throwable t) {
            t.printStackTrace();
            System.exit(1);
        }
        System.exit(0);
    }
}
