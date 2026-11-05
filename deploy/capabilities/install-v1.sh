#!/usr/bin/env bash
set -euo pipefail
prefix="${1:-/opt/aipc/factory-capabilities/v1}"
uv_bin="${UV_BIN:-/home/aipc/.local/bin/uv}"
mkdir -p "$prefix/bin" "$prefix/npm"
"$uv_bin" venv "$prefix/venv"
"$uv_bin" pip install --python "$prefix/venv/bin/python"   'markitdown[all]==0.1.5' 'python-docx==1.2.0' 'duckdb==2.0.0'   'pandera==0.35.0' 'semgrep==1.183.0'
npm install --prefix "$prefix/npm" '@ast-grep/cli@0.51.1'
ln -sfn "$prefix/npm/node_modules/.bin/ast-grep" "$prefix/bin/ast-grep"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
fetch() { curl -fsSLo "$2" "$1"; }
fetch https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz "$tmp/gitleaks.tgz"
echo '88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509  '"$tmp/gitleaks.tgz" | sha256sum -c -
tar -xzf "$tmp/gitleaks.tgz" -C "$tmp" gitleaks; install -m 0755 "$tmp/gitleaks" "$prefix/bin/gitleaks"
fetch https://github.com/aquasecurity/trivy/releases/download/v0.76.1/trivy_0.76.1_Linux-64bit.tar.gz "$tmp/trivy.tgz"
tar -xzf "$tmp/trivy.tgz" -C "$tmp" trivy; install -m 0755 "$tmp/trivy" "$prefix/bin/trivy"
test "$(sha256sum "$prefix/bin/trivy" | cut -d' ' -f1)" = d1dfca6ae10a1ad4540bb94e64f0510077c47008920a9b554986b39dca573d83
