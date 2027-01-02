#!/usr/bin/env python3
"""Exercise the real keep-data installer against disposable regular files.
Usage: python3 verify_114.py <extracted-1.1.4-to-1.1.7-root> <extracted-1.1.8-root>
Requires a host C compiler, no devices, root privileges or mounted images.
"""
import hashlib
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parents[1]
MiB = 1 << 20

# Only sysfs, UI, target paths, cache flush and the unused reset path are stubbed.
HOST = r"""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>
#include "digest.h"
#include "usb_model.h"
#include "usb_layout.h"
#define USB_DIR "."
#define BLOCK (4 << 20)
#define ENV_BYTES 65536
#define job_start(...) ((void)0)
#define job_detail(...) ((void)0)
#define job_add(...) ((void)0)
#define say(...) ((void)0)
#define sync() ((void)0)
#define ioctl(...) 0
#define usb_writable(...) 0
#define MIB (1024u * 1024u)
static char problem[300], usb_dev[32] = "host";
static uint8_t *block;
static int opened;
static char *model_name, *fault;
static int part_by_name(const char *name) {
    for (int i = 1; i <= 19; i++) if (!strcmp(name, names[i])) return i;
    return 0;
}
static uint64_t sys_number(const char *part, const char *field) {
    int n = atoi(part + strlen("mmcblk0p"));
    if (n < 1 || n > 19) abort();
    if (!strcmp(field, "start")) return offsets[n] + (n == 8 && !strcmp(fault, "moved"));
    return sizes[n] - (n == 15 && !strcmp(fault, "small"));
}
static int slurp(const char *path, char *buf, size_t size) {
    if (!strcmp(path, "/proc/device-tree/model")) return snprintf(buf, size, "%s", model_name);
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    size_t n = fread(buf, 1, size-1, f);
    fclose(f);
    buf[n] = 0;
    return (int)n;
}
"""
MAIN = r"""
int main(int argc, char **argv) {
    if (argc != 3) return 3;
    model_name = argv[1]; fault = argv[2];
    int rc = install_run(0);
    if (rc) fprintf(stderr, "%s\n", problem);
    if (!strcmp(fault, "ok")) return rc;
    return (!rc || opened) ? 2 : 0;
}
"""


def harness(root, layout, changes=()):
    src = (HERE / "installer.c").read_text(encoding="utf-8")

    def code(begin, end):
        start = src.index(begin)
        return src[start:src.index(end, start)]

    defs = "static const char *names[] = {0," + ",".join('"' + n + '"' for n in layout) + "};\n"
    for index, key in enumerate(("offsets", "sizes")):
        defs += "static const unsigned long long " + key + "[] = {0," + ",".join(
            str(item[index]) + "ULL" for item in layout.values()) + "};\n"
    body = defs + HOST + code("#define BW_P1_SHA256", "#define ENV_BYTES")
    body += code("static int part_read(", "static const char *env_get(")
    body += "static int full_read(int, uint8_t *, size_t, uint64_t);\n"
    body += code("/* ---- which board this is", "static void inspect(void)")
    body += code("static int fail(const char *format, ...)\n{", "static void *painter")
    body += code("static int stream(", "/* One manifest")
    body += code("#define PAYLOAD_DIR", '#include "stock.h"')
    body += '#include "stock.h"\n' + code("/* Blocks that already hold", "/* ---- run a system from the stick")
    body += code("#define PACK_MAGIC", "/*\n * Zeroes the whole partition")
    body += "static int write_pack(const struct item *it) { (void)it; abort(); }\n"
    body += code("static int can_keep_userdata(", "static int install_result") + MAIN
    for old, new in (('"/dev/mmcblk0', '"./mmcblk0'), ('"/dev/block/mmcblk0', '"./mmcblk0'), ('"/dev/%s", part', '"./%s", part'),
                     *changes):
        assert old in body, old
        body = body.replace(old, new)
    body = body.replace("fd = open(path, O_RDWR | O_CLOEXEC);",
                        'printf(" %s", name); opened++; fd = open(path, O_RDWR | O_CLOEXEC | O_NOFOLLOW);')
    assert '"/dev/' not in body and body.count("opened++") == 1
    (root / "host.c").write_text(body, encoding="utf-8")
    subprocess.run(["cc", "-std=gnu11", "-O2", "-I", HERE, "host.c", "-o", "verify"], cwd=root, check=True)


def sha(path, limit=None):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while limit is None or limit:
            part = f.read(min(limit or MiB, MiB))
            if not part:
                break
            h.update(part)
            if limit:
                limit -= len(part)
    assert not limit
    return h.hexdigest()


def check(old, new, tmp):
    a, b = old / "ct1105", new / "ct1105"
    env = (a / "env.bin").read_bytes()
    assert env == (b / "env.bin").read_bytes()
    parts = env.split(b"blkdevparts=mmcblk0:")[1].split(b"-(userdata)")[0] + b"-(userdata)"
    layout, pos = {}, 0
    for n, name in re.findall(rb"([0-9]+M|-)\((\w+)\)", parts):
        size = int(n[:-1]) * MiB if n != b"-" else 6017777664
        layout[name.decode("ascii")] = pos, size
        pos += size
    assert len(layout) == 19 and layout["fastplay"] == (60 * MiB, 40 * MiB)
    assert b"mmc read 0 0x01000000 0x1E000 0x11000" in env
    headers = []
    for file in (old/"ct1105.img", new/"ct1105.img", a/"boot.img", b/"boot.img"):
        data = file.read_bytes()
        assert data[:8] == b"ANDROID!" and parts in data
        k, ka, r, ra, s, sa, tags, page, version = struct.unpack_from("<9I", data, 8)
        assert page == 16384 and not s and version == 0
        start = page + (k + page - 1) // page * page
        end = start + r
        assert end <= len(data) <= 32 * MiB and not any(data[end:])
        assert struct.pack(">I", ra + r) in data[page:start]
        headers.append((ka, ra, sa, tags, page, data[page+136:53424]))
    assert headers[2] == headers[3]
    with (a / "userdata.pack").open("rb") as f:
        magic, size, width, count = struct.unpack("<16sQII", f.read(32))
        assert magic.startswith(b"CT1105PACK1") and width == 4 * MiB and count
        assert f.read(4*count)[:4] == bytes(4)
        sb = f.read(2048)
    assert sb[1080:1082] == b"\x53\xef" and sb[1144:1151] == b"CT1105_"
    print("Both boot images, USB kernels, BL31, 19 entries and keep-data marker OK", flush=True)
    harness(tmp, layout)
    for n in [1, 2, 8, 9, 10, 14, 15, 18, 19]:
        (tmp / f"mmcblk0p{n}").write_bytes(sb if n in (14, 19) else bytes(131072) if n == 1 else b"unchanged")
    for name, n in [("system.img", 15), ("boot.img", 8)]:
        shutil.copyfile(a / name, tmp / f"mmcblk0p{n}")
    with (tmp / "mmcblk0p8").open("ab") as fd:
        fd.write(b"tail")
    untouched = [tmp / f"mmcblk0p{n}" for n in (9, 14, 18, 19)]
    userdata = tmp / "mmcblk0p19"
    marker = b"settings:ui9-preserve\0app-data\0wifi\0keyboards\0"
    userdata.write_bytes(sb + marker)
    before = list(map(sha, untouched))
    usb = tmp / "ct1105"
    usb.mkdir()
    def link(name, src):
        (usb / name).unlink(missing_ok=True)
        (usb / name).symlink_to(src / name)
    for line in (b / "manifest.txt").read_text().splitlines()[1:]:
        link(line.split()[2], b)
    def run(fault, model="CT1105-SB", soc="Hi3798CV200"):
        result = subprocess.run(["./verify", f"Kaonmedia {model} ({soc})", fault],
                                cwd=tmp, capture_output=True, text=True, timeout=240)
        print(model, fault, result.stdout, result.stderr.strip(), flush=True)
        assert result.returncode == 0
        assert result.stdout == (" system fastplay bootargs2 misc" if fault == "ok" else "")
    link("manifest.txt", a)
    run("old-manifest")
    link("manifest.txt", b)
    run("moved")
    run("small", "CT1105-LW")
    run("small", "CT1105")
    for bad in ("CT1105-LW-pro", "CT1105-BW", "CT11050", "CT1105-", "CT1100"):
        run("model", bad)
    run("model", "CT1105", "Hi3798MV200")
    for data in (sb[:1024], bytes(2048), sb[:1144] + bytes(904)):
        userdata.write_bytes(data)
        run("bad-userdata")
    userdata.write_bytes(sb + marker)
    metadata = tmp / "mmcblk0p14"
    for data in (b"Hisilicon_ADVCA_ImgHead_MagicNum".ljust(2048, b"\1"), bytes(2048)):     # a restore that was cut short
        metadata.write_bytes(data)
        run("stock-metadata")
    metadata.write_bytes(sb)
    for name in ("boot.img", "system.img"):
        # 1.1.6 and 1.1.7 deliberately ship identical boot.img bytes.
        if sha(a / name) != sha(b / name):
            link(name, a)
            run("old-" + name)
        else:
            link(name, b)
            (usb / name).unlink()
            shutil.copyfile(b / name, usb / name)
            with (usb / name).open("r+b") as f:
                f.write(b"corrupt")
            run("corrupt-" + name, "CT1105")
        link(name, b)
    for model in ("CT1105", "CT1105-SB", "CT1105-LW"):
        (tmp / "mmcblk0p10").write_bytes(bytes(4096))       # the bootloader took the command and cleared it
        run("ok", model)
        assert sha(tmp / "mmcblk0p15") == sha(b / "system.img")
        assert sha(tmp / "mmcblk0p8", 32*MiB) == sha(b / "boot.img")
        assert (tmp / "mmcblk0p8").read_bytes()[32*MiB:] == b"tail"
        assert (tmp / "mmcblk0p2").read_bytes() == env
        assert (tmp / "mmcblk0p10").read_bytes().startswith(b"boot-kernel")
        assert list(map(sha, untouched)) == before
    print("PASS file-backed keep-data upgrade", old.name, "to 1.1.8, reinstall, corruption and stale marker refusal")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit(__doc__)
    with tempfile.TemporaryDirectory() as work:
        check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(work))
