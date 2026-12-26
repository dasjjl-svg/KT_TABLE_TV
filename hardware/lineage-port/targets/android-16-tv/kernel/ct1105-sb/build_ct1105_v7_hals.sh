#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_PROJECT="$(cd "$SCRIPT_DIR/../../../../../.." && pwd)"
PROJECT="${PROJECT_ROOT:-$DEFAULT_PROJECT}"
export PROJECT_ROOT="$PROJECT"
WORK_HOST="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-v7-hal-20261130"
OUT_HOST="$PROJECT/runtime/lineage-23.2/boot-ct1105-sb-bringup/v7-hal-20261130"
SB_K="$PROJECT/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb"

HWC_ONLY=0
BUILD_LABEL="display and media HALs"
if [[ $# -ne 0 ]]; then
  if [[ $# -ne 2 || $1 != --hwc-only || -z $2 ]]; then
    echo "Usage: $0 [--hwc-only OUTPUT_DIRECTORY]" >&2
    exit 2
  fi
  HWC_ONLY=1
  BUILD_LABEL="HWC3"
  OUT_HOST=$2
  WORK_HOST=$(mktemp -d "${WORK_HOST%/*}/ct1105-hwc-only.XXXXXXXX")
  trap 'rm -rf "$WORK_HOST"' EXIT
fi
mkdir -p "$WORK_HOST/src" "$WORK_HOST/out" "$OUT_HOST"
cp "$SB_K/tools/ct1105_c2_service.cpp" "$WORK_HOST/src/ct1105_c2_service.cpp"
if [[ $HWC_ONLY == 0 ]]; then
  cp "$SB_K/tools/codec2/ct1105-vp9-row-mt.patch" "$WORK_HOST/src/"
  cp "$SB_K/tools/ct1105_c2_ffmpeg_dec.cpp" "$WORK_HOST/src/"
  sync_dir=${CT1105_HWC_SYNC:-"${WORK_HOST%/*}/ct1105-hwc-sync"}
  ndk_root=${ANDROID_NDK_HOME:-}
  if [[ -z "$ndk_root" ]]; then
    if [[ -n ${NDK:-} ]]; then
      ndk_root=${NDK%/toolchains/llvm/prebuilt/*}
    else
      ndk_root="$PROJECT/hardware/tooling/android/android-ndk-r30"
    fi
  fi
  toolchains=("$ndk_root"/toolchains/llvm/prebuilt/*/bin)
  if [[ ${#toolchains[@]} != 1 || ! -x "${toolchains[0]}/armv7a-linux-androideabi31-clang" ]]; then
    echo "Set ANDROID_NDK_HOME to an Android NDK r30 installation" >&2
    exit 1
  fi
  export FFMPEG_TAR=${FFMPEG_TAR:-"$sync_dir/archives/ffmpeg-7.1.1.tar.xz"}
  NDK="${toolchains[0]}" bash "$SB_K/../../host/hevc-vdec/stage_codec2.sh" "$WORK_HOST/src/hevc-vdec"
  NDK="${toolchains[0]}" bash "$SB_K/../../host/dav1d/stage.sh" "$WORK_HOST/src/dav1d"
  ANDROID_NDK_HOME="$ndk_root" bash "$SB_K/build_ct1105_ffmpeg.sh" --stage "$sync_dir" "$WORK_HOST/src"
  cp "$SB_K/tools"/{ct1105_hevc_vdec.h,ct1105_vdec_yuv.h} "$WORK_HOST/src/hevc-vdec/"
fi
cp "$SB_K/tools/ct1105_yuv420.h" "$WORK_HOST/src/"

mkdir -p "$WORK_HOST/src/egl-client"
cp "$SB_K/tools/egl-client"/{EglClientBlit.h,EglClientBlit.cpp,egl-scaled-client.patch} "$WORK_HOST/src/egl-client/"

echo "[1/2] Building ARM32 v7 $BUILD_LABEL inside Lima 'abi'..."
LIMA_HOME="$PROJECT/runtime/abi-linux/l" "$PROJECT/hardware/tooling/lima/bin/limactl" shell abi -- bash -s -- "${CT1105_SB_HWC_ENGINEERING_EGL_720P:-0}" "${WORK_HOST##*/}" "$HWC_ONLY" <<'GUEST_EOF'
set -euo pipefail
unset LANG LANGUAGE LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION || true
export LANG=C LC_ALL=C

W_PERSIST="/work/$2"
HWC_ONLY=$3
BTW="/work/ct1105-bt-hal-20261130"
T="/tmp/ct1105-v7-build"
if [[ $HWC_ONLY == 1 ]]; then T=$(mktemp -d /tmp/ct1105-hwc-only.XXXXXXXX); fi
GCC_TC="/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8"
CLANG_DIR="/source/prebuilts/clang/host/linux-x86/clang-r563880c"
AIDL_BIN="/source/prebuilts/sdk/tools/linux/bin/aidl"
AIDL_LIB="/source/prebuilts/sdk/tools/linux/lib64"
HIDL_BIN="/source/prebuilts/build-tools/linux-x86/bin/hidl-gen"
BUILD_LIB64="/source/prebuilts/build-tools/linux-x86/lib64"
SYS_EXT="/work/windows-systemimage-build-run04/system-extract/system"

export LD_LIBRARY_PATH="$GCC_TC/sysroot/usr/lib:$GCC_TC/sysroot/lib64:$GCC_TC/x86_64-linux/lib64:$AIDL_LIB:$BUILD_LIB64:$CLANG_DIR/lib"

trap 'rm -rf "$T"' EXIT
rm -rf "$T" "$W_PERSIST/out"
mkdir -p "$T/syslib" "$T/gen/aidl/include" "$T/gen/aidl/unused" "$T/gen/hidl/include" \
         "$T/src" "$T/obj/minigbm" "$T/obj/hwc3" "$T/obj/c2" "$T/out" "$W_PERSIST/out"

# 1. Stage ARM32 NDK CRT + real Android 16 system & vendor shared libraries
cp "$BTW/sysroot/usr/lib/arm-linux-androideabi/31/"*.so "$T/syslib/"
cp "$BTW/sysroot/usr/lib/arm-linux-androideabi/31/"*.o "$T/syslib/"

for lib in \
  libc++.so libbase.so libbinder_ndk.so libcutils.so libutils.so liblog.so \
  libEGL.so libGLESv2.so libsync.so libnativewindow.so libui.so libhidlbase.so libjsoncpp.so libyuv.so \
  libdmabufheap.so libdrm.so libgralloctypes.so \
  android.hardware.common-V2-ndk.so \
  android.hardware.graphics.composer3-V4-ndk.so \
  android.hardware.graphics.composer@2.1-resources.so \
  android.hardware.graphics.composer@2.2-resources.so \
  android.hardware.media.c2-V1-ndk.so \
  android.hardware.media.bufferpool2-V2-ndk.so \
  libcodec2.so libcodec2_hal_common.so libcodec2_vndk.so \
  libsfplugin_ccodec_utils.so libstagefright_aidl_bufferpool2.so \
  libstagefright_bufferpool@2.0.1.so libstagefright_foundation.so; do
  if [ -f "$SYS_EXT/lib/$lib" ]; then
    cp "$SYS_EXT/lib/$lib" "$T/syslib/"
  elif [ -f "$SYS_EXT/vendor/lib/$lib" ]; then
    cp "$SYS_EXT/vendor/lib/$lib" "$T/syslib/"
  else
    echo "[guest] ERROR: required prebuilt library missing: $lib" >&2
    exit 1
  fi
done

# 2. Generate exact AIDL & HIDL headers into fast /tmp storage
shopt -s nullglob
last_hash() { tail -n 1 "$1/.hash" | tr -d '\r\n'; }
gen_aidl_hdrs() {
  local root="$1" ver="$2" hash="$3"
  shift 3
  for f in "$root"/*.aidl "$root"/*/*.aidl "$root"/*/*/*.aidl "$root"/*/*/*/*.aidl "$root"/*/*/*/*/*.aidl "$root"/*/*/*/*/*/*.aidl; do
    [ -f "$f" ] || continue
    "$AIDL_BIN" --lang=ndk --structured --stability=vintf --min_sdk_version=31 -v "$ver" --hash="$hash" \
      "$@" -I "$root" -o "$T/gen/aidl/unused" -h "$T/gen/aidl/include" "$f"
  done
}

PB_AIDL="/source/frameworks/native/aidl/binder"
GUI_AIDL="/source/frameworks/native/aidl/gui"
FW_JAVA_AIDL="/source/frameworks/base/core/java"
HW_COMMON_V2="/source/hardware/interfaces/common/aidl/aidl_api/android.hardware.common/2"
HW_FMQ_V1="/source/hardware/interfaces/common/fmq/aidl/aidl_api/android.hardware.common.fmq/1"
DRM_COMMON_V1="/source/hardware/interfaces/drm/common/aidl/aidl_api/android.hardware.drm.common/1"
GFX_COMMON_CUR="/source/hardware/interfaces/graphics/common/aidl/aidl_api/android.hardware.graphics.common/current"
COMPOSER3_V4="/source/hardware/interfaces/graphics/composer/aidl/aidl_api/android.hardware.graphics.composer3/4"
BUFFERPOOL2_V2="/source/hardware/interfaces/media/bufferpool/aidl/aidl_api/android.hardware.media.bufferpool2/2"
MEDIA_C2_V1="/source/hardware/interfaces/media/c2/aidl/aidl_api/android.hardware.media.c2/1"

gen_aidl_hdrs "$HW_COMMON_V2"   2 "$(last_hash "$HW_COMMON_V2")"   -I "$PB_AIDL"
gen_aidl_hdrs "$HW_FMQ_V1"      1 "$(last_hash "$HW_FMQ_V1")"      -I "$HW_COMMON_V2" -I "$PB_AIDL"
gen_aidl_hdrs "$DRM_COMMON_V1"  1 "$(last_hash "$DRM_COMMON_V1")"  -I "$PB_AIDL"
# current graphics.common (V7) has no .hash file; generate unstructured/current headers
for f in "$GFX_COMMON_CUR"/android/hardware/graphics/common/*.aidl; do
  "$AIDL_BIN" --lang=ndk --structured --stability=vintf --min_sdk_version=31 \
    -I "$GFX_COMMON_CUR" -I "$HW_COMMON_V2" -I "$PB_AIDL" -o "$T/gen/aidl/unused" -h "$T/gen/aidl/include" "$f"
done
gen_aidl_hdrs "$COMPOSER3_V4"   4 "$(last_hash "$COMPOSER3_V4")"   -I "$GFX_COMMON_CUR" -I "$HW_COMMON_V2" -I "$DRM_COMMON_V1" -I "$PB_AIDL"
gen_aidl_hdrs "$BUFFERPOOL2_V2" 2 "$(last_hash "$BUFFERPOOL2_V2")" -I "$HW_FMQ_V1" -I "$HW_COMMON_V2" -I "$FW_JAVA_AIDL" -I "$GUI_AIDL" -I "$PB_AIDL"
gen_aidl_hdrs "$MEDIA_C2_V1"    1 "$(last_hash "$MEDIA_C2_V1")"    -I "$BUFFERPOOL2_V2" -I "$HW_FMQ_V1" -I "$HW_COMMON_V2" -I "$FW_JAVA_AIDL" -I "$GUI_AIDL" -I "$PB_AIDL"

echo "[guest] Generating HIDL C++ headers for composer resources & bufferpool..."
for fq in \
  android.hardware.graphics.common@1.0 \
  android.hardware.graphics.common@1.1 \
  android.hardware.graphics.common@1.2 \
  android.hardware.graphics.mapper@2.0 \
  android.hardware.graphics.mapper@2.1 \
  android.hardware.graphics.mapper@3.0 \
  android.hardware.graphics.mapper@4.0 \
  android.hardware.graphics.composer@2.1 \
  android.hardware.graphics.composer@2.2 \
  android.hardware.media@1.0 \
  android.hardware.media.bufferpool@2.0; do
  "$HIDL_BIN" -L c++-headers -o "$T/gen/hidl/include" \
    -r android.hardware:/source/hardware/interfaces \
    -r android.hidl:/source/system/libhidl/transport \
    "$fq"
done
for fq in \
  android.hidl.base@1.0 \
  android.hidl.manager@1.0 \
  android.hidl.manager@1.1 \
  android.hidl.manager@1.2 \
  android.hidl.memory@1.0 \
  android.hidl.safe_union@1.0 \
  android.hidl.token@1.0; do
  "$HIDL_BIN" -L c++-headers -o "$T/gen/hidl/include" \
    -r android.hidl:/source/system/libhidl/transport \
    "$fq"
done

CXX_INC="$CLANG_DIR/android_libc++/platform/arm/include"
BASE_SYSLIB_FLAGS=(
  --target=armv7a-linux-androideabi36
  --sysroot="$BTW/sysroot"
  -B"$T/syslib"
)
BASE_CXX_STD_INC=(
  -fno-rtti
  -nostdinc++
  -isystem "$CXX_INC"
  -isystem "$CLANG_DIR/include/c++/v1"
)
COMMON_SYS_INC=(
  -I"$T/gen/aidl/include"
  -I"$T/gen/hidl/include"
  -I"/source/system/core/include"
  -I"/source/system/core/libcutils/include"
  -I"/source/system/core/libutils/include"
  -I"/source/system/core/libsystem/include"
  -I"/source/system/core/libsync/include"
  -I"/source/system/libbase/include"
  -I"/source/system/logging/liblog/include"
  -I"/source/hardware/libhardware/include"
  -I"/source/hardware/interfaces/common/support/include"
  -I"/source/frameworks/native/include"
  -I"/source/frameworks/native/libs/arect/include"
  -I"/source/frameworks/native/libs/nativebase/include"
  -I"/source/frameworks/native/libs/nativewindow/include"
  -I"/source/frameworks/native/libs/gralloc/types/include"
  -I"/source/frameworks/native/libs/ui/include"
  -I"/source/frameworks/native/libs/math/include"
  -I"/source/frameworks/native/libs/binder/ndk/include_cpp"
  -I"/source/frameworks/native/libs/binder/ndk/include_ndk"
  -I"/source/frameworks/native/libs/binder/ndk/include_platform"
  -I"/source/frameworks/native/libs/binder/include"
  -I"/source/system/libhidl/base/include"
  -I"/source/system/libhidl/transport/include"
  -I"/source/system/libhwbinder/include"
)

# ==============================================================================
# PART 1: Build upgraded ARM32 libminigbm_gralloc.so (m.so)
# ==============================================================================
echo "[guest] Staging and patching minigbm for hisi-vdp + simpledrm + NV12/NV21 scanout..."
cp -r /source/external/minigbm "$T/src/minigbm"
if [[ $HWC_ONLY == 0 ]]; then

python3 - "$T/src/minigbm" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])

# 1. Patch dumb_driver.c: register hisi-vdp & simpledrm, enable NV12/NV21 scanout + video decoder
dumb_p = root / "dumb_driver.c"
s = dumb_p.read_text()
old_mod = """\tdrv_modify_combination(drv, DRM_FORMAT_NV12, &LINEAR_METADATA,
\t\t\t       BO_USE_HW_VIDEO_ENCODER | BO_USE_HW_VIDEO_DECODER |
\t\t\t\t   BO_USE_CAMERA_READ | BO_USE_CAMERA_WRITE);
\tdrv_modify_combination(drv, DRM_FORMAT_NV21, &LINEAR_METADATA, BO_USE_HW_VIDEO_ENCODER);"""
new_mod = """\tdrv_modify_combination(drv, DRM_FORMAT_NV12, &LINEAR_METADATA,
\t\t\t       BO_USE_SCANOUT | BO_USE_HW_VIDEO_ENCODER | BO_USE_HW_VIDEO_DECODER |
\t\t\t\t   BO_USE_CAMERA_READ | BO_USE_CAMERA_WRITE);
\tdrv_modify_combination(drv, DRM_FORMAT_NV21, &LINEAR_METADATA,
\t\t\t       BO_USE_SCANOUT | BO_USE_HW_VIDEO_ENCODER | BO_USE_HW_VIDEO_DECODER |
\t\t\t\t   BO_USE_CAMERA_READ | BO_USE_CAMERA_WRITE);
\tdrv_modify_combination(drv, DRM_FORMAT_YVU420, &LINEAR_METADATA,
\t\t\t       BO_USE_HW_VIDEO_ENCODER | BO_USE_HW_VIDEO_DECODER);
\tdrv_modify_combination(drv, DRM_FORMAT_YVU420_ANDROID, &LINEAR_METADATA,
\t\t\t       BO_USE_HW_VIDEO_ENCODER | BO_USE_HW_VIDEO_DECODER);"""
assert old_mod in s, "dumb_driver.c NV12 block mismatch"
s = s.replace(old_mod, new_mod, 1)
s += '\nINIT_DUMB_DRIVER_WITH_NAME(hisi_vdp, "hisi-vdp")\nINIT_DUMB_DRIVER(simpledrm)\n'
dumb_p.write_text(s)

# 2. Patch drv.c: register backend_hisi_vdp & backend_simpledrm at head of drv_backend_list
drv_p = root / "drv.c"
s = drv_p.read_text()
assert "extern const struct backend backend_evdi;" in s
s = s.replace(
    "extern const struct backend backend_evdi;",
    "extern const struct backend backend_hisi_vdp;\nextern const struct backend backend_simpledrm;\nextern const struct backend backend_evdi;",
    1,
)
assert "&backend_evdi," in s
s = s.replace("&backend_evdi,", "&backend_hisi_vdp, &backend_simpledrm, &backend_evdi,", 1)
drv_p.write_text(s)

# 3. Patch drv_helpers.c: resolve IMPLEMENTATION_DEFINED + BO_USE_HW_VIDEO_DECODER -> DRM_FORMAT_NV12
hlp_p = root / "drv_helpers.c"
s = hlp_p.read_text()
old_imp = "if (use_flags & (BO_USE_CAMERA_READ | BO_USE_CAMERA_WRITE)) {"
new_imp = "if (use_flags & (BO_USE_CAMERA_READ | BO_USE_CAMERA_WRITE | BO_USE_HW_VIDEO_DECODER)) {"
assert old_imp in s, "drv_helpers.c IMPLEMENTATION_DEFINED check mismatch"
s = s.replace(old_imp, new_imp, 1)
hlp_p.write_text(s)

# 4. Patch cros_gralloc_driver.cc: immediately drop implicit DRM Master when opening /dev/dri/card*
#    so HWC3 DrmClient exclusively owns KMS Master for atomic modesetting and page-flips.
cg_p = root / "cros_gralloc/cros_gralloc_driver.cc"
s = cg_p.read_text()
old_open = "if (fd < 0)\n\t\treturn NULL;"
new_open = (
    "if (fd < 0)\n\t\treturn NULL;\n\n"
    "\tif (strstr(str, \"card\") != nullptr && drmIsMaster(fd))\n"
    "\t\t(void)drmDropMaster(fd);"
)
assert old_open in s, "cros_gralloc_driver.cc open block mismatch"
s = s.replace(old_open, new_open, 1)
cg_p.write_text(s)
PY

MINIGBM_C_SRCS=(
  amdgpu.c backend_mock.c drv.c drv_array_helpers.c drv_helpers.c dumb_driver.c
  i915.c mediatek.c msm.c rockchip.c vc4.c virtgpu.c virtgpu_cross_domain.c
  virtgpu_virgl.c xe.c
)
MINIGBM_CXX_SRCS=(
  cros_gralloc/cros_gralloc_buffer.cc
  cros_gralloc/cros_gralloc_driver.cc
  cros_gralloc/cros_gralloc_helpers.cc
)

MINIGBM_INC=(
  -I"$T/src/minigbm"
  -I"/source/external/libdrm"
  -I"/source/external/libdrm/include/drm"
  -I"/source/system/memory/libdmabufheap/include"
  -I"/source/system/memory/libion/include"
  -I"/source/system/memory/libion/kernel-headers"
  "${COMMON_SYS_INC[@]}"
)
MINIGBM_DEFS=(
  -D_FILE_OFFSET_BITS=64
  -D_GNU_SOURCE=1
  -DHAS_DMABUF_SYSTEM_HEAP
  -DANDROID_API_LEVEL=36
  -DANDROID
  -DNDEBUG
)

idx=0
pids=()
for f in "${MINIGBM_C_SRCS[@]}"; do
  obj="$T/obj/minigbm/c_${idx}_${f//\//_}.o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang" "${BASE_SYSLIB_FLAGS[@]}" \
    -march=armv8-a+crc -mtune=cortex-a53 -mfpu=crypto-neon-fp-armv8 -marm -O3 -fPIC \
    "${MINIGBM_DEFS[@]}" "${MINIGBM_INC[@]}" \
    -Wall -Wno-unused-parameter -Wno-sign-compare \
    -c "$T/src/minigbm/$f" -o "$obj" &
  pids+=($!)
done
for p in "${pids[@]}"; do wait "$p"; done

pids=()
for f in "${MINIGBM_CXX_SRCS[@]}"; do
  obj="$T/obj/minigbm/cxx_${idx}_${f//\//_}.o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang++" "${BASE_SYSLIB_FLAGS[@]}" "${BASE_CXX_STD_INC[@]}" -std=c++20 \
    -march=armv8-a+crc -mtune=cortex-a53 -mfpu=crypto-neon-fp-armv8 -marm -O3 -fPIC \
    "${MINIGBM_DEFS[@]}" "${MINIGBM_INC[@]}" \
    -Wall -Wno-unused-parameter -Wno-sign-compare -Wno-invalid-offsetof \
    -c "$T/src/minigbm/$f" -o "$obj" &
  pids+=($!)
done
for p in "${pids[@]}"; do wait "$p"; done

"$CLANG_DIR/bin/clang++" "${BASE_SYSLIB_FLAGS[@]}" \
  -march=armv8-a+crc -mtune=cortex-a53 -mfpu=crypto-neon-fp-armv8 -marm \
  -shared -nostdlib++ \
  -L"$T/syslib" -Wl,-soname,libminigbm_gralloc.so,--gc-sections,-s,--build-id=sha1 \
  "$T/obj/minigbm/"*.o \
  -lcutils -ldmabufheap -ldrm -lgralloctypes -llog -lnativewindow -lsync \
  -lc++ -lc -lm -ldl \
  -o "$T/out/m.so"

echo "[guest] Built m.so ($(stat -c%s "$T/out/m.so") B)"
fi

# ==============================================================================
# PART 2: Build upgraded ARM32 HWC3 (hwc3) with VDP V0 Underlay + Multi-Plane + FB Cache
# ==============================================================================
echo "[guest] Staging and upgrading hwc3 for hisi-vdp V0 video underlay + multi-plane AddFB2..."
cp -r /source/device/generic/goldfish/hals/hwc3 "$T/src/hwc3"
cp /source/hardware/interfaces/common/support/NativeHandle.cpp "$T/src/hwc3/AidlNativeHandle.cpp"

python3 - "$T/src/hwc3" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])

# The goldfish VSync worker passes a negative nice value as a FIFO priority.
# Set the worker's own ordinary scheduling policy and Android display nice value.
vsync = root / "VsyncThread.cpp"
s = vsync.read_text()
old = """    struct sched_param param = {
        .sched_priority = ANDROID_PRIORITY_DISPLAY,
    };
    ret = pthread_setschedparam(mThread.native_handle(), SCHED_FIFO, &param);
    if (ret != 0) {
        ALOGE("%s: failed to set Vsync thread priority: %s", __FUNCTION__, strerror(ret));
    }

"""
assert s.count(old) == 1
s = s.replace(old, "")
assert s.count("#include <thread>") == 1
s = s.replace("#include <thread>", """#include <cerrno>
#include <cstring>
#include <sched.h>
#include <sys/resource.h>
#include <thread>""")
assert s.count(".substr(15);") == 1
s = s.replace(".substr(15);", ".substr(0, 15);")
worker = "void VsyncThread::threadLoop() {"
assert s.count(worker) == 1
s = s.replace(worker, worker + """
    const struct sched_param normal = {};
    if (sched_setscheduler(0, SCHED_OTHER, &normal) == -1) {
        ALOGW("VSync worker: SCHED_OTHER: %s", strerror(errno));
    } else if (setpriority(PRIO_PROCESS, 0, ANDROID_PRIORITY_DISPLAY) == -1) {
        ALOGW("VSync worker: display nice: %s", strerror(errno));
    }
""")
vsync.write_text(s)

# 1. ComposerClient.cpp: drop unused QEMU Guest/HostFrameComposer includes
cc_p = root / "ComposerClient.cpp"
s = cc_p.read_text()
for inc in ('#include "GuestFrameComposer.h"\n', '#include "HostFrameComposer.h"\n'):
    assert inc in s, f"Missing {inc} in ComposerClient.cpp"
    s = s.replace(inc, "")
cc_p.write_text(s)

# 2. Device.cpp: route directly to NoOpFrameComposer or upgraded ClientFrameComposer
dev_p = root / "Device.cpp"
s = dev_p.read_text()
for inc in ('#include "GuestFrameComposer.h"\n', '#include "HostFrameComposer.h"\n'):
    assert inc in s
    s = s.replace(inc, "")
old_sel = """        if (IsInNoOpCompositionMode()) {
            DEBUG_LOG("%s: using NoOpFrameComposer", __FUNCTION__);
            mComposer = std::make_unique<NoOpFrameComposer>();
        } else if (IsInClientCompositionMode()) {
            DEBUG_LOG("%s: using ClientFrameComposer", __FUNCTION__);
            mComposer = std::make_unique<ClientFrameComposer>();
        } else if (shouldUseGuestComposer()) {
            DEBUG_LOG("%s: using GuestFrameComposer", __FUNCTION__);
            mComposer = std::make_unique<GuestFrameComposer>();
        } else {
            DEBUG_LOG("%s: using HostFrameComposer", __FUNCTION__);
            mComposer = std::make_unique<HostFrameComposer>();
        }"""
new_sel = """        (void)shouldUseGuestComposer;
        if (IsInNoOpCompositionMode()) {
            DEBUG_LOG("%s: using NoOpFrameComposer", __FUNCTION__);
            mComposer = std::make_unique<NoOpFrameComposer>();
        } else {
            ALOGI("%s: using CT1105-SB VDP KMS ClientFrameComposer (G0 + V0 underlay)", __FUNCTION__);
            mComposer = std::make_unique<ClientFrameComposer>();
        }"""
assert old_sel in s, "Device.cpp composer selection mismatch"
s = s.replace(old_sel, new_sel, 1)
dev_p.write_text(s)

# 3. DisplayFinder.cpp: remove QEMU HostUtils/HostConnection, use DRM display finder
df_p = root / "DisplayFinder.cpp"
df_p.write_text("""\
#include "DisplayFinder.h"

#include "Common.h"
#include "Time.h"

namespace aidl::android::hardware::graphics::composer3::impl {
namespace {

HWC3::Error findNoOpDisplays(std::vector<DisplayMultiConfigs>* outDisplays) {
    outDisplays->push_back(DisplayMultiConfigs{
        .displayId = 0,
        .activeConfigId = 0,
        .configs = {DisplayConfig(0, 1920, 1080, 160, 160, HertzToPeriodNanos(60))},
    });
    return HWC3::Error::None;
}

HWC3::Error findDrmDisplays(const DrmClient& drm, std::vector<DisplayMultiConfigs>* outDisplays) {
    outDisplays->clear();
    std::vector<DrmClient::DisplayConfig> drmDisplayConfigs;
    HWC3::Error error = drm.getDisplayConfigs(&drmDisplayConfigs);
    if (error != HWC3::Error::None) {
        ALOGE("%s failed to find displays from DRM.", __FUNCTION__);
        return error;
    }
    for (const DrmClient::DisplayConfig drmDisplayConfig : drmDisplayConfigs) {
        outDisplays->push_back(DisplayMultiConfigs{
            .displayId = drmDisplayConfig.id,
            .activeConfigId = drmDisplayConfig.supportsScaledClient
                                  ? kCt1105ScaledConfig
                                  : static_cast<int32_t>(drmDisplayConfig.id),
            .configs = {
                DisplayConfig(static_cast<int32_t>(drmDisplayConfig.id),
                              static_cast<int32_t>(drmDisplayConfig.width),
                              static_cast<int32_t>(drmDisplayConfig.height),
                              static_cast<int32_t>(drmDisplayConfig.dpiX),
                              static_cast<int32_t>(drmDisplayConfig.dpiY),
                              HertzToPeriodNanos(drmDisplayConfig.refreshRateHz)),
            },
        });
        if (drmDisplayConfig.supportsScaledClient) {
            appendScaledClientConfig(&outDisplays->back().configs);
        }
    }
    return HWC3::Error::None;
}

}  // namespace

void appendScaledClientConfig(std::vector<DisplayConfig>* configs) {
    const auto& native = configs->front();
    const int32_t dpiX = native.getDpiX() * 2 / 3;
    const int32_t dpiY = native.getDpiY() * 2 / 3;
    const int32_t period = native.getVsyncPeriod();
    configs->emplace_back(kCt1105ScaledConfig, 1280, 720, dpiX, dpiY, period);
}

HWC3::Error findDisplays(const DrmClient* drm, std::vector<DisplayMultiConfigs>* outDisplays) {
    HWC3::Error error = HWC3::Error::None;
    if (IsInGem5DisplayFinderMode() || IsInNoOpDisplayFinderMode()) {
        error = findNoOpDisplays(outDisplays);
    } else {
        if (drm == nullptr) {
            ALOGE("%s asked to find displays from DRM, but DRM not available.", __FUNCTION__);
            return HWC3::Error::NoResources;
        }
        error = findDrmDisplays(*drm, outDisplays);
    }
    if (error != HWC3::Error::None) {
        ALOGE("%s failed to find displays", __FUNCTION__);
        return error;
    }
    for (auto& display : *outDisplays) {
        DisplayConfig::addConfigGroups(&display.configs);
    }
    return HWC3::Error::None;
}

}  // namespace aidl::android::hardware::graphics::composer3::impl
""")

# Preserve the old active config if the composer rejects the switch.
dp = root / "Display.cpp"
s = dp.read_text()
s = s.replace("    mActiveConfigId = configId;\n", "    const auto oldConfigId = mActiveConfigId;\n    mActiveConfigId = configId;\n", 1)
s = s.replace('        ALOGE("%s: display:%" PRId64 " composer failed to handle config change",',
              '        mActiveConfigId = oldConfigId;\n        ALOGE("%s: display:%" PRId64 " composer failed to handle config change",', 1)
dp.write_text(s)

p = root / "ComposerClient.cpp"
s = p.read_text()
start = s.index("HWC3::Error ComposerClient::handleHotplug(")
end = s.index("            std::lock_guard<std::mutex> lock(mDisplaysMutex);", start)
prefix = s[start:end]
old = "        const std::vector<DisplayConfig> configs = {"
assert old in prefix
prefix = prefix.replace(old, "        std::vector<DisplayConfig> configs = {")
old = "        {\n"
assert prefix.endswith(old)
prefix = prefix[:-len(old)] + """        const auto* drm = mComposer->getDrmPresenter();
        if (drm != nullptr && drm->supportsScaledClient(id)) {
            appendScaledClientConfig(&configs);
            DisplayConfig::addConfigGroups(&configs);
        }
""" + old
p.write_text(s[:start] + prefix + s[end:])

p = root / "DisplayFinder.h"
s = p.read_text()
s = s.replace("HWC3::Error findDisplays(", "void appendScaledClientConfig(std::vector<DisplayConfig>* configs);\n\nHWC3::Error findDisplays(")
p.write_text(s)

p = root / "DrmAtomicRequest.h"
s = p.read_text().replace("    bool Commit(", """    bool Test(::android::base::borrowed_fd drmFd) const {
        return drmModeAtomicCommit(drmFd.get(), mRequest, DRM_MODE_ATOMIC_TEST_ONLY, nullptr) == 0;
    }

    bool Commit(""")
p.write_text(s)

p = root / "DrmBuffer.h"
s = p.read_text().replace("    uint32_t mWidth = 0;", "    bool mLinearNonsecureRgb = false;\n    uint32_t mWidth = 0;")
p.write_text(s)

# 4. DrmDisplay.h & DrmDisplay.cpp: support optional V0 overlay plane + fullscreen G0 disable
(root / "DrmDisplay.h").write_text("""\
#pragma once

#include <android-base/logging.h>
#include <android-base/unique_fd.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#include <cstdint>
#include <memory>
#include <string>
#include <unordered_map>

#include "Common.h"
#include "DrmBuffer.h"
#include "DrmConnector.h"
#include "DrmCrtc.h"
#include "DrmPlane.h"

namespace aidl::android::hardware::graphics::composer3::impl {

// Only the built-in CT1105 panel may advertise this additional render resolution.
inline constexpr int32_t kCt1105ScaledConfig = 0x720;

enum class DrmHotplugChange {
    kNoChange,
    kConnected,
    kDisconnected,
};

struct DrmVideoOverlay {
    std::shared_ptr<DrmBuffer> buffer;
    ::android::base::borrowed_fd waitSyncFd{-1};
    int32_t srcX = 0;
    int32_t srcY = 0;
    int32_t srcW = 0;
    int32_t srcH = 0;
    int32_t dstX = 0;
    int32_t dstY = 0;
    int32_t dstW = 0;
    int32_t dstH = 0;
};

class DrmDisplay {
   public:
    static std::unique_ptr<DrmDisplay> create(uint32_t id,
                                              std::unique_ptr<DrmConnector> connector,
                                              std::unique_ptr<DrmCrtc> crtc,
                                              std::unique_ptr<DrmPlane> primaryPlane,
                                              std::unique_ptr<DrmPlane> videoPlane,
                                              ::android::base::borrowed_fd drmFd);

    uint32_t getId() const { return mId; }

    uint32_t getWidth() const { return mConnector->getWidth(); }
    uint32_t getHeight() const { return mConnector->getHeight(); }

    uint32_t getDpiX() const { return mConnector->getDpiX(); }
    uint32_t getDpiY() const { return mConnector->getDpiY(); }

    uint32_t getRefreshRateUint() const { return mConnector->getRefreshRateUint(); }

    bool isConnected() const { return mConnector->isConnected(); }

    bool supportsScaledClient() const { return mSupportsScaledClient; }
    void probeScaledClient(::android::base::borrowed_fd drmFd, const DrmBuffer& buffer);

    bool hasVideoPlane() const { return mVideoPlane != nullptr; }

    std::optional<std::vector<uint8_t>> getEdid() const { return mConnector->getEdid(); }

    std::tuple<HWC3::Error, ::android::base::unique_fd> flush(
        ::android::base::borrowed_fd drmFd,
        ::android::base::borrowed_fd primaryWaitSyncFd,
        const std::shared_ptr<DrmBuffer>& primaryBuffer,
        const DrmVideoOverlay* videoOverlay = nullptr, bool scaleClient = false);

    DrmHotplugChange checkAndHandleHotplug(::android::base::borrowed_fd drmFd);

   private:
    DrmDisplay(uint32_t id, std::unique_ptr<DrmConnector> connector, std::unique_ptr<DrmCrtc> crtc,
               std::unique_ptr<DrmPlane> primaryPlane, std::unique_ptr<DrmPlane> videoPlane)
        : mId(id),
          mConnector(std::move(connector)),
          mCrtc(std::move(crtc)),
          mPlane(std::move(primaryPlane)),
          mVideoPlane(std::move(videoPlane)) {}

    bool onConnect(::android::base::borrowed_fd drmFd);
    bool onDisconnect(::android::base::borrowed_fd drmFd);

    std::optional<drmModeModeInfo> scaledOutputMode(::android::base::borrowed_fd drmFd) const;
    bool setPrimary(class DrmAtomicRequest& request, const DrmBuffer& buffer,
                    uint32_t dstW, uint32_t dstH) const;
    bool setVideoOff(class DrmAtomicRequest& request) const;

    bool mSupportsScaledClient = false;
    const uint32_t mId;
    std::unique_ptr<DrmConnector> mConnector;
    std::unique_ptr<DrmCrtc> mCrtc;
    std::unique_ptr<DrmPlane> mPlane;
    std::unique_ptr<DrmPlane> mVideoPlane;

    std::shared_ptr<DrmBuffer> mPreviousBuffer;
    std::shared_ptr<DrmBuffer> mPreviousVideoBuffer;
};

}  // namespace aidl::android::hardware::graphics::composer3::impl
""")

(root / "DrmDisplay.cpp").write_text("""\
#include "DrmDisplay.h"

#include "DrmAtomicRequest.h"

namespace aidl::android::hardware::graphics::composer3::impl {
namespace {

template <typename T>
uint64_t addressAsUint(T* pointer) {
    return static_cast<uint64_t>(reinterpret_cast<uintptr_t>(pointer));
}

}  // namespace

std::unique_ptr<DrmDisplay> DrmDisplay::create(uint32_t id,
                                               std::unique_ptr<DrmConnector> connector,
                                               std::unique_ptr<DrmCrtc> crtc,
                                               std::unique_ptr<DrmPlane> primaryPlane,
                                               std::unique_ptr<DrmPlane> videoPlane,
                                               ::android::base::borrowed_fd drmFd) {
    if (!crtc || !connector || !primaryPlane) {
        ALOGE("%s: invalid crtc/connector/primaryPlane.", __FUNCTION__);
        return nullptr;
    }

    if (connector->isConnected()) {
        auto request = DrmAtomicRequest::create();
        if (!request) {
            ALOGE("%s: failed to create atomic request.", __FUNCTION__);
            return nullptr;
        }

        bool okay = true;
        okay &= request->Set(connector->getId(), connector->getCrtcProperty(), crtc->getId());
        okay &= request->Set(crtc->getId(), crtc->getActiveProperty(), 1);
        okay &= request->Set(crtc->getId(), crtc->getModeProperty(),
                             connector->getDefaultMode()->getBlobId());
        okay &= request->Commit(drmFd);
        if (!okay) {
            ALOGE("%s: failed to set display mode.", __FUNCTION__);
            return nullptr;
        }
    }

    ALOGI("%s: display:%" PRIu32 " primaryPlane:%" PRIu32 " videoPlane:%d",
          __FUNCTION__, id, primaryPlane->getId(),
          videoPlane ? static_cast<int>(videoPlane->getId()) : -1);

    return std::unique_ptr<DrmDisplay>(new DrmDisplay(
        id, std::move(connector), std::move(crtc), std::move(primaryPlane), std::move(videoPlane)));
}

bool DrmDisplay::setPrimary(DrmAtomicRequest& r, const DrmBuffer& buffer,
                            uint32_t dstW, uint32_t dstH) const {
    const uint32_t plane = mPlane->getId();
    return r.Set(plane, mPlane->getCrtcProperty(), mCrtc->getId()) &&
           r.Set(plane, mPlane->getFbProperty(), *buffer.mDrmFramebuffer) &&
           r.Set(plane, mPlane->getCrtcXProperty(), 0) &&
           r.Set(plane, mPlane->getCrtcYProperty(), 0) &&
           r.Set(plane, mPlane->getCrtcWProperty(), dstW) &&
           r.Set(plane, mPlane->getCrtcHProperty(), dstH) &&
           r.Set(plane, mPlane->getSrcXProperty(), 0) &&
           r.Set(plane, mPlane->getSrcYProperty(), 0) &&
           r.Set(plane, mPlane->getSrcWProperty(), uint64_t(buffer.mWidth) << 16) &&
           r.Set(plane, mPlane->getSrcHProperty(), uint64_t(buffer.mHeight) << 16);
}

bool DrmDisplay::setVideoOff(DrmAtomicRequest& r) const {
    return !mVideoPlane || (r.Set(mVideoPlane->getId(), mVideoPlane->getCrtcProperty(), 0) &&
                            r.Set(mVideoPlane->getId(), mVideoPlane->getFbProperty(), 0));
}

std::optional<drmModeModeInfo> DrmDisplay::scaledOutputMode(::android::base::borrowed_fd drmFd) const {
    std::unique_ptr<drmModeCrtc, decltype(&drmModeFreeCrtc)> crtc(
            drmModeGetCrtc(drmFd.get(), mCrtc->getId()), drmModeFreeCrtc);
    if (!crtc || !crtc->mode_valid || crtc->mode.hdisplay != 1920 ||
        crtc->mode.vdisplay != 1080 || (crtc->mode.flags & DRM_MODE_FLAG_INTERLACE)) return std::nullopt;
    return crtc->mode;
}

void DrmDisplay::probeScaledClient(::android::base::borrowed_fd drmFd, const DrmBuffer& buffer) {
    mSupportsScaledClient = false;
    if (!isConnected() || !mPlane->isPrimary() || !buffer.mDrmFramebuffer || !buffer.mLinearNonsecureRgb ||
        buffer.mWidth != 1280 || buffer.mHeight != 720) return;

    const auto mode = scaledOutputMode(drmFd);
    if (!mode) return;
    std::unique_ptr<drmModeConnector, decltype(&drmModeFreeConnector)> connector(
            drmModeGetConnectorCurrent(drmFd.get(), mConnector->getId()), drmModeFreeConnector);
    if (!connector || connector->connector_type != DRM_MODE_CONNECTOR_HDMIA ||
        connector->connection != DRM_MODE_CONNECTED || connector->count_modes != 1) return;
    auto r = DrmAtomicRequest::create();
    mSupportsScaledClient = r && setPrimary(*r, buffer, mode->hdisplay, mode->vdisplay) &&
                            setVideoOff(*r) && r->Test(drmFd);
}

std::tuple<HWC3::Error, ::android::base::unique_fd> DrmDisplay::flush(
    ::android::base::borrowed_fd drmFd,
    ::android::base::borrowed_fd primaryWaitSyncFd,
    const std::shared_ptr<DrmBuffer>& primaryBuffer,
    const DrmVideoOverlay* videoOverlay, bool scaleClient) {
    const bool useVideo =
        (mVideoPlane != nullptr && videoOverlay != nullptr &&
         videoOverlay->buffer != nullptr && videoOverlay->buffer->mDrmFramebuffer.has_value());
    const bool usePrimary =
        (primaryBuffer != nullptr && primaryBuffer->mDrmFramebuffer.has_value());

    if (scaleClient && !usePrimary) {
        return {HWC3::Error::BadParameter, ::android::base::unique_fd()};
    }
    if (!usePrimary && !useVideo) {
        ALOGE("%s: neither primary nor video buffer valid", __FUNCTION__);
        return std::make_tuple(HWC3::Error::NoResources, ::android::base::unique_fd());
    }

    std::unique_ptr<DrmAtomicRequest> request = DrmAtomicRequest::create();
    if (!request) {
        ALOGE("%s: failed to create atomic request.", __FUNCTION__);
        return std::make_tuple(HWC3::Error::NoResources, ::android::base::unique_fd());
    }

    int flushFenceFd = -1;
    bool okay = true;
    if (usePrimary) {
        uint32_t dstW = primaryBuffer->mWidth;
        uint32_t dstH = primaryBuffer->mHeight;
        if (scaleClient) {
            if (!mSupportsScaledClient || !primaryBuffer->mLinearNonsecureRgb || useVideo ||
                dstW != 1280 || dstH != 720) {
                return {HWC3::Error::BadParameter, ::android::base::unique_fd()};
            }
            const auto mode = scaledOutputMode(drmFd);
            if (!mode) return {HWC3::Error::BadConfig, ::android::base::unique_fd()};
            dstW = mode->hdisplay;
            dstH = mode->vdisplay;
        } else if (mSupportsScaledClient && dstW == 1280 && dstH == 720) {
            // Old target queued during a change back to native resolution.
            return {HWC3::Error::BadParameter, ::android::base::unique_fd()};
        }
        okay = setPrimary(*request, *primaryBuffer, dstW, dstH);
        if (scaleClient && (!okay || !setVideoOff(*request) || !request->Test(drmFd))) {
            ALOGE("G0 rejected scaled client target; keeping previous scanout");
            return {HWC3::Error::NoResources, ::android::base::unique_fd()};
        }
        if (primaryWaitSyncFd.get() >= 0) {
            okay &= request->Set(mPlane->getId(), mPlane->getInFenceProperty(),
                                 static_cast<uint64_t>(primaryWaitSyncFd.get()));
        }
    } else {
        okay &= request->Set(mPlane->getId(), mPlane->getCrtcProperty(), 0);
        okay &= request->Set(mPlane->getId(), mPlane->getFbProperty(), 0);
    }

    okay &= request->Set(mCrtc->getId(), mCrtc->getOutFenceProperty(), addressAsUint(&flushFenceFd));

    if (mVideoPlane != nullptr && !scaleClient) {
        if (useVideo) {
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getCrtcProperty(),
                                 mCrtc->getId());
            if (videoOverlay->waitSyncFd.get() >= 0) {
                okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getInFenceProperty(),
                                     static_cast<uint64_t>(videoOverlay->waitSyncFd.get()));
            }
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getFbProperty(),
                                 *videoOverlay->buffer->mDrmFramebuffer);
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getCrtcXProperty(),
                                 static_cast<uint64_t>(videoOverlay->dstX));
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getCrtcYProperty(),
                                 static_cast<uint64_t>(videoOverlay->dstY));
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getCrtcWProperty(),
                                 static_cast<uint64_t>(videoOverlay->dstW));
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getCrtcHProperty(),
                                 static_cast<uint64_t>(videoOverlay->dstH));
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getSrcXProperty(),
                                 static_cast<uint64_t>(videoOverlay->srcX) << 16);
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getSrcYProperty(),
                                 static_cast<uint64_t>(videoOverlay->srcY) << 16);
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getSrcWProperty(),
                                 static_cast<uint64_t>(videoOverlay->srcW) << 16);
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getSrcHProperty(),
                                 static_cast<uint64_t>(videoOverlay->srcH) << 16);
        } else {
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getCrtcProperty(), 0);
            okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getFbProperty(), 0);
        }
    }

    if (!okay || !request->Commit(drmFd)) {
        if (flushFenceFd >= 0) close(flushFenceFd);
        ALOGE("%s: failed to commit atomic update (usePrimary=%d useVideo=%d)",
              __FUNCTION__, usePrimary, useVideo);
        return std::make_tuple(HWC3::Error::NoResources, ::android::base::unique_fd());
    }

    mPreviousBuffer = usePrimary ? primaryBuffer : nullptr;
    mPreviousVideoBuffer = useVideo ? videoOverlay->buffer : nullptr;

    return std::make_tuple(HWC3::Error::None, ::android::base::unique_fd(flushFenceFd));
}

bool DrmDisplay::onConnect(::android::base::borrowed_fd drmFd) {
    auto request = DrmAtomicRequest::create();
    if (!request) {
        return false;
    }
    bool okay = true;
    okay &= request->Set(mConnector->getId(), mConnector->getCrtcProperty(), mCrtc->getId());
    okay &= request->Set(mCrtc->getId(), mCrtc->getActiveProperty(), 1);
    okay &= request->Set(mCrtc->getId(), mCrtc->getModeProperty(),
                         mConnector->getDefaultMode()->getBlobId());
    return okay && request->Commit(drmFd);
}

bool DrmDisplay::onDisconnect(::android::base::borrowed_fd drmFd) {
    auto request = DrmAtomicRequest::create();
    if (!request) {
        return false;
    }
    bool okay = true;
    okay &= request->Set(mPlane->getId(), mPlane->getCrtcProperty(), 0);
    okay &= request->Set(mPlane->getId(), mPlane->getFbProperty(), 0);
    if (mVideoPlane != nullptr) {
        okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getCrtcProperty(), 0);
        okay &= request->Set(mVideoPlane->getId(), mVideoPlane->getFbProperty(), 0);
    }
    okay &= request->Commit(drmFd);
    mPreviousBuffer.reset();
    mPreviousVideoBuffer.reset();
    return okay;
}

DrmHotplugChange DrmDisplay::checkAndHandleHotplug(::android::base::borrowed_fd drmFd) {
    const bool oldConnected = mConnector->isConnected();
    mConnector->update(drmFd);
    const bool newConnected = mConnector->isConnected();
    if (oldConnected == newConnected) {
        return DrmHotplugChange::kNoChange;
    }
    mSupportsScaledClient = false;
    if (newConnected) {
        onConnect(drmFd);
        return DrmHotplugChange::kConnected;
    } else {
        onDisconnect(drmFd);
        return DrmHotplugChange::kDisconnected;
    }
}

}  // namespace aidl::android::hardware::graphics::composer3::impl
""")

# 5. DrmClient.h & DrmClient.cpp: prefer hisi-vdp -> simpledrm -> virtio, multi-plane AddFB2, V0 plane
dc_h = root / "DrmClient.h"
s = dc_h.read_text()
s = s.replace("        uint32_t refreshRateHz;", "        uint32_t refreshRateHz;\n        bool supportsScaledClient;")
s = s.replace("    bool loadDrmDisplays();", "    bool loadDrmDisplays();\n    void probeScaledClient(DrmDisplay& display);")
old_flush_decl = """    std::tuple<HWC3::Error, ::android::base::unique_fd> flushToDisplay(
        uint32_t displayId, const std::shared_ptr<DrmBuffer>& buffer,
        ::android::base::borrowed_fd inWaitSyncFd);"""
new_flush_decl = """    std::tuple<HWC3::Error, ::android::base::unique_fd> flushToDisplay(
        uint32_t displayId, const std::shared_ptr<DrmBuffer>& buffer,
        ::android::base::borrowed_fd inWaitSyncFd,
        const DrmVideoOverlay* videoOverlay = nullptr, bool scaleClient = false);

    static bool isLinearNonsecureRgb(const native_handle_t* handle);
    bool supportsScaledClient(uint32_t displayId) const;
    bool hasVideoOverlay(uint32_t displayId) const;
    bool getDisplaySize(uint32_t displayId, uint32_t* outW, uint32_t* outH) const;"""
assert old_flush_decl in s
s = s.replace(old_flush_decl, new_flush_decl, 1)
dc_h.write_text(s)

(root / "DrmClient.cpp").write_text("""\
#include "DrmClient.h"

#include <android-base/properties.h>
#include <android/hardware_buffer.h>
#include <vndk/hardware_buffer.h>
#include <hardware/gralloc.h>
#include <cros_gralloc_handle.h>
#include <drm_fourcc.h>

#ifndef DRM_FORMAT_YVU420_ANDROID
#define DRM_FORMAT_YVU420_ANDROID fourcc_code('9', '9', '9', '7')
#endif
constexpr uint32_t kCrosGrallocMagic = 0xABCDDCBAU;

using ::gfxstream::guest::AutoReadLock;
using ::gfxstream::guest::AutoWriteLock;
using ::gfxstream::guest::ReadWriteLock;

namespace aidl::android::hardware::graphics::composer3::impl {

DrmClient::~DrmClient() {
    if (mFd > 0) {
        drmDropMaster(mFd.get());
    }
}

::android::base::unique_fd DrmClient::OpenVirtioGpuDrmFd() {
    ::android::base::unique_fd fallbackFd(-1);
    std::string fallbackName;

    for (int i = 0; i < 10; i++) {
        const std::string path = "/dev/dri/card" + std::to_string(i);
        ::android::base::unique_fd fd(open(path.c_str(), O_RDWR | O_CLOEXEC));
        if (fd < 0) {
            continue;
        }

        auto version = drmGetVersion(fd.get());
        if (!version) {
            continue;
        }
        const std::string name(version->name ? version->name : "");
        drmFreeVersion(version);

        ALOGI("%s: inspected %s -> driver='%s'", __FUNCTION__, path.c_str(), name.c_str());
        if (name == "hisi-vdp") {
            ALOGI("%s: selected native Hi3798CV200 VDP KMS at %s", __FUNCTION__, path.c_str());
            return fd;
        }
        if (fallbackFd < 0 &&
            (name == "simpledrm" || name.find("virtio") != std::string::npos)) {
            fallbackFd = std::move(fd);
            fallbackName = name;
        }
    }

    if (fallbackFd >= 0) {
        ALOGI("%s: selected fallback KMS driver '%s'", __FUNCTION__, fallbackName.c_str());
        return fallbackFd;
    }

    ALOGE("%s: no compatible KMS device (hisi-vdp / simpledrm / virtio) found", __FUNCTION__);
    return ::android::base::unique_fd(-1);
}

HWC3::Error DrmClient::init() {
    mFd = OpenVirtioGpuDrmFd();
    if (mFd < 0) {
        ALOGE("%s: failed to open drm device", __FUNCTION__);
        return HWC3::Error::NoResources;
    }

    if (drmSetClientCap(mFd.get(), DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1) != 0) {
        ALOGE("%s: failed to set cap universal plane: %s", __FUNCTION__, strerror(errno));
        return HWC3::Error::NoResources;
    }

    if (drmSetClientCap(mFd.get(), DRM_CLIENT_CAP_ATOMIC, 1) != 0) {
        ALOGE("%s: failed to set cap atomic: %s", __FUNCTION__, strerror(errno));
        return HWC3::Error::NoResources;
    }

    drmSetMaster(mFd.get());
    if (!drmIsMaster(mFd.get())) {
        ALOGW("%s: continuing even though drmIsMaster returned 0", __FUNCTION__);
    }

    {
        AutoWriteLock lock(mDisplaysMutex);
        if (!loadDrmDisplays()) {
            ALOGE("%s: Failed to initialize DRM displays", __FUNCTION__);
            return HWC3::Error::NoResources;
        }
    }

    mDrmEventListener = DrmEventListener::create(mFd, [this]() { handleHotplug(); });
    return HWC3::Error::None;
}

HWC3::Error DrmClient::getDisplayConfigs(std::vector<DisplayConfig>* configs) const {
    AutoReadLock lock(mDisplaysMutex);
    configs->clear();
    for (const auto& display : mDisplays) {
        if (!display->isConnected()) {
            continue;
        }
        configs->emplace_back(DisplayConfig{
            .id = display->getId(),
            .width = display->getWidth(),
            .height = display->getHeight(),
            .dpiX = display->getDpiX(),
            .dpiY = display->getDpiY(),
            .refreshRateHz = display->getRefreshRateUint(),
            .supportsScaledClient = display->supportsScaledClient(),
        });
    }
    return HWC3::Error::None;
}

bool DrmClient::supportsScaledClient(uint32_t displayId) const {
    AutoReadLock lock(mDisplaysMutex);
    return displayId < mDisplays.size() && mDisplays[displayId]->supportsScaledClient();
}

bool DrmClient::hasVideoOverlay(uint32_t displayId) const {
    AutoReadLock lock(mDisplaysMutex);
    return displayId < mDisplays.size() && mDisplays[displayId]->hasVideoPlane();
}

bool DrmClient::getDisplaySize(uint32_t displayId, uint32_t* outW, uint32_t* outH) const {
    AutoReadLock lock(mDisplaysMutex);
    if (displayId >= mDisplays.size()) {
        return false;
    }
    *outW = mDisplays[displayId]->getWidth();
    *outH = mDisplays[displayId]->getHeight();
    return true;
}

HWC3::Error DrmClient::registerOnHotplugCallback(const HotplugCallback& cb) {
    mHotplugCallback = cb;
    return HWC3::Error::None;
}

HWC3::Error DrmClient::unregisterOnHotplugCallback() {
    mHotplugCallback.reset();
    return HWC3::Error::None;
}

bool DrmClient::loadDrmDisplays() {
    std::vector<std::unique_ptr<DrmCrtc>> crtcs;
    std::vector<std::unique_ptr<DrmConnector>> connectors;
    std::vector<std::unique_ptr<DrmPlane>> planes;

    drmModePlaneResPtr drmPlaneResources = drmModeGetPlaneResources(mFd.get());
    if (!drmPlaneResources) {
        ALOGE("%s: drmModeGetPlaneResources failed", __FUNCTION__);
        return false;
    }
    for (uint32_t i = 0; i < drmPlaneResources->count_planes; ++i) {
        auto plane = DrmPlane::create(mFd, drmPlaneResources->planes[i]);
        if (!plane) {
            drmModeFreePlaneResources(drmPlaneResources);
            return false;
        }
        planes.emplace_back(std::move(plane));
    }
    drmModeFreePlaneResources(drmPlaneResources);

    drmModeRes* drmResources = drmModeGetResources(mFd.get());
    if (!drmResources) {
        ALOGE("%s: drmModeGetResources failed", __FUNCTION__);
        return false;
    }
    for (uint32_t crtcIndex = 0; crtcIndex < drmResources->count_crtcs; crtcIndex++) {
        auto crtc = DrmCrtc::create(mFd, drmResources->crtcs[crtcIndex], crtcIndex);
        if (!crtc) {
            drmModeFreeResources(drmResources);
            return false;
        }
        crtcs.emplace_back(std::move(crtc));
    }
    for (uint32_t i = 0; i < drmResources->count_connectors; ++i) {
        auto connector = DrmConnector::create(mFd, drmResources->connectors[i]);
        if (!connector) {
            drmModeFreeResources(drmResources);
            return false;
        }
        connectors.emplace_back(std::move(connector));
    }
    drmModeFreeResources(drmResources);

    if (crtcs.size() != connectors.size()) {
        ALOGE("%s: crtc count %zu != connector count %zu",
              __FUNCTION__, crtcs.size(), connectors.size());
        return false;
    }

    for (uint32_t i = 0; i < crtcs.size(); i++) {
        std::unique_ptr<DrmCrtc> crtc = std::move(crtcs[i]);
        std::unique_ptr<DrmConnector> connector = std::move(connectors[i]);

        auto primaryIt = std::find_if(planes.begin(), planes.end(),
                                      [&](const std::unique_ptr<DrmPlane>& plane) {
                                          return plane->isPrimary() && plane->isCompatibleWith(*crtc);
                                      });
        if (primaryIt == planes.end()) {
            primaryIt = std::find_if(planes.begin(), planes.end(),
                                     [&](const std::unique_ptr<DrmPlane>& plane) {
                                         return (plane->isPrimary() || plane->isOverlay()) &&
                                                plane->isCompatibleWith(*crtc);
                                     });
        }
        if (primaryIt == planes.end()) {
            ALOGE("%s: Failed to find primary plane for display:%" PRIu32, __FUNCTION__, i);
            return false;
        }
        std::unique_ptr<DrmPlane> primaryPlane = std::move(*primaryIt);
        planes.erase(primaryIt);

        std::unique_ptr<DrmPlane> videoPlane;
        auto videoIt = std::find_if(planes.begin(), planes.end(),
                                    [&](const std::unique_ptr<DrmPlane>& plane) {
                                        return plane->isOverlay() && plane->isCompatibleWith(*crtc);
                                    });
        if (videoIt != planes.end()) {
            videoPlane = std::move(*videoIt);
            planes.erase(videoIt);
        }

        auto display = DrmDisplay::create(i, std::move(connector), std::move(crtc),
                                          std::move(primaryPlane), std::move(videoPlane), mFd);
        if (!display) {
            return false;
        }
        if (crtcs.size() == 1 && display->isConnected()) probeScaledClient(*display);
        mDisplays.push_back(std::move(display));
    }
    return true;
}

void DrmClient::probeScaledClient(DrmDisplay& display) {
    if (display.getId() != 0 || display.getWidth() != 1920 || display.getHeight() != 1080 ||
        !::android::base::GetBoolProperty("ro.vendor.ct1105.gp0_720p", false) ||
        ::android::base::GetProperty("ro.product.vendor.device", "") != "ct1105_sb_android16") return;
    auto version = drmGetVersion(mFd.get());
    if (!version) return;
    const bool nativeVdp = version->name && std::string_view(version->name, version->name_len) == "hisi-vdp";
    drmFreeVersion(version);
    if (!nativeVdp) return;

    // Match FramebufferSurface::initializeConsumer, including the COMPOSER_CLIENT_TARGET usage.
    AHardwareBuffer_Desc desc = {};
    desc.width = 1280;
    desc.height = 720;
    desc.layers = 1;
    desc.format = AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM;
    desc.usage = GRALLOC_USAGE_HW_FB | GRALLOC_USAGE_HW_RENDER | GRALLOC_USAGE_HW_COMPOSER;
    AHardwareBuffer* hardwareBuffer = nullptr;
    if (AHardwareBuffer_allocate(&desc, &hardwareBuffer) != 0 || !hardwareBuffer) return;
    auto [err, buffer] = create(AHardwareBuffer_getNativeHandle(hardwareBuffer));
    if (err == HWC3::Error::None && buffer) display.probeScaledClient(mFd, *buffer);
    buffer.reset();
    AHardwareBuffer_release(hardwareBuffer);
    ALOGI("G0 720p client target TEST_ONLY %s", display.supportsScaledClient() ? "accepted" : "unavailable");
}

namespace {
void closeUniqueGemHandles(int drmFd, const uint32_t handles[4]) {
    for (size_t p = 0; p < 4; ++p) {
        if (handles[p] == 0) {
            continue;
        }
        bool dupHandle = false;
        for (size_t q = 0; q < p; ++q) {
            if (handles[q] == handles[p]) {
                dupHandle = true;
                break;
            }
        }
        if (!dupHandle) {
            struct drm_gem_close gem_close = {};
            gem_close.handle = handles[p];
            drmIoctl(drmFd, DRM_IOCTL_GEM_CLOSE, &gem_close);
        }
    }
}
}  // namespace

bool DrmClient::isLinearNonsecureRgb(const native_handle_t* handle) {
    const auto* crosHandle = reinterpret_cast<const cros_gralloc_handle*>(handle);
    if (!crosHandle || crosHandle->magic != kCrosGrallocMagic) return false;
    const uint32_t format = crosHandle->format;
    return crosHandle->num_planes == 1 && crosHandle->offsets[0] == 0 &&
            crosHandle->tiling == 0 && crosHandle->format_modifier == DRM_FORMAT_MOD_LINEAR &&
            !(crosHandle->usage & GRALLOC_USAGE_PROTECTED) &&
            (format == DRM_FORMAT_ABGR8888 || format == DRM_FORMAT_XBGR8888 ||
             format == DRM_FORMAT_ARGB8888 || format == DRM_FORMAT_XRGB8888);
}

std::tuple<HWC3::Error, std::shared_ptr<DrmBuffer>> DrmClient::create(
    const native_handle_t* handle) {
    const auto* crosHandle = reinterpret_cast<const cros_gralloc_handle*>(handle);
    if (crosHandle == nullptr || crosHandle->magic != kCrosGrallocMagic ||
        crosHandle->num_planes < 1 || crosHandle->num_planes > 4) {
        ALOGE("%s: invalid cros_gralloc_handle", __FUNCTION__);
        return std::make_tuple(HWC3::Error::NoResources, nullptr);
    }

    auto buffer = std::shared_ptr<DrmBuffer>(new DrmBuffer(*this));
    buffer->mLinearNonsecureRgb = isLinearNonsecureRgb(handle);
    buffer->mWidth = crosHandle->width;
    buffer->mHeight = crosHandle->height;
    buffer->mDrmFormat = (crosHandle->format == DRM_FORMAT_YVU420_ANDROID)
                             ? DRM_FORMAT_YVU420
                             : crosHandle->format;

    for (uint32_t p = 0; p < crosHandle->num_planes; ++p) {
        if (crosHandle->fds[p] < 0) {
            closeUniqueGemHandles(mFd.get(), buffer->mPlaneHandles);
            memset(buffer->mPlaneHandles, 0, sizeof(buffer->mPlaneHandles));
            return std::make_tuple(HWC3::Error::NoResources, nullptr);
        }
        DrmPrimeBufferHandle primeHandle = 0;
        if (drmPrimeFDToHandle(mFd.get(), crosHandle->fds[p], &primeHandle) != 0) {
            closeUniqueGemHandles(mFd.get(), buffer->mPlaneHandles);
            memset(buffer->mPlaneHandles, 0, sizeof(buffer->mPlaneHandles));
            return std::make_tuple(HWC3::Error::NoResources, nullptr);
        }
        buffer->mPlaneFds[p] = crosHandle->fds[p];
        buffer->mPlaneHandles[p] = primeHandle;
        buffer->mPlanePitches[p] = crosHandle->strides[p];
        buffer->mPlaneOffsets[p] = crosHandle->offsets[p];
    }

    uint32_t framebuffer = 0;
    int ret = drmModeAddFB2(mFd.get(), buffer->mWidth, buffer->mHeight, buffer->mDrmFormat,
                            buffer->mPlaneHandles, buffer->mPlanePitches, buffer->mPlaneOffsets,
                            &framebuffer, 0);
    if (ret) {
        closeUniqueGemHandles(mFd.get(), buffer->mPlaneHandles);
        memset(buffer->mPlaneHandles, 0, sizeof(buffer->mPlaneHandles));
        return std::make_tuple(HWC3::Error::NoResources, nullptr);
    }
    buffer->mDrmFramebuffer = framebuffer;
    return std::make_tuple(HWC3::Error::None, buffer);
}

HWC3::Error DrmClient::destroyDrmFramebuffer(DrmBuffer* buffer) {
    if (buffer->mDrmFramebuffer) {
        uint32_t framebuffer = *buffer->mDrmFramebuffer;
        drmModeRmFB(mFd.get(), framebuffer);
        buffer->mDrmFramebuffer.reset();
    }
    closeUniqueGemHandles(mFd.get(), buffer->mPlaneHandles);
    memset(buffer->mPlaneHandles, 0, sizeof(buffer->mPlaneHandles));
    return HWC3::Error::None;
}

bool DrmClient::handleHotplug() {
    struct HotplugToReport {
        uint32_t id;
        uint32_t width;
        uint32_t height;
        uint32_t dpiX;
        uint32_t dpiY;
        uint32_t rr;
        bool connected;
    };
    std::vector<HotplugToReport> hotplugs;
    {
        AutoWriteLock lock(mDisplaysMutex);
        for (auto& display : mDisplays) {
            auto change = display->checkAndHandleHotplug(mFd);
            if (change == DrmHotplugChange::kNoChange) {
                continue;
            }
            if (mDisplays.size() == 1 && change == DrmHotplugChange::kConnected) {
                probeScaledClient(*display);
            }
            hotplugs.push_back(HotplugToReport{
                .id = display->getId(),
                .width = display->getWidth(),
                .height = display->getHeight(),
                .dpiX = display->getDpiX(),
                .dpiY = display->getDpiY(),
                .rr = display->getRefreshRateUint(),
                .connected = change == DrmHotplugChange::kConnected,
            });
        }
    }
    for (const auto& hotplug : hotplugs) {
        if (mHotplugCallback) {
            (*mHotplugCallback)(hotplug.connected, hotplug.id, hotplug.width, hotplug.height,
                                hotplug.dpiX, hotplug.dpiY, hotplug.rr);
        }
    }
    return true;
}

std::tuple<HWC3::Error, ::android::base::unique_fd> DrmClient::flushToDisplay(
    uint32_t displayId, const std::shared_ptr<DrmBuffer>& buffer,
    ::android::base::borrowed_fd inSyncFd, const DrmVideoOverlay* videoOverlay, bool scaleClient) {
    ATRACE_CALL();
    AutoReadLock lock(mDisplaysMutex);
    if (displayId >= mDisplays.size()) {
        return std::make_tuple(HWC3::Error::BadDisplay, ::android::base::unique_fd());
    }
    return mDisplays[displayId]->flush(mFd, inSyncFd, buffer, videoOverlay, scaleClient);
}

std::optional<std::vector<uint8_t>> DrmClient::getEdid(uint32_t displayId) {
    AutoReadLock lock(mDisplaysMutex);
    if (displayId >= mDisplays.size()) {
        return std::nullopt;
    }
    return mDisplays[displayId]->getEdid();
}

}  // namespace aidl::android::hardware::graphics::composer3::impl
""")

# 6. ClientFrameComposer.h & ClientFrameComposer.cpp: st_ino FB cache + VDP V0 video underlay offload
(root / "ClientFrameComposer.h").write_text("""\
#ifndef ANDROID_HWC_CLIENTFRAMECOMPOSER_H
#define ANDROID_HWC_CLIENTFRAMECOMPOSER_H

#include <deque>
#include <optional>
#include <unordered_map>

#include "Common.h"
#include "Display.h"
#include "DrmClient.h"
#include "FrameComposer.h"
#include "Gralloc.h"
#include "Layer.h"

namespace aidl::android::hardware::graphics::composer3::impl {

class ClientFrameComposer : public FrameComposer {
   public:
    ClientFrameComposer() = default;

    ClientFrameComposer(const ClientFrameComposer&) = delete;
    ClientFrameComposer& operator=(const ClientFrameComposer&) = delete;
    ClientFrameComposer(ClientFrameComposer&&) = delete;
    ClientFrameComposer& operator=(ClientFrameComposer&&) = delete;

    HWC3::Error init() override;
    HWC3::Error registerOnHotplugCallback(const HotplugCallback& cb) override;
    HWC3::Error unregisterOnHotplugCallback() override;
    HWC3::Error onDisplayCreate(Display* display) override;
    HWC3::Error onDisplayDestroy(Display* display) override;
    HWC3::Error onDisplayClientTargetSet(Display* display) override;
    HWC3::Error onActiveConfigChange(Display* display) override;

    HWC3::Error validateDisplay(Display* display, DisplayChanges* outChanges) override;
    HWC3::Error presentDisplay(
        Display* display, ::android::base::unique_fd* outDisplayFence,
        std::unordered_map<int64_t, ::android::base::unique_fd>* outLayerFences) override;

    const DrmClient* getDrmPresenter() const override { return &mDrmClient; }

   private:
    struct CachedFbEntry {
        uint64_t dev = 0;
        uint64_t ino = 0;
        uint32_t width = 0;
        uint32_t height = 0;
        uint32_t format = 0;
        uint32_t stride0 = 0;
        uint32_t offset0 = 0;
        std::shared_ptr<DrmBuffer> drmBuffer;
    };

    struct StagedVideoPlan {
        int64_t layerId = -1;
        bool fullscreenVideoOnly = false;
        int32_t srcX = 0;
        int32_t srcY = 0;
        int32_t srcW = 0;
        int32_t srcH = 0;
        int32_t dstX = 0;
        int32_t dstY = 0;
        int32_t dstW = 0;
        int32_t dstH = 0;
    };

    struct DisplayInfo {
        std::shared_ptr<DrmBuffer> clientTargetDrmBuffer;
        std::deque<CachedFbEntry> fbCache;
        std::optional<StagedVideoPlan> videoPlan;
        bool scaleClient = false;
    };

    std::shared_ptr<DrmBuffer> getOrCreateDrmBuffer(DisplayInfo& info,
                                                    const native_handle_t* handle);
    bool canOffloadVideoLayer(DisplayInfo& info, uint32_t dispW, uint32_t dispH,
                              Layer* layer, StagedVideoPlan* outPlan);

    std::unordered_map<int64_t, DisplayInfo> mDisplayInfos;
    DrmClient mDrmClient;
};

}  // namespace aidl::android::hardware::graphics::composer3::impl

#endif
""")

(root / "ClientFrameComposer.cpp").write_text("""\
#include "ClientFrameComposer.h"

#include <android-base/properties.h>
#include <hardware/gralloc.h>
#include <cros_gralloc_handle.h>
#include <drm_fourcc.h>
#include <sync/sync.h>
#include <sys/stat.h>
#include <unistd.h>

#include "Display.h"
#include "Layer.h"

namespace aidl::android::hardware::graphics::composer3::impl {
namespace {
constexpr size_t kMaxCachedFramebuffers = 24;
constexpr uint32_t kCrosGrallocMagic = 0xABCDDCBAU;
}  // namespace

HWC3::Error ClientFrameComposer::init() {
    HWC3::Error error = mDrmClient.init();
    if (error != HWC3::Error::None) {
        ALOGE("%s: failed to initialize DrmClient", __FUNCTION__);
        return error;
    }
    return HWC3::Error::None;
}

HWC3::Error ClientFrameComposer::registerOnHotplugCallback(const HotplugCallback& cb) {
    return mDrmClient.registerOnHotplugCallback(cb);
}

HWC3::Error ClientFrameComposer::unregisterOnHotplugCallback() {
    return mDrmClient.unregisterOnHotplugCallback();
}

HWC3::Error ClientFrameComposer::onDisplayCreate(Display* display) {
    mDisplayInfos.emplace(display->getId(), DisplayInfo{});
    return onActiveConfigChange(display);
}

HWC3::Error ClientFrameComposer::onDisplayDestroy(Display* display) {
    auto it = mDisplayInfos.find(display->getId());
    if (it == mDisplayInfos.end()) {
        return HWC3::Error::BadDisplay;
    }
    mDisplayInfos.erase(it);
    return HWC3::Error::None;
}

std::shared_ptr<DrmBuffer> ClientFrameComposer::getOrCreateDrmBuffer(
    DisplayInfo& info, const native_handle_t* handle) {
    const auto* crosHandle = reinterpret_cast<const cros_gralloc_handle*>(handle);
    if (crosHandle == nullptr || crosHandle->magic != kCrosGrallocMagic ||
        crosHandle->num_planes < 1 || crosHandle->fds[0] < 0) {
        return nullptr;
    }

    struct stat st = {};
    const bool haveInode = (fstat(crosHandle->fds[0], &st) == 0 && st.st_ino != 0);
    if (haveInode) {
        for (auto it = info.fbCache.begin(); it != info.fbCache.end(); ++it) {
            if (it->dev == static_cast<uint64_t>(st.st_dev) &&
                it->ino == static_cast<uint64_t>(st.st_ino) &&
                it->width == crosHandle->width &&
                it->height == crosHandle->height &&
                it->format == crosHandle->format &&
                it->stride0 == crosHandle->strides[0] &&
                it->offset0 == crosHandle->offsets[0]) {
                auto buf = it->drmBuffer;
                CachedFbEntry entry = std::move(*it);
                info.fbCache.erase(it);
                info.fbCache.push_front(std::move(entry));
                return buf;
            }
        }
    }

    auto [err, drmBuffer] = mDrmClient.create(handle);
    if (err != HWC3::Error::None || !drmBuffer) {
        return nullptr;
    }

    if (haveInode) {
        while (info.fbCache.size() >= kMaxCachedFramebuffers) {
            info.fbCache.pop_back();
        }
        info.fbCache.push_front(CachedFbEntry{
            .dev = static_cast<uint64_t>(st.st_dev),
            .ino = static_cast<uint64_t>(st.st_ino),
            .width = crosHandle->width,
            .height = crosHandle->height,
            .format = crosHandle->format,
            .stride0 = crosHandle->strides[0],
            .offset0 = crosHandle->offsets[0],
            .drmBuffer = drmBuffer,
        });
    }
    return drmBuffer;
}

HWC3::Error ClientFrameComposer::onDisplayClientTargetSet(Display* display) {
    const auto displayId = display->getId();
    auto it = mDisplayInfos.find(displayId);
    if (it == mDisplayInfos.end()) {
        return HWC3::Error::BadDisplay;
    }
    const native_handle_t* buf = display->getClientTarget().getBuffer();
    if (buf == nullptr) {
        it->second.clientTargetDrmBuffer.reset();
        return HWC3::Error::None;
    }
    if (it->second.scaleClient && !DrmClient::isLinearNonsecureRgb(buf)) {
        it->second.clientTargetDrmBuffer.reset();
        return HWC3::Error::BadParameter;
    }
    auto drmBuffer = getOrCreateDrmBuffer(it->second, buf);
    if (!drmBuffer) {
        it->second.clientTargetDrmBuffer.reset();
        ALOGE("%s: display:%" PRId64 " failed to import client target buffer",
              __FUNCTION__, displayId);
        return HWC3::Error::NoResources;
    }
    it->second.clientTargetDrmBuffer = std::move(drmBuffer);
    return HWC3::Error::None;
}

HWC3::Error ClientFrameComposer::onActiveConfigChange(Display* display) {
    auto it = mDisplayInfos.find(display->getId());
    if (it == mDisplayInfos.end()) return HWC3::Error::BadDisplay;
    int32_t config = 0;
    const auto error = display->getActiveConfig(&config);
    if (error != HWC3::Error::None) return error;
    const bool scale = display->getId() == 0 && config == kCt1105ScaledConfig;
    if (scale && !mDrmClient.supportsScaledClient(0)) return HWC3::Error::BadConfig;
    if (scale != it->second.scaleClient) {
        it->second.clientTargetDrmBuffer.reset();
        it->second.videoPlan.reset();
        it->second.scaleClient = scale;
    }
    return HWC3::Error::None;
}

bool ClientFrameComposer::canOffloadVideoLayer(DisplayInfo& info,
                                               uint32_t dispW, uint32_t dispH,
                                               Layer* layer,
                                               StagedVideoPlan* outPlan) {
    if (!layer || info.rejectedVideoLayerId == layer->getId()) {
        return false;
    }
    const auto comp = layer->getCompositionType();
    if (comp == Composition::SOLID_COLOR || comp == Composition::SIDEBAND ||
        comp == Composition::CURSOR) {
        return false;
    }
    if (layer->getTransform() != common::Transform::NONE) {
        return false;
    }
    if (layer->hasLuts() || layer->getColorTransform().has_value() ||
        layer->getPlaneAlpha() < 0.99f) {
        return false;
    }

    const native_handle_t* rawBuf = layer->getBuffer().getBuffer();
    const auto* crosHandle = reinterpret_cast<const cros_gralloc_handle*>(rawBuf);
    if (crosHandle == nullptr || crosHandle->magic != kCrosGrallocMagic) {
        return false;
    }
    if (crosHandle->format != DRM_FORMAT_NV12 && crosHandle->format != DRM_FORMAT_NV21) {
        return false;
    }
    if ((crosHandle->usage & GRALLOC_USAGE_PROTECTED) || crosHandle->tiling != 0 ||
        crosHandle->format_modifier != DRM_FORMAT_MOD_LINEAR || crosHandle->num_planes != 2 ||
        (crosHandle->strides[0] % 16) != 0 || (crosHandle->strides[1] % 16) != 0 ||
        (crosHandle->offsets[0] & 0xfU) != 0 || (crosHandle->offsets[1] & 0xfU) != 0) {
        return false;
    }

    const common::Rect src = layer->getSourceCropInt();
    const common::Rect dst = layer->getDisplayFrame();
    const int32_t srcX = src.left & ~1;
    const int32_t srcY = src.top & ~1;
    const int32_t srcRight = std::min<int32_t>(src.right, static_cast<int32_t>(crosHandle->width));
    const int32_t srcBottom = std::min<int32_t>(src.bottom, static_cast<int32_t>(crosHandle->height));
    const int32_t srcW = (srcRight - srcX) & ~1;
    const int32_t srcH = (srcBottom - srcY) & ~1;

    if (srcX < 0 || srcY < 0 || srcW < 64 || srcH < 64) {
        return false;
    }

    const int32_t dstX = dst.left;
    const int32_t dstY = dst.top;
    const int32_t dstW = (dst.right - dst.left) & ~1;
    const int32_t dstH = (dst.bottom - dst.top) & ~1;

    if (dstX < 0 || dstY < 0 || dstW < 64 || dstH < 64 ||
        dstX + dstW > static_cast<int32_t>(dispW) ||
        dstY + dstH > static_cast<int32_t>(dispH)) {
        return false;
    }

    // Hi3798CV200 VDP V0 ZME hardware scaling bounds: 1/8x .. 8x
    if (dstW * 8 < srcW || srcW * 8 < dstW || dstH * 8 < srcH || srcH * 8 < dstH) {
        return false;
    }

    // Verify CMA DMA-BUF importability into hisi-vdp before accepting DEVICE composition
    if (!getOrCreateDrmBuffer(info, rawBuf)) {
        return false;
    }

    outPlan->layerId = layer->getId();
    outPlan->srcX = srcX;
    outPlan->srcY = srcY;
    outPlan->srcW = srcW;
    outPlan->srcH = srcH;
    outPlan->dstX = dstX;
    outPlan->dstY = dstY;
    outPlan->dstW = dstW;
    outPlan->dstH = dstH;
    return true;
}

HWC3::Error ClientFrameComposer::validateDisplay(Display* display, DisplayChanges* outChanges) {
    const auto displayId = display->getId();
    auto it = mDisplayInfos.find(displayId);
    if (it == mDisplayInfos.end()) {
        return HWC3::Error::BadDisplay;
    }
    DisplayInfo& displayInfo = it->second;
    displayInfo.videoPlan.reset();

    const std::vector<Layer*>& layers = display->getOrderedLayers();
    uint32_t dispW = 1920, dispH = 1080;
    mDrmClient.getDisplaySize(static_cast<uint32_t>(displayId), &dispW, &dispH);

    const bool allowOverlay =
        !displayInfo.scaleClient && mDrmClient.hasVideoOverlay(static_cast<uint32_t>(displayId)) &&
        ::android::base::GetBoolProperty("persist.ct1105.vdp.overlay", false);

    StagedVideoPlan plan;
    if (allowOverlay && !layers.empty() &&
        canOffloadVideoLayer(displayInfo, dispW, dispH, layers[0], &plan)) {
        plan.fullscreenVideoOnly = (layers.size() == 1);
        displayInfo.videoPlan = plan;
    }

    for (size_t idx = 0; idx < layers.size(); ++idx) {
        Layer* layer = layers[idx];
        const auto layerId = layer->getId();
        const auto comp = layer->getCompositionType();
        if (idx == 0 && displayInfo.videoPlan.has_value() &&
            displayInfo.videoPlan->layerId == layerId) {
            if (comp != Composition::DEVICE) {
                outChanges->addLayerCompositionChange(displayId, layerId, Composition::DEVICE);
            }
            continue;
        }
        if (comp != Composition::CLIENT) {
            outChanges->addLayerCompositionChange(displayId, layerId, Composition::CLIENT);
        }
    }

    return HWC3::Error::None;
}

HWC3::Error ClientFrameComposer::presentDisplay(
    Display* display, ::android::base::unique_fd* outDisplayFence,
    std::unordered_map<int64_t, ::android::base::unique_fd>* outLayerFences) {
    const auto displayId = display->getId();
    auto displayInfoIt = mDisplayInfos.find(displayId);
    if (displayInfoIt == mDisplayInfos.end()) {
        return HWC3::Error::BadDisplay;
    }
    DisplayInfo& displayInfo = displayInfoIt->second;

    DrmVideoOverlay videoOverlay;
    const DrmVideoOverlay* videoPtr = nullptr;
    ::android::base::unique_fd videoWaitFence;
    int64_t videoLayerId = -1;

    if (displayInfo.videoPlan.has_value()) {
        const StagedVideoPlan& plan = *displayInfo.videoPlan;
        Layer* videoLayer = display->getLayer(plan.layerId);
        if (videoLayer != nullptr) {
            const native_handle_t* rawBuf = videoLayer->getBuffer().getBuffer();
            auto videoDrmBuf = getOrCreateDrmBuffer(displayInfo, rawBuf);
            if (videoDrmBuf != nullptr) {
                videoWaitFence = videoLayer->getBuffer().getFence();
                videoOverlay.buffer = std::move(videoDrmBuf);
                videoOverlay.waitSyncFd = ::android::base::borrowed_fd(videoWaitFence.get());
                videoOverlay.srcX = plan.srcX;
                videoOverlay.srcY = plan.srcY;
                videoOverlay.srcW = plan.srcW;
                videoOverlay.srcH = plan.srcH;
                videoOverlay.dstX = plan.dstX;
                videoOverlay.dstY = plan.dstY;
                videoOverlay.dstW = plan.dstW;
                videoOverlay.dstH = plan.dstH;
                videoPtr = &videoOverlay;
                videoLayerId = plan.layerId;
            }
        }
    }

    const bool needPrimary =
        !(videoPtr != nullptr && displayInfo.videoPlan.has_value() &&
          displayInfo.videoPlan->fullscreenVideoOnly);

    std::shared_ptr<DrmBuffer> primaryBuf =
        needPrimary ? displayInfo.clientTargetDrmBuffer : nullptr;
    ::android::base::unique_fd primaryFence;
    if (needPrimary) {
        if (!primaryBuf) {
            if (videoPtr == nullptr) {
                ALOGW("%s: display:%" PRId64 " no client target set yet", __FUNCTION__, displayId);
                return HWC3::Error::None;
            }
        } else {
            primaryFence = display->getClientTarget().getFence();
        }
    }

    auto [flushError, flushCompleteFence] = mDrmClient.flushToDisplay(
        static_cast<uint32_t>(displayId), primaryBuf,
        ::android::base::borrowed_fd(primaryFence.get()), videoPtr, displayInfo.scaleClient);
    if (flushError != HWC3::Error::None && videoPtr != nullptr) {
        // The client target omits the DEVICE layer and may only contain transparent UI.
        // Keep the current scanout until SF redraws the whole video into a client frame.
        ALOGW("%s: V0 commit failed, revalidate with client composition", __FUNCTION__);
        displayInfo.rejectedVideoLayerId = videoLayerId;
        displayInfo.videoPlan.reset();
        displayInfo.directPrimaryLayerId.reset();
        displayInfo.directPrimaryBackdropId.reset();
        displayInfo.layerFbCache.clear();
        displayInfo.primaryFbCache.clear();
        displayInfo.cachedLayerId = -1;
        displayInfo.cachedPrimaryLayerId = -1;
        return HWC3::Error::NotValidated;
    }
    if (flushError != HWC3::Error::None && directPrimaryLayerId >= 0) {
        ALOGW("%s: G0 direct commit failed, revalidate with client composition", __FUNCTION__);
        displayInfo.rejectedPrimaryLayerId = directPrimaryLayerId;
        displayInfo.directPrimaryLayerId.reset();
        displayInfo.directPrimaryBackdropId.reset();
        displayInfo.primaryFbCache.clear();
        displayInfo.cachedPrimaryLayerId = -1;
        return HWC3::Error::NotValidated;
    }

    if (videoLayerId >= 0 && outLayerFences != nullptr && flushCompleteFence.get() >= 0) {
        int dupFd = dup(flushCompleteFence.get());
        if (dupFd >= 0) {
            (*outLayerFences)[videoLayerId] = ::android::base::unique_fd(dupFd);
        }
    }

    *outDisplayFence = std::move(flushCompleteFence);
    return flushError;
}

}  // namespace aidl::android::hardware::graphics::composer3::impl
""")
PY

cp "$W_PERSIST/src/egl-client"/{EglClientBlit.h,EglClientBlit.cpp} "$T/src/hwc3/"
patch -d "$T/src/hwc3" -p1 < "$W_PERSIST/src/egl-client/egl-scaled-client.patch"

# 7. Pipeline turbo: non-blocking VBlank-pipelined atomic page-flips, single-layer zero-copy G0
#    DEVICE scanout for fullscreen RGB apps, and hardware drmWaitVBlank phase lock on hisi-vdp.
python3 - "$T/src/hwc3" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])

# HWC receives an explicit identity when Android turns a display or layer
# transform off. Keep the optional empty so direct scanout can resume.
identity_reset = """
    constexpr std::array<float, 16> identity = {
        1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1
    };
    if (*mColorTransform == identity) {
        mColorTransform.reset();
    }"""
for name, assignment in (
    ("Display.cpp", "std::copy_n(transformMatrix.data(), colorTransform.size(), colorTransform.begin());"),
    ("Layer.cpp", "std::copy_n(colorTransform.data(), 16, mColorTransform->data());"),
):
    path = root / name
    code = path.read_text()
    assert code.count(assignment) == 1, f"{name}: color transform setter changed"
    path.write_text(code.replace(assignment, assignment + identity_reset, 1))

# 7a. DrmAtomicRequest: non-blocking page-flips (no ALLOW_MODESET stall on 60 Hz frame flips)
(root / "DrmAtomicRequest.h").write_text("""\
#pragma once

#include <android-base/logging.h>
#include <android-base/unique_fd.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#include <cstdint>
#include <memory>
#include <string>
#include <unordered_map>

#include "Common.h"
#include "DrmMode.h"
#include "DrmProperty.h"

namespace aidl::android::hardware::graphics::composer3::impl {

class DrmAtomicRequest {
   public:
    static std::unique_ptr<DrmAtomicRequest> create();
    ~DrmAtomicRequest();

    bool Set(uint32_t objectId, const DrmProperty& prop, uint64_t value);

    bool Test(::android::base::borrowed_fd drmFd) const {
        return drmModeAtomicCommit(drmFd.get(), mRequest, DRM_MODE_ATOMIC_TEST_ONLY, nullptr) == 0;
    }

    bool Commit(::android::base::borrowed_fd drmFd);

   private:
    DrmAtomicRequest(drmModeAtomicReqPtr request) : mRequest(request) {}

    drmModeAtomicReqPtr mRequest;
    bool mModeset = false;
    bool mHasOutFence = false;
    int* mOutFencePtr = nullptr;
};

}  // namespace aidl::android::hardware::graphics::composer3::impl
""")

(root / "DrmAtomicRequest.cpp").write_text("""\
#include "DrmAtomicRequest.h"

#include <android-base/properties.h>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <mutex>
#include <sync/sync.h>
#include <unistd.h>

namespace aidl::android::hardware::graphics::composer3::impl {
namespace {
std::mutex gFlipFenceMutex;
int gLastFlipOutFenceFd = -1;
}  // namespace

std::unique_ptr<DrmAtomicRequest> DrmAtomicRequest::create() {
    drmModeAtomicReqPtr request = drmModeAtomicAlloc();
    if (!request) {
        return nullptr;
    }
    return std::unique_ptr<DrmAtomicRequest>(new DrmAtomicRequest(request));
}

DrmAtomicRequest::~DrmAtomicRequest() {
    if (mRequest) {
        drmModeAtomicFree(mRequest);
    }
}

bool DrmAtomicRequest::Set(uint32_t objectId, const DrmProperty& prop, uint64_t value) {
    const std::string& name = prop.getName();
    if (name == "ACTIVE" || name == "MODE_ID") {
        mModeset = true;
    } else if (name == "OUT_FENCE_PTR") {
        mHasOutFence = true;
        mOutFencePtr = reinterpret_cast<int*>(static_cast<uintptr_t>(value));
    }
    int ret = drmModeAtomicAddProperty(mRequest, objectId, prop.getId(), value);
    if (ret < 0) {
        ALOGE("%s: failed to set atomic request property %s to %" PRIu64 ": %s", __FUNCTION__,
              name.c_str(), value, strerror(errno));
        return false;
    }
    return true;
}

bool DrmAtomicRequest::Commit(::android::base::borrowed_fd drmFd) {
    if (mModeset) {
        int ret = drmModeAtomicCommit(drmFd.get(), mRequest, DRM_MODE_ATOMIC_ALLOW_MODESET, nullptr);
        if (ret) {
            ALOGE("%s:%d: modeset commit failed: %s", __FUNCTION__, __LINE__, strerror(errno));
            return false;
        }
        return true;
    }

    int ret = -1;
    const bool allowNonblock =
        mHasOutFence && ::android::base::GetBoolProperty("persist.ct1105.hwc.nonblock", true);
    if (allowNonblock) {
        ret = drmModeAtomicCommit(drmFd.get(), mRequest, DRM_MODE_ATOMIC_NONBLOCK, nullptr);
        if (ret != 0 && errno == EBUSY) {
            int waitFd = -1;
            {
                std::lock_guard<std::mutex> lock(gFlipFenceMutex);
                if (gLastFlipOutFenceFd >= 0) {
                    waitFd = fcntl(gLastFlipOutFenceFd, F_DUPFD_CLOEXEC, 0);
                }
            }
            if (waitFd >= 0) {
                (void)sync_wait(waitFd, 34);
                close(waitFd);
            }
            ret = drmModeAtomicCommit(drmFd.get(), mRequest, DRM_MODE_ATOMIC_NONBLOCK, nullptr);
        }
        if (ret != 0 && errno == EBUSY) {
            ret = drmModeAtomicCommit(drmFd.get(), mRequest, 0, nullptr);
        }
    } else {
        ret = drmModeAtomicCommit(drmFd.get(), mRequest, 0, nullptr);
    }

    if (ret) {
        ALOGE("%s:%d: atomic page-flip failed: %s", __FUNCTION__, __LINE__, strerror(errno));
        return false;
    }

    if (mOutFencePtr != nullptr && *mOutFencePtr >= 0) {
        int dupFence = fcntl(*mOutFencePtr, F_DUPFD_CLOEXEC, 0);
        if (dupFence >= 0) {
            std::lock_guard<std::mutex> lock(gFlipFenceMutex);
            if (gLastFlipOutFenceFd >= 0) {
                close(gLastFlipOutFenceFd);
            }
            gLastFlipOutFenceFd = dupFence;
        }
    }
    return true;
}

}  // namespace aidl::android::hardware::graphics::composer3::impl
""")

# 7b. ClientFrameComposer: direct zero-copy Composition::DEVICE scanout on VDP G0 for fullscreen single-layer RGB
#     (including RGB565) + Android 16 SurfaceView black SOLID_COLOR backdrop acceptance for VDP V0 NV12/NV21 underlay
#     + split bounded client/layer FB caches with immediate eviction on layer transitions (prevents CMA starvation).
cfc_h = root / "ClientFrameComposer.h"
hs = cfc_h.read_text()
old_plan = "        int64_t layerId = -1;\n        bool fullscreenVideoOnly = false;\n"
new_plan = "        int64_t layerId = -1;\n        int64_t backdropLayerId = -1;\n        bool fullscreenVideoOnly = false;\n"
assert old_plan in hs
hs = hs.replace(old_plan, new_plan, 1)
old_info = "        std::deque<CachedFbEntry> fbCache;\n        std::optional<StagedVideoPlan> videoPlan;\n"
new_info = (
    "        std::deque<CachedFbEntry> fbCache;\n"
    "        std::deque<CachedFbEntry> layerFbCache;\n"
    "        std::deque<CachedFbEntry> primaryFbCache;\n"
    "        int64_t cachedLayerId = -1;\n"
    "        int64_t cachedPrimaryLayerId = -1;\n"
    "        int64_t rejectedVideoLayerId = -1;\n"
    "        int64_t rejectedPrimaryLayerId = -1;\n"
    "        std::optional<StagedVideoPlan> videoPlan;\n"
    "        std::optional<int64_t> directPrimaryLayerId;\n"
    "        std::optional<int64_t> directPrimaryBackdropId;\n"
    "        std::shared_ptr<DrmBuffer> activeVideoClientBuf;\n"
    "        std::shared_ptr<DrmBuffer> pendingVideoClientBuf;\n"
    "        ::android::base::unique_fd pendingVideoClientFence;\n"
    "        int32_t lastVideoDstX = 0;\n"
    "        int32_t lastVideoDstY = 0;\n"
    "        int32_t lastVideoDstW = 0;\n"
    "        int32_t lastVideoDstH = 0;\n"
    "        bool hasLastVideoDst = false;\n"
)
assert old_info in hs
hs = hs.replace(old_info, new_info, 1)
old_decl = "    bool canOffloadVideoLayer(DisplayInfo& info, uint32_t dispW, uint32_t dispH,\n                              Layer* layer, StagedVideoPlan* outPlan);"
new_decl = (
    "    std::shared_ptr<DrmBuffer> getOrCreateCachedDrmBuffer(\n"
    "        std::deque<CachedFbEntry>& cache, size_t maxEntries, const native_handle_t* handle);\n"
    "    std::shared_ptr<DrmBuffer> getOrCreateLayerDrmBuffer(\n"
    "        DisplayInfo& info, int64_t layerId, const native_handle_t* handle);\n"
    "    std::shared_ptr<DrmBuffer> getOrCreatePrimaryLayerDrmBuffer(\n"
    "        DisplayInfo& info, int64_t layerId, const native_handle_t* handle);\n"
    + old_decl
    + "\n    bool canOffloadPrimaryLayer(DisplayInfo& info, Display* display, uint32_t dispW, uint32_t dispH,\n                                Layer* layer);"
)
assert old_decl in hs
hs = hs.replace(old_decl, new_decl, 1)
cfc_h.write_text(hs)

cfc_c = root / "ClientFrameComposer.cpp"
cs = cfc_c.read_text()
assert "constexpr size_t kMaxCachedFramebuffers = 24;\n" in cs
cs = cs.replace(
    "constexpr size_t kMaxCachedFramebuffers = 24;\n",
    "constexpr size_t kMaxCachedFramebuffers = 4;\nconstexpr size_t kMaxCachedLayerFramebuffers = 8;\nconstexpr size_t kMaxCachedPrimaryFramebuffers = 6;\n",
    1,
)

old_get_fb = """std::shared_ptr<DrmBuffer> ClientFrameComposer::getOrCreateDrmBuffer(
    DisplayInfo& info, const native_handle_t* handle) {
    const auto* crosHandle = reinterpret_cast<const cros_gralloc_handle*>(handle);
    if (crosHandle == nullptr || crosHandle->magic != kCrosGrallocMagic ||
        crosHandle->num_planes < 1 || crosHandle->fds[0] < 0) {
        return nullptr;
    }

    struct stat st = {};
    const bool haveInode = (fstat(crosHandle->fds[0], &st) == 0 && st.st_ino != 0);
    if (haveInode) {
        for (auto it = info.fbCache.begin(); it != info.fbCache.end(); ++it) {
            if (it->dev == static_cast<uint64_t>(st.st_dev) &&
                it->ino == static_cast<uint64_t>(st.st_ino) &&
                it->width == crosHandle->width &&
                it->height == crosHandle->height &&
                it->format == crosHandle->format &&
                it->stride0 == crosHandle->strides[0] &&
                it->offset0 == crosHandle->offsets[0]) {
                auto buf = it->drmBuffer;
                CachedFbEntry entry = std::move(*it);
                info.fbCache.erase(it);
                info.fbCache.push_front(std::move(entry));
                return buf;
            }
        }
    }

    auto [err, drmBuffer] = mDrmClient.create(handle);
    if (err != HWC3::Error::None || !drmBuffer) {
        return nullptr;
    }

    if (haveInode) {
        while (info.fbCache.size() >= kMaxCachedFramebuffers) {
            info.fbCache.pop_back();
        }
        info.fbCache.push_front(CachedFbEntry{
            .dev = static_cast<uint64_t>(st.st_dev),
            .ino = static_cast<uint64_t>(st.st_ino),
            .width = crosHandle->width,
            .height = crosHandle->height,
            .format = crosHandle->format,
            .stride0 = crosHandle->strides[0],
            .offset0 = crosHandle->offsets[0],
            .drmBuffer = drmBuffer,
        });
    }
    return drmBuffer;
}"""

new_get_fb = """std::shared_ptr<DrmBuffer> ClientFrameComposer::getOrCreateCachedDrmBuffer(
    std::deque<CachedFbEntry>& cache, size_t maxEntries, const native_handle_t* handle) {
    const auto* crosHandle = reinterpret_cast<const cros_gralloc_handle*>(handle);
    if (crosHandle == nullptr || crosHandle->magic != kCrosGrallocMagic ||
        crosHandle->num_planes < 1 || crosHandle->fds[0] < 0) {
        return nullptr;
    }

    struct stat st = {};
    const bool haveInode = (fstat(crosHandle->fds[0], &st) == 0 && st.st_ino != 0);
    if (haveInode) {
        for (auto it = cache.begin(); it != cache.end(); ++it) {
            if (it->dev == static_cast<uint64_t>(st.st_dev) &&
                it->ino == static_cast<uint64_t>(st.st_ino) &&
                it->width == crosHandle->width &&
                it->height == crosHandle->height &&
                it->format == crosHandle->format &&
                it->stride0 == crosHandle->strides[0] &&
                it->offset0 == crosHandle->offsets[0]) {
                auto buf = it->drmBuffer;
                CachedFbEntry entry = std::move(*it);
                cache.erase(it);
                cache.push_front(std::move(entry));
                return buf;
            }
        }
    }

    auto [err, drmBuffer] = mDrmClient.create(handle);
    if (err != HWC3::Error::None || !drmBuffer) {
        return nullptr;
    }

    if (haveInode && maxEntries > 0) {
        while (cache.size() >= maxEntries) {
            cache.pop_back();
        }
        cache.push_front(CachedFbEntry{
            .dev = static_cast<uint64_t>(st.st_dev),
            .ino = static_cast<uint64_t>(st.st_ino),
            .width = crosHandle->width,
            .height = crosHandle->height,
            .format = crosHandle->format,
            .stride0 = crosHandle->strides[0],
            .offset0 = crosHandle->offsets[0],
            .drmBuffer = drmBuffer,
        });
    }
    return drmBuffer;
}

std::shared_ptr<DrmBuffer> ClientFrameComposer::getOrCreateDrmBuffer(
    DisplayInfo& info, const native_handle_t* handle) {
    return getOrCreateCachedDrmBuffer(info.fbCache, kMaxCachedFramebuffers, handle);
}

// Some CT1105 panels wire the V0 chroma order opposite to the DRM format.
static uint32_t vdpVideoFormat(uint32_t format, bool swap) {
    if (!swap) return format;
    if (format == DRM_FORMAT_NV12) return DRM_FORMAT_NV21;
    if (format == DRM_FORMAT_NV21) return DRM_FORMAT_NV12;
    return format;
}

std::shared_ptr<DrmBuffer> ClientFrameComposer::getOrCreateLayerDrmBuffer(
    DisplayInfo& info, int64_t layerId, const native_handle_t* handle) {
    if (info.cachedLayerId != layerId) {
        info.layerFbCache.clear();
        info.cachedLayerId = layerId;
    }
    // Only change the KMS import. The decoder and GLES still see the original
    // FourCC. The framebuffer cache includes the effective format in its key.
    constexpr int words = (sizeof(cros_gralloc_handle) - sizeof(native_handle_t)) / sizeof(int);
    if (handle && handle->version == sizeof(native_handle_t) &&
        (handle->numFds == 2 || handle->numFds == 3) &&
        handle->numInts == words - handle->numFds) {
        const auto* raw = reinterpret_cast<const cros_gralloc_handle*>(handle);
        if (raw->magic == kCrosGrallocMagic && raw->num_planes == 2 &&
            !(raw->usage & GRALLOC_USAGE_PROTECTED) && !raw->tiling &&
            raw->format_modifier == DRM_FORMAT_MOD_LINEAR) {
            const auto format = vdpVideoFormat(raw->format,
                ::android::base::GetBoolProperty("persist.ct1105.vdp.swap_uv", false));
            if (format != raw->format) {
                cros_gralloc_handle view = *raw;
                view.format = format;
                return getOrCreateCachedDrmBuffer(info.layerFbCache, kMaxCachedLayerFramebuffers,
                                                   static_cast<const native_handle_t*>(&view));
            }
        }
    }
    return getOrCreateCachedDrmBuffer(info.layerFbCache, kMaxCachedLayerFramebuffers, handle);
}

std::shared_ptr<DrmBuffer> ClientFrameComposer::getOrCreatePrimaryLayerDrmBuffer(
    DisplayInfo& info, int64_t layerId, const native_handle_t* handle) {
    if (info.cachedPrimaryLayerId != layerId) {
        info.primaryFbCache.clear();
        info.cachedPrimaryLayerId = layerId;
    }
    return getOrCreateCachedDrmBuffer(info.primaryFbCache, kMaxCachedPrimaryFramebuffers, handle);
}"""
assert old_get_fb in cs, "getOrCreateDrmBuffer block mismatch"
cs = cs.replace(old_get_fb, new_get_fb, 1)

assert "        it->second.videoPlan.reset();\n" in cs
cs = cs.replace(
    "        it->second.videoPlan.reset();\n",
    "        it->second.videoPlan.reset();\n        it->second.directPrimaryLayerId.reset();\n        it->second.directPrimaryBackdropId.reset();\n        it->second.activeVideoClientBuf.reset();\n        it->second.pendingVideoClientBuf.reset();\n        it->second.pendingVideoClientFence.reset();\n        it->second.hasLastVideoDst = false;\n        it->second.layerFbCache.clear();\n        it->second.primaryFbCache.clear();\n        it->second.cachedLayerId = -1;\n        it->second.cachedPrimaryLayerId = -1;\n",
    1,
)

assert "    if (!getOrCreateDrmBuffer(info, rawBuf)) {\n" in cs
cs = cs.replace(
    "    if (!getOrCreateDrmBuffer(info, rawBuf)) {\n",
    "    if (!getOrCreateLayerDrmBuffer(info, layer->getId(), rawBuf)) {\n",
    1,
)

assert "            auto videoDrmBuf = getOrCreateDrmBuffer(displayInfo, rawBuf);\n" in cs
cs = cs.replace(
    "            auto videoDrmBuf = getOrCreateDrmBuffer(displayInfo, rawBuf);\n",
    "            auto videoDrmBuf = getOrCreateLayerDrmBuffer(displayInfo, plan.layerId, rawBuf);\n",
    1,
)

primary_helper = """\
namespace {
bool isDirectPrimaryRgbHandle(const native_handle_t* handle) {
    const auto* crosHandle = reinterpret_cast<const cros_gralloc_handle*>(handle);
    if (!crosHandle || crosHandle->magic != kCrosGrallocMagic) return false;
    const uint32_t format = crosHandle->format;
    return crosHandle->num_planes == 1 && crosHandle->offsets[0] == 0 &&
           crosHandle->tiling == 0 && crosHandle->format_modifier == DRM_FORMAT_MOD_LINEAR &&
           !(crosHandle->usage & GRALLOC_USAGE_PROTECTED) &&
           (format == DRM_FORMAT_ABGR8888 || format == DRM_FORMAT_XBGR8888 ||
            format == DRM_FORMAT_ARGB8888 || format == DRM_FORMAT_XRGB8888 ||
            format == DRM_FORMAT_RGB565);
}

bool isOpaqueBlackBackdropLayer(Layer* layer) {
    if (layer == nullptr || layer->getBuffer().getBuffer() != nullptr) {
        return false;
    }
    if (layer->getCompositionType() != Composition::SOLID_COLOR) {
        return false;
    }
    if (layer->hasLuts() || layer->getColorTransform().has_value()) {
        return false;
    }
    const Color c = layer->getColor();
    return c.r <= 0.02f && c.g <= 0.02f && c.b <= 0.02f &&
           (c.a * layer->getPlaneAlpha()) >= 0.98f;
}
}  // namespace

bool ClientFrameComposer::canOffloadPrimaryLayer(DisplayInfo& info,
                                                 Display* display,
                                                 uint32_t dispW, uint32_t dispH,
                                                 Layer* layer) {
    if (layer == nullptr || display == nullptr || info.rejectedPrimaryLayerId == layer->getId()) {
        return false;
    }
    if (info.scaleClient || info.eglScale || info.nativeRecovery || display->hasColorTransform()) {
        return false;
    }
    if (!::android::base::GetBoolProperty("persist.ct1105.hwc.direct_rgb", true)) {
        return false;
    }
    const auto comp = layer->getCompositionType();
    if (comp != Composition::DEVICE && comp != Composition::CLIENT && comp != Composition::INVALID) {
        return false;
    }
    if (layer->getTransform() != common::Transform::NONE) {
        return false;
    }
    if (layer->hasLuts() || layer->getColorTransform().has_value() ||
        layer->getPlaneAlpha() < 0.999f) {
        return false;
    }
    const auto blend = layer->getBlendMode();
    if (blend != common::BlendMode::NONE && blend != common::BlendMode::PREMULTIPLIED) {
        return false;
    }
    const common::Rect src = layer->getSourceCropInt();
    const common::Rect dst = layer->getDisplayFrame();
    if (src.left != 0 || src.top != 0 ||
        src.right != static_cast<int32_t>(dispW) || src.bottom != static_cast<int32_t>(dispH) ||
        dst.left != 0 || dst.top != 0 ||
        dst.right != static_cast<int32_t>(dispW) || dst.bottom != static_cast<int32_t>(dispH)) {
        return false;
    }
    const native_handle_t* rawBuf = layer->getBuffer().getBuffer();
    if (!isDirectPrimaryRgbHandle(rawBuf)) {
        return false;
    }
    const auto* crosHandle = reinterpret_cast<const cros_gralloc_handle*>(rawBuf);
    if (crosHandle == nullptr || crosHandle->width != dispW || crosHandle->height != dispH ||
        (crosHandle->strides[0] % 16) != 0) {
        return false;
    }
    return getOrCreatePrimaryLayerDrmBuffer(info, layer->getId(), rawBuf) != nullptr;
}

"""
assert "HWC3::Error ClientFrameComposer::validateDisplay(" in cs
cs = cs.replace(
    "HWC3::Error ClientFrameComposer::validateDisplay(",
    primary_helper + "HWC3::Error ClientFrameComposer::validateDisplay(",
    1,
)

old_val = """    DisplayInfo& displayInfo = it->second;
    displayInfo.videoPlan.reset();

    const std::vector<Layer*>& layers = display->getOrderedLayers();
    uint32_t dispW = 1920, dispH = 1080;
    mDrmClient.getDisplaySize(static_cast<uint32_t>(displayId), &dispW, &dispH);

    const bool allowOverlay =
        !displayInfo.scaleClient && mDrmClient.hasVideoOverlay(static_cast<uint32_t>(displayId)) &&
        ::android::base::GetBoolProperty("persist.ct1105.vdp.overlay", false);

    StagedVideoPlan plan;
    if (allowOverlay && !layers.empty() &&
        canOffloadVideoLayer(displayInfo, dispW, dispH, layers[0], &plan)) {
        plan.fullscreenVideoOnly = (layers.size() == 1);
        displayInfo.videoPlan = plan;
    }

    for (size_t idx = 0; idx < layers.size(); ++idx) {
        Layer* layer = layers[idx];
        const auto layerId = layer->getId();
        const auto comp = layer->getCompositionType();
        if (idx == 0 && displayInfo.videoPlan.has_value() &&
            displayInfo.videoPlan->layerId == layerId) {
            if (comp != Composition::DEVICE) {
                outChanges->addLayerCompositionChange(displayId, layerId, Composition::DEVICE);
            }
            continue;
        }
        if (comp != Composition::CLIENT) {
            outChanges->addLayerCompositionChange(displayId, layerId, Composition::CLIENT);
        }
    }"""

new_val = """    DisplayInfo& displayInfo = it->second;
    displayInfo.videoPlan.reset();
    displayInfo.directPrimaryLayerId.reset();
    displayInfo.directPrimaryBackdropId.reset();

    const std::vector<Layer*>& layers = display->getOrderedLayers();
    uint32_t dispW = 1920, dispH = 1080;
    mDrmClient.getDisplaySize(static_cast<uint32_t>(displayId), &dispW, &dispH);

    const bool allowOverlay =
        !displayInfo.scaleClient && !displayInfo.eglScale && !displayInfo.nativeRecovery &&
        !display->hasColorTransform() &&
        mDrmClient.hasVideoOverlay(static_cast<uint32_t>(displayId)) &&
        ::android::base::GetBoolProperty("persist.ct1105.vdp.overlay", false);

    StagedVideoPlan plan;
    size_t videoIdx = 0;
    if (allowOverlay && !layers.empty() &&
        canOffloadVideoLayer(displayInfo, dispW, dispH, layers[0], &plan)) {
        plan.backdropLayerId = -1;
        plan.fullscreenVideoOnly = (layers.size() == 1);
        displayInfo.videoPlan = plan;
        videoIdx = 0;
    } else if (allowOverlay && layers.size() >= 2 &&
               isOpaqueBlackBackdropLayer(layers[0]) &&
               canOffloadVideoLayer(displayInfo, dispW, dispH, layers[1], &plan)) {
        plan.backdropLayerId = layers[0]->getId();
        plan.fullscreenVideoOnly = (layers.size() == 2);
        displayInfo.videoPlan = plan;
        videoIdx = 1;
    }

    if (displayInfo.videoPlan.has_value()) {
        if (layers.size() == videoIdx + 2) {
            Layer* topUi = layers[videoIdx + 1];
            const auto* topHandle =
                topUi ? reinterpret_cast<const cros_gralloc_handle*>(topUi->getBuffer().getBuffer())
                      : nullptr;
            if (topUi != nullptr &&
                topUi->getBlendMode() == common::BlendMode::PREMULTIPLIED &&
                topHandle != nullptr && topHandle->magic == kCrosGrallocMagic &&
                (topHandle->format == DRM_FORMAT_ABGR8888 ||
                 topHandle->format == DRM_FORMAT_ARGB8888) &&
                canOffloadPrimaryLayer(displayInfo, display, dispW, dispH, topUi)) {
                displayInfo.directPrimaryLayerId = topUi->getId();
                displayInfo.videoPlan->fullscreenVideoOnly = false;
            }
        }
    } else if (layers.size() == 1 &&
               canOffloadPrimaryLayer(displayInfo, display, dispW, dispH, layers[0])) {
        displayInfo.directPrimaryLayerId = layers[0]->getId();
    } else if (layers.size() == 2 && isOpaqueBlackBackdropLayer(layers[0]) &&
               canOffloadPrimaryLayer(displayInfo, display, dispW, dispH, layers[1])) {
        displayInfo.directPrimaryBackdropId = layers[0]->getId();
        displayInfo.directPrimaryLayerId = layers[1]->getId();
    }

    const int64_t activeVideoLayerId =
        displayInfo.videoPlan.has_value() ? displayInfo.videoPlan->layerId : -1;
    const int64_t activePrimaryLayerId =
        displayInfo.directPrimaryLayerId.has_value() ? *displayInfo.directPrimaryLayerId : -1;
    if (activeVideoLayerId != displayInfo.cachedLayerId ||
        activePrimaryLayerId != displayInfo.cachedPrimaryLayerId) {
        if (displayInfo.videoPlan.has_value() || allowOverlay) {
            ALOGI("VDP scanout: video=%d directRGB=%d layers=%zu",
                  displayInfo.videoPlan.has_value(), displayInfo.directPrimaryLayerId.has_value(),
                  layers.size());
        }
        if (activeVideoLayerId != displayInfo.cachedLayerId) {
            displayInfo.layerFbCache.clear();
            displayInfo.cachedLayerId = activeVideoLayerId;
        }
        if (activePrimaryLayerId != displayInfo.cachedPrimaryLayerId) {
            displayInfo.primaryFbCache.clear();
            displayInfo.cachedPrimaryLayerId = activePrimaryLayerId;
        }
    }

    for (size_t idx = 0; idx < layers.size(); ++idx) {
        Layer* layer = layers[idx];
        const auto layerId = layer->getId();
        const auto comp = layer->getCompositionType();
        const bool isBackdrop =
            (displayInfo.videoPlan.has_value() &&
             displayInfo.videoPlan->backdropLayerId == layerId) ||
            (displayInfo.directPrimaryBackdropId.has_value() &&
             *displayInfo.directPrimaryBackdropId == layerId);
        if (isBackdrop) {
            continue;
        }
        const bool isDeviceBuffer =
            (displayInfo.videoPlan.has_value() &&
             displayInfo.videoPlan->layerId == layerId) ||
            (displayInfo.directPrimaryLayerId.has_value() &&
             *displayInfo.directPrimaryLayerId == layerId);
        if (isDeviceBuffer) {
            if (comp != Composition::DEVICE) {
                outChanges->addLayerCompositionChange(displayId, layerId, Composition::DEVICE);
            }
            continue;
        }
        if (comp != Composition::CLIENT) {
            outChanges->addLayerCompositionChange(displayId, layerId, Composition::CLIENT);
        }
    }"""
assert old_val in cs, "validateDisplay block mismatch"
cs = cs.replace(old_val, new_val, 1)

old_pres = """    std::shared_ptr<DrmBuffer> primaryBuf =
        needPrimary ? displayInfo.clientTargetDrmBuffer : nullptr;
    ::android::base::unique_fd primaryFence;
    if (needPrimary) {
        if (!primaryBuf) {
            if (videoPtr == nullptr) {
                ALOGW("%s: display:%" PRId64 " no client target set yet", __FUNCTION__, displayId);
                return displayInfo.nativeRecovery ? HWC3::Error::NotValidated : HWC3::Error::None;
            }
        } else {
            primaryFence = display->getClientTarget().getFence();
        }
    }"""

new_pres = """    if (videoPtr == nullptr && displayInfo.videoPlan.has_value()) {
        displayInfo.videoPlan.reset();
        displayInfo.layerFbCache.clear();
        displayInfo.cachedLayerId = -1;
        return HWC3::Error::NotValidated;
    }

    int64_t directPrimaryLayerId = -1;
    std::shared_ptr<DrmBuffer> primaryBuf;
    ::android::base::unique_fd primaryFence;
    if (needPrimary && displayInfo.directPrimaryLayerId.has_value()) {
        Layer* directLayer = display->getLayer(*displayInfo.directPrimaryLayerId);
        const native_handle_t* rawBuf =
            directLayer != nullptr ? directLayer->getBuffer().getBuffer() : nullptr;
        if (rawBuf == nullptr || !isDirectPrimaryRgbHandle(rawBuf)) {
            displayInfo.directPrimaryLayerId.reset();
            displayInfo.directPrimaryBackdropId.reset();
            displayInfo.primaryFbCache.clear();
            displayInfo.cachedPrimaryLayerId = -1;
            return HWC3::Error::NotValidated;
        }
        primaryBuf = getOrCreatePrimaryLayerDrmBuffer(
            displayInfo, *displayInfo.directPrimaryLayerId, rawBuf);
        if (!primaryBuf) {
            displayInfo.directPrimaryLayerId.reset();
            displayInfo.directPrimaryBackdropId.reset();
            displayInfo.primaryFbCache.clear();
            displayInfo.cachedPrimaryLayerId = -1;
            return HWC3::Error::NotValidated;
        }
        primaryFence = directLayer->getBuffer().getFence();
        directPrimaryLayerId = *displayInfo.directPrimaryLayerId;
    } else if (needPrimary) {
        primaryBuf = displayInfo.clientTargetDrmBuffer;
        if (!primaryBuf) {
            if (videoPtr == nullptr) {
                ALOGW("%s: display:%" PRId64 " no client target set yet", __FUNCTION__, displayId);
                return displayInfo.nativeRecovery ? HWC3::Error::NotValidated : HWC3::Error::None;
            }
        } else {
            primaryFence = display->getClientTarget().getFence();
        }
    }

    const auto resetVideoClientPipeline = [&displayInfo]() {
        displayInfo.activeVideoClientBuf.reset();
        displayInfo.pendingVideoClientBuf.reset();
        displayInfo.pendingVideoClientFence.reset();
        displayInfo.hasLastVideoDst = false;
    };
    if (videoPtr == nullptr || !needPrimary || directPrimaryLayerId >= 0 || !primaryBuf ||
        !::android::base::GetBoolProperty("persist.ct1105.hwc.decouple_ui_fence", true)) {
        resetVideoClientPipeline();
    } else {
        const bool sameVideoDst =
            displayInfo.hasLastVideoDst &&
            displayInfo.lastVideoDstX == videoOverlay.dstX &&
            displayInfo.lastVideoDstY == videoOverlay.dstY &&
            displayInfo.lastVideoDstW == videoOverlay.dstW &&
            displayInfo.lastVideoDstH == videoOverlay.dstH;
        displayInfo.lastVideoDstX = videoOverlay.dstX;
        displayInfo.lastVideoDstY = videoOverlay.dstY;
        displayInfo.lastVideoDstW = videoOverlay.dstW;
        displayInfo.lastVideoDstH = videoOverlay.dstH;
        displayInfo.hasLastVideoDst = true;

        const bool incomingReady =
            (primaryFence.get() < 0 || sync_wait(primaryFence.get(), 0) == 0);
        if (!sameVideoDst || incomingReady ||
            (!displayInfo.activeVideoClientBuf && !displayInfo.pendingVideoClientBuf)) {
            if (incomingReady) {
                primaryFence.reset();
            }
            displayInfo.activeVideoClientBuf = primaryBuf;
            displayInfo.pendingVideoClientBuf.reset();
            displayInfo.pendingVideoClientFence.reset();
        } else if (displayInfo.pendingVideoClientBuf != nullptr) {
            std::shared_ptr<DrmBuffer> nextActive = std::move(displayInfo.pendingVideoClientBuf);
            ::android::base::unique_fd nextFence = std::move(displayInfo.pendingVideoClientFence);
            if (nextFence.get() >= 0 && sync_wait(nextFence.get(), 0) == 0) {
                nextFence.reset();
            }
            if (primaryBuf != nextActive) {
                displayInfo.pendingVideoClientBuf = primaryBuf;
                displayInfo.pendingVideoClientFence = std::move(primaryFence);
            } else {
                primaryFence.reset();
            }
            primaryBuf = nextActive;
            primaryFence = std::move(nextFence);
            displayInfo.activeVideoClientBuf = primaryBuf;
        } else {
            displayInfo.pendingVideoClientBuf = primaryBuf;
            displayInfo.pendingVideoClientFence = std::move(primaryFence);
            primaryBuf = displayInfo.activeVideoClientBuf;
            primaryFence.reset();
        }
    }"""
assert old_pres in cs, "presentDisplay primaryBuf block mismatch"
cs = cs.replace(old_pres, new_pres, 1)

old_fences = """    if (videoLayerId >= 0 && outLayerFences != nullptr && flushCompleteFence.get() >= 0) {
        int dupFd = dup(flushCompleteFence.get());
        if (dupFd >= 0) {
            (*outLayerFences)[videoLayerId] = ::android::base::unique_fd(dupFd);
        }
    }"""

new_fences = """    if (outLayerFences != nullptr && flushCompleteFence.get() >= 0) {
        for (int64_t devLayerId : {videoLayerId, directPrimaryLayerId}) {
            if (devLayerId >= 0) {
                int dupFd = dup(flushCompleteFence.get());
                if (dupFd >= 0) {
                    (*outLayerFences)[devLayerId] = ::android::base::unique_fd(dupFd);
                }
            }
        }
    }"""
assert old_fences in cs, "presentDisplay outLayerFences block mismatch"
cs = cs.replace(old_fences, new_fences, 1)
cfc_c.write_text(cs)

# 7c. VsyncThread: lock active VSync phase directly to hisi-vdp hardware VBlank IRQ (with timer fallback)
vt_c = root / "VsyncThread.cpp"
vs = vt_c.read_text()
vs = vs.replace(
    "#include <thread>",
    "#include <android-base/properties.h>\n#include <android-base/unique_fd.h>\n#include <fcntl.h>\n#include <unistd.h>\n#include <xf86drm.h>\n#include <thread>",
    1,
)
old_wait = """    while (!mShuttingDown.load()) {
        TimePoint now = std::chrono::steady_clock::now();
        TimePoint nextVsync = GetNextVsyncInPhase(vsyncPeriod, mPreviousVsync, now);

        std::this_thread::sleep_until(nextVsync);"""

new_wait = """    ::android::base::unique_fd vblankDrmFd(-1);
    bool vblankProbed = false;

    while (!mShuttingDown.load()) {
        TimePoint now = std::chrono::steady_clock::now();
        TimePoint nextVsync = GetNextVsyncInPhase(vsyncPeriod, mPreviousVsync, now);
        bool wantHwVblank = false;
        {
            std::unique_lock<std::mutex> lock(mStateMutex);
            wantHwVblank = mVsyncEnabled && mDisplayId == 0;
        }
        bool usedHwVblank = false;
        if (wantHwVblank && ::android::base::GetBoolProperty("persist.ct1105.hwc.hw_vsync", true)) {
            if (!vblankProbed) {
                vblankProbed = true;
                for (int idx = 0; idx < 10; ++idx) {
                    std::string path = "/dev/dri/card" + std::to_string(idx);
                    ::android::base::unique_fd fd(open(path.c_str(), O_RDONLY | O_CLOEXEC));
                    if (fd.get() < 0) continue;
                    drmVersionPtr ver = drmGetVersion(fd.get());
                    const bool match = ver && ver->name && std::string(ver->name) == "hisi-vdp";
                    if (ver) drmFreeVersion(ver);
                    if (match) {
                        vblankDrmFd = std::move(fd);
                        ALOGI("VsyncThread: locked display 0 VSync to hisi-vdp hardware VBlank (%s)", path.c_str());
                        break;
                    }
                }
            }
            if (vblankDrmFd.get() >= 0) {
                drmVBlank vbl = {};
                vbl.request.type = DRM_VBLANK_RELATIVE;
                vbl.request.sequence = 1;
                if (drmWaitVBlank(vblankDrmFd.get(), &vbl) == 0) {
                    usedHwVblank = true;
                    const int64_t hwNs =
                        static_cast<int64_t>(vbl.reply.tval_sec) * 1000000000LL +
                        static_cast<int64_t>(vbl.reply.tval_usec) * 1000LL;
                    TimePoint hwTp = hwNs > 0 ? asTimePoint(hwNs) : std::chrono::steady_clock::now();
                    nextVsync = (hwTp > mPreviousVsync) ? hwTp : std::chrono::steady_clock::now();
                }
            }
        }
        if (!usedHwVblank) {
            std::this_thread::sleep_until(nextVsync);
        }"""
assert old_wait in vs, "VsyncThread wait block mismatch"
vs = vs.replace(old_wait, new_wait, 1)
vt_c.write_text(vs)
PY
HWC3_ENGINEERING_FLAGS=()
if [[ "${1:-0}" == 1 ]]; then
  HWC3_ENGINEERING_FLAGS+=(-DCT1105_EGL_720P_ENGINEERING=1)
fi

HWC3_SRCS=(
  EglClientBlit.cpp
  AidlNativeHandle.cpp
  ClientFrameComposer.cpp
  Common.cpp
  Composer.cpp
  ComposerClient.cpp
  ComposerResources.cpp
  Device.cpp
  Display.cpp
  DisplayConfig.cpp
  DisplayFinder.cpp
  Drm.cpp
  DrmSwapchain.cpp
  DrmAtomicRequest.cpp
  DrmBuffer.cpp
  DrmClient.cpp
  DrmConnector.cpp
  DrmCrtc.cpp
  DrmDisplay.cpp
  DrmEventListener.cpp
  DrmMode.cpp
  DrmPlane.cpp
  EdidInfo.cpp
  Gralloc.cpp
  Layer.cpp
  Main.cpp
  NoOpFrameComposer.cpp
  VsyncThread.cpp
)

HWC3_INC=(
  -I"$T/src/hwc3"
  -I"$T/src/minigbm/cros_gralloc"
  -I"$T/src/minigbm"
  -I"/source/external/libdrm"
  -I"/source/external/libdrm/include/drm"
  -I"/source/external/jsoncpp/include"
  -I"/source/external/libyuv/files/include"
  -I"/source/external/libyuv/include"
  -I"/source/hardware/google/gfxstream/guest/android-emu"
  -I"/source/hardware/interfaces/graphics/composer/aidl/include"
  -I"/source/hardware/interfaces/graphics/composer/2.1/utils/resources/include"
  -I"/source/hardware/interfaces/graphics/composer/2.2/utils/resources/include"
  -I"/source/hardware/interfaces/graphics/composer/2.1/utils/hal/include"
  -I"/source/system/libfmq/include"
  -I"/source/system/libfmq/base"
  "${COMMON_SYS_INC[@]}"
)

idx=0
pids=()
for f in "${HWC3_SRCS[@]}"; do
  obj="$T/obj/hwc3/cxx_${idx}_${f%.cpp}.o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang++" "${BASE_SYSLIB_FLAGS[@]}" "${BASE_CXX_STD_INC[@]}" -std=c++20 \
    -march=armv8-a+crc -mtune=cortex-a53 -mfpu=crypto-neon-fp-armv8 -marm -O3 -fPIE \
    -ffile-prefix-map="$T/src/hwc3"=/ct1105/hwc3 -DANDROID -DBACKEND_NDK -DNDEBUG "${HWC3_ENGINEERING_FLAGS[@]}" \
    "${HWC3_INC[@]}" \
    -Wall -Wno-unused-parameter -Wno-deprecated-declarations -Wno-sign-compare \
    -c "$T/src/hwc3/$f" -o "$obj" &
  pids+=($!)
  if [ "${#pids[@]}" -ge 8 ]; then
    for p in "${pids[@]}"; do wait "$p"; done
    pids=()
  fi
done
for p in "${pids[@]}"; do wait "$p"; done

"$CLANG_DIR/bin/clang++" "${BASE_SYSLIB_FLAGS[@]}" \
  -march=armv8-a+crc -mtune=cortex-a53 -mfpu=crypto-neon-fp-armv8 -marm -pie -nostdlib++ \
  -L"$T/syslib" -Wl,--gc-sections,-s,--build-id=sha1 \
  "$T/obj/hwc3/"*.o \
  -l:android.hardware.graphics.composer3-V4-ndk.so \
  -l:android.hardware.common-V2-ndk.so \
  -l:android.hardware.graphics.composer@2.1-resources.so \
  -l:android.hardware.graphics.composer@2.2-resources.so \
  -lbase -lbinder_ndk -lcutils -ldrm -lgralloctypes -lhidlbase -ljsoncpp \
  -llog -lEGL -lGLESv2 -lnativewindow -lsync -lui -lutils \
  -lc++ -lc -lm -ldl \
  -o "$T/out/hwc3"

echo "[guest] Built hwc3 ($(stat -c%s "$T/out/hwc3") B)"

# ==============================================================================
# PART 3: Build ARM32 Vendor Codec2 V1 AIDL HAL (c2_hal)
#         4-core Cortex-A53 ARMv8-A SIMD + KEEP_THREADS_ACTIVE=1 + Direct NV12
# ==============================================================================
if [[ $HWC_ONLY == 0 ]]; then
echo "[guest] Staging libavc, libhevc, libvpx, dav1d, and Codec2 AIDL sources into /tmp..."
mkdir -p "$T/src/c2/decoders"
cp "$W_PERSIST/src/ct1105_c2_service.cpp" "$T/src/c2/ct1105_c2_service.cpp"
cp "$W_PERSIST/src/ct1105_c2_ffmpeg_dec.cpp" "$T/src/c2/decoders/ct1105_c2_ffmpeg_dec.cpp"
cp "$W_PERSIST/src/ct1105_yuv420.h" "$T/src/c2/decoders/"
cp /source/hardware/interfaces/common/support/NativeHandle.cpp "$T/src/c2/AidlNativeHandle.cpp"
cp -r /source/external/libavc "$T/src/libavc"
cp -r /source/external/libhevc "$T/src/libhevc"
cp -r /source/external/libvpx "$T/src/libvpx"
cp -r /source/frameworks/av/media/codec2/hal/aidl "$T/src/c2/aidl_hal"
cp -r /source/frameworks/av/media/codec2/components/base "$T/src/c2/base"
cp /source/frameworks/av/media/codec2/components/avc/C2SoftAvcDec.h \
   /source/frameworks/av/media/codec2/components/avc/C2SoftAvcDec.cpp \
   "$T/src/c2/decoders/"
cp /source/frameworks/av/media/codec2/components/hevc/C2SoftHevcDec.h \
   /source/frameworks/av/media/codec2/components/hevc/C2SoftHevcDec.cpp \
   "$T/src/c2/decoders/"
cp /source/frameworks/av/media/codec2/components/vpx/C2SoftVpxDec.h \
   /source/frameworks/av/media/codec2/components/vpx/C2SoftVpxDec.cpp \
   /source/frameworks/av/media/codec2/components/vpx/C2SoftVpxCommon.h \
   "$T/src/c2/decoders/" 2>/dev/null || true
cp "$W_PERSIST/src/dav1d"/{C2SoftDav1dDec.cpp,C2SoftDav1dDec.h,C2SoftDav1dDump.h} "$T/src/c2/decoders/"
patch -f -F 0 -d "$T/src" -p1 < "$W_PERSIST/src/ct1105-vp9-row-mt.patch"

python3 - "$T/src" <<'PY'
from pathlib import Path
import sys

src = Path(sys.argv[1])

# 1. Unify libavc/common/ithread.c with ithread_exit + dynamic multi-core scheduling (no rigid core pinning)
ithread_p = src / "libavc/common/ithread.c"
s = "#define _GNU_SOURCE\n" + ithread_p.read_text()
assert "return pthread_setaffinity_np(cur_thread, sizeof(cpu_set_t), &cpuset);" in s
s = s.replace(
    "return pthread_setaffinity_np(cur_thread, sizeof(cpu_set_t), &cpuset);",
    "(void)cur_thread; (void)cpuset; return 0;",
    1,
)
s += """
void ithread_exit(void *val_ptr)
{
    pthread_exit(val_ptr);
}
"""
ithread_p.write_text(s)

# 2. Patch C2SoftAvcDec.cpp -> c2.ct1105.avc.decoder + Direct IV_YUV_420SP_UV (NV12) + HW_COMPOSER
avc_p = src / "c2/decoders/C2SoftAvcDec.cpp"
s = avc_p.read_text()
assert '"c2.android.avc.decoder"' in s
s = s.replace('"c2.android.avc.decoder"', '"c2.ct1105.avc.decoder"')
assert "mIvColorFormat(IV_YUV_420P)" in s
s = s.replace("mIvColorFormat(IV_YUV_420P)", "mIvColorFormat(IV_YUV_420SP_UV)", 1)

old_avc_args = """    ps_decode_ip->s_out_buffer.u4_min_out_buf_size[0] = lumaSize;
    ps_decode_ip->s_out_buffer.u4_min_out_buf_size[1] = chromaSize;
    ps_decode_ip->s_out_buffer.u4_min_out_buf_size[2] = chromaSize;
    if (outBuffer) {
        if (outBuffer->height() < displayHeight) {
            ALOGE("Output buffer too small: provided (%dx%d) required (%ux%u)",
                  outBuffer->width(), outBuffer->height(), displayStride, displayHeight);
            return false;
        }
        ps_decode_ip->s_out_buffer.pu1_bufs[0] = outBuffer->data()[C2PlanarLayout::PLANE_Y];
        ps_decode_ip->s_out_buffer.pu1_bufs[1] = outBuffer->data()[C2PlanarLayout::PLANE_U];
        ps_decode_ip->s_out_buffer.pu1_bufs[2] = outBuffer->data()[C2PlanarLayout::PLANE_V];
    } else {
        ps_decode_ip->s_out_buffer.pu1_bufs[0] = mOutBufferFlush;
        ps_decode_ip->s_out_buffer.pu1_bufs[1] = mOutBufferFlush + lumaSize;
        ps_decode_ip->s_out_buffer.pu1_bufs[2] = mOutBufferFlush + lumaSize + chromaSize;
    }
    ps_decode_ip->s_out_buffer.u4_num_bufs = 3;"""
new_avc_args = """    ps_decode_ip->s_out_buffer.u4_min_out_buf_size[0] = lumaSize;
    ps_decode_ip->s_out_buffer.u4_min_out_buf_size[1] = lumaSize >> 1;
    ps_decode_ip->s_out_buffer.u4_min_out_buf_size[2] = 0;
    if (outBuffer) {
        if (outBuffer->height() < displayHeight) {
            ALOGE("Output buffer too small: provided (%dx%d) required (%ux%u)",
                  outBuffer->width(), outBuffer->height(), displayStride, displayHeight);
            return false;
        }
        ps_decode_ip->s_out_buffer.pu1_bufs[0] = outBuffer->data()[C2PlanarLayout::PLANE_Y];
        ps_decode_ip->s_out_buffer.pu1_bufs[1] = outBuffer->data()[C2PlanarLayout::PLANE_U];
        ps_decode_ip->s_out_buffer.pu1_bufs[2] = nullptr;
    } else {
        ps_decode_ip->s_out_buffer.pu1_bufs[0] = mOutBufferFlush;
        ps_decode_ip->s_out_buffer.pu1_bufs[1] = mOutBufferFlush + lumaSize;
        ps_decode_ip->s_out_buffer.pu1_bufs[2] = nullptr;
    }
    ps_decode_ip->s_out_buffer.u4_num_bufs = 2;"""
assert old_avc_args in s, "C2SoftAvcDec setDecodeArgs mismatch"
s = s.replace(old_avc_args, new_avc_args, 1)

old_avc_fetch = """        uint32_t format = HAL_PIXEL_FORMAT_YV12;
        C2MemoryUsage usage = { C2MemoryUsage::CPU_READ, C2MemoryUsage::CPU_WRITE };
        c2_status_t err =
            pool->fetchGraphicBlock(ALIGN128(mWidth), mHeight, format, usage, &mOutBlock);"""
new_avc_fetch = """        uint32_t format = HAL_PIXEL_FORMAT_YCBCR_420_888;
        C2MemoryUsage usage = {
            C2MemoryUsage::CPU_READ | C2AndroidMemoryUsage::HW_COMPOSER_READ |
                C2AndroidMemoryUsage::HW_TEXTURE_READ,
            C2MemoryUsage::CPU_WRITE
        };
        c2_status_t err =
            pool->fetchGraphicBlock(ALIGN128(mWidth), mHeight, format, usage, &mOutBlock);
        if (err != C2_OK) {
            C2MemoryUsage swUsage = { C2MemoryUsage::CPU_READ, C2MemoryUsage::CPU_WRITE };
            err = pool->fetchGraphicBlock(ALIGN128(mWidth), mHeight, format, swUsage, &mOutBlock);
        }"""
assert old_avc_fetch in s, "C2SoftAvcDec ensureDecoderState mismatch"
s = s.replace(old_avc_fetch, new_avc_fetch, 1)

idx_fac = s.index("class C2SoftAvcDecFactory : public C2ComponentFactory {")
s = s[:idx_fac] + """class C2SoftAvcDecFactory : public C2ComponentFactory {
public:
    explicit C2SoftAvcDecFactory(std::shared_ptr<C2ReflectorHelper> helper)
        : mHelper(std::move(helper)) {}

    c2_status_t createComponent(
            c2_node_id_t id,
            std::shared_ptr<C2Component>* const component,
            std::function<void(C2Component*)> deleter) override {
        *component = std::shared_ptr<C2Component>(
                new C2SoftAvcDec(COMPONENT_NAME, id,
                                 std::make_shared<C2SoftAvcDec::IntfImpl>(mHelper)),
                deleter);
        return C2_OK;
    }

    c2_status_t createInterface(
            c2_node_id_t id,
            std::shared_ptr<C2ComponentInterface>* const interface,
            std::function<void(C2ComponentInterface*)> deleter) override {
        *interface = std::shared_ptr<C2ComponentInterface>(
                new SimpleInterface<C2SoftAvcDec::IntfImpl>(
                        COMPONENT_NAME, id, std::make_shared<C2SoftAvcDec::IntfImpl>(mHelper)),
                deleter);
        return C2_OK;
    }

    ~C2SoftAvcDecFactory() override = default;

private:
    std::shared_ptr<C2ReflectorHelper> mHelper;
};

}  // namespace android

extern "C" ::C2ComponentFactory* CreateCt1105IttiamAvcFactory(
        const std::shared_ptr<C2ReflectorHelper>& helper) {
    return new ::android::C2SoftAvcDecFactory(helper);
}
"""
avc_p.write_text(s)

# 3. Patch C2SoftHevcDec.cpp -> c2.ct1105.hevc.decoder + Direct IV_YUV_420SP_UV (NV12) + HW_COMPOSER
hevc_p = src / "c2/decoders/C2SoftHevcDec.cpp"
s = hevc_p.read_text()
assert '"c2.android.hevc.decoder"' in s
s = s.replace('"c2.android.hevc.decoder"', '"c2.ct1105.hevc.decoder"')
assert "mIvColorformat(IV_YUV_420P)" in s
s = s.replace("mIvColorformat(IV_YUV_420P)", "mIvColorformat(IV_YUV_420SP_UV)", 1)
assert "\nvoid fillEmptyWork(" in s
s = s.replace("\nvoid fillEmptyWork(", "\nstatic void fillEmptyWork(", 1)

assert old_avc_args in s, "C2SoftHevcDec setDecodeArgs mismatch"
s = s.replace(old_avc_args, new_avc_args, 1)
assert old_avc_fetch in s, "C2SoftHevcDec ensureDecoderState mismatch"
s = s.replace(old_avc_fetch, new_avc_fetch, 1)

idx_fac = s.index("class C2SoftHevcDecFactory : public C2ComponentFactory {")
s = s[:idx_fac] + """class C2SoftHevcDecFactory : public C2ComponentFactory {
public:
    explicit C2SoftHevcDecFactory(std::shared_ptr<C2ReflectorHelper> helper)
        : mHelper(std::move(helper)) {}

    c2_status_t createComponent(
            c2_node_id_t id,
            std::shared_ptr<C2Component>* const component,
            std::function<void(C2Component*)> deleter) override {
        *component = std::shared_ptr<C2Component>(
                new C2SoftHevcDec(COMPONENT_NAME, id,
                                  std::make_shared<C2SoftHevcDec::IntfImpl>(mHelper)),
                deleter);
        return C2_OK;
    }

    c2_status_t createInterface(
            c2_node_id_t id,
            std::shared_ptr<C2ComponentInterface>* const interface,
            std::function<void(C2ComponentInterface*)> deleter) override {
        *interface = std::shared_ptr<C2ComponentInterface>(
                new SimpleInterface<C2SoftHevcDec::IntfImpl>(
                        COMPONENT_NAME, id, std::make_shared<C2SoftHevcDec::IntfImpl>(mHelper)),
                deleter);
        return C2_OK;
    }

    ~C2SoftHevcDecFactory() override = default;

private:
    std::shared_ptr<C2ReflectorHelper> mHelper;
};

}  // namespace android

extern "C" ::C2ComponentFactory* CreateCt1105IttiamHevcFactory(
        const std::shared_ptr<C2ReflectorHelper>& helper) {
    return new ::android::C2SoftHevcDecFactory(helper);
}
"""
hevc_p.write_text(s)

# 4. Patch libvpx + C2SoftVpxDec -> c2.ct1105.vp9.decoder + 4-core Row-MT zero-alloc + adaptive LPF + 4-thread NEON I420ToNV12
vpx_onyx_hdr = src / "libvpx/vp9/common/vp9_onyxc_int.h"
s = vpx_onyx_hdr.read_text()
assert "#define FRAME_BUFFERS (REF_FRAMES + 1 + REFS_PER_FRAME)" in s
s = s.replace(
    "#define FRAME_BUFFERS (REF_FRAMES + 1 + REFS_PER_FRAME)",
    "#define FRAME_BUFFERS (REF_FRAMES + 5 + REFS_PER_FRAME)",
    1,
)
vpx_onyx_hdr.write_text(s)

vpx_dec_hdr = src / "libvpx/vp9/decoder/vp9_decoder.h"
s = vpx_dec_hdr.read_text()
old_td = """typedef struct ThreadData {
  struct VP9Decoder *pbi;
  LFWorkerData *lf_data;
  VP9LfSync *lf_sync;
} ThreadData;"""
new_td = """typedef struct ThreadData {
  struct VP9Decoder *pbi;
  LFWorkerData *lf_data;
  VP9LfSync *lf_sync;
  struct TileWorkerData *recon_tile_data;
} ThreadData;"""
assert old_td in s, "vp9_decoder.h ThreadData mismatch"
s = s.replace(old_td, new_td, 1)
assert "  int frame_row_mt;  // Selected after reading the current frame's tile header." in s
s = s.replace(
    "  int frame_row_mt;  // Selected after reading the current frame's tile header.",
    "  int frame_row_mt;  // Selected after reading the current frame's tile header.\n  int skip_lpf_mode;\n  int async_pinned_fb_idx;",
    1,
)
vpx_dec_hdr.write_text(s)

vpx_iface = src / "libvpx/vp9/vp9_dx_iface.c"
s = vpx_iface.read_text()
assert "  ctx->pbi->lpf_mt_opt = ctx->lpf_opt;" in s
s = s.replace(
    "  ctx->pbi->lpf_mt_opt = ctx->lpf_opt;",
    "  ctx->pbi->lpf_mt_opt = ctx->lpf_opt;\n  ctx->pbi->async_pinned_fb_idx = -1;",
    1,
)
old_init_cb = """  cm->byte_alignment = ctx->byte_alignment;
  cm->skip_loop_filter = ctx->skip_loop_filter;"""
new_init_cb = """  cm->byte_alignment = ctx->byte_alignment;
  ctx->pbi->skip_lpf_mode = ctx->skip_loop_filter;
  cm->skip_loop_filter = (ctx->skip_loop_filter == 1) ? 1 : 0;"""
assert old_init_cb in s, "vp9_dx_iface.c init_buffer_callbacks mismatch"
s = s.replace(old_init_cb, new_init_cb, 1)
old_ctrl_lpf = """  if (ctx->pbi != NULL) {
    ctx->pbi->common.skip_loop_filter = ctx->skip_loop_filter;
  }"""
new_ctrl_lpf = """  if (ctx->pbi != NULL) {
    ctx->pbi->skip_lpf_mode = ctx->skip_loop_filter;
    ctx->pbi->common.skip_loop_filter = (ctx->skip_loop_filter == 1) ? 1 : 0;
  }"""
assert old_ctrl_lpf in s, "vp9_dx_iface.c ctrl_set_skip_loop_filter mismatch"
s = s.replace(old_ctrl_lpf, new_ctrl_lpf, 1)
s += """
int ct1105_vp9_acquire_last_show_fb(vpx_codec_ctx_t *ctx) {
  if (!ctx || !ctx->priv) return -1;
  vpx_codec_alg_priv_t *alg = (vpx_codec_alg_priv_t *)ctx->priv;
  if (!alg->pbi || !alg->pbi->common.buffer_pool) return -1;
  const int idx = alg->last_show_frame;
  if (idx < 0 || idx >= FRAME_BUFFERS) return -1;
  ++alg->pbi->common.buffer_pool->frame_bufs[idx].ref_count;
  alg->pbi->async_pinned_fb_idx = idx;
  return idx;
}

void ct1105_vp9_release_fb(vpx_codec_ctx_t *ctx, int idx) {
  if (!ctx || !ctx->priv || idx < 0 || idx >= FRAME_BUFFERS) return;
  vpx_codec_alg_priv_t *alg = (vpx_codec_alg_priv_t *)ctx->priv;
  if (!alg->pbi || !alg->pbi->common.buffer_pool) return;
  if (alg->pbi->async_pinned_fb_idx == idx) {
    alg->pbi->async_pinned_fb_idx = -1;
  }
  BufferPool *pool = alg->pbi->common.buffer_pool;
  decrease_ref_count(idx, pool->frame_bufs, pool);
}
"""
vpx_iface.write_text(s)

vpx_jobq_hdr = src / "libvpx/vp9/decoder/vp9_job_queue.h"
s = vpx_jobq_hdr.read_text()
assert "  int terminate;\n" in s
s = s.replace("  int terminate;\n", "  int terminate;\n  int waiters;\n", 1)
vpx_jobq_hdr.write_text(s)

vpx_jobq_c = src / "libvpx/vp9/decoder/vp9_job_queue.c"
vpx_jobq_c.write_text("""#include <assert.h>
#include <string.h>

#include "vpx/vpx_integer.h"
#include "vpx_util/vpx_pthread.h"

#include "vp9/decoder/vp9_job_queue.h"

void vp9_jobq_init(JobQueueRowMt *jobq, uint8_t *buf, size_t buf_size) {
#if CONFIG_MULTITHREAD
  pthread_mutex_init(&jobq->mutex, NULL);
  pthread_cond_init(&jobq->cond, NULL);
#endif
  jobq->buf_base = buf;
  jobq->buf_wr = buf;
  jobq->buf_rd = buf;
  jobq->buf_end = buf + buf_size;
  jobq->terminate = 0;
  jobq->waiters = 0;
}

void vp9_jobq_reset(JobQueueRowMt *jobq) {
#if CONFIG_MULTITHREAD
  pthread_mutex_lock(&jobq->mutex);
#endif
  jobq->buf_wr = jobq->buf_base;
  jobq->buf_rd = jobq->buf_base;
  jobq->terminate = 0;
  jobq->waiters = 0;
#if CONFIG_MULTITHREAD
  pthread_mutex_unlock(&jobq->mutex);
#endif
}

void vp9_jobq_deinit(JobQueueRowMt *jobq) {
  vp9_jobq_reset(jobq);
#if CONFIG_MULTITHREAD
  pthread_mutex_destroy(&jobq->mutex);
  pthread_cond_destroy(&jobq->cond);
#endif
}

void vp9_jobq_terminate(JobQueueRowMt *jobq) {
#if CONFIG_MULTITHREAD
  pthread_mutex_lock(&jobq->mutex);
  __atomic_store_n(&jobq->terminate, 1, __ATOMIC_RELEASE);
  if (jobq->waiters > 0) {
    pthread_cond_broadcast(&jobq->cond);
  }
  pthread_mutex_unlock(&jobq->mutex);
#else
  jobq->terminate = 1;
#endif
}

int vp9_jobq_queue(JobQueueRowMt *jobq, void *job, size_t job_size) {
  int ret = 0;
#if CONFIG_MULTITHREAD
  pthread_mutex_lock(&jobq->mutex);
#endif
  if (jobq->buf_end >= jobq->buf_wr + job_size) {
    memcpy(jobq->buf_wr, job, job_size);
    __atomic_store_n(&jobq->buf_wr, jobq->buf_wr + job_size, __ATOMIC_RELEASE);
#if CONFIG_MULTITHREAD
    if (jobq->waiters > 0) {
      pthread_cond_signal(&jobq->cond);
    }
#endif
    ret = 0;
  } else {
    assert(0);
    ret = 1;
  }
#if CONFIG_MULTITHREAD
  pthread_mutex_unlock(&jobq->mutex);
#endif
  return ret;
}

int vp9_jobq_dequeue(JobQueueRowMt *jobq, void *job, size_t job_size,
                     int blocking) {
  int ret = 0;
#if CONFIG_MULTITHREAD
  pthread_mutex_lock(&jobq->mutex);
#endif
  int spun = 0;
  while (1) {
    if (jobq->buf_end < jobq->buf_rd + job_size) {
      ret = 1;
      break;
    }
    if (jobq->buf_wr >= jobq->buf_rd + job_size) {
      memcpy(job, jobq->buf_rd, job_size);
      jobq->buf_rd = jobq->buf_rd + job_size;
      ret = 0;
      break;
    }
    if (jobq->terminate == 1) {
      ret = 1;
      break;
    }
    if (blocking == 1) {
#if CONFIG_MULTITHREAD
      if (!spun) {
        uint8_t *const rd_snap = jobq->buf_rd;
        spun = 1;
        pthread_mutex_unlock(&jobq->mutex);
        for (int s = 0; s < 4096; ++s) {
          __asm__ __volatile__("yield" ::: "memory");
          if (__atomic_load_n(&jobq->buf_wr, __ATOMIC_ACQUIRE) >= rd_snap + job_size ||
              __atomic_load_n(&jobq->terminate, __ATOMIC_ACQUIRE) == 1) {
            break;
          }
        }
        pthread_mutex_lock(&jobq->mutex);
        continue;
      }
      ++jobq->waiters;
      pthread_cond_wait(&jobq->cond, &jobq->mutex);
      --jobq->waiters;
#endif
    } else {
      ret = 1;
      break;
    }
  }
#if CONFIG_MULTITHREAD
  pthread_mutex_unlock(&jobq->mutex);
#endif
  return ret;
}
""")

vpx_df = src / "libvpx/vp9/decoder/vp9_decodeframe.c"
s = vpx_df.read_text()
old_map_rw = """static void map_write(RowMTWorkerData *const row_mt_worker_data, int map_idx,
                      int sync_idx) {
#if CONFIG_MULTITHREAD
  pthread_mutex_lock(&row_mt_worker_data->recon_sync_mutex[sync_idx]);
  row_mt_worker_data->recon_map[map_idx] = 1;
  pthread_cond_signal(&row_mt_worker_data->recon_sync_cond[sync_idx]);
  pthread_mutex_unlock(&row_mt_worker_data->recon_sync_mutex[sync_idx]);
#else
  (void)row_mt_worker_data;
  (void)map_idx;
  (void)sync_idx;
#endif  // CONFIG_MULTITHREAD
}

static void map_read(RowMTWorkerData *const row_mt_worker_data, int map_idx,
                     int sync_idx) {
#if CONFIG_MULTITHREAD
  volatile int8_t *map = row_mt_worker_data->recon_map + map_idx;
  pthread_mutex_t *const mutex =
      &row_mt_worker_data->recon_sync_mutex[sync_idx];
  pthread_mutex_lock(mutex);
  while (!(*map)) {
    pthread_cond_wait(&row_mt_worker_data->recon_sync_cond[sync_idx], mutex);
  }
  pthread_mutex_unlock(mutex);"""
new_map_rw = """static void map_write(RowMTWorkerData *const row_mt_worker_data, int map_idx,
                      int sync_idx) {
#if CONFIG_MULTITHREAD
  const int8_t prev =
      __atomic_exchange_n(&row_mt_worker_data->recon_map[map_idx], 1, __ATOMIC_RELEASE);
  if (prev == 2) {
    pthread_mutex_t *const mutex = &row_mt_worker_data->recon_sync_mutex[sync_idx];
    pthread_mutex_lock(mutex);
    pthread_cond_broadcast(&row_mt_worker_data->recon_sync_cond[sync_idx]);
    pthread_mutex_unlock(mutex);
  }
#else
  (void)row_mt_worker_data;
  (void)map_idx;
  (void)sync_idx;
#endif  // CONFIG_MULTITHREAD
}

static void map_read(RowMTWorkerData *const row_mt_worker_data, int map_idx,
                     int sync_idx) {
#if CONFIG_MULTITHREAD
  int8_t *const map = &row_mt_worker_data->recon_map[map_idx];
  if (__atomic_load_n(map, __ATOMIC_ACQUIRE) == 1) return;
  for (int spin = 0; spin < 4096; ++spin) {
    __asm__ __volatile__("yield" ::: "memory");
    if (__atomic_load_n(map, __ATOMIC_ACQUIRE) == 1) return;
  }
  pthread_mutex_t *const mutex =
      &row_mt_worker_data->recon_sync_mutex[sync_idx];
  pthread_mutex_lock(mutex);
  int8_t expected = 0;
  __atomic_compare_exchange_n(map, &expected, 2, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
  while (__atomic_load_n(map, __ATOMIC_ACQUIRE) != 1) {
    pthread_cond_wait(&row_mt_worker_data->recon_sync_cond[sync_idx], mutex);
  }
  pthread_mutex_unlock(mutex);"""
assert old_map_rw in s, "vp9_decodeframe.c map_write/map_read mismatch"
s = s.replace(old_map_rw, new_map_rw, 1)

old_recon_alloc = """  volatile int corrupted = 0;
  TileWorkerData *volatile tile_data_recon = NULL;"""
new_recon_alloc = """  volatile int corrupted = 0;
  TileWorkerData *volatile tile_data_recon = thread_data->recon_tile_data;
  int owns_tile_data_recon = 0;"""
assert old_recon_alloc in s, "vp9_decodeframe.c tile_data_recon decl mismatch"
s = s.replace(old_recon_alloc, new_recon_alloc, 1)

old_recon_check = """      if (!tile_data_recon)
        CHECK_MEM_ERROR(&cm->error, tile_data_recon,
                        vpx_memalign(32, sizeof(TileWorkerData)));"""
new_recon_check = """      if (!tile_data_recon) {
        CHECK_MEM_ERROR(&cm->error, tile_data_recon,
                        vpx_memalign(32, sizeof(TileWorkerData)));
        owns_tile_data_recon = 1;
      }"""
assert old_recon_check in s, "vp9_decodeframe.c tile_data_recon alloc mismatch"
s = s.replace(old_recon_check, new_recon_check, 1)

old_recon_free = """  vpx_free(tile_data_recon);
  return !corrupted;
}"""
new_recon_free = """  if (owns_tile_data_recon) vpx_free(tile_data_recon);
  return !corrupted;
}"""
assert old_recon_free in s, "vp9_decodeframe.c tile_data_recon free mismatch"
s = s.replace(old_recon_free, new_recon_free, 1)

old_td_bind = """    thread_data->pbi = pbi;

    worker->hook = row_decode_worker_hook;"""
new_td_bind = """    thread_data->pbi = pbi;
    thread_data->recon_tile_data =
        (pbi->max_threads > 1 && n < pbi->max_threads)
            ? &pbi->tile_worker_data[pbi->total_tiles + n]
            : NULL;

    worker->hook = row_decode_worker_hook;"""
assert old_td_bind in s, "vp9_decodeframe.c thread_data bind mismatch"
s = s.replace(old_td_bind, new_td_bind, 1)

old_seg_lpf = """  setup_segmentation_dequant(cm);

  setup_tile_info(cm, rb);"""
new_seg_lpf = """  setup_segmentation_dequant(cm);
  if (pbi->skip_lpf_mode >= 3) {
    cm->skip_loop_filter = frame_is_intra_only(cm) ? 0 : 1;
  } else if (pbi->skip_lpf_mode == 2) {
    cm->skip_loop_filter =
        (frame_is_intra_only(cm) || pbi->refresh_frame_flags != 0) ? 0 : 1;
  } else {
    cm->skip_loop_filter = (pbi->skip_lpf_mode == 1) ? 1 : 0;
  }

  setup_tile_info(cm, rb);"""
assert old_seg_lpf in s, "vp9_decodeframe.c setup_segmentation_dequant mismatch"
s = s.replace(old_seg_lpf, new_seg_lpf, 1)
assert "cm->log2_tile_cols <= 2" in s
s = s.replace("cm->log2_tile_cols <= 2", "cm->log2_tile_cols <= 3", 1)
assert "  vp9_reset_lfm(cm);" in s
s = s.replace("  vp9_reset_lfm(cm);", "  if (!cm->skip_loop_filter) vp9_reset_lfm(cm);", 1)
old_flush_kf = """static INLINE void flush_all_fb_on_key(VP9_COMMON *cm) {
  if (cm->frame_type == KEY_FRAME && cm->current_video_frame > 0) {
    RefCntBuffer *const frame_bufs = cm->buffer_pool->frame_bufs;
    BufferPool *const pool = cm->buffer_pool;
    int i;
    for (i = 0; i < FRAME_BUFFERS; ++i) {
      if (i == cm->new_fb_idx) continue;
      frame_bufs[i].ref_count = 0;"""
new_flush_kf = """static INLINE void flush_all_fb_on_key(VP9_COMMON *cm, int pinned_idx) {
  if (cm->frame_type == KEY_FRAME && cm->current_video_frame > 0) {
    RefCntBuffer *const frame_bufs = cm->buffer_pool->frame_bufs;
    BufferPool *const pool = cm->buffer_pool;
    int i;
    for (i = 0; i < FRAME_BUFFERS; ++i) {
      if (i == cm->new_fb_idx) continue;
      if (i == pinned_idx) {
        frame_bufs[i].ref_count = 1;
        continue;
      }
      frame_bufs[i].ref_count = 0;"""
assert old_flush_kf in s, "vp9_decodeframe.c flush_all_fb_on_key mismatch"
s = s.replace(old_flush_kf, new_flush_kf, 1)
assert "      flush_all_fb_on_key(cm);" in s
s = s.replace("      flush_all_fb_on_key(cm);", "      flush_all_fb_on_key(cm, pbi->async_pinned_fb_idx);", 1)
vpx_df.write_text(s)

vpx_h = src / "c2/decoders/C2SoftVpxDec.h"
sh = vpx_h.read_text()
assert "#include <SimpleC2Component.h>" in sh
sh = sh.replace(
    "#include <SimpleC2Component.h>",
    "#include <condition_variable>\n#include <mutex>\n#include <thread>\n#include <SimpleC2Component.h>",
    1,
)
assert "    int mCoreCount;\n" in sh
sh = sh.replace(
    "    int mCoreCount;\n",
    """    int mCoreCount;
    int64_t mPtsRing[8]{};
    uint32_t mPtsCount{0};
    uint32_t mPtsWriteIdx{0};
    bool mHighFpsDetected{false};
    bool mFast1080p60Enabled{true};
    int mAppliedSkipLpfMode{-1};

    struct AsyncOutJob {
        std::shared_ptr<C2BlockPool> pool;
        uint64_t frameIndex{0};
        int fbIdx{-1};
        uint32_t width{0};
        uint32_t height{0};
        uint32_t format{0};
        const uint8_t *srcY{nullptr};
        const uint8_t *srcU{nullptr};
        const uint8_t *srcV{nullptr};
        size_t srcYStride{0};
        size_t srcUStride{0};
        size_t srcVStride{0};
        std::shared_ptr<C2GraphicBlock> outBlock;
        c2_status_t status{C2_OK};
    };
    std::mutex mAsyncOutMutex;
    std::condition_variable mAsyncOutCv;
    std::thread mAsyncOutThread;
    AsyncOutJob mAsyncOutJob;
    bool mAsyncOutRunning{false};
    bool mAsyncOutStop{false};
    bool mAsyncOutSubmitted{false};
    bool mAsyncOutDone{false};
    bool mAsyncOutActive{false};

    void startAsyncOutputWorker();
    void stopAsyncOutputWorker();
    void asyncOutputThreadLoop();
    void completePendingAsyncOutput(bool deliver);
""",
    1,
)
vpx_h.write_text(sh)

vpx_p = src / "c2/decoders/C2SoftVpxDec.cpp"
s = vpx_p.read_text()
assert '#include "C2SoftVpxDec.h"' in s
s = s.replace(
    '#include "C2SoftVpxDec.h"',
    """#include "C2SoftVpxDec.h"
#include <sys/resource.h>
#include <android-base/properties.h>
#include "ct1105_yuv420.h"

extern "C" int ct1105_vp9_acquire_last_show_fb(vpx_codec_ctx_t *ctx);
extern "C" void ct1105_vp9_release_fb(vpx_codec_ctx_t *ctx, int idx);""",
    1,
)
assert '"c2.android.vp9.decoder"' in s
s = s.replace('"c2.android.vp9.decoder"', '"c2.ct1105.vp9.decoder"')
assert "\nvoid fillEmptyWork(" in s
s = s.replace("\nvoid fillEmptyWork(", "\nstatic void fillEmptyWork(", 1)

old_vpx_delay = """        noInputLatency();
        noTimeStretch();

        // TODO: output latency and reordering"""
new_vpx_delay = """        noTimeStretch();

        addParameter(
                DefineParam(mActualInputDelay, C2_PARAMKEY_INPUT_DELAY)
                .withDefault(new C2PortActualDelayTuning::input(4u))
                .withFields({C2F(mActualInputDelay, value).inRange(0u, 8u)})
                .withSetter(Setter<decltype(*mActualInputDelay)>::StrictValueWithNoDeps)
                .build());

        addParameter(
                DefineParam(mActualPipelineDelay, C2_PARAMKEY_PIPELINE_DELAY)
                .withDefault(new C2ActualPipelineDelayTuning(4u))
                .withFields({C2F(mActualPipelineDelay, value).inRange(0u, 8u)})
                .withSetter(Setter<decltype(*mActualPipelineDelay)>::StrictValueWithNoDeps)
                .build());

        addParameter(
                DefineParam(mActualOutputDelay, C2_PARAMKEY_OUTPUT_DELAY)
                .withDefault(new C2PortActualDelayTuning::output(8u))
                .withFields({C2F(mActualOutputDelay, value).inRange(0u, 16u)})
                .withSetter(Setter<decltype(*mActualOutputDelay)>::StrictValueWithNoDeps)
                .build());"""
assert old_vpx_delay in s, "C2SoftVpxDec delay tuning mismatch"
s = s.replace(old_vpx_delay, new_vpx_delay, 1)

old_vpx_conv_spawn = """        for (int i = 0; i < mCoreCount; ++i) {
            sp<ConverterThread> thread(new ConverterThread(mQueue));
            mConverterThreads.push_back(thread);
            if (thread->run(("vp9conv #"s + std::to_string(i)).c_str(),
                            ANDROID_PRIORITY_AUDIO) != OK) {
                return UNKNOWN_ERROR;
            }
        }"""
new_vpx_conv_spawn = """        for (int i = 0; i < 1; ++i) {
            sp<ConverterThread> thread(new ConverterThread(mQueue));
            mConverterThreads.push_back(thread);
            if (thread->run(("vp9conv #"s + std::to_string(i)).c_str(),
                            ANDROID_PRIORITY_VIDEO) != OK) {
                return UNKNOWN_ERROR;
            }
        }
        startAsyncOutputWorker();"""
assert old_vpx_conv_spawn in s, "C2SoftVpxDec ConverterThread spawn mismatch"
s = s.replace(old_vpx_conv_spawn, new_vpx_conv_spawn, 1)

old_vpx_onstop = """c2_status_t C2SoftVpxDec::onStop() {
    mSignalledError = false;"""
new_vpx_onstop = """c2_status_t C2SoftVpxDec::onStop() {
    completePendingAsyncOutput(false);
    mSignalledError = false;"""
assert old_vpx_onstop in s, "C2SoftVpxDec onStop mismatch"
s = s.replace(old_vpx_onstop, new_vpx_onstop, 1)

old_vpx_destroy = """status_t C2SoftVpxDec::destroyDecoder() {
    if  (mCodecCtx) {"""
new_vpx_destroy = """status_t C2SoftVpxDec::destroyDecoder() {
    completePendingAsyncOutput(false);
    stopAsyncOutputWorker();
    if  (mCodecCtx) {"""
assert old_vpx_destroy in s, "C2SoftVpxDec destroyDecoder mismatch"
s = s.replace(old_vpx_destroy, new_vpx_destroy, 1)

old_vpx_flush_entry = """c2_status_t C2SoftVpxDec::onFlush_sm() {
    if (mFrameParallelMode) {"""
new_vpx_flush_entry = """c2_status_t C2SoftVpxDec::onFlush_sm() {
    completePendingAsyncOutput(false);
    if (mFrameParallelMode) {"""
assert old_vpx_flush_entry in s, "C2SoftVpxDec onFlush_sm entry mismatch"
s = s.replace(old_vpx_flush_entry, new_vpx_flush_entry, 1)

old_vpx_flush = """    mSignalledError = false;
    mSignalledOutputEos = false;
    return C2_OK;"""
new_vpx_flush = """    mPtsCount = 0;
    mPtsWriteIdx = 0;
    mHighFpsDetected = false;
    mSignalledError = false;
    mSignalledOutputEos = false;
    return C2_OK;"""
assert old_vpx_flush in s, "C2SoftVpxDec onFlush_sm mismatch"
s = s.replace(old_vpx_flush, new_vpx_flush, 1)

old_vpx_threads = "    cfg.threads = mCoreCount = GetCPUCoreCount();"
new_vpx_threads = """    cfg.threads = mCoreCount = std::max(GetCPUCoreCount(), 4);
    mPtsCount = 0;
    mPtsWriteIdx = 0;
    mHighFpsDetected = false;
    mFast1080p60Enabled = ::android::base::GetBoolProperty("persist.ct1105.c2.fast1080p60", true);
    mAppliedSkipLpfMode = -1;"""
assert old_vpx_threads in s, "C2SoftVpxDec cfg.threads mismatch"
s = s.replace(old_vpx_threads, new_vpx_threads, 1)

old_vpx_dec_call = """    if (inSize) {
        uint8_t *bitstream = const_cast<uint8_t *>(rView.data() + inOffset);
        vpx_codec_err_t err = vpx_codec_decode(
                mCodecCtx, bitstream, inSize, &work->input.ordinal.frameIndex, 0);
        if (err != VPX_CODEC_OK) {
            ALOGE("on2 decoder failed to decode frame. err: %d", err);
            mSignalledError = true;
            work->workletsProcessed = 1u;
            work->result = C2_CORRUPTED;
            return;
        }
    }"""
new_vpx_dec_call = """    if (inSize) {
        const int64_t tsUs = static_cast<int64_t>(work->input.ordinal.timestamp.peekull());
        if (tsUs >= 0) {
            const uint32_t prevSlot = (mPtsWriteIdx + 7u) & 7u;
            if (mPtsCount == 0u || mPtsRing[prevSlot] != tsUs) {
                mPtsRing[mPtsWriteIdx] = tsUs;
                mPtsWriteIdx = (mPtsWriteIdx + 1u) & 7u;
                if (mPtsCount < 8u) ++mPtsCount;
                if (mPtsCount >= 3u) {
                    int64_t minTs = mPtsRing[0];
                    int64_t maxTs = mPtsRing[0];
                    for (uint32_t k = 1u; k < mPtsCount; ++k) {
                        if (mPtsRing[k] < minTs) minTs = mPtsRing[k];
                        if (mPtsRing[k] > maxTs) maxTs = mPtsRing[k];
                    }
                    const int64_t avgDt = (maxTs - minTs) / static_cast<int64_t>(mPtsCount - 1u);
                    if (avgDt >= 4000 && avgDt <= 23500) {
                        mHighFpsDetected = true;
                    } else if (avgDt >= 27000 && avgDt <= 100000) {
                        mHighFpsDetected = false;
                    }
                }
            }
        }
        if (mMode == MODE_VP9) {
            int targetSkipMode = 0;
            if (mFast1080p60Enabled &&
                static_cast<uint64_t>(mWidth) * static_cast<uint64_t>(mHeight) >= 1440ULL * 800ULL) {
                targetSkipMode = mHighFpsDetected ? 3 : 2;
            }
            if (targetSkipMode != mAppliedSkipLpfMode) {
                if (vpx_codec_control(mCodecCtx, VP9_SET_SKIP_LOOP_FILTER, targetSkipMode) ==
                    VPX_CODEC_OK) {
                    mAppliedSkipLpfMode = targetSkipMode;
                    ALOGI("c2.ct1105.vp9.decoder %ux%u highFps=%d -> skip_lpf_mode=%d",
                          mWidth, mHeight, mHighFpsDetected ? 1 : 0, targetSkipMode);
                }
            }
        }
        uint8_t *bitstream = const_cast<uint8_t *>(rView.data() + inOffset);
        vpx_codec_err_t err = vpx_codec_decode(
                mCodecCtx, bitstream, inSize, &work->input.ordinal.frameIndex, 0);
        rView = mDummyReadView;
        work->input.buffers.clear();
        if (err != VPX_CODEC_OK) {
            if (err == VPX_CODEC_MEM_ERROR) {
                completePendingAsyncOutput(false);
                ALOGE("on2 decoder fatal memory error: %d", err);
                mSignalledError = true;
                work->workletsProcessed = 1u;
                work->result = C2_CORRUPTED;
                return;
            }
            completePendingAsyncOutput(true);
            ALOGW("on2 decoder transient error %d at frame %lld; resyncing",
                  err, work->input.ordinal.frameIndex.peekll());
            if (!eos) {
                fillEmptyWork(work);
                return;
            }
            inSize = 0;
        }
        completePendingAsyncOutput(true);
    }"""
assert old_vpx_dec_call in s, "C2SoftVpxDec decode call mismatch"
s = s.replace(old_vpx_dec_call, new_vpx_dec_call, 1)

assert "uint32_t format = HAL_PIXEL_FORMAT_YV12;" in s
s = s.replace("uint32_t format = HAL_PIXEL_FORMAT_YV12;",
              "uint32_t format = HAL_PIXEL_FORMAT_YCBCR_420_888;", 1)

old_vpx_fetch = """    C2MemoryUsage usage = { C2MemoryUsage::CPU_READ, C2MemoryUsage::CPU_WRITE };
    // We always create a graphic block that is width aligned to 16 and height
    // aligned to 2. We set the correct "crop" value of the image in the call to
    // createGraphicBuffer() by setting the correct image dimensions.
    c2_status_t err = pool->fetchGraphicBlock(align(mWidth, 16),
                                              align(mHeight, 2), format, usage,
                                              &block);"""
new_vpx_fetch = """    if (mMode == MODE_VP9 && mAsyncOutRunning &&
        img->fmt == VPX_IMG_FMT_I420 && work &&
        !(work->input.flags & C2FrameData::FLAG_END_OF_STREAM) &&
        work->input.configUpdate.empty() &&
        work->worklets.front()->output.configUpdate.empty()) {
        completePendingAsyncOutput(true);
        const int fbIdx = ct1105_vp9_acquire_last_show_fb(mCodecCtx);
        if (fbIdx >= 0) {
            {
                std::lock_guard<std::mutex> lock(mAsyncOutMutex);
                mAsyncOutJob = AsyncOutJob{};
                mAsyncOutJob.pool = pool;
                mAsyncOutJob.frameIndex = ((c2_cntr64_t *)img->user_priv)->peekull();
                mAsyncOutJob.fbIdx = fbIdx;
                mAsyncOutJob.width = mWidth;
                mAsyncOutJob.height = mHeight;
                mAsyncOutJob.format = format;
                mAsyncOutJob.srcY = (const uint8_t *)img->planes[VPX_PLANE_Y];
                mAsyncOutJob.srcU = (const uint8_t *)img->planes[VPX_PLANE_U];
                mAsyncOutJob.srcV = (const uint8_t *)img->planes[VPX_PLANE_V];
                mAsyncOutJob.srcYStride = img->stride[VPX_PLANE_Y];
                mAsyncOutJob.srcUStride = img->stride[VPX_PLANE_U];
                mAsyncOutJob.srcVStride = img->stride[VPX_PLANE_V];
                mAsyncOutDone = false;
                mAsyncOutSubmitted = true;
            }
            mAsyncOutActive = true;
            mAsyncOutCv.notify_one();
            return OK;
        }
    }
    completePendingAsyncOutput(true);
    C2MemoryUsage usage = {
        C2AndroidMemoryUsage::HW_COMPOSER_READ | C2AndroidMemoryUsage::HW_TEXTURE_READ,
        C2MemoryUsage::CPU_WRITE
    };
    c2_status_t err = pool->fetchGraphicBlock(align(mWidth, 16),
                                              align(mHeight, 2), format, usage,
                                              &block);
    if (err != C2_OK) {
        C2MemoryUsage swUsage = { C2MemoryUsage::CPU_READ, C2MemoryUsage::CPU_WRITE };
        err = pool->fetchGraphicBlock(align(mWidth, 16),
                                      align(mHeight, 2), format, swUsage, &block);
    }"""
assert old_vpx_fetch in s, "C2SoftVpxDec fetchGraphicBlock mismatch"
s = s.replace(old_vpx_fetch, new_vpx_fetch, 1)

old_vpx_drain = """    while (outputBuffer(pool, work) == OK) {
    }"""
new_vpx_drain = """    completePendingAsyncOutput(true);
    while (outputBuffer(pool, work) == OK) {
    }"""
assert old_vpx_drain in s, "C2SoftVpxDec drainInternal mismatch"
s = s.replace(old_vpx_drain, new_vpx_drain, 1)

old_vpx_conv = """        convertYUV420Planar8ToYV12(dstY, dstU, dstV, srcY, srcU, srcV, srcYStride, srcUStride,
                                   srcVStride, dstYStride, dstVStride, dstVStride, mWidth, mHeight);"""
new_vpx_conv = """        bool copyOk = false;
        if (mMode == MODE_VP9 && !mConverterThreads.empty() &&
            static_cast<uint64_t>(mWidth) * static_cast<uint64_t>(mHeight) >= 1280ULL * 720ULL &&
            mHeight >= 16u) {
            const int midRow = static_cast<int>((mHeight / 2u) & ~1u);
            bool topOk = false;
            bool bottomOk = false;
            {
                Mutexed<ConversionQueue>::Locked queue(*mQueue);
                CHECK_EQ(0u, queue->numPending);
                bool *okPtr = &bottomOk;
                queue->entries.push_back(
                    [okPtr, srcY, srcYStride, srcU, srcUStride, srcV, srcVStride,
                     &layout, dstY, dstU, dstV, width = static_cast<int>(mWidth),
                     height = static_cast<int>(mHeight), midRow] {
                        *okPtr = ct1105::copyYuv420SliceTo420(
                            srcY, srcYStride, srcU, srcUStride, srcV, srcVStride,
                            layout, dstY, dstU, dstV, width, height, midRow, height);
                    });
                queue->numPending = 1u;
                queue->cond.signal();
                queue.unlock();

                topOk = ct1105::copyYuv420SliceTo420(
                    srcY, srcYStride, srcU, srcUStride, srcV, srcVStride,
                    layout, dstY, dstU, dstV,
                    static_cast<int>(mWidth), static_cast<int>(mHeight),
                    0, midRow);

                queue.lock();
                while (queue->numPending > 0u) {
                    queue.waitForCondition(queue->cond);
                }
            }
            copyOk = topOk && bottomOk;
            if (copyOk) {
                ct1105::padBottomRows420(layout, dstY, dstU, dstV, mWidth, mHeight, wView.height());
            }
        } else {
            copyOk = ct1105::copyYuv8To420(
                ct1105::Sampling::Yuv420, srcY, srcYStride, srcU, srcUStride,
                srcV, srcVStride, layout, dstY, dstU, dstV, mWidth, mHeight);
            if (copyOk) {
                ct1105::padBottomRows420(layout, dstY, dstU, dstV, mWidth, mHeight, wView.height());
            }
        }
        if (!copyOk) {
            ALOGE("Unsupported VP9 8-bit output layout");
            mSignalledError = true;
            work->workletsProcessed = 1u;
            work->result = C2_CORRUPTED;
            return BAD_VALUE;
        }"""
assert old_vpx_conv in s, "C2SoftVpxDec convert mismatch"
s = s.replace(old_vpx_conv, new_vpx_conv, 1)

idx_fac = s.index("class C2SoftVpxFactory : public C2ComponentFactory {")
s = s[:idx_fac] + """void C2SoftVpxDec::startAsyncOutputWorker() {
    std::lock_guard<std::mutex> lock(mAsyncOutMutex);
    if (mAsyncOutRunning) return;
    mAsyncOutStop = false;
    mAsyncOutSubmitted = false;
    mAsyncOutDone = false;
    mAsyncOutRunning = true;
    mAsyncOutThread = std::thread(&C2SoftVpxDec::asyncOutputThreadLoop, this);
}

void C2SoftVpxDec::stopAsyncOutputWorker() {
    std::thread toJoin;
    {
        std::lock_guard<std::mutex> lock(mAsyncOutMutex);
        if (!mAsyncOutRunning) return;
        mAsyncOutStop = true;
        mAsyncOutRunning = false;
        toJoin = std::move(mAsyncOutThread);
    }
    mAsyncOutCv.notify_all();
    if (toJoin.joinable()) {
        toJoin.join();
    }
}

void C2SoftVpxDec::asyncOutputThreadLoop() {
    (void)setpriority(PRIO_PROCESS, 0, ANDROID_PRIORITY_VIDEO);
    while (true) {
        AsyncOutJob job;
        {
            std::unique_lock<std::mutex> lock(mAsyncOutMutex);
            mAsyncOutCv.wait(lock, [this] { return mAsyncOutStop || mAsyncOutSubmitted; });
            if (mAsyncOutStop) return;
            job = mAsyncOutJob;
            mAsyncOutSubmitted = false;
        }

        std::shared_ptr<C2GraphicBlock> block;
        C2MemoryUsage usage = {
            C2AndroidMemoryUsage::HW_COMPOSER_READ | C2AndroidMemoryUsage::HW_TEXTURE_READ,
            C2MemoryUsage::CPU_WRITE
        };
        c2_status_t err = job.pool->fetchGraphicBlock(
            align(job.width, 16), align(job.height, 2), job.format, usage, &block);
        if (err != C2_OK) {
            C2MemoryUsage swUsage = { C2MemoryUsage::CPU_READ, C2MemoryUsage::CPU_WRITE };
            err = job.pool->fetchGraphicBlock(
                align(job.width, 16), align(job.height, 2), job.format, swUsage, &block);
        }
        if (err == C2_OK && block) {
            C2GraphicView wView = block->map().get();
            if (wView.error() != C2_OK) {
                err = C2_CORRUPTED;
            } else {
                uint8_t *dstY = const_cast<uint8_t *>(wView.data()[C2PlanarLayout::PLANE_Y]);
                uint8_t *dstU = const_cast<uint8_t *>(wView.data()[C2PlanarLayout::PLANE_U]);
                uint8_t *dstV = const_cast<uint8_t *>(wView.data()[C2PlanarLayout::PLANE_V]);
                C2PlanarLayout layout = wView.layout();
                bool copyOk = false;
                if (!mConverterThreads.empty() &&
                    static_cast<uint64_t>(job.width) * static_cast<uint64_t>(job.height) >= 1280ULL * 720ULL &&
                    job.height >= 16u) {
                    const int midRow = static_cast<int>((job.height / 2u) & ~1u);
                    bool topOk = false;
                    bool bottomOk = false;
                    {
                        Mutexed<ConversionQueue>::Locked queue(*mQueue);
                        CHECK_EQ(0u, queue->numPending);
                        bool *okPtr = &bottomOk;
                        queue->entries.push_back(
                            [okPtr, srcY = job.srcY, srcYStride = job.srcYStride,
                             srcU = job.srcU, srcUStride = job.srcUStride,
                             srcV = job.srcV, srcVStride = job.srcVStride,
                             &layout, dstY, dstU, dstV,
                             width = static_cast<int>(job.width),
                             height = static_cast<int>(job.height), midRow] {
                                *okPtr = ct1105::copyYuv420SliceTo420(
                                    srcY, srcYStride, srcU, srcUStride, srcV, srcVStride,
                                    layout, dstY, dstU, dstV, width, height, midRow, height);
                            });
                        queue->numPending = 1u;
                        queue->cond.signal();
                        queue.unlock();

                        topOk = ct1105::copyYuv420SliceTo420(
                            job.srcY, job.srcYStride, job.srcU, job.srcUStride,
                            job.srcV, job.srcVStride, layout, dstY, dstU, dstV,
                            static_cast<int>(job.width), static_cast<int>(job.height), 0, midRow);

                        queue.lock();
                        while (queue->numPending > 0u) {
                            queue.waitForCondition(queue->cond);
                        }
                    }
                    copyOk = topOk && bottomOk;
                } else {
                    copyOk = ct1105::copyYuv8To420(
                        ct1105::Sampling::Yuv420,
                        job.srcY, job.srcYStride, job.srcU, job.srcUStride,
                        job.srcV, job.srcVStride, layout, dstY, dstU, dstV,
                        job.width, job.height);
                }
                if (copyOk) {
                    ct1105::padBottomRows420(
                        layout, dstY, dstU, dstV, job.width, job.height, wView.height());
                } else {
                    err = C2_CORRUPTED;
                }
            }
        }

        {
            std::lock_guard<std::mutex> lock(mAsyncOutMutex);
            mAsyncOutJob.outBlock = (err == C2_OK) ? std::move(block) : nullptr;
            mAsyncOutJob.status = err;
            mAsyncOutDone = true;
        }
        mAsyncOutCv.notify_all();
    }
}

void C2SoftVpxDec::completePendingAsyncOutput(bool deliver) {
    if (!mAsyncOutActive) return;
    AsyncOutJob finished;
    {
        std::unique_lock<std::mutex> lock(mAsyncOutMutex);
        mAsyncOutCv.wait(lock, [this] { return mAsyncOutDone; });
        finished = std::move(mAsyncOutJob);
        mAsyncOutJob = AsyncOutJob{};
        mAsyncOutDone = false;
    }
    mAsyncOutActive = false;
    if (mCodecCtx && finished.fbIdx >= 0) {
        ct1105_vp9_release_fb(mCodecCtx, finished.fbIdx);
    }
    if (deliver) {
        if (finished.status == C2_OK && finished.outBlock) {
            std::shared_ptr<C2Buffer> buffer = createGraphicBuffer(
                std::move(finished.outBlock), C2Rect(finished.width, finished.height));
            finish(finished.frameIndex, [buffer](const std::unique_ptr<C2Work> &w) {
                w->worklets.front()->output.flags = (C2FrameData::flags_t)0;
                w->worklets.front()->output.buffers.clear();
                w->worklets.front()->output.buffers.push_back(buffer);
                w->worklets.front()->output.ordinal = w->input.ordinal;
                w->workletsProcessed = 1u;
                w->result = C2_OK;
            });
        } else {
            finish(finished.frameIndex, [](const std::unique_ptr<C2Work> &w) {
                fillEmptyWork(w);
            });
        }
    }
}

class C2SoftVpxFactory : public C2ComponentFactory {
public:
    explicit C2SoftVpxFactory(std::shared_ptr<C2ReflectorHelper> helper)
        : mHelper(std::move(helper)) {}

    c2_status_t createComponent(
            c2_node_id_t id,
            std::shared_ptr<C2Component>* const component,
            std::function<void(C2Component*)> deleter) override {
        *component = std::shared_ptr<C2Component>(
            new C2SoftVpxDec(COMPONENT_NAME, id,
                             std::make_shared<C2SoftVpxDec::IntfImpl>(mHelper)),
            deleter);
        return C2_OK;
    }

    c2_status_t createInterface(
            c2_node_id_t id,
            std::shared_ptr<C2ComponentInterface>* const interface,
            std::function<void(C2ComponentInterface*)> deleter) override {
        *interface = std::shared_ptr<C2ComponentInterface>(
            new SimpleInterface<C2SoftVpxDec::IntfImpl>(
                COMPONENT_NAME, id,
                std::make_shared<C2SoftVpxDec::IntfImpl>(mHelper)),
            deleter);
        return C2_OK;
    }

    ~C2SoftVpxFactory() override = default;

private:
    std::shared_ptr<C2ReflectorHelper> mHelper;
};

}  // namespace android

extern "C" ::C2ComponentFactory* CreateCt1105LibvpxVp9Factory(
        const std::shared_ptr<C2ReflectorHelper>& helper) {
    return new ::android::C2SoftVpxFactory(helper);
}
"""
vpx_p.write_text(s)
PY

SIMD_A53_FLAGS=(
  -march=armv8-a+crc
  -mtune=cortex-a53
  -mfpu=crypto-neon-fp-armv8
  -marm
  -O3
  -fno-sanitize=all
  -fPIE
  -DNDEBUG
)

run_batch() {
  local max_jobs=8
  while [ "$(jobs -rp | wc -l)" -ge "$max_jobs" ]; do
    wait -n || true
  done
}

# 3a. Compile libavcdec (ARMv8-A Cortex-A53 SIMD + cond-wait worker sleep)
echo "[guest] Compiling libavcdec (Cortex-A53 ARMv8-A SIMD)..."
AVC_SRCS=(
  common/ih264_buf_mgr.c common/ih264_chroma_intra_pred_filters.c
  common/ih264_deblk_edge_filters.c common/ih264_disp_mgr.c
  common/ih264_ihadamard_scaling.c common/ih264_inter_pred_filters.c
  common/ih264_iquant_itrans_recon.c common/ih264_luma_intra_pred_filters.c
  common/ih264_mem_fns.c common/ih264_padding.c common/ih264_weighted_pred.c
  common/ithread.c
  decoder/ih264d_api.c decoder/ih264d_bitstrm.c decoder/ih264d_cabac.c
  decoder/ih264d_cabac_init_tables.c decoder/ih264d_compute_bs.c
  decoder/ih264d_deblocking.c decoder/ih264d_dpb_mgr.c decoder/ih264d_format_conv.c
  decoder/ih264d_function_selector_generic.c decoder/ih264d_inter_pred.c
  decoder/ih264d_mb_utils.c decoder/ih264d_mvpred.c decoder/ih264d_nal.c
  decoder/ih264d_parse_bslice.c decoder/ih264d_parse_cabac.c decoder/ih264d_parse_cavlc.c
  decoder/ih264d_parse_headers.c decoder/ih264d_parse_islice.c
  decoder/ih264d_parse_mb_header.c decoder/ih264d_parse_pslice.c
  decoder/ih264d_parse_slice.c decoder/ih264d_process_bslice.c
  decoder/ih264d_process_intra_mb.c decoder/ih264d_process_pslice.c
  decoder/ih264d_quant_scaling.c decoder/ih264d_sei.c decoder/ih264d_tables.c
  decoder/ih264d_thread_compute_bs.c decoder/ih264d_thread_parse_decode.c
  decoder/ih264d_utils.c decoder/ih264d_vui.c
  common/arm/ih264_arm_memory_barrier.s
  decoder/arm/ih264d_function_selector.c
  decoder/arm/ih264d_function_selector_a9q.c
  common/arm/ih264_deblk_chroma_a9.s common/arm/ih264_deblk_luma_a9.s
  common/arm/ih264_default_weighted_pred_a9q.s common/arm/ih264_ihadamard_scaling_a9.s
  common/arm/ih264_inter_pred_chroma_a9q.s
  common/arm/ih264_inter_pred_filters_luma_horz_a9q.s
  common/arm/ih264_inter_pred_filters_luma_vert_a9q.s
  common/arm/ih264_inter_pred_luma_copy_a9q.s
  common/arm/ih264_inter_pred_luma_horz_hpel_vert_hpel_a9q.s
  common/arm/ih264_inter_pred_luma_horz_hpel_vert_qpel_a9q.s
  common/arm/ih264_inter_pred_luma_horz_qpel_a9q.s
  common/arm/ih264_inter_pred_luma_horz_qpel_vert_hpel_a9q.s
  common/arm/ih264_inter_pred_luma_horz_qpel_vert_qpel_a9q.s
  common/arm/ih264_inter_pred_luma_vert_qpel_a9q.s
  common/arm/ih264_intra_pred_chroma_a9q.s
  common/arm/ih264_intra_pred_luma_16x16_a9q.s
  common/arm/ih264_intra_pred_luma_4x4_a9q.s
  common/arm/ih264_intra_pred_luma_8x8_a9q.s
  common/arm/ih264_iquant_itrans_recon_a9.s
  common/arm/ih264_iquant_itrans_recon_dc_a9.s
  common/arm/ih264_padding_neon.s
  common/arm/ih264_weighted_bi_pred_a9q.s
  common/arm/ih264_weighted_pred_a9q.s
)

idx=0
pids=()
for f in "${AVC_SRCS[@]}"; do
  obj="$T/obj/c2/avc_${idx}_${f//\//_}.o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang" "${BASE_SYSLIB_FLAGS[@]}" "${SIMD_A53_FLAGS[@]}" \
    -DANDROID -DARM -DDEFAULT_ARCH=D_ARCH_ARM_A9Q \
    -I"$T/src/libavc/common" -I"$T/src/libavc/decoder" \
    -I"$T/src/libavc/common/arm" -I"$T/src/libavc/decoder/arm" \
    -Wno-unused-variable -Wno-null-pointer-arithmetic -Wno-unused-parameter \
    -c "$T/src/libavc/$f" -o "$obj" &
  pids+=($!)
  if [ "${#pids[@]}" -ge 8 ]; then
    for p in "${pids[@]}"; do wait "$p"; done
    pids=()
  fi
done
for p in "${pids[@]}"; do wait "$p"; done

# 3b. Compile libhevcdec (ARMv8-A Cortex-A53 SIMD, omitting duplicate ithread.c)
echo "[guest] Compiling libhevcdec (Cortex-A53 ARMv8-A SIMD)..."
HEVC_SRCS=(
  common/ihevc_buf_mgr.c common/ihevc_cabac_tables.c
  common/ihevc_chroma_intra_pred_filters.c common/ihevc_chroma_iquant_itrans_recon.c
  common/ihevc_chroma_iquant_recon.c common/ihevc_chroma_itrans_recon.c
  common/ihevc_chroma_itrans_recon_16x16.c common/ihevc_chroma_itrans_recon_8x8.c
  common/ihevc_chroma_recon.c common/ihevc_common_tables.c
  common/ihevc_deblk_edge_filter.c common/ihevc_deblk_tables.c
  common/ihevc_disp_mgr.c common/ihevc_dpb_mgr.c
  common/ihevc_inter_pred_filters.c common/ihevc_intra_pred_filters.c
  common/ihevc_iquant_itrans_recon.c common/ihevc_iquant_recon.c
  common/ihevc_itrans.c common/ihevc_itrans_recon.c
  common/ihevc_itrans_recon_16x16.c common/ihevc_itrans_recon_32x32.c
  common/ihevc_itrans_recon_8x8.c common/ihevc_mem_fns.c
  common/ihevc_padding.c common/ihevc_quant_tables.c
  common/ihevc_recon.c common/ihevc_sao.c
  common/ihevc_trans_tables.c common/ihevc_weighted_pred.c
  decoder/ihevcd_api.c decoder/ihevcd_bitstream.c
  decoder/ihevcd_boundary_strength.c decoder/ihevcd_cabac.c
  decoder/ihevcd_common_tables.c decoder/ihevcd_deblk.c
  decoder/ihevcd_decode.c decoder/ihevcd_fmt_conv.c
  decoder/ihevcd_get_mv.c decoder/ihevcd_ilf_padding.c
  decoder/ihevcd_inter_pred.c decoder/ihevcd_intra_pred_mode_prediction.c
  decoder/ihevcd_iquant_itrans_recon_ctb.c decoder/ihevcd_itrans_recon_dc.c
  decoder/ihevcd_job_queue.c decoder/ihevcd_mv_merge.c
  decoder/ihevcd_mv_pred.c decoder/ihevcd_nal.c
  decoder/ihevcd_parse_headers.c decoder/ihevcd_parse_residual.c
  decoder/ihevcd_parse_slice.c decoder/ihevcd_parse_slice_header.c
  decoder/ihevcd_process_slice.c decoder/ihevcd_ref_list.c
  decoder/ihevcd_sao.c decoder/ihevcd_utils.c decoder/ihevcd_version.c
  decoder/arm/ihevcd_function_selector.c
  decoder/arm/ihevcd_function_selector_noneon.c
  common/arm/ihevc_deblk_chroma_horz.s common/arm/ihevc_deblk_chroma_vert.s
  common/arm/ihevc_deblk_luma_horz.s common/arm/ihevc_deblk_luma_vert.s
  common/arm/ihevc_inter_pred_chroma_copy.s common/arm/ihevc_inter_pred_chroma_copy_w16out.s
  common/arm/ihevc_inter_pred_chroma_horz.s common/arm/ihevc_inter_pred_chroma_horz_w16out.s
  common/arm/ihevc_inter_pred_chroma_vert.s common/arm/ihevc_inter_pred_chroma_vert_w16inp.s
  common/arm/ihevc_inter_pred_chroma_vert_w16inp_w16out.s
  common/arm/ihevc_inter_pred_chroma_vert_w16out.s
  common/arm/ihevc_inter_pred_filters_luma_horz.s
  common/arm/ihevc_inter_pred_filters_luma_vert.s
  common/arm/ihevc_inter_pred_filters_luma_vert_w16inp.s
  common/arm/ihevc_inter_pred_luma_copy.s common/arm/ihevc_inter_pred_luma_copy_w16out.s
  common/arm/ihevc_inter_pred_luma_horz_w16out.s
  common/arm/ihevc_inter_pred_luma_vert_w16inp_w16out.s
  common/arm/ihevc_intra_pred_chroma_dc.s common/arm/ihevc_intra_pred_chroma_horz.s
  common/arm/ihevc_intra_pred_chroma_mode2.s common/arm/ihevc_intra_pred_chroma_mode_18_34.s
  common/arm/ihevc_intra_pred_chroma_mode_27_to_33.s
  common/arm/ihevc_intra_pred_chroma_mode_3_to_9.s
  common/arm/ihevc_intra_pred_chroma_planar.s common/arm/ihevc_intra_pred_chroma_ver.s
  common/arm/ihevc_intra_pred_filters_chroma_mode_11_to_17.s
  common/arm/ihevc_intra_pred_filters_chroma_mode_19_to_25.s
  common/arm/ihevc_intra_pred_filters_luma_mode_11_to_17.s
  common/arm/ihevc_intra_pred_filters_luma_mode_19_to_25.s
  common/arm/ihevc_intra_pred_filters_neon_intr.c
  common/arm/ihevc_intra_pred_luma_dc.s common/arm/ihevc_intra_pred_luma_horz.s
  common/arm/ihevc_intra_pred_luma_mode2.s common/arm/ihevc_intra_pred_luma_mode_18_34.s
  common/arm/ihevc_intra_pred_luma_mode_27_to_33.s
  common/arm/ihevc_intra_pred_luma_mode_3_to_9.s
  common/arm/ihevc_intra_pred_luma_planar.s common/arm/ihevc_intra_pred_luma_vert.s
  common/arm/ihevc_intra_ref_substitution_a9q.c
  common/arm/ihevc_itrans_recon_16x16.s common/arm/ihevc_itrans_recon_32x32.s
  common/arm/ihevc_itrans_recon_4x4.s common/arm/ihevc_itrans_recon_4x4_ttype1.s
  common/arm/ihevc_itrans_recon_8x8.s
  common/arm/ihevc_mem_fns.s common/arm/ihevc_padding.s
  common/arm/ihevc_sao_band_offset_chroma.s common/arm/ihevc_sao_band_offset_luma.s
  common/arm/ihevc_sao_edge_offset_class0.s common/arm/ihevc_sao_edge_offset_class0_chroma.s
  common/arm/ihevc_sao_edge_offset_class1.s common/arm/ihevc_sao_edge_offset_class1_chroma.s
  common/arm/ihevc_sao_edge_offset_class2.s common/arm/ihevc_sao_edge_offset_class2_chroma.s
  common/arm/ihevc_sao_edge_offset_class3.s common/arm/ihevc_sao_edge_offset_class3_chroma.s
  common/arm/ihevc_weighted_pred_bi.s common/arm/ihevc_weighted_pred_bi_default.s
  common/arm/ihevc_weighted_pred_neon_intr.c common/arm/ihevc_weighted_pred_uni.s
  decoder/arm/ihevcd_fmt_conv_420sp_to_420p.s
  decoder/arm/ihevcd_fmt_conv_420sp_to_420sp.s
  decoder/arm/ihevcd_fmt_conv_420sp_to_rgba8888.s
  decoder/arm/ihevcd_function_selector_a9q.c
  decoder/arm/ihevcd_itrans_recon_dc_chroma.s
  decoder/arm/ihevcd_itrans_recon_dc_luma.s
)

pids=()
for f in "${HEVC_SRCS[@]}"; do
  obj="$T/obj/c2/hevc_${idx}_${f//\//_}.o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang" "${BASE_SYSLIB_FLAGS[@]}" "${SIMD_A53_FLAGS[@]}" \
    -D_LIB -DANDROID -DDISABLE_SEI -DDISABLE_NEONINTR -DARM -DARMGCC \
    -DDEFAULT_ARCH=D_ARCH_ARM_A9Q \
    -I"$T/src/libhevc/common" -I"$T/src/libhevc/decoder" \
    -I"$T/src/libhevc/common/arm" -I"$T/src/libhevc/decoder/arm" \
    -Wno-constant-conversion -Wno-unused-parameter -Wno-unused-variable \
    -c "$T/src/libhevc/$f" -o "$obj" &
  pids+=($!)
  if [ "${#pids[@]}" -ge 8 ]; then
    for p in "${pids[@]}"; do wait "$p"; done
    pids=()
  fi
done
for p in "${pids[@]}"; do wait "$p"; done

# 3c. Extract exact libvpx_arm_neon_{c,asm}_srcs from Android.bp and compile with Cortex-A53 SIMD
echo "[guest] Compiling libvpx (Cortex-A53 ARMv8-A NEON)..."
mapfile -t VPX_SRCS < <(python3 - "$T/src/libvpx/Android.bp" <<'PY'
from pathlib import Path
import re, sys
txt = Path(sys.argv[1]).read_text()
for name in ("libvpx_arm_neon_c_srcs", "libvpx_arm_neon_asm_srcs"):
    m = re.search(rf"{name}\s*=\s*\[(.*?)\]", txt, re.S)
    assert m, f"Missing {name}"
    for item in re.findall(r'"([^"]+)"', m.group(1)):
        print(item)
PY
)

pids=()
for f in "${VPX_SRCS[@]}"; do
  obj="$T/obj/c2/vpx_${idx}_${f//\//_}.o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang" "${BASE_SYSLIB_FLAGS[@]}" "${SIMD_A53_FLAGS[@]}" \
    -DANDROID -DHAVE_CONFIG_H=vpx_config.h \
    -I"$T/src/libvpx/config/arm-neon" -I"$T/src/libvpx/config" -I"$T/src/libvpx" \
    -Wno-unused-parameter -Wno-sign-compare -Wno-conversion \
    -c "$T/src/libvpx/$f" -o "$obj" &
  pids+=($!)
  if [ "${#pids[@]}" -ge 8 ]; then
    for p in "${pids[@]}"; do wait "$p"; done
    pids=()
  fi
done
for p in "${pids[@]}"; do wait "$p"; done

# 3d. Compile Codec2 AIDL HAL runtime + SimpleC2Component/Interface + 5 decoders + service
echo "[guest] Compiling Codec2 V1 AIDL store + 5 CT1105-SB decoders..."
# Keep Codec2 assertion paths independent of the temporary build directory.
C2_INC=(
  "-ffile-prefix-map=$T=/ct1105/c2"
  -I"$T/src/c2/decoders"
  -I"$T/src/c2/base/include"
  -I"$T/src/c2/aidl_hal/include"
  -I"$T/src/libvpx/config/arm-neon"
  -I"$T/src/libvpx"
  -I"/source/frameworks/native/headers/media_plugin"
  -I"/source/frameworks/native/headers/media_plugin/media/openmax"
  -I"/source/frameworks/av/media/codec2/core/include"
  -I"/source/frameworks/av/media/codec2/vndk/include"
  -I"/source/frameworks/av/media/codec2/vndk/internal"
  -I"/source/frameworks/av/media/codec2/hal/common/include"
  -I"/source/frameworks/av/media/codec2/sfplugin/utils"
  -I"/source/frameworks/av/media/module/foundation/include"
  -I"/source/frameworks/av/media/libstagefright/foundation/include"
  -I"/source/frameworks/av/media/libstagefright/include"
  -I"/source/frameworks/av/include"
  -I"/source/frameworks/av/media/module/bufferpool/2.0/include"
  -I"/source/hardware/interfaces/media/bufferpool/aidl/default/include"
  -I"/source/system/libfmq/include"
  -I"/source/system/libfmq/base"
  -I"$W_PERSIST/src/ffmpeg/include"
  -I"/source/external/libyuv/files/include"
  -I"/source/external/libyuv/include"
  "${COMMON_SYS_INC[@]}"
  -I"$W_PERSIST/src/dav1d"
  -I"$W_PERSIST/src/dav1d/include"
)

C2_HAL_SRCS=(
  "$T/src/c2/AidlNativeHandle.cpp"
  "$T/src/c2/ct1105_c2_service.cpp"
  "$T/src/c2/decoders/ct1105_c2_ffmpeg_dec.cpp"
  "$T/src/c2/base/SimpleC2Component.cpp"
  "$T/src/c2/base/SimpleC2Interface.cpp"
  "$T/src/c2/aidl_hal/BufferTypes.cpp"
  "$T/src/c2/aidl_hal/Component.cpp"
  "$T/src/c2/aidl_hal/ComponentInterface.cpp"
  "$T/src/c2/aidl_hal/ComponentStore.cpp"
  "$T/src/c2/aidl_hal/Configurable.cpp"
  "$T/src/c2/aidl_hal/InputBufferManager.cpp"
  "$T/src/c2/aidl_hal/InputSink.cpp"
  "$T/src/c2/aidl_hal/ParamTypes.cpp"
  "$T/src/c2/decoders/C2SoftAvcDec.cpp"
  "$T/src/c2/decoders/C2SoftHevcDec.cpp"
  "$T/src/c2/decoders/C2SoftVpxDec.cpp"
  "$T/src/c2/decoders/C2SoftDav1dDec.cpp"
)

pids=()
for src_file in "${C2_HAL_SRCS[@]}"; do
  obj="$T/obj/c2/hal_${idx}_$(basename "$src_file" .cpp).o"
  idx=$((idx + 1))
  # libavc and libhevc both export iv.h and ivd.h with different ABIs.
  codec_flags=()
  case "${src_file##*/}" in
    C2SoftAvcDec.cpp) codec=libavc ;;
    C2SoftHevcDec.cpp) codec=libhevc ;;
    ct1105_c2_ffmpeg_dec.cpp) codec=; codec_flags=(-I"$W_PERSIST/src/hevc-vdec") ;;
    *) codec= ;;
  esac
  if [[ -n $codec ]]; then
    codec_flags=(-I"$T/src/$codec/common" -I"$T/src/$codec/decoder"
                 -MMD -MF "$T/obj/c2/$codec-wrapper.d")
  fi
  "$CLANG_DIR/bin/clang++" "${BASE_SYSLIB_FLAGS[@]}" "${BASE_CXX_STD_INC[@]}" -std=c++20 \
    "${SIMD_A53_FLAGS[@]}" \
    -DANDROID -DBACKEND_NDK -DNO_C2_INPUT_SURFACE -D__ANDROID_APEX__ -DKEEP_THREADS_ACTIVE=1 \
    -DVP9 \
    "${codec_flags[@]}" "${C2_INC[@]}" \
    -Wno-invalid-specialization -Wno-deprecated-anon-enum-enum-conversion \
    -Wno-unused-parameter -Wno-deprecated-declarations -Wno-sign-compare \
    -c "$src_file" -o "$obj" &
  pids+=($!)
  if [ "${#pids[@]}" -ge 8 ]; then
    for p in "${pids[@]}"; do wait "$p"; done
    pids=()
  fi
done
for p in "${pids[@]}"; do wait "$p"; done

# Check the actual dependencies emitted by the two wrapper compilations.
for codec_header in libavc/decoder libhevc/common; do
  depfile="$T/obj/c2/${codec_header%/*}-wrapper.d"
  for header in iv.h ivd.h; do
    grep -Fq "$T/src/$codec_header/$header" "$depfile" || {
      echo "Missing $codec_header/$header in $depfile" >&2
      exit 1
    }
  done
done

"$CLANG_DIR/bin/clang++" "${BASE_SYSLIB_FLAGS[@]}" \
  -march=armv8-a+crc -mtune=cortex-a53 -mfpu=crypto-neon-fp-armv8 -marm -pie -nostdlib++ \
  -L"$T/syslib" -Wl,--gc-sections,-s,--build-id=sha1 \
  "$T/obj/c2/"*.o \
  "$W_PERSIST/src/dav1d/libdav1d.a" \
  "$W_PERSIST/src/hevc-vdec/metadata/armv7/ct_hevc_stream.o" \
  "$W_PERSIST/src/ffmpeg/lib/libavcodec.a" \
  "$W_PERSIST/src/ffmpeg/lib/libavutil.a" \
  -l:android.hardware.media.c2-V1-ndk.so \
  -l:android.hardware.media.bufferpool2-V2-ndk.so \
  -l:android.hardware.common-V2-ndk.so \
  -lcodec2 -lcodec2_hal_common -lcodec2_vndk \
  -lsfplugin_ccodec_utils -lstagefright_aidl_bufferpool2 \
  -l:libstagefright_bufferpool@2.0.1.so -lstagefright_foundation \
  -lyuv -lui -lnativewindow -lhidlbase \
  -lbase -lbinder_ndk -lcutils -llog -lutils \
  -lc++ -lc -lm -ldl \
  -o "$T/out/c2_hal"

install -m 0755 "$W_PERSIST/src/dav1d/ct1105-dav1d64" "$T/out/ct1105-dav1d64"
echo "[guest] Built c2_hal ($(stat -c%s "$T/out/c2_hal") B)"
fi

# ==============================================================================
# PART 4: Automated Dynamic Symbol Closure Verification
# ==============================================================================
echo "[guest] Checking dynamic symbol closure..."
python3 - "$CLANG_DIR/bin/llvm-readelf" "$T/out" "$SYS_EXT" "$HWC_ONLY" <<'PY'
from pathlib import Path
import re, subprocess, sys

readelf = sys.argv[1]
out_dir = Path(sys.argv[2])
sys_ext = Path(sys.argv[3])
search_dirs = [
    out_dir,
    sys_ext / "lib",
    sys_ext / "lib/bootstrap",
    sys_ext / "vendor/lib",
    Path("/work/ct1105-bt-hal-20261130/sysroot/usr/lib/arm-linux-androideabi/31"),
]

def find_lib(name: str) -> Path:
    for d in search_dirs:
        p = d / name
        if p.is_file():
            return p
    raise FileNotFoundError(f"Missing runtime DT_NEEDED library: {name}")

sym_re = re.compile(r"^\s*\d+:\s+[0-9a-fA-F]+\s+\d+\s+\S+\s+(\S+)\s+\S+\s+(\S+)\s+(\S+)")

def parse_elf(path: Path):
    dyn = subprocess.check_output([readelf, "-d", str(path)], text=True)
    needed = re.findall(r"\(NEEDED\)\s+Shared library:\s+\[([^\]]+)\]", dyn)
    syms = subprocess.check_output([readelf, "-Ws", "--dyn-syms", str(path)], text=True)
    undef, defined = set(), set()
    for line in syms.splitlines():
        m = sym_re.match(line)
        if not m:
            continue
        bind, ndx, raw_name = m.groups()
        name = raw_name.split("@")[0]
        if not name:
            continue
        if ndx == "UND":
            if bind != "WEAK":
                undef.add(name)
        else:
            defined.add(name)
    return needed, undef, defined

targets = ("hwc3",) if sys.argv[4] == "1" else ("m.so", "hwc3", "c2_hal", "ct1105-dav1d64")
for target_name in targets:
    target = out_dir / target_name
    needed, undef, defined = parse_elf(target)
    if target_name == "ct1105-dav1d64":
        headers = subprocess.check_output([readelf, "-h", "-l", str(target)], text=True)
        if "ELF64" not in headers or "AArch64" not in headers or "INTERP" in headers or needed:
            raise SystemExit("Expected a static AArch64 dav1d worker")
    visited = set()
    queue = list(needed)
    exported = set(defined)
    while queue:
        dep = queue.pop(0)
        if dep in visited:
            continue
        visited.add(dep)
        # Bionic libc/libdl/libm stubs live in sysroot for link-time; also check real system if present
        dep_path = find_lib(dep)
        sub_needed, _, sub_def = parse_elf(dep_path)
        exported |= sub_def
        for s in sub_needed:
            if s not in visited:
                queue.append(s)
    missing = sorted(undef - exported)
    print(f"[closure] {target_name}: NEEDED={len(needed)} transitive_libs={len(visited)} undef={len(undef)} missing={len(missing)}")
    if missing:
        raise SystemExit(f"FATAL: {target_name} has unresolved symbols: {missing[:20]}")

if sys.argv[4] == "1":
    sys.exit(0)

# Verify m.so exports a superset of original libminigbm_gralloc.so public symbols
_, _, orig_m_def = parse_elf(sys_ext / "vendor/lib/libminigbm_gralloc.so")
_, _, new_m_def = parse_elf(out_dir / "m.so")
missing_m_exports = sorted(orig_m_def - new_m_def)
print(f"[abi] m.so exported={len(new_m_def)} orig_exported={len(orig_m_def)} missing_exports={len(missing_m_exports)}")
if missing_m_exports:
    raise SystemExit(f"FATAL: m.so missing original exports: {missing_m_exports[:20]}")
PY

if [[ $HWC_ONLY == 1 ]]; then
  cp "$T/out/hwc3" "$W_PERSIST/out/"
else
  cp "$T/out/m.so" "$T/out/hwc3" "$T/out/c2_hal" "$T/out/ct1105-dav1d64" "$W_PERSIST/out/"
fi
ls -lh "$W_PERSIST/out/"
GUEST_EOF

echo "[2/2] Copying v7 $BUILD_LABEL to $OUT_HOST..."
if [[ $HWC_ONLY == 1 ]]; then
  install -m 0755 "$WORK_HOST/out/hwc3" "$OUT_HOST/hwc3"
  shasum -a 256 "$OUT_HOST/hwc3"
  exit 0
fi
cp "$WORK_HOST/out/m.so" "$OUT_HOST/m.so"
cp "$WORK_HOST/out/hwc3" "$OUT_HOST/hwc3"
cp "$WORK_HOST/out/c2_hal" "$OUT_HOST/c2_hal"
install -m 0755 "$WORK_HOST/out/ct1105-dav1d64" "$OUT_HOST/ct1105-dav1d64"
chmod 0644 "$OUT_HOST/m.so"
chmod 0755 "$OUT_HOST/hwc3" "$OUT_HOST/c2_hal"
ls -lh "$OUT_HOST/"
shasum -a 256 "$OUT_HOST/m.so" "$OUT_HOST/hwc3" "$OUT_HOST/c2_hal" "$OUT_HOST/ct1105-dav1d64"
echo "[DONE] Built and verified v7 m.so, hwc3, c2_hal and ct1105-dav1d64!"
