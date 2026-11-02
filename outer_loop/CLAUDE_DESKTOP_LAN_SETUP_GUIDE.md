# Claude Desktop → Ubuntu AI Host: LAN SSH Provisioning Guide

**Purpose:** let Claude Desktop running on a human-controlled Windows or macOS device configure and verify approved parts of the Ubuntu AI host over the local network, without moving Claude subscription credentials to Ubuntu.

**Design:** Claude Desktop starts a local MCP process using SSH as its transport. SSH connects over LAN to a dedicated Ubuntu account whose authorized key forces one restricted MCP provisioning server. The MCP server exposes named actions only; it does not expose a shell, arbitrary paths, package names, URLs, or command arguments.

> This is distinct from a Claude *remote connector*. Anthropic documents that remote connectors are reached from Anthropic's cloud infrastructure and therefore cannot directly reach a private LAN-only service. Local MCP servers configured in Claude Desktop run on the human device and can use its local network. See the official references at the end.

## 1. Topology and trust boundaries

```text
Claude Desktop (Windows or macOS)
  └─ local MCP stdio process: ssh -T outer-loop-admin
       └─ LAN SSH (key auth, pinned host key)
            └─ Ubuntu account: outer-loop-admin
                 └─ forced command: remote_admin_mcp.py
                      └─ sudo -n /usr/local/sbin/outer-loop-admin <fixed-action>
                           ├─ preflight           (read-only)
                           ├─ install-base        (mutating)
                           ├─ install-research-stack (mutating, optional)
                           ├─ install-outer-loop-runtime (mutating)
                           ├─ install-data-science-stack (mutating, optional)
                           └─ verify              (read-only)
```

- Claude/Gemini subscription sessions stay on the human devices. They are not copied to Ubuntu.
- The SSH private key stays on the human device. Only its public key is installed on Ubuntu.
- The Ubuntu provisioning account has no interactive shell through this key: `authorized_keys` forces the MCP server and disables PTY and forwarding.
- The root-owned command router accepts only six fixed actions. Do not add a general shell tool or wildcard sudo permission.
- Mutating MCP tools should be approved in Claude Desktop's tool-use confirmation UI. Read each action and its output before approving the next step.
- This is an administrative setup channel, not the normal mission/lifecycle MCP server. Keep the two identities separate.

## 2. Prepare Ubuntu using an existing trusted administrator session

These bootstrap steps are intentionally performed once by the human, because the first provisioning bridge cannot install itself before SSH access exists.

1. Ensure Ubuntu is on a trusted private LAN. Give it a DHCP reservation or stable address. Do not expose SSH to the public internet.
2. From the human device, establish ordinary SSH access to an existing Ubuntu administrator account and verify the host fingerprint through a trusted channel. Do not accept an unknown host key blindly.
3. Copy this repository to Ubuntu (Git clone or `scp`) and enter its root directory. The repository must contain `ops/remote_admin/` and `outer_loop/remote_admin_mcp.py`.
4. Run the bootstrap script from the trusted administrator session:

   ```bash
   sudo bash ops/remote_admin/bootstrap_admin_access.sh
   ```

5. When prompted, paste the **public key** generated in section 3. The script creates `outer-loop-admin`, installs an isolated Python environment and MCP SDK v1, installs the root-owned action router and exact sudoers rules, and configures a forced-command SSH key. The public-key file and `.ssh` directory are root-owned so the restricted account cannot rewrite its own SSH authorization policy.
6. Verify the sudoers file was validated by `visudo` (the script fails if validation fails). Do not grant the account membership in `sudo` or `docker` groups.

The bootstrap script installs the provisioning bridge and stages a root-owned copy of the reviewed repository at `/opt/outer-loop/repo`. It does not install the complete research stack or configure the firewall. The base action installs OpenSSH, Git, Python/venv, build tools, tmux, SQLite, UFW and Fail2ban packages; it deliberately does not enable a new firewall policy that could lock out a remote administrator.

## 3. Generate a dedicated SSH key on the human device

Use a different key from personal GitHub keys and from any ordinary interactive SSH key.

### Windows (PowerShell)

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.ssh" | Out-Null
ssh-keygen -t ed25519 -a 64 -f "$env:USERPROFILE\.ssh\outer_loop_admin_ed25519" -C "claude-desktop-outer-loop-admin"
Get-Content "$env:USERPROFILE\.ssh\outer_loop_admin_ed25519.pub"
```

Copy only the `.pub` output into the Ubuntu bootstrap prompt. Protect the private key with a passphrase and unlock it with the Windows OpenSSH agent before launching Claude Desktop. If the agent is unavailable, use the operating-system SSH agent service; do not remove the passphrase merely to make automation convenient.

### macOS (Terminal)

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
ssh-keygen -t ed25519 -a 64 -f ~/.ssh/outer_loop_admin_ed25519 -C claude-desktop-outer-loop-admin
cat ~/.ssh/outer_loop_admin_ed25519.pub
```

Copy only the `.pub` output into the Ubuntu bootstrap prompt. Use macOS Keychain/ssh-agent to unlock the passphrase-protected key.

## 4. Configure SSH host alias on the human device

Add the following to `~/.ssh/config` (Windows: `%USERPROFILE%\.ssh\config`; macOS: `~/.ssh/config`). Replace the host address. Use the exact known-hosts entry created after verifying the fingerprint in step 2.

```sshconfig
Host outer-loop-admin
    HostName 192.168.1.50
    User outer-loop-admin
    IdentityFile ~/.ssh/outer_loop_admin_ed25519
    IdentitiesOnly yes
    BatchMode yes
    StrictHostKeyChecking yes
    UserKnownHostsFile ~/.ssh/known_hosts
    ConnectTimeout 10
    ServerAliveInterval 30
    ServerAliveCountMax 3
```

Set restrictive permissions on macOS/Linux:

```bash
chmod 600 ~/.ssh/config ~/.ssh/outer_loop_admin_ed25519
```

Test the SSH transport. The forced command starts an MCP process, so a normal shell prompt is **not** expected. `ssh -T outer-loop-admin` may appear to hang while waiting for MCP input; terminate it with Ctrl-C after confirming it does not ask for a password or host-key acceptance. A more definitive test is to start Claude Desktop and inspect its local MCP server status/logs.

## 5. Configure Claude Desktop local MCP

Open Claude Desktop → **Settings → Developer → Edit Config** (the exact menu can vary by release). Fully quit Claude Desktop before manual edits and restart it afterward.

### Windows config

File: `%APPDATA%\Claude\claude_desktop_config.json`

Use an absolute path to Windows OpenSSH:

```json
{
  "mcpServers": {
    "ubuntu-provisioner": {
      "command": "C:\\Windows\\System32\\OpenSSH\\ssh.exe",
      "args": ["-T", "outer-loop-admin"]
    }
  }
}
```

If other MCP servers already exist, merge this entry into the existing `mcpServers` object; do not overwrite the whole file.

### macOS config

File: `~/Library/Application Support/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "ubuntu-provisioner": {
      "command": "/usr/bin/ssh",
      "args": ["-T", "outer-loop-admin"]
    }
  }
}
```

Restart Claude Desktop. Check **Settings → Developer** or the Connectors/tools list for `ubuntu-provisioner`. Local MCP configuration is different from adding a remote connector URL.

## 6. Ask Claude to provision in stages

Start with a read-only request:

> Use `ubuntu-provisioner.host_preflight` only. Report Ubuntu version, CPU, RAM, free disk, IP addresses and currently installed tools. Do not install or modify anything yet.

Review the output and verify that it is the intended AI host. Then, in a separate turn:

> Install the baseline prerequisites using `ubuntu-provisioner.install_base_prerequisites`. This changes Ubuntu packages. Explain the action before requesting approval. Do not change firewall policy, users, SSH configuration or credentials.

Open Science Desktop is a separate optional product, not installed by the generic research-dependencies action. For the exact `ai4s-research/open-science` workbench used for data science and analysis, follow `OPEN_SCIENCE_DESKTOP_INTEGRATION.md`. Recommended first: install the interactive desktop on the human Windows/macOS device. Only install the upstream headless `osd` server on Ubuntu if a persistent Ubuntu-hosted research workbench is explicitly needed. Do not confuse it with OSF / Open Science Framework, and do not copy Claude subscription credentials to the Ubuntu host.

Optional research dependencies:

> If the host has adequate free disk and the baseline is verified, install the optional R/scientific-computing OS dependencies using `ubuntu-provisioner.install_research_compute_stack`. Do not install every domain application or Python package yet.

After the baseline, ask Claude to install the application runtime from the staged source:

> Install the staged Outer Loop runtime using `ubuntu-provisioner.install_outer_loop_runtime`. This creates an isolated virtual environment and an unprivileged data directory. It must not create `.env`, insert provider credentials, open network ports or enable systemd services. Report dependency installation results and any failed checks.

Optional data-science Python packages (run only after confirming available disk space):

> Install the optional data-science profile using `ubuntu-provisioner.install_data_science_stack`. This installs JupyterLab, NumPy, pandas, Polars, SciPy, DuckDB, DVC and MLflow into the Outer Loop virtual environment. Do not install large datasets or start Jupyter on a public interface.

Finally:

> Run `ubuntu-provisioner.verify_host_setup` and compare it with the preflight. Report missing items and any unexpected changes. Do not continue to repository deployment until I approve the plan.

The tool set does not offer arbitrary shell access. The runtime installer uses the reviewed source snapshot staged during bootstrap; updating code requires a separately reviewed repository sync and rerunning the runtime installer. Do not use the provisioning account as the long-running application service identity.

## 7. Windows + WSL notes

- If Claude Desktop is the Windows application, configure the Windows path and use Windows OpenSSH. Do not assume it can resolve a WSL-only `ssh` binary or WSL paths.
- WSL may separately run Claude Code or worker tools with its own SSH config and keys. Keep that identity separate unless you intentionally configure a second authorized key.
- The Ubuntu AI host remains the central factory. WSL is a human-device execution environment, not the Ubuntu factory host.

## 8. Security and recovery checklist

- [ ] Ubuntu host fingerprint verified out-of-band and pinned in `known_hosts`.
- [ ] SSH key is dedicated, passphrase-protected, and private key remains on human device.
- [ ] `outer-loop-admin` key has `restrict` and forced command in `authorized_keys`.
- [ ] `/usr/local/sbin/outer-loop-admin` and `/etc/sudoers.d/outer-loop-admin` are root-owned and not writable by the SSH user.
- [ ] `visudo -cf /etc/sudoers.d/outer-loop-admin` succeeds.
- [ ] No `NOPASSWD: ALL`, shell tool, wildcard command, or Docker-group membership was added.
- [ ] SSH is LAN/VPN-only; router port forwarding to TCP/22 is disabled.
- [ ] Backups and recovery path exist before service migration.
- [ ] Provisioning actions are run one at a time and outputs reviewed.

To revoke access, remove the matching line from `/opt/outer-loop-admin/.ssh/authorized_keys` and remove `/etc/sudoers.d/outer-loop-admin` if the bridge is no longer needed. Keep a separate trusted admin path until revocation is verified.

## 9. Troubleshooting

| Symptom | Check |
|---|---|
| Claude reports MCP process failed to start | Fully quit/reopen Claude Desktop; inspect Developer logs; verify absolute `ssh.exe`/`/usr/bin/ssh` path. |
| SSH asks for a password | The key was not installed, the agent is locked, or the wrong identity is selected. Check `ssh -vvv -T outer-loop-admin` in a terminal. |
| Host authenticity prompt appears | Stop. Verify the fingerprint via the Ubuntu console/admin channel, then add the verified host key. Do not disable strict checking. |
| `sudo: a password is required` | Check `visudo -c`, exact command path/arguments and ownership of the sudoers file. Do not broaden sudo permissions. |
| MCP server exits immediately | Check `/opt/outer-loop-admin/.venv/bin/python -c 'import mcp'` on Ubuntu and verify the forced-command path. |
| Works in terminal but not Claude Desktop | Ensure the OS SSH agent has the unlocked key in the GUI session; check Claude Desktop logs and absolute executable path. |

## 10. Official references

- [Claude Desktop: local MCP servers](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)
- [Claude: remote MCP connectors and network requirements](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)
- [Ubuntu Server: OpenSSH server, keys and SSH hardening](https://ubuntu.com/server/docs/how-to/security/openssh-server/)
- [Anthropic: Desktop Extensions / MCP packaging](https://www.anthropic.com/engineering/desktop-extensions)
