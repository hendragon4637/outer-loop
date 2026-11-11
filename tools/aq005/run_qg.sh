#!/bin/bash
# Confined runner: no network, cleared env, factory checkout read-only at /w, only $SCRATCH writable. Edit paths for your host.
WT="${1:?factory worktree (ro)}"; SCRATCH="${2:?scratch dir}"; SCRIPT="${3:?script}"
SP=/opt/aipc/meta-outer-loop-system/.venv/lib/python3.12/site-packages
PY=/home/aipc/.local/share/uv/python/cpython-3.12.13-linux-x86_64-gnu
exec bwrap --unshare-all --die-with-parent --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind /etc/alternatives /etc/alternatives --proc /proc --dev /dev --tmpfs /tmp \
  --ro-bind "$SP" /pysite --ro-bind "$PY" /uvpy --ro-bind "$WT" /w --bind "$SCRATCH" /scratch --ro-bind "$SCRIPT" /run.py --chdir /scratch --clearenv \
  --setenv PYTHONPATH /w:/pysite --setenv HOME /tmp --setenv PYTHONDONTWRITEBYTECODE 1 --setenv TZ UTC --setenv OUTER_LOOP_RUNTIME_GUARDS strict --setenv OUTER_LOOP_RAILS_DISABLED 1 \
  /uvpy/bin/python3.12 /run.py
