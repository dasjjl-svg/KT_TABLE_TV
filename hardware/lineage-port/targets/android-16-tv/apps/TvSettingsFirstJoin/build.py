"""Build an unsigned TvSettingsTwoPanel from the exact CT1105-SB LineageOS 23.2 input."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile
import fixtures

HERE = Path(__file__).resolve().parent
APK_HASH = 'acd7b8fc7cb0663ba36d2d76789d815a36251e6c23f32a8590d206982378dc13'
PREFIX = 'com/android/tv/settings/connectivity/setup/ConnectState$ConnectToWifiFragment'

def run(*args):
    subprocess.run([str(a) for a in args], check=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('apk', type=Path)
    parser.add_argument('tools', type=Path, help='Android SDK build-tools/36.0.0')
    parser.add_argument('dexlib', type=Path, help='jadx 1.5.6 all.jar containing com.android.tools.smali.dexlib2')
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    if hashlib.sha256(args.apk.read_bytes()).hexdigest() != APK_HASH:
        raise SystemExit('Unexpected TvSettingsTwoPanel input')
    if args.apk.resolve() == args.out.resolve():
        raise SystemExit('Use a fresh output path')
    with tempfile.TemporaryDirectory(dir=args.out.resolve().parent) as d:
        root = Path(d)
        stubs, classes, update = root / 'mocks', root / 'classes', root / 'update'
        fixtures.write(stubs)
        classes.mkdir()
        update.mkdir()
        run('javac', '--release', '11', '-g:none', '-d', classes, *sorted(stubs.rglob('*.java')),
            HERE / 'ConnectState.java')
        run('javac', '--release', '17', '-cp', args.dexlib, '-d', root, HERE / 'Merge.java')
        pieces = []
        with zipfile.ZipFile(root/'classpath.jar', 'w') as cp:
            for cl in sorted(classes.rglob('*.class')):
                name = cl.relative_to(classes).as_posix()
                if name.startswith(PREFIX):
                    pieces.append(cl)
                else:
                    cp.write(cl, name)
        run('java', '-cp', args.tools / 'lib/d8.jar', 'com.android.tools.r8.D8', '--release',
            '--min-api', '28', '--output', update, '--classpath', root/'classpath.jar', *pieces)
        with zipfile.ZipFile(args.apk) as z:
            for name in ('classes.dex', 'classes2.dex'):
                (root/name).write_bytes(z.read(name))
            run('java', '-cp', os.pathsep.join(map(str, (root, args.dexlib))), 'Merge',
                root/'classes.dex', update/'classes.dex', root/'classes2.dex', root/'merged.dex')
            with zipfile.ZipFile(root/'unsigned.apk', 'w') as result:
                for entry in z.infolist():
                    if entry.filename in {'META-INF/MANIFEST.MF', 'META-INF/CERT.SF', 'META-INF/CERT.RSA'}:
                        continue
                    content = ((root/'merged.dex').read_bytes() if entry.filename == 'classes.dex'
                               else z.read(entry))
                    entry.extra = b''
                    result.writestr(entry, content)
        run(args.tools / 'zipalign', '-p', '4', root/'unsigned.apk', root/'aligned.apk')
        run(args.tools / 'zipalign', '-c', '-p', '4', root/'aligned.apk')
        run(args.tools / 'dexdump', '-c', root/'aligned.apk')
        with zipfile.ZipFile(args.apk) as a, zipfile.ZipFile(root/'aligned.apk') as b:
            expected = set(a.namelist()) - {'META-INF/MANIFEST.MF', 'META-INF/CERT.SF', 'META-INF/CERT.RSA'}
            if set(b.namelist()) != expected or any(a.read(n) != b.read(n) for n in expected - {'classes.dex'}):
                raise ValueError('Unrelated entries changed')
        (root/'aligned.apk').replace(args.out)
        print('Unsigned output SHA-256', hashlib.sha256(args.out.read_bytes()).hexdigest())

if __name__ == '__main__':
    main()
