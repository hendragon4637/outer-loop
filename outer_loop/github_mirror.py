"""
Push-based GitHub mirroring for a project's workspace repo -- the
inner-loop counterpart to gitea.py, added so a cloud-run Claude Code/
Cowork session (which can reach the open internet but not this LAN) has
something to clone from. Gitea stays authoritative: this module only
ever pushes `master` to GitHub, one-way, the same "fire-and-forget,
never block the real commit" posture gitea.py already has -- see that
module's own docstring for the fuller rationale, which this one
deliberately mirrors almost line for line rather than inventing a new
shape for what is structurally the same problem against a different
host.

The one genuinely new piece this module adds beyond gitea.py's shape is
promote_from_github() in git_ops.py (not here -- this module only pushes
out): a cloud session does its own work on its own branch directly
against GitHub (clone the mirror, branch, commit, push -- none of that
touches this module or anything on this device), and promote_from_github
is what brings a finished branch back home into Gitea's `master`, the
same way promote_run() already brings a locally-driven run's branch
home. Without that step this module's mirror is read-only in practice:
GitHub would only ever reflect what this device already pushed, and a
cloud-produced branch would just sit on GitHub forever, un-promoted.

Opt-in and silent by default, identical contract to gitea.py: every
function here is a no-op unless OUTER_LOOP_GITHUB_TOKEN is set (see
is_configured()). A configured push that fails (GitHub unreachable, a
stale token, a network hiccup -- including "this device has no outbound
internet to github.com at all", which is a real, expected failure mode
here, not a bug) is logged to stderr and returns False; it never raises,
and never blocks or rolls back the local commit it's mirroring --
workspace stays authoritative regardless of whether the mirror is
currently reachable, same one hard rule gitea.py's push() has.

Configuration (environment variables -- same tier as the Gitea ones):

    OUTER_LOOP_GITHUB_TOKEN   a GitHub personal access token with repo-
                              create + push scope (classic PAT: "repo"
                              scope; fine-grained: Contents read/write +
                              Administration read/write on the target
                              repos). Shared by both directions this
                              token is used for in the full design: this
                              module's own mirror push, and -- a
                              deliberately separate concern, see
                              git_ops.promote_from_github -- fetching a
                              cloud session's finished branch back.
                              Nothing stops using two different tokens
                              (e.g. a narrower one for the cloud
                              session's own clone+push, which never needs
                              repo-create), this module just doesn't
                              force that split.
    OUTER_LOOP_GITHUB_OWNER   the GitHub user/org new project repos get
                              created under; defaults to the token's own
                              user (via GitHub's /user API) if unset.

GitHub's REST API is close enough to Gitea's own (Gitea was explicitly
modeled after it) that this module's shape -- _api, _owner, _is_org,
ensure_repo, ensure_remote, push -- lines up function-for-function with
gitea.py's. The real differences are small and specific, called out at
each call site below: GitHub signals "repo already exists" with 422, not
409; its org-membership check is a direct /orgs/{owner} 200-or-404, not
Gitea's inverted /users/{owner} probe; and the base host is fixed
(api.github.com for the API, github.com for the clone URL) rather than
operator-configured, since unlike a self-hosted Gitea there's only one
GitHub to point at.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

_API_BASE = "https://api.github.com"
_CLONE_HOST = "github.com"
_TOKEN_ENV = "OUTER_LOOP_GITHUB_TOKEN"
_OWNER_ENV = "OUTER_LOOP_GITHUB_OWNER"
_REMOTE_NAME = "github"


def is_configured() -> bool:
    return bool(os.environ.get(_TOKEN_ENV))


def _warn(message: str) -> None:
    print(f"outer-loop: github_mirror: {message}", file=sys.stderr)


def _api(path: str, *, method: str = "GET", body: Optional[dict] = None) -> Optional[dict]:
    token = os.environ[_TOKEN_ENV]
    req = urllib.request.Request(
        f"{_API_BASE}{path}",
        method=method,
        headers={
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        if exc.code == 422:  # repo already exists -- success for ensure_repo's
                              # purposes, same role Gitea's 409 plays, just a
                              # different status code for the same condition
            return None
        _warn(f"{method} {path} -> HTTP {exc.code}: {exc.read()[:500]}")
        raise
    except urllib.error.URLError as exc:
        _warn(f"{method} {path} -> unreachable: {exc}")
        raise


def _owner() -> str:
    owner = os.environ.get(_OWNER_ENV)
    if owner:
        return owner
    me = _api("/user")
    return me["login"]


def _is_org(owner: str) -> bool:
    """GitHub answers /orgs/{owner} with the org's own details (200) if
    owner is an org, 404 otherwise -- the direct version of the check,
    unlike gitea.py's _is_org which has to infer it from the *absence*
    of a user record (Gitea has no equivalent "ask if this is an org"
    endpoint). Only ever called on the rare "repo doesn't exist yet"
    path, same as gitea.py's version, so not worth caching."""
    try:
        _api(f"/orgs/{owner}")
        return True
    except Exception:
        return False


def ensure_repo(project_id: str) -> Optional[str]:
    """Idempotently creates <owner>/<project_id> on GitHub if it doesn't
    already exist (a 422 from GitHub's own create-repo endpoint -- its
    "name already exists" signal, see _api -- is treated as success, not
    retried or escalated, same role Gitea's 409 plays in gitea.
    ensure_repo). Read-first order: GETs the repo before POSTing so an
    existing repo returns without a create call. Returns the repo's clone URL with the token embedded
    for push auth, or None if GitHub isn't configured or isn't reachable
    right now -- callers treat None as "skip, try again on the next
    write", not an error, identical contract to gitea.ensure_repo."""
    if not is_configured():
        return None
    try:
        owner = _owner()
        try:
            _api(f"/repos/{owner}/{project_id}")
            token = os.environ[_TOKEN_ENV]
            return f"https://{token}@{_CLONE_HOST}/{owner}/{project_id}.git"
        except Exception:
            pass
        _api(
            f"/orgs/{owner}/repos" if _is_org(owner) else "/user/repos",
            method="POST",
            body={"name": project_id, "private": True},
        )
    except Exception:
        return None
    token = os.environ[_TOKEN_ENV]
    return f"https://{token}@{_CLONE_HOST}/{owner}/{project_id}.git"


def ensure_remote(workspace_path: Path, project_id: str) -> bool:
    """Adds/updates the `github` remote on this workspace repo, creating
    the GitHub-side repo first if needed. Returns whether the remote is
    now set up and ready to push to -- False (never raises) if GitHub
    isn't configured, isn't reachable, or repo creation failed. Verbatim
    copy of gitea.ensure_remote's logic against this module's own
    _REMOTE_NAME/ensure_repo."""
    import subprocess

    clone_url = ensure_repo(project_id)
    if clone_url is None:
        return False
    existing = subprocess.run(
        ["git", "remote", "get-url", _REMOTE_NAME], cwd=workspace_path, capture_output=True, text=True
    )
    verb = "set-url" if existing.returncode == 0 else "add"
    result = subprocess.run(
        ["git", "remote", verb, _REMOTE_NAME, clone_url], cwd=workspace_path, capture_output=True, text=True
    )
    return result.returncode == 0


def push(workspace_path: Path, project_id: str) -> bool:
    """Pushes this workspace's current branches to GitHub, so the mirror
    is current within one push of every commit that lands on workspace's
    own master -- not a polling interval. Ensures the remote/repo exist
    first (cheap once they already do -- ensure_repo's own create call
    just gets a 422 and is swallowed). Never raises: a failure here
    (GitHub unreachable -- including, commonly, this device simply
    having no outbound internet route to github.com at all -- a stale
    token, a network hiccup) is logged and returned as False, same as
    every other failure mode in this module. workspace's own commit has
    already succeeded before this is ever called and stays the source of
    truth regardless of what this returns -- see the module docstring's
    one hard rule, identical to gitea.push's."""
    if not is_configured():
        return False
    if not ensure_remote(workspace_path, project_id):
        return False
    import subprocess

    result = subprocess.run(
        ["git", "push", _REMOTE_NAME, "--all", "--quiet"],
        cwd=workspace_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        _warn(f"push for {project_id} failed: {result.stderr.strip()[-500:]}")
        return False
    return True
