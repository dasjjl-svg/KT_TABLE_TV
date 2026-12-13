#!/usr/bin/env python3
"""Classify saved UART evidence without opening a serial device or emitting raw logs."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat


MAX_BYTES = 16 * 1024 * 1024
MAX_EVENTS = 1024
PATTERNS = (
    ('bootrom_start', re.compile(rb'^Bootrom start$')),
    ('bootrom_success', re.compile(rb'^Bootrom success$')),
    ('bl33_move', re.compile(rb'^INFO:\s+Move bl33 from 0x[0-9a-fA-F]+ to 0x[0-9a-fA-F]+, [0-9]+ Bytes$')),
    ('el3_normal_exit', re.compile(rb'^INFO:\s+BL31: Preparing for EL3 exit to normal world$')),
    ('linux_decompression_finished', re.compile(rb'^Uncompressing Linux\.\.\. done, booting the kernel\.$')),
    ('manufacturer_download_banner', re.compile(rb'^start download process\.$')),
    ('manufacturer_command_ok', re.compile(rb'^\[EOT\]\(OK\)$')),
    ('manufacturer_command_error', re.compile(rb'^\[EOT\]\(ERROR\)$')),
    ('ordinary_bootloader_prompt', re.compile(rb'^fastboot# $')),
    ('ram_probe_start', re.compile(rb'^CT1105_RAM_PROBE_START_v1$')),
    ('ram_probe_identity', re.compile(rb'^CT1105_RAM_PROBE_ID_v1 pid=1 uid=0 gid=[0-9]{1,10}$')),
    ('ram_probe_error', re.compile(rb'^CT1105_RAM_PROBE_ERROR_v1 code=uname$')),
    ('ram_probe_ready', re.compile(rb'^CT1105_RAM_PROBE_READY_v1$')),
)


def regular_bytes(path):
    expected = os.lstat(path)
    if not stat.S_ISREG(expected.st_mode) or not 0 <= expected.st_size <= MAX_BYTES:
        raise ValueError('capture_must_be_bounded_regular_file')
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
        if not stat.S_ISREG(before.st_mode) or any(
                getattr(expected, x) != getattr(before, x) for x in fields):
            raise ValueError('capture_replaced_or_changed_before_read')
        parts, remaining = [], before.st_size
        while remaining:
            part = os.read(fd, min(remaining, 1024 * 1024))
            if not part:
                raise ValueError('capture_truncated')
            parts.append(part)
            remaining -= len(part)
        if os.read(fd, 1):
            raise ValueError('capture_grew')
        after = os.fstat(fd)
        if any(getattr(before, x) != getattr(after, x) for x in fields):
            raise ValueError('capture_changed')
        return b''.join(parts)
    finally:
        os.close(fd)


def analyze(data):
    if not isinstance(data, bytes) or len(data) > MAX_BYTES:
        raise ValueError('capture_size_or_type')
    events, omitted, offset, cycle = [], 0, 0, 0
    cycles = {}
    totals = {name: 0 for name, _ in PATTERNS}
    for raw_with_newline in io.BytesIO(data):
        terminated = raw_with_newline.endswith(b'\n')
        raw = raw_with_newline[:-1] if terminated else raw_with_newline
        line = raw[:-2] if terminated and raw.endswith(b'\r\r') else raw[:-1] if raw.endswith(b'\r') else raw
        if len(line) <= 256:
            for name, pattern in PATTERNS:
                if name.startswith('ram_probe_') and not terminated:
                    continue
                if pattern.fullmatch(line):
                    if name == 'bootrom_start':
                        cycle += 1
                    totals[name] += 1
                    if len(events) < MAX_EVENTS:
                        event = {'kind': name, 'offset': offset, 'cycle': cycle}
                        events.append(event)
                        cycles.setdefault(cycle, []).append(name)
                    else:
                        omitted += 1
                    break
        offset += len(raw_with_newline)
    complete = []
    for number, kinds in cycles.items():
        position = 0
        failed = False
        observed = False
        for kind in kinds:
            if kind == 'ram_probe_start':
                observed |= position == 3 and not failed
                position, failed = 1, False
            elif kind == 'ram_probe_error':
                failed = True
            elif kind == 'ram_probe_identity' and position in (1, 2) and not failed:
                position = 2
            elif kind == 'ram_probe_ready' and position in (2, 3) and not failed:
                position = 3
        if observed or position == 3 and not failed:
            complete.append(number)
    if omitted:
        complete = []
    return {
        'schema': 1,
        'scope': 'Exact marker observations in a saved file; not a live handshake or authentication test.',
        'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
        'events': events, 'omitted_events': omitted, 'marker_totals': totals,
        'bootrom_start_markers': totals['bootrom_start'],
        'normal_kernel_handoff_marker_observed': bool(totals['linux_decompression_finished']),
        'ordinary_prompt_marker_observed': bool(totals['ordinary_bootloader_prompt']),
        'manufacturer_download_banner_observed': bool(totals['manufacturer_download_banner']),
        'ram_probe_marker_sequence_observed': bool(complete),
        'ram_probe_marker_sequence_cycles': complete,
        'interpretation': {
            'nonprintable_bytes_are_not_assumed_protocol_ack': True,
            'bootrom_success_does_not_prove_download_mode': True,
            'prompt_or_eot_alone_does_not_prove_bidirectional_control': True,
            'probe_markers_do_not_prove_recovery_write_or_hardware_support': True,
            'capture_origin_authenticity_not_verified': True,
            'cycle_zero_means_no_preceding_bootrom_start_marker': True,
            'exact_lines_required_partial_or_prefixed_markers_not_counted': True,
            'probe_lines_require_lf_terminator': True,
            'probe_attempt_resets_at_each_start': True,
            'probe_error_invalidates_current_attempt': True,
            'omitted_events_preclude_probe_sequence_confirmation': True,
            'accepted_line_endings': ['LF', 'CRLF', 'CRCRLF'],
        },
        'device_accessed': False, 'serial_port_opened': False,
        'boot_entry_verified': False, 'authentication_acceptance_verified': False,
        'restoration_verified': False, 'flash_ready': False,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('capture', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = analyze(regular_bytes(args.capture))
    result['input_path'] = str(args.capture.absolute())
    result['analyzer_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    encoded = (json.dumps(result, indent=2) + '\n').encode()
    if args.output:
        fd = os.open(str(args.output), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as out:
            out.write(encoded)
    else:
        print(encoded.decode(), end='')


if __name__ == '__main__':
    main()
