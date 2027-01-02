"""Verify a 1.1.7 or 1.1.8 USB system.img offline, without mounting it or opening a device."""
import hashlib
import json
from pathlib import Path
import struct
import sys

MIB, SECTOR, BLOCK, META = 1 << 20, 512, 4096, 65536
SLOT, FS_BYTES, GROUP = 800*MIB, 768*MIB, 767*MIB
SIZES = dict(system=425, vendor=119, product=131, system_ext=70, system_app=7, system_priv=13)
ROLES = tuple(SIZES)
READONLY = ('system', 'vendor')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).digest()


def valid_checksum(blob, off):
    return sha(blob[:off]+bytes(32)+blob[off+32:]) == blob[off:off+32]


def parse_header(raw, sizes=SIZES):
    """Accept only our pinned LP v10.0 geometry, complete redundant copies, and linear extents."""
    require(sizes == SIZES, "unexpected geometry")
    require(len(raw)==MIB and not any(raw[:BLOCK]), 'Reserved LP bytes')
    geo=raw[BLOCK:2*BLOCK]
    require(geo==raw[2*BLOCK:3*BLOCK] and struct.unpack_from('<II',geo)==(0x616c4467,52)
            and valid_checksum(geo[:52],8) and struct.unpack_from('<3I',geo,40)==(META,2,BLOCK)
            and not any(geo[52:]), 'Geometry or backup mismatch')
    slots = raw[3*BLOCK:3*BLOCK+4*META]
    primary=slots[:META]
    require(slots==primary*4 and not any(raw[3*BLOCK+4*META:]), 'Mismatched LP copies or padding')
    header=primary[:128]
    require(struct.unpack_from('<IHHI',header)==(0x414c5030,10,0,128) and
            valid_checksum(header,12),'Header version or checksum')
    length,=struct.unpack_from('<I',header,44)
    tables=primary[128:128+length]
    require(length==616 and sha(tables)==header[48:80] and not any(primary[128+length:]),
            'Wrong LP tables checksum or size')
    require(struct.unpack_from('<12I',header,80)==(0,6,52,312,6,24,456,2,48,552,1,64),
            'Unexpected LP table counts or offsets')
    def name36(s):
        return s.encode().ljust(36,b'\0')
    for pos,name,limit in [(456,'default',0),(504,'ct1105',GROUP)]:
        require(struct.unpack_from('<36sIQ',tables,pos)==(name36(name),0,limit),'LP group')
    device = struct.unpack_from('<QIIQ36sI',tables,552)
    require(device==(MIB//SECTOR,MIB,0,SLOT,name36('system'),0), 'Expected p15 as sole block device')
    cursor=MIB
    result={}
    for idx,name in enumerate(ROLES):
        entry=struct.unpack_from('<36sIIII',tables,52*idx)
        require(entry==(name36(name),int(name in READONLY),idx,1,1), 'Wrong name, attribute, extent, or group')
        n,kind,start,source=struct.unpack_from('<QIQI',tables,312+24*idx)
        size=n*SECTOR
        require(kind==source==0 and start*SECTOR==cursor and size==sizes[name]*MIB
                and cursor+size<=FS_BYTES, 'Gap, overlap, wrong size, or reserved tail collision')
        result[name]=dict(offset=cursor,bytes=size,first_sector=start,sectors=n)
        cursor+=size
    return result


def verify(path):
    expected = json.loads(Path(__file__).with_name('layout.json').read_bytes())
    require(path.is_file() and not path.is_symlink() and path.stat().st_size == SLOT, 'Expected a regular 800 MiB image')
    with path.open('rb') as src:
        total = hashlib.sha256()
        header = src.read(MIB)
        total.update(header)
        areas = parse_header(header)
        require(areas == expected['layout']['extents'] and
                sha(header).hex() == expected['layout']['prefix_sha256'], 'LP layout drift')
        for name, region in areas.items():
            require(src.tell() == region['offset'], 'unexpected offset')
            spec = expected['logical'][name]
            digest = hashlib.sha256()
            for i in range(SIZES[name]):
                buf = src.read(MIB)
                require(len(buf) == MIB, 'short read')
                if not i:
                    if name in READONLY:
                        require(buf[1024:1028] == bytes.fromhex('1020f5f2'), 'F2FS magic')
                    else:
                        require(buf[1080:1082] == bytes.fromhex('53ef'), 'ext4 magic')
                total.update(buf)
                digest.update(buf)
            require(digest.hexdigest() == spec['sha256'], 'digest mismatch '+name)
            print(name, spec['fs'], SIZES[name], 'MiB OK')
        padding = src.read(FS_BYTES-src.tell())
        tail = src.read()
        require(len(padding) == 2*MIB and not any(padding) and len(tail) == 32*MIB and
                sha(tail).hex() == expected['layout']['tail_sha256'], 'reserved space changed')
        total.update(padding)
        total.update(tail)
        require(total.hexdigest() == expected['sha256'], 'system digest')
        print('PASS full image', total.hexdigest())


if __name__ == '__main__':
    verify(Path(sys.argv[1]))
