#!/usr/bin/env bash
# Regenerate the Factory Performance Dashboard from a read-only FIES snapshot, inside bubblewrap.
# Publishes releases/<hash> and swaps `current` atomically. On any failure the last good release stays in place.
set -euo pipefail
REPO=${REPO:-/opt/aipc/meta-outer-loop-system}
HOME_DIR=${OUTER_LOOP_HOME:-$REPO/outer-loop-home}
OUT=${PERF_OUT:-$HOME_DIR/performance-dashboard}
VENV=${VENV:-$REPO/.venv}
PY=${PY:-$VENV/bin/python}
UVPY=${UVPY:-$HOME/.local/share/uv/python}
mkdir -p "$OUT"; exec 9>"$OUT/.refresh.lock"; flock -n 9 || { echo "another refresh is running" >&2; exit 0; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
mkdir "$work/snap" "$work/out"; chmod 0777 "$work/out"
"$PY" - "$HOME_DIR/intelligence/fies.sqlite3" "$work/snap/fies.sqlite3" <<'PYEOF'
import sqlite3, sys
s = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True); d = sqlite3.connect(sys.argv[2])
s.backup(d); d.execute("pragma journal_mode=delete"); d.close(); s.close()
PYEOF
# only the outer_loop package, the interpreter and the snapshot are visible; no .env, no worktrees, no network
bwrap --unshare-all --die-with-parent --new-session --clearenv \
  --setenv PATH /usr/bin:/bin --setenv HOME /tmp/home --setenv LANG C.UTF-8 --setenv PYTHONDONTWRITEBYTECODE 1 --setenv PYTHONPATH /work \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind /etc/passwd /etc/passwd --ro-bind /etc/group /etc/group --ro-bind /etc/ld.so.cache /etc/ld.so.cache \
  --proc /proc --dev /dev --tmpfs /tmp --dir /tmp/home \
  --ro-bind "$VENV" "$VENV" --ro-bind "$UVPY" "$UVPY" \
  --ro-bind "$REPO/outer_loop" /work/outer_loop --ro-bind "$work/snap" /data --bind "$work/out" /out \
  --chdir /work "$PY" -m outer_loop.intelligence.factory_performance --db /data/fies.sqlite3 --out /out/index.html --json /out/kpi.json
# refuse to publish anything that looks like a path or credential
[ -s "$work/out/index.html" ] && [ -s "$work/out/kpi.json" ] || { echo "empty output; keeping previous release" >&2; exit 4; }
rc=0; grep -qE '(/home/|/opt/|/tmp/|/Users/|/root/|ghp_[A-Za-z0-9]{20,}|github_pat_|AKIA[0-9A-Z]{12,}|BEGIN [A-Z ]*PRIVATE KEY|sk-[A-Za-z0-9]{20,})' "$work/out/index.html" "$work/out/kpi.json" || rc=$?
[ "$rc" -eq 1 ] || { echo "leak scan hit or error (rc=$rc); keeping previous release" >&2; exit 3; }
sha=$(cat "$work/out/index.html" "$work/out/kpi.json" | sha256sum | cut -c1-12)
rel="$OUT/releases/$sha"
if [ ! -d "$rel" ]; then
  tmprel="$OUT/releases/.tmp-$sha-$$"; mkdir -p "$tmprel"; install -m 0644 "$work/out/index.html" "$work/out/kpi.json" "$tmprel/"
  "$PY" - "$tmprel" "$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo unknown)" <<'PYEOF'
import hashlib, json, sys, datetime, pathlib
r = pathlib.Path(sys.argv[1]); k = json.loads((r / "kpi.json").read_text())["all"]
h = lambda n: hashlib.sha256((r / n).read_bytes()).hexdigest()
(r / "manifest.json").write_text(json.dumps({"status": "DEPLOYED", "deployed_checkout_sha": sys.argv[2], "as_of": k["as_of"], "fies_events_used": k["integrity"]["used_events"],
    "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "index_html_sha256": h("index.html"), "kpi_json_sha256": h("kpi.json")}, indent=1) + "\n")
PYEOF
  sync; mv -T "$tmprel" "$rel"
fi
touch "$rel"
ln -sfn "$rel" "$OUT/current.tmp" && mv -T "$OUT/current.tmp" "$OUT/current"
cur=$(readlink -f "$OUT/current")
ls -1dt "$OUT"/releases/*/ | sed "s#/\$##" | tail -n +6 | { grep -vxF "$cur" || true; } | xargs -r rm -rf
rm -rf "$OUT"/releases/.tmp-* 2>/dev/null || true
echo "published $sha"
