"""Add the CT1105 preferences to the pinned TvSettingsTwoPanel APK, unsigned."""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zipfile


HERE = Path(__file__).resolve().parent
INPUTS = {
    # Installed platform-signed TV Settings and TvSettingsFirstJoin v3 unsigned.
    'eb8825190ec97de50c0e672c59b86581b88a729f5f0219b9e8a247815614bc18',
    'a410666cbe76763ddd4e311effc08d1c9bb0323c72693712265b531b620f7a6d',
}
PACKAGE = 'com/android/tv/settings/ct1105/'
EXTRA_DEX = 'classes3.dex'
MANIFEST = 'AndroidManifest.xml'
MANIFEST_SHA256 = '0d250c858eda0acd5171f706d3845de70d9d3712114379d04164337c1d5e35ca'
RECEIVER = 'com.android.tv.settings.ct1105.PanelBootReceiver'


def run(*args):
    subprocess.run([str(a) for a in args], check=True)


def jdk(tool):
    home = os.environ.get('JAVA_HOME')
    return Path(home) / 'bin' / tool if home else tool


def compile_panel(root, tools, android):
    d8 = tools / 'lib/d8.jar'
    if not d8.is_file():
        d8 = tools / 'd8.jar'
    if not d8.is_file() or not android.is_file():
        raise SystemExit('Missing D8 or Android API 36 android.jar')
    stubs, classes, dex = root / 'stubs', root / 'classes', root / 'dex'
    for folder in (stubs, classes, dex):
        folder.mkdir()
    javac = (jdk('javac'), '--release', '11', '-encoding', 'UTF-8', '-g:none', '-proc:none')
    # Compile linkage stubs separately. D8 must never include them in the APK.
    run(*javac, '-cp', android, '-d', stubs, *sorted((HERE / 'stubs').rglob('*.java')))
    run(*javac, '-cp', os.pathsep.join(map(str, (android, stubs))), '-d', classes,
        *sorted((HERE / 'src').rglob('*.java')))
    files = sorted(classes.rglob('*.class'))
    if not files or any(not f.relative_to(classes).as_posix().startswith(PACKAGE) for f in files):
        raise SystemExit('Expected only com.android.tv.settings.ct1105 classes')
    if not (classes / (RECEIVER.replace('.', '/') + '.class')).is_file():
        raise SystemExit('Missing panel boot receiver')
    run(jdk('java'), '-cp', d8, 'com.android.tools.r8.D8', '--release', '--min-api', '28',
        '--lib', android, '--classpath', stubs, '--output', dex, *files)
    if set(dex.iterdir()) != {dex / 'classes.dex'}:
        raise SystemExit('Expected a single extension DEX')
    return (dex / 'classes.dex').read_bytes()


def signature(name):
    return name == 'META-INF/MANIFEST.MF' or (
        name.startswith('META-INF/') and name.endswith(('.SF', '.RSA', '.DSA', '.EC')))


def add_boot_receiver(data):
    """Clone the single-action BootReceiver in the two builds' identical binary XML."""
    if hashlib.sha256(data).hexdigest() != MANIFEST_SHA256:
        raise ValueError('Unexpected TvSettings manifest')
    xml = bytearray(data)
    pool = 8  # ResXMLTree header, then an unstyled UTF-16 ResStringPool
    _, _, size, count, _, _, strings, _ = struct.unpack_from('<HH6I', data, pool)

    # The pinned receiver starts and ends on source line 1438. Its three attributes
    # are name, enabled and exported. Keep its BOOT_COMPLETED intent filter intact.
    start = data.index(struct.pack('<HHII', 0x102, 16, 96, 1438), pool + size)
    end = data.index(struct.pack('<HHII', 0x103, 16, 24, 1438), start) + 24
    receiver = xml[start:end]
    attrs = 16 + 20  # ResXMLTree_node and ResXMLTree_attrExt
    struct.pack_into('<I', receiver, attrs + 8, count)       # name.rawValue
    struct.pack_into('<I', receiver, attrs + 16, count)      # name.typedValue.data
    struct.pack_into('<I', receiver, attrs + 2 * 20 + 16, 0)  # exported=false
    xml[end:end] = receiver

    # Append one pool entry without renumbering existing strings or resource IDs.
    name = struct.pack('<H', len(RECEIVER)) + RECEIVER.encode('utf-16le') + b'\0\0'
    name += bytes(-len(name) % 4)
    xml[pool + size:pool + size] = name
    xml[pool + strings:pool + strings] = struct.pack('<I', size - strings)
    struct.pack_into('<II', xml, pool + 4, size + 4 + len(name), count + 1)
    struct.pack_into('<I', xml, pool + 20, strings + 4)
    struct.pack_into('<I', xml, 4, len(xml))
    return bytes(xml)


def package(apk, extension, root, tools):
    unsigned, aligned = root / 'unsigned.apk', root / 'aligned.apk'
    with zipfile.ZipFile(apk) as base:
        manifest = add_boot_receiver(base.read(MANIFEST))
        keep = [name for name in base.namelist() if not signature(name)]
        if EXTRA_DEX in keep:
            raise SystemExit('Input already contains classes3.dex')
        with zipfile.ZipFile(unsigned, 'w') as out:
            for name in keep:
                entry = base.getinfo(name)
                data = manifest if name == MANIFEST else base.read(entry)
                entry.extra = b''
                out.writestr(entry, data)
            extra = zipfile.ZipInfo(EXTRA_DEX, base.getinfo('classes.dex').date_time)
            out.writestr(extra, extension, compress_type=zipfile.ZIP_STORED)
    run(tools / 'zipalign', '-p', '4', unsigned, aligned)
    run(tools / 'zipalign', '-c', '-p', '4', aligned)
    subprocess.run([tools / 'aapt2', 'dump', 'xmltree', aligned, '--file', MANIFEST],
                   stdout=subprocess.DEVNULL, check=True)
    if (tools / 'dexdump').is_file():
        run(tools / 'dexdump', '-c', aligned)
    with zipfile.ZipFile(apk) as base, zipfile.ZipFile(aligned) as result:
        if result.namelist() != keep + [EXTRA_DEX] or result.read(EXTRA_DEX) != extension:
            raise ValueError('Unexpected APK contents')
        for name in keep:
            expected = manifest if name == MANIFEST else base.read(name)
            if expected != result.read(name):
                raise ValueError(f'Unexpected change to {name}')
    return aligned


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input_apk', type=Path)
    parser.add_argument('build_tools', type=Path)
    parser.add_argument('android_jar', type=Path)
    parser.add_argument('out_apk', type=Path)
    args = parser.parse_args()
    if args.input_apk.resolve() == args.out_apk.resolve():
        parser.error('Choose a separate output APK')
    if hashlib.sha256(args.input_apk.read_bytes()).hexdigest() not in INPUTS:
        parser.error('Unexpected TvSettingsTwoPanel input')
    with tempfile.TemporaryDirectory(dir=args.out_apk.resolve().parent) as directory:
        root = Path(directory)
        dex = compile_panel(root, args.build_tools, args.android_jar)
        package(args.input_apk, dex, root, args.build_tools).replace(args.out_apk)
    print('Unsigned output SHA-256', hashlib.sha256(args.out_apk.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()
