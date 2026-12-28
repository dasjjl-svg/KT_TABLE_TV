package org.ct1105.remotekeys.tv;

import android.os.SystemClock;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityWindowInfo;

final class Integration extends Checks {
    final AccessibilityWindowInfo w = new AccessibilityWindowInfo();

    Integration() {
        super(SOOP);
        s.windows.add(w);
        root.window = w.id;
    }

    void signal(String cls,String id) {
        s.node = focus(id);
        s.node.window = w.id;
        s.node.focused = true;
        s.node.clickable = id.equals("ad_button");
        s.node.visible = !id.equals("seek_bar");
        AccessibilityEvent e = new AccessibilityEvent(cls);
        e.window = w.id;
        keys.event(e);
    }

    void movie() { signal("android.view.ViewGroup","main_container"); }
    void timeline() { signal("android.widget.SeekBar","seek_bar"); }
    long blockOnAd() throws Exception {
        signal("android.widget.Button","ad_button");
        long start = SystemClock.uptimeMillis();
        s.block();
        assert key(TOGGLE);
        main.advance(0);
        s.awaitStart();
        order();
        return start;
    }

    void finish(long start) throws Exception {
        main.advance(5000 - (SystemClock.uptimeMillis()-start));
        assert SystemClock.uptimeMillis()-start==5000;
        assert s.calls==1;
        s.unblock();
        main.complete();
        main.advance(500);
        noPending();
    }

    static void movieWhileBlocked() throws Exception {
        Integration c = new Integration();
        long start = c.blockOnAd();
        c.main.advance(1190);
        c.order();
        c.movie();
        c.main.advance(10);
        c.order(UP);
        assert c.key(RW) && c.key(FF);
        c.main.advance(180);
        c.timeline();
        c.main.advance(650);
        c.order(UP,OK,LEFT,RIGHT);
        c.finish(start);
        c.order(UP,OK,LEFT,RIGHT);
        System.out.println("PASS virtual 5000 ms blocked ad lookup, movie event at 1190, UP at 1200, OK LEFT RIGHT before worker returns");
    }

    static void noLateAdClick() throws Exception {
        Integration c = new Integration();
        long start = c.blockOnAd();
        c.main.advance(1500);
        c.noPending();
        c.movie();
        c.main.advance(500);
        c.order();
        assert c.key(FF);
        c.main.advance(100);
        c.order(UP);
        c.timeline();
        c.main.advance(500);
        c.order(UP,RIGHT);
        c.finish(start);
        c.order(UP,RIGHT);
        c = new Integration();
        c.blockOnAd();
        c.s.unblock();
        c.main.complete();
        c.main.advance(1600);
        c.order();
        c.noPending();
        System.out.println("PASS no ad activation, expired key discarded, new key still works with blocked worker");
    }

    static void wrongTarget() throws Exception {
        for(int i=0;i<7;i++){
            Integration c = new Integration();
            long start = c.blockOnAd();
            c.main.advance(60);
            c.movie();
            c.main.advance(100);
            c.order(UP);
            assert c.key(FF);
            if(i==6){
                AccessibilityEvent other = new AccessibilityEvent("android.widget.SeekBar");
                other.window=c.w.id+1;
                c.keys.event(other);
            } else c.timeline();
            if(i==5){
                c.main.advance(220);
                c.order(UP,OK);
            }
            switch(i){
                case 0: case 5: c.w.id++; break;
                case 1: c.w.active=false; break;
                case 2: c.w.display++; break;
                case 3: c.s.am.top.taskId++; break;
                case 4: c.w.bounds.top++; break;
            }
            c.main.advance(1600);
            c.finish(start);
            if(i==5)c.order(UP,OK);
            else c.order(UP);
        }
        System.out.println("PASS wrong window, inactive panel, display, task, changed bounds, mid-queue switch and foreign timeline event");
    }

    static void boundary() {
        for(int t:new int[]{880,895,900}){
            Integration c = new Integration();
            c.movie();
            assert c.key(TOGGLE);
            c.main.advance(t);
            c.order(UP);
            c.timeline();
            c.main.advance(350);
            c.noPending();
            c.order(UP,OK);
            System.out.println("PASS SeekBar at +"+t+" ms");
        }
    }

    public static void main(String[] ignored) {
        try{
            movieWhileBlocked();
            noLateAdClick();
            wrongTarget();
            boundary();
        }catch(Throwable e){
            e.printStackTrace();
            System.exit(1);
        }
        System.exit(0);
    }
}
