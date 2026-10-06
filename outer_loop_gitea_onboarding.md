# Gitea onboarding

One-time setup for `gitea.py`'s push-based workspace mirroring. Gitea
itself is already installed and running on the AI device, at
`http://localhost:3000` (per your own note) -- this doc is everything
between that starting point and `outer_loop`'s pushes actually landing.

Nothing here is required. `gitea.py` is opt-in and silent: skip this
doc entirely and every `outer_loop` project behaves exactly as it does
today, with no mirroring and no behavior change. Do this once you
actually want `workspace/<project_id>`'s `master` branch mirrored to
Gitea after every commit that lands on it (project-level `.outer_loop/`
writes, and every promoted run -- see `gitea.py`'s own module docstring
for exactly which two call sites in `git_ops.py` trigger a push).

## 1. Confirm Gitea is reachable

From the AI device (not this container -- this working copy has no
route to the AI device's `localhost:3000`):

```
curl -sf http://localhost:3000/api/v1/version
```

A JSON response with a `version` field means Gitea's API is up. If this
fails, Gitea itself needs attention first -- nothing below can work
until this does.

## 2. Create (or reuse) an account to push as

Any Gitea user works, admin or not -- `gitea.py` only ever needs
repo-create and push scope, never admin endpoints. If Gitea was just
installed and has no accounts yet, its first-run setup wizard at
`http://localhost:3000` walks through creating the initial admin
account; that account is a fine choice to also own `outer_loop`'s
project repos, or create a second, dedicated account (e.g.
`outer-loop-bot`) if you'd rather keep project mirrors out of your own
personal account's repo list. Either way, note the username -- it's
`OUTER_LOOP_GITEA_OWNER` below, unless you'd rather let `gitea.py`
resolve it automatically (see step 4).

## 3. Create a personal access token

In Gitea's web UI, signed in as the account from step 2:
`Settings -> Applications -> Generate New Token`. Give it a name (e.g.
`outer-loop`) and at minimum `write:repository` scope -- that alone
covers everything `gitea.py` does (create a repo, add/update a remote,
push). Copy the token immediately; Gitea shows it exactly once.

## 4. Configure the three environment variables

`gitea.py` reads these directly from the process environment -- no new
config file, same tier as `OUTER_LOOP_MCP_BASE_DIR`. Set them wherever
`outer_loop`'s process (the MCP server, the CLI, or both) already gets
its environment from:

| Variable                  | Value                                                              | Required |
|----------------------------|---------------------------------------------------------------------|----------|
| `OUTER_LOOP_GITEA_URL`    | `http://localhost:3000` (Gitea's base URL on this device)          | yes      |
| `OUTER_LOOP_GITEA_TOKEN`  | the token from step 3                                              | yes      |
| `OUTER_LOOP_GITEA_OWNER`  | the username from step 2                                           | no -- if unset, `gitea.py` asks Gitea's own `/api/v1/user` for the token's own login and uses that |

`OUTER_LOOP_GITEA_URL` and `OUTER_LOOP_GITEA_TOKEN` are both required
together -- `gitea.is_configured()` (and therefore every push) is a
no-op unless both are set, so a half-configured environment behaves
identically to an unconfigured one rather than failing partway.

Treat `OUTER_LOOP_GITEA_TOKEN` the same as any other credential:
`outer_loop`'s own per-project `.env` convention (see `git_ops.py`'s
`load_project_env`, and `init_project`'s seeded `.gitignore` that keeps
a project's `.env` out of every worktree) is for project-scoped
secrets, not this one -- this token is a device-level credential for
`outer_loop` itself, so it belongs in whatever environment mechanism
already carries `OUTER_LOOP_MCP_BASE_DIR` to the running process (a
systemd unit's `Environment=`, a shell profile, etc.), not inside any
project's own `.env`.

## 5. Verify

Restart (or start) `outer_loop`'s process so it picks up the new
environment, then either:

- run the MCP server's `sandbox_status`-style sanity path by hand --
  there's no dedicated `gitea_status` tool today, so the practical
  check is: do something that writes to a project's workspace (e.g.
  promote a run, or any backlog/north-star write), then look in
  Gitea's web UI under the configured owner's repos for
  `<project_id>` -- it should exist and its `master` branch should be
  at the same commit as `workspace/<project_id>` on the AI device; or
- watch stderr on that same write. A misconfigured or unreachable
  Gitea logs a line prefixed `outer-loop: gitea:` and the local commit
  still succeeds -- see `gitea.py`'s one hard rule: the workspace stays
  authoritative regardless of whether its mirror is currently
  reachable. Silence on stderr plus the repo showing up in Gitea is
  success; anything else is worth re-checking steps 1-4 in order.

## 6. Using the mirror from a human device

Once a project has pushed at least once, cloning it onto a human
device for manual/self-driven development is an ordinary Gitea clone:

```
git clone http://<owner>:<token>@<ai-device-host>:3000/<owner>/<project_id>.git
```

(or, if the AI device's Gitea is reachable without embedding a token in
the URL -- e.g. it's on a trusted LAN and you'd rather authenticate
interactively -- a plain `http://<ai-device-host>:3000/<owner>/<project_id>.git`
works too, prompting for credentials on push). This clone is
independent of `outer_loop`'s own `workspace/<project_id>` checkout on
the AI device -- it's a second, ordinary git clone, so ordinary git
workflow (branch, commit, push back to `gitea`, or open a PR against
`master` in Gitea's own UI) applies. `outer_loop` itself never reads
from this remote or from the human device -- the mirror is one-way,
AI device to Gitea, exactly as pushed by `git_ops.py`'s two call sites;
anything pushed back into Gitea from a human device's clone stays in
Gitea only, until/unless something on the AI device is changed to also
pull it in.
