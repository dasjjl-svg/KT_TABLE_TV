#!/usr/bin/env python3
"""Exercise the production patch with real VP9 bytes and format changes in one decoder.

Run with --android-source PATH and ffmpeg with a libvpx-vp9 encoder. All outputs
are temporary. The decoder uses the pinned Android.bp generic C sources on the
host. Every mode must match FFmpeg framemd5, including 10-bit output.
"""
import argparse
import concurrent.futures
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def build_decoder(root, android, compiler):
    lib = root / 'libvpx'
    shutil.copytree(android / 'external/libvpx', lib, ignore=shutil.ignore_patterns('.git'))
    c2 = root / 'c2/decoders'
    c2.mkdir(parents=True)
    shutil.copyfile(android / 'frameworks/av/media/codec2/components/vpx/C2SoftVpxDec.cpp',
                    c2 / 'C2SoftVpxDec.cpp')
    with (HERE / 'ct1105-vp9-row-mt.patch').open() as patch:
        run(['patch', '-f', '-F', '0', '-p1'], stdin=patch, cwd=root)
    entries = re.search(r'libvpx_generic_c_srcs\s*=\s*\[(.*?)\]',
                        (lib / 'Android.bp').read_text(), re.S)
    sources = [lib / name for name in re.findall(r'"([^"]+)"', entries[1])]
    sources.extend([lib / 'md5_utils.c', HERE / 'vp9_row_mt_test.c'])
    flags = ['-O1', '-g', '-fsanitize=address', '-fno-omit-frame-pointer',
             '-DHAVE_CONFIG_H=vpx_config.h', '-I' + str(lib / 'config/generic'),
             '-I' + str(lib / 'config'), '-I' + str(lib)]

    def compile_object(entry):
        i, src = entry
        obj = root / f'{i}.o'
        run([compiler, *flags, '-c', src, '-o', obj])
        return obj

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(os.cpu_count() or 1, 8)) as pool:
        objects = list(pool.map(compile_object, enumerate(sources)))
    exe = root / 'test'
    run([compiler, '-fsanitize=address', *objects, '-lpthread', '-lm', '-o', exe])
    return exe


def make_fixture(root, ffmpeg, name, width, height, depth, columns, rows):
    video = root / (name + '.ivf')
    pix = 'yuv420p10le' if depth == 10 else 'yuv420p'
    common = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin']
    run([*common, '-f', 'lavfi', '-i', f'testsrc2=s={width}x{height}:rate=24',
         '-frames:v', '3', '-vf', 'format=' + pix, '-c:v', 'libvpx-vp9',
         '-profile:v', '2' if depth == 10 else '0', '-cpu-used', '6', '-threads', '4',
         '-lag-in-frames', '0', '-auto-alt-ref', '0', '-tile-columns', str(columns),
         '-tile-rows', str(rows), '-f', 'ivf', video])
    output = run([*common, '-i', video, '-pix_fmt', pix, '-f', 'framemd5', '-'],
                 capture_output=True, text=True).stdout
    # Use the original IVF timestamps and independent FFmpeg plane checksums.
    data = video.read_bytes()
    payload = 32
    checks = []
    for line in output.splitlines():
        if line.startswith('#'):
            continue
        size, pts = struct.unpack_from('<IQ', data, payload)
        payload += 12 + size
        checks.append(f'{pts} {line.split(",")[-1].strip()}')
    if len(checks) != 3 or payload != len(data):
        raise ValueError(f'Unexpected IVF packets: {name}')
    return video, checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--android-source', type=Path, required=True)
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--cc', default=os.environ.get('CC', 'cc'))
    args = parser.parse_args()
    # Ordered segments use independent keyframes and interframes without
    # destroying the decoder. Revisit eligible/idle layouts after every boundary.
    cases = [
        ('small', 640, 360, 8, 0, 0, 0), ('lower', 720, 480, 8, 0, 0, 1),
        ('narrow', 848, 480, 8, 0, 0, 1), ('live', 854, 480, 8, 0, 0, 1),
        ('middle', 960, 540, 8, 0, 0, 1), ('four', 1280, 720, 8, 2, 0, 1),
        ('upper', 1280, 720, 8, 0, 0, 1), ('rows', 1280, 720, 8, 0, 1, 0),
        ('over_width', 1922, 1080, 8, 0, 0, 0), ('over_height', 1920, 1082, 8, 0, 0, 0),
        ('under_area', 718, 480, 8, 0, 0, 0), ('high', 1280, 720, 10, 0, 0, 0),
        ('large', 1920, 1080, 8, 0, 0, 1), ('large_4tile', 1920, 1080, 8, 2, 0, 1),
    ]
    with tempfile.TemporaryDirectory(prefix='ct1105-vp9-test-') as work:
        root = Path(work)
        exe = build_decoder(root, args.android_source, args.cc)
        fixtures = {}
        for name, *spec, enabled in cases:
            fixtures[name] = (*make_fixture(root, args.ffmpeg, name, *spec), enabled)
        order = [case[0] for case in cases] + ['middle', 'four']
        for chain in (order, ['large', 'high'], ['middle']):
            refs = [line for name in chain for line in fixtures[name][1]]
            segments = [v for name in chain for v in (fixtures[name][0], str(fixtures[name][2]))]
            for threads, requested in ((4, 0), (4, 1), (1, 1)):
                result = run([exe, str(threads), str(requested), *segments],
                             capture_output=True, text=True).stdout.splitlines()
                if result != refs:
                    raise AssertionError(f'Pixel or timestamp mismatch: {chain}, {threads}, {requested}')
        print('13 VP9 layouts including 10-bit, 9 decoder sessions: worker selection, '
              'scratch bound, frame timestamps and every decoded plane match FFmpeg; ASan passed.')


if __name__ == '__main__':
    main()
