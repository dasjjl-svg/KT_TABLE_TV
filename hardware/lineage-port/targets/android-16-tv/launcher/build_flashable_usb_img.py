#!/usr/bin/env python3
"""Build and verify ready-to-flash DOS/MBR `.img` disk images for CT1105-SB USB SelfBoot.

Eliminates manual Linux partitioning/formatting steps so the user can flash a USB drive in
1 click on Windows using Rufus (DD mode), BalenaEtcher, or Win32DiskImager:

  1. Phase C Cold-Boot Rehearsal Image (`--mode phasec` or `--mode all`):
     `runtime/bootloader-analysis/usb-selfboot-phaseC/ct1105-phaseC-rehearsal-usb.img`
     - 129 MiB DOS/MBR image:
       * LBA 0..2047      (  1 MiB): DOS MBR (0x55AA, zero GPT header)
       * LBA 2048..264191 (128 MiB): Partition 1, type 0x0c (W95 FAT32 LBA, bootable),
         130,040 clusters (>= 65,525 Microsoft FAT32 minimum), populated with
         `fastboot.bin`, `boot.bin`, `bootargs.bin`, `recovery.img`,
         `PHASE_C_SENTINEL.txt`, and `SHA256SUMS`.

  2. LineageOS 23.2 Full Write-Free Live-USB Image (`--mode liveusb` or `--mode all`):
     `runtime/lineage-23.2/boot-ct1105-sb-bringup/live-usb-bundle/ct1105-lineage-23.2-liveusb.img`
     - 3,041 MiB (2.97 GiB) 4-partition DOS/MBR image (fits >= 4 GB USB drives):
       * sda1: start=2048,    size=262144  ( 128 MiB), type 0x0c FAT32 LBA (`CT1105BOOT`)
       * sda2: start=264192,  size=1638400 ( 800 MiB), type 0x83 Linux (raw EROFS `/system`)
       * sda3: start=1902592, size=131072  (  64 MiB), type 0x83 Linux (clean ext4 `/metadata`)
       * sda4: start=2033664, size=4194304 (2048 MiB), type 0x83 Linux (clean ext4 `/data`)

Strictly on-PC file generation: never accesses or writes to any physical drive or internal flash.
"""
import argparse
import hashlib
import json
import math
import os
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]

PHASE_C_DIR = ROOT / "runtime/bootloader-analysis/usb-selfboot-phaseC"
LIVE_USB_DIR = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/live-usb-bundle"
DEFAULT_SYSTEM_RAW = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/system.raw.img"

SECTOR_SIZE = 512
P1_START_LBA = 2048
P1_SECTORS = 262144        # 128 MiB
P2_START_LBA = 264192
P2_SECTORS = 1638400       # 800 MiB
P3_START_LBA = 1902592
P3_SECTORS = 131072        # 64 MiB
P4_START_LBA = 2033664
P4_SECTORS = 4194304       # 2048 MiB (2.0 GiB)

FORBIDDEN_NAMES = {"root_rsa_pub_crc.bin", "fwinfo.txt", "update.zip", "usb_update.bin"}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


MAC_E2FS_SBIN = Path("/opt/homebrew/opt/e2fsprogs/sbin")
MAC_ABI_WORK = ROOT / "runtime/lineage-23.2/host/abi-linux-run02/work"
MAC_LIMACTL = ROOT / "hardware/tooling/lima/bin/limactl"
MAC_LIMA_HOME = ROOT / "runtime/abi-linux/l"


def win_to_wsl(p: Path) -> str:
    s = p.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def run_wsl(cmd: str) -> str:
    if os.name == "nt":
        proc = subprocess.run(["wsl", "-d", "ct1105", "-e", "bash", "-lc", cmd],
                              text=True, capture_output=True)
    else:
        proc = subprocess.run(["bash", "-lc", cmd], text=True, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {cmd}\n{proc.stdout}\n{proc.stderr}")
    return (proc.stdout + proc.stderr).strip()


def run_sfdisk_dump(img_path: Path) -> str:
    if sys.platform == "darwin":
        # DOS MBR resides in LBA 0; stage first 2 MiB into Lima /work so sfdisk verifies geometry instantly
        stage = MAC_ABI_WORK / "ct1105-sfdisk-probe.img"
        with img_path.open("rb") as f:
            stage.write_bytes(f.read(2 * 1024 * 1024))
        env = dict(os.environ, LIMA_HOME=str(MAC_LIMA_HOME))
        proc = subprocess.run(
            [str(MAC_LIMACTL), "shell", "abi", "--", "/usr/sbin/sfdisk", "-d", "/work/ct1105-sfdisk-probe.img"],
            env=env, text=True, capture_output=True,
        )
        stage.unlink(missing_ok=True)
        if proc.returncode != 0:
            raise RuntimeError(f"Lima sfdisk failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}")
        return (proc.stdout + proc.stderr).strip()
    return run_wsl(f"/usr/sbin/sfdisk -d '{win_to_wsl(img_path)}'")


def run_e2fsck_offsets(img_path: Path, offsets: list) -> str:
    if sys.platform == "darwin":
        e2fsck = MAC_E2FS_SBIN / "e2fsck"
        assert e2fsck.is_file(), f"Missing Homebrew e2fsprogs e2fsck: {e2fsck}"
        outs = []
        for off in offsets:
            proc = subprocess.run([str(e2fsck), "-fn", f"{img_path}?offset={off}"], text=True, capture_output=True)
            if proc.returncode != 0:
                raise RuntimeError(f"e2fsck failed at offset {off}:\n{proc.stdout}\n{proc.stderr}")
            outs.append((proc.stdout + proc.stderr).strip())
        return "\n".join(outs)
    w_img = win_to_wsl(img_path)
    cmd = " && ".join(f"/usr/sbin/e2fsck -fn '{w_img}?offset={off}'" for off in offsets)
    return run_wsl(cmd)


def lba_to_chs(lba: int) -> bytes:
    """Encode legacy CHS tuple (255 heads, 63 sectors/track), clamping >=1023 cylinders."""
    if lba >= 1024 * 255 * 63:
        return bytes((0xFE, 0xFF, 0xFF))
    c = lba // (255 * 63)
    rem = lba % (255 * 63)
    h = rem // 63
    s = (rem % 63) + 1
    if c > 1023:
        return bytes((0xFE, 0xFF, 0xFF))
    return bytes((h & 0xFF, ((c >> 2) & 0xC0) | (s & 0x3F), c & 0xFF))


def build_dos_mbr(disk_id: int, partitions: list) -> bytes:
    """Build deterministic 512-byte DOS MBR sector (zero GPT, 0x55AA signature)."""
    assert 1 <= len(partitions) <= 4
    mbr = bytearray(512)
    struct.pack_into("<I", mbr, 0x1B8, disk_id & 0xFFFFFFFF)
    for idx, (bootable, ptype, start_lba, num_sectors) in enumerate(partitions):
        assert start_lba >= 2048 and num_sectors > 0
        off = 0x1BE + idx * 16
        mbr[off] = 0x80 if bootable else 0x00
        mbr[off + 1 : off + 4] = lba_to_chs(start_lba)
        mbr[off + 4] = ptype & 0xFF
        mbr[off + 5 : off + 8] = lba_to_chs(start_lba + num_sectors - 1)
        struct.pack_into("<II", mbr, off + 8, start_lba, num_sectors)
    mbr[510] = 0x55
    mbr[511] = 0xAA
    return bytes(mbr)


def lfn_checksum(short_11: bytes) -> int:
    assert len(short_11) == 11
    s = 0
    for b in short_11:
        s = (((s & 1) << 7) + (s >> 1) + b) & 0xFF
    return s


def make_short_83_name(filename: str, used: set) -> bytes:
    """Generate unique uppercase 11-byte 8.3 basis name per Microsoft fatgen103."""
    if "." in filename:
        stem, ext = filename.rsplit(".", 1)
    else:
        stem, ext = filename, ""
    clean_stem = "".join(ch for ch in stem.upper() if ch.isalnum() or ch == "_")
    clean_ext = "".join(ch for ch in ext.upper() if ch.isalnum() or ch == "_")[:3]
    if not clean_stem:
        clean_stem = "FILE"

    needs_tail = (
        len(stem) > 8
        or len(ext) > 3
        or "." in stem
        or clean_stem != stem.upper()
        or clean_ext != ext.upper()
    )
    if not needs_tail:
        cand = clean_stem.ljust(8, " ").encode("ascii") + clean_ext.ljust(3, " ").encode("ascii")
        if cand not in used:
            used.add(cand)
            return cand

    for n in range(1, 1000):
        suffix = f"~{n}"
        prefix = clean_stem[: 8 - len(suffix)]
        cand = (prefix + suffix).ljust(8, " ").encode("ascii") + clean_ext.ljust(3, " ").encode("ascii")
        if cand not in used:
            used.add(cand)
            return cand
    raise RuntimeError(f"Could not allocate short 8.3 name for {filename}")


def make_lfn_entries(filename: str, short_11: bytes) -> bytes:
    """Build VFAT Long File Name 32-byte directory slots in reverse ordinal order."""
    chk = lfn_checksum(short_11)
    u16 = [ord(c) for c in filename]
    num_slots = (len(u16) + 12) // 13
    padded = list(u16)
    if len(padded) % 13 != 0:
        padded.append(0x0000)
        while len(padded) % 13 != 0:
            padded.append(0xFFFF)

    slots = []
    for seq in range(1, num_slots + 1):
        chunk = padded[(seq - 1) * 13 : seq * 13]
        ord_byte = seq | (0x40 if seq == num_slots else 0x00)
        entry = bytearray(32)
        entry[0] = ord_byte
        struct.pack_into("<5H", entry, 1, *chunk[0:5])
        entry[11] = 0x0F  # ATTR_LONG_NAME
        entry[12] = 0x00
        entry[13] = chk
        struct.pack_into("<6H", entry, 14, *chunk[5:11])
        struct.pack_into("<H", entry, 26, 0)
        struct.pack_into("<2H", entry, 28, *chunk[11:13])
        slots.append(bytes(entry))
    slots.reverse()
    return b"".join(slots)


def build_fat32_partition(total_sectors: int, hidden_sectors: int, label: str,
                          files: list[tuple[str, bytes]]) -> bytes:
    """Build a deterministic Microsoft fatgen103-compliant FAT32 partition image."""
    sec_per_clus = 2  # 1,024 B clusters -> ~130,040 clusters on 128 MiB (>= 65,525 FAT32 floor)
    clus_bytes = SECTOR_SIZE * sec_per_clus
    rsvd_sec = 32
    num_fats = 2

    # Compute exact FATSz32
    avail = total_sectors - rsvd_sec
    fat_sz32 = math.ceil((avail * 4 + 8 * sec_per_clus * SECTOR_SIZE) / (SECTOR_SIZE * (2 * sec_per_clus + 8)))
    while True:
        data_sec = total_sectors - rsvd_sec - num_fats * fat_sz32
        num_clusters = data_sec // sec_per_clus
        if (num_clusters + 2) * 4 <= fat_sz32 * SECTOR_SIZE:
            break
        fat_sz32 += 1
    assert num_clusters >= 65525, f"FAT32 requires >= 65525 clusters, got {num_clusters}"

    img = bytearray(total_sectors * SECTOR_SIZE)
    vol_label = label.upper().encode("ascii")[:11].ljust(11, b" ")

    # Allocate clusters starting at cluster 3 (cluster 2 is reserved for root directory)
    fat_entries = [0] * (fat_sz32 * SECTOR_SIZE // 4)
    fat_entries[0] = 0x0FFFFFF8
    fat_entries[1] = 0x0FFFFFFF

    # Build directory entries first to know root directory size (usually 1 cluster = 1024 B)
    # Pre-calculate file cluster assignments starting after root dir clusters
    used_short = set()
    temp_dir = bytearray()
    # Volume label entry in root dir
    vol_ent = bytearray(32)
    vol_ent[0:11] = vol_label
    vol_ent[11] = 0x08  # ATTR_VOLUME_ID
    # Fixed deterministic timestamp: 2026-11-26 12:00:00 -> date=((46<<9)|(11<<5)|26)=0x5D7A, time=(12<<11)=0x6000
    struct.pack_into("<HH", vol_ent, 22, 0x6000, 0x5D7A)
    temp_dir.extend(vol_ent)

    data_start_byte = (rsvd_sec + num_fats * fat_sz32) * SECTOR_SIZE

    def cluster_offset(c: int) -> int:
        return data_start_byte + (c - 2) * clus_bytes

    def alloc_chain(byte_len: int) -> int:
        nonlocal next_cluster
        n_clus = max(1, math.ceil(byte_len / clus_bytes))
        first_c = next_cluster
        assert first_c + n_clus - 2 <= num_clusters, "FAT32 partition out of space"
        for idx in range(n_clus):
            cur = first_c + idx
            fat_entries[cur] = (cur + 1) if (idx + 1 < n_clus) else 0x0FFFFFFF
        next_cluster += n_clus
        return first_c

    def write_chain(first_c: int, payload: bytes) -> None:
        off = cluster_offset(first_c)
        img[off : off + len(payload)] = payload

    def make_dent(s11: bytes, attr: int, first_c: int, size: int) -> bytes:
        dent = bytearray(32)
        dent[0:11] = s11
        dent[11] = attr
        dent[12] = 0x00
        struct.pack_into("<HHH", dent, 14, 0x6000, 0x5D7A, 0x5D7A)
        struct.pack_into("<H", dent, 20, (first_c >> 16) & 0xFFFF)
        struct.pack_into("<HH", dent, 22, 0x6000, 0x5D7A)
        struct.pack_into("<HI", dent, 26, first_c & 0xFFFF, size)
        return bytes(dent)

    if all("/" not in fname for fname, _ in files):
        for fname, payload in files:
            assert fname not in FORBIDDEN_NAMES, f"Refusing forbidden USB trigger file: {fname}"
            s11 = make_short_83_name(fname, used_short)
            temp_dir.extend(make_lfn_entries(fname, s11))
            temp_dir.extend(b"\x00" * 32)

        root_clusters = max(1, math.ceil(len(temp_dir) / clus_bytes))
        for i in range(root_clusters):
            c = 2 + i
            fat_entries[c] = (c + 1) if (i + 1 < root_clusters) else 0x0FFFFFFF
        next_cluster = 2 + root_clusters

        dir_bytes = bytearray(vol_ent)
        used_short.clear()
        for fname, payload in files:
            s11 = make_short_83_name(fname, used_short)
            dir_bytes.extend(make_lfn_entries(fname, s11))
            if len(payload) > 0:
                first_clus = alloc_chain(len(payload))
                write_chain(first_clus, payload)
            else:
                first_clus = 0
            dir_bytes.extend(make_dent(s11, 0x20, first_clus, len(payload)))

        assert len(dir_bytes) <= root_clusters * clus_bytes
        img[cluster_offset(2) : cluster_offset(2) + len(dir_bytes)] = dir_bytes
    else:
        tree: dict = {"dirs": {}, "files": []}
        for rel_path, payload in files:
            parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
            assert parts and parts[-1] not in FORBIDDEN_NAMES, f"Invalid or forbidden FAT32 path: {rel_path}"
            node = tree
            for dname in parts[:-1]:
                assert dname not in (".", ".."), f"Invalid directory segment in {rel_path}"
                node = node["dirs"].setdefault(dname, {"dirs": {}, "files": []})
            node["files"].append((parts[-1], payload))

        next_cluster = 2

        def measure_dir(node: dict, is_root: bool) -> int:
            local_used: set = set()
            total = 32 if is_root else 64  # vol_ent for root; '.' and '..' for subdirs
            for dname in node["dirs"]:
                s11 = make_short_83_name(dname, local_used)
                total += len(make_lfn_entries(dname, s11)) + 32
            for fname, _ in node["files"]:
                s11 = make_short_83_name(fname, local_used)
                total += len(make_lfn_entries(fname, s11)) + 32
            return total

        root_first = alloc_chain(measure_dir(tree, True))
        assert root_first == 2

        def populate_dir(node: dict, self_clus: int, parent_clus: int, is_root: bool) -> None:
            local_used: set = set()
            out = bytearray()
            if is_root:
                out.extend(vol_ent)
            else:
                out.extend(make_dent(b".          ", 0x10, self_clus, 0))
                # Per Microsoft fatgen103 Sec 6.1, '..' pointing to root MUST store cluster 0
                dotdot_clus = 0 if parent_clus == 2 else parent_clus
                out.extend(make_dent(b"..         ", 0x10, dotdot_clus, 0))
            sub_allocs = []
            for dname, sub_node in node["dirs"].items():
                s11 = make_short_83_name(dname, local_used)
                out.extend(make_lfn_entries(dname, s11))
                sub_clus = alloc_chain(measure_dir(sub_node, False))
                out.extend(make_dent(s11, 0x10, sub_clus, 0))
                sub_allocs.append((sub_node, sub_clus))
            for fname, payload in node["files"]:
                s11 = make_short_83_name(fname, local_used)
                out.extend(make_lfn_entries(fname, s11))
                if len(payload) > 0:
                    f_clus = alloc_chain(len(payload))
                    write_chain(f_clus, payload)
                else:
                    f_clus = 0
                out.extend(make_dent(s11, 0x20, f_clus, len(payload)))
            write_chain(self_clus, bytes(out))
            for sub_node, sub_clus in sub_allocs:
                populate_dir(sub_node, sub_clus, self_clus, False)

        populate_dir(tree, 2, 0, True)

    # Write Boot Sector (Sector 0) and Backup Boot Sector (Sector 6)
    bs = bytearray(512)
    bs[0:3] = b"\xEB\x58\x90"
    bs[3:11] = b"MSWIN4.1"
    struct.pack_into("<HBHBHHBHHHII", bs, 11,
                     SECTOR_SIZE,     # BPB_BytsPerSec
                     sec_per_clus,    # BPB_SecPerClus
                     rsvd_sec,        # BPB_RsvdSecCnt
                     num_fats,        # BPB_NumFATs
                     0,               # BPB_RootEntCnt (0 for FAT32)
                     0,               # BPB_TotSec16 (0 for FAT32)
                     0xF8,            # BPB_Media
                     0,               # BPB_FATSz16 (0 for FAT32)
                     63,              # BPB_SecPerTrk
                     255,             # BPB_NumHeads
                     hidden_sectors,  # BPB_HiddSec
                     total_sectors)   # BPB_TotSec32
    struct.pack_into("<IHHIHH", bs, 36,
                     fat_sz32,        # BPB_FATSz32
                     0,               # BPB_ExtFlags
                     0,               # BPB_FSVer
                     2,               # BPB_RootClus
                     1,               # BPB_FSInfo
                     6)               # BPB_BkBootSec
    bs[64] = 0x80                     # BS_DrvNum
    bs[66] = 0x29                     # BS_BootSig
    struct.pack_into("<I", bs, 67, 0xC1105FA7)
    bs[71:82] = vol_label
    bs[82:90] = b"FAT32   "
    bs[510:512] = b"\x55\xAA"

    # Write FSInfo (Sector 1) and Backup FSInfo (Sector 7)
    free_clusters = num_clusters - (next_cluster - 2)
    fsi = bytearray(512)
    struct.pack_into("<I", fsi, 0, 0x41615252)
    struct.pack_into("<III", fsi, 484, 0x61417272, free_clusters, next_cluster)
    fsi[510:512] = b"\x55\xAA"

    img[0:512] = bs
    img[512:1024] = fsi
    img[6 * 512 : 7 * 512] = bs
    img[7 * 512 : 8 * 512] = fsi

    # Write FAT1 and FAT2 identically
    fat_bytes = struct.pack(f"<{len(fat_entries)}I", *fat_entries)
    fat1_off = rsvd_sec * SECTOR_SIZE
    fat2_off = (rsvd_sec + fat_sz32) * SECTOR_SIZE
    img[fat1_off : fat1_off + len(fat_bytes)] = fat_bytes
    img[fat2_off : fat2_off + len(fat_bytes)] = fat_bytes
    return bytes(img)


def verify_fat32_in_disk_image(img_path: Path, part_start_lba: int, part_sectors: int,
                               expected_files: dict[str, str]) -> dict:
    """Independently re-read MBR + FAT32 partition from disk and verify all files & BPB."""
    with img_path.open("rb") as f:
        mbr = f.read(512)
        assert mbr[510:512] == b"\x55\xAA", "Invalid MBR 0x55AA signature"
        # Ensure LBA 1 has no 'EFI PART' GPT signature
        lba1 = f.read(512)
        assert lba1[:8] != b"EFI PART", "Unexpected GPT header at LBA 1"

        p1 = mbr[0x1BE : 0x1CE]
        boot_flag, ptype = p1[0], p1[4]
        start_lba, num_sec = struct.unpack_from("<II", p1, 8)
        assert (boot_flag, ptype, start_lba, num_sec) == (0x80, 0x0C, part_start_lba, part_sectors)

        p_base = start_lba * SECTOR_SIZE
        f.seek(p_base)
        bs = f.read(512)
        assert bs[510:512] == b"\x55\xAA" and bs[82:90] == b"FAT32   "
        byts_per_sec, sec_per_clus, rsvd_sec, num_fats, root_ent_cnt, tot16, _, fat16 = struct.unpack_from(
            "<HBHBHHBH", bs, 11
        )
        tot32 = struct.unpack_from("<I", bs, 32)[0]
        fat_sz32, _, _, root_clus, fsinfo_sec, bkboot_sec = struct.unpack_from("<IHHIHH", bs, 36)
        assert byts_per_sec == 512 and root_ent_cnt == 0 and tot16 == 0 and fat16 == 0 and tot32 == part_sectors

        data_sec = tot32 - (rsvd_sec + num_fats * fat_sz32)
        num_clusters = data_sec // sec_per_clus
        assert num_clusters >= 65525, f"Cluster count {num_clusters} < 65525"

        # Verify backup boot sector & FAT1 == FAT2
        f.seek(p_base + bkboot_sec * 512)
        assert f.read(512) == bs, "Backup boot sector mismatch"
        f.seek(p_base + fsinfo_sec * 512)
        fsi = f.read(512)
        assert struct.unpack_from("<I", fsi, 0)[0] == 0x41615252 and fsi[510:512] == b"\x55\xAA"

        f.seek(p_base + rsvd_sec * 512)
        fat1 = f.read(fat_sz32 * 512)
        fat2 = f.read(fat_sz32 * 512)
        assert fat1 == fat2, "FAT1 != FAT2"
        fat_vals = struct.unpack(f"<{len(fat1)//4}I", fat1)

        clus_bytes = byts_per_sec * sec_per_clus
        data_off = p_base + (rsvd_sec + num_fats * fat_sz32) * 512

        def read_chain(start_c: int) -> bytes:
            out = bytearray()
            c = start_c
            visited = 0
            while 2 <= c < 0x0FFFFFF8:
                visited += 1
                assert visited <= num_clusters
                f.seek(data_off + (c - 2) * clus_bytes)
                out.extend(f.read(clus_bytes))
                c = fat_vals[c] & 0x0FFFFFFF
            return bytes(out)

        found = {}

        def walk_dir(dir_clus: int, prefix: str = "") -> None:
            dir_raw = read_chain(dir_clus)
            lfn_parts = []
            lfn_chk = None
            for off in range(0, len(dir_raw), 32):
                ent = dir_raw[off : off + 32]
                if ent[0] == 0x00:
                    break
                if ent[0] == 0xE5:
                    lfn_parts.clear()
                    continue
                attr = ent[11]
                if attr == 0x0F:
                    chars = (
                        list(struct.unpack_from("<5H", ent, 1))
                        + list(struct.unpack_from("<6H", ent, 14))
                        + list(struct.unpack_from("<2H", ent, 28))
                    )
                    seg = "".join(chr(c) for c in chars if c not in (0x0000, 0xFFFF))
                    if ent[0] & 0x40:
                        lfn_parts = [seg]
                        lfn_chk = ent[13]
                    else:
                        lfn_parts.insert(0, seg)
                        assert lfn_chk == ent[13]
                    continue
                if attr & 0x08:
                    lfn_parts.clear()
                    continue
                s11 = ent[0:11]
                if lfn_parts:
                    assert lfn_checksum(s11) == lfn_chk, "LFN checksum mismatch"
                    name = "".join(lfn_parts)
                    lfn_parts.clear()
                else:
                    stem = s11[0:8].decode("ascii").rstrip(" ")
                    ext = s11[8:11].decode("ascii").rstrip(" ")
                    name = f"{stem}.{ext}" if ext else stem
                if name in (".", ".."):
                    continue
                hi = struct.unpack_from("<H", ent, 20)[0]
                lo, fsize = struct.unpack_from("<HI", ent, 26)
                first_c = (hi << 16) | lo
                rel = f"{prefix}{name}"
                if attr & 0x10:
                    walk_dir(first_c, f"{rel}/")
                else:
                    blob = read_chain(first_c)[:fsize] if fsize > 0 else b""
                    found[rel] = sha256_bytes(blob)

        walk_dir(root_clus)

        assert found == expected_files, f"FAT32 extracted hashes {found} != expected {expected_files}"
        return {
            "clusters": num_clusters,
            "bytes_per_cluster": clus_bytes,
            "fat_sectors_each": fat_sz32,
            "verified_files": len(found),
        }


def make_clean_ext4(img_path: Path, size_mib: int, label: str) -> dict:
    """Create and e2fsck-verify a deterministic clean ext4 image (macOS Homebrew e2fsprogs or WSL2/Linux)."""
    img_path.parent.mkdir(parents=True, exist_ok=True)
    size_bytes = size_mib * 1024 * 1024
    with img_path.open("wb") as f:
        f.truncate(size_bytes)
    if sys.platform == "darwin":
        mkfs = MAC_E2FS_SBIN / "mkfs.ext4"
        e2fsck = MAC_E2FS_SBIN / "e2fsck"
        assert mkfs.is_file() and e2fsck.is_file(), f"Missing Homebrew e2fsprogs in {MAC_E2FS_SBIN}"
        subprocess.run([str(mkfs), "-q", "-F", "-L", label, "-m", "1", "-O", "^metadata_csum_seed", str(img_path)], check=True)
        subprocess.run([str(e2fsck), "-fn", str(img_path)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        w_path = win_to_wsl(img_path)
        run_wsl(
            f"/usr/sbin/mkfs.ext4 -q -F -L {label} -m 1 -O ^metadata_csum_seed '{w_path}' && "
            f"/usr/sbin/e2fsck -fn '{w_path}'"
        )
    return {"path": str(img_path), "bytes": img_path.stat().st_size, "sha256": sha256_file(img_path)}


def build_phase_c_image() -> dict:
    usb_root = PHASE_C_DIR / "usb-root"
    ordered_names = [
        "fastboot.bin",
        "boot.bin",
        "bootargs.bin",
        "recovery.img",
        "PHASE_C_SENTINEL.txt",
        "SHA256SUMS",
    ]
    files = []
    expected_hashes = {}
    for name in ordered_names:
        data = (usb_root / name).read_bytes()
        files.append((name, data))
        expected_hashes[name] = sha256_bytes(data)

    total_sectors = P1_START_LBA + P1_SECTORS  # 129 MiB
    mbr = build_dos_mbr(0xC110500C, [(True, 0x0C, P1_START_LBA, P1_SECTORS)])
    fat32_p1 = build_fat32_partition(P1_SECTORS, P1_START_LBA, "CT1105PHSC", files)

    out_img = PHASE_C_DIR / "ct1105-phaseC-rehearsal-usb.img"
    with out_img.open("wb") as f:
        f.write(mbr)
        f.write(b"\x00" * (P1_START_LBA * SECTOR_SIZE - len(mbr)))
        f.write(fat32_p1)
    assert out_img.stat().st_size == total_sectors * SECTOR_SIZE

    sfdisk_dump = run_sfdisk_dump(out_img)
    assert "label: dos" in sfdisk_dump and "type=c, bootable" in sfdisk_dump
    fat_check = verify_fat32_in_disk_image(out_img, P1_START_LBA, P1_SECTORS, expected_hashes)

    return {
        "image_path": str(out_img),
        "bytes": out_img.stat().st_size,
        "mib": total_sectors * SECTOR_SIZE // (1024 * 1024),
        "sha256": sha256_file(out_img),
        "sfdisk_dump": sfdisk_dump,
        "fat32_verification": fat_check,
    }


def copy_file_into(dst_f, dst_offset: int, src_path: Path, max_bytes: int):
    sz = src_path.stat().st_size
    assert sz <= max_bytes, f"{src_path} ({sz} B) exceeds partition size ({max_bytes} B)"
    dst_f.seek(dst_offset)
    with src_path.open("rb") as sf:
        for chunk in iter(lambda: sf.read(8 << 20), b""):
            dst_f.write(chunk)


def build_live_usb_image(system_raw: Path) -> dict:
    p1_root = LIVE_USB_DIR / "p1-fat32-root"
    ordered_names = ["fastboot.bin", "boot.bin", "bootargs.bin", "recovery.img", "SHA256SUMS"]
    files = []
    expected_hashes = {}
    for name in ordered_names:
        data = (p1_root / name).read_bytes()
        files.append((name, data))
        expected_hashes[name] = sha256_bytes(data)

    # Verify raw EROFS system image before writing
    with system_raw.open("rb") as sf:
        sf.seek(1024)
        assert struct.unpack("<I", sf.read(4))[0] == 0xE0F5E1E2, "system.raw.img missing EROFS magic"
    sys_sha = sha256_file(system_raw)

    p3_img = LIVE_USB_DIR / "p3-metadata.ext4.img"
    p4_img = LIVE_USB_DIR / "p4-userdata.ext4.img"
    p3_meta = make_clean_ext4(p3_img, 64, "metadata")
    p4_meta = make_clean_ext4(p4_img, 2048, "userdata")

    partitions = [
        (True,  0x0C, P1_START_LBA, P1_SECTORS),
        (False, 0x83, P2_START_LBA, P2_SECTORS),
        (False, 0x83, P3_START_LBA, P3_SECTORS),
        (False, 0x83, P4_START_LBA, P4_SECTORS),
    ]
    total_sectors = P4_START_LBA + P4_SECTORS  # 6,227,968 sectors = 3,041 MiB (3,188,719,616 B)
    total_bytes = total_sectors * SECTOR_SIZE

    mbr = build_dos_mbr(0xC1105232, partitions)
    fat32_p1 = build_fat32_partition(P1_SECTORS, P1_START_LBA, "CT1105BOOT", files)

    out_img = LIVE_USB_DIR / "ct1105-lineage-23.2-liveusb.img"
    with out_img.open("wb") as f:
        f.truncate(total_bytes)
        f.seek(0)
        f.write(mbr)
        f.seek(P1_START_LBA * SECTOR_SIZE)
        f.write(fat32_p1)
        copy_file_into(f, P2_START_LBA * SECTOR_SIZE, system_raw, P2_SECTORS * SECTOR_SIZE)
        copy_file_into(f, P3_START_LBA * SECTOR_SIZE, p3_img, P3_SECTORS * SECTOR_SIZE)
        copy_file_into(f, P4_START_LBA * SECTOR_SIZE, p4_img, P4_SECTORS * SECTOR_SIZE)

    # Remove temporary 2 GiB standalone p4 slice after embedding to save duplicate disk space,
    # keeping p3-metadata.ext4.img (64 MiB) for standalone reference.
    p4_img.unlink(missing_ok=True)

    # Independent verification of the assembled 4-partition MBR image
    sfdisk_dump = run_sfdisk_dump(out_img)
    for needle in ("label: dos", "start=        2048", "start=      264192", "start=     1902592", "start=     2033664"):
        assert needle in sfdisk_dump, f"Missing expected partition geometry {needle!r} in:\n{sfdisk_dump}"

    fat_check = verify_fat32_in_disk_image(out_img, P1_START_LBA, P1_SECTORS, expected_hashes)

    # Verify EROFS superblock & SHA-256 directly inside Partition 2 of the assembled .img
    h_sys = hashlib.sha256()
    rem = system_raw.stat().st_size
    with out_img.open("rb") as f:
        f.seek(P2_START_LBA * SECTOR_SIZE + 1024)
        assert struct.unpack("<I", f.read(4))[0] == 0xE0F5E1E2, "Embedded sda2 EROFS superblock invalid"
        f.seek(P2_START_LBA * SECTOR_SIZE)
        while rem > 0:
            chunk = f.read(min(8 << 20, rem))
            h_sys.update(chunk)
            rem -= len(chunk)
    assert h_sys.hexdigest() == sys_sha, "Embedded sda2 system.raw.img SHA-256 mismatch"

    # Run e2fsck -fn directly against sda3 (offset=974127104) and sda4 (offset=1041235968) inside .img!
    p3_off = P3_START_LBA * SECTOR_SIZE
    p4_off = P4_START_LBA * SECTOR_SIZE
    e2_out = run_e2fsck_offsets(out_img, [p3_off, p4_off])

    img_sha = sha256_file(out_img)
    report = {
        "image_path": str(out_img),
        "bytes": out_img.stat().st_size,
        "mib": total_bytes // (1024 * 1024),
        "sha256": img_sha,
        "sfdisk_dump": sfdisk_dump,
        "partitions_verified": {
            "sda1_fat32_CT1105BOOT": fat_check,
            "sda2_erofs_system": {"bytes": system_raw.stat().st_size, "sha256": sys_sha, "magic_ok": True},
            "sda3_ext4_metadata": {"offset_bytes": p3_off, "mib": 64, "e2fsck_ok": True, "slice_sha256": p3_meta["sha256"]},
            "sda4_ext4_userdata": {"offset_bytes": p4_off, "mib": 2048, "e2fsck_ok": True, "slice_sha256": p4_meta["sha256"]},
        },
        "e2fsck_output": e2_out,
    }
    (LIVE_USB_DIR / "FLASHABLE_IMG_MANIFEST.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("phasec", "liveusb", "all"), default="all")
    ap.add_argument("--system-raw", type=Path, default=DEFAULT_SYSTEM_RAW)
    args = ap.parse_args()

    summary = {"device_accessed": False, "internal_flash_writes": 0}
    if args.mode in ("phasec", "all"):
        summary["phase_c_image"] = build_phase_c_image()
    if args.mode in ("liveusb", "all"):
        summary["live_usb_image"] = build_live_usb_image(args.system_raw)

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
