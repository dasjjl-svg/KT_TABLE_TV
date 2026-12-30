#!/usr/bin/env python3
"""Exercise the IR volume and mini-window handlers with a deterministic Android clock."""
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
live = runpy.run_path(str(HERE.parent / 'live_panel/run.py'))
PKG = live['PKG']
source = live['SRC']
stubs = {name: live['STUBS'][name] for name in (
    'android.os.SystemClock', 'android.os.Handler', 'android.util.Log', 'android.content.ComponentName')}
stubs.update({
    'android.view.InputDevice': '''
        public static boolean connected = true;
        public static InputDevice getDevice(int id){return connected ? new InputDevice(id) : null;}
        private final int id;
        InputDevice(int id){this.id=id;}
        public String getName(){return id==3 ? "hix5hd2-ir" : "ct1105-keys";}
    ''',
    'android.view.KeyEvent': '''
        public static final int ACTION_DOWN=0, ACTION_UP=1, KEYCODE_VOLUME_UP=24,
            KEYCODE_VOLUME_DOWN=25, KEYCODE_VOLUME_MUTE=164, KEYCODE_DPAD_LEFT=21,
            KEYCODE_DPAD_RIGHT=22, KEYCODE_DPAD_UP=19, KEYCODE_DPAD_DOWN=20,
            KEYCODE_DPAD_CENTER=23, KEYCODE_BACK=4, KEYCODE_ENTER=66, KEYCODE_NUMPAD_ENTER=160;
        public int key, action, count, device=3;
        public long time;
        public boolean canceled;
        public KeyEvent(int k, long t){key=k;time=t;}
        public int getKeyCode(){return key;}
        public int getAction(){return action;}
        public int getRepeatCount(){return count;}
        public long getDownTime(){return time;}
        public boolean isCanceled(){return canceled;}
        public int getDeviceId(){return device;}
        public InputDevice getDevice(){return InputDevice.getDevice(device);}
    ''',
    'android.media.AudioManager': '''
        public static final int STREAM_MUSIC=3, MODE_NORMAL=0, ADJUST_TOGGLE_MUTE=101,
            ADJUST_RAISE=1, ADJUST_LOWER=-1;
        public int level=10, mode, calls;
        public boolean muted, fixed, blocked;
        public int getStreamVolume(int s){return level;}
        public int getStreamMinVolume(int s){return 0;}
        public int getStreamMaxVolume(int s){return 25;}
        public boolean isVolumeFixed(){return fixed;}
        public int getMode(){return mode;}
        public void adjustStreamVolume(int s,int dir,int flags){
            assert s==STREAM_MUSIC && flags==0;
            calls++;
            if(blocked)return;
            if(dir==ADJUST_TOGGLE_MUTE)muted=!muted;
            else level=Math.min(25,Math.max(0,level+dir));
        }
    ''',
    PKG+'.VolumeHud': '''
        VolumeHud(RemoteKeysService s,android.os.Handler h){}
        void changed(){}
        void hide(){}
    ''',
    'android.graphics.Rect': '''
        public int left,top,right,bottom;
        public Rect(){}
        public Rect(int l,int t,int r,int b){left=l;top=t;right=r;bottom=b;}
        public int width(){return right-left;}
        public int height(){return bottom-top;}
        public boolean isEmpty(){return width()<=0 || height()<=0;}
        public boolean contains(Rect a){return left<=a.left && top<=a.top && right>=a.right && bottom>=a.bottom;}
        public boolean equals(Object v){return v instanceof Rect && contains((Rect)v) && ((Rect)v).contains(this);}
    ''',
    'android.graphics.Bitmap': '',
    'android.graphics.drawable.Drawable': '',
    'android.graphics.drawable.BitmapDrawable': 'public BitmapDrawable(Object res,Object icon){}',
    'android.view.WindowManager': '''
        public WindowManager getMaximumWindowMetrics(){return this;}
        public android.graphics.Rect getBounds(){return new android.graphics.Rect(0,0,1920,1080);}
    ''',
    'android.app.ActivityManager': '''
        public static class RunningTaskInfo {
            public android.content.ComponentName topActivity, baseActivity;
            public int taskId=518, displayId, mode=5;
            public final RunningTaskInfo configuration=this, windowConfiguration=this;
            public android.window.WindowContainerToken token=new android.window.WindowContainerToken();
            public int getActivityType(){return 1;}
            public int getWindowingMode(){return mode;}
            public android.graphics.Rect frame=new android.graphics.Rect(472,262,1880,1054);
            public android.graphics.Rect getBounds(){return frame;}
        }
        public final RunningTaskInfo top=new RunningTaskInfo();
        public List<RunningTaskInfo> getRunningTasks(int n){return Collections.singletonList(top);}
    ''',
    'android.app.ActivityTaskManager': '''
        public static final ActivityTaskManager instance=new ActivityTaskManager();
        public static ActivityTaskManager getInstance(){return instance;}
        public int task=-1;
        public android.graphics.Rect frame;
        public void resizeTask(int id,android.graphics.Rect rect){
            assert task==-1 : "duplicate resize";
            task=id;
            frame=rect;
        }
    ''',
    'android.window.WindowContainerToken': '',
    'android.window.WindowContainerTransaction': '''
        public WindowContainerToken token;
        public int mode;
        public android.graphics.Rect bounds;
        public void setWindowingMode(WindowContainerToken t,int m){token=t;mode=m;}
        public void setBounds(WindowContainerToken t,android.graphics.Rect r){assert t==token;bounds=r;}
    ''',
    'android.window.WindowOrganizer': '''
        public static WindowContainerTransaction change;
        public void applyTransaction(WindowContainerTransaction t){
            assert change==null;
            change=t;
        }
    ''',
    'android.accessibilityservice.AccessibilityService': 'public static final int GLOBAL_ACTION_HOME=2;',
    'android.content.Context': 'public static final int RECEIVER_EXPORTED=2;',
    'android.content.BroadcastReceiver': '''
        public String getSentFromPackage(){return "org.ct1105.homepanel.tv";}
        public void onReceive(Context c,Intent i){}
    ''',
    'android.content.IntentFilter': 'public IntentFilter(String s){} public void addAction(String a){}',
    'android.content.Intent': '''
        public static final int FLAG_ACTIVITY_NEW_TASK=1;
        final String app;
        public Intent(String pkg){app=pkg;}
        public String getAction(){return "org.ct1105.homepanel.tv.action.APP_WINDOW";}
        public String getStringExtra(String key){return app;}
        public boolean hasExtra(String key){return false;}
        public boolean getBooleanExtra(String key,boolean b){return b;}
        public int[] getIntArrayExtra(String key){return new int[]{472,262,1880,1054};}
        public <T> T getParcelableExtra(String key,Class<T> cls){return null;}
        public Intent addFlags(int f){return this;}
    ''',
    'android.content.pm.PackageManager': '''
        public static final int PERMISSION_GRANTED=0;
        public static class NameNotFoundException extends Exception {}
        public android.graphics.drawable.Drawable getApplicationIcon(String s)throws NameNotFoundException{return null;}
        public android.content.Intent getLeanbackLaunchIntentForPackage(String s){return null;}
        public android.content.Intent getLaunchIntentForPackage(String s){return null;}
    ''',
    'android.os.Bundle': 'public void putInt(String k,int v){}',
    'android.app.ActivityOptions': '''
        public static ActivityOptions makeBasic(){return new ActivityOptions();}
        public void setLaunchBounds(android.graphics.Rect b){}
        public android.os.Bundle toBundle(){return new android.os.Bundle();}
    ''',
    PKG+'.RemoteKeysService': '''
        final android.media.AudioManager audio=new android.media.AudioManager();
        final android.app.ActivityManager am=new android.app.ActivityManager();
        final android.view.WindowManager wm=new android.view.WindowManager();
        boolean unlocked=true;
        boolean isUnlocked(){return unlocked;}
        public <T> T getSystemService(Class<T> c){
            if(c.isInstance(audio))return c.cast(audio);
            if(c.isInstance(am))return c.cast(am);
            return c.cast(wm);
        }
        public android.content.pm.PackageManager getPackageManager(){return new android.content.pm.PackageManager();}
        public RemoteKeysService getResources(){return this;}
        public RemoteKeysService getDisplayMetrics(){return this;}
        public float density=2;
        public int checkSelfPermission(String p){return 0;}
        public void rememberArea(int[] r){}
        public android.graphics.Rect panelArea(){return am.top.getBounds();}
        public void registerReceiver(Object r,Object f,int flags){}
        public void unregisterReceiver(Object r){}
        public void startActivity(Object i,Object b){throw new AssertionError("relaunch");}
        public void performGlobalAction(int a){throw new AssertionError("unexpected HOME");}
    ''',
    PKG+'.WindowChrome': '''
        static Runnable expand;
        WindowChrome(RemoteKeysService service,Runnable enlarge,Runnable close){expand=enlarge;}
        void show(android.graphics.Rect area,int y,String title,android.graphics.drawable.Drawable icon){}
        void select(int choice){}
        void hide(){}
    ''',
})


def main():
    javac, java = live['jdk_tools']()
    with TemporaryDirectory(prefix='panel-controls-') as tmp:
        out = Path(tmp)
        for qualified, body in stubs.items():
            pkg, cls = qualified.rsplit('.', 1)
            parent = ' extends Drawable' if cls == 'BitmapDrawable' else ''
            (out / (cls + '.java')).write_text(
                f'package {pkg}; import java.util.*; public class {cls}{parent} {{\n{body}\n}}\n',
                encoding='utf-8')
        production = [source / (name + '.java') for name in
                      ('VolumeKeys', 'PanelWindow', 'RemotePolicy', 'NetflixNavigationPolicy')]
        subprocess.run([javac, '--release', '8', '-Xlint:-options', '-encoding', 'UTF-8', '-d', out,
                        *sorted(out.glob('*.java')), *production, HERE / 'Checks.java'], check=True)
        subprocess.run([java, '-ea', '-cp', out, PKG + '.Checks'], check=True)


if __name__ == '__main__':
    main()
