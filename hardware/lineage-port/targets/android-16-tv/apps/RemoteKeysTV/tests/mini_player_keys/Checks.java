package org.ct1105.remotekeys.tv;

import android.content.ComponentName;
import android.hardware.input.InputManager;
import android.os.Handler;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import java.util.List;
import static android.view.KeyEvent.*;

public class Checks {
    static final String SOOP="kr.co.afreecatv.atv", LF="net.laftel.tvapp.gts";
    static final int RW=KEYCODE_MEDIA_REWIND, FF=KEYCODE_MEDIA_FAST_FORWARD, TOGGLE=KEYCODE_MEDIA_PLAY_PAUSE;
    static final int LEFT=KEYCODE_DPAD_LEFT, RIGHT=KEYCODE_DPAD_RIGHT, OK=KEYCODE_DPAD_CENTER, UP=KEYCODE_DPAD_UP;
    final RemoteKeysService s=new RemoteKeysService();
    final Handler main=new Handler();
    final MiniPlayerKeys keys=new MiniPlayerKeys(s,main);
    final InputManager im=s.im;
    final String pkg;
    final AccessibilityNodeInfo root;
    final List<KeyEvent> events=im.attempts;

    Checks(String pkg) {
        this.pkg=pkg;
        s.owner=s.pm.pkg=pkg;
        s.pm.info.uid=im.expectedUid=SOOP.equals(pkg)?10074:10072;
        s.am.top.topActivity = new ComponentName(pkg,SOOP.equals(pkg)?
            "ui.activity.vod.VodVideoActivity":LF+".ui.player.PlayerActivity");
        s.root=root=node("root");
    }

    AccessibilityNodeInfo node(String name){return new AccessibilityNodeInfo(pkg,name);}
    AccessibilityNodeInfo focus(String id){return root.focus=node(id);}
    AccessibilityNodeInfo button(String id){
        root.nodes.clear();
        AccessibilityNodeInfo b=node(id);
        root.nodes.add(b);
        return b;
    }
    static KeyEvent event(int code){
        int scan=code==RW ? 168 : code==FF ? 208 : code==TOGGLE ? 164 : code==KEYCODE_PROG_BLUE ? 401 : 0;
        long t=SystemClock.uptimeMillis();
        return new KeyEvent(t,t,ACTION_DOWN,code,0,0,3,scan,0,InputDevice.SOURCE_DPAD);
    }
    boolean key(int cmd){return key(cmd,cmd);}
    boolean key(int cmd,int physical){
        KeyEvent e=event(physical);
        assert !MiniPlayerKeys.translated(e);
        keys.userPress(e);
        return keys.handle(pkg,cmd,e);
    }
    void noPending(){
        assert main.idle() : "asynchronous work left behind";
        assert im.globalCalls==0 : "untargeted fallback called";
    }
    void order(int... codes){
        int i=0;
        for(int code:codes){
            assert i<events.size() : "missing key "+code+" at "+i+" of "+events.size();
            long t=events.get(i).down;
            int downs=(code==LEFT||code==RIGHT)?2:1;
            for(int j=0;j<=downs;j++){
                KeyEvent k=events.get(i++);
                assert k.code==code && k.action==(j==downs?ACTION_UP:ACTION_DOWN) : "bad key at "+i;
                assert k.down==t && k.when>=t && k.repeat==(j==downs?0:j) : "bad repeat "+i;
                assert MiniPlayerKeys.translated(k) && k.source==InputDevice.SOURCE_DPAD;
            }
        }
        assert events.size()==i : "bad event count "+events.size()+", wanted "+i;
        assert im.globalCalls==0;
    }
    static void queue(){
        Checks c=new Checks(SOOP);
        c.focus("main_container");
        assert c.key(TOGGLE);
        c.main.advance(0); c.order(UP);
        assert c.key(RW)&&c.key(FF);
        c.root.focus=null;
        c.main.advance(241); c.order(UP);
        c.focus("seek_bar").visible=false; // SOOP clips the keyboard-focused bar within the mini window.
        c.main.advance(1000); c.order(UP,OK,LEFT,RIGHT); c.noPending();
        c=new Checks(SOOP);
        c.focus("seek_bar");
        assert c.key(FF,KEYCODE_PROG_BLUE);
        c.main.advance(0);
        c.order(RIGHT); c.noPending();
        c=new Checks(SOOP);
        c.focus("main_container"); assert c.key(TOGGLE);
        c.main.advance(2000);
        c.focus("seek_bar"); c.main.advance(600);
        c.order(UP); c.noPending();
        System.out.println("PASS SOOP controls open once, poll missing focus, FIFO center/left/right, clipped timeline, aliases and timeout");
    }
    static void queuedToggle(){
        Checks c=new Checks(SOOP);
        c.focus("iv_chat_icon"); assert c.key(TOGGLE);
        c.main.advance(250); c.order(KEYCODE_DPAD_DOWN);
        c.focus("seek_bar"); c.main.advance(200);
        c.order(KEYCODE_DPAD_DOWN,OK); c.noPending();
        c=new Checks(SOOP);
        c.focus("main_container"); assert c.key(FF);
        c.main.advance(30); c.focus("iv_chat_icon"); c.main.advance(260);
        c.focus("seek_bar"); c.main.advance(600);
        c.order(UP,KEYCODE_DPAD_DOWN,RIGHT); c.noPending();
        c=new Checks(SOOP);
        c.focus("iv_chat_icon"); assert c.key(TOGGLE);
        c.main.advance(2000); c.order(KEYCODE_DPAD_DOWN); c.noPending();
        System.out.println("PASS SOOP chat button goes down once, toggle only on timeline");
        c=new Checks(SOOP);
        c.s.direct=true; c.focus("main_container").focused=true;
        assert c.key(TOGGLE); c.main.advance(10);
        c.focus("seek_bar").focused=true; c.main.advance(500);
        c.order(UP,OK); c.noPending();
        c.focus("seek_bar").focused=true; assert c.key(FF);
        c.root.focus.window++; c.main.advance(500);
        c.order(UP,OK); c.noPending();
        System.out.println("PASS direct focus lookup rechecks the same SOOP window");
        c=new Checks(SOOP);
        c.focus("main_container");
        assert c.key(RW);
        c.main.advance(0);
        c.order(UP);
        c.main.advance(60);
        assert c.key(TOGGLE);
        c.keys.userPress(event(KEYCODE_VOLUME_UP));
        assert c.key(FF);
        c.focus("seek_bar");
        c.main.advance(1000); c.order(UP,LEFT,OK,RIGHT); c.noPending();

        c=new Checks(SOOP);
        c.focus("seek_bar");
        assert c.key(FF)&&c.key(TOGGLE)&&c.key(RW)&&c.key(TOGGLE);
        c.main.advance(1400); c.order(RIGHT,OK,LEFT,OK); c.noPending();

        c=new Checks(SOOP);
        c.focus("seek_bar");
        assert c.key(RW)&&c.key(TOGGLE);
        c.main.advance(0); c.order(LEFT);
        c.s.am.top.taskId++;
        c.main.advance(750); c.order(LEFT); c.noPending();
        System.out.println("PASS SOOP toggle preserves pending seek, volume doesn't cancel, changing task cancels remaining presses");
    }
    static void failure(){
        for(int fail:new int[]{1,2,3,-1}){
            Checks c=new Checks(SOOP);
            c.focus("seek_bar");
            if(fail==-1)c.im.raise=2;
            else c.im.fail=fail;
            assert c.key(FF)&&c.key(RW);
            c.main.advance(1000);
            if(fail==1)assert c.events.size()==1 && c.events.get(0).action==ACTION_DOWN;
            else c.order(RIGHT); // Even a rejected or throwing repeat must be followed by UP.
            c.noPending();
        }
        System.out.println("PASS UID-only dispatch, failures never retarget, key up after denied repeat");
    }
    static void pendingFocus(){
        Checks c=new Checks(SOOP);
        assert c.key(RW) && c.key(TOGGLE);
        c.main.advance(500); c.order();
        c.focus("seek_bar").visible=false;
        c.main.advance(600); c.order(LEFT,OK); c.noPending();

        // A late first match must not expire the following command during the 150 ms gap.
        c=new Checks(SOOP);
        assert c.key(FF) && c.key(RW);
        c.main.advance(1180); c.order();
        c.focus("seek_bar");
        c.main.advance(300); c.order(RIGHT,LEFT); c.noPending();

        c=new Checks(SOOP);
        assert c.key(FF);
        c.main.advance(1500);
        c.focus("seek_bar"); c.main.advance(500); c.order(); c.noPending();

        c=new Checks(SOOP);
        assert c.key(TOGGLE); c.main.advance(100);
        c.keys.reset();
        c.focus("seek_bar"); c.main.advance(500); c.order(); c.noPending();
        c.root.window=-1;
        assert !c.key(RW); c.order(); c.noPending();
        System.out.println("PASS SOOP delayed initial focus, empty-focus expiry, reset and invalid window");
    }
    static void laftel(){
        for(int k:new int[]{FF,RW}){
            Checks c=new Checks(LF);
            AccessibilityNodeInfo pause=c.button("exo_pause");
            assert !c.key(k); c.main.advance(5000);
            assert pause.clicks==0; c.order(); c.noPending();
            assert !c.key(TOGGLE);
            c.button("exo_play");
            assert !c.key(k); // Original event still goes through to the player.
            c.main.advance(160);
            pause=c.button("exo_pause");
            c.main.advance(140);
            assert pause.clicks==1;
            c.button("exo_play"); c.main.advance(5500);
            assert pause.clicks==1; c.order(); c.noPending();
            assert !c.key(k);
            pause=c.button("exo_pause"); pause.clickOK=false;
            c.main.advance(105);
            assert pause.clicks==1;
            c.order(KEYCODE_MEDIA_PAUSE);
            c.button("exo_play"); c.main.advance(5000); c.noPending();
        }
        Checks c=new Checks(LF);
        c.button("exo_play");
        assert c.key(FF,KEYCODE_MEDIA_NEXT);
        c.order(FF);
        c.root.nodes.clear(); c.main.advance(3500);
        assert !c.key(RW);
        c.main.advance(1500);
        AccessibilityNodeInfo pause=c.button("exo_pause");
        c.main.advance(140); assert pause.clicks==1;
        c.button("exo_play"); c.main.advance(5000); c.noPending();
        pause=c.button("exo_pause"); c.main.advance(500);
        assert pause.clicks==0;
        c.order(FF);
        System.out.println("PASS Laftel playing vs paused, native passthrough, both directions, one-shot pause fallback, renewed deadline, expiry");
    }
    static void change(Checks c,int why){
        switch(why){
            case 0: c.s.owner=null;break;
            case 1: c.s.owner="another.video";break;
            case 2: c.s.am.top.taskId++;break;
            case 3: c.root.window++;break;
            case 4: c.s.am.top.topActivity.cls="ui.activity.live.LiveVideoActivity";break;
            case 5: c.s.am.top.topActivity.pkg="another.video";break;
            case 6: c.root.pkg="another.video";break;
            case 7: c.s.root=null;break;
            case 8: c.s.am.empty=true;break;
            case 9: c.s.am.top.topActivity=null;break;
            case 10:c.s.gone=true;break;
            case 11:c.keys.cancel();break;
            case 12:c.keys.userPress(event(KEYCODE_BACK));break;
            case 13:c.keys.userPress(event(OK));break;
            case 14:c.root.pkg=null;break;
            default:throw new AssertionError();
        }
    }
    static void controls(){
        for(int why=0;why<=14;why++){
            Checks c=new Checks(SOOP);
            c.focus("main_container");
            assert c.key(FF); c.main.advance(0); c.order(UP);
            c.focus("seek_bar"); change(c,why); c.main.advance(1300);
            c.order(UP); c.noPending();
            c=new Checks(LF);
            c.button("exo_play"); assert !c.key(RW);
            AccessibilityNodeInfo pause=c.button("exo_pause");
            change(c,why); c.main.advance(5000);
            assert pause.clicks==0 : why; c.order(); c.noPending();
        }
        for(String pkg:new String[]{LF,SOOP}) for(int i=0;i<3;i++){
            Checks c=new Checks(pkg);
            c.focus("seek_bar"); c.button("exo_play");
            if(i==0)c.s.pm.info.uid=9999;
            else if(i==1)c.s.pm.pkg="missing";
            else c.s.am.top.topActivity.cls="ui.activity.main.MainActivity";
            assert !c.key(FF); c.order(); c.noPending();
        }
        Checks c=new Checks(LF);
        c.button("exo_play");assert !c.key(FF);
        AccessibilityNodeInfo pause=c.button("exo_pause");
        assert !c.key(TOGGLE);
        c.main.advance(5000); assert pause.clicks==0; c.noPending();
        System.out.println("PASS owner, task, activity, window, lookup, UID, cancellation and user override guards");
    }
    static void unsafe(AccessibilityNodeInfo node,int why){
        switch(why){
            case 0:node.enabled=false;break;
            case 1:node.password=true;break;
            case 2:node.editable=true;break;
            case 3:node.pkg="another.video";break;
            case 4:node.window++;break;
            case 5:node.visible=false;break;
            default:throw new AssertionError();
        }
    }
    static void hidden(){
        for(int why=0;why<6;why++){
            Checks c=new Checks(LF);
            unsafe(c.button("exo_play"),why); assert !c.key(FF);
            AccessibilityNodeInfo pause=c.button("exo_pause");
            c.main.advance(5000);assert pause.clicks==0;
            c.order(); c.noPending();
            c.button("exo_play");assert !c.key(RW);
            pause=c.button("exo_pause"); unsafe(pause,why);
            c.main.advance(5000);assert pause.clicks==0;
            c.order(); c.noPending();
        }
        System.out.println("PASS hidden, disabled, password, editable, wrong-package or cross-window Laftel nodes ignored");
        for(String id:new String[]{"seek_bar","main_container","iv_chat_icon"}){
            for(int why=0;why<5;why++){
                Checks c=new Checks(SOOP);
                unsafe(c.focus(id),why);
                c.key(RW); c.main.advance(1000);
                assert c.events.isEmpty() : "unsafe SOOP "+id+" mode "+why;
                c.noPending();
            }
        }
        Checks c=new Checks(SOOP); c.focus("settings_button");
        c.key(TOGGLE); c.main.advance(1000); c.order(); c.noPending();
        c=new Checks(SOOP);
        c.focus("main_container"); assert c.key(TOGGLE);
        c.main.advance(0); c.order(UP);
        c.focus("seek_bar").id="another.video:id/seek_bar";
        c.main.advance(300);
        // An explicit non-player focus must cancel, not wait for a later timeline.
        c.focus("seek_bar"); c.main.advance(1500);
        c.order(UP); c.noPending();
        System.out.println("PASS unrelated, disabled, password, editable, wrong-package and cross-window SOOP focus ignored");
    }
    public static void main(String[] args) {
        queue();failure();laftel();controls();queuedToggle();hidden();pendingFocus();
    }
}
