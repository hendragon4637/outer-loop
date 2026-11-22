# Persistent Owner approval — workstation workflow (v1)

**Owner-workstation tool, not an AI-device service.** This preserves the existing
Ed25519 policy format and verifies the exact canonical SHA-256 approved by the
Owner before signing. No signing key is sent to the AI device, Principal, or
Executor. It does not change the deterministic merge gate.

## Mac without the Outer Loop repository (recommended for this Owner)

The Mac is **not allowed to hold the factory repository**. Use only the
single-file, self-contained \`tools/owner_approve.py\`. It imports Python
standard-library modules plus \`cryptography\` and does **not** import
\`outer_loop\` or need LangGraph or a repository checkout.

**Deployment (once):** The AI-device administrator installs the reviewed
script at \`/home/aipc/owner-approve/owner_approve.py\` (not in an Executor
worktree). On the Mac, independently verify its source/revision before running
and copy that **one file** over the existing SSH connection:

\`\`\`sh
scp aipc@192.168.1.14:/home/aipc/owner-approve/owner_approve.py ~/owner_approve.py
python3 -m pip install --user cryptography
python3 ~/owner_approve.py enroll --remote aipc@192.168.1.14
\`\`\`

The installer must not copy any other repository source. If the Mac already
has \`~/.outer-loop-owner/owner.key\` and \`owner.pub\`, enrollment reuses them
and refuses to overwrite them. Verify the displayed SHA-256 fingerprint against
the independent Owner record (for the previous order sample:
\`47b5ddf0997641d91f69380094ce142760e88614a4b354024a0df6a4af393ced\`).
Store and back up the private key on the Mac, never on the device.

For **each new project**, after explicitly approving the exact project policy
SHA-256, run:

\`\`\`sh
python3 ~/owner_approve.py approve --project <project-id> --sha256 <approved-policy-sha256>
\`\`\`

The command displays the full proposed policy's scope, hashes, gate commands,
budget, expiry and key fingerprint. Type \`APPROVE\` only if the displayed
content matches what you authorized. It fetches the policy through strict
SSH host-key checking, signs it on the Mac, and transfers only the public key
and signed policy. The AI device must independently verify the signature and
configured Owner fingerprint before activation.

The key setup persists across chats and restarts. Each **new project** still
requires one explicit Owner authorization, not repeat enrollment.

**Important:** This is a standalone, human-confirmed CLI, not automatic signing
of Plannotator clicks. No agent or device service can manufacture the signature.
The Mac must have Python 3.11+, \`cryptography\`, \`scp\`, a trusted SSH host key
and a reachable device. A Mac where \`pip --user\` is restricted should install
only \`cryptography\` into a small, Mac-local venv; the repository is not needed.

## Once per Owner workstation

Run on your trusted Mac/Linux workstation with Python 3.11+, `cryptography`,
and the checked-out `outer-loop` repository. Configure an SSH key and verify
the AI-device's host key in `~/.ssh/known_hosts` first.

```sh
python -m outer_loop.owner_approval_workflow_v1 enroll --remote aipc@192.168.1.14
```

- Creates `~/.outer-loop-owner/owner.key` (mode 0600) and `owner.pub`, if
  neither exists. Reuses a valid existing matching key pair.
- Saves `~/.outer-loop-owner/approval-config.json` (mode 0600), containing
  the SSH destination, key location and public-key fingerprint.
- Refuses to change an existing enrollment automatically. Back up the private
  key securely: losing it requires an explicit identity rotation.
- On a different workstation, enrollment is separate and should reuse the
  Owner's existing key through a secure Owner-controlled transfer if desired;
  new machine keys are **not** silently trusted on the AI device.

## Once per approved project (including new Claude Desktop sessions)

Principal prepares the project, frozen manifest and **unsigned** policy in
`~/outer-loop-approval/<project-id>/policy.unsigned.json` on the AI device.
Principal then shows the canonical policy SHA-256 alongside the full scope,
gate commands and budget in the Owner approval proposal.

After independently reviewing and explicitly approving that **exact** policy,
the Owner runs one command on the trusted workstation:

```sh
python -m outer_loop.owner_approval_workflow_v1 approve \
  --project orders-api-sample-e2e \
  --sha256 <64-character-approved-canonical-policy-sha256>
```

The tool fetches the exact policy over SSH with strict host-key checking;
checks the independent SHA-256, project identity, expiry (maximum 30 days),
path scope and policy shape; displays scope/budget; asks for an explicit
`APPROVE`; signs using the **existing** private key; verifies locally; and
uploads **only** `owner.pub` and `policy.signed.json` to the already-created
project approval directory. It does not enable services or launch a run.

**A Plannotator click alone is not a cryptographic signature.** Principal
must not invoke or automate the Owner command, supply the confirmation, or
forge approval. The Owner-supplied digest must be independently reviewed, not
blindly copied from an untrusted agent instruction. Fail closed if the
workstation signer is offline or the digest changes. The AI device still
verifies `policy.signed.json` with its configured public key and performs
normal sandbox/preflight/gate checks before execution.

## Device-side identity check (every project, takes seconds)

`approve` prints the Owner key fingerprint it signed with, and `enroll` printed it once. Before activating a project,
Principal compares the uploaded `owner.pub` with the fingerprint the Owner stated:

```sh
python -m outer_loop.autonomy_owner_v1 fingerprint --pubkey ~/outer-loop-approval/<project-id>/owner.pub
```

A mismatch, or an `owner.pub` the Owner did not enroll, means STOP: the device trusts whichever public key its configuration points
at, so an unexpected key would let an agent self-authorize. Only `owner.pub` and `policy.signed.json` ever cross to the device.

## Permanent Principal workflow rule

For all future sessions, load this procedure from the repository rather than
reconstructing key generation, signing scripts, or SCP instructions in chat.

1. Prepare a bounded project and frozen policy; show project scope, exact
   canonical policy SHA-256, expiry and budget for **one** Owner decision.
2. Stop at `OWNER_SIGNATURE_REQUIRED` only when no valid signature exists;
   show only the one-line `approve` command. Do not regenerate an Owner key.
3. After Owner reports authorization, verify the signed policy and resume the
   **same** approved project. Do not reopen planning, change frozen criteria,
   or request additional routine approvals.
4. Defer unrelated security/UX improvements; escalate a genuine blocker once,
   with the exact reason. Never expand the Owner's authority automatically.
5. A signed policy authorizes only its named project(s), manifest, paths,
   budget and expiry; subsequent projects require a fresh explicit approval.

### Limitations

This is a persistent **single-command Owner approval**, not a background
one-click Plannotator signer. That would require a trusted, authenticated
Owner-side approval UI/service and an independently verified integration;
neither exists in this PR. It intentionally does not grant Principal access
to signing keys or automatically authenticate Plannotator events.

The tool expects standard OpenSSH `scp`/SSH access, a preexisting destination
directory and a matching current-repo `autonomy_policy_v1` schema. No Windows
native shell guarantees are claimed; WSL or a Mac/Linux owner terminal is
suitable. No paid model calls or AI-device deployments are needed for the
owner-tool unit tests.

Test locally:

```sh
python -m pytest -q tests/test_owner_approval_workflow_v1.py
```
