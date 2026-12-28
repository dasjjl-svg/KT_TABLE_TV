#!/usr/bin/env python3
"""Run both real SOOP control state machines in one offline JVM."""
from hashlib import sha256
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
TESTS = HERE.parent
keys = runpy.run_path(str(TESTS / 'mini_player_keys/run.py'))
focus = runpy.run_path(str(TESTS / 'vod_focus/run.py'))
PKG = keys['PKG']
sources = keys['PRODUCTION'] + focus['PRODUCTION']
stubs = keys['STUBS'].copy()
vf = focus['STUBS']
del stubs[PKG+'.VodFocus']
for name in ('android.graphics.Rect','android.os.SystemClock',
             'android.view.accessibility.AccessibilityWindowInfo',
             'android.view.accessibility.AccessibilityEvent'):
    stubs[name] = vf[name]

# Keep input simulation on the test thread. The real focus worker posts into
# a separate thread-safe queue, which the driver drains at chosen virtual times.
handler = 'android.os.Handler'
stubs[handler] = (stubs[handler].replace(
    'public boolean post(Runnable f){return postDelayed(f,0);}', '') +
    vf[handler].replace('assert owner!=Thread.currentThread() : "lookup must run off the main thread";',
                        'if(owner==Thread.currentThread())return postDelayed(callback,0);'))

node = 'android.view.accessibility.AccessibilityNodeInfo'
stubs[node] += """
    public boolean clickable,focusable=true;
    public boolean isClickable(){return clickable;}
    public boolean isFocusable(){return focusable;}
"""
service = PKG+'.RemoteKeysService'
base = stubs[service]
base = base[:base.index('    public android.view.accessibility.AccessibilityNodeInfo findFocus(')] + """
    public android.view.accessibility.AccessibilityNodeInfo getRootInActiveWindow(int f){
        throw new AssertionError("SOOP must not read the full tree");
    }
"""
stubs[service] = base + vf[service].replace('owner', 'ownerThread').replace('volatile boolean gone;', '')


def main():
    javac, java = keys['jdk_tools']()
    hashes = {path:sha256(path.read_bytes()).hexdigest() for path in sources}
    for path, digest in hashes.items():
        print(path.name, digest, flush=True)
    with TemporaryDirectory(prefix="vod-keys-") as tmp:
        out = Path(tmp)
        for qualified, body in stubs.items():
            pkg, cls = qualified.rsplit('.', 1)
            parent = ' extends InputEvent' if cls == 'KeyEvent' else ''
            (out/(cls+'.java')).write_text(
                f'package {pkg}; import java.util.*; public class {cls}{parent} {{\n{body}\n}}\n',
                encoding='utf8')
        opts = [f'-Djava.io.tmpdir={out}', f'-Duser.home={out}', '-XX:-UsePerfData']
        subprocess.run([javac, *['-J'+opt for opt in opts], '-Xlint:-options', '--release','8',
                        '-encoding','UTF-8','-d',out,*sorted(out.glob('*.java')),*sources,
                        TESTS/'mini_player_keys/Checks.java',HERE/'Integration.java'],
                       cwd=tmp,check=True,timeout=30)
        subprocess.run([java,*opts,'-ea','-cp',out,PKG+'.Integration'],cwd=tmp,check=True,timeout=30)
    assert all(sha256(p.read_bytes()).hexdigest()==h for p,h in hashes.items())

if __name__ == '__main__':
    main()
