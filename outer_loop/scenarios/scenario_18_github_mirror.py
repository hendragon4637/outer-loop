"""
Scenario 18: github_mirror.py, plus its two wired-in call sites, plus
git_ops.promote_from_github -- the GitHub-as-a-Gitea-mirror half of the
inner-loop redesign. Same "fake stand-in, real protocol" spirit as
scenario 6 (gitea.py), applied to GitHub's own REST API shape instead,
plus a second part scenario 6 has no analog for: promote_from_github
actually fetching and merging a branch a simulated "cloud session"
pushed on its own, directly to what stands in for GitHub here.

Covers, for real:

  [1] is_configured() is env-var-gated, off by default.
  [2] Against a fake server implementing just enough of GitHub's REST
      shape (/user, /orgs/{owner}, /user/repos): _owner() resolves the
      token's own login when OUTER_LOOP_GITHUB_OWNER isn't set;
      ensure_repo() returns a clone URL with the token embedded,
      idempotently -- a second call, which the fake server answers with
      422 (GitHub's own "name already exists" status, deliberately NOT
      409 the way Gitea answers the same condition -- see github_mirror.
      _api's own handling), still returns a usable URL rather than
      raising.
  [3] ensure_remote() against a real git repo: adds the `github` remote
      pointing at that clone URL, and a second call (remote already
      exists) takes the set-url path instead of failing on "remote
      already exists".
  [4] push()'s own honest failure path: the fake server answers GitHub's
      REST API but not git's smart-HTTP protocol, so the real `git push`
      subprocess call genuinely fails here -- push() must swallow that
      and return False rather than raise.
  [5] git_ops.py's wiring, with BOTH gitea.push and github_mirror.push
      configured and monkeypatched to recording stubs: a workspace-
      checkout write fires both pushes independently; a run-worktree
      write fires neither; one remote's own push failure (simulated by
      having the gitea stub raise) never prevents the other's push from
      still being attempted -- _maybe_push calls them as two independent
      statements, not a short-circuiting chain.
  [6] promote_from_github: a bare repo stands in for "GitHub already
      has this project's history" (seeded by pushing this device's own
      master to it, the normal mirror path) -- then a SEPARATE clone of
      that same bare repo simulates a cloud session working entirely on
      its own: checks out a new branch, commits, pushes it, all without
      this device ever having seen that branch before. github_mirror.
      ensure_repo is monkeypatched (for this part only) to resolve to
      the bare repo's own path instead of a real GitHub URL, so the
      fetch+merge mechanics are exercised for real against a real git
      remote without needing actual network access to github.com.
      promote_from_github fetches that branch and merges it into
      master; a second call with an unknown branch name raises
      GitHubPromoteError rather than leaving anything half-done.

Run:  python -m outer_loop.scenarios.scenario_18_github_mirror
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .. import git_ops, github_mirror


class _FakeGitHubHandler(BaseHTTPRequestHandler):
    repo_create_calls: dict[str, int] = {}

    def log_message(self, *args) -> None:  # noqa: D401
        pass

    def _send_json(self, status: int, payload) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/user":
            self._send_json(200, {"login": "testowner"})
        elif self.path == "/orgs/testowner":
            self._send_json(404, {"message": "Not Found"})  # not an org
        else:
            self._send_json(404, {"message": "Not Found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/user/repos":
            name = body.get("name", "")
            count = _FakeGitHubHandler.repo_create_calls.get(name, 0) + 1
            _FakeGitHubHandler.repo_create_calls[name] = count
            if count == 1:
                self._send_json(201, {"name": name, "full_name": f"testowner/{name}"})
            else:
                # GitHub's real shape for "repo already exists": 422 with
                # an errors array, not Gitea's 409 -- see github_mirror.
                # _api's own handling of this status.
                self._send_json(422, {"message": "Validation Failed", "errors": [{"message": "name already exists"}]})
        else:
            self._send_json(404, {"message": "Not Found"})


def main() -> int:
    print(f"\n{'=' * 72}\ngithub_mirror.py + promote_from_github, against a fake GitHub REST server\n{'=' * 72}")

    print("[1] is_configured() is off by default ...")
    for var in (github_mirror._TOKEN_ENV, github_mirror._OWNER_ENV):
        os.environ.pop(var, None)
    if github_mirror.is_configured():
        print("    FAIL: is_configured() True with no env vars set")
        return 1
    print("    ok: is_configured() False with nothing configured")

    server = HTTPServer(("127.0.0.1", 0), _FakeGitHubHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    fake_api_base = f"http://127.0.0.1:{server.server_port}"

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario18-"))
    real_api_base = github_mirror._API_BASE
    try:
        # Redirect the module's own API base at our fake server -- the
        # real constant is a plain module-level string (not env-var
        # configurable, unlike Gitea's self-hosted URL, since there's
        # only one real github.com to point at -- see the module
        # docstring), so this is the one piece of white-box patching
        # this scenario needs that scenario 6 didn't.
        github_mirror._API_BASE = fake_api_base
        os.environ[github_mirror._TOKEN_ENV] = "fake-token-456"
        os.environ.pop(github_mirror._OWNER_ENV, None)

        if not github_mirror.is_configured():
            print("    FAIL: is_configured() False after setting TOKEN")
            return 1

        print("[2] _owner()/ensure_repo() against the fake server, idempotently (422 this time, not 409) ...")
        owner = github_mirror._owner()
        if owner != "testowner":
            print(f"    FAIL: expected owner 'testowner', got {owner!r}")
            return 1
        url1 = github_mirror.ensure_repo("proj-a")
        url2 = github_mirror.ensure_repo("proj-a")  # second call -> fake server answers 422
        expected = f"https://fake-token-456@github.com/testowner/proj-a.git"
        if url1 != expected or url2 != expected:
            print(f"    FAIL: expected both calls to return {expected!r}, got {url1!r} and {url2!r}")
            return 1
        if _FakeGitHubHandler.repo_create_calls.get("proj-a") != 2:
            print("    FAIL: expected two create-repo calls to actually reach the fake server")
            return 1
        print("    ok: owner resolved via /user, clone URL stable across a real 422")

        print("[3] ensure_remote() against a real git repo, twice (add then set-url) ...")
        base_dir = tmp / "home"
        project_id = "proj-a"
        workspace_path = git_ops.init_project(base_dir, project_id, assign_port=False)
        if not github_mirror.ensure_remote(workspace_path, project_id):
            print("    FAIL: ensure_remote() returned False on first call")
            return 1
        remote_url = git_ops._run_git(["remote", "get-url", "github"], cwd=workspace_path)
        if remote_url != expected:
            print(f"    FAIL: remote url {remote_url!r} != {expected!r}")
            return 1
        if not github_mirror.ensure_remote(workspace_path, project_id):
            print("    FAIL: ensure_remote() returned False on second call (set-url path)")
            return 1
        print("    ok: remote added, then updated in place on a second call")

        print("[4] push()'s real failure path: fake server has no git smart-HTTP backend ...")
        ok = github_mirror.push(workspace_path, project_id)
        if ok is not False:
            print(f"    FAIL: expected push() to return False against a non-git server, got {ok!r}")
            return 1
        print("    ok: push() swallowed the real git-push failure and returned False, didn't raise")

        print("[5] git_ops.py wiring: both gitea.push and github_mirror.push fire independently ...")
        from .. import gitea

        os.environ[gitea._URL_ENV] = "http://127.0.0.1:1"  # unreachable on purpose -- is_configured() only
        os.environ[gitea._TOKEN_ENV] = "unused"
        gitea_calls: list[tuple[Path, str]] = []
        github_calls: list[tuple[Path, str]] = []
        real_gitea_push = gitea.push
        real_github_push = github_mirror.push

        def _raising_gitea_push(workspace_path, project_id):
            gitea_calls.append((workspace_path, project_id))
            # gitea.push's real contract is to never raise -- see scenario
            # 6's own [4] -- but _maybe_push is written not to *trust*
            # that in isolation (see its own docstring). Simulating a
            # misbehaving push here proves that backstop actually works,
            # rather than just hoping it does.
            raise RuntimeError("scenario 18: simulated gitea outage")

        gitea.push = _raising_gitea_push  # type: ignore[assignment]
        github_mirror.push = lambda wp, pid: github_calls.append((wp, pid)) or True  # type: ignore[assignment]
        try:
            # Should NOT raise: _maybe_push's own backstop swallows the
            # unexpected exception from one remote and still attempts
            # the other, same as a real commit always succeeds
            # regardless of either mirror's reachability.
            git_ops.write_and_commit_outer_loop_files(
                workspace_path, {"note.json": "{}"}, message="scenario 18: workspace write"
            )
            if len(gitea_calls) != 1:
                print(f"    FAIL: expected gitea.push to have been attempted once, got {gitea_calls}")
                return 1
            if len(github_calls) != 1 or github_calls[-1] != (workspace_path, project_id):
                print(f"    FAIL: expected github_mirror.push to still fire once despite gitea.push raising, got {github_calls}")
                return 1
            print("    ok: gitea.push raising didn't propagate, and github_mirror.push still fired as its own independent statement")

            github_calls_before, gitea_calls_before = len(github_calls), len(gitea_calls)
            worktree_path, branch_name = git_ops.create_run(base_dir, project_id, 1)
            gitea.push = lambda wp, pid: gitea_calls.append((wp, pid)) or True  # type: ignore[assignment]
            git_ops.write_and_commit_outer_loop_files(
                worktree_path, {"run_note.json": "{}"}, message="scenario 18: run worktree write"
            )
            if len(github_calls) != github_calls_before or len(gitea_calls) != gitea_calls_before:
                print(f"    FAIL: expected NO additional push at all for a run worktree write, got github={github_calls} gitea={gitea_calls}")
                return 1
            print("    ok: run-worktree write pushes to neither remote")
        finally:
            gitea.push = real_gitea_push  # type: ignore[assignment]
            github_mirror.push = real_github_push  # type: ignore[assignment]
            for var in (gitea._URL_ENV, gitea._TOKEN_ENV):
                os.environ.pop(var, None)

        print("[6] promote_from_github: fetch + merge a branch a simulated cloud session pushed on its own ...")
        bare_remote = tmp / "github-remote.git"
        subprocess.run(["git", "init", "--bare", "-b", "master", str(bare_remote)], check=True, capture_output=True)
        # Seed the bare repo with this device's own master, the normal
        # mirror direction -- without this, fetching a branch cut from
        # some unrelated history would still "work" mechanically but
        # wouldn't reflect the real shape (a cloud clone branches off
        # what Gitea/GitHub already had).
        subprocess.run(["git", "remote", "add", "origin-seed", str(bare_remote)], cwd=workspace_path, check=True, capture_output=True)
        subprocess.run(["git", "push", "origin-seed", "master"], cwd=workspace_path, check=True, capture_output=True)
        subprocess.run(["git", "remote", "remove", "origin-seed"], cwd=workspace_path, check=True, capture_output=True)

        cloud_clone = tmp / "cloud-clone"
        subprocess.run(["git", "clone", str(bare_remote), str(cloud_clone)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(cloud_clone), "-c", "user.email=cloud@x", "-c", "user.name=cloud",
                         "checkout", "-b", "inner-loop/proj-a/run-1"], check=True, capture_output=True)
        (cloud_clone / "cloud_work.txt").write_text("written entirely by the simulated cloud session\n")
        subprocess.run(["git", "-C", str(cloud_clone), "add", "cloud_work.txt"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(cloud_clone), "-c", "user.email=cloud@x", "-c", "user.name=cloud",
                         "commit", "-m", "cloud session: inner-loop work"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(cloud_clone), "push", "origin", "inner-loop/proj-a/run-1"], check=True, capture_output=True)

        real_ensure_repo = github_mirror.ensure_repo
        github_mirror.ensure_repo = lambda project_id: str(bare_remote)  # type: ignore[assignment]
        try:
            # This device has never fetched from the bare repo before --
            # drop the stale `github` remote ensure_remote/push already
            # pointed at the fake HTTP server in steps [2]-[5].
            subprocess.run(["git", "remote", "remove", "github"], cwd=workspace_path, check=False, capture_output=True)
            sha = git_ops.promote_from_github(base_dir, "proj-a", "inner-loop/proj-a/run-1")
            merged_file = workspace_path / "cloud_work.txt"
            if not merged_file.exists():
                print("    FAIL: expected cloud_work.txt to be present on master after promote_from_github")
                return 1
            if git_ops.get_commit_sha(workspace_path) != sha:
                print("    FAIL: promote_from_github's returned sha doesn't match master's new HEAD")
                return 1
            print("    ok: a branch this device never saw before was fetched from the github remote and merged into master")

            try:
                git_ops.promote_from_github(base_dir, "proj-a", "inner-loop/proj-a/no-such-branch")
                print("    FAIL: expected an unknown branch name to raise GitHubPromoteError")
                return 1
            except git_ops.GitHubPromoteError:
                pass
            print("    ok: an unknown branch name raises GitHubPromoteError cleanly, nothing half-merged")
        finally:
            github_mirror.ensure_repo = real_ensure_repo  # type: ignore[assignment]

        print("PASS: github_mirror.py + promote_from_github")
        return 0
    finally:
        github_mirror._API_BASE = real_api_base
        server.shutdown()
        server_thread.join(timeout=5)
        os.environ.pop(github_mirror._TOKEN_ENV, None)
        os.environ.pop(github_mirror._OWNER_ENV, None)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
