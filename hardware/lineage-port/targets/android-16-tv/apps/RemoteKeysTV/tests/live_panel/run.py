#!/usr/bin/env python3
"""Run the live-panel tests offline with a JDK 9+ from JAVA_HOME or PATH."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
PKG = 'org.ct1105.remotekeys.tv'
SRC = HERE.parents[1] / 'src' / PKG.replace('.', '/')
PRODUCTION = [SRC / n for n in ('LiveAudio.java', 'LivePanel.java', 'RemotePolicy.java')]


def jdk_tools():
    candidates = []
    if os.environ.get('JAVA_HOME'):
        candidates.append(Path(os.environ['JAVA_HOME']).expanduser() / 'bin')
    javac = shutil.which('javac')
    if javac:
        candidates.append(Path(javac).parent)
    if sys.platform == 'darwin':
        # /usr/bin/javac can be a launcher without a configured JDK.
        for prefix in ('/opt/homebrew', '/usr/local'):
            candidates.append(Path(prefix) / 'opt/openjdk/bin')
    for directory in candidates:
        compiler = shutil.which('javac', path=str(directory))
        java = shutil.which('java', path=str(directory))
        if not (compiler and java):
            continue
        version = subprocess.run([compiler, '-version'], capture_output=True, text=True)
        if version.returncode == 0 and 'javac 1.' not in version.stdout + version.stderr:
            return Path(compiler).absolute(), Path(java).absolute()
    raise SystemExit('Install JDK 9 or newer and set JAVA_HOME or put javac and java on PATH.')


STUBS = {
'android.os.SystemClock': """
    static long now=100000;
    public static long uptimeMillis(){return now;}
""",
'android.os.Handler': """
    static class Task { Runnable fn; long at; Task(Runnable f,long t){fn=f;at=t;} }
    final List<Task> q=new ArrayList<>();
    public boolean postDelayed(Runnable f,long delay){q.add(new Task(f,SystemClock.now+delay));return true;}
    public boolean post(Runnable f){return postDelayed(f,0);}
    public void removeCallbacks(Runnable f){q.removeIf(t -> t.fn==f);}
    public boolean hasCallbacks(Runnable f){return q.stream().anyMatch(t -> t.fn==f);}
    public void advance(long ms){
        long end=SystemClock.now+ms;
        int limit=500;
        while(!q.isEmpty()){
            Task t=Collections.min(q,Comparator.comparingLong(i -> i.at));
            if(t.at>end) break;
            if(--limit==0)throw new AssertionError("unbounded callback pump");
            SystemClock.now=t.at;
            q.remove(t);
            t.fn.run();
        }
        SystemClock.now=end;
    }
    public boolean idle(){return q.isEmpty();}
""",
'android.content.ComponentName': """
    public String pkg, cls;
    public ComponentName(String p,String c){pkg=p;cls=c;}
    public String getPackageName(){return pkg;}
    public String getClassName(){return cls;}
""",
'android.content.pm.ApplicationInfo': 'public int uid;',
'android.content.pm.PackageManager': """
    public static class NameNotFoundException extends Exception {}
    public final ApplicationInfo info=new ApplicationInfo();
    public String pkg;
    public ApplicationInfo getApplicationInfo(String p,int f)throws NameNotFoundException{
        if(!p.equals(pkg))throw new NameNotFoundException();
        return info;
    }
""",
'android.app.ActivityManager': """
    public static class RunningTaskInfo {
        public android.content.ComponentName topActivity;
        public int taskId=101;
    }
    public final RunningTaskInfo top=new RunningTaskInfo();
    public boolean empty;
    public List<RunningTaskInfo> getRunningTasks(int n){
        assert n==1;
        return empty ? Collections.emptyList() : Collections.singletonList(top);
    }
""",
'android.util.Log': """
    public static int d(String tag,String s){return 0;}
    public static int w(String tag,String s,Throwable t){return 0;}
""",
'android.view.KeyEvent': """
    public static final int ACTION_DOWN=0,ACTION_UP=1,KEYCODE_ENTER=66,KEYCODE_VOLUME_MUTE=164,
        KEYCODE_BACK=4,KEYCODE_DPAD_LEFT=21,KEYCODE_DPAD_RIGHT=22,KEYCODE_DPAD_CENTER=23,
        KEYCODE_DPAD_UP=19,KEYCODE_DPAD_DOWN=20,KEYCODE_VOLUME_UP=24,KEYCODE_VOLUME_DOWN=25,
        KEYCODE_MEDIA_PLAY_PAUSE=85,KEYCODE_MEDIA_NEXT=87,KEYCODE_MEDIA_PREVIOUS=88,
        KEYCODE_MEDIA_REWIND=89,KEYCODE_MEDIA_FAST_FORWARD=90,KEYCODE_MEDIA_PAUSE=127,
        KEYCODE_MEDIA_PLAY=126,KEYCODE_PROG_RED=183,KEYCODE_PROG_BLUE=186;
    public final long down,when;
    public final int action,code,repeat,device,scan,flags,source;
    public KeyEvent(long d,long t,int a,int k,int r,int meta,int dev,int s,int f,int src){
        down=d;when=t;action=a;code=k;repeat=r;device=dev;scan=s;flags=f;source=src;
    }
    public long getDownTime(){return down;}
    public int getAction(){return action;}
    public boolean isCanceled(){return false;}
    public int getKeyCode(){return code;}
    public int getFlags(){return flags;}
    public int getDeviceId(){return device;}
    public int getScanCode(){return scan;}
""",
'android.view.accessibility.AccessibilityNodeInfo': """
    public int window=18;
    public String pkg;
    public int getWindowId(){return window;}
    public String getPackageName(){return pkg;}
""",
'android.graphics.Color': 'public static final int WHITE=-1;',
'android.graphics.PixelFormat': 'public static final int TRANSLUCENT=-3;',
'android.graphics.Rect': """
    public int left=480,top=160,right=1440,bottom=700;
    public int width(){return right-left;}
    public int height(){return bottom-top;}
    public int centerX(){return (left+right)/2;}
""",
'android.graphics.drawable.GradientDrawable': """
    public void setColor(int c){}
    public void setCornerRadius(float r){}
""",
'android.util.TypedValue': 'public static final int COMPLEX_UNIT_SP=2;',
'android.view.Gravity': 'public static final int LEFT=3,TOP=48,CENTER=17;',
'android.view.View': """
    public View(Object ctx){}
    public void setBackground(Object bg){}
    public void setBackgroundColor(int color){}
    public void setGravity(int g){}
    public void setPadding(int a,int b,int c,int d){}
    public String text="";
""",
'android.widget.TextView': """
    public TextView(Object c){super(c);}
    public void setText(String s){text=s;}
    public void setTextSize(int unit,int size){}
    public void setTextColor(int c){}
""",
'android.widget.LinearLayout': """
    public LinearLayout(Object c){super(c);}
    public static final int VERTICAL=1;
    public void setOrientation(int o){}
    public void addView(android.view.View v,Object... p){text+=v.text;}
    public static class LayoutParams {
        public LayoutParams(int w,int h){}
        public void setMargins(int a,int b,int c,int d){}
    }
""",
'android.view.WindowManager': """
    public static class LayoutParams {
        public static final int TYPE_ACCESSIBILITY_OVERLAY=2032,
            FLAG_NOT_FOCUSABLE=8, FLAG_NOT_TOUCHABLE=16, FLAG_LAYOUT_IN_SCREEN=256;
        public int x,y,width,height,gravity,windowAnimations;
        public String name;
        public LayoutParams(int w,int h,int type,int flags,int fmt){
            assert type==TYPE_ACCESSIBILITY_OVERLAY;
            assert (flags&24)==24 : "overlay consumes input";
            width=w; height=h;
        }
        public void setTitle(String s){name=s;}
        public void setFitInsetsTypes(int t){}
    }
    public boolean denied;
    public Map<String,View> shown=new HashMap<>();
    public void addView(View v,LayoutParams lp){
        if(denied) throw new SecurityException();
        assert lp.x>=480 && lp.y>=160 && lp.x+lp.width<=1440 && lp.y+lp.height<=700;
        if(lp.name.equals("RemoteLivePause")) assert lp.width==960 && lp.height==540;
        assert !shown.containsKey(lp.name);
        shown.put(lp.name,v);
    }
    public void removeViewImmediate(View v){assert shown.values().remove(v);}
""",
'android.media.AudioAttributes': """
    public static final int USAGE_MEDIA=1;
    public int usage=USAGE_MEDIA;
    public int getUsage(){return usage;}
""",
'android.media.AudioManager': """
    public final List<AudioPlaybackConfiguration> tracks=new ArrayList<>();
    public boolean denied;
    public List<AudioPlaybackConfiguration> getActivePlaybackConfigurations(){
        if(denied)throw new SecurityException("audio denied");
        return new ArrayList<>(tracks);
    }
""",
'android.media.AudioPlaybackConfiguration': """
    public int uid,state=2,id;
    public AudioAttributes attributes=new AudioAttributes();
    public PlayerProxy proxy=new PlayerProxy();
    public AudioPlaybackConfiguration(int u,int i){uid=u;id=i;}
    public int getClientUid(){return uid;}
    public int getPlayerState(){return state;}
    public int getPlayerInterfaceId(){return id;}
    public PlayerProxy getPlayerProxy(){return proxy;}
    public AudioAttributes getAudioAttributes(){return attributes;}
""",
'android.media.VolumeShaper': """
    public static class Configuration {
        public static final int INTERPOLATOR_TYPE_LINEAR=1;
        public int id,flags,type;
        public long duration;
        public float[] t,gain;
        public Configuration(int i){id=i;}
        public static class Builder {
            final Configuration c=new Configuration(-1);
            public Builder setId(int i){c.id=i;return this;}
            public Builder setOptionFlags(int flags){c.flags=flags;return this;}
            public Builder setCurve(float[] t,float[] g){c.t=t;c.gain=g;return this;}
            public Builder setInterpolatorType(int type){c.type=type;return this;}
            public Builder setDuration(long d){c.duration=d;return this;}
            public Configuration build(){return c;}
        }
    }
    public static class Operation {
        public static final Operation PLAY=new Operation();
        int replace=-1;
        boolean terminate;
        public static class Builder {
            final Operation o=new Operation();
            public Builder replace(int id,boolean join){assert !join;o.replace=id;return this;}
            public Builder terminate(){o.terminate=true;return this;}
            public Operation build(){return o;}
        }
    }
""",
'android.media.PlayerProxy': """
    public int plays,renews,stops,shape=-1;
    public boolean fail;
    public void applyVolumeShaper(VolumeShaper.Configuration c,VolumeShaper.Operation op){
        if(fail)throw new IllegalStateException("player gone");
        assert c.id>0;
        if(op.terminate){
            assert c.id==shape && c.gain==null;
            stops++; shape=-1; return;
        }
        assert c.flags==2 && c.duration>900 && c.duration<=5000 : "need clock-based recovery";
        assert c.type==1 && c.gain[0]==0 && c.gain[c.gain.length-1]==1;
        assert c.gain[1]==0 && c.t[1]*c.duration>900 : "renewal too late";
        if(op==VolumeShaper.Operation.PLAY){
            assert shape<0 : "duplicate start";
            plays++; shape=c.id;
        }else{
            assert op.replace==shape && shape==c.id;
            renews++;
        }
    }
""",
PKG+'.RemoteKeysService': """
    final android.content.pm.PackageManager pm=new android.content.pm.PackageManager();
    final android.app.ActivityManager am=new android.app.ActivityManager();
    final android.media.AudioManager audio=new android.media.AudioManager();
    final android.view.WindowManager wm=new android.view.WindowManager();
    android.view.accessibility.AccessibilityNodeInfo root=new android.view.accessibility.AccessibilityNodeInfo();
    String owner;
    public void clearCache(){}
    String mediaOwner(){return owner;}
    public android.content.pm.PackageManager getPackageManager(){return pm;}
    public <T> T getSystemService(Class<T> c){
        if(c==android.app.ActivityManager.class)return c.cast(am);
        return c.cast(c==android.media.AudioManager.class ? audio : wm);
    }
    public android.view.accessibility.AccessibilityNodeInfo getRootInActiveWindow(int f){return root;}
    public android.graphics.Rect panelArea(){return new android.graphics.Rect();}
    public float density=1;
    public RemoteKeysService getResources(){return this;}
    public RemoteKeysService getDisplayMetrics(){return this;}
""",
}


def main():
    javac, java = jdk_tools()
    digests = {p: sha256(p.read_bytes()).hexdigest() for p in PRODUCTION}
    for path, digest in digests.items():
        print(path.name, digest, flush=True)

    with TemporaryDirectory(prefix='live-panel-') as tmp:
        out = Path(tmp)
        for qualified, body in STUBS.items():
            pkg, cls = qualified.rsplit('.', 1)
            parent = ' extends android.view.View' if pkg == 'android.widget' else ''
            (out / (cls + '.java')).write_text(
                f'package {pkg}; import java.util.*; public class {cls}{parent} {{\n{body}\n}}\n',
                encoding='utf-8')
        opts = [f'-Djava.io.tmpdir={tmp}', f'-Duser.home={tmp}']
        subprocess.run([javac, *['-J' + option for option in opts], '-Xlint:-options',
                        '--release', '8', '-encoding', 'UTF-8', '-d', out,
                        *sorted(out.glob('*.java')), *PRODUCTION, HERE / 'Checks.java'],
                       cwd=tmp, check=True)
        subprocess.run([java, *opts, '-ea', '-cp', out, PKG + '.Checks'], cwd=tmp, check=True)

    if any(sha256(path.read_bytes()).hexdigest() != value for path, value in digests.items()):
        raise SystemExit('Production sources changed during tests')


if __name__ == '__main__':
    main()
