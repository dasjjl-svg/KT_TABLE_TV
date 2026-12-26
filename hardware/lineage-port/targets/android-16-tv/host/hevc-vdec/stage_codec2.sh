#!/usr/bin/env bash
# Prepare the private ARMv7 parser and VDEC headers for the Codec2 HAL.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd -P)
driver="$src/../../kernel/ct1105-sb/drivers/hisi_ct1105_vdec.c"
mkdir -p "${1:?expected Codec2 VDEC staging directory}/metadata"
dest=$(cd "$1" && pwd -P)

cp "$src"/{device.h,messages.h,detile.h} "$dest/"
cp "$src/metadata/ct_hevc.h" "$dest/metadata/"
{
  echo '#include <linux/types.h>'
  echo '#include <sys/ioctl.h>'
  sed -n '/^#define CT1105_VDEC_STD_H264/,/^#define CT1105_VDEC_IOC_SUBMIT_FRAME/p' "$driver"
} > "$dest/ct1105_io.h"
grep -q '^#define CT1105_VDEC_IOC_SUBMIT_FRAME' "$dest/ct1105_io.h"

# The public tree contains no board-specific CABAC data.
python3 -B "$src/cabac.py" "$dest/cabac_mn.h"

# The Mac HAL recipe exports the LLVM prebuilt root. The parser expects its
# bin directory, or uses the project NDK by default. Scope this to the child.
if [[ -n ${NDK:-} && -x "$NDK/bin/armv7a-linux-androideabi31-clang" ]]; then
  export NDK="$NDK/bin"
fi
bash "$src/metadata/build_stream.sh" "$dest/metadata"
