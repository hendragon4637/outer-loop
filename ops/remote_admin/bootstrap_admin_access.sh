#!/usr/bin/env bash
set -Eeuo pipefail

# Run once on Ubuntu from an already trusted administrative SSH session:
#   sudo bash ops/remote_admin/bootstrap_admin_access.sh
# Then paste the PUBLIC key generated on the human device when prompted.

if [[ "$(id -u)" -ne 0 ]]; then echo 'Run with sudo/root' >&2; exit 1; fi
. /etc/os-release
[[ "${ID:-}" == ubuntu ]] || { echo 'Ubuntu only' >&2; exit 1; }

ADMIN_USER='outer-loop-admin'
ADMIN_HOME='/opt/outer-loop-admin'
REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

read -r -p 'Paste the HUMAN DEVICE SSH PUBLIC KEY (ssh-ed25519 ...): ' PUBKEY
[[ "$PUBKEY" =~ ^ssh-ed25519[[:space:]]+[A-Za-z0-9+/=]+([[:space:]].*)?$ ]] || {
  echo 'Expected an ssh-ed25519 public key; no changes made.' >&2; exit 2;
}

apt-get update
apt-get install -y python3 python3-venv openssh-server sudo rsync
id "$ADMIN_USER" >/dev/null 2>&1 || useradd --create-home --home-dir "$ADMIN_HOME" --shell /bin/bash "$ADMIN_USER"
install -d -o root -g root -m 0755 "$ADMIN_HOME"
install -d -o root -g root -m 0755 "$ADMIN_HOME/server"
python3 -m venv "$ADMIN_HOME/.venv"
"$ADMIN_HOME/.venv/bin/pip" install --disable-pip-version-check 'mcp>=1.27,<2'
install -o root -g root -m 0644 "$REPO_ROOT/outer_loop/remote_admin_mcp.py" "$ADMIN_HOME/server/remote_admin_mcp.py"

# Stage an immutable copy of the reviewed repository for the fixed runtime installer.
install -d -o root -g root -m 0755 /opt/outer-loop/repo
rsync -a --exclude='.git' --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.env' --exclude='*.env' --exclude='outer-loop-home' --exclude='.venv' --exclude='*.sqlite3*' "$REPO_ROOT/" /opt/outer-loop/repo/
chown -R root:root /opt/outer-loop/repo
install -o root -g root -m 0755 "$REPO_ROOT/ops/remote_admin/outer-loop-admin" /usr/local/sbin/outer-loop-admin
install -o root -g root -m 0440 "$REPO_ROOT/ops/remote_admin/outer-loop-admin.sudoers" /etc/sudoers.d/outer-loop-admin
visudo -cf /etc/sudoers.d/outer-loop-admin

install -d -o root -g root -m 0755 "$ADMIN_HOME/.ssh"
printf 'command="%s/.venv/bin/python %s/server/remote_admin_mcp.py",restrict %s\n' \
  "$ADMIN_HOME" "$ADMIN_HOME" "$PUBKEY" > "$ADMIN_HOME/.ssh/authorized_keys"
chown root:root "$ADMIN_HOME/.ssh/authorized_keys"
chmod 0644 "$ADMIN_HOME/.ssh/authorized_keys"

cat <<EOF
Provisioning bridge installed.
SSH account: $ADMIN_USER
Forced command: $ADMIN_HOME/.venv/bin/python $ADMIN_HOME/server/remote_admin_mcp.py
The SSH key is restricted (no PTY, forwarding, agent, or X11). The account has
NOPASSWD access only to the six exact outer-loop-admin subcommands in sudoers.
Do not add general shell or wildcard sudo permissions.
EOF
