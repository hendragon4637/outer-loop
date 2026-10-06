"""
Scenario 6: gitea.py, plus git_ops.py's two wired-in call sites, against
a real (if minimal) fake Gitea HTTP server -- same "fake stand-in, real
protocol" spirit as scenario 5's fake opencode, applied to Gitea's own
REST API instead of a coding-agent CLI.

Covers, for real:

  [1] is_configured() is env-var-gated, off by default.
  [2] Against a fake server implementing just enough of Gitea's API
      (/api/v1/user, /api/v1/users/{owner}, /api/v1/user/repos):
      _owner() resolves the token's own login when OUTER_LOOP_GITEA_OWNER
      isn't set; ensure_repo() returns a clone URL with the token
      embedded, idempotently (a second call, which the fake server
      answers with 409, still returns a usable URL rather than raising).
  [3] ensure_remote() against a real git repo (git_ops.init_project's
      output): adds the `gitea` remote pointing at that clone URL, and a
      second call (remote already exists) takes the set-url path instead
      of failing on "remote already exists".
  [4] push()'s own honest failure path: the fake server answers Gitea's
      REST API but not git's smart-HTTP protocol, so the real `git push`
      subprocess call genuinely fails here -- push() must swallow that
      and return False rather than raise. This is arguably the more
      important contract to test for real, since it's the path every
      write_and_commit_outer_loop_files/promote_run call goes through
      whenever Gitea configured-but-unreachable is the actual state.
  [5] git_ops.py's wiring: with gitea.push monkeypatched to a recording
      stub (no real network needed for this part -- [4] above already
      covered push()'s own real behavior), confirm
      write_and_commit_outer_loop_files pushes for a project's workspace
      checkout but not for a run worktree linked off it, and promote_run
      pushes after merging.

Run:  python -m outer_loop.scenarios.scenario_6_gitea
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .. import git_ops, gitea


class _FakeGiteaHandler(BaseHTTPRequestHandler):
    repo_create_calls: dict[str, int] = {}

    def log_message(self, *args) -> None:  # noqa: D401 -- silence per-request logging
        pass

    def _send_json(self, status: int, payload) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/api/v1/user":
            self._send_json(200, {"login": "testowner"})
        elif self.path == "/api/v1/users/testowner":
            self._send_json(200, {"login": "testowner"})  # exists as a user -> not an org
        else:
            self._send_json(404, {"message": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/v1/user/repos":
            name = body.get("name", "")
            count = _FakeGiteaHandler.repo_create_calls.get(name, 0) + 1
            _FakeGiteaHandler.repo_create_calls[name] = count
            if count == 1:
                self._send_json(201, {"name": name, "full_name": f"testowner/{name}"})
            else:
                self._send_json(409, {"message": "repo already exists"})
        else:
            self._send_json(404, {"message": "not found"})


def main() -> int:
    print(f"\n{'=' * 72}\ngitea.py, against a fake Gitea REST server\n{'=' * 72}")

    print("[1] is_configured() is off by default ...")
    for var in (gitea._URL_ENV, gitea._TOKEN_ENV, gitea._OWNER_ENV):
        os.environ.pop(var, None)
    if gitea.is_configured():
        print("    FAIL: is_configured() True with no env vars set")
        return 1
    print("    ok: is_configured() False with nothing configured")

    server = HTTPServer(("127.0.0.1", 0), _FakeGiteaHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario6-"))
    try:
        os.environ[gitea._URL_ENV] = base_url
        os.environ[gitea._TOKEN_ENV] = "fake-token-123"
        os.environ.pop(gitea._OWNER_ENV, None)  # force _owner() to resolve via /user

        if not gitea.is_configured():
            print("    FAIL: is_configured() False after setting URL + TOKEN")
            return 1

        print("[2] _owner()/ensure_repo() against the fake server, idempotently ...")
        owner = gitea._owner()
        if owner != "testowner":
            print(f"    FAIL: expected owner 'testowner', got {owner!r}")
            return 1
        url1 = gitea.ensure_repo("proj-a")
        url2 = gitea.ensure_repo("proj-a")  # second call -> fake server answers 409
        expected = f"http://fake-token-123@127.0.0.1:{server.server_port}/testowner/proj-a.git"
        if url1 != expected or url2 != expected:
            print(f"    FAIL: expected both calls to return {expected!r}, got {url1!r} and {url2!r}")
            return 1
        if _FakeGiteaHandler.repo_create_calls.get("proj-a") != 2:
            print("    FAIL: expected two create-repo calls to actually reach the fake server")
            return 1
        print("    ok: owner resolved via /user, clone URL stable across a real 409")

        print("[3] ensure_remote() against a real git repo, twice (add then set-url) ...")
        base_dir = tmp / "home"
        project_id = "proj-a"
        workspace_path = git_ops.init_project(base_dir, project_id)
        if not gitea.ensure_remote(workspace_path, project_id):
            print("    FAIL: ensure_remote() returned False on first call")
            return 1
        remote_url = git_ops._run_git(["remote", "get-url", "gitea"], cwd=workspace_path)
        if remote_url != expected:
            print(f"    FAIL: remote url {remote_url!r} != {expected!r}")
            return 1
        if not gitea.ensure_remote(workspace_path, project_id):
            print("    FAIL: ensure_remote() returned False on second call (set-url path)")
            return 1
        print("    ok: remote added, then updated in place on a second call")

        print("[4] push()'s real failure path: fake server has no git smart-HTTP backend ...")
        ok = gitea.push(workspace_path, project_id)
        if ok is not False:
            print(f"    FAIL: expected push() to return False against a non-git server, got {ok!r}")
            return 1
        print("    ok: push() swallowed the real git-push failure and returned False, didn't raise")

        print("[5] git_ops.py wiring: push monkeypatched, confirm the right two call sites fire ...")
        calls: list[tuple[Path, str]] = []
        real_push = gitea.push
        gitea.push = lambda workspace_path, project_id: calls.append((workspace_path, project_id)) or True  # type: ignore[assignment]
        try:
            git_ops.write_and_commit_outer_loop_files(
                workspace_path, {"note.json": "{}"}, message="scenario 6: workspace write"
            )
            if len(calls) != 1 or calls[-1] != (workspace_path, project_id):
                print(f"    FAIL: expected exactly one push for the workspace checkout, got {calls}")
                return 1

            worktree_path, branch_name = git_ops.create_run(base_dir, project_id, 1)
            git_ops.write_and_commit_outer_loop_files(
                worktree_path, {"run_note.json": "{}"}, message="scenario 6: run worktree write"
            )
            if len(calls) != 1:
                print(f"    FAIL: expected NO push for a run worktree write, got {len(calls)} total calls")
                return 1
            print("    ok: workspace-checkout write pushes; run-worktree write does not")

            git_ops._run_git(["add", "-A"], cwd=worktree_path)
            git_ops._run_git(["-c", "user.email=x@x", "-c", "user.name=x", "commit", "-m", "run work", "--allow-empty"], cwd=worktree_path)
            git_ops.promote_run(base_dir, project_id, branch_name)
            if len(calls) != 2 or calls[-1] != (workspace_path, project_id):
                print(f"    FAIL: expected promote_run to add exactly one more push, got {calls}")
                return 1
            print("    ok: promote_run pushes too -- two wired call sites, both confirmed")
        finally:
            gitea.push = real_push  # type: ignore[assignment]

        print("PASS: gitea.py")
        return 0
    finally:
        server.shutdown()
        server_thread.join(timeout=5)
        for var in (gitea._URL_ENV, gitea._TOKEN_ENV, gitea._OWNER_ENV):
            os.environ.pop(var, None)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
