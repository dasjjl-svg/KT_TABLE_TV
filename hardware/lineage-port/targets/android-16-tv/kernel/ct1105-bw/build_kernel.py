#!/usr/bin/env python3
"""Build the CT1105-BW kernel Image on top of the released CT1105-SB kernel.

  build_kernel.py INPUTS OUTPUT        build in the Linux VM, then check
  build_kernel.py --check OUTPUT [MODULE.ko ...]   repeat the checks only

INPUTS holds sb-inputs.tar and sb-final-build.sh, the pinned inputs and the guest program of the
released CT1105-SB kernel. The guest first builds that kernel again and stops unless every byte is the
same. Only then it applies patches/, drivers/ and ct1105_bw.fragment and builds the CT1105-BW Image.

The environment names the VM: LIMACTL (program), LIMA_HOME, and VM_WORK, the folder of the host that
the guest sees as /work. The prepared kernel tree in there is mounted read-only. One temporary folder
is created in VM_WORK and removed again.
"""
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = "51x1-lp6-cpu26ro-bw1"
STAMP = "Sat Jan 2 12:00:00 KST 2027"
VERMAGIC = b"6.12.96-4k SMP preempt mod_unload modversions aarch64"
PINNED = {
    "sb-inputs.tar": "577751d14333d8a2f811a918868c75acb7a1c707d3324179390c0ac9531ccc21",
    "sb-final-build.sh": "16a9920909faf1cb8000d6664f2f5ba11d5498a25ece2886dd24b32fe7392c0f",
}
# The modules that the system image carries. They are not rebuilt for CT1105-BW.
MODULES = {
    "exfat": "1ee23cbc3de4d0d626a4c9ac2abeff4861202fc038c2d10251acd47cbd6b0c21",
    "uvcvideo": "c6bc449036dccebcde1e1d58390b51a4cd9ffd725958c5811fb85af732ce0580",
    "ntfs3": "a4e62ef94e0bfe222ec698d7142e547e5126be4a5eab249619c3c065ad8070bf",
}
# Everything that may differ from the released kernel config.
CONFIG_CHANGES = {
    "- # CONFIG_I2C_ALGOBIT is not set", "+ CONFIG_I2C_ALGOBIT=y",
    "- # CONFIG_I2C_GPIO is not set", "+ CONFIG_I2C_GPIO=y",
    "+ # CONFIG_I2C_GPIO_FAULT_INJECTOR is not set", "+ CONFIG_INPUT_CT1105_BW_KEYS=y",
}
SB_CONFIG = "ee44b6e01626ef88870f94cdada24d5e83907d04b6e0870b81a907df5d80edc4"
# Wait for memory: the VM is shared and other builds may be linking.
WAIT = r'''set -eu
for i in $(seq 1 1800); do
    if [ "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -gt 1930000 ] && ! pgrep -x ld.lld >/dev/null; then
        exec bash -c "$1" ct1105-bw builtin "$2"
    fi
    sleep 2
done
echo "not enough free memory in the VM" >&2
exit 75
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def need(ok, text):
    if not ok:
        sys.exit("error: " + text)


def replace_once(text, old, new):
    need(text.count(old) == 1, f"the guest program does not contain this once: {old[:60]!r}")
    return text.replace(old, new)


def guest_program(source):
    """Run build_bw.sh after the released kernel, and return only the CT1105-BW files."""
    end = 'cp "$O/.config" "$T/config"\nBUILD\n'
    source = replace_once(source, end, end.replace("BUILD\n", 'source "$T/bw-source/build_bw.sh"\nBUILD\n'))
    at = source.index('runuser -u "$builder" -- tar -cf - led.dtb')
    return source[:at] + 'runuser -u "$builder" -- tar -C bw -cf - .\n'


def build(inputs, output):
    need(not output.exists() or not any(output.glob("Image*")), f"{output} already holds a kernel")
    raw = {name: (inputs / name).read_bytes() for name in PINNED}
    for name, want in PINNED.items():
        need(sha(raw[name]) == want, f"{name} is not the pinned file")
    payload = io.BytesIO(raw["sb-inputs.tar"])
    with tarfile.open(fileobj=payload) as tar:
        files = {m.name: tar.extractfile(m).read() for m in tar.getmembers()}
    own = [*sorted((HERE / "patches").glob("000?-*.patch")), HERE / "drivers/ct1105_bw_keys.c",
           HERE / "ct1105_bw.fragment", HERE / "build_bw.sh"]
    # A folder of their own: the guest program applies some of its patches by file name pattern.
    sources = {path.relative_to(HERE).as_posix(): path.read_bytes() for path in own}
    files.update({"bw-source/" + Path(name).name: data for name, data in sources.items()})
    files["bw-source/version"], files["bw-source/stamp"] = VERSION.encode(), STAMP.encode()
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

    program = guest_program(raw["sb-final-build.sh"].decode())
    command = [os.environ["LIMACTL"], "shell", "abi", "--", "sudo", "-n", "systemd-run", "--quiet", "--scope",
               "-p", "MemoryMax=1700M", "--", "unshare", "-m", "-n", "--", "nice", "-n", "19",
               "bash", "-c", WAIT, "ct1105-bw", program]
    output.mkdir(parents=True, exist_ok=True)
    # The guest program accepts only this name pattern and size for its scratch disk.
    with tempfile.TemporaryDirectory(dir=os.environ["VM_WORK"], prefix="pmoc8-") as scratch, \
            open(output / "build.log", "wb") as log:
        with open(Path(scratch) / "upper.img", "xb") as disk:
            disk.truncate(3 << 30)
        run = subprocess.run(command + [f"/work/{Path(scratch).name}/upper.img"], input=stream.getvalue(),
                             stdout=subprocess.PIPE, stderr=log)
    need(run.returncode == 0, f"the guest stopped with {run.returncode}, see {output / 'build.log'}")
    with tarfile.open(fileobj=io.BytesIO(run.stdout)) as tar:
        built = {m.name.removeprefix("./"): tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
    want = {"Image", "System.map", "config", "vmlinux.symvers", "sb.symvers", "signing_key.x509"}
    need(set(built) == want, f"unexpected files from the guest: {sorted(built)}")
    need(built["Image"].count(built["signing_key.x509"]) == 1, "the module signing certificate is not in the Image")
    with tarfile.open(fileobj=io.BytesIO(raw["sb-inputs.tar"])) as tar:
        (output / "sb.config").write_bytes(tar.extractfile("lp6.config").read())
    for name in sorted(want - {"signing_key.x509"}):
        (output / name).write_bytes(built[name])
    (output / "sources.json").write_text(json.dumps({name: sha(data) for name, data in sources.items()}, indent=1) + "\n")


def symvers(path):
    table = {}
    for line in path.read_text().splitlines():
        crc, name, *_ = line.split("\t")
        table[name] = int(crc, 16)
    return table


def section(elf, wanted):
    """Return one section of a 64-bit little-endian ELF file."""
    need(elf[:6] == b"\x7fELF\x02\x01", "not a 64-bit ELF module")
    table, = struct.unpack_from("<Q", elf, 40)
    size, count, names = struct.unpack_from("<3H", elf, 58)
    heads = [struct.unpack_from("<IIQQQQ", elf, table + i * size) for i in range(count)]
    for name, _, _, _, offset, length in heads:
        start = heads[names][4] + name
        if elf[start:elf.index(b"\0", start)].decode() == wanted:
            return elf[offset:offset + length]
    sys.exit(f"error: no section {wanted}")


def imports(module):
    """Names and CRCs that a module expects from the kernel."""
    raw = section(module, "__versions")
    return {raw[i + 8:i + 64].split(b"\0")[0].decode(): struct.unpack_from("<Q", raw, i)[0]
            for i in range(0, len(raw), 64)}


def check(output, modules):
    image = (output / "Image").read_bytes()
    need(image[56:60] == b"ARMd", "not an arm64 Image")
    for text in (VERMAGIC, f"#{VERSION} SMP PREEMPT {STAMP}".encode()):
        need(text in image, f"missing in the Image: {text.decode()}")
    old, new = symvers(output / "sb.symvers"), symvers(output / "vmlinux.symvers")
    changed = sorted(n for n in old if new.get(n) != old[n])
    need(not changed, f"{len(changed)} exported symbols changed, first: {changed[:5]}")
    before = (output / "sb.config").read_text()
    need(sha(before.encode()) == SB_CONFIG, "sb.config is not the released config")
    a, b = set(before.splitlines()), set((output / "config").read_text().splitlines())
    difference = {"- " + x for x in a - b} | {"+ " + x for x in b - a}
    need(difference == CONFIG_CHANGES, f"unexpected config change: {sorted(difference ^ CONFIG_CHANGES)}")
    print(f"Image {len(image)} bytes sha256 {sha(image)}")
    print(f"memory size {struct.unpack_from('<Q', image, 16)[0]:#x}, {len(old)} CRCs of CT1105-SB unchanged, "
          f"{len(new) - len(old)} symbols added")
    for path in modules:
        data = path.read_bytes()
        need(MODULES.get(path.stem) == sha(data), f"{path} is not the released module")
        need(b"vermagic=" + VERMAGIC + b"\0" in data, f"{path.name} has another vermagic")
        wanted = imports(data)
        wrong = {n: crc for n, crc in wanted.items() if new.get(n) != crc}
        need(wanted and not wrong, f"{path.name}: {wrong}")
        print(f"{path.name}: all {len(wanted)} imported CRCs match")


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--check":
        check(Path(sys.argv[2]), [Path(p) for p in sys.argv[3:]])
    elif len(sys.argv) == 3 and not sys.argv[1].startswith("-"):
        build(Path(sys.argv[1]), Path(sys.argv[2]))
        check(Path(sys.argv[2]), [])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
