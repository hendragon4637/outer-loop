#!/usr/bin/env bash
set -euo pipefail
LAB=${LAB:-/home/aipc/business-sim-lab}
limit=(systemd-run --user --quiet --wait --collect --pipe -p MemoryMax=3G -p MemorySwapMax=0 -p CPUQuota=200% -p TasksMax=128 -p NoNewPrivileges=yes -p RuntimeMaxSec=300s --)
"$LAB/scripts/resource-check.sh"
"${limit[@]}" "$LAB/environments/vending/.venv/bin/python" "$LAB/vendors/vending-bench/scripts/local_run.py" --seed 1 > "$LAB/results/vending-smoke.txt"
"${limit[@]}" "$LAB/environments/mesa/.venv/bin/python" "$LAB/smoke/mesa_models.py" --seed 17 --output "$LAB/results/mesa-smoke.json" >/dev/null
"${limit[@]}" "$LAB/environments/simpy/.venv/bin/python" "$LAB/smoke/simpy_factory.py" --seed 23 --json "$LAB/results/simpy-smoke.json" --csv "$LAB/results/simpy-smoke.csv" >/dev/null
"${limit[@]}" /usr/bin/env -i PATH=/usr/bin:/bin HOME="$LAB/environments/marketplace/home" PYTHONNOUSERSITE=1 "$LAB/environments/marketplace/.venv/bin/python" "$LAB/smoke/marketplace_protocol.py" --seed 31 --output "$LAB/results/marketplace-smoke.json" >/dev/null
"$LAB/scripts/verify.sh"
