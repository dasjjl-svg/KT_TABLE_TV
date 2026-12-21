#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B scripts/lineage_oneclick.py prepare-extractor "$@"
