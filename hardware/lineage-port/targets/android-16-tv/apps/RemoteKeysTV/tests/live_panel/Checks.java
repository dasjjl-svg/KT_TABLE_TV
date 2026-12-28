package org.ct1105.remotekeys.tv;

import android.content.ComponentName;
import android.media.AudioPlaybackConfiguration;
import android.os.Handler;
import android.view.KeyEvent;
import static android.view.KeyEvent.*;

final class Checks {
    static final String SOOP="kr.co.afreecatv.atv", CHZZK="com.navercorp.game.android.community";
    static final String PAUSE="RemoteLivePause", HINT="RemoteLiveHint";
    static final int TOGGLE=KEYCODE_MEDIA_PLAY_PAUSE, UID=10321;
    final RemoteKeysService s=new RemoteKeysService();
    final Handler time=new Handler();
    final LivePanel panel=new LivePanel(s,time);
    final String pkg;
    final AudioPlaybackConfiguration live=add(UID), other=add(UID+1), paused=add(UID), alert=add(UID);

    Checks(String name){
        pkg=s.owner=s.pm.pkg=s.root.pkg=name;
        s.pm.info.uid=UID;
        s.am.top.topActivity=new ComponentName(pkg,SOOP.equals(pkg)
                ? "ui.activity.live.LiveVideoActivity" : pkg+".tv.ui.TvActivity");
        paused.state=3;
        alert.attributes.usage=5;
    }

    AudioPlaybackConfiguration add(int uid){
        AudioPlaybackConfiguration track=new AudioPlaybackConfiguration(uid,101+s.audio.tracks.size());
        s.audio.tracks.add(track);
        return track;
    }

    boolean key(int code,int action){
        return panel.beforeKey(new KeyEvent(101,102,action,code,0,0,1,0,0,0),action==ACTION_DOWN);
    }

    void held(){
        assert s.wm.shown.get(PAUSE).text.contains("일시정지");
        assert live.proxy.shape>0;
    }

    void clean(){
        assert s.wm.shown.isEmpty() && time.idle() : "stale overlay or callbacks";
        assert other.proxy.plays==0 && paused.proxy.plays==0 && alert.proxy.plays==0;
        for(AudioPlaybackConfiguration t:s.audio.tracks)
            assert t.proxy==null || t.proxy.shape<0 : "stale gain";
    }

    void cycle(int resume){
        assert panel.handle(pkg,TOGGLE);
        held();
        assert !key(KEYCODE_VOLUME_UP,ACTION_DOWN);
        assert panel.handle(pkg,KEYCODE_MEDIA_REWIND);
        assert s.wm.shown.get(HINT).text.contains("시간 이동");
        time.advance(1500);
        assert panel.handle(pkg,KEYCODE_MEDIA_FAST_FORWARD);
        time.advance(1200);
        assert s.wm.shown.size()==2;
        time.advance(1000);
        assert s.wm.shown.size()==1;
        held();
        assert live.proxy.plays==1 && live.proxy.renews>=7;
        if(resume==TOGGLE) assert panel.handle(pkg,TOGGLE);
        else {
            assert key(resume,ACTION_DOWN);
            assert key(resume,ACTION_UP);
            assert !key(resume,ACTION_UP);
        }
        panel.clear();
        clean();
        assert live.proxy.stops==1;
        assert panel.handle(pkg,KEYCODE_MEDIA_REWIND);
        assert s.wm.shown.containsKey(HINT) && live.proxy.plays==1;
        time.advance(2200);
        clean();
    }

    void cancel(int cause){
        assert panel.handle(pkg,TOGGLE);
        switch(cause){
            case 0: if (SOOP.equals(pkg)) s.am.top.topActivity=new ComponentName(pkg,"ui.activity.vod.VodVideoActivity");
                    else s.root.window++; break;
            case 1: s.am.top.taskId++; break;
            case 2: if (SOOP.equals(pkg)) s.am.top.topActivity=null;
                    else s.root=null; break;
            case 3: s.owner=null; break;
            case 4: s.audio.denied=true; break;
            case 5: live.state=3; break;
            case 6: panel.clear(); break;
            case 7: assert !key(KEYCODE_DPAD_DOWN,ACTION_DOWN); break;
            case 8: if (SOOP.equals(pkg)) s.am.top.taskId++; else s.root.window++;
                    assert !key(KEYCODE_BACK,ACTION_DOWN); break;
        }
        time.advance(500);
        clean();
        assert live.proxy.stops==1;
    }

    void reject(int cause){
        switch(cause){
            case 0: live.uid=-1; live.proxy=null; break;
            case 1: live.uid=UID+1; break;
            case 2: s.pm.info.uid=live.uid=1000; break;
            case 3: s.audio.denied=true; break;
            case 4: live.proxy=null; break;
            case 5: s.am.top.topActivity=new ComponentName(pkg,"NotLive"); break;
            case 6: if (SOOP.equals(pkg)) s.am.top.topActivity=new ComponentName("other","ui.activity.live.LiveVideoActivity");
                    else s.root.pkg="other"; break;
            case 7: s.owner="other"; break;
            case 8: s.wm.denied=true; break;
            case 9: add(UID).proxy.fail=true; break;
        }
        assert !panel.handle(pkg,TOGGLE);
        clean();
        if(cause<8) assert live.proxy==null || live.proxy.plays==0;
        else assert live.proxy.plays==1 && live.proxy.stops==1;
    }

    void replace(){
        assert panel.handle(pkg,TOGGLE);
        AudioPlaybackConfiguration next=add(UID);
        live.state=3;
        time.advance(500);
        assert live.proxy.stops==1 && next.proxy.plays==1;
        panel.clear();
        assert next.proxy.stops==1;
        clean();
    }

    public static void main(String[] args){
        for(String name:new String[]{SOOP,CHZZK}){
            for(int k:new int[]{TOGGLE,KEYCODE_DPAD_CENTER,KEYCODE_ENTER,KEYCODE_BACK,KEYCODE_MEDIA_PLAY}) {
                Checks check=new Checks(name);
                if(SOOP.equals(name))check.s.root=null;
                check.cycle(k);
            }
            System.out.println(name+" PASS pause, seek notice, five resume paths");
            for(int i=0;i<9;i++) new Checks(name).cancel(i);
            new Checks(name).replace();
            System.out.println(name+" PASS window/task/owner exit, release, player replacement");
            for(int i=0;i<10;i++) new Checks(name).reject(i);
            System.out.println(name+" PASS UID, activity, permissions, partial failure rollback");
        }
    }
}
