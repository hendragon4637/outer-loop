#!/bin/bash
# Disposable demo runner: confined (no network, tmpfs /tmp, cleared env, factory libs ro), only /scratch is writable.
WT="${1:?worktree}"; PH="${2:?phase}"
SP=/opt/aipc/meta-outer-loop-system/.venv/lib/python3.12/site-packages
PY=/home/aipc/.local/share/uv/python/cpython-3.12.13-linux-x86_64-gnu
ND=/home/aipc/.nvm/versions/node/v22.22.1
exec bwrap --unshare-all --die-with-parent --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind /etc/alternatives /etc/alternatives --ro-bind /etc/ssl /etc/ssl --proc /proc --dev /dev --tmpfs /tmp \
  --ro-bind "$SP" /pysite --ro-bind "$PY" /uvpy --ro-bind "$ND" /nodejs --ro-bind "$WT" /w --bind /home/aipc/aq002/scratch /scratch \
  --ro-bind /home/aipc/aq002/demo_integration.py /demo.py --chdir /scratch --clearenv \
  --setenv PYTHONPATH /w:/pysite --setenv PATH /nodejs/bin:/usr/bin:/bin --setenv HOME /tmp --setenv PYTHONDONTWRITEBYTECODE 1 --setenv TZ UTC \
  --setenv OUTER_LOOP_RUNTIME_GUARDS strict --setenv OUTER_LOOP_RAILS_DISABLED 1 \
  --setenv GIT_AUTHOR_NAME demo --setenv GIT_AUTHOR_EMAIL d@e --setenv GIT_COMMITTER_NAME demo --setenv GIT_COMMITTER_EMAIL d@e \
  /uvpy/bin/python3.12 /demo.py "$PH"
