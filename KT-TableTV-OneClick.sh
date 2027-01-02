#!/bin/sh
set -eu
cd "$(dirname "$0")"

# Start the current installer by default. Lineage-1/2/3 still pass Live-USB subcommands.
case "${1-}" in
  ''|--changes|--verify|--stock|selftest) exec ./KT-TableTV.sh "$@" ;;
esac

if [ "$(uname -s)" = "Darwin" ]; then
  exec ./KT-TableTV-OneClick.command "$@"
fi

TAG="${CT1105_RELEASE_TAG:-v0.33-liveusb}"
BASE="${CT1105_RELEASE_BASE_URL:-https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/$TAG}"
BIN_DIR="runtime/bin"
BIN="$BIN_DIR/KT-TableTV-OneClick-Linux-x64"
SHA_FILE="$BIN.sha256"

mkdir -p "$BIN_DIR"
if [ ! -x "$BIN" ]; then
  echo "[KT-TableTV-OneClick] 파이썬 불필요 Linux 올인원 실행파일 다운로드 중..."
  curl -fL "$BASE/KT-TableTV-OneClick-Linux-x64.sha256" -o "$SHA_FILE"
  curl -fL "$BASE/KT-TableTV-OneClick-Linux-x64" -o "$BIN.part"
  EXP="$(awk '{print $1}' "$SHA_FILE" | tr 'A-F' 'a-f')"
  ACT="$(sha256sum "$BIN.part" | awk '{print $1}' | tr 'A-F' 'a-f')"
  if [ "$EXP" != "$ACT" ]; then
    rm -f "$BIN.part"
    echo "[!] SHA-256 무결성 검증 실패 (기대값 $EXP, 실제 $ACT)" >&2
    exit 1
  fi
  mv -f "$BIN.part" "$BIN"
  chmod 0755 "$BIN"
fi

exec "$BIN" "$@"
