#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make the .zst files with the reference zstd library (python 3.14 or later). Only for developers."""
import hashlib, io, pathlib, random, tarfile
from compression import zstd

raw = io.BytesIO()
with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
    for name, mode, data in (("usr/share/text", 0o644, b"Home Assistant on a stick. " * 20000),
                             ("usr/bin/tool", 0o755, bytes(i * i * 7 % 251 for i in range(30000))),
                             ("usr/share/counted", 0o600, b"".join(b"%d\n" % i for i in range(20000)))):
        entry = tarfile.TarInfo(name)
        entry.size, entry.mode, entry.mtime = len(data), mode, 1700000000
        tar.addfile(entry, io.BytesIO(data))
P = zstd.CompressionParameter
options = {P.compression_level: 19, P.checksum_flag: 1}
here = pathlib.Path(__file__)
here.with_name("layer.tar.zst").write_bytes(zstd.compress(raw.getvalue(), options=options))

# far.zst: pieces that come again 110 MB later in another order: offsets with all 26 extra bits in use.
chance = random.Random(1)
pieces = [chance.randbytes(chance.randrange(70, 200)) for _ in range(120)]
again = chance.sample(pieces, len(pieces))
far = b"".join(pieces) + bytes(110 << 20) + b"".join(a + bytes([i]) for i, a in enumerate(again))
options |= {P.window_log: 27, P.enable_long_distance_matching: 1, P.ldm_min_match: 32, P.ldm_hash_rate_log: 1}
here.with_name("far.zst").write_bytes(zstd.compress(far, options=options))
print("far.zst holds", len(far), hashlib.sha256(far).hexdigest())
