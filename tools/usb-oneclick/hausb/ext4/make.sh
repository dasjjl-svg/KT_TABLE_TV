#!/bin/sh
# SPDX-License-Identifier: MIT
# Makes the templates in this folder: empty ext4 file systems of fixed sizes, kept as their blocks that are
# not zero. Needs mke2fs and e2fsck of e2fsprogs (1.47.4 was used) and python3. Only for developers; the PC
# tool embeds the result and needs none of this.
#   ./make.sh [SCRATCH_DIRECTORY]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${1:-${TMPDIR:-/tmp}}/ext4-XXXXXX")
trap 'rm -rf "$tmp"' EXIT
export E2FSPROGS_FAKE_TIME=1767225600 MKE2FS_CONFIG=/dev/null
# One fixed UUID and hash seed, so the same input gives the same bytes. 1 % is reserved for root.
make_one() {
    image="$tmp/$1.img"
    truncate -s "$2" "$image"
    mke2fs -q -F -t ext4 -b 4096 -I 256 -i 16384 -m 1 -L ct1105-ha -J size="$3" \
        -U 11051105-4841-4441-8441-110511051105 \
        -O has_journal,ext_attr,resize_inode,dir_index,filetype,extent,64bit,flex_bg,sparse_super,large_file,huge_file,dir_nlink,extra_isize,metadata_csum \
        -E hash_seed=11051105-4841-4441-8441-110511051106,root_owner=0:0,lazy_itable_init=0,lazy_journal_init=0,nodiscard \
        "$image"
    e2fsck -fn "$image" > "$tmp/fsck.log" || { cat "$tmp/fsck.log"; exit 1; }
    python3 - "$image" "$here/$1.ext4.gz" <<'PY'
import gzip, hashlib, struct, sys
size, zero, out, digest = 0, bytes(4096), [], hashlib.sha256()
with open(sys.argv[1], "rb") as f:
    while piece := f.read(1 << 20):
        digest.update(piece)
        for at in range(0, len(piece), 4096):
            block = piece[at:at + 4096]
            if block != zero:
                out.append(struct.pack("<I", (size + at) // 4096) + block)
        size += len(piece)
with open(sys.argv[2], "wb") as f:
    f.write(gzip.compress(struct.pack("<QI32s", size, len(out), digest.digest()) + b"".join(out), 9, mtime=0))
print(sys.argv[2].rsplit("/", 1)[1], size, len(out), "blocks", digest.hexdigest())
PY
    rm "$image"
}
make_one 2g 2147483648 32
make_one 4g 4290772992 64
make_one 8g 8581545984 64
