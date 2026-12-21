#!/bin/zsh
set -eu
cd "$(dirname "$0")"
python3 -B scripts/lineage_oneclick.py prepare-extractor "$@"
