#!/usr/bin/env python3
"""Build the folder the installer installs from (USB:/ct1105).

  make_payload.py SYSTEM.img BOOT.img ENV.bin OUTPUT_DIRECTORY [fastplay-bw=BOOT-BW.img] [PARTITION=FILE.pack ...]

SYSTEM.img  system partition image: erofs, or since v1.1.6 a whole set of logical partitions
BOOT.img    Android boot image for the fastplay partition
ENV.bin     U-Boot environment; its first 64 KiB are used and the CRC is checked
BOOT-BW.img boot image of the CT1105-BW board. Its BL31 range must be zero; the TV fills in its own.
PARTITION=FILE.pack  filesystem made with "installer --pack". An install that resets the TV needs
            userdata, tmpdata and cache.

Trailing zero bytes of SYSTEM.img and BOOT.img are dropped (to a 4 MiB boundary) to shorten the
install. A set of logical partitions stays whole, because zeros at its end can belong to one of them.
BOOT-BW.img is taken as it is, so its hash is the one that make_bw_image.py prints.
"""
import hashlib
import struct
import sys
import zlib
from pathlib import Path

STEP = 4 << 20
ENV_BYTES = 0x10000
BW_TARGET = "fastplay-bw"
BW_BL31 = slice(16520, 16520 + 36904)
BW_LIMIT = 32 << 20  # the boot command of a CT1105-BW reads no more from the fastplay partition


def trimmed(data):
    end = len(data.rstrip(b"\0"))
    return data[:min(len(data), (end + STEP - 1) // STEP * STEP)]


def check_bw_boot(data):
    assert data[:8] == b"ANDROID!", "not an Android boot image (CT1105-BW)"
    kernel, _, ramdisk, _, second, _, _, page, version = struct.unpack_from("<9I", data, 8)
    assert page == 16384 and version == 0, "unexpected boot image layout (CT1105-BW)"
    need = page + sum((n + page - 1) // page * page for n in (kernel, ramdisk, second))
    assert page + kernel >= BW_BL31.stop and len(data) >= need, "incomplete boot image (CT1105-BW)"
    assert not any(data[BW_BL31]), "the BL31 range of the CT1105-BW image must be zero"
    assert len(data) <= BW_LIMIT, "CT1105-BW boot image is larger than 32 MiB"


def main():
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    system, boot, env = (Path(p).read_bytes() for p in sys.argv[1:4])
    out = Path(sys.argv[4])
    env = env[:ENV_BYTES]
    assert len(env) == ENV_BYTES and struct.unpack("<I", env[:4])[0] == zlib.crc32(env[4:]), "bad environment CRC"
    assert b"mmc read" in env, "environment must be able to boot from the internal storage"
    assert boot[:8] == b"ANDROID!", "not an Android boot image"
    logical = system[4096:4100] == b"gDla"
    assert logical or struct.unpack_from("<I", system, 1024)[0] == 0xE0F5E1E2, "not an erofs image"
    out.mkdir(parents=True, exist_ok=True)
    lines = []
    files = [("system.img", "system", system if logical else trimmed(system)), ("boot.img", "fastplay", trimmed(boot)),
             ("env.bin", "bootargs2", env)]
    for extra in sys.argv[5:]:
        target, _, path = extra.partition("=")
        if target == BW_TARGET:
            image = Path(path).read_bytes()
            check_bw_boot(image)
            files.insert(2, ("boot-bw.img", target, image))
            continue
        assert target in ("userdata", "tmpdata", "cache"), f"unexpected partition {target!r}"
        pack = Path(path).read_bytes()
        assert pack[:11] == b"CT1105PACK1", f"{path} is not a pack made with installer --pack"
        files.append((f"{target}.pack", target, pack))
    for name, target, data in files:
        (out / name).write_bytes(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()} {len(data)} {name} {target}\n")
    (out / "manifest.txt").write_text("# sha256, bytes, file, partition\n" + "".join(lines))
    sys.stdout.write("".join(lines))


if __name__ == "__main__":
    main()
