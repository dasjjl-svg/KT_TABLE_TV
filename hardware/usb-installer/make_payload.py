#!/usr/bin/env python3
"""Build the folder the installer installs from (USB:/ct1105).

  make_payload.py SYSTEM.img BOOT.img ENV.bin OUTPUT_DIRECTORY [PARTITION=FILE.pack ...]

SYSTEM.img  system partition image (erofs)
BOOT.img    Android boot image for the fastplay partition
ENV.bin     U-Boot environment; its first 64 KiB are used and the CRC is checked
PARTITION=FILE.pack  filesystem made with "installer --pack". An install that resets the TV needs
            userdata, tmpdata and cache.

Trailing zero bytes of the two images are dropped (to a 4 MiB boundary) to shorten the install.
"""
import hashlib
import struct
import sys
import zlib
from pathlib import Path

STEP = 4 << 20
ENV_BYTES = 0x10000


def trimmed(data):
    end = len(data.rstrip(b"\0"))
    return data[:min(len(data), (end + STEP - 1) // STEP * STEP)]


def main():
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    system, boot, env = (Path(p).read_bytes() for p in sys.argv[1:4])
    out = Path(sys.argv[4])
    env = env[:ENV_BYTES]
    assert len(env) == ENV_BYTES and struct.unpack("<I", env[:4])[0] == zlib.crc32(env[4:]), "bad environment CRC"
    assert b"mmc read" in env, "environment must be able to boot from the internal storage"
    assert boot[:8] == b"ANDROID!", "not an Android boot image"
    assert struct.unpack_from("<I", system, 1024)[0] == 0xE0F5E1E2, "not an erofs image"
    out.mkdir(parents=True, exist_ok=True)
    lines = []
    files = [("system.img", "system", trimmed(system)), ("boot.img", "fastplay", trimmed(boot)),
             ("env.bin", "bootargs2", env)]
    for extra in sys.argv[5:]:
        target, _, path = extra.partition("=")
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
