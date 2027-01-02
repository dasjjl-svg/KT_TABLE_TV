# SPDX-License-Identifier: MIT
"""Disk images for the virtual TV: an eMMC described as a list of regions, and a FAT32 USB stick.

Everything here is made up. No byte comes from a real TV: text, keys, signatures and file systems are
generated from fixed seeds, and the MAC address is from the range reserved for documentation.
"""
import array
import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import zlib
from functools import lru_cache
from pathlib import Path

MIB = 1 << 20
EMMC_BYTES = 7818182656         # the real unit
ENV_BYTES = 0x10000
ADVCA = b"Hisilicon_ADVCA_ImgHead_MagicNum"
MAC = "00:00:5E:00:53:01"       # RFC 7042 documentation range

# (name, start, size) in MiB; size 0 is the rest. SLOT_LAYOUT(2) is what bootid=2 calls the areas.
_FRONT = [("bootargs1", 0, 1), ("bootargs2", 1, 1), ("deviceinfo", 2, 2), ("baseparam", 4, 8), ("pqparam", 12, 8),
          ("logo", 20, 20), ("securestore", 40, 20), ("fastplay", 60, 40), ("fastplaybak", 100, 40),
          ("misc", 140, 20), ("qbboot", 160, 1), ("qbdata", 161, 300), ("trustedcore", 461, 40)]
LINEAGE_LAYOUT = _FRONT + [("tmpdata", 501, 80), ("system", 581, 800), ("recovery", 1381, 40), ("kernel", 1421, 40),
                           ("cache", 1461, 256), ("userdata", 1717, 0)]


def stock_layout(slot):
    """Partition names of a stock TV. The other slot's three areas are only called reserved1 to reserved3."""
    active, other = ("recovery", "kernel", "system"), ("reserved1", "reserved2", "reserved3")
    one, two = (active, other) if slot == 1 else (other, active)
    return _FRONT + [(one[0], 501, 40), (one[1], 541, 40), (one[2], 581, 800),
                     (two[0], 1381, 40), (two[1], 1421, 40), (two[2], 1461, 800),
                     ("cache", 2261, 800), ("tmpdata", 3061, 32), ("userdata", 3093, 0)]


def blkdevparts(layout):
    return "mmcblk0:" + ",".join(f"{size}M({name})" if size else f"-({name})" for name, _, size in layout)


def noise(seed, size):
    """Repeatable bytes that do not compress and contain no all-zero block."""
    return hashlib.shake_128(str(seed).encode()).digest(size)


def write_sparse(out, offset, source, chunk=MIB):
    """Copies a binary file object to out at offset and leaves holes where it is zero. Returns the length."""
    done = 0
    while True:
        data = source.read(chunk)
        if not data:
            return done
        if data.count(0) != len(data):
            out.seek(offset + done)
            out.write(data)
        done += len(data)


def sha256_of(read, size, chunk=4 * MIB):
    digest = hashlib.sha256()
    for at in range(0, size, chunk):
        digest.update(read(at, min(chunk, size - at)))
    return digest.hexdigest()


# ---- synthetic contents ----

@lru_cache(None)
def test_key():
    """RSA-2048 with exponent 3, as the boot chain uses, derived from a fixed text. Returns (n, d)."""
    def prime(seed):
        n = int.from_bytes(noise(seed, 128), "big") | 3 << 1022 | 1
        small = [p for p in range(3, 2000, 2) if all(p % q for q in range(3, int(p ** 0.5) + 1, 2))]
        while True:
            n += 2
            if n % 3 == 2 and all(n % p for p in small) and pow(2, n - 1, n) == 1 and pow(5, n - 1, n) == 1:
                return n

    p, q = prime("virtual TV test key p"), prime("virtual TV test key q")
    return p * q, pow(3, -1, (p - 1) * (q - 1))


def sign(data):
    """PKCS#1 v1.5 with SHA-256 by the test key."""
    n, d = test_key()
    info = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(data).digest()
    block = b"\0\1" + b"\xff" * (256 - 3 - len(info)) + b"\0" + info
    return pow(int.from_bytes(block, "big"), d, n).to_bytes(256, "big")


def env(variables):
    """A 64 KiB U-Boot environment: CRC-32, then "name=value" strings."""
    text = b"".join(f"{name}={value}\0".encode() for name, value in variables) + b"\0"
    body = text.ljust(ENV_BYTES - 4, b"\0")
    return struct.pack("<I", zlib.crc32(body)) + body


def signed_env(data):
    """The 128 KiB a stock TV keeps in bootargs1, bootargs2 and the SPI flash."""
    block = bytearray(ADVCA.ljust(ENV_BYTES, b"\0"))
    block[0x50:0x70] = hashlib.sha256(data).digest()
    block[0x74:0x174] = sign(data)
    return data + bytes(block)


def signed_image(seed, size):
    """A trustedcore, kernel or recovery area: header, body, signature."""
    body_end = 0x2000 + size
    head = ADVCA.ljust(0x28, b"\0") + struct.pack("<5I", body_end + 256, 0x2000, body_end, body_end, 256)
    data = head.ljust(0x2000, b"\0") + noise(seed, size)
    return data + sign(data)


def stock_env(slot):
    """Only the shape follows a stock TV; the values are invented."""
    kernel = {1: "0x10E800", 2: "0x2C6800"}[slot]
    return env([
        ("bootdelay", "0"), ("baudrate", "115200"), ("ethaddr", MAC), ("ipaddr", "192.0.2.10"),
        ("bootcmd", f"mmc read 0 0x7E700000 0xE6800 0x5000;bootm 0x7E700000;mmc read 0 0x1FFBFC0 {kernel} 0x5000; "
                    "bootm 0x1FFBFC0"),
        ("bootargs", f"console=ttyAMA0,115200 virtualtv=1 bootid={slot} mtdparts=hi_sfc:1M(fastboot),1M(bootargs) "
                     f"blkdevparts={blkdevparts(stock_layout(slot))}")])


def usb_env():
    """Starts from the stick first, as the installer expects to find it after an installation."""
    return env([("bootcmd", "usb start;fatload usb 0:1 0x1FFBFC0 ct1105.img;bootm 0x1FFBFC0;"
                            "mmc read 0 0x1FFBFC0 0x1E000 0x10000;bootm 0x1FFBFC0"),
                ("bootargs", f"console=ttyAMA0,115200 virtualtv=1 blkdevparts={blkdevparts(LINEAGE_LAYOUT)}")])


def spi_nor(slot=2):
    """4 MiB SPI flash as the helper would read it: public key, noise for fastboot, two signed environments."""
    flash = bytearray(b"\xff" * (4 * MIB))
    flash[:0x49400] = test_key()[0].to_bytes(256, "big") + (3).to_bytes(256, "big") + noise("fastboot", 0x49400 - 512)
    for at in (0x100000, 0x200000):
        flash[at:at + 0x20000] = signed_env(stock_env(slot))
    return bytes(flash)


def filesystem(size, label, files):
    """The bytes of an ext4 image, for a payload."""
    with tempfile.NamedTemporaryFile() as image:
        image.truncate(size)
        Ext4(size, label, files).put(image.name, 0)
        return Path(image.name).read_bytes()


class Fill:
    """size bytes of one value."""
    def __init__(self, value, size):
        self.value, self.size = value, size

    def put(self, path, offset):
        with open(path, "r+b") as out:
            out.seek(offset)
            for at in range(0, self.size, 16 * MIB):
                out.write(bytes([self.value]) * min(16 * MIB, self.size - at))


class Ext4:
    """A real ext4 file system made by mke2fs, size in bytes, with files {name: bytes}."""
    def __init__(self, size, label, files):
        self.size, self.label, self.files = size, label, files

    def put(self, path, offset):
        with tempfile.TemporaryDirectory() as folder:
            for name, data in self.files.items():
                file = Path(folder, name)
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
                os.utime(file, (1577836800, 1577836800))
            uuid = hashlib.md5(self.label.encode()).hexdigest()
            uuid = "-".join((uuid[:8], uuid[8:12], uuid[12:16], uuid[16:20], uuid[20:]))
            subprocess.run([mke2fs(), "-q", "-F", "-t", "ext4", "-b", "4096", "-N", "2048", "-J", "size=4", "-m", "0",
                            "-L", self.label, "-U", uuid, "-d", folder, "-E",
                            f"offset={offset},hash_seed={uuid},lazy_itable_init=1,root_owner=0:0",
                            str(path), str(self.size // 4096)],
                           check=True, env=dict(os.environ, E2FSPROGS_FAKE_TIME="1577836800"))


def mke2fs():
    """Homebrew's first: the one in Android's platform-tools comes without e2fsck."""
    for found in ("/opt/homebrew/opt/e2fsprogs/sbin/mke2fs", shutil.which("mke2fs")):
        if found and os.path.exists(found):
            return found
    raise FileNotFoundError("mke2fs is missing (brew install e2fsprogs)")


def _files(seed, fill_mib):
    return {"build.prop": f"ro.virtualtv.area={seed}\n".encode(), "etc/readme.txt": b"synthetic test data\n",
            "data/noise.bin": noise(seed, fill_mib * MIB)}


def stock_regions(slot=2, mac=MAC, fill_mib=8):
    """A TV as it leaves the factory, both slots filled. fill_mib of incompressible data per file system."""
    rest = EMMC_BYTES - 3093 * MIB
    return [(0, signed_env(stock_env(1))), (1, signed_env(stock_env(slot))),
            (2, mac.encode() + b"\0" * 15 + b"VTV0000000001"), (4, noise("baseparam", 8192)),
            (12, noise("pqparam", 65536)), (20, b"BM" + noise("logo", 400000)), (40, noise("securestore", MIB)),
            (160, noise("qbboot", 4096)), (161, Fill(0xFF, 300 * MIB)),
            (461, signed_image("trustedcore", 3 * MIB)),
            (501, signed_image("recovery 1", 9 * MIB)), (541, signed_image("kernel 1", 9 * MIB)),
            (581, Ext4(800 * MIB, "system1", _files("system 1", fill_mib))),
            (1381, signed_image("recovery 2", 9 * MIB)), (1421, signed_image("kernel 2", 9 * MIB)),
            (1461, Ext4(800 * MIB, "system2", _files("system 2", fill_mib))),
            (2261, Ext4(800 * MIB, "cache", _files("cache", 1))), (3061, Ext4(32 * MIB, "tmpdata", _files("tmpdata", 1))),
            (3093, Ext4(rest // 4096 * 4096, "userdata", _files("userdata", fill_mib)))]


def lineage_regions(mac=MAC, fill_mib=8):
    """A TV that already runs this project's system. Its userdata offers "keep the settings"."""
    return [entry for entry in stock_regions(mac=mac, fill_mib=0) if entry[0] < 501 and entry[0] != 1] + [
        (1, usb_env().ljust(2 * ENV_BYTES, b"\0")), (60, b"ANDROID!" + noise("boot", 24 * MIB)),
        (501, Ext4(80 * MIB, "metadata", _files("metadata", 1))),
        (581, bytes(1024) + b"\xe2\xe1\xf5\xe0" + noise("lineage system", fill_mib * MIB)),     # EROFS magic only
        (1461, Ext4(256 * MIB, "cache", _files("lineage cache", 1))),
        (1717, Ext4((EMMC_BYTES - 1717 * MIB) // 4096 * 4096, "CT1105_DATA", _files("lineage data", fill_mib)))]


class Image:
    def __init__(self, path):
        self.path = Path(path).resolve()

    def clone(self, path):
        """An independent copy that takes no space until it changes (APFS)."""
        Path(path).unlink(missing_ok=True)
        subprocess.run(["cp", "-c", str(self.path), str(path)], check=True)
        return type(self)(path)


class Emmc(Image):
    """The TV's storage. Offsets count from the start of the user area, as on the contract's MiB tables.

    boot_bytes is non-zero when the file also holds boot0 and boot1 of that size in front of the user area.
    """
    def __init__(self, path):
        super().__init__(path)
        extra = self.path.stat().st_size - EMMC_BYTES
        if extra not in (0, 2 * 4 * MIB):
            raise ValueError(f"{path} is not an eMMC image")
        self.boot_bytes = extra // 2

    @classmethod
    def create(cls, path, regions=(), boot_partitions=False):
        """regions: (start in MiB, content), content being bytes, Fill, Ext4 or the path of a file."""
        base = 2 * 4 * MIB if boot_partitions else 0
        with open(path, "wb") as out:
            out.truncate(base + EMMC_BYTES)
        for start, content in regions:
            if hasattr(content, "put"):
                content.put(path, base + start * MIB)
                continue
            with open(path, "r+b") as out:
                if isinstance(content, bytes):
                    out.seek(base + start * MIB)
                    out.write(content)
                else:
                    with open(content, "rb") as source:
                        write_sparse(out, base + start * MIB, source)
        return cls(path)

    def read(self, offset, size):
        with open(self.path, "rb") as f:
            f.seek(2 * self.boot_bytes + offset)
            return f.read(size)

    def write(self, offset, data):
        with open(self.path, "r+b") as f:
            f.seek(2 * self.boot_bytes + offset)
            f.write(data)

    def sha256(self, offset, size):
        return sha256_of(lambda at, n: self.read(offset + at, n), size)

    def changed(self, before, layout=LINEAGE_LAYOUT):
        """Partition names in which this image differs from an earlier clone of it."""
        names = []
        with open(self.path, "rb") as a, open(before.path, "rb") as b:
            for name, _, _ in layout:
                offset, size = self.area(name, layout)
                a.seek(2 * self.boot_bytes + offset)
                b.seek(2 * before.boot_bytes + offset)
                while size:
                    step = min(size, 4 * MIB)
                    if a.read(step) != b.read(step):
                        names.append(name)
                        break
                    size -= step
        return names

    def area(self, name, layout=LINEAGE_LAYOUT):
        """(offset, size) in bytes of a partition."""
        for part, start, size in layout:
            if part == name:
                return start * MIB, size * MIB if size else EMMC_BYTES - start * MIB
        raise KeyError(name)


def pack(image):
    """The installer's CT1105PACK1 format: only the 4 MiB blocks of an image that are not all zero."""
    blocks = [image[at:at + 4 * MIB] for at in range(0, len(image), 4 * MIB)]
    used = [n for n, block in enumerate(blocks) if block.count(0) != len(block)]
    return (b"CT1105PACK1".ljust(16, b"\0") + struct.pack(f"<QII{len(used)}I", len(image), 4 * MIB, len(used), *used) +
            b"".join(blocks[n] for n in used))


def payload(entries):
    """Installation files for the stick from {file: (target, bytes)}: ({path: bytes}, manifest SHA-256)."""
    files = {f"ct1105/{name}": data for name, (_, data) in entries.items()}
    manifest = "".join(f"{hashlib.sha256(data).hexdigest()} {len(data)} {name} {target}\n"
                       for name, (target, data) in entries.items()).encode()
    files["ct1105/manifest.txt"] = manifest
    return files, hashlib.sha256(manifest).hexdigest()


def helper_folder(emmc, profile="sb", slot=2, model="CT1105_SB", firmware="0.0.0", bl31=b""):
    """What SmartFactory.apk leaves on the stick before it arms a stock TV: {path: bytes}."""
    mac = emmc.read(2 * MIB, 17).decode()
    name = hashlib.sha256(mac.lower().encode()).hexdigest()[:12]
    bootargs2, misc = emmc.read(MIB, 2 * ENV_BYTES), emmc.read(140 * MIB, 64)
    text = (f"ct1105-stock-boot 1\nprofile {profile}\nid {name}\nslot {slot}\nmodel {model}\nfirmware {firmware}\n"
            f"bootargs2 {hashlib.sha256(bootargs2).hexdigest()}\nmisc {hashlib.sha256(misc).hexdigest()}\n")
    files = {"stock-boot.txt": text.encode(), "bootargs2.bin": bootargs2, "misc.bin": misc, "spi-nor.bin": spi_nor(slot)}
    if bl31:
        files["bl31.bin"] = bl31
    return {f"ct1105-stock-{name}/{file}": data for file, data in files.items()}


class Stick(Image):
    """A USB stick: MBR with one FAT32 partition."""
    START = 2048 * 512

    @classmethod
    def create(cls, path, size, files=()):
        """files: {path on the stick: bytes or the path of a file on the Mac}."""
        sectors = size // 512 - 2048
        for per_cluster in (64, 32, 16, 8, 4, 2, 1):
            if per_cluster > 8 and size <= (per_cluster << 29):     # 4 KiB up to 8 GiB, 8 KiB up to 16 GiB ...
                continue
            fat = -(-(sectors - 32 + 2 * per_cluster) * 4 // (512 * per_cluster + 8))
            clusters = (sectors - 32 - 2 * fat) // per_cluster
            if clusters >= 65525:
                break
        else:
            raise ValueError("a FAT32 stick needs at least 34 MiB")
        self = cls.__new__(cls)
        Image.__init__(self, path)
        tree = {}
        for name, content in dict(files).items():
            *folders, leaf = name.strip("/").split("/")
            at = tree
            for folder in folders:
                at = at.setdefault(folder, {})
            at[leaf] = content if isinstance(content, bytes) else Path(content)
        with open(path, "wb") as out:
            out.truncate(size)
            out.seek(446)
            out.write(struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", 0x0C, b"\xfe\xff\xff", 2048, sectors))
            out.seek(510)
            out.write(b"\x55\xaa")
            table = array.array("I", [0x0FFFFFF8, 0x0FFFFFFF])
            data = self.START + (32 + 2 * fat) * 512
            cluster_bytes = per_cluster * 512

            def allocate(length):
                count = max(1, -(-length // cluster_bytes))
                first = len(table)
                if first + count > clusters + 2:
                    raise ValueError("the files do not fit on the stick")
                table.extend(range(first + 1, first + count))
                table.append(0x0FFFFFFF)
                return first

            def put_folder(entries, parent, label=b""):
                count = len(label) // 32 + (2 if parent is not None else 0)
                count += sum(1 + -(-len(name.encode("utf-16-le")) // 26) for name in entries)
                first = allocate(count * 32 + 32)
                blob = bytearray(label)
                if parent is not None:
                    blob += _entry(b".          ", 0x10, first, 0) + _entry(b"..         ", 0x10, parent, 0)
                for number, (name, content) in enumerate(entries.items(), 1):
                    short = _short_name(name, number)
                    blob += _long_name(name, short)
                    if isinstance(content, dict):
                        # ".." of a folder in the root is cluster 0, not the root's own cluster.
                        blob += _entry(short, 0x10, put_folder(content, 0 if parent is None else first), 0)
                        continue
                    length = len(content) if isinstance(content, bytes) else content.stat().st_size
                    if length >= 1 << 32:
                        raise ValueError(f"{name} is too large for FAT32")
                    start = allocate(length) if length else 0
                    blob += _entry(short, 0x20, start, length)
                    if not length:
                        continue
                    where = data + (start - 2) * cluster_bytes
                    if isinstance(content, bytes):
                        out.seek(where)
                        out.write(content)
                    else:
                        with open(content, "rb") as source:
                            write_sparse(out, where, source)
                out.seek(data + (first - 2) * cluster_bytes)
                out.write(blob)
                return first

            put_folder(tree, None, b"VIRTUALTV  \x08" + b"\0" * 20)
            boot = bytearray(512)
            struct.pack_into("<3s8sHBHBHHBHHHII", boot, 0, b"\xeb\x58\x90", b"MSDOS5.0", 512, per_cluster, 32, 2, 0, 0,
                             0xF8, 0, 63, 255, 2048, sectors)
            struct.pack_into("<IHHIHH12xBBBI11s8s", boot, 36, fat, 0, 0, 2, 1, 6, 0x80, 0, 0x29, 0x11050001,
                             b"VIRTUALTV  ", b"FAT32   ")
            boot[510:] = b"\x55\xaa"
            info = struct.pack("<4s480x4sII12x4s", b"RRaA", b"rrAa", clusters + 2 - len(table), len(table), b"\0\0\x55\xaa")
            for sector, block in ((0, boot), (1, info), (6, boot), (7, info)):
                out.seek(self.START + sector * 512)
                out.write(block)
            for copy in range(2):
                out.seek(self.START + (32 + copy * fat) * 512)
                table.tofile(out)
        return self

    def _scan(self):
        """{path: (directory entry flag, clusters, size)} of everything on the stick."""
        with open(self.path, "rb") as f:
            f.seek(446 + 8)
            start = struct.unpack("<I", f.read(4))[0] * 512
            f.seek(start)
            boot = f.read(512)
            per_cluster, reserved = struct.unpack_from("<BH", boot, 13)
            fat_sectors, = struct.unpack_from("<I", boot, 36)
            root, = struct.unpack_from("<I", boot, 44)
            f.seek(start + reserved * 512)
            table = array.array("I", f.read(fat_sectors * 512))
            self._cluster = per_cluster * 512
            self._data = start + (reserved + 2 * fat_sectors) * 512
            found = {}

            def chain(first):
                clusters = []
                while 2 <= first < 0x0FFFFFF8:
                    clusters.append(first)
                    first = table[first] & 0x0FFFFFFF
                return clusters

            def walk(first, prefix):
                blob = bytearray()
                for cluster in chain(first):
                    f.seek(self._data + (cluster - 2) * self._cluster)
                    blob += f.read(self._cluster)
                parts = []
                for at in range(0, len(blob), 32):
                    entry = blob[at:at + 32]
                    if entry[0] == 0:
                        break
                    if entry[0] == 0xE5:
                        parts = []
                    elif entry[11] == 0x0F:
                        parts.insert(0, bytes(entry[1:11] + entry[14:26] + entry[28:32]))
                    else:
                        name = b"".join(parts).decode("utf-16-le").split("\0")[0]
                        parts = []
                        if entry[11] & 8 or entry[0] == 0x2E:
                            continue
                        if not name:
                            # Linux marks a short lower-case name with flags instead of a long entry.
                            stem, kind = (entry[i:j].decode("ascii").rstrip() for i, j in ((0, 8), (8, 11)))
                            stem = stem.lower() if entry[12] & 8 else stem
                            kind = kind.lower() if entry[12] & 16 else kind
                            name = f"{stem}.{kind}" if kind else stem
                        high, low, size = struct.unpack("<H4xHI", entry[20:32])
                        first_cluster = high << 16 | low
                        folder = bool(entry[11] & 0x10)
                        found[prefix + name] = (folder, chain(first_cluster), size)
                        if folder:
                            walk(first_cluster, prefix + name + "/")

            walk(root, "")
            return found

    def files(self):
        """{path: size} of every file."""
        return {name: size for name, (folder, _, size) in self._scan().items() if not folder}

    def _spans(self, name, offset, size):
        folder, clusters, length = self._scan()[name]
        if folder:
            raise IsADirectoryError(name)
        end = length if size is None else min(length, offset + size)
        while offset < end:
            inside = offset % self._cluster
            index = count = offset // self._cluster
            while count + 1 < len(clusters) and clusters[count + 1] == clusters[count] + 1 and \
                    (count + 1) * self._cluster < end:
                count += 1
            take = min(end, (count + 1) * self._cluster) - offset
            yield self._data + (clusters[index] - 2) * self._cluster + inside, take
            offset += take

    def read(self, name, offset=0, size=None):
        out = []
        with open(self.path, "rb") as f:
            for where, take in self._spans(name, offset, size):
                f.seek(where)
                out.append(f.read(take))
        return b"".join(out)

    def sha256(self, name):
        digest = hashlib.sha256()
        with open(self.path, "rb") as f:
            for where, take in self._spans(name, 0, None):
                f.seek(where)
                for at in range(0, take, 4 * MIB):
                    digest.update(f.read(min(4 * MIB, take - at)))
        return digest.hexdigest()

    def overwrite(self, name, offset, data):
        """Changes bytes inside an existing file, to damage a backup for example."""
        with open(self.path, "r+b") as f:
            done = 0
            for where, take in list(self._spans(name, offset, len(data))):
                f.seek(where)
                f.write(data[done:done + take])
                done += take
        if done != len(data):
            raise ValueError("past the end of the file")


def _entry(short, flags, cluster, size):
    # 2027-01-01 00:00
    return struct.pack("<11sBBBHHHHHHHI", short, flags, 0, 0, 0, 47 << 9 | 33, 47 << 9 | 33, cluster >> 16, 0,
                       47 << 9 | 33, cluster & 0xFFFF, size)


def _short_name(name, number):
    stem, _, kind = name.rpartition(".") if "." in name else (name, "", "")
    clean = "".join(c for c in stem.upper() if c.isascii() and c.isalnum())
    tail = f"~{number}"
    kind = "".join(c for c in kind.upper() if c.isascii() and c.isalnum())
    return (clean[:8 - len(tail)] + tail).ljust(8).encode() + kind[:3].ljust(3).encode()


def _long_name(name, short):
    check = 0
    for byte in short:
        check = ((check >> 1 | check << 7) + byte) & 0xFF
    units = name.encode("utf-16-le")
    if len(units) % 26:
        units = (units + b"\0\0").ljust(-(-len(units) // 26) * 26, b"\xff")
    parts = [units[i:i + 26] for i in range(0, len(units), 26)]
    return b"".join(struct.pack("<B10sBBB12sH4s", i | (0x40 if i == len(parts) else 0), p[:10], 0x0F, 0, check,
                                p[10:22], 0, p[22:]) for i, p in reversed(list(enumerate(parts, 1))))
