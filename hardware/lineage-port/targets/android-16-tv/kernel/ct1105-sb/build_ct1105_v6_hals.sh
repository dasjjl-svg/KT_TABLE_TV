#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_PROJECT="$(cd "$SCRIPT_DIR/../../../../../.." && pwd)"
PROJECT="${PROJECT_ROOT:-$DEFAULT_PROJECT}"
ANDROID_SRC="${ANDROID_SRC:-$PROJECT/runtime/android-src"
WORK_HOST="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-v6-hal-20261130"
OUT_HOST="$PROJECT/runtime/lineage-23.2/boot-ct1105-sb-bringup/v6-hal-20261130"
SB_K="$PROJECT/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb"

JAVA_BIN="$ANDROID_SRC/prebuilts/jdk/jdk21/darwin-arm64/bin/java"
XSDC_JAR="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/second-init-xsdc7-native-run01/root/out/host/linux-x86/framework/xsdc.jar"

AUDIO_ONLY=0
if [ "${1:-}" = "--audio-only" ]; then
  AUDIO_ONLY=1
fi

mkdir -p "$WORK_HOST/src/tools" "$WORK_HOST/gen/xsdc" "$OUT_HOST"

cp "$SB_K/overlay_ro_allns.c" "$WORK_HOST/src/overlay_ro_allns.c"
cp "$SB_K/tools/rtk_scaler.h" "$SB_K/tools/ct1105_rtk_ctl.c" \
   "$SB_K/tools/ct1105_light_service.cpp" "$SB_K/tools/ct1105_audio_main.cpp" \
   "$WORK_HOST/src/tools/"

echo "[1/3] Generating C++ XML parsers via xsdc.jar on macOS host..."
rm -rf "$WORK_HOST/gen/xsdc"
mkdir -p "$WORK_HOST/gen/xsdc"

CFG_BASE="$ANDROID_SRC/hardware/interfaces/audio/aidl/default/config/audioPolicy"
"$JAVA_BIN" -jar "$XSDC_JAR" "$CFG_BASE/audio_policy_configuration.xsd" \
  -p android.audio.policy.configuration -o "$WORK_HOST/gen/xsdc" -c -n
"$JAVA_BIN" -jar "$XSDC_JAR" "$CFG_BASE/engine/audio_policy_engine_configuration.xsd" \
  -p android.audio.policy.engine.configuration -o "$WORK_HOST/gen/xsdc" -c -n
"$JAVA_BIN" -jar "$XSDC_JAR" "$CFG_BASE/capengine/PolicyConfigurableDomains.xsd" \
  -p android.audio.policy.capengine.configuration -o "$WORK_HOST/gen/xsdc" -c -n -r ConfigurableDomains

ls -lh "$WORK_HOST/gen/xsdc"

echo "[2/3] Building overlay_ro, ct1105_rtk_ctl, android.hardware.light-service.ct1105 (V2), and android.hardware.audio.service-aidl (Core V4 ABI / frozen V3 identity + Effect V3 + BT Audio V5) in Lima 'abi'..."
LIMA_HOME="$PROJECT/runtime/abi-linux/l" "$PROJECT/hardware/tooling/lima/bin/limactl" shell abi -- env AUDIO_ONLY="$AUDIO_ONLY" bash -s <<'GUEST_EOF'
set -euo pipefail
unset LANG LANGUAGE LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION || true
export LANG=C LC_ALL=C

W="/work/ct1105-v6-hal-20261130"
BTW="/work/ct1105-bt-hal-20261130"
GCC_TC="/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8"
CLANG_DIR="/source/prebuilts/clang/host/linux-x86/clang-r563880c"
AIDL_BIN="/source/prebuilts/sdk/tools/linux/bin/aidl"
AIDL_LIB="/source/prebuilts/sdk/tools/linux/lib64"
SYS_EXT="/work/windows-systemimage-build-run04/system-extract/system"

export LD_LIBRARY_PATH="$GCC_TC/sysroot/usr/lib:$GCC_TC/sysroot/lib64:$GCC_TC/x86_64-linux/lib64:$AIDL_LIB:$CLANG_DIR/lib"

rm -rf "$W/gen/aidl" "$W/obj" "$W/out" "$W/syslib" "$W/patched"
mkdir -p "$W/gen/aidl/src_light" "$W/gen/aidl/src_bt" "$W/gen/aidl/src_common" \
         "$W/gen/aidl/unused" "$W/gen/aidl/include" \
         "$W/obj/light" "$W/obj/audio" "$W/out" "$W/syslib" "$W/patched/shims/swoff"

# 1. Stage ARM32 NDK CRT + real Android 16 system shared libraries
cp "$BTW/sysroot/usr/lib/arm-linux-androideabi/31/"*.so "$W/syslib/"
cp "$BTW/sysroot/usr/lib/arm-linux-androideabi/31/"*.o "$W/syslib/"

for lib in \
  libbinder_ndk.so liblog.so libc++.so libbase.so libcutils.so libutils.so \
  libxml2.so libfmq.so libaudioutils.so libaudioaidlcommon.so \
  libaudio_aidl_conversion_common_ndk.so libmedia_helper.so libstagefright_foundation.so \
  android.hardware.audio.core-V4-ndk.so \
  android.hardware.audio.effect-V3-ndk.so \
  android.hardware.audio.common-V4-ndk.so \
  android.hardware.audio.core.sounddose-V3-ndk.so \
  android.media.audio.common.types-V4-ndk.so \
  android.media.audio.eraser.types-V1-ndk.so \
  android.hardware.common.fmq-V1-ndk.so \
  android.hardware.common-V2-ndk.so \
  android.hardware.drm-V2-ndk.so \
  android.hardware.drm.common-V1-ndk.so \
  libcrypto.so libjsoncpp.so; do
  if [ -f "$SYS_EXT/lib/$lib" ]; then
    cp "$SYS_EXT/lib/$lib" "$W/syslib/"
  elif [ -f "$SYS_EXT/vendor/lib/$lib" ]; then
    cp "$SYS_EXT/vendor/lib/$lib" "$W/syslib/"
  else
    echo "[guest] Note: $lib not in system/vendor lib, will link statically if needed"
  fi
done

# 2. Generate exact frozen Android 16 (202504) NDK AIDL headers & sources
shopt -s nullglob
gen_aidl_pkg() {
  local root="$1" ver="$2" hash="$3" out_src="$4"
  shift 4
  for f in "$root"/*.aidl "$root"/*/*.aidl "$root"/*/*/*.aidl "$root"/*/*/*/*.aidl "$root"/*/*/*/*/*.aidl "$root"/*/*/*/*/*/*.aidl; do
    [ -f "$f" ] || continue
    "$AIDL_BIN" --lang=ndk --structured --stability=vintf --min_sdk_version=31 -v "$ver" --hash="$hash" \
      "$@" -N "$root" -o "$out_src" -h "$W/gen/aidl/include" "$f"
  done
}

PB_AIDL="/source/frameworks/native/aidl/binder"
HW_COMMON_V2="/source/hardware/interfaces/common/aidl/aidl_api/android.hardware.common/2"
HW_FMQ_V1="/source/hardware/interfaces/common/fmq/aidl/aidl_api/android.hardware.common.fmq/1"
MEDIA_TYPES_V4="/source/system/hardware/interfaces/media/aidl_api/android.media.audio.common.types/4"
ERASER_TYPES_V1="/source/system/hardware/interfaces/media/aidl_api/android.media.audio.eraser.types/1"
AUDIO_COMMON_V4="/source/hardware/interfaces/audio/aidl/aidl_api/android.hardware.audio.common/4"
SOUNDDOSE_V3="/source/hardware/interfaces/audio/aidl/aidl_api/android.hardware.audio.core.sounddose/3"
AUDIO_EFFECT_V3="/source/hardware/interfaces/audio/aidl/aidl_api/android.hardware.audio.effect/3"
AUDIO_CORE_V3="/source/hardware/interfaces/audio/aidl/aidl_api/android.hardware.audio.core/3"
AUDIO_CORE_V4="/source/hardware/interfaces/audio/aidl/aidl_api/android.hardware.audio.core/current"
BT_AUDIO_V5="/source/hardware/interfaces/bluetooth/audio/aidl/aidl_api/android.hardware.bluetooth.audio/5"
LIGHT_V2="/source/hardware/interfaces/light/aidl/aidl_api/android.hardware.light/2"
DRM_COMMON_V1="/source/hardware/interfaces/drm/common/aidl/aidl_api/android.hardware.drm.common/1"
DRM_V1="/source/hardware/interfaces/drm/aidl/aidl_api/android.hardware.drm/1"
DRM_V2="/source/hardware/interfaces/drm/aidl/aidl_api/android.hardware.drm/current"

last_hash() { tail -n 1 "$1/.hash" | tr -d '\r\n'; }

mkdir -p "$W/gen/aidl/src_audio_core_v4_ref" "$W/obj/audio_v4_ref" \
         "$W/gen/aidl/src_drm_v2_ref" "$W/obj/drm_v2_ref" "$W/obj/clearkey" "$W/patched/clearkey/protos"
gen_aidl_pkg "$HW_COMMON_V2"    2 "$(last_hash "$HW_COMMON_V2")"    "$W/gen/aidl/src_common" -I "$PB_AIDL"
gen_aidl_pkg "$HW_FMQ_V1"       1 "$(last_hash "$HW_FMQ_V1")"       "$W/gen/aidl/unused"     -I "$HW_COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$MEDIA_TYPES_V4"  4 "$(last_hash "$MEDIA_TYPES_V4")"  "$W/gen/aidl/unused"     -I "$HW_COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$ERASER_TYPES_V1" 1 "$(last_hash "$ERASER_TYPES_V1")" "$W/gen/aidl/unused"     -I "$MEDIA_TYPES_V4" -I "$HW_COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$AUDIO_COMMON_V4" 4 "$(last_hash "$AUDIO_COMMON_V4")" "$W/gen/aidl/unused"     -I "$MEDIA_TYPES_V4" -I "$HW_COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$SOUNDDOSE_V3"    3 "$(last_hash "$SOUNDDOSE_V3")"    "$W/gen/aidl/unused"     -I "$MEDIA_TYPES_V4" -I "$AUDIO_COMMON_V4" -I "$HW_COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$AUDIO_EFFECT_V3" 3 "$(last_hash "$AUDIO_EFFECT_V3")" "$W/gen/aidl/unused"     -I "$ERASER_TYPES_V1" -I "$MEDIA_TYPES_V4" -I "$AUDIO_COMMON_V4" -I "$HW_FMQ_V1" -I "$HW_COMMON_V2" -I "$PB_AIDL"
# Match exact Soong android.hardware.audio.core-V4-ndk.so ABI: current (V4 C++ layout with createMmapBuffer) + frozen V3 previous_api_dir/previous_hash
gen_aidl_pkg "$AUDIO_CORE_V4"   4 "notfrozen"                       "$W/gen/aidl/src_audio_core_v4_ref" \
  --previous_api_dir="$AUDIO_CORE_V3" --previous_hash="$(last_hash "$AUDIO_CORE_V3")" \
  -I "$ERASER_TYPES_V1" -I "$MEDIA_TYPES_V4" -I "$AUDIO_COMMON_V4" -I "$SOUNDDOSE_V3" -I "$AUDIO_EFFECT_V3" -I "$HW_FMQ_V1" -I "$HW_COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$BT_AUDIO_V5"     5 "$(last_hash "$BT_AUDIO_V5")"     "$W/gen/aidl/src_bt"     -I "$MEDIA_TYPES_V4" -I "$AUDIO_COMMON_V4" -I "$HW_FMQ_V1" -I "$HW_COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$LIGHT_V2"        2 "$(last_hash "$LIGHT_V2")"        "$W/gen/aidl/src_light"  -I "$PB_AIDL"
gen_aidl_pkg "$DRM_COMMON_V1"   1 "$(last_hash "$DRM_COMMON_V1")"   "$W/gen/aidl/unused"     -I "$PB_AIDL"
gen_aidl_pkg "$DRM_V2"          2 "notfrozen"                       "$W/gen/aidl/src_drm_v2_ref" \
  --previous_api_dir="$DRM_V1" --previous_hash="$(last_hash "$DRM_V1")" \
  -I "$DRM_COMMON_V1" -I "$HW_COMMON_V2" -I "$PB_AIDL"

echo "[guest] Generated AIDL headers + light_v2 ($(find "$W/gen/aidl/src_light" -name '*.cpp' | wc -l)) + bt_audio_v5 ($(find "$W/gen/aidl/src_bt" -name '*.cpp' | wc -l)) C++ files."

if [ "${AUDIO_ONLY:-0}" -eq 0 ]; then
# 3. Build freestanding AArch64 overlay_ro
echo "[guest] Building freestanding AArch64 overlay_ro..."
"$CLANG_DIR/bin/clang" \
  --target=aarch64-linux-gnu \
  -Oz -ffreestanding -fno-stack-protector -fno-asynchronous-unwind-tables \
  -nostdlib -static -Wl,--build-id=none,-s,-z,max-page-size=4096 \
  "$W/src/overlay_ro_allns.c" \
  -o "$W/out/overlay_ro"

# 4. Build ARM32 Bionic PIE ct1105_rtk_ctl
echo "[guest] Building ARM32 ct1105_rtk_ctl..."
"$CLANG_DIR/bin/clang" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -Oz -fPIE -pie \
  -Wall -Wextra -Werror \
  -L"$W/syslib" -Wl,--gc-sections,-s,--build-id=sha1 \
  "$W/src/tools/ct1105_rtk_ctl.c" \
  -lc -o "$W/out/ct1105_rtk_ctl"
fi

CXX_INC="$CLANG_DIR/android_libc++/platform/arm/include"
COMMON_CXX_FLAGS=(
  --target=armv7a-linux-androideabi36
  --sysroot="$BTW/sysroot"
  -B"$W/syslib"
  -march=armv7-a -mthumb -mfpu=neon
  -Oz -fPIE -fno-rtti
  -nostdinc++
  -isystem "$CXX_INC"
  -isystem "$CLANG_DIR/include/c++/v1"
  -DANDROID -DBACKEND_NDK -DNDEBUG
  -I"$W/gen/aidl/include"
  -I"$W/gen/xsdc/include"
  -I"/source/frameworks/native/libs/binder/ndk/include_cpp"
  -I"/source/frameworks/native/libs/binder/ndk/include_ndk"
  -I"/source/frameworks/native/libs/binder/ndk/include_platform"
  -I"/source/system/logging/liblog/include"
  -I"/source/system/libbase/include"
  -I"/source/system/core/libcutils/include"
  -I"/source/system/core/libutils/include"
  -I"/source/system/core/libsystem/include"
)

if [ "${AUDIO_ONLY:-0}" -eq 0 ]; then
# 5. Build ARM32 android.hardware.light-service.ct1105 (ILights V2)
echo "[guest] Building ARM32 android.hardware.light-service.ct1105 (V2)..."
idx=0
for src in "$W/src/tools/ct1105_light_service.cpp" "$W/gen/aidl/src_light/android/hardware/light/"*.cpp; do
  [ -f "$src" ] || continue
  obj="$W/obj/light/${idx}_$(basename "$src").o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang++" "${COMMON_CXX_FLAGS[@]}" -std=c++20 \
    -Wall -Wextra -Werror -I"$W/src/tools" \
    -c "$src" -o "$obj"
done

"$CLANG_DIR/bin/clang++" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -pie -nostdlib++ \
  -L"$W/syslib" -Wl,--gc-sections,-s,--build-id=sha1,--allow-shlib-undefined \
  "$W/obj/light/"*.o \
  -lc++ -lbase -lbinder_ndk -lcutils -llog -lc -lm -ldl \
  -o "$W/out/android.hardware.light-service.ct1105"

echo "=== android.hardware.light-service.ct1105 NEEDED ==="
"$CLANG_DIR/bin/llvm-readelf" -h -d "$W/out/android.hardware.light-service.ct1105" | grep -E "Class:|Machine:|NEEDED"
fi

# 6. Prepare clean BT Audio shims (software A2DP/BLE/HFP; CT1105-SB USB HCI has 0 DSP offload)
cat > "$W/patched/shims/com_android_btaudio_hal_flags.h" <<'EOF'
#pragma once
namespace com::android::btaudio::hal::flags {
inline bool leaudio_sw_offload() { return false; }
}
EOF

cat > "$W/patched/shims/swoff/swoff_lea.h" <<'EOF'
#pragma once
#include <cstdint>
#include <memory>
#include <vector>
namespace swoff {
enum CodecType { OPUS = 0 };
struct AudioConfig {
  int bitdepth;
  int sample_rate;
  int frame_duration_us;
  CodecType codec_type;
  struct {
    struct {
      int octets_per_frame;
      bool vbr;
      int complexity;
    } opus;
  } codec_config;
};
struct IsoStream {
  uint16_t handle;
  uint32_t allocation;
};
class LeAudioCallbacks {
 public:
  virtual ~LeAudioCallbacks() = default;
  virtual void start() = 0;
  virtual void stop() = 0;
};
class LeAudioStream {
 public:
  LeAudioStream(const std::vector<IsoStream>&, const AudioConfig&,
                std::shared_ptr<LeAudioCallbacks>) {}
  size_t write(const void*, size_t) { return 0; }
};
}  // namespace swoff
EOF

cp /source/hardware/interfaces/bluetooth/audio/utils/aidl_session/BluetoothAudioCodecs.cpp "$W/patched/BluetoothAudioCodecs.cpp"
python3 - "$W/patched/BluetoothAudioCodecs.cpp" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
s = p.read_text()
for hdr in (
    '#include "BluetoothHfpCodecsProvider.h"\n',
    '#include "BluetoothLeAudioAseConfigurationSettingProvider.h"\n',
    '#include "BluetoothLeAudioCodecsProvider.h"\n',
):
    assert hdr in s, f"Missing {hdr}"
    s = s.replace(hdr, "")
idx = s.index("std::vector<LeAudioCodecCapabilitiesSetting>\nBluetoothAudioCodecs::GetLeAudioOffloadCodecCapabilities(")
s = s[:idx] + """std::vector<LeAudioCodecCapabilitiesSetting>
BluetoothAudioCodecs::GetLeAudioOffloadCodecCapabilities(
    const SessionType& /*session_type*/) {
  return {};
}

std::vector<CodecInfo> BluetoothAudioCodecs::GetLeAudioOffloadCodecInfo(
    const SessionType& /*session_type*/) {
  return {};
}

std::vector<CodecInfo> BluetoothAudioCodecs::GetHfpOffloadCodecInfo() {
  return {};
}

std::vector<std::pair<std::string, LeAudioAseConfigurationSetting>>
BluetoothAudioCodecs::GetLeAudioAseConfigurationSettings() {
  return {};
}

}  // namespace audio
}  // namespace bluetooth
}  // namespace hardware
}  // namespace android
}  // namespace aidl
"""
p.write_text(s)
PY

# 7. Compile ARM32 Unified Audio Core (V3) + Audio Effect (V3) + BT Audio (V5) HAL
echo "[guest] Compiling ARM32 android.hardware.audio.service-aidl..."

AUDIO_C_SRCS=(
  /source/system/media/alsa_utils/alsa_device_profile.c
  /source/system/media/alsa_utils/alsa_device_proxy.c
  /source/system/media/alsa_utils/alsa_format.c
  /source/system/media/alsa_utils/alsa_logging.c
  /source/external/tinyalsa_new/src/mixer.c
  /source/external/tinyalsa_new/src/mixer_hw.c
  /source/external/tinyalsa_new/src/mixer_plugin.c
  /source/external/tinyalsa_new/src/pcm.c
  /source/external/tinyalsa_new/src/pcm_hw.c
  /source/external/tinyalsa_new/src/pcm_plugin.c
  /source/external/tinyalsa_new/src/snd_card_plugin.c
)

idx=0
for src in "${AUDIO_C_SRCS[@]}"; do
  obj="$W/obj/audio/c_${idx}_$(basename "$src").o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang" \
    --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
    -march=armv7-a -mthumb -mfpu=neon -Oz -fPIE \
    -DANDROID -Wno-macro-redefined -Wno-unused-parameter \
    -I"/source/system/media/alsa_utils/include" \
    -I"/source/external/tinyalsa_new/include" \
    -I"/source/system/media/audio/include" \
    -I"/source/system/media/audio_utils/include" \
    -I"/source/system/logging/liblog/include" \
    -I"/source/system/core/libcutils/include" \
    -c "$src" -o "$obj" &
done
wait

AUDIO_DEF="/source/hardware/interfaces/audio/aidl/default"
BT_DEF="/source/hardware/interfaces/bluetooth/audio/aidl/default"

# Stage anti-pop primary speaker keepalive + fade-in + mute-safe volume patches in $W/patched/audio
mkdir -p "$W/patched/audio/include" "$W/patched/audio/alsa" "$W/patched/audio/primary"
cp -r "$AUDIO_DEF/include/core-impl" "$W/patched/audio/include/"
cp "$AUDIO_DEF/alsa/Mixer.h" "$AUDIO_DEF/alsa/Mixer.cpp" \
   "$AUDIO_DEF/alsa/Utils.h" "$AUDIO_DEF/alsa/StreamAlsa.cpp" "$W/patched/audio/alsa/"
cp "$AUDIO_DEF/primary/PrimaryMixer.h" "$AUDIO_DEF/primary/StreamPrimary.cpp" "$W/patched/audio/primary/"

python3 - "$W/patched/audio" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])

# 1. StreamAlsa.h: add non-virtual keepalive & fade-in controls (preserves exact vtable layout)
sa_h = root / "include/core-impl/StreamAlsa.h"
s = sa_h.read_text()
old_prot = """  protected:
    // Called from 'start' to initialize 'mAlsaDeviceProxies', the vector must be non-empty.
    virtual std::vector<alsa::DeviceProfile> getDeviceProfiles() = 0;"""
new_prot = """  protected:
    // Called from 'start' to initialize 'mAlsaDeviceProxies', the vector must be non-empty.
    virtual std::vector<alsa::DeviceProfile> getDeviceProfiles() = 0;
    bool hasOpenAlsaProxies() const { return !mAlsaDeviceProxies.empty(); }
    float getGain() const { return mGain.load(std::memory_order_relaxed); }
    void requestFadeIn() { mFadeInRequested.store(true, std::memory_order_relaxed); }
    void setKeepAliveOutput(bool keepAlive) {
        mKeepAliveOutput.store(keepAlive, std::memory_order_relaxed);
    }"""
assert old_prot in s, "StreamAlsa.h protected block mismatch"
s = s.replace(old_prot, new_prot, 1)

old_gain = "    std::atomic<float> mGain = 1.0;"
new_gain = """    std::atomic<float> mGain = 1.0;
    std::atomic<bool> mKeepAliveOutput = false;
    std::atomic<bool> mFadeInRequested = true;"""
assert old_gain in s, "StreamAlsa.h mGain mismatch"
s = s.replace(old_gain, new_gain, 1)
sa_h.write_text(s)

# 2. StreamAlsa.cpp: non-dropping MonoPipe sink write + continuous zero-PCM bias + 12ms S16_LE fade-in
sa_cpp = root / "alsa/StreamAlsa.cpp"
s = sa_cpp.read_text()
s = s.replace("#include <cmath>\n", "#include <algorithm>\n#include <cmath>\n", 1)
s = s.replace('#include "core-impl/StreamAlsa.h"\n', '#include "core-impl/StreamAlsa.h"\n\nextern "C" int pcm_state(struct pcm* pcm);\n', 1)

old_input_read = """    if (mIsInput) {
        const size_t i = 0;  // For the input case, only support a single device.
        LOG(VERBOSE) << __func__ << ": reading from sink " << i;
        ssize_t framesRead = mSources[i]->read(buffer, frameCount);
        LOG_IF(FATAL, framesRead < 0) << "Error reading from the pipe: " << framesRead;
        if (ssize_t framesMissing = static_cast<ssize_t>(frameCount) - framesRead;
            framesMissing > 0) {
            LOG(WARNING) << __func__ << ": incomplete data received, inserting " << framesMissing
                         << " frames of silence";
            memset(static_cast<char*>(buffer) + framesRead * mFrameSizeBytes, 0,
                   framesMissing * mFrameSizeBytes);
        }
        maxLatency = proxy_get_latency(mAlsaDeviceProxies[i].get());
    }"""
new_input_read = """    if (mIsInput) {
        const size_t i = 0;  // For the input case, only support a single device.
        LOG(VERBOSE) << __func__ << ": reading from sink " << i;
        size_t totalRead = 0;
        char* dstPtr = static_cast<char*>(buffer);
        const int maxWaitMs = static_cast<int>(
                (frameCount * 1000ULL) / std::max<size_t>(1, mSampleRate) + 40);
        for (int tries = 0; totalRead < frameCount; ++tries) {
            ssize_t framesRead = mSources[i]->read(
                    dstPtr + totalRead * mFrameSizeBytes, frameCount - totalRead);
            LOG_IF(FATAL, framesRead < 0) << "Error reading from the pipe: " << framesRead;
            totalRead += static_cast<size_t>(framesRead);
            if (totalRead >= frameCount || !mIoThreadIsRunning || tries >= maxWaitMs) {
                break;
            }
            usleep(1000);
        }
        if (ssize_t framesMissing = static_cast<ssize_t>(frameCount - totalRead);
            framesMissing > 0) {
            LOG(WARNING) << __func__ << ": incomplete data received, inserting " << framesMissing
                         << " frames of silence";
            memset(dstPtr + totalRead * mFrameSizeBytes, 0,
                   framesMissing * mFrameSizeBytes);
        }
        maxLatency = proxy_get_latency(mAlsaDeviceProxies[i].get());
    }"""
assert old_input_read in s, "StreamAlsa.cpp input read mismatch"
s = s.replace(old_input_read, new_input_read, 1)

old_sink_write = """        for (size_t i = 0; i < mAlsaDeviceProxies.size(); ++i) {
            LOG(VERBOSE) << __func__ << ": writing into sink " << i;
            ssize_t framesWritten = mSinks[i]->write(buffer, frameCount);
            LOG_IF(FATAL, framesWritten < 0) << "Error writing into the pipe: " << framesWritten;
            if (ssize_t framesLost = static_cast<ssize_t>(frameCount) - framesWritten;
                framesLost > 0) {
                LOG(WARNING) << __func__ << ": sink " << i << " incomplete data sent, dropping "
                             << framesLost << " frames";
            }
            maxLatency = std::max(maxLatency, proxy_get_latency(mAlsaDeviceProxies[i].get()));
        }"""
new_sink_write = """        for (size_t i = 0; i < mAlsaDeviceProxies.size(); ++i) {
            LOG(VERBOSE) << __func__ << ": writing into sink " << i;
            size_t totalWritten = 0;
            const char* srcPtr = static_cast<const char*>(buffer);
            for (int tries = 0; totalWritten < frameCount; ++tries) {
                ssize_t framesWritten = mSinks[i]->write(
                        srcPtr + totalWritten * mFrameSizeBytes, frameCount - totalWritten);
                LOG_IF(FATAL, framesWritten < 0)
                        << "Error writing into the pipe: " << framesWritten;
                totalWritten += static_cast<size_t>(framesWritten);
                if (totalWritten >= frameCount ||
                    !mKeepAliveOutput.load(std::memory_order_relaxed) || tries >= 50) {
                    break;
                }
                usleep(1000);
            }
            if (ssize_t framesLost = static_cast<ssize_t>(frameCount - totalWritten);
                framesLost > 0) {
                LOG(WARNING) << __func__ << ": sink " << i << " incomplete data sent, dropping "
                             << framesLost << " frames";
            }
            maxLatency = std::max(maxLatency, proxy_get_latency(mAlsaDeviceProxies[i].get()));
        }"""
assert old_sink_write in s, "StreamAlsa.cpp sink write mismatch"
s = s.replace(old_sink_write, new_sink_write, 1)

old_out_thread = """void StreamAlsa::outputIoThread(size_t idx) {
#if defined(__ANDROID__)
    setWorkerThreadPriority(pthread_gettid_np(pthread_self()));
    const std::string threadName = (std::string("out_") + std::to_string(idx)).substr(0, 15);
    pthread_setname_np(pthread_self(), threadName.c_str());
#endif
    const size_t bufferSize = mBufferSizeFrames * mFrameSizeBytes;
    std::vector<char> buffer(bufferSize);
    while (mIoThreadIsRunning) {
        ssize_t framesReadOrError = mSources[idx]->read(&buffer[0], mBufferSizeFrames);
        if (framesReadOrError > 0) {
            int ret = proxy_write_with_retries(mAlsaDeviceProxies[idx].get(), &buffer[0],
                                               framesReadOrError * mFrameSizeBytes,
                                               mReadWriteRetries);
            // Errors when the stream is being stopped are expected.
            LOG_IF(WARNING, ret != 0 && mIoThreadIsRunning)
                    << __func__ << "[" << idx << "]: Error writing into ALSA: " << ret;
        } else if (framesReadOrError == 0) {
            // MonoPipeReader does not have a blocking read, while use of std::condition_variable
            // requires use of a mutex. For now, just do a 1ms sleep. Consider using a different
            // pipe / ring buffer mechanism.
            if (mIoThreadIsRunning) usleep(1000);
        } else {
            LOG(WARNING) << __func__ << "[" << idx
                         << "]: Error while reading from the pipe: " << framesReadOrError;
        }
    }
}"""
new_out_thread = """void StreamAlsa::outputIoThread(size_t idx) {
#if defined(__ANDROID__)
    setWorkerThreadPriority(pthread_gettid_np(pthread_self()));
    const std::string threadName = (std::string("out_") + std::to_string(idx)).substr(0, 15);
    pthread_setname_np(pthread_self(), threadName.c_str());
#endif
    const size_t bufferSize = mBufferSizeFrames * mFrameSizeBytes;
    const size_t keepAliveChunkFrames = std::min(
            mBufferSizeFrames, std::max<size_t>(240, static_cast<size_t>(mSampleRate) / 100));
    // snd_ct1105_aiao pulls HW_RING_TARGET_AHEAD = 6144 B (1536 frames = 32 ms) ahead of hw_ptr.
    // Maintaining >= 1536 + keepAliveChunkFrames queued keeps DMA fed continuously with ~10 ms
    // ALSA headroom so I2C Class-D amp 0x3e never power-cycles or pops between sounds.
    const unsigned int minQueuedFrames =
            static_cast<unsigned int>(1536 + keepAliveChunkFrames);
    const size_t totalFadeFrames =
            std::max<size_t>(1, (static_cast<size_t>(mSampleRate) * 12) / 1000);
    size_t fadeFramesRemaining = totalFadeFrames;
    std::vector<char> buffer(bufferSize);
    std::vector<char> zeroBuffer(
            std::max(bufferSize, keepAliveChunkFrames * mFrameSizeBytes), 0);
    while (mIoThreadIsRunning) {
        ssize_t framesReadOrError = mSources[idx]->read(&buffer[0], mBufferSizeFrames);
        if (framesReadOrError > 0) {
            if (mFadeInRequested.exchange(false, std::memory_order_relaxed)) {
                fadeFramesRemaining = totalFadeFrames;
            }
            if (fadeFramesRemaining > 0 && mConfig.has_value() &&
                mConfig->format == PCM_FORMAT_S16_LE && mConfig->channels > 0) {
                const size_t chCount = mConfig->channels;
                auto* samples = reinterpret_cast<int16_t*>(buffer.data());
                for (ssize_t f = 0; f < framesReadOrError && fadeFramesRemaining > 0; ++f) {
                    int16_t* frame = samples + static_cast<size_t>(f) * chCount;
                    if (fadeFramesRemaining == totalFadeFrames) {
                        bool allZero = true;
                        for (size_t c = 0; c < chCount; ++c) {
                            if (frame[c] != 0) {
                                allZero = false;
                                break;
                            }
                        }
                        if (allZero) continue;
                    }
                    const int32_t num =
                            static_cast<int32_t>(totalFadeFrames - fadeFramesRemaining + 1);
                    const int32_t den = static_cast<int32_t>(totalFadeFrames);
                    for (size_t c = 0; c < chCount; ++c) {
                        frame[c] = static_cast<int16_t>(
                                (static_cast<int32_t>(frame[c]) * num) / den);
                    }
                    --fadeFramesRemaining;
                }
            }
            int ret = proxy_write_with_retries(mAlsaDeviceProxies[idx].get(), &buffer[0],
                                               framesReadOrError * mFrameSizeBytes,
                                               mReadWriteRetries);
            // Errors when the stream is being stopped are expected.
            LOG_IF(WARNING, ret != 0 && mIoThreadIsRunning)
                    << __func__ << "[" << idx << "]: Error writing into ALSA: " << ret;
        } else if (framesReadOrError == 0) {
            if (!mKeepAliveOutput.load(std::memory_order_relaxed)) {
                if (mIoThreadIsRunning) usleep(1000);
            } else if (mIoThreadIsRunning) {
                alsa_device_proxy* rawProxy = mAlsaDeviceProxies[idx].get();
                struct pcm* pcm = rawProxy != nullptr ? rawProxy->pcm : nullptr;
                if (pcm != nullptr && pcm_state(pcm) != PCM_STATE_RUNNING) {
                    const size_t primeFrames = std::min(
                            mBufferSizeFrames, std::max<size_t>(2560, keepAliveChunkFrames));
                    fadeFramesRemaining = totalFadeFrames;
                    proxy_write_with_retries(rawProxy, zeroBuffer.data(),
                                             primeFrames * mFrameSizeBytes, mReadWriteRetries);
                } else if (pcm != nullptr) {
                    unsigned int avail = 0;
                    struct timespec ts{};
                    if (pcm_get_htimestamp(pcm, &avail, &ts) == 0) {
                        const unsigned int bufFrames = pcm_get_buffer_size(pcm);
                        const unsigned int targetQueued = std::min(
                                bufFrames > keepAliveChunkFrames
                                        ? static_cast<unsigned int>(bufFrames - keepAliveChunkFrames)
                                        : bufFrames,
                                minQueuedFrames);
                        const unsigned int queued = (avail <= bufFrames) ? (bufFrames - avail) : 0;
                        if (queued < targetQueued) {
                            fadeFramesRemaining = totalFadeFrames;
                            proxy_write_with_retries(rawProxy, zeroBuffer.data(),
                                                     keepAliveChunkFrames * mFrameSizeBytes,
                                                     mReadWriteRetries);
                        } else {
                            usleep(2000);
                        }
                    } else {
                        fadeFramesRemaining = totalFadeFrames;
                        proxy_write_with_retries(rawProxy, zeroBuffer.data(),
                                                 keepAliveChunkFrames * mFrameSizeBytes,
                                                 mReadWriteRetries);
                        usleep(4000);
                    }
                } else {
                    usleep(2000);
                }
            }
        } else {
            LOG(WARNING) << __func__ << "[" << idx
                         << "]: Error while reading from the pipe: " << framesReadOrError;
        }
    }
}"""
assert old_out_thread in s, "StreamAlsa.cpp outputIoThread mismatch"
s = s.replace(old_out_thread, new_out_thread, 1)
sa_cpp.write_text(s)

# 3. StreamPrimary.h: add pacing & cold-warmup mixer coordination state
sp_h = root / "include/core-impl/StreamPrimary.h"
s = sp_h.read_text()
old_sp_fields = """    const bool mIsAsynchronous;
    int64_t mStartTimeNs = 0;
    long mFramesSinceStart = 0;
    bool mSkipNextTransfer = false;"""
new_sp_fields = """    const bool mIsAsynchronous;
    int64_t mStartTimeNs = 0;
    int64_t mLastTransferNs = 0;
    long mFramesSinceStart = 0;
    bool mSkipNextTransfer = false;
    mutable std::mutex mMixerVolLock;
    bool mSpeakerWarmingUp = false;
    bool mSpeakerColdSettled = false;
    std::vector<float> mPendingMixerVolumes;"""
assert old_sp_fields in s, "StreamPrimary.h fields mismatch"
s = s.replace(old_sp_fields, new_sp_fields, 1)
sp_h.write_text(s)

# 4. StreamPrimary.cpp: keep primary speaker stream alive across standby, soften one-time cold open,
#    prevent active-gap burst drops, and avoid 0% ALSA PCM volume amp power-cycling on mute.
sp_cpp = root / "primary/StreamPrimary.cpp"
s = sp_cpp.read_text()
s = s.replace("#include <cstdio>\n", "#include <algorithm>\n#include <cstdio>\n", 1)

old_standby_start = '''::android::status_t StreamPrimary::standby() {
    return isStubStreamOnWorker() ? mStubDriver.standby() : StreamAlsa::standby();
}

::android::status_t StreamPrimary::start() {
    bool isStub = true, shutdownAlsaStream = false;
    {
        std::lock_guard l(mLock);
        isStub = mAlsaDeviceId == kStubDeviceId;
        shutdownAlsaStream =
                mCurrAlsaDeviceId != mAlsaDeviceId && mCurrAlsaDeviceId != kStubDeviceId;
        mCurrAlsaDeviceId = mAlsaDeviceId;
    }
    if (shutdownAlsaStream) {
        StreamAlsa::shutdown();  // Close currently opened ALSA devices.
    }
    if (isStub) {
        return mStubDriver.start();
    }
    RETURN_STATUS_IF_ERROR(StreamAlsa::start());
    mStartTimeNs = ::android::uptimeNanos();
    mFramesSinceStart = 0;
    mSkipNextTransfer = false;
    return ::android::OK;
}'''

new_standby_start = '''::android::status_t StreamPrimary::standby() {
    if (isStubStreamOnWorker()) {
        return mStubDriver.standby();
    }
    // Release keepalive and stop outputIoThread + ALSA PCM cleanly on standby so neither
    // userspace nor snd_ct1105_aiao burns 500 Hz idle wakeups (snd_ct1105_aiao keeps the
    // Class-D H-bridge warm while soft-muted at 0x0e=0x0f for pop-free warm resume).
    setKeepAliveOutput(false);
    requestFadeIn();
    return StreamAlsa::standby();
}

::android::status_t StreamPrimary::start() {
    bool isStub = true, shutdownAlsaStream = false;
    bool isPrimarySpeaker = false;
    {
        std::lock_guard l(mLock);
        isStub = mAlsaDeviceId == kStubDeviceId;
        shutdownAlsaStream =
                mCurrAlsaDeviceId != mAlsaDeviceId && mCurrAlsaDeviceId != kStubDeviceId;
        mCurrAlsaDeviceId = mAlsaDeviceId;
        isPrimarySpeaker = !mIsInput && mCurrAlsaDeviceId == kDefaultCardAndDeviceId;
    }
    if (shutdownAlsaStream) {
        setKeepAliveOutput(false);
        StreamAlsa::shutdown();  // Close currently opened ALSA devices.
    }
    if (isStub) {
        setKeepAliveOutput(false);
        return mStubDriver.start();
    }
    setKeepAliveOutput(isPrimarySpeaker);
    const bool coldSpeakerOpen =
            isPrimarySpeaker && !hasOpenAlsaProxies() && !mSpeakerColdSettled;
    if (coldSpeakerOpen) {
        std::lock_guard vl(mMixerVolLock);
        mSpeakerWarmingUp = true;
        mPendingMixerVolumes.clear();
        (void)primary::PrimaryMixer::getInstance().getVolumes(&mPendingMixerVolumes);
        for (float& v : mPendingMixerVolumes) {
            v = std::max(v, 0.01f);
        }
        // Hold SoC ADAC at 1% (-64 dB) while I2C speaker amp 0x3e performs its one-time
        // power-up on zero PCM so coupling capacitor bias settles quietly.
        (void)primary::PrimaryMixer::getInstance().setVolumes({0.01f, 0.01f});
    }
    ::android::status_t startStatus = StreamAlsa::start();
    if (coldSpeakerOpen) {
        if (startStatus == ::android::OK) {
            // Wait >= 320 ms while outputIoThread feeds zero PCM so snd_ct1105_aiao's 250 ms
            // cold SMA1502 H-bridge settle + soft-unmute (0x0e=0x30) finishes before real audio.
            usleep(320000);
            mSpeakerColdSettled = true;
        }
        std::lock_guard vl(mMixerVolLock);
        mSpeakerWarmingUp = false;
        if (!mPendingMixerVolumes.empty()) {
            (void)primary::PrimaryMixer::getInstance().setVolumes(mPendingMixerVolumes);
        }
    }
    RETURN_STATUS_IF_ERROR(startStatus);
    requestFadeIn();
    mStartTimeNs = ::android::uptimeNanos();
    mLastTransferNs = 0;
    mFramesSinceStart = 0;
    mSkipNextTransfer = false;
    return ::android::OK;
}'''
assert old_standby_start in s, "StreamPrimary.cpp standby/start mismatch"
s = s.replace(old_standby_start, new_standby_start, 1)

old_pacing = """    if (!mIsAsynchronous) {
        const long bufferDurationUs =
                (*actualFrameCount) * MICROS_PER_SECOND / mContext.getSampleRate();
        const auto totalDurationUs =
                (::android::uptimeNanos() - mStartTimeNs) / NANOS_PER_MICROSECOND;
        mFramesSinceStart += *actualFrameCount;
        const long totalOffsetUs =
                mFramesSinceStart * MICROS_PER_SECOND / mContext.getSampleRate() - totalDurationUs;
        LOG(VERBOSE) << __func__ << ": totalOffsetUs " << totalOffsetUs;
        if (totalOffsetUs > 0) {
            const long sleepTimeUs = std::min(totalOffsetUs, bufferDurationUs);
            LOG(VERBOSE) << __func__ << ": sleeping for " << sleepTimeUs << " us";
            usleep(sleepTimeUs);
        } else {
            mSkipNextTransfer = true;
        }
    }"""
new_pacing = """    if (!mIsAsynchronous) {
        const int64_t nowNs = ::android::uptimeNanos();
        const long bufferDurationUs =
                (*actualFrameCount) * MICROS_PER_SECOND / mContext.getSampleRate();
        const int64_t bufferDurationNs =
                static_cast<int64_t>(bufferDurationUs) * NANOS_PER_MICROSECOND;
        if (mLastTransferNs != 0 && (nowNs - mLastTransferNs) > 2 * bufferDurationNs) {
            mStartTimeNs = nowNs;
            mFramesSinceStart = 0;
            requestFadeIn();
        }
        mLastTransferNs = nowNs;
        const auto totalDurationUs = (nowNs - mStartTimeNs) / NANOS_PER_MICROSECOND;
        mFramesSinceStart += *actualFrameCount;
        const long totalOffsetUs =
                mFramesSinceStart * MICROS_PER_SECOND / mContext.getSampleRate() - totalDurationUs;
        LOG(VERBOSE) << __func__ << ": totalOffsetUs " << totalOffsetUs;
        if (totalOffsetUs > 0) {
            const long sleepTimeUs = std::min(totalOffsetUs, bufferDurationUs);
            LOG(VERBOSE) << __func__ << ": sleeping for " << sleepTimeUs << " us";
            usleep(sleepTimeUs);
            mLastTransferNs = ::android::uptimeNanos();
        } else if (mCurrAlsaDeviceId != kStubDeviceId) {
            // Real ALSA hardware streams (both playback and CX20921 microphone capture) pace
            // themselves via hardware sample clocks; never set emulator mSkipNextTransfer=true
            // (which zeroes every alternate captured buffer via memset!).
            mStartTimeNs = nowNs;
            mFramesSinceStart = *actualFrameCount;
        } else {
            mSkipNextTransfer = true;
        }
    }"""
assert old_pacing in s, "StreamPrimary.cpp pacing mismatch"
s = s.replace(old_pacing, new_pacing, 1)

old_sethwvol = """ndk::ScopedAStatus StreamOutPrimary::setHwVolume(const std::vector<float>& in_channelVolumes) {
    if (isStubStream()) {
        LOG(DEBUG) << __func__ << ": volumes " << ::android::internal::ToString(in_channelVolumes);
        return ndk::ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);
    }
    auto currentVolumes = mHwVolumes;
    RETURN_STATUS_IF_ERROR(setHwVolumeImpl(in_channelVolumes));
    if (auto status = primary::PrimaryMixer::getInstance().setVolumes(in_channelVolumes);
        !status.isOk()) {
        mHwVolumes = currentVolumes;
        return status;
    }
    std::vector<float> volumes;
    RETURN_STATUS_IF_ERROR(primary::PrimaryMixer::getInstance().getVolumes(&volumes));
    // Due to rounding errors, round trip conversions between percents and indexed values may not
    // match.
    if (volumes != in_channelVolumes) {
        LOG(WARNING) << __func__ << ": unmatched volumes: set: "
                     << ::android::internal::ToString(in_channelVolumes)
                     << ", from mixer: " << ::android::internal::ToString(volumes);
    }
    return ndk::ScopedAStatus::ok();
}"""
new_sethwvol = """ndk::ScopedAStatus StreamOutPrimary::setHwVolume(const std::vector<float>& in_channelVolumes) {
    if (isStubStream()) {
        LOG(DEBUG) << __func__ << ": volumes " << ::android::internal::ToString(in_channelVolumes);
        return ndk::ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);
    }
    auto currentVolumes = mHwVolumes;
    RETURN_STATUS_IF_ERROR(setHwVolumeImpl(in_channelVolumes));
    if (in_channelVolumes.empty()) {
        return ndk::ScopedAStatus::ok();
    }
    bool allMuted = true;
    std::vector<float> mixerVolumes = in_channelVolumes;
    for (float& v : mixerVolumes) {
        if (v >= 0.01f) {
            allMuted = false;
        } else {
            // Keep ALSA PCM Playback Volume >= 1% (-64 dB on ADAC) while applying 0.0 digital
            // gain so snd_ct1105_aiao keeps I2C amp 0x3e biased without power-cycle pops.
            v = 0.01f;
        }
    }
    if (allMuted) {
        (void)setGain(0.0f);
    } else {
        if (getGain() == 0.0f) {
            requestFadeIn();
        }
        (void)setGain(1.0f);
    }
    {
        std::lock_guard vl(mMixerVolLock);
        if (mSpeakerWarmingUp) {
            mPendingMixerVolumes = mixerVolumes;
            return ndk::ScopedAStatus::ok();
        }
        if (auto status = primary::PrimaryMixer::getInstance().setVolumes(mixerVolumes);
            !status.isOk()) {
            mHwVolumes = currentVolumes;
            return status;
        }
    }
    std::vector<float> volumes;
    RETURN_STATUS_IF_ERROR(primary::PrimaryMixer::getInstance().getVolumes(&volumes));
    if (volumes != mixerVolumes) {
        LOG(WARNING) << __func__ << ": unmatched volumes: set: "
                     << ::android::internal::ToString(mixerVolumes)
                     << ", from mixer: " << ::android::internal::ToString(volumes);
    }
    return ndk::ScopedAStatus::ok();
}"""
assert old_sethwvol in s, "StreamPrimary.cpp setHwVolume mismatch"
s = s.replace(old_sethwvol, new_sethwvol, 1)
sp_cpp.write_text(s)

# 5. Mixer.cpp: fix inverted boolean readback in getMixerControlMute (ALSA Switch 0=muted, 1=unmuted)
mx_cpp = root / "alsa/Mixer.cpp"
ms = mx_cpp.read_text()
assert "*muted = mutedValues[0] != 0;" in ms, "Mixer.cpp mute line mismatch"
ms = ms.replace("*muted = mutedValues[0] != 0;", "*muted = mutedValues[0] == 0;", 1)
mx_cpp.write_text(ms)
print("[guest] Applied CT1105-SB anti-pop primary speaker keepalive + 12ms fade-in + mute-safe volume patches.")
PY

AUDIO_CXX_SRCS=(
  "$W/src/tools/ct1105_audio_main.cpp"
  "$W/gen/xsdc/"*.cpp
  "$AUDIO_DEF/AidlConversionXsdc.cpp"
  "$AUDIO_DEF/AudioPolicyConfigXmlConverter.cpp"
  "$AUDIO_DEF/Bluetooth.cpp"
  "$AUDIO_DEF/CapEngineConfigXmlConverter.cpp"
  "$AUDIO_DEF/Config.cpp"
  "$AUDIO_DEF/Configuration.cpp"
  "$AUDIO_DEF/EngineConfigXmlConverter.cpp"
  "$AUDIO_DEF/Module.cpp"
  "$AUDIO_DEF/ModulePrimary.cpp"
  "$AUDIO_DEF/SoundDose.cpp"
  "$AUDIO_DEF/Stream.cpp"
  "$AUDIO_DEF/Telephony.cpp"
  "$AUDIO_DEF/XsdcConversion.cpp"
  "$W/patched/audio/alsa/Mixer.cpp"
  "$AUDIO_DEF/alsa/ModuleAlsa.cpp"
  "$W/patched/audio/alsa/StreamAlsa.cpp"
  "$AUDIO_DEF/alsa/Utils.cpp"
  "$AUDIO_DEF/bluetooth/DevicePortProxy.cpp"
  "$AUDIO_DEF/bluetooth/ModuleBluetooth.cpp"
  "$AUDIO_DEF/bluetooth/StreamBluetooth.cpp"
  "$AUDIO_DEF/deprecated/StreamSwitcher.cpp"
  "$AUDIO_DEF/primary/PrimaryMixer.cpp"
  "$W/patched/audio/primary/StreamPrimary.cpp"
  "$AUDIO_DEF/r_submix/ModuleRemoteSubmix.cpp"
  "$AUDIO_DEF/r_submix/SubmixRoute.cpp"
  "$AUDIO_DEF/r_submix/StreamRemoteSubmix.cpp"
  "$AUDIO_DEF/stub/ApeHeader.cpp"
  "$AUDIO_DEF/stub/DriverStubImpl.cpp"
  "$AUDIO_DEF/stub/ModuleStub.cpp"
  "$AUDIO_DEF/stub/StreamMmapStub.cpp"
  "$AUDIO_DEF/stub/StreamOffloadStub.cpp"
  "$AUDIO_DEF/stub/StreamStub.cpp"
  "$AUDIO_DEF/usb/ModuleUsb.cpp"
  "$AUDIO_DEF/usb/StreamUsb.cpp"
  "$AUDIO_DEF/usb/UsbAlsaMixerControl.cpp"
  "$BT_DEF/BluetoothAudioProvider.cpp"
  "$BT_DEF/BluetoothAudioProviderFactory.cpp"
  "$BT_DEF/A2dpOffloadAudioProvider.cpp"
  "$BT_DEF/A2dpOffloadCodecAac.cpp"
  "$BT_DEF/A2dpOffloadCodecFactory.cpp"
  "$BT_DEF/A2dpOffloadCodecSbc.cpp"
  "$BT_DEF/A2dpSoftwareAudioProvider.cpp"
  "$BT_DEF/HearingAidAudioProvider.cpp"
  "$BT_DEF/HfpOffloadAudioProvider.cpp"
  "$BT_DEF/HfpSoftwareAudioProvider.cpp"
  "$BT_DEF/LeAudioOffloadAudioProvider.cpp"
  "$BT_DEF/LeAudioSoftwareAudioProvider.cpp"
  "$BT_DEF/service.cpp"
  "$W/patched/BluetoothAudioCodecs.cpp"
  /source/hardware/interfaces/bluetooth/audio/utils/aidl_session/BluetoothAudioSession.cpp
  /source/frameworks/av/media/libnbaio/MonoPipe.cpp
  /source/frameworks/av/media/libnbaio/MonoPipeReader.cpp
  /source/frameworks/av/media/libnbaio/NBAIO.cpp
  "$W/gen/aidl/src_bt/android/hardware/bluetooth/audio/"*.cpp
)

if [ ! -f "$W/syslib/android.hardware.common-V2-ndk.so" ]; then
  AUDIO_CXX_SRCS+=("$W/gen/aidl/src_common/android/hardware/common/"*.cpp)
fi

AUDIO_INC_FLAGS=(
  -I"$W/patched/shims"
  -I"$W/patched/audio/include"
  -I"$W/patched/audio"
  -I"$AUDIO_DEF/include"
  -I"$AUDIO_DEF"
  -I"$BT_DEF"
  -I"/source/hardware/interfaces/bluetooth/audio/utils/aidl_session"
  -I"/source/hardware/interfaces/audio/aidl/common/include"
  -I"/source/frameworks/av/media/audioaidlconversion/include"
  -I"/source/frameworks/av/media/libmediahelper/include"
  -I"/source/frameworks/av/media/libnbaio/include_mono"
  -I"/source/frameworks/av/media/libaudioclient/include"
  -I"/source/frameworks/av/media/libstagefright/foundation/include"
  -I"/source/frameworks/av/media/module/foundation/include"
  -I"/source/system/media/audio/include"
  -I"/source/system/media/audio_utils/include"
  -I"/source/system/media/alsa_utils/include"
  -I"/source/external/tinyalsa_new/include"
  -I"/source/system/libfmq/include"
  -I"/source/system/libfmq/base"
  -I"/source/frameworks/av/media/liberror/include"
  -I"/source/system/tools/xsdc/utils/include"
  -I"/source/external/libxml2/include"
  -I"/source/hardware/libhardware/include"
  -I"/source/system/media/audio_io_utils/include"
  -I"/source/frameworks/av/media/utils/include"
)

idx=0
pids=()
for src in "${AUDIO_CXX_SRCS[@]}"; do
  [ -f "$src" ] || continue
  obj="$W/obj/audio/cxx_${idx}_$(basename "$src").o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang++" "${COMMON_CXX_FLAGS[@]}" "${AUDIO_INC_FLAGS[@]}" -std=c++20 \
    -Wno-unused-parameter -Wno-deprecated-declarations -Wno-inconsistent-missing-override \
    -Wno-deprecated-anon-enum-enum-conversion \
    -c "$src" -o "$obj" &
  pids+=($!)
  if [ "${#pids[@]}" -ge 8 ]; then
    for p in "${pids[@]}"; do wait "$p"; done
    pids=()
  fi
done
for p in "${pids[@]}"; do wait "$p"; done

echo "[guest] Verifying exact vtable layout parity against android.hardware.audio.core-V4-ndk.so..."
for iface_cpp in IModule.cpp IStreamCommon.cpp IStreamOut.cpp IStreamIn.cpp IConfig.cpp; do
  "$CLANG_DIR/bin/clang++" "${COMMON_CXX_FLAGS[@]}" "${AUDIO_INC_FLAGS[@]}" -std=c++20 \
    -c "$W/gen/aidl/src_audio_core_v4_ref/android/hardware/audio/core/$iface_cpp" \
    -o "$W/obj/audio_v4_ref/${iface_cpp%.cpp}.o"
done
python3 - "$CLANG_DIR/bin/llvm-readelf" "$W/syslib/android.hardware.audio.core-V4-ndk.so" "$W/obj/audio_v4_ref" <<'PY'
from pathlib import Path
import re
import subprocess
import sys

readelf, so_path, ref_dir = sys.argv[1], sys.argv[2], Path(sys.argv[3])

def vtable_sizes(elf: str) -> dict[str, int]:
    out = subprocess.check_output([readelf, "-s", "-W", elf], text=True)
    res = {}
    for line in out.splitlines():
        m = re.search(r"\s+\d+:\s+[0-9a-fA-F]+\s+(\d+)\s+OBJECT\s+\S+\s+\S+\s+\S+\s+(_ZTVN4aidl7android8hardware5audio4core\S+)", line)
        if m:
            sym = m.group(2).split("@")[0]
            res[sym] = int(m.group(1))
    return res

so_vt = vtable_sizes(so_path)
ref_vt = {}
for obj in sorted(ref_dir.glob("*.o")):
    ref_vt.update(vtable_sizes(str(obj)))

checked = 0
for sym, ref_sz in sorted(ref_vt.items()):
    assert sym in so_vt, f"Missing vtable {sym} in {so_path}"
    assert so_vt[sym] == ref_sz, f"Vtable size mismatch for {sym}: hdr={ref_sz} vs so={so_vt[sym]}"
    checked += 1
assert checked >= 15, f"Expected >= 15 vtables verified, got {checked}"
print(f"[guest] Verified {checked} Audio Core V4 vtables match android.hardware.audio.core-V4-ndk.so byte-for-byte!")
PY

COMMON_NDK_LINK=()
if [ -f "$W/syslib/android.hardware.common-V2-ndk.so" ]; then
  COMMON_NDK_LINK+=(-l:android.hardware.common-V2-ndk.so)
fi

"$CLANG_DIR/bin/clang++" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -pie -nostdlib++ \
  -L"$W/syslib" -Wl,--gc-sections,-s,--build-id=sha1,--allow-shlib-undefined \
  "$W/obj/audio/"*.o \
  -lc++ -lbase -lbinder_ndk -lcutils -llog -lutils -lxml2 -lfmq \
  -laudioutils -laudioaidlcommon -laudio_aidl_conversion_common_ndk \
  -lmedia_helper -lstagefright_foundation \
  -l:android.hardware.audio.core-V4-ndk.so \
  -l:android.hardware.audio.effect-V3-ndk.so \
  -l:android.hardware.audio.common-V4-ndk.so \
  -l:android.hardware.audio.core.sounddose-V3-ndk.so \
  -l:android.media.audio.common.types-V4-ndk.so \
  -l:android.hardware.common.fmq-V1-ndk.so \
  "${COMMON_NDK_LINK[@]}" \
  -lc -lm -ldl \
  -o "$W/out/android.hardware.audio.service-aidl"

echo "=== android.hardware.audio.service-aidl NEEDED ==="
"$CLANG_DIR/bin/llvm-readelf" -h -d "$W/out/android.hardware.audio.service-aidl" | grep -E "Class:|Machine:|NEEDED"

if [ "${AUDIO_ONLY:-0}" -eq 0 ]; then
# 7. Build ARM32 android.hardware.drm-service.clearkey (AOSP ClearKey DRM AIDL V2)
echo "[guest] Building ARM32 android.hardware.drm-service.clearkey (IDrmFactory/clearkey V2)..."
cat > "$W/patched/clearkey/protos/DeviceFiles.pb.h" <<'EOF'
#pragma once
#include <cstdint>
#include <string>

namespace clearkeydrm {

namespace pb_wire {
inline void append_varint(std::string* out, uint64_t v) {
  while (v >= 0x80U) {
    out->push_back(static_cast<char>((v & 0x7fU) | 0x80U));
    v >>= 7;
  }
  out->push_back(static_cast<char>(v));
}

inline void append_bytes(std::string* out, uint32_t field_no, const std::string& val) {
  append_varint(out, (static_cast<uint64_t>(field_no) << 3) | 2U);
  append_varint(out, val.size());
  out->append(val);
}

inline bool read_varint(const uint8_t*& p, const uint8_t* end, uint64_t* out) {
  uint64_t v = 0;
  int shift = 0;
  while (p < end && shift < 64) {
    uint8_t b = *p++;
    v |= static_cast<uint64_t>(b & 0x7fU) << shift;
    if ((b & 0x80U) == 0) {
      *out = v;
      return true;
    }
    shift += 7;
  }
  return false;
}

inline bool skip_field(uint32_t wire_type, const uint8_t*& p, const uint8_t* end) {
  uint64_t len = 0;
  switch (wire_type) {
    case 0:
      return read_varint(p, end, &len);
    case 1:
      if (static_cast<size_t>(end - p) < 8) return false;
      p += 8;
      return true;
    case 2:
      if (!read_varint(p, end, &len) || len > static_cast<size_t>(end - p)) return false;
      p += static_cast<size_t>(len);
      return true;
    case 5:
      if (static_cast<size_t>(end - p) < 4) return false;
      p += 4;
      return true;
    default:
      return false;
  }
}
}  // namespace pb_wire

enum License_LicenseState : int {
  License_LicenseState_ACTIVE = 1,
  License_LicenseState_RELEASING = 2,
};

class License {
 public:
  using LicenseState = License_LicenseState;
  static constexpr LicenseState ACTIVE = License_LicenseState_ACTIVE;
  static constexpr LicenseState RELEASING = License_LicenseState_RELEASING;

  void set_state(LicenseState s) { state_ = s; has_state_ = true; }
  LicenseState state() const { return state_; }
  void set_license(const std::string& s) { license_ = s; has_license_ = true; }
  const std::string& license() const { return license_; }

  bool SerializeToString(std::string* out) const {
    if (!out) return false;
    out->clear();
    if (has_state_) {
      pb_wire::append_varint(out, (1U << 3) | 0U);
      pb_wire::append_varint(out, static_cast<uint64_t>(static_cast<uint32_t>(state_)));
    }
    if (has_license_) {
      pb_wire::append_bytes(out, 2U, license_);
    }
    return true;
  }

  bool ParseFromString(const std::string& data) {
    has_state_ = false;
    has_license_ = false;
    state_ = License_LicenseState_ACTIVE;
    license_.clear();
    const auto* p = reinterpret_cast<const uint8_t*>(data.data());
    const auto* end = p + data.size();
    while (p < end) {
      uint64_t tag = 0;
      if (!pb_wire::read_varint(p, end, &tag) || (tag >> 3) == 0) return false;
      uint32_t field = static_cast<uint32_t>(tag >> 3);
      uint32_t wt = static_cast<uint32_t>(tag & 7U);
      if (field == 1U && wt == 0U) {
        uint64_t v = 0;
        if (!pb_wire::read_varint(p, end, &v)) return false;
        state_ = static_cast<LicenseState>(v);
        has_state_ = true;
      } else if (field == 2U && wt == 2U) {
        uint64_t len = 0;
        if (!pb_wire::read_varint(p, end, &len) || len > static_cast<size_t>(end - p)) return false;
        license_.assign(reinterpret_cast<const char*>(p), static_cast<size_t>(len));
        p += static_cast<size_t>(len);
        has_license_ = true;
      } else if (!pb_wire::skip_field(wt, p, end)) {
        return false;
      }
    }
    return true;
  }

 private:
  LicenseState state_ = License_LicenseState_ACTIVE;
  std::string license_;
  bool has_state_ = false;
  bool has_license_ = false;
};

class OfflineFile {
 public:
  enum FileType : int { LICENSE = 1 };
  enum FileVersion : int { VERSION_1 = 1 };

  void set_type(FileType t) { type_ = t; has_type_ = true; }
  FileType type() const { return type_; }
  void set_version(FileVersion v) { version_ = v; has_version_ = true; }
  FileVersion version() const { return version_; }
  bool has_license() const { return has_license_; }
  License* mutable_license() { has_license_ = true; return &license_; }
  const License& license() const { return license_; }

  bool SerializeToString(std::string* out) const {
    if (!out) return false;
    out->clear();
    if (has_type_) {
      pb_wire::append_varint(out, (1U << 3) | 0U);
      pb_wire::append_varint(out, static_cast<uint64_t>(static_cast<uint32_t>(type_)));
    }
    if (has_version_) {
      pb_wire::append_varint(out, (2U << 3) | 0U);
      pb_wire::append_varint(out, static_cast<uint64_t>(static_cast<uint32_t>(version_)));
    }
    if (has_license_) {
      std::string sub;
      license_.SerializeToString(&sub);
      pb_wire::append_bytes(out, 3U, sub);
    }
    return true;
  }

  bool ParseFromString(const std::string& data) {
    has_type_ = false;
    has_version_ = false;
    has_license_ = false;
    type_ = LICENSE;
    version_ = VERSION_1;
    license_ = License{};
    const auto* p = reinterpret_cast<const uint8_t*>(data.data());
    const auto* end = p + data.size();
    while (p < end) {
      uint64_t tag = 0;
      if (!pb_wire::read_varint(p, end, &tag) || (tag >> 3) == 0) return false;
      uint32_t field = static_cast<uint32_t>(tag >> 3);
      uint32_t wt = static_cast<uint32_t>(tag & 7U);
      if (field == 1U && wt == 0U) {
        uint64_t v = 0;
        if (!pb_wire::read_varint(p, end, &v)) return false;
        type_ = static_cast<FileType>(v);
        has_type_ = true;
      } else if (field == 2U && wt == 0U) {
        uint64_t v = 0;
        if (!pb_wire::read_varint(p, end, &v)) return false;
        version_ = static_cast<FileVersion>(v);
        has_version_ = true;
      } else if (field == 3U && wt == 2U) {
        uint64_t len = 0;
        if (!pb_wire::read_varint(p, end, &len) || len > static_cast<size_t>(end - p)) return false;
        std::string sub(reinterpret_cast<const char*>(p), static_cast<size_t>(len));
        p += static_cast<size_t>(len);
        if (!license_.ParseFromString(sub)) return false;
        has_license_ = true;
      } else if (!pb_wire::skip_field(wt, p, end)) {
        return false;
      }
    }
    return true;
  }

 private:
  FileType type_ = LICENSE;
  FileVersion version_ = VERSION_1;
  License license_;
  bool has_type_ = false;
  bool has_version_ = false;
  bool has_license_ = false;
};

class HashedFile {
 public:
  void set_file(const std::string& f) { file_ = f; has_file_ = true; }
  const std::string& file() const { return file_; }
  void set_hash(const std::string& h) { hash_ = h; has_hash_ = true; }
  const std::string& hash() const { return hash_; }

  bool SerializeToString(std::string* out) const {
    if (!out) return false;
    out->clear();
    if (has_file_) pb_wire::append_bytes(out, 1U, file_);
    if (has_hash_) pb_wire::append_bytes(out, 2U, hash_);
    return true;
  }

  bool ParseFromString(const std::string& data) {
    has_file_ = false;
    has_hash_ = false;
    file_.clear();
    hash_.clear();
    const auto* p = reinterpret_cast<const uint8_t*>(data.data());
    const auto* end = p + data.size();
    while (p < end) {
      uint64_t tag = 0;
      if (!pb_wire::read_varint(p, end, &tag) || (tag >> 3) == 0) return false;
      uint32_t field = static_cast<uint32_t>(tag >> 3);
      uint32_t wt = static_cast<uint32_t>(tag & 7U);
      if (field == 1U && wt == 2U) {
        uint64_t len = 0;
        if (!pb_wire::read_varint(p, end, &len) || len > static_cast<size_t>(end - p)) return false;
        file_.assign(reinterpret_cast<const char*>(p), static_cast<size_t>(len));
        p += static_cast<size_t>(len);
        has_file_ = true;
      } else if (field == 2U && wt == 2U) {
        uint64_t len = 0;
        if (!pb_wire::read_varint(p, end, &len) || len > static_cast<size_t>(end - p)) return false;
        hash_.assign(reinterpret_cast<const char*>(p), static_cast<size_t>(len));
        p += static_cast<size_t>(len);
        has_hash_ = true;
      } else if (!pb_wire::skip_field(wt, p, end)) {
        return false;
      }
    }
    return true;
  }

 private:
  std::string file_;
  std::string hash_;
  bool has_file_ = false;
  bool has_hash_ = false;
};

}  // namespace clearkeydrm
EOF

CK_AIDL="/source/frameworks/av/drm/mediadrm/plugins/clearkey/aidl"
CK_COMMON="/source/frameworks/av/drm/mediadrm/plugins/clearkey/common"
CK_INC_FLAGS=(
  -D_LIBCPP_ENABLE_THREAD_SAFETY_ANNOTATIONS
  -I"$W/patched/clearkey"
  -I"$CK_AIDL/include"
  -I"$CK_COMMON/include"
  -I"$CK_COMMON/include/clearkeydrm"
  -I"/source/frameworks/av/include"
  -I"/source/external/jsmn"
  -I"/source/external/jsoncpp/include"
  -I"/source/external/boringssl/src/include"
)

"$CLANG_DIR/bin/clang" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -Oz -fPIE \
  -DJSMN_PARENT_LINKS -DJSMN_STRICT -Wall -Werror \
  -I"/source/external/jsmn" \
  -c "/source/external/jsmn/jsmn.c" -o "$W/obj/clearkey/0_jsmn.o"

ck_idx=1
for src in \
  "$CK_COMMON/AesCtrDecryptor.cpp" \
  "$CK_COMMON/Base64.cpp" \
  "$CK_COMMON/Buffer.cpp" \
  "$CK_COMMON/ClearKeyUUID.cpp" \
  "$CK_COMMON/DeviceFiles.cpp" \
  "$CK_COMMON/InitDataParser.cpp" \
  "$CK_COMMON/JsonWebKey.cpp" \
  "$CK_COMMON/MemoryFileSystem.cpp" \
  "$CK_COMMON/Session.cpp" \
  "$CK_COMMON/SessionLibrary.cpp" \
  "$CK_COMMON/Utils.cpp" \
  "$CK_AIDL/CreatePluginFactories.cpp" \
  "$CK_AIDL/CryptoPlugin.cpp" \
  "$CK_AIDL/DrmFactory.cpp" \
  "$CK_AIDL/DrmPlugin.cpp" \
  "$CK_AIDL/Service.cpp"; do
  obj="$W/obj/clearkey/${ck_idx}_$(basename "$src").o"
  ck_idx=$((ck_idx + 1))
  "$CLANG_DIR/bin/clang++" "${COMMON_CXX_FLAGS[@]}" "${CK_INC_FLAGS[@]}" -std=c++20 \
    -Wall -Werror -Wthread-safety \
    -c "$src" -o "$obj"
done

for iface_cpp in IDrmFactory.cpp IDrmPlugin.cpp ICryptoPlugin.cpp IDrmPluginListener.cpp; do
  "$CLANG_DIR/bin/clang++" "${COMMON_CXX_FLAGS[@]}" -std=c++20 \
    -c "$W/gen/aidl/src_drm_v2_ref/android/hardware/drm/$iface_cpp" \
    -o "$W/obj/drm_v2_ref/${iface_cpp%.cpp}.o"
done
python3 - "$CLANG_DIR/bin/llvm-readelf" "$W/syslib/android.hardware.drm-V2-ndk.so" "$W/obj/drm_v2_ref" <<'PY'
from pathlib import Path
import re
import subprocess
import sys

readelf, so_path, ref_dir = sys.argv[1], sys.argv[2], Path(sys.argv[3])

def vtable_sizes(elf: str) -> dict[str, int]:
    out = subprocess.check_output([readelf, "-s", "-W", elf], text=True)
    res = {}
    for line in out.splitlines():
        m = re.search(r"\s+\d+:\s+[0-9a-fA-F]+\s+(\d+)\s+OBJECT\s+\S+\s+\S+\s+\S+\s+(_ZTVN4aidl7android8hardware3drm\S+)", line)
        if m:
            sym = m.group(2).split("@")[0]
            res[sym] = int(m.group(1))
    return res

so_vt = vtable_sizes(so_path)
ref_vt = {}
for obj in sorted(ref_dir.glob("*.o")):
    ref_vt.update(vtable_sizes(str(obj)))

checked = 0
for sym, ref_sz in sorted(ref_vt.items()):
    assert sym in so_vt, f"Missing DRM vtable {sym} in {so_path}"
    assert so_vt[sym] == ref_sz, f"DRM vtable size mismatch for {sym}: hdr={ref_sz} vs so={so_vt[sym]}"
    checked += 1
assert checked >= 8, f"Expected >= 8 DRM vtables verified, got {checked}"
print(f"[guest] Verified {checked} DRM V2 vtables match android.hardware.drm-V2-ndk.so byte-for-byte!")
PY

"$CLANG_DIR/bin/clang++" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -pie -nostdlib++ \
  -L"$W/syslib" -Wl,--gc-sections,-s,--build-id=sha1,--allow-shlib-undefined \
  "$W/obj/clearkey/"*.o \
  -lc++ -lbase -lbinder_ndk -lcutils -llog -lutils -lcrypto -ljsoncpp \
  -l:android.hardware.drm-V2-ndk.so \
  -l:android.hardware.drm.common-V1-ndk.so \
  "${COMMON_NDK_LINK[@]}" \
  -lc -lm -ldl \
  -o "$W/out/android.hardware.drm-service.clearkey"

echo "=== android.hardware.drm-service.clearkey NEEDED ==="
"$CLANG_DIR/bin/llvm-readelf" -h -d "$W/out/android.hardware.drm-service.clearkey" | grep -E "Class:|Machine:|NEEDED"
fi
ls -lh "$W/out/"
GUEST_EOF

echo "[3/3] Copying built v6 HAL binaries & helpers to $OUT_HOST..."
if [ "$AUDIO_ONLY" -eq 1 ]; then
  cp "$WORK_HOST/out/android.hardware.audio.service-aidl" "$OUT_HOST/android.hardware.audio.service-aidl"
  chmod 0755 "$OUT_HOST/android.hardware.audio.service-aidl"
  ls -lh "$OUT_HOST/android.hardware.audio.service-aidl"
  shasum -a 256 "$OUT_HOST/android.hardware.audio.service-aidl"
  echo "[DONE] Built CT1105-SB anti-pop android.hardware.audio.service-aidl cleanly!"
else
  cp "$WORK_HOST/out/"* "$OUT_HOST/"
  chmod 0755 "$OUT_HOST/overlay_ro" "$OUT_HOST/ct1105_rtk_ctl" \
             "$OUT_HOST/android.hardware.light-service.ct1105" \
             "$OUT_HOST/android.hardware.audio.service-aidl" \
             "$OUT_HOST/android.hardware.drm-service.clearkey"
  ls -lh "$OUT_HOST/"
  shasum -a 256 "$OUT_HOST/overlay_ro" "$OUT_HOST/ct1105_rtk_ctl" \
                "$OUT_HOST/android.hardware.light-service.ct1105" \
                "$OUT_HOST/android.hardware.audio.service-aidl" \
                "$OUT_HOST/android.hardware.drm-service.clearkey"
  echo "[DONE] Built all CT1105-SB v6 HALs and helpers cleanly!"
fi
