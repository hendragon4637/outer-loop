# Cloud-session integration: setup guide

What this is: everything you need to set up once -- outside this
package's own code -- to turn on the two things this update adds:

1. **North-star audits that grade a live artifact through a cloud
   Claude Code/Cowork session's own browser**, reaching the AI device
   over your LAN (`method="use-cloud-browser"`, the new
   `await_cloud_findings` graph node, `northstar_audit_submit_findings`).
   The audit mechanism itself is unchanged otherwise -- it still writes
   straight to master, no branch/promote lifecycle, same as every
   existing audit.
2. **Inner-loop coding work a cloud session can do for real**, against
   a GitHub mirror of the project, while Gitea stays the authoritative,
   self-hosted system of record (`github_mirror.py`, `promote_from_
   github`). GitHub is a sync target only -- nothing about this reads
   from GitHub except `promote_from_github`'s own deliberate "bring a
   finished branch home" step.

Nothing here is executed by outer_loop itself except where noted --
most of this is you, once, on the AI device and on github.com.

See `outer_loop_evaluation_policy_real_run_procedure.md` for the same
kind of walkthrough covering last update's evaluation-policy loop; this
document follows the same shape.

---

## 0. Deploy this update first

Same deploy dance as every prior update -- see that document's own
step 0 for the full rationale. Short version:

1. Pull/copy this updated `outer_loop/` package onto the AI device.
2. Restart whatever process runs `outer_loop.mcp_server` (or just
   restart Claude Desktop, if it's the one launching the stdio
   subprocess).
3. Refresh the MCP tool list in whatever client you're using
   (`RefreshMcpTools` in a Claude Code/Cowork session; reopening the
   conversation or toggling the connector off/on in Claude Desktop
   proper).

New tools you should see after that refresh: `northstar_audit_submit_
findings`, `promote_from_github`. New CLI commands: `outer-loop northstar
audit-submit-findings`, `outer-loop promote-from-github`. New plan
method a compiled `EvaluationPlan` can use: `"use-cloud-browser"`.

No schema/migration step -- `base_dir`, `checkpoints.db`, `workspace/`,
`worktrees/` are all unchanged in shape. An **existing** project's
`.env` simply has no `OUTER_LOOP_PROJECT_PORT` key until you either
re-run its port assignment by hand (see step 2 below) or let a brand
new project pick one up automatically via `init_project`'s new default.

---

## 1. One-time firewall opening: a fixed port range, not per-audit

The design choice here (deliberately, for simplicity): open one
contiguous port range on the AI device's firewall, once, rather than
toggling a firewall rule open/closed around every individual audit.
`ports.py` is the software half of this -- it only ever hands out
ports inside that same range (`OUTER_LOOP_PORT_RANGE_START`/
`OUTER_LOOP_PORT_RANGE_END`, defaulting to **5000-5999**), so the
firewall rule and `ports.py`'s own validation agree on the same
boundary by construction.

**What you're actually opening:** inbound TCP to the AI device, from
your LAN only, for the configured range. Never open this to the public
internet -- the whole point of "the cloud session reaches the AI
device over the LAN" is that it's your LAN, not the open internet; if
your cloud session genuinely needs this over the internet instead, put
a VPN or a reverse-tunnel in front of it rather than widening this rule.

Pick whichever matches your AI device's firewall. Adjust the range to
match whatever you set `OUTER_LOOP_PORT_RANGE_START`/`_END` to, if you
override the 5000-5999 default in step 2.

**ufw** (Debian/Ubuntu):

```bash
sudo ufw allow from 192.168.0.0/16 to any port 5000:5999 proto tcp comment "outer_loop live artifacts"
sudo ufw reload
```

(swap `192.168.0.0/16` for whatever your actual LAN CIDR is)

**firewalld** (Fedora/RHEL/CentOS):

```bash
sudo firewall-cmd --permanent --zone=internal --add-port=5000-5999/tcp
sudo firewall-cmd --reload
```

(use `--zone=internal`, or whichever zone your LAN-facing interface is
actually bound to -- `firewall-cmd --get-active-zones` shows you)

**iptables** (direct, if you're not using ufw/firewalld on top of it):

```bash
sudo iptables -A INPUT -p tcp --dport 5000:5999 -s 192.168.0.0/16 -j ACCEPT
# persist however your distro expects (iptables-persistent, netfilter-persistent save, etc.)
```

**macOS (pf), if the AI device happens to be a Mac:**

```bash
# /etc/pf.anchors/outer_loop (create this file):
pass in proto tcp from 192.168.0.0/16 to any port 5000:5999
# then load it into /etc/pf.conf's anchor list and: sudo pfctl -f /etc/pf.conf
```

This is a one-time step. You do not need to touch the firewall again
when a new project is created, when a new audit runs, or when a
project's own assigned port changes within the range -- that's exactly
what "the port range, for simplicity" bought you over a dynamic
per-audit toggle.

**Also note the AI device's LAN address or hostname** (e.g. `192.168.
1.42`, or a stable mDNS/LAN hostname if you have one) -- the cloud
session needs this to actually reach the device once it knows which
port a given project is live on. There's no code anywhere in this
package that looks this up automatically (the AI device doesn't know
what its own "the cloud session should dial this" address is, and
guessing wrong across NAT/VPN setups is worse than just telling it
once); supply it to the cloud session out of band -- in the task
prompt you give it, or in whatever persistent instructions/memory that
session keeps for this project.

---

## 2. Per-project ports: usually nothing to do

`init_project` now assigns a project its own port automatically
(`assign_port=True` is the default) -- the next free port in the
configured range, written to that project's own `workspace/<project_
id>/.env` as `OUTER_LOOP_PROJECT_PORT`, the same untracked/gitignored
file `OUTER_LOOP_GITEA_URL`-style secrets already live in (see `git_
ops.load_project_env`). A project's Makefile/app is expected to read
`$OUTER_LOOP_PROJECT_PORT` rather than hardcode a port -- that's the
one convention this adds to the existing Makefile contract
(install/run/test/ready/stop targets, unchanged otherwise).

To override the default range (5000-5999), set these wherever the
`outer_loop` MCP server/CLI process itself runs -- not per-project:

```bash
export OUTER_LOOP_PORT_RANGE_START=6000
export OUTER_LOOP_PORT_RANGE_END=6999
```

Match the firewall rule from step 1 to whatever you actually set here.

**For a project created before this update** (no `OUTER_LOOP_PROJECT_
PORT` on file yet): nothing breaks -- audits and runs that don't use
`method="use-live-artifact"`/`"use-cloud-browser"` never look at this
key at all. Once that project actually needs a live artifact reachable
over the LAN, assign it a port by hand:

```bash
python3 -c "
from pathlib import Path
from outer_loop import ports
base_dir = Path('/path/to/your/outer-loop-home')
port = ports.allocate_port(base_dir)
ports.write_port_env(base_dir, 'your-project-id', port)
print(port)
"
```

(there's no CLI/MCP wrapper for this one -- it's a one-time backfill
for pre-existing projects, not something a normal workflow ever needs
to call again once a project has a port on file)

A project that will **never** run a live artifact at all (no `make
run`/`ready`/`stop` that does anything real) can skip this entirely --
pass `assign_port=False` to `init_project`, or just ignore the
assigned port; nothing requires it to be used.

---

## 3. GitHub setup: a mirror target, not a replacement for Gitea

Gitea stays exactly what it already was -- the authoritative,
self-hosted system of record, pushed to automatically on every
workspace-checkout commit (`_maybe_push`, unchanged). GitHub is purely
a one-way sync target so a cloud session (which can't reach your
self-hosted Gitea directly) has somewhere to clone from and push
inner-loop branches to. Nothing reads from GitHub except the one
deliberate `promote_from_github` step in section 5 below.

### 3a. Create a GitHub token

1. On github.com: Settings -> Developer settings -> Personal access
   tokens -> **Fine-grained tokens** (preferred) or classic.
2. Fine-grained: grant it **Administration: Read and write** (needed
   to create new repos under your account/org) and **Contents: Read
   and write** (needed to push) -- scoped to "All repositories" if you
   want new project repos to be created automatically by `ensure_repo`,
   or scoped to specific repos if you'd rather pre-create each
   project's GitHub repo by hand and narrow the token afterward.
   Classic token: the `repo` scope covers both.
3. Copy the token now -- GitHub only shows it once.

### 3b. Decide who owns the mirrored repos

- An **org**: set `OUTER_LOOP_GITHUB_OWNER` to the org's name. Repos
  are created via `POST /orgs/<owner>/repos`.
- **Your own personal account** (the default if you leave `OUTER_LOOP_
  GITHUB_OWNER` unset): repos are created via `POST /user/repos` under
  whichever account the token itself belongs to.

### 3c. Set the env vars

Same convention as `OUTER_LOOP_GITEA_URL`/`OUTER_LOOP_GITEA_TOKEN` --
process-level env vars wherever the `outer_loop` MCP server/CLI itself
runs, **not** a per-project `.env` (this isn't project-specific
configuration; it's "does this device mirror to GitHub at all"):

```bash
export OUTER_LOOP_GITHUB_TOKEN="ghp_...your token..."
export OUTER_LOOP_GITHUB_OWNER="your-org-or-username"   # optional -- defaults to the token's own /user login
```

Restart the MCP server process (or CLI's next invocation just picks
this up) after setting these -- same deploy-step-3 reasoning as
before. `github_mirror.is_configured()` is `True` once `OUTER_LOOP_
GITHUB_TOKEN` alone is set; `OUTER_LOOP_GITHUB_OWNER` is optional.

Once set, every existing workspace-checkout commit's `_maybe_push`
pushes to **both** Gitea and GitHub independently (one remote's
failure never blocks the other -- see `git_ops._maybe_push`). The
first push to a new project creates that project's GitHub repo
automatically (private, same name as `project_id`) via `github_mirror.
ensure_repo`.

### 3d. Confirm it's working

```bash
outer-loop init a-smoke-test-project
```

Check github.com for a new private repo named `a-smoke-test-project`
under the owner from 3b, with the project's seed commit on `master`.
If it's not there, re-check the token's scopes and `OUTER_LOOP_GITHUB_
OWNER` before anything else.

---

## 4. Inner-loop cloud work: branch convention

A cloud session doing real coding work against the GitHub mirror
should branch, never push straight to `master` on GitHub (master on
GitHub is a mirror of Gitea's master; a cloud session committing
straight to it would conflict with Gitea's own push on this device's
next commit). Convention, matching what `promote_from_github`'s own
docstring and scenario 18 already assume:

```
inner-loop/<project_id>/<a-short-descriptive-run-label>
```

e.g. `inner-loop/checkout-flow/add-retry-logic`,
`inner-loop/checkout-flow/run-2026-10-02`. Nothing in this package
enforces this naming at the git level -- `promote_from_github` takes
any `branch_name` you give it -- but keeping to this convention is
what makes a GitHub repo's branch list legible later (which branches
are this device's own history vs. cloud-session work waiting to be
promoted), and is the shape this update's own test (scenario 18) and
docstrings assume throughout.

A cloud session's actual workflow against the mirror, concretely:

```bash
git clone https://<token>@github.com/<owner>/<project_id>.git
cd <project_id>
git checkout -b inner-loop/<project_id>/<label>
# ... do the real coding work ...
git push origin inner-loop/<project_id>/<label>
```

No manifest file is required by any code in this package -- there's no
reader anywhere that expects one. If you want one anyway (useful
purely as a human-readable summary of what a branch contains, for
whoever reviews it before promoting), a plain `INNER_LOOP_MANIFEST.md`
at the branch's root with a one-paragraph summary + the task it
addresses is a reasonable convention to adopt on your own; nothing
here depends on it existing or on its exact shape.

---

## 5. Bringing a finished cloud branch home: `promote_from_github`

This is the step that actually matters for Gitea's "authoritative"
status to be more than nominal -- without it, a cloud session's
GitHub-only branches would just sit there forever, never actually
affecting the project's real history. Call it **once a cloud-run
branch is actually finished and reviewed**, not on every push to it
(every intermediate push is just the cloud session's own work-in-
progress; there's nothing to promote until it's done).

**CLI**:

```bash
outer-loop promote-from-github checkout-flow inner-loop/checkout-flow/add-retry-logic
# -> promoted checkout-flow/inner-loop/checkout-flow/add-retry-logic from github -> master @ <sha>
```

**MCP**: `promote_from_github(project_id="checkout-flow", branch_name="inner-loop/checkout-flow/add-retry-logic")`

What this actually does: fetches exactly that branch from the
project's `github` remote (creating/repointing that remote first if
needed), merges it into Gitea's `master` with `--no-ff` (same merge
style `promote_run` already uses for a finished inner-loop run), then
pushes the result back out through `_maybe_push` -- so the merge lands
on Gitea (authoritative) and is mirrored right back out to GitHub in
the same step. An unknown branch name raises `GitHubPromoteError`
cleanly (nothing half-merged); a merge conflict, if the cloud branch
and this device's own master have genuinely diverged, raises the same
way `_run_git` always does, left for you to resolve by hand in the
workspace checkout (`git status`, resolve, `git commit`) -- this
function deliberately doesn't attempt to auto-resolve anything.

---

## 6. North-star audits graded by a cloud session's browser

This is the other half: an audit whose compiled plan marks a criterion
`method="use-cloud-browser"` pauses at the new `await_cloud_findings`
node instead of (or in addition to) the existing fully-local
`"use-live-artifact"` path -- the live artifact still runs on the AI
device either way (the AI device owns all execution, unchanged), the
difference is purely *who grades it*: outer_loop's own opaque
`promptfoo` call (`use-live-artifact`) vs. a cloud session's own
multi-step agentic browsing session against the real running artifact
(`use-cloud-browser`). Use the latter when a single scripted eval call
genuinely can't replicate what the grading needs (multi-step flows,
visual judgment, anything that benefits from an agent actually clicking
around) -- keep using the former for anything a single promptfoo pass
already handles well; nothing about this update changes `"use-live-
artifact"` at all.

### 6a. Compile the plan with a `use-cloud-browser` entry

Same `audit-submit-plan` call as always, just with the new method on
whichever criterion needs it:

```bash
outer-loop northstar audit-submit-plan checkout-flow audit-20261002-1 --payload '{
  "source_commit": "<the audits own source_commit>",
  "criteria": [
    {"check_id": "ac-checkout-flow-visual", "location": "n/a", "method": "use-cloud-browser", "verification_notes": "needs an agent to actually click through checkout"}
  ]
}'
```

This pauses again -- `outer-loop northstar audit-status checkout-flow
audit-20261002-1` now reports `phase: "awaiting_cloud_findings"`, with
`next_action` describing exactly the `audit-submit-findings` call
below and the full `criteria_needing_cloud_grading` list (each entry's
`id`/`statement`/`persona_id` from the north star itself, plus its own
plan entry) for the cloud session to work from.

### 6b. The cloud session's own side of this

From the cloud Claude Code/Cowork session (concretely: tell it the
project_id/audit_id, or have it call `northstar_audit_status` itself
to discover it's waiting on cloud grading):

1. Bring the live artifact up, through the AI device's own execution --
   `run_make_target(project_id="checkout-flow", kind="audit_worktree", audit_id="audit-20261002-1", target="run")`,
   then `target="ready"` once `ok: true` comes back. The `detail`
   string is `make ready`'s own captured stdout -- the convention (see
   `outer_loop_inner_loop_harness_prompt.md`) is that this prints
   exactly how to reach the artifact, which in practice is `$OUTER_
   LOOP_PROJECT_PORT` on this project's assigned port.
2. Point the cloud session's built-in browser pane at
   `http://<the AI device's LAN address from step 1>:<that port>/...`
   -- reachable now because of the one-time firewall opening, no
   per-audit toggle needed.
3. Actually exercise/grade the criteria listed in `criteria_needing_
   cloud_grading`, however thoroughly the task warrants.
4. Tear the artifact back down -- `run_make_target(..., target="stop")`
   -- same lifecycle `evaluate_northstar`'s own fully-local
   `use-live-artifact` path already drives automatically; here you're
   driving it by hand since the grading happened outside outer_loop's
   own process.
5. Submit findings -- exactly one entry per `check_id` listed in
   `criteria_needing_cloud_grading`, no more, no fewer:

```bash
outer-loop northstar audit-submit-findings checkout-flow audit-20261002-1 --payload '{
  "findings": [
    {"acceptance_criterion_id": "ac-checkout-flow-visual", "pass": true, "reason": "walked through add-to-cart -> checkout -> confirmation; layout and copy match the north star'"'"'s stated UX"}
  ]
}'
```

(`pass`/`reason`/`acceptance_criterion_id` are the only fields you have
to supply -- `persona_id`, `commit_sha`, and `grading_provider` are
filled in automatically from the criterion and the audit's own
`source_commit` if you leave them out.)

**MCP** equivalent: `northstar_audit_submit_findings(project_id="checkout-flow", audit_id="audit-20261002-1", findings=[...])`.

A missing criterion id, an extra one that wasn't actually pending, or a
finding missing a required field all raise a clean `ValueError` without
touching the audit's state -- safe to retry after fixing the payload.

### 6c. What happens next

Submitting valid findings resumes the audit through `evaluate_
northstar`: any other criteria on the same plan (run-script,
use-live-artifact, read-code, or a full agentic pass) resolve exactly
as they already do today, your cloud-submitted findings are folded in
alongside them, and the combined result is committed to master's
`audits/<id>/findings.json` -- same place, same shape, every other
audit's findings already land in. A plan with **no** `use-cloud-
browser` entries at all never pauses at `await_cloud_findings` in the
first place -- this is a pure addition, not a behavior change for
every audit that doesn't use it.

---

## One honest gap worth knowing about

Nothing in this package resolves the AI device's LAN address/hostname
for you (see the note at the end of section 1), and nothing
automatically tells a cloud session which project maps to which
address -- that one piece of out-of-band context (this device's LAN
address, and that it's *this* device the cloud session should browse
to) is the one thing you still have to supply yourself, once, the same
way you already have to tell a cloud session which outer_loop MCP
connector/project to use at all. Everything downstream of that --
which port, when it's ready, what to submit back -- is fully covered
by the tools and commands above.
