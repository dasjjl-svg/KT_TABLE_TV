#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the USB serial drivers that Zigbee and Z-Wave sticks need, for the kernel the TV already runs.

  build.py OUTPUT_DIRECTORY [KERNEL_DIRECTORY]

KERNEL_DIRECTORY holds Image and vmlinux.symvers of the shipped kernel (default: the v1.1.6 kernel, which
v1.1.7 ships too). The kernel Image does not change. Runs on the Mac; the compiler runs in the project's
Lima VM without network, on a read-only copy of the prepared tree (guest.sh).

The tree was configured slightly differently from the shipped kernel (F2FS, exFAT, UVC). That is safe only
if every kernel symbol the modules use has the same version checksum in both, which is checked here.
"""
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CERT_SHA = "ca60fcab2f26fc2a9bc8a924fac68d416ee32353f9cea7a499274f358fdc3153"
NAMES = ("usbserial", "cp210x", "ch341", "ftdi_sio", "cdc-acm")      # load order: usbserial first
MAGIC = b"~Module signature appended~\n"


def project():
    for folder in HERE.parents:
        if (folder / "hardware/tooling/lima/bin/limactl").exists():
            return folder
    sys.exit("run this inside the project")


def sections(module):
    start, = struct.unpack_from("<Q", module, 40)
    size, count, strings = struct.unpack_from("<HHH", module, 58)
    table = [struct.unpack_from("<IIQQQQIIQQ", module, start + i * size) for i in range(count)]
    names = module[table[strings][4]:][:table[strings][5]]
    return {names[s[0]:names.index(b"\0", s[0])].decode(): module[s[4]:s[4] + s[5]] for s in table if s[1] != 8}


def symvers(text):
    return {line.split("\t")[1]: int(line.split("\t")[0], 16) for line in text.splitlines() if line}


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    root, out = project(), Path(sys.argv[1])
    kernel = Path(sys.argv[2]) if len(sys.argv) == 3 else root / "runtime/ct1105-v116-local/kernel/final"
    abi = (kernel / "vmlinux.symvers").read_bytes()
    cache = root / "runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-kernel-gain/kbuild.ext4"
    before = cache.stat().st_mtime_ns
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w") as archive:
        item = tarfile.TarInfo("vmlinux.symvers")
        item.size = len(abi)
        archive.addfile(item, io.BytesIO(abi))
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "build.log", "wb") as log:
        result = subprocess.run(
            [root / "hardware/tooling/lima/bin/limactl", "shell", "--workdir", "/", "abi", "--",
             "sudo", "-n", "unshare", "-m", "-n", "--", "bash", "-c", (HERE / "guest.sh").read_text(), "guest.sh",
             CERT_SHA, hashlib.sha256(abi).hexdigest()],
            env=dict(os.environ, LIMA_HOME=str(root / "runtime/abi-linux/l")), input=payload.getvalue(),
            stdout=subprocess.PIPE, stderr=log)
    assert cache.stat().st_mtime_ns == before, "the prepared kernel tree changed during the build"
    if result.returncode:
        sys.exit((out / "build.log").read_text(errors="replace")[-3000:])
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        files = {m.name: archive.extractfile(m).read() for m in archive}
    tree, target = symvers(files["tree.symvers"].decode()), symvers(abi.decode())
    own = symvers(files["Module.symvers"].decode())
    receipt = {"kernel_image_sha256": hashlib.sha256((kernel / "Image").read_bytes()).hexdigest(),
               "vmlinux_symvers_sha256": hashlib.sha256(abi).hexdigest(), "load_order": list(NAMES), "modules": {}}
    for name in NAMES:
        module = files[name + ".ko"]
        assert module.endswith(MAGIC), f"{name}: not signed"
        part = sections(module)
        info = [v.decode() for v in part[".modinfo"].split(b"\0") if v]
        assert "vermagic=6.12.96-4k SMP preempt mod_unload modversions aarch64" in info, info
        versions = part["__versions"]
        used = {versions[i + 8:i + 64].split(b"\0")[0].decode(): struct.unpack_from("<Q", versions, i)[0]
                for i in range(0, len(versions), 64)}
        for symbol, crc in used.items():
            if symbol in own and symbol not in target:
                assert own[symbol] == crc, f"{name}: {symbol}"
            else:
                assert target[symbol] == crc == tree[symbol], f"{name}: {symbol} differs between the tree and the TV's kernel"
        (out / (name + ".ko")).write_bytes(module)
        receipt["modules"][name + ".ko"] = {"bytes": len(module), "sha256": hashlib.sha256(module).hexdigest(),
                                            "symbols": len(used),
                                            "depends": next(v[8:] for v in info if v.startswith("depends="))}
    (out / "modules.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
