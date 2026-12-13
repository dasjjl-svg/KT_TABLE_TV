#!/usr/bin/env python3
import argparse
import datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


PAGE_FIELDS = ('Pages free', 'Pages active', 'Pages inactive', 'Pages wired down',
               'Pages occupied by compressor', 'Pages stored in compressor')
COUNTERS = ('Pageins', 'Pageouts', 'Swapins', 'Swapouts', 'Compressions', 'Decompressions')


class ProcessEndedError(ValueError):
    pass


def parse_vm_stat(text):
    header = re.search(r'page size of (\d+) bytes', text)
    if not header or int(header[1]) not in (4096, 16384):
        raise ValueError('Unrecognized VM page size')
    values = {}
    for key, count in re.findall(r'^([^:\n]+):\s*(\d+)\.', text, re.M):
        key = key.strip().strip('"')
        if key in values:
            raise ValueError('Duplicate VM statistic')
        values[key] = int(count)
    if not set(PAGE_FIELDS + COUNTERS).issubset(values):
        raise ValueError('Missing VM statistics')
    size = int(header[1])
    return {'page_size': size, 'bytes': {k: values[k] * size for k in PAGE_FIELDS},
            'counter_pages': {k: values[k] for k in COUNTERS}}


def parse_swap(text):
    fields = re.findall(r'\b(total|used|free) = ([0-9]+(?:\.[0-9]+)?)([KMGT])\b', text)
    if len(fields) != 3 or {r[0] for r in fields} != {'total', 'used', 'free'}:
        raise ValueError('Unrecognized swap usage')
    return {name + '_bytes': int(Decimal(value) * 1024 ** ('KMGT'.index(unit) + 1))
            for name, value, unit in fields}


def cpu_seconds(value):
    match = re.fullmatch(r'(?:(\d+)-)?(\d+):(\d{2})(?::(\d{2}))?(?:\.(\d+))?', value)
    if not match:
        raise ValueError('Unrecognized process CPU time')
    days, first, second, third, fraction = match.groups()
    if int(second) >= 60 or (third is not None and int(third) >= 60):
        raise ValueError('Invalid process CPU time')
    if days and third is None:
        raise ValueError('Day CPU time requires hours')
    result = int(first) * (3600 if third is not None else 60) + int(second) * (60 if third is not None else 1)
    return result + int(third or 0) + int(days or 0) * 86400 + float('0.' + (fraction or '0'))


def parse_process(text, expected_pid):
    row = re.fullmatch(r'\s*(\d+)\s+([A-Z][a-z]{2} [A-Z][a-z]{2}\s+\d+ \d{2}:\d{2}:\d{2} \d{4})\s+(\d+)\s+(\S+)\s+(\S+)\s+([^\n]+)\s*', text)
    if row is None or int(row[1]) != expected_pid:
        raise ValueError('Missing or different process')
    if row[5].startswith('Z'):
        raise ProcessEndedError('Sampled process exited and is awaiting collection')
    started = datetime.datetime.strptime(row[2], '%a %b %d %H:%M:%S %Y').isoformat()
    return {'pid': int(row[1]), 'started_local': started, 'rss_bytes': int(row[3]) * 1024,
            'cpu_seconds': cpu_seconds(row[4]), 'state': row[5], 'executable': row[6].rstrip()}


def snapshot(pid, executable):
    env = dict(os.environ, LC_ALL='C')
    def read(command):
        return subprocess.run(command, env=env, check=True, capture_output=True,
                              text=True, timeout=10).stdout
    command = ['/bin/ps', '-ww', '-p', str(pid), '-o', 'pid=,lstart=,rss=,time=,stat=,comm=']
    observed = subprocess.run(command, env=env, capture_output=True, text=True, timeout=10)
    if observed.returncode == 1 and not observed.stdout.strip() and not observed.stderr.strip():
        raise ProcessEndedError('Sampled process is no longer present')
    observed.check_returncode()
    process = parse_process(observed.stdout, pid)
    if process['executable'] != str(executable):
        raise ValueError('Process executable does not match')
    return {'monotonic': time.monotonic(), 'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'process': process, 'vm': parse_vm_stat(read(['/usr/bin/vm_stat'])),
            'swap': parse_swap(read(['/usr/sbin/sysctl', 'vm.swapusage']))}


def compare(before, after):
    for field in ('pid', 'started_local', 'executable'):
        if before['process'][field] != after['process'][field]:
            raise ValueError('Process identity changed during sample')
    duration = after['monotonic'] - before['monotonic']
    if duration <= 0 or before['vm']['page_size'] != after['vm']['page_size']:
        raise ValueError('Invalid sample interval')
    cpu = after['process']['cpu_seconds'] - before['process']['cpu_seconds']
    deltas = {k: after['vm']['counter_pages'][k] - before['vm']['counter_pages'][k] for k in COUNTERS}
    if cpu < 0 or min(deltas.values()) < 0:
        raise ValueError('Counters reset during sample')
    return {'seconds': duration, 'cpu_cores_used': cpu / duration,
            'system_counter_delta_bytes': {k: v * after['vm']['page_size'] for k, v in deltas.items()},
            'system_swap_used_delta_bytes': after['swap']['used_bytes'] - before['swap']['used_bytes']}


def observe(pid, executable, seconds):
    before = snapshot(pid, executable)
    time.sleep(seconds)
    try:
        after = snapshot(pid, executable)
    except ProcessEndedError:
        return {'status': 'process_ended_before_second_sample', 'before': before,
                'after': None, 'interval': None}
    return {'status': 'observed', 'before': before, 'after': after, 'interval': compare(before, after)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pid', type=int, required=True)
    parser.add_argument('--executable', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=10, choices=range(1, 46))
    args = parser.parse_args()
    if sys.platform != 'darwin' or args.pid <= 1 or not args.executable.is_absolute():
        parser.error('Expected macOS, an explicit process ID, and an absolute executable')
    if args.output.exists():
        parser.error('Output must be new')
    try:
        result = observe(args.pid, args.executable, args.seconds)
    except ProcessEndedError as error:
        parser.exit(1, str(error) + '\n')
    result['limits'] = ['System counters include other processes; they are not attributed to the sampled process.',
                        'RSS excludes compressed and swapped process memory; CPU excludes child processes.',
                        'Free pages and memory_pressure percentages are not an estimate of allocatable RAM.',
                        'This observer does not stop processes or change resource limits.',
                        'An ended process sample has no CPU delta and does not establish build success or failure.']
    with args.output.open('x') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    print(json.dumps({'output': str(args.output), 'status': result['status'], 'interval': result['interval']}))


if __name__ == '__main__':
    main()
