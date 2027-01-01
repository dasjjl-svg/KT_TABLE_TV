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


FACTORY = 'com.android.tv.settings.ct1105.RemoteComponentFactory'
REMOTE = 'com.android.tv.settings.ct1105.KtPairActivity'


def add_boot_receiver(data):
    """Extend the pinned UTF-16 binary XML, keeping every existing component and filter."""
    if hashlib.sha256(data).hexdigest() != MANIFEST_SHA256:
        raise ValueError('Unexpected TvSettings manifest')
    pool = 8
    _, _, size, count, styles, flags, strings, _ = struct.unpack_from('<HH6I', data, pool)
    assert not (styles or flags) and strings == 28 + 4 * count
    extra = bytearray()
    offsets = bytearray()

    def add_string(name):
        index = count + len(offsets) // 4
        offsets.extend(struct.pack('<I', size - strings + len(extra)))
        extra.extend(struct.pack('<H', len(name)) + name.encode('utf-16le') + b'\0\0')
        return index

    def string_at(index):
        pos = pool + strings + struct.unpack_from('<I', data, pool + 28 + 4 * index)[0]
        length, = struct.unpack_from('<H', data, pos)
        return data[pos + 2:pos + 2 + length * 2].decode('utf-16le')

    def node(line, length):
        pos = data.index(struct.pack('<HHII', 0x102, 16, length, line), pool + size)
        return pos, bytearray(data[pos:pos + length])

    def end(line):
        pos = data.index(struct.pack('<HHII', 0x103, 16, 24, line), pool + size)
        return pos, data[pos:pos + 24]

    def replace_attr(element, key, new, *, boolean=False):
        for pos in range(36, len(element), 20):
            if string_at(struct.unpack_from('<I', element, pos + 4)[0]) != key:
                continue
            if not boolean:
                assert element[pos + 15] == 3
                struct.pack_into('<I', element, pos + 8, new)
            else:
                assert element[pos + 15] == 0x12
            struct.pack_into('<I', element, pos + 16, new)
            return
        raise ValueError('Missing attribute ' + key)

    # The new attribute ID comes from SDK 36. Preserve all original string indices.
    attr_index = add_string('usesPermissionFlags')
    res = pool + size
    kind, header, length = struct.unpack_from('<HHI', data, res)
    assert (kind, header) == (0x180, 8) and length <= 8 + attr_index * 4
    rmap = bytearray(data[res:res + length])
    rmap += bytes(8 + attr_index * 4 - length) + struct.pack('<I', 0x01010644)
    struct.pack_into('<I', rmap, 4, len(rmap))

    # Nearby devices only. Neither pairing nor the locator obtains a location.
    _, connect = node(30, 56)
    perm_end, close = end(30)
    scan = connect.copy()
    replace_attr(connect, 'name', add_string('android.permission.BLUETOOTH_CONNECT'))
    replace_attr(scan, 'name', add_string('android.permission.BLUETOOTH_SCAN'))
    namespace, = struct.unpack_from('<I', scan, 36)
    scan.extend(struct.pack('<IIIHBBI', namespace, attr_index, 0xffffffff, 8, 0, 0x11, 0x10000))
    struct.pack_into('<I', scan, 4, len(scan))
    struct.pack_into('<H', scan, 28, 2)

    # Keep the original AndroidX component factory as the base class.
    app_pos, app = node(107, 336)
    replace_attr(app, 'appComponentFactory', add_string(FACTORY))

    # Private single-task activity. Omit external filters, permission, lock-screen
    # display and wake flags from the template. Original AddAccessoryActivity stays intact.
    _, template = node(888, 256)
    act_end, close_activity = end(888)
    activity = template[:36]
    for pos in range(36, len(template), 20):
        name = string_at(struct.unpack_from('<I', template, pos + 4)[0])
        if name in {'name', 'exported', 'taskAffinity', 'excludeFromRecents', 'launchMode', 'configChanges'}:
            activity.extend(template[pos:pos + 20])
    assert len(activity) == 36 + 6 * 20
    struct.pack_into('<I', activity, 4, len(activity))
    struct.pack_into('<H', activity, 28, 6)
    replace_attr(activity, 'name', add_string(REMOTE))
    replace_attr(activity, 'exported', 0, boolean=True)

    start, receiver = node(1438, 96)
    recv_end, _ = end(1438)
    replace_attr(receiver, 'name', add_string(RECEIVER))
    replace_attr(receiver, 'exported', 0, boolean=True)
    receiver.extend(data[start + 96:recv_end + 24])

    extra += bytes(-len(extra) % 4)
    xml = bytearray(data[:pool + strings]) + offsets + data[pool + strings:res] + extra
    struct.pack_into('<II', xml, pool + 4, size + len(offsets) + len(extra), count + len(offsets) // 4)
    struct.pack_into('<I', xml, pool + 20, strings + len(offsets))
    xml += rmap + data[res + length:perm_end + 24] + connect + close + scan + close
    xml += data[perm_end + 24:app_pos] + app + data[app_pos + len(app):act_end + 24]
    xml += activity + close_activity + data[act_end + 24:recv_end + 24] + receiver + data[recv_end + 24:]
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
