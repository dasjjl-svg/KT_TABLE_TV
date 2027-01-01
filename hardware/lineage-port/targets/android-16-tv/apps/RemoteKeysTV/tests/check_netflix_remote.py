"""Offline smoke test of the production navigator with an in-memory window, clock and D-pad."""
import subprocess
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET

sources = Path(__file__).resolve().parents[1] / "src/org/ct1105/remotekeys/tv"
service = ET.parse(Path(__file__).resolve().parents[1] / "res/xml/remote_keys.xml").getroot()
flags = service.attrib["{http://schemas.android.com/apk/res/android}accessibilityFlags"].split("|")
assert {"flagRequestFilterKeyEvents", "flagReportViewIds"}.issubset(flags)
packages = service.attrib["{http://schemas.android.com/apk/res/android}packageNames"].split(",")
assert {"com.netflix.mediaclient", "com.coupang.mobile.play"}.issubset(packages)
jdk = Path('/opt/homebrew/opt/openjdk/bin')
pkg = 'org.ct1105.remotekeys.tv'
classes = {
'android.os.SystemClock': '''
    public static long now = 1000;
    public static long uptimeMillis() {return now;}
''',
'android.os.Handler': '''
    Map<Runnable,Long> timers = new HashMap<>();
    public void removeCallbacks(Runnable r) {timers.remove(r);}
    public boolean hasCallbacks(Runnable r) {return timers.containsKey(r);}
    public void postDelayed(Runnable r,long t){postAtTime(r,SystemClock.now+t);}
    public void postAtTime(Runnable r,long t){timers.put(r,t);}
    public void advance(int delta){
        SystemClock.now += delta;
        for (Runnable r : new ArrayList<>(timers.keySet())) {
            if (timers.getOrDefault(r,Long.MAX_VALUE)<=SystemClock.now){timers.remove(r);r.run();}
        }
    }
''',
'android.graphics.Rect': '''
    public int left,top,right,bottom;
    public Rect(){}
    public Rect(int l,int t,int r,int b){left=l;top=t;right=r;bottom=b;}
    public void set(Rect v){left=v.left;top=v.top;right=v.right;bottom=v.bottom;}
    public int width(){return right-left;}
    public int height(){return bottom-top;}
    public int centerX(){return (left+right)/2;}
    public int centerY(){return (top+bottom)/2;}
    public boolean isEmpty(){return left>=right||top>=bottom;}
    public void setEmpty(){left=right=top=bottom=0;}
    public boolean contains(int x,int y){return x>=left&&x<right&&y>=top&&y<bottom;}
    public boolean intersect(Rect b){
        left=Math.max(left,b.left);right=Math.min(right,b.right);
        top=Math.max(top,b.top);bottom=Math.min(bottom,b.bottom);
        return !isEmpty();
    }
    public boolean equals(Object o){Rect r=(Rect)o;return left==r.left&&right==r.right&&top==r.top&&bottom==r.bottom;}
    public int hashCode(){return 31*left+top+right*17+bottom;}
''',
'android.graphics.Path': '''
    public int x,y;
    public void moveTo(float x,float y){this.x=(int)x;this.y=(int)y;}
    public void lineTo(float x,float y){}
''',
'android.util.SparseLongArray': '''
    Map<Integer,Long> m=new HashMap<>();
    public long get(int key,long d){return m.getOrDefault(key,d);}
    public void put(int k,long v){m.put(k,v);}
    public void clear(){m.clear();}
    public void delete(int k){m.remove(k);}
''',
'android.view.InputDevice': '''
    public static final int SOURCE_DPAD=513;
    public String getName(){return "hix5hd2-ir";}
''',
'android.view.KeyEvent': '''
    public static final int ACTION_DOWN=0,ACTION_UP=1,KEYCODE_DPAD_UP=19,KEYCODE_DPAD_DOWN=20,
        KEYCODE_DPAD_LEFT=21,KEYCODE_DPAD_RIGHT=22,KEYCODE_DPAD_CENTER=23,KEYCODE_ENTER=66,
        KEYCODE_NUMPAD_ENTER=160,KEYCODE_BACK=4,KEYCODE_MEDIA_PLAY_PAUSE=85,
        KEYCODE_MEDIA_PLAY=126,KEYCODE_MEDIA_PAUSE=127,KEYCODE_MEDIA_REWIND=89,KEYCODE_MEDIA_FAST_FORWARD=90;
    public int code,action,repeats;
    public boolean cancel;
    public long down;
    public int getKeyCode(){return code;}
    public int getAction(){return action;}
    public int getRepeatCount(){return repeats;}
    public boolean isCanceled(){return cancel;}
    public boolean isFromSource(int src){return true;}
    public long getDownTime(){return down;}
    public long getEventTime(){return android.os.SystemClock.now;}
    public InputDevice getDevice(){return new InputDevice();}
''',
'android.view.WindowManager': '''
    public WindowManager getMaximumWindowMetrics(){return this;}
    public android.graphics.Rect getBounds(){return new android.graphics.Rect(0,0,1920,1080);}
''',
'android.app.ActivityManager': '''
    public static class RunningTaskInfo {
        public int taskId=1;
        public String pkg="com.netflix.mediaclient",name="BrowseActivity";
        public RunningTaskInfo topActivity=this;
        public String getPackageName(){return pkg;}
        public String getClassName(){return name;}
    }
    public RunningTaskInfo t = new RunningTaskInfo();
    public List<RunningTaskInfo> getRunningTasks(int n){return Collections.singletonList(t);}
''',
'android.view.accessibility.AccessibilityEvent': '''
    public static final int TYPE_WINDOW_STATE_CHANGED=32;
    public int type=2048;
    public int getEventType(){return type;}
    public int getWindowId(){return 7;}
    public String pkg="com.netflix.mediaclient";
    public String getPackageName(){return pkg;}
''',
'android.view.accessibility.AccessibilityNodeInfo': '''
    public static final int FLAG_PREFETCH_DESCENDANTS_HYBRID=1,FOCUS_INPUT=2,ACTION_CLICK=16,
        ACTION_SCROLL_FORWARD=4096,ACTION_SCROLL_BACKWARD=8192;
    public static class AccessibilityAction {
        public static final AccessibilityAction ACTION_CLICK=new AccessibilityAction(),ACTION_SCROLL_LEFT=new AccessibilityAction(),
             ACTION_SCROLL_RIGHT=new AccessibilityAction(),ACTION_SCROLL_UP=new AccessibilityAction(),ACTION_SCROLL_DOWN=new AccessibilityAction();
        public int getId(){return 56;}
    }
    public String pkg="com.netflix.mediaclient";
    public int window=7, clicks=0,scrolls=0;
    public boolean clickable=true,scrollable=false,password=false,editable=false;
    public boolean focused,hidden,disabled,declineClick;
    public String viewId;
    public android.graphics.Rect rect;
    public AccessibilityNodeInfo input;
    public List<AccessibilityNodeInfo> children = new ArrayList<>();
    public List<AccessibilityAction> actions=new ArrayList<>();
    public AccessibilityNodeInfo(int x,int y,int w,int h){rect=new android.graphics.Rect(x,y,x+w,y+h);}
    public List<AccessibilityAction> getActionList(){return actions;}
    public String getPackageName(){return pkg;}
    public String getViewIdResourceName(){return viewId;}
    public boolean isVisibleToUser(){return !hidden;}
    public boolean isEnabled(){return !disabled;}
    public boolean isPassword(){return password;}
    public boolean isEditable(){return editable;}
    public boolean isClickable(){return clickable;}
    public boolean isScrollable(){return scrollable;}
    public boolean isFocused(){return focused;}
    public int getChildCount(){return children.size();}
    public AccessibilityNodeInfo getChild(int n){return children.get(n);}
    public void getBoundsInScreen(android.graphics.Rect r){r.set(rect);}
    public int getWindowId(){return window;}
    public AccessibilityNodeInfo findFocus(int f){return input;}
    public boolean performAction(int act){if(act==ACTION_CLICK){clicks++;return !declineClick;}scrolls++;return scrollable;}
''',
'android.accessibilityservice.GestureDescription': '''
    public int x,y;
    public static class StrokeDescription {
        android.graphics.Path path;
        public StrokeDescription(android.graphics.Path p,long s,long d){path=p;}
    }
    public static class Builder {
        GestureDescription gesture=new GestureDescription();
        public Builder addStroke(StrokeDescription s){gesture.x=s.path.x;gesture.y=s.path.y;return this;}
        public GestureDescription build(){return gesture;}
    }
''',
pkg+'.RemoteKeysService': '''
    android.app.ActivityManager am=new android.app.ActivityManager();
    android.view.accessibility.AccessibilityNodeInfo root=new android.view.accessibility.AccessibilityNodeInfo(490,120,1408,792);
    boolean ime,blocked,locked;
    int taps,tapX,tapY;
    public float density=2;
    public RemoteKeysService getResources(){return this;}
    public RemoteKeysService getDisplayMetrics(){return this;}
    boolean isUnlocked(){return !locked;}
    boolean keyboardOpen(){return ime;}
    boolean navigationBlocked(){return blocked;}
    int fits;
    boolean fitMobile(android.app.ActivityManager.RunningTaskInfo t){fits++;return true;}
    <T> T getSystemService(Class<T> c){return c.cast(c.isInstance(am)?am:new android.view.WindowManager());}
    android.view.accessibility.AccessibilityNodeInfo getRootInActiveWindow(int mode){return root;}
    void musicHint(String m){}
    boolean dispatchGesture(android.accessibilityservice.GestureDescription d,Object a,Object b){
        assert root.rect.contains(d.x,d.y);
        tapX=d.x;tapY=d.y;taps++;return true;
    }
''',
pkg+'.MusicFocusRing': '''
    static android.graphics.Rect selected;
    MusicFocusRing(RemoteKeysService r){}
    void show(android.graphics.Rect r){selected=new android.graphics.Rect();selected.set(r);}
    boolean isShowing(){return selected!=null;}
    void hide(){selected=null;}
''',
pkg+'.NetflixPlayback': '''
    static int last,calls;
    static boolean supported;
    NetflixPlayback(RemoteKeysService s,android.os.Handler h,java.util.function.BooleanSupplier active){}
    void cancel(){}
    boolean handle(int key){calls++;last=key;return supported;}
'''
}
test = '''
package org.ct1105.remotekeys.tv;
import android.os.*;
import android.view.*;
import android.view.accessibility.*;
import static android.view.KeyEvent.*;

class PlaybackSimulation {
    final Handler h=new Handler();
    final RemoteKeysService s=new RemoteKeysService();
    final MobileNavigator nav=new MobileNavigator(s,h);
    final AccessibilityNodeInfo root=s.root;
    final AccessibilityNodeInfo a=new AccessibilityNodeInfo(510,250,180,270);
    final AccessibilityNodeInfo b=new AccessibilityNodeInfo(705,250,180,270);
    KeyEvent down(int k) {
        h.advance(190);
        KeyEvent e=new KeyEvent();e.down=SystemClock.now;e.code=k;return e;
    }
    boolean up(KeyEvent e,int time) {h.advance(time);e.action=ACTION_UP;return nav.key(e);}
    boolean tap(int k) {
        KeyEvent e=down(k);boolean taken=nav.key(e);assert taken==up(e,50);return taken;
    }
    void run() {
        root.clickable=false;
        root.children.add(a);root.children.add(b);
        assert tap(KEYCODE_DPAD_RIGHT)&&MusicFocusRing.selected.equals(a.rect);
        assert tap(KEYCODE_DPAD_RIGHT)&&MusicFocusRing.selected.equals(b.rect);
        assert tap(KEYCODE_DPAD_CENTER)&&b.clicks==1&&a.clicks==0;
        assert tap(KEYCODE_DPAD_LEFT);
        KeyEvent held=down(KEYCODE_DPAD_CENTER);assert nav.key(held);
        assert up(held,700)&&s.taps==0&&a.clicks==0;
        assert tap(KEYCODE_DPAD_DOWN)&&tap(KEYCODE_DPAD_CENTER)&&s.taps==1;
        s.am.t.pkg="other";assert !tap(KEYCODE_BACK);
        assert !tap(KEYCODE_DPAD_RIGHT);
        s.am.t.pkg=root.pkg;s.ime=true;assert !tap(KEYCODE_DPAD_CENTER);
        s.ime=false;s.blocked=true;assert !tap(KEYCODE_DPAD_DOWN);
        s.blocked=false;s.locked=true;assert !tap(KEYCODE_DPAD_LEFT);
        s.locked=false;root.input=a;a.editable=true;assert !tap(KEYCODE_DPAD_DOWN);
        root.input=null;a.editable=false;
        assert tap(KEYCODE_DPAD_RIGHT);
        held=down(KEYCODE_DPAD_CENTER);assert nav.key(held);
        AccessibilityNodeInfo replacement=new AccessibilityNodeInfo(510,250,180,270);
        root.children.set(0,replacement);nav.event(new AccessibilityEvent());
        assert up(held,230)&&replacement.clicks==0&&s.taps==1;
        assert tap(KEYCODE_DPAD_CENTER)&&replacement.clicks==1;
        assert tap(KEYCODE_DPAD_RIGHT);
        held=down(KEYCODE_DPAD_CENTER);assert nav.key(held);
        root.pkg="other";assert up(held,40)&&replacement.clicks==1;
        root.pkg=s.am.t.pkg;
        assert tap(KEYCODE_DPAD_RIGHT);
        held=down(KEYCODE_DPAD_CENTER);assert nav.key(held);
        held.cancel=true;assert up(held,40)&&replacement.clicks==1;
        assert tap(KEYCODE_DPAD_RIGHT);
        root.scrollable=true;
        root.actions.add(AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_RIGHT);
        assert tap(KEYCODE_DPAD_RIGHT)&&root.scrolls==1;
        h.advance(340);
        root.actions.clear();root.scrollable=false;
        assert !tap(KEYCODE_DPAD_RIGHT);
        nav.clear();
        assert !nav.miniMedia(KEYCODE_MEDIA_FAST_FORWARD);
        s.am.t.name="PlayerActivity";NetflixPlayback.supported=true;
        assert nav.miniMedia(KEYCODE_MEDIA_REWIND)&&NetflixPlayback.last==KEYCODE_MEDIA_REWIND;
        assert nav.miniMedia(KEYCODE_MEDIA_PLAY_PAUSE)&&NetflixPlayback.last==KEYCODE_MEDIA_PLAY_PAUSE;
        assert nav.miniMedia(KEYCODE_MEDIA_FAST_FORWARD)&&NetflixPlayback.last==KEYCODE_MEDIA_FAST_FORWARD;
        assert tap(KEYCODE_DPAD_RIGHT)&&NetflixPlayback.last==KEYCODE_DPAD_RIGHT;
        int calls=NetflixPlayback.calls;
        held=down(KEYCODE_DPAD_LEFT);assert nav.key(held);
        held.repeats=1;h.advance(300);assert nav.key(held);
        held.repeats=2;h.advance(180);assert nav.key(held);
        assert up(held,65)&&NetflixPlayback.calls==calls+1;
        assert tap(KEYCODE_DPAD_LEFT)&&NetflixPlayback.calls==calls+2;
        assert tap(KEYCODE_DPAD_CENTER)&&NetflixPlayback.last==KEYCODE_DPAD_CENTER;
        NetflixPlayback.supported=false;
        assert tap(KEYCODE_DPAD_RIGHT)&&MusicFocusRing.selected.equals(replacement.rect);
        assert tap(KEYCODE_BACK)&&MusicFocusRing.selected==null;
        assert !tap(KEYCODE_BACK);
        System.out.println("Offline D-pad simulation passed: selection, click, long press, pointer, task/IME/lock/overlay guards, stale child, cancellation, scroll, player and native fallback.");
    }
    static final String PROFILE="promo_profile_gate_profile";
    static final String ADD="promo_profile_gate_add_profile", EDIT="promo_profile_gate_edit_profile";
    void profiles(boolean panel) {
        nav.clear();
        s.am.t.name="o.nGq";
        root.clickable=false;
        root.rect=panel ? new android.graphics.Rect(472,262,1880,1054)
                        : new android.graphics.Rect(0,0,1920,1080);
        int x=panel?984:768, y=panel?948:974;
        a.rect=new android.graphics.Rect(x-92,y-90,x+92,y+90);
        b.rect=new android.graphics.Rect(x+100,y-90,x+284,y+90);
        root.children.add(a);root.children.add(b);
        a.viewId=panel ? root.pkg+":id/"+PROFILE : PROFILE;
        b.viewId=ADD;
        a.focused=true;root.input=a;
        // Reproduce the observed direction + OK. ACTION_CLICK reports success
        // in this stub but does not leave the gate. Send exactly one tap instead.
        assert tap(KEYCODE_DPAD_DOWN)&&MusicFocusRing.selected.equals(a.rect);
        assert tap(KEYCODE_DPAD_CENTER);
        assert s.taps==1&&s.tapX==x&&s.tapY==y&&a.clicks==0 : "profile must get one center tap";
        h.advance(900);
        assert s.taps==1&&MusicFocusRing.selected==null;
        // First OK with Android focus already on the profile needs no arrow.
        assert tap(KEYCODE_ENTER)&&s.taps==2&&a.clicks==0;
        // An explicit D-pad choice takes precedence over the native focus.
        b.viewId=PROFILE;
        assert tap(KEYCODE_DPAD_DOWN)&&tap(KEYCODE_DPAD_RIGHT);
        assert tap(KEYCODE_NUMPAD_ENTER)&&s.taps==3&&s.tapX==x+192&&s.tapY==y&&b.clicks==0;
        // No first-press entry for a profile without native focus.
        a.focused=false;root.input=null;
        assert tap(KEYCODE_DPAD_CENTER)&&s.taps==3&&MusicFocusRing.selected.equals(a.rect);
        nav.clear();
        for(String id:new String[]{ADD,EDIT,null,"other:id/"+PROFILE,PROFILE+"_extra"}) {
            a.focused=true;root.input=a;a.viewId=id;
            int previous=a.clicks;
            assert tap(KEYCODE_DPAD_CENTER)&&s.taps==3&&a.clicks==previous;
            assert tap(KEYCODE_DPAD_CENTER)&&s.taps==3&&a.clicks==previous+1;
        }
        a.viewId=PROFILE;
        KeyEvent k=down(KEYCODE_DPAD_CENTER);assert nav.key(k);
        h.advance(60);k.repeats=1;assert nav.key(k)&&s.taps==3;
        assert up(k,25)&&s.taps==4&&s.tapX==x&&s.tapY==y;
        assert !nav.key(k)&&s.taps==4;
    }
    void staleProfiles() {
        nav.clear();
        root.clickable=false;
        root.children.add(a);
        a.focused=true;root.input=a;a.viewId=PROFILE;
        KeyEvent k=down(KEYCODE_DPAD_CENTER);assert nav.key(k);
        a.focused=false;root.input=null;
        assert up(k,85)&&s.taps==0&&a.clicks==0;
        a.focused=true;root.input=a;
        for(int change=0;change<10;change++) {
            nav.clear();
            assert tap(KEYCODE_DPAD_DOWN);
            k=down(KEYCODE_DPAD_CENTER);assert nav.key(k);
            if(change==0)a.viewId=ADD;
            if(change==1)a.rect.left+=20;
            if(change==2)root.window++;
            if(change==3)s.ime=true;
            if(change==4)a.disabled=true;
            if(change==5)a.hidden=true;
            if(change==6)s.am.t.pkg="other";
            if(change==7)k.cancel=true;
            if(change==8)s.locked=true;
            if(change==9)root.rect.left+=10;
            assert up(k,85)&&s.taps==0&&a.clicks==0 : "stale profile case "+change;
            a.viewId=PROFILE;a.rect.left=510;root.window=7;root.rect.left=490;
            s.ime=a.disabled=a.hidden=s.locked=false;s.am.t.pkg=root.pkg;
        }
        nav.clear();
        k=down(KEYCODE_DPAD_CENTER);assert nav.key(k);
        assert up(k,700)&&s.taps==0&&a.clicks==0&&MusicFocusRing.selected.width()==4;
        assert tap(KEYCODE_BACK)&&MusicFocusRing.selected==null;
    }
    void coupang(boolean panel) {
        String pkg="com.coupang.mobile.play";
        s.am.t.pkg=root.pkg=a.pkg=b.pkg=pkg;
        s.am.t.name="com.coupang.mobile.video.features.main.MainActivity";
        root.rect=panel ? new android.graphics.Rect(472,262,1880,1054)
                        : new android.graphics.Rect(0,0,1920,1080);
        root.clickable=false;
        // Synthetic grid. Deliberately put foreign and password nodes first.
        AccessibilityNodeInfo foreign=new AccessibilityNodeInfo(480,270,120,48);
        AccessibilityNodeInfo otherWindow=new AccessibilityNodeInfo(640,270,120,48);
        otherWindow.pkg=pkg;otherWindow.window++;
        AccessibilityNodeInfo pin=new AccessibilityNodeInfo(480,330,120,48);
        pin.pkg=pkg;pin.password=true;
        AccessibilityNodeInfo c=new AccessibilityNodeInfo(705,720,180,200);
        c.pkg=pkg;
        root.children.add(foreign);root.children.add(otherWindow);root.children.add(pin);
        a.rect=new android.graphics.Rect(510,400,690,670);
        b.rect=new android.graphics.Rect(705,400,885,670);
        root.children.add(a);root.children.add(b);root.children.add(c);
        assert tap(KEYCODE_DPAD_RIGHT)&&MusicFocusRing.selected.equals(a.rect);
        assert tap(KEYCODE_DPAD_RIGHT)&&MusicFocusRing.selected.equals(b.rect);
        assert tap(KEYCODE_DPAD_DOWN)&&MusicFocusRing.selected.equals(c.rect);
        assert tap(KEYCODE_DPAD_UP)&&MusicFocusRing.selected.equals(b.rect);
        assert tap(KEYCODE_DPAD_CENTER)&&b.clicks==1&&a.clicks==0&&c.clicks==0;
        assert tap(KEYCODE_DPAD_LEFT);
        assert tap(KEYCODE_DPAD_RIGHT);
        root.scrollable=true;
        root.actions.add(AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_RIGHT);
        assert tap(KEYCODE_DPAD_RIGHT)&&root.scrolls==1;
        AccessibilityEvent changed=new AccessibilityEvent();changed.pkg=pkg;
        nav.event(changed);h.advance(360);
        assert MusicFocusRing.selected.equals(b.rect);
        // Even recycled task/window numbers cannot transfer a press across apps.
        KeyEvent held=down(KEYCODE_DPAD_CENTER);assert nav.key(held);
        root.pkg=s.am.t.pkg="com.netflix.mediaclient";
        assert up(held,50)&&b.clicks==1&&s.taps==0;
        root.pkg=pkg;
        assert !tap(KEYCODE_DPAD_CENTER);
        s.am.t.pkg=pkg;
        s.ime=true;assert !tap(KEYCODE_DPAD_DOWN);s.ime=false;
        root.input=pin;assert !tap(KEYCODE_DPAD_RIGHT);root.input=null;
        s.blocked=true;assert !tap(KEYCODE_DPAD_RIGHT);s.blocked=false;
        s.locked=true;assert !tap(KEYCODE_DPAD_CENTER);s.locked=false;
        s.am.t.name="com.coupang.mobile.video.features.profile.ProfileActivity";
        a.focused=true;a.viewId=PROFILE;
        assert tap(KEYCODE_DPAD_CENTER)&&a.clicks==0&&s.taps==0;
        assert tap(KEYCODE_DPAD_CENTER)&&a.clicks==1&&s.taps==0;
        s.am.t.name="com.coupang.mobile.video.features.player.CouplayPlayerActivity";
        NetflixPlayback.supported=true;
        int calls=NetflixPlayback.calls;
        assert !nav.miniMedia(KEYCODE_MEDIA_REWIND);
        assert !tap(KEYCODE_MEDIA_PLAY_PAUSE);
        assert tap(KEYCODE_DPAD_RIGHT)&&tap(KEYCODE_DPAD_CENTER)&&a.clicks==2;
        assert NetflixPlayback.calls==calls;
        held=down(KEYCODE_DPAD_CENTER);assert nav.key(held);
        assert up(held,710)&&s.taps==0;
        assert tap(KEYCODE_DPAD_RIGHT)&&tap(KEYCODE_DPAD_CENTER)&&s.taps==1;
        assert s.tapX>root.rect.centerX()&&s.tapY==root.rect.centerY();
        assert tap(KEYCODE_BACK)&&MusicFocusRing.selected==null;
        assert foreign.clicks==0&&otherWindow.clicks==0&&pin.clicks==0;
        a.declineClick=true;
        assert tap(KEYCODE_DPAD_RIGHT)&&tap(KEYCODE_DPAD_CENTER);
        assert a.clicks==3&&s.taps==2&&s.tapX==a.rect.centerX()&&s.tapY==a.rect.centerY();
        changed.type=AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED;
        nav.event(changed);
        s.am.t.pkg="com.netflix.mediaclient";
        h.advance(160);
        assert s.fits==0;
        s.am.t.pkg=pkg;
        nav.event(changed);
        h.advance(160);
        assert s.fits==1;
        root.children.clear();
        assert tap(KEYCODE_DPAD_DOWN)&&MusicFocusRing.selected.width()==4;
        assert tap(KEYCODE_BACK)&&!tap(KEYCODE_BACK);
        nav.clear();
    }
    public static void main(String[] args){
        new PlaybackSimulation().run();
        new PlaybackSimulation().profiles(false);
        new PlaybackSimulation().profiles(true);
        new PlaybackSimulation().staleProfiles();
        new PlaybackSimulation().coupang(false);
        new PlaybackSimulation().coupang(true);
        System.out.println("PASS Coupang simulated panel/full: grid, click, tap fallback, scroll, pointer, deferred resize, app switch, IME, lock, PIN and Netflix transport isolation");
        System.out.println("Offline profile gates passed: full and panel, one tap, native focus, second profile, add/edit exclusions, guards, hold.");
    }
}
'''
with tempfile.TemporaryDirectory() as target:
    t=Path(target)
    for fqcn, body in classes.items():
        namespace, name=fqcn.rsplit('.',1)
        (t/(name+'.java')).write_text('package '+namespace+'; import java.util.*; public class '+name+'{'+body+'}')
    (t/'PlaybackSimulation.java').write_text(test)
    production = [sources/(n+'.java') for n in ('MobileNavigationPolicy','MobileNavigator','MobileTargets')]
    subprocess.run([jdk/'javac','-Xlint:-options','--release','8','-encoding','UTF-8','-d',t,*t.glob('*.java'),*production],check=True)
    subprocess.run([jdk/'java','-ea','-cp',t,pkg+'.PlaybackSimulation'],check=True)
