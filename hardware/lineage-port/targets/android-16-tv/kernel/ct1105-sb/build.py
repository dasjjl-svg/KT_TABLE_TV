#!/usr/bin/env python3
import argparse
import datetime
import hashlib
import json
import re
import struct
import subprocess
import sys
import uuid
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
RUNTIME = ROOT / 'runtime/lineage-23.2/kernel/ct1105-sb'
LIMA = ROOT / 'hardware/lineage-port/targets/lineage-16.0/host/lima.py'
DTS = HERE / 'hi3798cv200-ct1105-sb-minimal.dts'
GUEST_KERNELS = {
    'upstream': '/mnt/android16-source/kernel-source/linux-adc218676eef25575469234709c2d87185ca223a',
    'android-common': '/mnt/android16-source/kernel-source/android-common-793c58ba801e0ec6ed0c3b71d1a1f091a42d299c',
}


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def command(*args):
    return subprocess.run([str(a) for a in args], text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=90, check=True).stdout


def guest(*args):
    return command(sys.executable, LIMA, 'shell', 'ctpie', *args)


def fdt(blob):
    magic, size, off_struct, off_strings, reserve, version, _, _, strings_size, struct_size = struct.unpack_from('>10I', blob)
    require(magic == 0xd00dfeed and size == len(blob) and version == 17, 'invalid FDT header')
    require(off_struct + struct_size <= size and off_strings + strings_size <= size, 'FDT extent overflow')
    reserves, pos = [], reserve
    while pos + 16 <= len(blob):
        start, count = struct.unpack_from('>QQ', blob, pos)
        pos += 16
        if start == count == 0:
            break
        reserves.append((start, count))
    strings = blob[off_strings:off_strings+strings_size]
    pos, end, stack, nodes = off_struct, off_struct + struct_size, [], {}
    while pos < end:
        token = struct.unpack_from('>I', blob, pos)[0]
        pos += 4
        if token == 1:
            stop = blob.index(b'\0', pos, end)
            stack.append(blob[pos:stop].decode('ascii'))
            nodes['/' + '/'.join(stack[1:])] = {}
            pos = (stop + 4) & ~3
        elif token == 2:
            require(bool(stack), 'FDT node stack underflow')
            stack.pop()
        elif token == 3:
            length, name_offset = struct.unpack_from('>II', blob, pos)
            pos += 8
            require(pos + length <= end and name_offset < strings_size, 'FDT property overflow')
            name = strings[name_offset:strings.index(b'\0', name_offset)].decode('ascii')
            nodes['/' + '/'.join(stack[1:])][name] = blob[pos:pos+length]
            pos = (pos + length + 3) & ~3
        elif token == 4:
            continue
        elif token == 9:
            require(not stack, 'FDT node stack is not empty')
            return nodes, reserves
        else:
            raise ValueError('unexpected FDT token')
    raise ValueError('missing FDT end token')


def cells(raw):
    require(len(raw) % 4 == 0, 'non-cell property')
    return list(struct.unpack('>' + 'I' * (len(raw)//4), raw))


def strings(raw):
    return raw.rstrip(b'\0').decode('ascii').split('\0')


def validate(blob, stock_blob, iomem, source_kind='upstream'):
    nodes, reserved = fdt(blob)
    stock, stock_reserved = fdt(stock_blob)
    require(reserved == stock_reserved == [(0, 0x10000), (0x0fff0000, 0x100000)], 'stock reservations changed')
    ram = re.findall(r'^([0-9a-f]+)-([0-9a-f]+) : System RAM$', iomem, re.M)
    require(ram == [('00000000', '7befffff')], 'stock RAM extent changed')
    require(cells(nodes['/memory@0']['reg']) == [0, 0, 0, 0x7bf00000], 'candidate RAM differs from saved iomem')
    require(cells(nodes['/']['#address-cells']) == cells(nodes['/']['#size-cells']) == [2], 'ARM64 root cells incorrect')
    require(nodes['/psci']['compatible'] == stock['/psci']['compatible'] and nodes['/psci']['method'] == stock['/psci']['method'], 'PSCI changed')
    for i in range(4):
        cpu = nodes['/cpus/cpu@' + str(i)]
        old = stock['/cpus/cluster0/cpu@' + str(i)]
        require(cells(cpu['reg']) == [0, i] and cells(old['reg']) == [i], 'CPU MPIDR mismatch')
        require(cpu['compatible'] == old['compatible'] == b'arm,cortex-a53\0', 'CPU type mismatch')
        require(cpu['enable-method'] == old['enable-method'] == b'psci\0', 'CPU enable method mismatch')
    soc = '/soc@f0000000'
    uart = soc + '/serial@8b00000'
    old_uart = stock['/soc/amba/uart@0xf8b00000']
    require(cells(nodes[soc]['ranges']) == [0, 0, 0xf0000000, 0x10000000], 'SoC MMIO range changed')
    require(cells(nodes[uart]['reg']) == [0x8b00000, 0x1000], 'UART register mismatch')
    require(0xf0000000 + cells(nodes[uart]['reg'])[0] == cells(old_uart['reg'])[0], 'UART physical address mismatch')
    for key in ('interrupts', 'arm,primecell-periphid'):
        require(nodes[uart][key] == old_uart[key], 'UART ' + key + ' mismatch')
    require(nodes['/clock-uart']['clock-frequency'] == stock['/clocks/clk_75m']['clock-frequency'], 'UART clock changed')
    require(cells(nodes['/clock-uart']['clock-frequency']) == [75000000], 'UART clock is not 75MHz')
    clock_phandle = cells(nodes['/clock-uart']['phandle'])[0]
    require(cells(nodes[uart]['clocks']) == [clock_phandle, clock_phandle], 'UART does not use fixed clock exclusively')
    require(strings(nodes[uart]['clock-names']) == ['uartclk', 'apb_pclk'], 'UART clock names incorrect')
    require(nodes['/timer']['interrupts'] == stock['/soc/amba/arm-timer']['interrupts'], 'timer IRQs differ from stock')
    require(nodes['/timer']['clock-frequency'] == stock['/soc/amba/arm-timer']['clock-frequency'], 'timer frequency changed')
    require(cells(nodes['/timer']['interrupts']) == [1, 13, 0xf04, 1, 14, 0xf04], 'unexpected physical timer PPIs')
    require(cells(nodes['/interrupt-controller@f1001000']['reg']) == [0, 0xf1001000, 0, 0x1000, 0, 0xf1002000, 0, 0x2000], 'GIC window mismatch')
    require('interrupts' not in nodes['/interrupt-controller@f1001000'], 'unrequested GIC virtualization IRQ present')
    require(nodes['/chosen'] == {'stdout-path': b'serial0:115200n8\0'}, 'unexpected chosen fields')

    def available(path):
        while True:
            if nodes[path].get('status', b'okay\0') not in (b'okay\0', b'ok\0'):
                return False
            if path == '/':
                return True
            path = path.rsplit('/', 1)[0] or '/'

    enabled = {p for p, props in nodes.items() if 'compatible' in props and available(p)}
    allowed = {'/', '/psci', '/l2-cache', '/interrupt-controller@f1001000', '/timer', soc, uart, '/clock-uart'}
    allowed.update('/cpus/cpu@' + str(i) for i in range(4))
    require(enabled == allowed, 'unexpected enabled compatible nodes: ' + str(enabled ^ allowed))
    require(not any(b'poplar' in value.lower() for props in nodes.values() for value in props.values()), 'Poplar property imported')
    require(not any('gpios' in key for p in enabled for key in nodes[p]), 'enabled GPIO consumer')
    require(not any(key in nodes[p] for p in enabled for key in ('dmas', 'dma-coherent', 'iommus')), 'unexpected DMA assumptions')
    if source_kind == 'android-common':
        require(cells(nodes[soc]['dma-ranges']) == [0, 0, 0, 0x40000000], 'ACK 1GiB identity DMA aperture changed')
    else:
        require('dma-ranges' not in nodes[soc], 'unverified DMA address translation added')
    forbidden = {'serial-number', 'mac-address', 'local-mac-address', 'wifi-password', 'ssid'}
    require(not any(forbidden & set(props) for props in nodes.values()), 'device-specific identifying property added')
    return {
        'node_count': len(nodes), 'enabled_compatible_nodes': sorted(enabled),
        'disabled_compatible_node_count': sum('compatible' in props and not available(p) for p, props in nodes.items()),
        'memory_bytes': 0x7bf00000,
        'preserved_memreserve': [{'start': hex(a), 'bytes': z} for a, z in reserved],
        'CPU_MPIDs': [0, 1, 2, 3], 'PSCI_method': 'smc',
        'UART_physical_address': '0xf8b00000', 'UART_fixed_clock_hz': 75000000,
        'timer_physical_PPIs': [13, 14], 'timer_frequency_hz': 24000000,
        'DMA_channels_described_on_enabled_nodes': False, 'storage_network_USB_DMA_masters_enabled': False,
        'inherited_SoC_DMA_aperture_bytes': 0x40000000 if source_kind == 'android-common' else None,
        'Poplar_properties_imported': False,
        'bootargs_or_initrd_addresses_added': False,
        'DTB_contains_unique_device_identifiers_or_network_credentials': False,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--source', choices=tuple(GUEST_KERNELS), default='upstream')
    args = parser.parse_args()
    lock_path = HERE / ('android-common-source-lock.json' if args.source == 'android-common' else 'source-lock.json')
    lock = json.loads(lock_path.read_text())
    guest_kernel = GUEST_KERNELS[args.source]
    sources = {}
    for name, item in lock['sources'].items():
        path = ROOT / item['path']
        raw = path.read_bytes()
        require(sha(raw) == item['sha256'] and len(raw) == item['bytes'], 'source changed: ' + name)
        sources[name] = raw
    require('#include "hi3798cv200.dtsi"' in DTS.read_text() and 'poplar' not in DTS.read_text().lower(), 'DTS source inclusion mismatch')
    RUNTIME.mkdir(parents=True, exist_ok=True)
    name = 'run-' + datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    out = RUNTIME / name
    out.mkdir()
    record = {'scope': 'Offline CT1105-SB minimal ARM64 EL1 DTB candidate; no boot image, device connection or firmware write',
              'source_kind': args.source, 'kernel_source_commit': lock['linux_commit'],
              'source_lock_sha256': sha(lock_path.read_bytes()), 'sources': lock['sources'],
              'DTS_sha256': sha(DTS.read_bytes()), 'status': 'sources_verified',
              'compiled': False, 'device_accessed': False, 'boot_tested': False, 'flash_ready': False,
              'limits': ['EL1 physical timer candidate; EL2/KVM is not enabled by this description.',
                        'RAM extent comes from archived stock iomem and mem=1983M; physical RAM size is not newly measured.',
                        'The upper memory outside the stock RAM extent remains unavailable to this kernel.',
                        'Stock fixed 75MHz UART clock assumes firmware already enabled the UART clock and pinmux.',
                        'GIC CPU window size is the Linux 6.12 SoC value; saved stock DTB described only 0x100 bytes at the same base.',
                        'No display, storage, network, audio, USB, GPIO consumers or firmware DMA engines are enabled.',
                        'Disabling Linux device nodes does not quiesce DMA already running in firmware; safe handoff remains unverified.',
                        'The local kaonmedia,ct1105-sb compatible has no upstream board binding; full dt-schema validation is not claimed.',
                        'SMP PSCI CPU_ON64, secure-memory constraints and actual console/timer operation require later runtime verification.']}
    try:
        if args.execute:
            base = '/work/android16-ct-dtb/' + name
            record['guest_directory'] = base
            guest('sudo', '-n', 'install', '-d', '-m', '0755', '-o', '501', '-g', '1000', base)
            command(sys.executable, LIMA, 'copy', DTS, 'ctpie:' + base + '/candidate.dts')
            command(sys.executable, LIMA, 'copy', ROOT / lock['sources']['compiled_dtc']['path'], 'ctpie:' + base + '/dtc')
            program = '''import hashlib,json,pathlib,subprocess,sys
base=pathlib.Path(sys.argv[1]);kernel=pathlib.Path(sys.argv[2]);expected=json.loads(sys.argv[3])
for path,digest in expected.items():
 if hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()!=digest:raise ValueError('Guest source mismatch: '+path)
subprocess.run(['gcc','-E','-nostdinc','-undef','-D__DTS__','-x','assembler-with-cpp','-I'+str(kernel/'scripts/dtc/include-prefixes'),'-I'+str(kernel/'arch/arm64/boot/dts/hisilicon'),str(base/'candidate.dts'),'-o',str(base/'candidate.preprocessed.dts')],check=True)
subprocess.run([str(base/'dtc'),'-I','dts','-O','dtb','-o',str(base/'candidate.dtb'),str(base/'candidate.preprocessed.dts')],check=True)
subprocess.run([str(base/'dtc'),'-I','dtb','-O','dts','-o',str(base/'candidate.roundtrip.dts'),str(base/'candidate.dtb')],check=True)
print(subprocess.check_output([str(base/'dtc'),'--version'],text=True).strip())
print(json.dumps({'dtb_sha256':hashlib.sha256((base/'candidate.dtb').read_bytes()).hexdigest(),'dtb_bytes':(base/'candidate.dtb').stat().st_size}))
'''
            expected = {base + '/candidate.dts': record['DTS_sha256'],
                        base + '/dtc': lock['sources']['compiled_dtc']['sha256'],
                        guest_kernel + '/arch/arm64/boot/dts/hisilicon/hi3798cv200.dtsi': lock['sources']['linux_soc_dtsi']['sha256']}
            for key, item in lock['sources'].items():
                if key.startswith('dt_binding_'):
                    expected[guest_kernel + '/include/dt-bindings/' + key[len('dt_binding_'):]] = item['sha256']
            log = guest('python3', '-c', program, base, guest_kernel, json.dumps(expected))
            (out / 'compile.log').write_text(log)
            for filename in ('candidate.dtb', 'candidate.preprocessed.dts', 'candidate.roundtrip.dts'):
                command(sys.executable, LIMA, 'copy', 'ctpie:' + base + '/' + filename, out / filename)
            result = validate((out / 'candidate.dtb').read_bytes(), sources['stock_dtb'], sources['stock_iomem'].decode(), args.source)
            record.update(status='compiled_and_structurally_verified_candidate', compiled=True, validation=result,
                          artifacts={p.name: {'sha256': sha(p.read_bytes()), 'bytes': p.stat().st_size} for p in sorted(out.glob('candidate.*'))})
        for name, item in lock['sources'].items():
            require((ROOT / item['path']).read_bytes() == sources[name], 'source changed during run: ' + name)
    except Exception as error:
        record.update(status='failed', error=str(error))
        if isinstance(error, subprocess.CalledProcessError):
            record['command_output'] = error.stdout
        raise
    finally:
        (out / 'result.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps({'status': record['status'], 'result': str(out / 'result.json'), 'boot_tested': False}))


if __name__ == '__main__':
    main()
