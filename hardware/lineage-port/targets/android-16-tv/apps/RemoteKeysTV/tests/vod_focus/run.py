#!/usr/bin/env python3
"""Run the SOOP VOD focus tests offline with a JDK 9+ from JAVA_HOME or PATH."""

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
PRODUCTION = [SRC / n for n in ('VodFocus.java',)]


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
    public static volatile long now=100000;
    public static long uptimeMillis(){return now;}
""",
'android.os.Handler': """
    private final java.util.concurrent.BlockingQueue<Runnable> pending=
            new java.util.concurrent.LinkedBlockingQueue<>();
    private final Thread owner=Thread.currentThread();
    public boolean post(Runnable callback){
        assert owner!=Thread.currentThread() : "lookup must run off the main thread";
        return pending.add(callback);
    }
    public void complete() throws InterruptedException {
        assert owner==Thread.currentThread();
        Runnable r=pending.poll(2, java.util.concurrent.TimeUnit.SECONDS);
        if(r==null)throw new AssertionError("missing focus completion");
        r.run();
        assert pending.isEmpty() : "overlapping focus callbacks";
    }
""",
'android.util.Log': """
    public static int d(String tag,String msg){return 0;}
""",
'android.graphics.Rect': """
    public int left, top, right, bottom;
    public Rect(){}
    public Rect(int l,int t,int r,int b){left=l;top=t;right=r;bottom=b;}
    public void set(Rect r){left=r.left;top=r.top;right=r.right;bottom=r.bottom;}
    @Override public boolean equals(Object o){
        if(!(o instanceof Rect))return false;
        Rect r=(Rect)o;
        return r.left==left && r.top==top && r.right==right && r.bottom==bottom;
    }
    @Override public int hashCode(){return Objects.hash(left,top,right,bottom);}
""",
'android.view.accessibility.AccessibilityWindowInfo': """
    public static final int TYPE_APPLICATION=1;
    public boolean focused=true,active=true;
    public int display,type=TYPE_APPLICATION,id=12;
    public final android.graphics.Rect bounds=new android.graphics.Rect(480,160,1440,700);
    public boolean isFocused(){return focused;}
    public boolean isActive(){return active;}
    public int getDisplayId(){return display;}
    public int getType(){return type;}
    public int getId(){return id;}
    public void getBoundsInScreen(android.graphics.Rect out){out.set(bounds);}
""",
'android.view.accessibility.AccessibilityEvent': """
    public static final int TYPE_VIEW_FOCUSED=8,TYPE_WINDOW_STATE_CHANGED=32;
    public int type=TYPE_VIEW_FOCUSED,window=12;
    public long time=android.os.SystemClock.uptimeMillis();
    public boolean enabled=true,password;
    public String pkg="kr.co.afreecatv.atv",cls;
    public AccessibilityEvent(String name){cls=name;}
    public int getEventType(){return type;}
    public String getPackageName(){return pkg;}
    public String getClassName(){return cls;}
    public long getEventTime(){return time;}
    public int getWindowId(){return window;}
    public boolean isEnabled(){return enabled;}
    public boolean isPassword(){return password;}
    public AccessibilityNodeInfo getSource(){throw new AssertionError("synchronous event source");}
""",
'android.view.accessibility.AccessibilityNodeInfo': """
    public static final int FOCUS_INPUT=1;
    public int window=12;
    public boolean focused=true,enabled=true,visible=true,focusable=true,password,editable,clickable;
    public String pkg="kr.co.afreecatv.atv",id;
    public AccessibilityNodeInfo(String name){id=pkg+":id/"+name;}
    public int getWindowId(){return window;}
    public String getPackageName(){return pkg;}
    public String getViewIdResourceName(){return id;}
    public boolean isFocused(){return focused;}
    public boolean isEnabled(){return enabled;}
    public boolean isVisibleToUser(){return visible;}
    public boolean isFocusable(){return focusable;}
    public boolean isPassword(){return password;}
    public boolean isEditable(){return editable;}
    public boolean isClickable(){return clickable;}
""",
PKG+'.RemoteKeysService': """
    final List<android.view.accessibility.AccessibilityWindowInfo> windows=new ArrayList<>();
    final Thread owner=Thread.currentThread();
    volatile android.view.accessibility.AccessibilityNodeInfo node;
    volatile int calls;
    volatile boolean gone;
    private java.util.concurrent.CountDownLatch started,resume;
    List<android.view.accessibility.AccessibilityWindowInfo> getWindows(){return windows;}
    android.graphics.Rect panelArea(){return new android.graphics.Rect(480,160,1440,700);}
    void block(){
        started=new java.util.concurrent.CountDownLatch(1);
        resume=new java.util.concurrent.CountDownLatch(1);
    }
    void awaitStart() throws InterruptedException {
        assert started.await(2,java.util.concurrent.TimeUnit.SECONDS) : "lookup did not start";
    }
    void unblock(){resume.countDown();}
    android.view.accessibility.AccessibilityNodeInfo findFocus(int kind){
        assert kind==android.view.accessibility.AccessibilityNodeInfo.FOCUS_INPUT;
        assert owner!=Thread.currentThread() : "blocked the main key filter";
        calls++;
        android.view.accessibility.AccessibilityNodeInfo snapshot=node;
        if(started!=null){
            started.countDown();
            try{
                if(!resume.await(2,java.util.concurrent.TimeUnit.SECONDS))
                    throw new AssertionError("lookup never released");
            }catch(InterruptedException e){throw new AssertionError(e);}
        }
        if(gone)throw new IllegalStateException("window closed");
        return snapshot;
    }
""",
}


def main():
    javac, java = jdk_tools()
    digests = {p: sha256(p.read_bytes()).hexdigest() for p in PRODUCTION}
    for path, digest in digests.items():
        print(path.name, digest, flush=True)

    with TemporaryDirectory(prefix='vod-focus-') as tmp:
        out = Path(tmp)
        for qualified, body in STUBS.items():
            pkg, cls = qualified.rsplit('.', 1)
            (out / (cls + '.java')).write_text(
                f'package {pkg}; import java.util.*; public class {cls} {{\n{body}\n}}\n',
                encoding='utf-8')
        opts = [f'-Djava.io.tmpdir={tmp}', f'-Duser.home={tmp}']
        subprocess.run([javac, *['-J' + option for option in opts], '-Xlint:-options',
                        '--release', '8', '-encoding', 'UTF-8', '-d', out,
                        *sorted(out.glob('*.java')), *PRODUCTION, HERE / 'Checks.java'],
                       cwd=tmp, check=True, timeout=30)
        subprocess.run([java, *opts, '-ea', '-cp', out, PKG + '.Checks'], cwd=tmp, check=True, timeout=30)

    if any(sha256(path.read_bytes()).hexdigest() != value for path, value in digests.items()):
        raise SystemExit('Production sources changed during tests')


if __name__ == '__main__':
    main()
