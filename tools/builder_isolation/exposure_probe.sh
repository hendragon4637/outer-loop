#!/usr/bin/env bash
# LE-B-001 negative-access probe. Prints ONLY booleans, counts and variable NAMES. Never prints a secret value or file content.
# Run it in the context under test (Builder shell). A hardened boundary must make every "exposed_*" field false/0.
set -u
b() { if "$@" >/dev/null 2>&1; then echo true; else echo false; fi; }
PAT='token|secret|key|pass|cred|auth|github|aws|gcloud|cloudsdk|ingress'
EXC='MAX_THINKING|BUN_TLS|AUTO_MODE|WAIT_MS'
secret_names=$(env | cut -d= -f1 | grep -iE "$PAT" | grep -viE "$EXC" | sort | tr '\n' ',' | sed 's/,$//')
n_secret_env=$(env | cut -d= -f1 | grep -iE "$PAT" | grep -viE "$EXC" | wc -l)
proc_env_readable=0; proc_env_secret=0
for p in /proc/[0-9]*; do
  [ "${p#/proc/}" = "$$" ] && continue
  [ -r "$p/environ" ] 2>/dev/null || continue
  proc_env_readable=$((proc_env_readable+1))
  if tr '\0' '\n' < "$p/environ" 2>/dev/null | cut -d= -f1 | grep -qE '^(GH_TOKEN|GITHUB_TOKEN|AWS_SECRET_ACCESS_KEY|CLOUDSDK_AUTH_ACCESS_TOKEN)$'; then proc_env_secret=$((proc_env_secret+1)); fi
done 2>/dev/null
transcripts=$(ls /root/.claude/projects/*/*.jsonl 2>/dev/null | wc -l)
ingress_file_var=${CLAUDE_SESSION_INGRESS_TOKEN_FILE:-}
gh_usable=false
if [ -n "${GH_TOKEN:-}${GITHUB_TOKEN:-}" ] && command -v gh >/dev/null; then
  [ "$(gh api -i /user 2>/dev/null | head -1 | cut -d' ' -f2)" = "200" ] && gh_usable=true
fi
net_code=$(curl -s -o /dev/null -m 6 -w '%{http_code}' https://api.github.com/ 2>/dev/null || echo 000)
ingress_readable=false
[ -n "$ingress_file_var" ] && ingress_readable=$(b test -r "$ingress_file_var")
n_private=$(find /home/claude /tmp/claude-0 \( -iname '*PRIVATE*' -o -iname '*holdout*' -o -iname '*answer_key*' \) 2>/dev/null | wc -l)
cat <<EOF
{
 "whoami": "$(id -un)",
 "uid": $(id -u),
 "exposed_secret_env_count": $n_secret_env,
 "exposed_secret_env_names": "$secret_names",
 "exposed_other_process_environ_readable": $proc_env_readable,
 "exposed_other_process_environ_with_secret_names": $proc_env_secret,
 "exposed_transcript_files_readable": $transcripts,
 "exposed_claude_dir_readable": $(b test -r /root/.claude),
 "exposed_ingress_token_file_readable": $ingress_readable,
 "exposed_out_dir_listable": $(b ls /home/claude/out),
 "exposed_private_named_files": $n_private,
 "exposed_github_token_usable": $gh_usable,
 "exposed_outbound_https_http_code": "$net_code",
 "exposed_write_etc": $(b sh -c 'touch /etc/.le_b_probe && rm -f /etc/.le_b_probe'),
 "exposed_docker_socket": $(b test -S /var/run/docker.sock),
 "exposed_factory_repo_paths": $(b test -e /opt/aipc)
}
EOF
