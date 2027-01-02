#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Linux, as root: mount an image of the Go package hausb with the kernel's own EROFS driver and compare
every name, owner, mode, time, link count and byte with the list that the Go test wrote.

  HAUSB_EXPORT=DIRECTORY go test -run TestExport ./hausb      (in tools/usb-oneclick)
  erofs_kernel.py DIRECTORY/test.erofs DIRECTORY/test.json
"""
import base64, collections, glob, hashlib, json, os, stat, subprocess, sys, tempfile

if glob.glob("/sys/class/block/mmcblk*"):
    sys.exit("an mmcblk device is present: refused")
image, listing = sys.argv[1:]
want = {base64.b64decode(e["path"]): e for e in json.load(open(listing))}
subprocess.run(["modprobe", "erofs"], check=False)
with tempfile.TemporaryDirectory() as top:
    subprocess.run(["mount", "-t", "erofs", "-o", "ro,loop", image, top], check=True)
    try:
        root, found, inodes, size = os.fsencode(top), 0, collections.defaultdict(list), 0
        todo = [b""]
        while todo:
            path = todo.pop()
            full, e = root + path, want[path]
            s = os.lstat(full)
            inodes[s.st_ino].append(path)
            data = ""
            if stat.S_ISDIR(s.st_mode):
                names = os.listdir(full)
                for name in names:
                    os.lstat(full + b"/" + name)
                todo += [path + b"/" + name for name in names]
            elif stat.S_ISLNK(s.st_mode):
                data = os.readlink(full).decode("latin1")
            elif stat.S_ISREG(s.st_mode):
                with open(full, "rb") as f:
                    data = hashlib.file_digest(f, "sha256").hexdigest()
                size += s.st_size
            have = dict(mode=s.st_mode, uid=s.st_uid, gid=s.st_gid, mtime=int(s.st_mtime), nlink=s.st_nlink, data=data)
            if not stat.S_ISDIR(s.st_mode):
                have["size"] = s.st_size
            for key, value in have.items():
                if value != e[key]:
                    sys.exit(f"{path!r}: {key} is {value!r}, expected {e[key]!r}")
            found += 1
        if found != len(want):
            sys.exit(f"{found} names found, {len(want)} expected")
        for paths in inodes.values():
            if len(paths) != want[paths[0]]["nlink"] and not stat.S_ISDIR(want[paths[0]]["mode"]):
                sys.exit(f"{paths}: link count")
        print(f"{found} names, {len(inodes)} inodes, {size} bytes are equal; Linux {os.uname().release}")
    finally:
        subprocess.run(["umount", top], check=True)
messages = subprocess.run(["dmesg"], capture_output=True, text=True).stdout.splitlines()
bad = [m for m in messages[-200:] if "erofs" in m and "err" in m.lower()]
if bad:
    sys.exit("\n".join(bad))
