"""Stage optional, externally verified board data for the HEVC decoder."""
from hashlib import sha256
import os
from pathlib import Path
import re
import sys


def make_header(filename, checksum):
    if not filename and not checksum:
        return "#pragma once\n#define CT1105_HAS_HEVC_MN 0\n"
    if not filename or not re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
        raise ValueError("Provide CT1105_HEVC_MN_FILE and CT1105_HEVC_MN_SHA256 together")
    path = Path(filename)
    if not path.is_file() or path.stat().st_size != 1024:
        raise ValueError("Expected a 1024-byte HEVC MN file")
    data = path.read_bytes()
    if len(data) != 1024 or sha256(data).hexdigest() != checksum.lower():
        raise ValueError("HEVC MN file does not match the specified checksum")
    if not any(data[:928]) or any(data[928:]):
        raise ValueError("Invalid HEVC MN contents or padding")
    rows = ("    " + ", ".join(map(str, data[i:i + 16])) + ",\n"
            for i in range(0, len(data), 16))
    return ("#pragma once\n#define CT1105_HAS_HEVC_MN 1\n#include <stdint.h>\n"
            "static constexpr uint8_t cabac_mn[] = {\n" + "".join(rows) + "};\n")


if __name__ == "__main__":
    dest = Path(sys.argv[1])
    header = make_header(os.getenv("CT1105_HEVC_MN_FILE", ""), os.getenv("CT1105_HEVC_MN_SHA256", ""))
    if "CT1105_HAS_HEVC_MN 0" in header:
        print("No HEVC MN file supplied. Building HEVC software decoding only.")
    dest.write_text(header, encoding="ascii")
