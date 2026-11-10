#!/usr/bin/env bash
# Run a command against a quarantined artifact with no network, no env, no home, read-only inputs.
# usage: confined_run.sh IN_DIR OUT_DIR -- cmd args...   (cmd sees /in ro, /out rw, /tmp tmpfs)
set -euo pipefail
IN=$1; OUT=$2; shift 2; [ "$1" = "--" ] && shift
exec systemd-run --user --scope -q -p MemoryMax=1500M -p MemorySwapMax=0 -p CPUQuota=100% -p TasksMax=400 \
 timeout 60 bwrap --unshare-all --die-with-parent --new-session --clearenv \
 --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
 --proc /proc --dev /dev --tmpfs /tmp --dir /tmp/home \
 --ro-bind "$IN" /in --bind "$OUT" /out \
 --setenv PATH /usr/bin:/bin --setenv HOME /tmp/home --chdir /out "$@"
