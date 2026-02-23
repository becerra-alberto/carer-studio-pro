#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 scripts/reingest.py 2>&1 | tee data/reingest_output.log
