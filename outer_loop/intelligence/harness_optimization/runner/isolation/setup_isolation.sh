#!/usr/bin/env bash
# One-time (idempotent) setup of the probe runner's isolation. Run as root:  sudo ./setup_isolation.sh [user]
#   creates a no-login system user, and a firewall chain that lets ONLY that uid talk to loopback
#   (the runner's allowlisting proxy is the single way out), persisted by a systemd oneshot.
#   sudo ./setup_isolation.sh --remove [user]    # drop the rule, chain and unit (keeps the user)
# Touches nothing else: the rule matches one uid, so Docker/UFW traffic of other users is unaffected.
set -euo pipefail

REMOVE=0
if [ "${1:-}" = "--remove" ]; then REMOVE=1; shift; fi
USER_NAME="${1:-hopt-agent}"
UNIT=/etc/systemd/system/hopt-agent-firewall.service
INSTALLED=/usr/local/sbin/hopt-setup-isolation.sh

[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }

if [ "$REMOVE" = 1 ]; then
  for ipt in iptables ip6tables; do
    while $ipt -C OUTPUT -m owner --uid-owner "$USER_NAME" -j HOPT_AGENT 2>/dev/null; do
      $ipt -D OUTPUT -m owner --uid-owner "$USER_NAME" -j HOPT_AGENT
    done
    $ipt -F HOPT_AGENT 2>/dev/null && $ipt -X HOPT_AGENT 2>/dev/null || true
  done
  systemctl disable --now hopt-agent-firewall.service 2>/dev/null || true
  rm -f "$UNIT" "$INSTALLED"; systemctl daemon-reload
  echo "removed firewall rule and unit for $USER_NAME"
  exit 0
fi

id "$USER_NAME" >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin "$USER_NAME"

for ipt in iptables ip6tables; do
  $ipt -N HOPT_AGENT 2>/dev/null || $ipt -F HOPT_AGENT
  $ipt -A HOPT_AGENT -o lo -j ACCEPT
  $ipt -A HOPT_AGENT -j REJECT
  $ipt -C OUTPUT -m owner --uid-owner "$USER_NAME" -j HOPT_AGENT 2>/dev/null \
    || $ipt -I OUTPUT 1 -m owner --uid-owner "$USER_NAME" -j HOPT_AGENT
done

install -m 755 "$0" "$INSTALLED"
cat > "$UNIT" <<EOF
[Unit]
Description=Probe runner agent-user firewall ($USER_NAME: loopback only)
After=network-pre.target ufw.service docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$INSTALLED $USER_NAME

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable hopt-agent-firewall.service >/dev/null 2>&1
echo "ok: user=$USER_NAME uid=$(id -u "$USER_NAME") rule installed, persisted via hopt-agent-firewall.service"
