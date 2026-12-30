#!/bin/sh
# Build on macOS. No external Go modules.
set -eu
out=$1
mkdir -p "$out"
out=$(cd "$out" && pwd)
cd "$(dirname "$0")"
export CGO_ENABLED=0 GOTOOLCHAIN=local GOPROXY=off
build() {
    echo "build $1 $2"
    GOOS="$1" GOARCH="$2" go build -trimpath -buildvcs=false -ldflags='-s -w -buildid=' -o "$3" .
}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
name=KT-TableTV-OneClick
build windows amd64 "$out/$name-Windows-x64.exe"
build linux amd64 "$out/$name-Linux-x64"
build linux arm64 "$out/$name-Linux-arm64"
build darwin arm64 "$tmp/arm"
build darwin amd64 "$tmp/x64"
lipo -create "$tmp/arm" "$tmp/x64" -output "$out/$name-macOS"
chmod +x "$out/$name-macOS"
codesign -f -s - "$out/$name-macOS"
codesign --verify --strict "$out/$name-macOS"
"$out/$name-macOS" selftest
mkdir "$tmp/KT-TableTV-USB"
cp "$out/$name-macOS" "$tmp/KT-TableTV-USB/"
cp "./USB 만들기.command" "$tmp/KT-TableTV-USB/"
cp GO-LICENSE "$tmp/KT-TableTV-USB/"
(cd "$tmp"; /usr/bin/zip -q -X -r "$out/$name-macOS.zip" KT-TableTV-USB)
cp GO-LICENSE "$out/GO-LICENSE.txt"
