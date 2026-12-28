#!/usr/bin/env python3
"""Stage the CT1105-SB 1.1 USB sync directory. Never copy the ramdisk's adb_keys."""
import argparse
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
TV = HERE.parents[1] / 'lineage-port/targets/android-16-tv'
KERNEL = TV / 'kernel/ct1105-sb'
APPS = {'HomeBrowserTV.apk', 'HomePanelTV.apk', 'RemoteHangulIME.apk', 'RemoteKeysTV.apk'}
OTHER = {'audio_hal', 'c2_hal', 'ct1105-dav1d64', 'ct1105_bootd', 'ct1105_ir_tune',
         'ct1105_resetprop', 'hwc3_v2', 'm.so', 'media_codecs.xml', 'media_codecs_performance.xml'}


def inject(text, token, insert):
    if text.count(token) != 1:
        raise ValueError('unexpected script version')
    return text.replace(token, insert + '\n' + token)


def prepare(source, apps, dest):
    display = (source / 'display_prepare.sh').read_text()
    marker = '# Seed optional user-provided ADB'
    start = '# Ensure authorized developer ADB key'
    if start in display:
        display = display[:display.index(start)] + display[display.index(marker, display.index(start)):]
    early = (HERE / 'early.sh').read_text()
    if early not in display:
        display = inject(display, marker, early)
    voice = (KERNEL / 'voice_boot.sh').read_text()
    voice = inject(voice, 'run_widevine_or_sleep() {', (HERE / 'panel.sh').read_text())
    voice = voice.replace('if [ -r /data/local/ct1105-panel/start.sh ]; then',
                          'if sync_panel_helpers; then')
    if voice.count('if sync_panel_helpers; then') != 1:
        raise ValueError('missing panel startup hook')
    wifi = (HERE / 'wifi.sh').read_text()
    wifi += '\nstage_wifi_w6 >/dev/null 2>&1 || log_warn "Wi-Fi W6 staging skipped or incomplete"\n'
    voice = inject(voice, '    : > /dev/.ct1105_voice_boot_done', wifi)
    voice = inject(voice, '# Install curated TV media apps:', (HERE / 'apps.sh').read_text())
    files = {name: (source / name).read_bytes() for name in OTHER}
    files.update({name: (apps / name).read_bytes() for name in APPS})
    files['voice_boot.sh'] = voice.encode()
    files['display_prepare.sh'] = display.encode()
    files['kt_ir.kl'] = (TV / 'device/kaon/ct1105_sb_android16/hw/hix5hd2-ir.kl').read_bytes()
    for name, data in files.items():
        if not data or b'dev_adb_pubkey' in data or re.search(rb'QAAAA[A-Za-z0-9+/]{680}', data):
            raise ValueError('unexpected input: ' + name)
        if name.endswith('.sh'):
            subprocess.run(['sh', '-n'], input=data, check=True)
    dest.mkdir(exist_ok=False)
    for name, data in files.items():
        (dest / name).write_bytes(data)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ['source', 'apps', 'dest']:
        cli.add_argument(arg, type=Path)
    prepare(**vars(cli.parse_args()))
