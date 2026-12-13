#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

import build


def read_run(directory):
    receipt = json.loads((directory / 'result.json').read_text())
    blob = (directory / 'candidate.dtb').read_bytes()
    build.require(receipt['status'] == 'compiled_and_structurally_verified_candidate', 'input run did not pass')
    build.require(build.sha(blob) == receipt['artifacts']['candidate.dtb']['sha256'], 'DTB differs from receipt')
    stock = build.ROOT / receipt['sources']['stock_dtb']['path']
    iomem = build.ROOT / receipt['sources']['stock_iomem']['path']
    build.require(build.sha(stock.read_bytes()) == receipt['sources']['stock_dtb']['sha256'], 'stock DTB changed')
    build.require(build.sha(iomem.read_bytes()) == receipt['sources']['stock_iomem']['sha256'], 'stock iomem changed')
    return receipt, blob, stock.read_bytes(), iomem.read_text()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--upstream', type=Path, required=True)
    parser.add_argument('--android-common', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=build.RUNTIME / 'upstream-vs-ack.json')
    args = parser.parse_args()
    a, first, stock, iomem = read_run(args.upstream)
    b, second, stock_b, iomem_b = read_run(args.android_common)
    build.require(stock == stock_b and iomem == iomem_b, 'stock references differ')
    build.require(a['DTS_sha256'] == b['DTS_sha256'] == build.sha(build.DTS.read_bytes()), 'candidates were not built from the same DTS')
    va = build.validate(first, stock, iomem, 'upstream')
    vb = build.validate(second, stock, iomem, 'android-common')
    na, ra = build.fdt(first)
    nb, rb = build.fdt(second)
    build.require(ra == rb and set(na) == set(nb), 'node/reservation sets differ')
    changes = []
    for path in sorted(na):
        for key in sorted(set(na[path]) | set(nb[path])):
            av, bv = na[path].get(key), nb[path].get(key)
            if av != bv:
                changes.append({'node': path, 'property': key,
                                'upstream_hex': av.hex() if av is not None else None,
                                'android_common_hex': bv.hex() if bv is not None else None})
    build.require(changes == [{'node': '/soc@f0000000', 'property': 'dma-ranges',
                              'upstream_hex': None, 'android_common_hex': '00000000000000000000000040000000'}],
                  'unexpected upstream/ACK DTB semantic differences')
    build.require(va['enabled_compatible_nodes'] == vb['enabled_compatible_nodes'], 'enabled devices changed')
    report = {
        'status': 'same_minimal_candidate_with_inherited_ACK_DMA_aperture',
        'scope': 'Offline compiled DTB semantic comparison; no device or boot image',
        'DTS_sha256': a['DTS_sha256'],
        'upstream': {'run': str(args.upstream), 'sha256': build.sha(first), 'bytes': len(first)},
        'android_common': {'run': str(args.android_common), 'sha256': build.sha(second), 'bytes': len(second),
                           'source_commit': b['kernel_source_commit']},
        'semantic_property_differences': changes,
        'enabled_compatible_nodes_identical': True,
        'preserved_memory_and_reservations_identical': True,
        'inherited_DMA_aperture_bytes': 0x40000000,
        'DMA_translation': 'ACK SoC source adds a 1GiB identity aperture; candidate declares no DMA channels and enables no storage/network/USB masters.',
        'future_DMA_constraint': 'Any later DMA device enablement must respect the 1GiB aperture and be reviewed against buffers above it; current RAM extends beyond that aperture.',
        'peripheral_or_GPIO_configuration_added': False,
        'device_accessed': False, 'boot_tested': False, 'flash_ready': False,
    }
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'result': str(args.output),
                      'ACK_dtb_sha256': build.sha(second), 'ACK_dtb_bytes': len(second)}))


if __name__ == '__main__':
    main()
