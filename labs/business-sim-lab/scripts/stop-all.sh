#!/usr/bin/env bash
set -euo pipefail
LAB=${LAB:-/home/aipc/business-sim-lab}
self=$$
for p in /proc/[0-9]*; do pid=${p##*/}; [ "$pid" = "$self" ] && continue; [ -r "$p/cmdline" ] || continue; cmd=$(tr '\0' ' ' < "$p/cmdline"); case "$cmd" in *"$LAB"*) kill -TERM "$pid" 2>/dev/null || true;; esac; done
sleep 1
echo 'lab processes requested to stop; shared services untouched'
