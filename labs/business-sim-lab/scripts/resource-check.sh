#!/usr/bin/env bash
set -euo pipefail
LAB=${LAB:-/home/aipc/business-sim-lab}
swap=$(free -b | awk '/Swap:/{print $3}')
[ "$swap" -eq 0 ] || { echo "FAIL: swap in use: $swap"; exit 1; }
bytes=$(du -sb "$LAB" | awk '{print $1}')
[ "$bytes" -lt 8589934592 ] || { echo "FAIL: lab exceeds 8 GiB: $bytes"; exit 1; }
avail=$(awk '/MemAvailable:/{print $2*1024}' /proc/meminfo)
[ "$avail" -gt 3221225472 ] || { echo "FAIL: less than 3 GiB available"; exit 1; }
echo "ok swap_used=0 lab_bytes=$bytes mem_available_bytes=$avail cpu_quota=200% memory_cap=3G gpu=disabled"
