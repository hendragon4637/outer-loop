"""
Push-based Gitea mirroring for a project's workspace repo -- see the
Gitea integration discussion this shipped from. Pull-mirroring (Gitea
polling the workspace on its own schedule) was the lower-effort
starting point discussed first, but doesn't satisfy "always current":
a poll interval isn't "always". This pushes instead, from the two
places workspace's master branch actually changes -- see git_ops.py's
write_and_commit_outer_loop_files and promote_run, the only two call
sites that invoke push() below.

Opt-in and silent by default: every function here is a no-op unless
OUTER_LOOP_GITEA_URL is set (see is_configured()) -- an install that
never set up Gitea sees no behavior change at all, and push()'s own
callers in git_ops.py check is_configured() before calling this module
at all, so the common case costs one cheap env-var read, not a
network call. A configured push that fails (Gitea down, a network
hiccup, the repo not yet created on the Gitea side) is logged to
stderr and returns False; it never raises, and never blocks or rolls
back the local commit it's mirroring -- workspace stays authoritative
regardless of whether its mirror is currently reachable, per this
module's one hard rule (see push()'s own docstring).

Configuration (environment variables -- no new config file, since this
is one project's worth of Gitea reachability info, same tier as
OUTER_LOOP_MCP_BASE_DIR):

    OUTER_LOOP_GITEA_URL     e.g. http://localhost:3000 -- the Gitea
                             instance already running on this device
    OUTER_LOOP_GITEA_TOKEN   a personal access token with repo-create +
                             push scope (see
                             outer_loop_gitea_onboarding.md)
    OUTER_LOOP_GITEA_OWNER   the Gitea user/org new project repos get
                             created under; defaults to the token's own
                             user (via Gitea's /user API) if unset

See outer_loop_gitea_onboarding.md for the one-time setup this assumes
already happened (admin account, token, base URL reachable) before any
of this can do anything.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

_URL_ENV = "OUTER_LOOP_GITEA_URL"
_TOKEN_ENV = "OUTER_LOOP_GITEA_TOKEN"
_OWNER_ENV = "OUTER_LOOP_GITEA_OWNER"
_REMOTE_NAME = "gitea"


def is_configured() -> bool:
    return bool(os.environ.get(_URL_ENV)) and bool(os.environ.get(_TOKEN_ENV))


def _warn(message: str) -> None:
    print(f"outer-loop: gitea: {message}", file=sys.stderr)


def _api(path: str, *, method: str = "GET", body: Optional[dict] = None) -> Optional[dict]:
    base = os.environ[_URL_ENV].rstrip("/")
    token = os.environ[_TOKEN_ENV]
    req = urllib.request.Request(
        f"{base}/api/v1{path}",
        method=method,
        headers={"Authorization": f"token {token}", "Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        if exc.code == 409:  # repo already exists -- success for ensure_repo's purposes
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
    """Best-effort: Gitea's /users/{owner} 404s for an org (orgs live
    under /orgs/{owner} instead). Only ever called on the rare
    "repo doesn't exist yet" path, so not worth caching."""
    try:
        _api(f"/users/{owner}")
        return False
    except Exception:
        return True


def ensure_repo(project_id: str) -> Optional[str]:
    """Idempotently creates <owner>/<project_id> on Gitea if it doesn't
    already exist (a 409 from Gitea's own create-repo endpoint is
    treated as success, not retried or escalated). Returns the repo's
    clone URL with the token embedded for push auth, or None if Gitea
    isn't configured or isn't reachable right now -- callers treat None
    as "skip, try again on the next write", not an error."""
    if not is_configured():
        return None
    try:
        owner = _owner()
        _api(
            f"/orgs/{owner}/repos" if _is_org(owner) else "/user/repos",
            method="POST",
            body={"name": project_id, "private": True},
        )
    except Exception:
        return None
    base = os.environ[_URL_ENV].rstrip("/")
    token = os.environ[_TOKEN_ENV]
    scheme, rest = base.split("://", 1)
    return f"{scheme}://{token}@{rest}/{owner}/{project_id}.git"


def ensure_remote(workspace_path: Path, project_id: str) -> bool:
    """Adds/updates the `gitea` remote on this workspace repo, creating
    the Gitea-side repo first if needed. Returns whether the remote is
    now set up and ready to push to -- False (never raises) if Gitea
    isn't configured, isn't reachable, or repo creation failed."""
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
    """Pushes this workspace's current branches to Gitea, so a project's
    Gitea mirror is current within one push of every commit that lands
    on workspace's own master -- not a polling interval. Ensures the
    remote/repo exist first (cheap once they already do -- ensure_repo's
    own create call just 409s and is swallowed). Never raises: a
    failure here (Gitea unreachable, a stale token, a network hiccup) is
    logged and returned as False, same as every other failure mode in
    this module. workspace's own commit has already succeeded before
    this is ever called and stays the source of truth regardless of
    what this returns -- see the module docstring's one hard rule."""
    if not is_configured():
        return False
    if not ensure_remote(workspace_path, project_id):
        return False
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
