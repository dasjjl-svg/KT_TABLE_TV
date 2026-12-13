#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Builds the standalone on-device CT1105-SB ARM64 NEON speech recognition engine:
#   1. Quantizes pinned multilingual Whisper ggml-base.bin -> ggml-base-q5_1.bin (~57 MiB)
#      without touching experimental-voice/
#   2. Cross-compiles static 64-bit AArch64 (Cortex-A53 ASIMD/NEON + musl + libc++)
#      ct1105_whisperd inside Lima 'abi' using pinned AOSP prebuilts
#   3. Smoke-tests real HTTP POST /v1/transcribe Korean speech inference on ARM64 Linux
set -euo pipefail

export PATH="/opt/homebrew/bin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_PROJECT="$(cd "$SCRIPT_DIR/../../../../../.." && pwd)"
PROJECT="${PROJECT_ROOT:-$DEFAULT_PROJECT}"

WHISPER_SRC="$PROJECT/hardware/lineage-port/targets/android-16-tv/experimental-voice/vendor/whisper.cpp"
BASE_MODEL="$PROJECT/hardware/lineage-port/targets/android-16-tv/experimental-voice/vendor/ggml-base.bin"
OUT_HOST="$PROJECT/runtime/lineage-23.2/boot-ct1105-sb-bringup/voice-hal-20261201"
WORK_HOST="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-voice-20261201"
MAC_QUANT_BUILD="$PROJECT/runtime/lineage-23.2/host/whisper-quantize-macos"

mkdir -p "$OUT_HOST" "$WORK_HOST/src"

if [ ! -s "$OUT_HOST/ggml-base-q5_1.bin" ]; then
  echo "[1/3] Building macOS whisper-quantize and quantizing multilingual ggml-base.bin -> q5_1..."
  cmake -S "$WHISPER_SRC" -B "$MAC_QUANT_BUILD" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
    -DGGML_METAL=OFF -DGGML_ACCELERATE=ON -DGGML_BLAS=OFF \
    -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_SERVER=OFF >/dev/null
  cmake --build "$MAC_QUANT_BUILD" --target whisper-quantize --parallel 4 >/dev/null
  "$MAC_QUANT_BUILD/bin/whisper-quantize" "$BASE_MODEL" "$OUT_HOST/ggml-base-q5_1.bin.tmp" q5_1
  mv "$OUT_HOST/ggml-base-q5_1.bin.tmp" "$OUT_HOST/ggml-base-q5_1.bin"
fi
ls -lh "$OUT_HOST/ggml-base-q5_1.bin"

echo "[2/3] Staging whisper.cpp (read-only copy) + ct1105_whisperd.cpp for ARM64 static musl build..."
rsync -a --delete --exclude='.git' "$WHISPER_SRC/" "$WORK_HOST/whisper-src/"
cp "$SCRIPT_DIR/tools/ct1105_whisperd.cpp" "$WORK_HOST/src/ct1105_whisperd.cpp"
cp "$SCRIPT_DIR/tools/ct1105_cx20921_ctl.c" "$WORK_HOST/src/ct1105_cx20921_ctl.c"
cp "$SCRIPT_DIR/tools/ct1105_resetprop.c" "$WORK_HOST/src/ct1105_resetprop.c"
cp "$OUT_HOST/ggml-base-q5_1.bin" "$WORK_HOST/ggml-base-q5_1.bin"

# Generate a short Korean speech WAV via macOS Korean TTS ('유나') in /tmp for real ARM64 smoke test
rm -f "$WORK_HOST/ko_test.wav" "$WORK_HOST/ko_test.aiff"
if command -v say >/dev/null 2>&1 && command -v afconvert >/dev/null 2>&1; then
  say -v Yuna -o "$WORK_HOST/ko_test.aiff" "안녕하세요 유튜브 뮤직 틀어줘" 2>/dev/null || \
    say -o "$WORK_HOST/ko_test.aiff" "hello youtube music" 2>/dev/null || true
  if [ -f "$WORK_HOST/ko_test.aiff" ]; then
    afconvert -f WAVE -d LEI16@16000 -c 1 "$WORK_HOST/ko_test.aiff" "$WORK_HOST/ko_test.wav"
    rm -f "$WORK_HOST/ko_test.aiff"
  fi
fi

LIMA_HOME="$PROJECT/runtime/abi-linux/l" "$PROJECT/hardware/tooling/lima/bin/limactl" shell abi -- bash -s <<'GUEST_EOF'
set -euo pipefail
unset LANG LANGUAGE LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE LC_MONETARY LC_MESSAGES || true
export LANG=C LC_ALL=C

W="/work/ct1105-voice-20261201"
GCC_TC="/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8"
CLANG_DIR="/source/prebuilts/clang/host/linux-x86/clang-r563880c"
CMAKE_BIN="/source/prebuilts/cmake/linux-x86/bin/cmake"
NINJA_BIN="/usr/bin/ninja"
MUSL_SYS="/source/prebuilts/build-tools/sysroots/aarch64-unknown-linux-musl"

export LD_LIBRARY_PATH="$GCC_TC/sysroot/usr/lib:$GCC_TC/sysroot/lib64:$GCC_TC/x86_64-linux/lib64:$CLANG_DIR/lib"

rm -rf "$W/build-arm64" "$W/out"
mkdir -p "$W/build-arm64" "$W/out"

cat > "$W/toolchain-aarch64-musl.cmake" <<EOF
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
set(CMAKE_SYSROOT "$MUSL_SYS")
set(CMAKE_C_COMPILER "$CLANG_DIR/bin/clang")
set(CMAKE_CXX_COMPILER "$CLANG_DIR/bin/clang++")
set(CMAKE_AR "$CLANG_DIR/bin/llvm-ar")
set(CMAKE_RANLIB "$CLANG_DIR/bin/llvm-ranlib")
set(CMAKE_C_COMPILER_TARGET "aarch64-unknown-linux-musl")
set(CMAKE_CXX_COMPILER_TARGET "aarch64-unknown-linux-musl")
set(CMAKE_C_FLAGS_INIT "--sysroot=$MUSL_SYS -march=armv8-a+simd -mcpu=cortex-a53 -O3 -ffunction-sections -fdata-sections")
set(CMAKE_CXX_FLAGS_INIT "--sysroot=$MUSL_SYS -stdlib=libc++ -march=armv8-a+simd -mcpu=cortex-a53 -O3 -ffunction-sections -fdata-sections")
EOF

"$CMAKE_BIN" -S "$W/whisper-src" -B "$W/build-arm64" -G Ninja \
  -DCMAKE_MAKE_PROGRAM="$NINJA_BIN" \
  -DCMAKE_TOOLCHAIN_FILE="$W/toolchain-aarch64-musl.cmake" \
  -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=OFF \
  -DGGML_OPENMP=OFF \
  -DGGML_NATIVE=OFF \
  -DGGML_CPU_ARM_ARCH=armv8-a \
  -DGGML_BLAS=OFF \
  -DWHISPER_BUILD_TESTS=OFF \
  -DWHISPER_BUILD_EXAMPLES=OFF \
  -DWHISPER_BUILD_SERVER=OFF

"$CMAKE_BIN" --build "$W/build-arm64" --parallel "$(nproc)"

"$CLANG_DIR/bin/clang++" \
  --target=aarch64-unknown-linux-musl \
  --sysroot="$MUSL_SYS" \
  -stdlib=libc++ \
  -march=armv8-a+simd -mcpu=cortex-a53 -O3 \
  -ffunction-sections -fdata-sections \
  -I"$W/whisper-src/include" \
  -I"$W/whisper-src/ggml/include" \
  "$W/src/ct1105_whisperd.cpp" \
  "$W/build-arm64/src/libwhisper.a" \
  "$W/build-arm64/ggml/src/libggml.a" \
  "$W/build-arm64/ggml/src/libggml-cpu.a" \
  "$W/build-arm64/ggml/src/libggml-base.a" \
  -fuse-ld=lld -rtlib=compiler-rt -unwindlib=libunwind -static \
  -Wl,--gc-sections,-s,--build-id=sha1 \
  -L"$CLANG_DIR/lib/aarch64-unknown-linux-musl" \
  -lc++ -lc++abi -lunwind -lpthread -lm -lc \
  -o "$W/out/ct1105_whisperd"

"$CLANG_DIR/bin/llvm-readelf" -h -l "$W/out/ct1105_whisperd" | grep -E "Class:|Machine:|Type:|INTERP|DYNAMIC" || true
ls -lh "$W/out/ct1105_whisperd"

"$CLANG_DIR/bin/clang" \
  --target=aarch64-unknown-linux-musl \
  --sysroot="$MUSL_SYS" \
  -march=armv8-a+simd -mcpu=cortex-a53 -Os \
  -ffunction-sections -fdata-sections \
  "$W/src/ct1105_cx20921_ctl.c" \
  -fuse-ld=lld -rtlib=compiler-rt -static \
  -Wl,--gc-sections,-s,--build-id=sha1 \
  -lc \
  -o "$W/out/ct1105_cx20921_ctl"
ls -lh "$W/out/ct1105_cx20921_ctl"

"$CLANG_DIR/bin/clang" \
  --target=aarch64-unknown-linux-musl \
  --sysroot="$MUSL_SYS" \
  -march=armv8-a+simd -mcpu=cortex-a53 -Os \
  -ffunction-sections -fdata-sections \
  "$W/src/ct1105_resetprop.c" \
  -fuse-ld=lld -rtlib=compiler-rt -static \
  -Wl,--gc-sections,-s,--build-id=sha1 \
  -lc \
  -o "$W/out/ct1105_resetprop"
ls -lh "$W/out/ct1105_resetprop"

echo "[guest] Running live ARM64 loopback /healthz + /v1/transcribe smoke test..."
"$W/out/ct1105_whisperd" --model "$W/ggml-base-q5_1.bin" --port 18799 --threads 4 &
WPID=$!
trap 'kill $WPID 2>/dev/null || true' EXIT
sleep 0.5

python3 - "$W/ko_test.wav" <<'PY'
import json, pathlib, struct, sys, time, urllib.request

health = urllib.request.urlopen("http://127.0.0.1:18799/healthz", timeout=5).read().decode()
print("healthz:", health)
assert json.loads(health)["ok"] is True

# 1. Digital silence fast-path test
silence_pcm = b"\x00\x00" * 16000
silence_wav = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", len(silence_pcm) + 36, b"WAVE",
                          b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", len(silence_pcm)) + silence_pcm
req = urllib.request.Request("http://127.0.0.1:18799/v1/transcribe", data=silence_wav,
                             headers={"Content-Type": "audio/wav", "X-Language": "ko"}, method="POST")
print("silence:", urllib.request.urlopen(req, timeout=10).read().decode())

# 2. Real Korean spoken phrase test (if generated)
ko_path = pathlib.Path(sys.argv[1])
if ko_path.is_file():
    raw = ko_path.read_bytes()
    # Normalize any extra chunks from afconvert into canonical 44-byte RIFF PCM16 WAV
    idx = raw.find(b"data")
    if idx > 0:
        sz = struct.unpack_from("<I", raw, idx + 4)[0]
        pcm = raw[idx + 8 : idx + 8 + min(sz, 320000)]
        pcm = pcm[: len(pcm) - (len(pcm) % 2)]
        wav = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", len(pcm) + 36, b"WAVE",
                          b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", len(pcm)) + pcm
        t0 = time.monotonic()
        req2 = urllib.request.Request("http://127.0.0.1:18799/v1/transcribe", data=wav,
                                      headers={"Content-Type": "audio/wav", "X-Language": "ko"}, method="POST")
        resp2 = urllib.request.urlopen(req2, timeout=60).read().decode("utf-8")
        dt = time.monotonic() - t0
        print(f"korean ({dt:.2f}s):", resp2)
        parsed = json.loads(resp2)
        assert parsed["language"] == "ko" and len(parsed["text"]) > 0
PY

kill "$WPID" 2>/dev/null || true
wait "$WPID" 2>/dev/null || true
trap - EXIT
GUEST_EOF

cp "$WORK_HOST/out/ct1105_whisperd" "$OUT_HOST/ct1105_whisperd"
cp "$WORK_HOST/out/ct1105_cx20921_ctl" "$OUT_HOST/ct1105_cx20921_ctl"
cp "$WORK_HOST/out/ct1105_resetprop" "$OUT_HOST/ct1105_resetprop"
chmod 0755 "$OUT_HOST/ct1105_whisperd" "$OUT_HOST/ct1105_cx20921_ctl" "$OUT_HOST/ct1105_resetprop"
rm -rf "$WORK_HOST/whisper-src" "$WORK_HOST/ko_test.wav" "$WORK_HOST/ggml-base-q5_1.bin"
ls -lh "$OUT_HOST/"
shasum -a 256 "$OUT_HOST/ct1105_whisperd" "$OUT_HOST/ggml-base-q5_1.bin"
echo "[DONE] Built and ARM64-verified ct1105_whisperd + ggml-base-q5_1.bin!"
