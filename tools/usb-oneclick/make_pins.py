#!/usr/bin/env python3
"""Print payload.json for a finished release ZIP.

  make_pins.py CT1105-USB-Installer-vX.Y.Z.zip > payload.json

The USB tool embeds the result, so run this on the exact ZIP that will be published.
"""
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

MODELS = ["CT1105-SB", "CT1105-LW", "CT1105"]
BW_MODELS = ["CT1105-BW", "CT1105-BB"]
BW_IMAGES = {"kttvboot.img": None, "ct1105/boot-bw.img": "fastplay-bw"}
BL31 = slice(16520, 16520 + 36904)


def digest(stream):
    size, sha, head = 0, hashlib.sha256(), b""
    for block in iter(lambda: stream.read(1 << 20), b""):
        head = head or block
        size += len(block)
        sha.update(block)
    return {"bytes": size, "sha256": sha.hexdigest()}, head


def pins(path):
    name = re.fullmatch(r"CT1105-USB-Installer-v(\d+\.\d+\.\d+)\.zip", path.name)
    if not name:
        raise ValueError(f"unexpected archive name {path.name}")
    files = {}
    with zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            if item.is_dir():
                continue
            if item.filename in files:
                raise ValueError(f"{item.filename} is in the ZIP twice")
            with archive.open(item) as stream:
                files[item.filename], head = digest(stream)
            if item.filename in BW_IMAGES and (len(head) < BL31.stop or any(head[BL31])):
                raise ValueError(f"the BL31 range of {item.filename} must be zero")
        manifest = archive.read("ct1105/manifest.txt").decode("ascii").splitlines()
    found = BW_IMAGES.keys() & files.keys()
    if found and found != BW_IMAGES.keys():
        raise ValueError(f"CT1105-BW needs both images, found only {found.pop()}")
    # The TV trusts the manifest. It must describe exactly the files next to it.
    listed = {}
    for line in manifest:
        if not line.startswith("#"):
            sha, size, file, target = line.split()
            listed["ct1105/" + file] = {"bytes": int(size), "sha256": sha}
            if BW_IMAGES.get("ct1105/" + file, target) != target:
                raise ValueError(f"{file} has the target {target}")
    inside = {n: v for n, v in files.items() if n.startswith("ct1105/") and n != "ct1105/manifest.txt"}
    if listed != inside:
        raise ValueError("ct1105/manifest.txt does not match the files in the ZIP")
    with path.open("rb") as stream:
        whole, _ = digest(stream)
    return {"version": name[1], "models": MODELS + (BW_MODELS if found else []), "archive": path.name,
            **whole, "files": dict(sorted(files.items()))}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(json.dumps(pins(Path(sys.argv[1])), indent=2))
