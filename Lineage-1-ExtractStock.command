#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec ./KT-TableTV-OneClick.command prepare-extractor "$@"
