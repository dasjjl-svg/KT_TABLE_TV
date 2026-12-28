#!/usr/bin/env python3
"""Run the mini-player key tests offline with a JDK 9+ from JAVA_HOME or PATH."""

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
PRODUCTION = [SRC / n for n in ('MiniPlayerKeys.java', 'RemotePolicy.java')]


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
'android.view.InputEvent': '',
'android.view.InputDevice': 'public static final int SOURCE_DPAD=0x201;',
'android.view.KeyCharacterMap': 'public static final int VIRTUAL_KEYBOARD=-1;',
'android.view.KeyEvent': """
    public static final int ACTION_DOWN=0,ACTION_UP=1,FLAG_FALLBACK=0x400,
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
    public int getKeyCode(){return code;}
    public int getFlags(){return flags;}
    public int getDeviceId(){return device;}
    public int getScanCode(){return scan;}
""",
'android.hardware.input.InputManager': """
    public int expectedUid,globalCalls,fail=-1,raise=-1;
    public final List<android.view.KeyEvent> attempts=new ArrayList<>();
    public boolean injectInputEvent(android.view.InputEvent e,int mode,int uid){
        assert uid>=10000 && uid==expectedUid : "wrong UID "+uid;
        assert mode==0 : "blocking dispatch";
        attempts.add((android.view.KeyEvent)e);
        if(attempts.size()==raise)throw new SecurityException("denied");
        return attempts.size()!=fail;
    }
    public boolean injectInputEvent(android.view.InputEvent e,int mode){
        globalCalls++;return false;
    }
""",
'android.view.accessibility.AccessibilityEvent': '',
'android.view.accessibility.AccessibilityNodeInfo': """
    public static final int FOCUS_INPUT=1,ACTION_CLICK=16;
    public int window=18,clicks;
    public String pkg,id;
    public boolean enabled=true,visible=true,password,editable,clickOK=true;
    public AccessibilityNodeInfo focus;
    public boolean focused;
    public boolean isFocused(){return focused;}
    public final List<AccessibilityNodeInfo> nodes=new ArrayList<>();
    public AccessibilityNodeInfo(String p,String name){pkg=p;id=p+":id/"+name;}
    public int getWindowId(){return window;}
    public String getPackageName(){return pkg;}
    public String getViewIdResourceName(){return id;}
    public boolean isEnabled(){return enabled;}
    public boolean isVisibleToUser(){return visible;}
    public boolean isPassword(){return password;}
    public boolean isEditable(){return editable;}
    public AccessibilityNodeInfo findFocus(int kind){assert kind==FOCUS_INPUT;return focus;}
    public List<AccessibilityNodeInfo> findAccessibilityNodeInfosByViewId(String id){
        List<AccessibilityNodeInfo> matches=new ArrayList<>();
        for(AccessibilityNodeInfo child:nodes)if(id.equals(child.id))matches.add(child);
        return matches;
    }
    public boolean performAction(int action){assert action==ACTION_CLICK;clicks++;return clickOK;}
""",
PKG+'.MiniPlayback': """
    interface LocalPlayer {
        boolean handle(String owner,int command,android.view.KeyEvent original);
    }
""",
PKG+'.VodFocus': """
    // Supply deterministic results to the key queue. VodFocus has separate event tests.
    private static final String SOOP="kr.co.afreecatv.atv";
    private final RemoteKeysService service;
    VodFocus(RemoteKeysService service,android.os.Handler main){this.service=service;}
    void event(android.view.accessibility.AccessibilityEvent event){}
    void opening(int window){}
    void cancel(){}
    void reset(){}
    int activeWindow(){
        android.view.accessibility.AccessibilityNodeInfo root=service.root;
        if(service.gone || root==null || !SOOP.equals(root.getPackageName()))return -1;
        return root.getWindowId()>=0 ? root.getWindowId() : -1;
    }
    String focused(int window){
        if(window<0 || activeWindow()!=window)return "";
        android.view.accessibility.AccessibilityNodeInfo node=service.findFocus(
                android.view.accessibility.AccessibilityNodeInfo.FOCUS_INPUT);
        if(node==null)node=service.root.focus;
        if(node==null)return null;
        if(!node.isEnabled() || node.isPassword() || node.isEditable()
                || !SOOP.equals(node.getPackageName()) || node.getWindowId()!=window)return "";
        // A keyboard-focused timeline can be clipped in a freeform window.
        String id=node.getViewIdResourceName();
        if((SOOP+":id/seek_bar").equals(id) || (SOOP+":id/main_container").equals(id)
                || (SOOP+":id/iv_chat_icon").equals(id))return id;
        return "";
    }
""",
PKG+'.RemoteKeysService': """
    final android.content.pm.PackageManager pm=new android.content.pm.PackageManager();
    final android.app.ActivityManager am=new android.app.ActivityManager();
    final android.hardware.input.InputManager im=new android.hardware.input.InputManager();
    android.view.accessibility.AccessibilityNodeInfo root;
    String owner;
    boolean gone;
    String mediaOwner(){return owner;}
    public android.content.pm.PackageManager getPackageManager(){return pm;}
    public <T> T getSystemService(Class<T> c){return c.cast(c==android.app.ActivityManager.class ? am : im);}
    public void clearCache(){}
    boolean direct;
    public android.view.accessibility.AccessibilityNodeInfo findFocus(int f) {
        return direct && root!=null ? root.findFocus(f) : null;
    }
    public android.view.accessibility.AccessibilityNodeInfo getRootInActiveWindow(int f){
        if(gone)throw new IllegalStateException("window exited");
        return root;
    }
""",
}



def main():
    javac, java = jdk_tools()
    digests = {p: sha256(p.read_bytes()).hexdigest() for p in PRODUCTION}
    for path, digest in digests.items():
        print(path.name, digest, flush=True)

    with TemporaryDirectory(prefix='mini-player-keys-') as tmp:
        out = Path(tmp)
        for qualified, body in STUBS.items():
            pkg, cls = qualified.rsplit('.', 1)
            parent = ' extends InputEvent' if cls == 'KeyEvent' else ''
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
