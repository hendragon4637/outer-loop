#!/usr/bin/env bash
set -euo pipefail
LAB=${LAB:-/home/aipc/business-sim-lab}
find "$LAB" -type f ! -path '*/.git/*' ! -path '*/.venv/*' ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > "$LAB/evidence/SHA256SUMS"
sha256sum "$LAB/evidence/SHA256SUMS"
