#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../../../.." && pwd)"
PROJECT_ROOT="${PROJECT_ROOT:-$DEFAULT_PROJECT_ROOT}"

CAND_DIR="${CANDIDATE_DIR:-$PROJECT_ROOT/runtime/lineage-23.2/boot-ct1105-sb-bringup/candidate-20261130-bt-usb2hs-v4}"
DRY_RUN=0
SELECTOR_ARGS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --candidate-dir)
      CAND_DIR="$2"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --list-only)
      exec python3 "$SCRIPT_DIR/select_target_usb.py" --list-only
      ;;
    *)
      SELECTOR_ARGS+=("$1")
      shift
      ;;
  esac
done

IMG="$CAND_DIR/ct1105-lineage-23.2-candidate.img"
MANIFEST="$CAND_DIR/CANDIDATE_MANIFEST.json"

echo "=== [1/5] bt-usb2hs-v4 후보 이미지 무결성 확인 ==="
if [ ! -f "$IMG" ] || [ ! -f "$MANIFEST" ]; then
  echo "[!] 오류: 후보 이미지 또는 매니페스트를 찾을 수 없습니다: $IMG" >&2
  echo "    (PROJECT_ROOT=$PROJECT_ROOT, --candidate-dir 로 경로 지정 가능)" >&2
  exit 1
fi

EXPECTED_BYTES=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image"]["bytes"])' "$MANIFEST")
ACTUAL_BYTES=$(stat -f%z "$IMG")
if [ "$ACTUAL_BYTES" != "$EXPECTED_BYTES" ]; then
  echo "[!] 오류: 이미지 크기 불일치 ($ACTUAL_BYTES != $EXPECTED_BYTES)" >&2
  exit 1
fi

EXPECTED_SHA=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image"]["sha256"])' "$MANIFEST")
echo "[+] 이미지 크기 검증 완료 ($ACTUAL_BYTES bytes)"
echo "[*] SHA-256 해시 확인 중..."
ACTUAL_SHA=$(shasum -a 256 "$IMG" | awk '{print $1}')
if [ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]; then
  echo "[!] 오류: SHA-256 불일치 ($ACTUAL_SHA != $EXPECTED_SHA)" >&2
  exit 1
fi
echo "[+] SHA-256 일치: $ACTUAL_SHA"

echo "=== [2/5] 대상 USB 하드웨어/서명 검증 및 사용자 확인 ==="
TARGET_DISK=$(python3 "$SCRIPT_DIR/select_target_usb.py" \
  --protect-path "$SCRIPT_DIR" \
  --protect-path "$PROJECT_ROOT" \
  --protect-path "$CAND_DIR" \
  "${SELECTOR_ARGS[@]+"${SELECTOR_ARGS[@]}"}")

RDISK="/dev/r${TARGET_DISK#/dev/}"
echo "[+] 대상 USB 확정됨: $TARGET_DISK ($RDISK)"

if [ "$DRY_RUN" = "1" ]; then
  echo "[DRY-RUN] 실제 마운트 해제 및 dd 기록을 생략합니다."
  exit 0
fi

echo "=== [3/5] 마운트 해제 ($TARGET_DISK) ==="
diskutil unmountDisk "$TARGET_DISK"

echo "=== [4/5] Raw 이미지 기록 중 (Mac 비밀번호 입력 필요, 약 2~3분 소요) ==="
sudo dd if="$IMG" of="$RDISK" bs=4m status=progress conv=sync
sync

echo "=== [5/5] 마운트 해제 및 추출 준비 ($TARGET_DISK) ==="
diskutil unmountDisk "$TARGET_DISK" || true
echo ""
echo "[완료] bt-usb2hs-v4 후보 이미지 기록 완료 ($TARGET_DISK)!"
echo "이제 USB 스틱을 분리하여 CT1105-SB에 연결하실 수 있습니다."
