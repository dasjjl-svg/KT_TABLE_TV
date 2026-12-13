import argparse
import json
from pathlib import Path
import re
import time

import dumpvars


GUEST = r'''
import json,os,pathlib,re,subprocess,sys,time
name=sys.argv[1]
if not re.fullmatch(r'ct1105-a16-platform-run-\d{8}T\d{6}Z-[0-9a-f]{6}',name):
    raise ValueError('Unexpected platform container name')
item=json.loads(subprocess.check_output(['nerdctl','inspect',name],timeout=10))[0]
pid=item['State']['Pid']
if not item['State']['Running'] or not isinstance(pid,int) or pid<=0:
    raise ValueError('Platform container is not running')
rows=pathlib.Path('/proc',str(pid),'cgroup').read_text().splitlines()
unified=[line[3:] for line in rows if line.startswith('0::/')]
if len(unified)!=1: raise ValueError('Expected unified cgroup')
base=pathlib.Path('/sys/fs/cgroup').resolve()
group=(base/unified[0].lstrip('/')).resolve()
if not group.is_relative_to(base) or group==base: raise ValueError('Invalid container cgroup')
def read(name): return (group/name).read_text().strip()
processes=[]
for value in read('cgroup.procs').split():
    try:
        proc=pathlib.Path('/proc',value)
        args=proc.joinpath('cmdline').read_bytes().split(b'\0')
        if not args or args[0] not in (b'/ct1105-native/soong_build',b'/out/host/linux-x86/bin/soong_build'):
            continue
        fields=proc.joinpath('stat').read_text().rsplit(')',1)[1].split()
        status={line.split(':',1)[0]:line.split(':',1)[1].strip() for line in proc.joinpath('status').read_text().splitlines()}
        io={line.split(':')[0]:int(line.split(':')[1]) for line in proc.joinpath('io').read_text().splitlines()}
        env={entry.split(b'=',1)[0].decode():entry.split(b'=',1)[1].decode() for entry in proc.joinpath('environ').read_bytes().split(b'\0') if entry.split(b'=',1)[0] in (b'GOMEMLIMIT',b'GOGC',b'GOMAXPROCS')}
        with proc.joinpath('exe').open('rb') as stream: header=stream.read(20)
        processes.append({'pid':int(value),'executable':args[0].decode(),'elf_machine':int.from_bytes(header[18:20],'little') if header[:4]==b'\x7fELF' else None,
            'cpu_ticks':int(fields[11])+int(fields[12]),'major_faults':int(fields[9]),'minor_faults':int(fields[7]),
            'rss_bytes':int(status['VmRSS'].split()[0])*1024,'swap_bytes':int(status['VmSwap'].split()[0])*1024,
            'threads':int(status['Threads']),'read_bytes':io['read_bytes'],'environment':env})
    except (FileNotFoundError,ProcessLookupError): pass
print(json.dumps({'monotonic_seconds':time.monotonic(),'clock_ticks_per_second':os.sysconf('SC_CLK_TCK'),
    'container':name,'container_id':item['Id'],'graph_processes':processes,
    'memory_current':int(read('memory.current')),'swap_current':int(read('memory.swap.current')),
    'memory_events':read('memory.events'),'memory_pressure':read('memory.pressure'),'io_pressure':read('io.pressure')}))
'''


def pressure_total(text):
    rows = [line for line in text.splitlines() if line.startswith('full ')]
    if len(rows) != 1:
        raise ValueError('Expected one full-pressure row')
    values = dict(part.split('=', 1) for part in rows[0].split()[1:])
    return int(values['total'])


def compare(before, after):
    if before['container_id'] != after['container_id']:
        raise ValueError('Container changed between samples')
    elapsed = after['monotonic_seconds'] - before['monotonic_seconds']
    if elapsed <= 0 or before['clock_ticks_per_second'] != after['clock_ticks_per_second']:
        raise ValueError('Invalid sampling interval')
    result = {'elapsed_seconds': elapsed, 'memory_current': after['memory_current'],
              'swap_current': after['swap_current'], 'graph_comparable': False,
              'memory_full_stall_fraction': (pressure_total(after['memory_pressure']) - pressure_total(before['memory_pressure'])) / (elapsed * 1e6),
              'io_full_stall_fraction': (pressure_total(after['io_pressure']) - pressure_total(before['io_pressure'])) / (elapsed * 1e6)}
    first, second = before['graph_processes'], after['graph_processes']
    if len(first) == len(second) == 1 and first[0]['pid'] == second[0]['pid']:
        a, b = first[0], second[0]
        result.update(graph_comparable=True, graph_pid=b['pid'], elf_machine=b['elf_machine'],
                      cpu_cores_used=(b['cpu_ticks'] - a['cpu_ticks']) / before['clock_ticks_per_second'] / elapsed,
                      major_faults=b['major_faults'] - a['major_faults'],
                      actual_read_bytes=b['read_bytes'] - a['read_bytes'],
                      graph_rss_bytes=b['rss_bytes'], graph_swap_bytes=b['swap_bytes'],
                      graph_environment=b['environment'])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=float, default=30)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 45:
        parser.error('Sampling interval must be 1 to 45 seconds')
    receipt = json.loads(args.receipt.read_text())
    name = receipt['container']
    if not re.fullmatch(r'ct1105-a16-platform-run-\d{8}T\d{6}Z-[0-9a-f]{6}', name):
        raise ValueError('Expected this project\'s platform container')
    if args.output.exists():
        raise ValueError('Use a new probe output')
    def sample():
        return json.loads(dumpvars.guest('sudo', '-n', 'python3', '-c', GUEST, name, timeout=20).stdout)
    before = sample()
    time.sleep(args.seconds)
    after = sample()
    result = {'before': before, 'after': after, 'comparison': compare(before, after)}
    with args.output.open('x') as handle:
        json.dump(result, handle, indent=2)
        handle.write('\n')
    print(json.dumps(result['comparison'], indent=2))


if __name__ == '__main__':
    main()
