"""Put the hashes of a finished release into UsbInstallerRelease.java.

    python3 hardware/panel-app/pin_release.py <folder with the files of the USB stick>

Run it when the files of a release no longer change, then build SmartFactory.apk again. Only the
pins change, and a wrong or unfinished set of files is refused. Without kttvboot.img and
ct1105/boot-bw.img the app refuses a CT1105-BW with release_without_bw.
"""
import argparse
import hashlib
import os
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / 'src/net/quber/afactorymode/UsbInstallerRelease.java'
# Where the stock BL31 of a CT1105-BW goes. Our images ship with zeros there.
BL31_START, BL31_BYTES = 16520, 36904


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def require_android_image(path, empty_bl31):
    with path.open('rb') as stream:
        if stream.read(8) != b'ANDROID!':
            raise ValueError(f'{path.name} is not a boot image')
        if empty_bl31:
            stream.seek(BL31_START)
            if stream.read(BL31_BYTES) != bytes(BL31_BYTES):
                raise ValueError(f'{path.name} must have zeros where the BL31 of the TV goes')


def release_pins(root):
    manifest = root / 'ct1105/manifest.txt'
    listed = {}
    for line in manifest.read_text('ascii').splitlines():
        if line.startswith('#'):
            continue
        digest, size, name, _ = line.split(' ')
        path = root / 'ct1105' / name
        if path.stat().st_size != int(size) or sha256(path) != digest:
            raise ValueError(f'ct1105/{name} is not the file in manifest.txt')
        listed[name] = path
    installer, bw = root / 'ct1105.img', root / 'kttvboot.img'
    require_android_image(installer, False)
    if bw.exists() != ('boot-bw.img' in listed):
        raise ValueError('kttvboot.img and ct1105/boot-bw.img belong together')
    if bw.exists():
        require_android_image(bw, True)
        require_android_image(listed['boot-bw.img'], True)
    return {
        'MANIFEST': sha256(manifest),
        'INSTALLER': sha256(installer),
        'INSTALLER_BYTES': installer.stat().st_size,
        'BW_INSTALLER': sha256(bw) if bw.exists() else '',
        'BW_INSTALLER_BYTES': bw.stat().st_size if bw.exists() else 0,
    }


def apply_pins(text, pins):
    for pattern, value in (
            (r'(String MANIFEST = ")[0-9a-f]*(";)', pins['MANIFEST']),
            (r'(String INSTALLER = ")[0-9a-f]*(";)', pins['INSTALLER']),
            (r'(installer\.length\(\) != )[0-9]+(L\))', pins['INSTALLER_BYTES']),
            (r'(String BW_INSTALLER = ")[0-9a-f]*(";)', pins['BW_INSTALLER']),
            (r'(long BW_INSTALLER_BYTES = )[0-9]+(L;)', pins['BW_INSTALLER_BYTES'])):
        text, count = re.subn(pattern, lambda found: found.group(1) + str(value) + found.group(2), text)
        if count != 1:
            raise ValueError('UsbInstallerRelease.java does not have the expected form')
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('root', type=Path)
    pins = release_pins(parser.parse_args().root)
    text = apply_pins(SOURCE.read_text('utf-8'), pins)
    temporary = SOURCE.with_suffix('.java.part')
    temporary.write_text(text, 'utf-8')
    os.replace(temporary, SOURCE)
    for name, value in pins.items():
        print(f'{name}={value}')
    print(f'Updated {SOURCE}. Build SmartFactory.apk again.')


if __name__ == '__main__':
    main()
