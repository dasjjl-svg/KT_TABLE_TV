#!/bin/sh
# KT 테이블TV(CT1105-SB) 원클릭 도구 한 줄 실행기 (macOS · Linux x86_64).
#
#   curl -fsSL https://github.com/dasjjl-svg/KT_TABLE_TV/releases/latest/download/KT-TableTV.sh | sh
#
# 1. 최신 릴리스의 원클릭 실행파일과 SHA-256 파일을 받아 대조한다.
# 2. 사용자 폴더의 KT_TableTV_Data/bin/에 두고 바로 실행한다. 같은 파일이 이미 있으면 다시 받지 않는다.
#
# 이 실행기는 내려받기와 실행만 한다. USB나 TV에 쓰는 일은 실행파일이 확인을 받은 뒤에 한다.
# 실행파일에 인자를 넘기려면: curl ... | sh -s -- selftest
#
# 환경 변수
#   CT1105_RELEASE_TAG       최신 릴리스 대신 쓸 태그 (예: v0.33-liveusb)
#   CT1105_RELEASE_BASE_URL  릴리스 대신 쓸 주소 (file:// 가능, 시험용)
#   CT1105_ONECLICK_HOME     작업 폴더 (기본: ~/KT_TableTV_Data)
#   CT1105_NO_RUN=1          받기와 검증만 하고 실행하지 않는다
set -u

REPO_URL=https://github.com/dasjjl-svg/KT_TABLE_TV
# 최신 릴리스에 실행파일이 없을 때 쓰는 태그. 실행파일을 새 태그로 게시하면 함께 올린다.
FALLBACK_TAG=v0.33-liveusb

fail() { printf '[!] %s\n' "$1" >&2; exit 1; }

sha256_of() {
    if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
    else sha256sum "$1" | cut -d' ' -f1
    fi
}

# fetch <주소> <파일>: 실패하면 반쯤 받은 파일을 남기지 않는다.
fetch() {
    rm -f "$2.part"
    if curl -fL --retry 3 -sS -o "$2.part" "$1"; then mv -f "$2.part" "$2"; return 0; fi
    rm -f "$2.part"
    return 1
}

# 파이프로 받다가 끊겨도 반만 실행되지 않게 전체를 함수로 감싼다.
main() {
    command -v curl >/dev/null 2>&1 || fail "curl이 필요합니다."
    command -v shasum >/dev/null 2>&1 || command -v sha256sum >/dev/null 2>&1 || fail "shasum 또는 sha256sum이 필요합니다."

    case "$(uname -s)" in
        Darwin) ASSET=KT-TableTV-OneClick-macOS ;;
        Linux)
            [ "$(uname -m)" = x86_64 ] || fail "Linux는 x86_64만 지원합니다: $(uname -m)"
            ASSET=KT-TableTV-OneClick-Linux-x64 ;;
        *) fail "macOS와 Linux에서만 실행됩니다. Windows에서는 PowerShell용 명령을 사용하세요." ;;
    esac

    WORK=${CT1105_ONECLICK_HOME:-$HOME/KT_TableTV_Data}
    BIN_DIR=$WORK/bin
    BIN=$BIN_DIR/$ASSET
    mkdir -p "$BIN_DIR" || fail "작업 폴더를 만들지 못했습니다: $BIN_DIR"

    if [ -n "${CT1105_RELEASE_BASE_URL:-}" ]; then
        FIRST=$CT1105_RELEASE_BASE_URL SECOND=
    elif [ -n "${CT1105_RELEASE_TAG:-}" ]; then
        FIRST=$REPO_URL/releases/download/$CT1105_RELEASE_TAG SECOND=
    else
        FIRST=$REPO_URL/releases/latest/download SECOND=$REPO_URL/releases/download/$FALLBACK_TAG
    fi
    BASE=
    if fetch "$FIRST/$ASSET.sha256" "$BIN.sha256" 2>/dev/null; then BASE=$FIRST
    elif [ -n "$SECOND" ] && fetch "$SECOND/$ASSET.sha256" "$BIN.sha256"; then BASE=$SECOND
    fi
    [ -n "$BASE" ] || fail "릴리스에서 $ASSET.sha256 파일을 받지 못했습니다. 인터넷 연결을 확인하세요."

    EXPECTED=$(cut -d' ' -f1 "$BIN.sha256" | tr 'A-F' 'a-f' | tr -d '\r\n')
    case "$EXPECTED" in
        *[!0-9a-f]*|'') fail "받은 SHA-256 파일의 형식이 올바르지 않습니다." ;;
    esac
    [ "${#EXPECTED}" -eq 64 ] || fail "받은 SHA-256 파일의 형식이 올바르지 않습니다."

    if [ -f "$BIN" ] && [ "$(sha256_of "$BIN")" = "$EXPECTED" ]; then
        echo "[KT-TableTV] 이미 받은 실행파일을 사용합니다."
    else
        echo "[KT-TableTV] 원클릭 실행파일을 받고 있습니다..."
        fetch "$BASE/$ASSET" "$BIN.new" || fail "실행파일을 받지 못했습니다: $BASE/$ASSET"
        ACTUAL=$(sha256_of "$BIN.new")
        if [ "$ACTUAL" != "$EXPECTED" ]; then
            rm -f "$BIN.new"
            fail "SHA-256이 다릅니다 (기대값 $EXPECTED, 실제 $ACTUAL). 다시 실행해 주세요."
        fi
        mv -f "$BIN.new" "$BIN"
    fi
    chmod 0755 "$BIN"
    [ "$(uname -s)" = Darwin ] && { xattr -c "$BIN" 2>/dev/null || true; }

    if [ "${CT1105_NO_RUN:-}" = 1 ]; then
        echo "[KT-TableTV] 준비했습니다. 실행하지 않습니다: $BIN"
        exit 0
    fi
    export CT1105_ONECLICK_HOME="$WORK"
    # curl | sh 로 실행하면 표준 입력이 파이프다. 실행파일이 키보드 입력을 받도록 터미널에 다시 연결한다.
    if [ ! -t 0 ]; then
        if (exec </dev/tty) 2>/dev/null; then exec "$BIN" "$@" </dev/tty; fi
        echo "[KT-TableTV] 터미널을 찾지 못했습니다. 터미널에서 직접 실행하세요: $BIN"
        exit 0
    fi
    exec "$BIN" "$@"
}

main "$@"
