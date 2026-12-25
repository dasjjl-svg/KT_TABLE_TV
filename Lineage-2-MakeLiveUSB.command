#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec ./KT-TableTV-OneClick.command make-liveusb "$@"
