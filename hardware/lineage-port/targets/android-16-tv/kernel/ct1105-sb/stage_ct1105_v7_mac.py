from pathlib import Path
import sys, hashlib
kernel=Path(sys.argv[1])
builder=kernel / "build_ct1105_v7_hals.sh"
src=builder.read_text()
print(f'Staging {builder.name} sha256 {hashlib.sha256(src.encode()).hexdigest()}')
def part(start, end):
    i=src.index(start)
    return src[i:src.index(end,i)]
# Keep all build and verification code from the canonical script, including
# its AIDL/HIDL generation. Replace only the guest paths and host tool paths.
body=part('mkdir -p "$T/syslib"', '\nGUEST_EOF\n')
body=body.replace('/source/', './src/').replace('/work/', '../')
body=body.replace('"$CLANG_DIR/bin/', '"$NDK/bin/')
body=body.replace('$(stat -c%s ', '$(stat -f%z ')
body=body.replace('"${HWC3_ENGINEERING_FLAGS[@]}"', '${HWC3_ENGINEERING_FLAGS[@]+"${HWC3_ENGINEERING_FLAGS[@]}"}')
body=body.replace('"${pids[@]}"', '${pids[@]+"${pids[@]}"}')
body=body.replace('"${codec_flags[@]}"', '${codec_flags[@]+"${codec_flags[@]}"}')
# APFS may resolve <time.h> to goldfish's Time.h. Goldfish headers use quotes.
body=body.replace('-I"$T/src/hwc3"', '-iquote "$T/src/hwc3"')
body=body.replace('-isystem "$CXX_INC"','-isystem "$CXX_INC/c++/v1"')
body=body.replace('mapfile -t VPX_SRCS < <(', 'VPX_SRCS=(); while IFS= read -r _vpx; do VPX_SRCS+=("$_vpx"); done < <(')
body=body.replace('mapfile -t GAV1_SRCS < <(', 'GAV1_SRCS=(); while IFS= read -r _gav1; do GAV1_SRCS+=("$_gav1"); done < <(')
hwc_only = sys.argv[3] if len(sys.argv) > 3 else "1"
if hwc_only not in ('0','1'):
    raise ValueError('Expected 0 or 1 for HWC-only mode')
header=f"""#!/usr/bin/env bash
set -euo pipefail
export LANG=C LC_ALL=C
T="$BUILD_ROOT"
W_PERSIST="$T/stage"
echo "Building in $T"
BTW="$PWD/../ct1105-bt-hal-20261130"
CLANG_DIR="$PWD/bin/clang-r563880c"
AIDL_BIN="$PWD/bin/android-16/aidl"
HIDL_BIN="$PWD/bin/darwin-x86/bin/hidl-gen"
SYS_EXT="$PWD/../windows-systemimage-build-run04/system-extract/system"
HWC_ONLY={hwc_only}
WORK_HOST="$W_PERSIST"
OUT_HOST="$W_PERSIST/out"
"""
staging=part('mkdir -p "$WORK_HOST/src"','echo "[1/2]')
Path(sys.argv[2]).write_text(header+staging+body+'\n')
