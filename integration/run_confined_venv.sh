#!/bin/bash
# Confined test runner with factory venv libs (read-only), no network, tmpfs /tmp, cleared env, no .env, no host home.
WT="${1:?worktree}"; shift
SP=/opt/aipc/meta-outer-loop-system/.venv/lib/python3.12/site-packages
PY=/home/aipc/.local/share/uv/python/cpython-3.12.13-linux-x86_64-gnu
exec bwrap --unshare-all --die-with-parent --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind /etc/alternatives /etc/alternatives --ro-bind /etc/ssl /etc/ssl --proc /proc --dev /dev --tmpfs /tmp \
  --ro-bind "$SP" /pysite --ro-bind "$PY" /uvpy --ro-bind "$WT" /w --chdir /w --clearenv \
  --setenv PYTEST_DISABLE_PLUGIN_AUTOLOAD 1 --setenv PYTHONPATH /pysite --setenv PATH /usr/bin:/bin --setenv HOME /tmp \
  --setenv PYTHONDONTWRITEBYTECODE 1 --setenv TZ UTC \
  /uvpy/bin/python3.12 -m pytest -p no:cacheprovider -q "$@"
