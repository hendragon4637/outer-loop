"""
Deterministic filesystem/git operations. Nothing in this module is
agentic -- it's the "git/worktree manager" component from the blueprint.

Layout, all under one `base_dir` (the .env-configured outer-loop home):

    workspace/<project_id>/            real git repo, git init + seed
                                        commit, persists for the project's
                                        whole lifecycle. Its `master`
                                        branch IS production.
    worktrees/<project_id>/run-N/      one `git worktree add -b
                                        <project_id>/run-N` per run, cut
                                        off whatever master currently is.

Inside a run worktree, `.outer_loop/` is reserved, outer-loop-owned
space. Protection is two-layered and honestly imperfect (same-OS-user
trust model, not adversarial):
  - soft: chmod the directory read-only whenever the outer loop isn't
    actively writing to it, so an accidental harness write fails fast.
  - real: `verify_outer_loop_untampered` diffs the commits made since the
    outer loop's own last commit and refuses to trust the run if any of
    them touched `.outer_loop/`.

The same `.outer_loop/` convention -- and the same writer function,
`write_and_commit_outer_loop_files` -- is also used for project-level
(not run-scoped) artifacts, committed straight to `master` in
`workspace/<project_id>/`: the project's north star, its persona pool,
and its backlog of drafted task specs (see backlog_graph.py /
backlog_nodes.py). Nothing about that writer is worktree-specific; a
project's workspace checkout is just another git working directory with
its own `.outer_loop/` subdir. No harness ever touches a project
workspace directly, so the tamper-guard side of this (`verify_outer_loop_
untampered`) isn't wired up for it -- only the write/commit half is
reused, for consistency and a real git history.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from . import gitea, github_mirror, ports, rails, sandbox

OUTER_LOOP_DIR = ".outer_loop"


class ProjectAlreadyExists(Exception):
    pass


class OuterLoopTamperDetected(Exception):
    pass


def _run_git(args: list[str], cwd: Path) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed in {cwd}:\n{result.stderr.strip()}"
        )
    return result.stdout.strip()


# Public alias -- scenarios/_harness.py uses this for read-only
# inspection (log, branch --merged) that doesn't deserve its own
# single-use wrapper function.
run_git = _run_git


def init_project(base_dir: Path, project_id: str, *, assign_port: bool = True) -> Path:
    """Create workspace/<project_id>/: git init + one seed commit. Fails
    outright if the name is already taken -- no auto-uniquification.

    assign_port=True (the default): allocates the next free port from
    ports.configured_range() and writes it to this project's own .env as
    OUTER_LOOP_PROJECT_PORT -- see ports.py's module docstring for the
    full rationale (this is the software half of the north-star-audit
    firewall redesign; a project's Makefile/app is expected to read
    $OUTER_LOOP_PROJECT_PORT rather than hardcode a port). Pass False
    only for a project that will never run a live artifact at all;
    nothing else about init_project changes either way."""
    workspace_path = base_dir / "workspace" / project_id
    worktrees_root = base_dir / "worktrees" / project_id
    if workspace_path.exists() or worktrees_root.exists():
        raise ProjectAlreadyExists(
            f"'{project_id}' already exists under {base_dir} -- pick a different name"
        )
    workspace_path.mkdir(parents=True)
    _run_git(["init", "-b", "master"], cwd=workspace_path)
    _run_git(["config", "user.email", "outer-loop@local"], cwd=workspace_path)
    _run_git(["config", "user.name", "outer-loop"], cwd=workspace_path)
    seed = workspace_path / ".gitkeep"
    seed.write_text(f"# {project_id}\n\nOuter-loop-managed project. See run-* branches.\n")
    # Belt-and-suspenders for load_project_env's own contract: this
    # project's .env (its own secrets, read directly by outer_loop and
    # injected as subprocess env vars -- see load_project_env) must never
    # be committed, since a committed file would travel into every future
    # worktree via the ordinary git-worktree mechanism, defeating the
    # entire point of keeping it out of them.
    gitignore = workspace_path / ".gitignore"
    gitignore.write_text(
        "# outer-loop: this project's own secrets, read directly by\n"
        "# outer_loop.git_ops.load_project_env and injected as subprocess\n"
        "# env vars for install/evaluation calls made on this project's\n"
        "# behalf -- never committed, never checked into any worktree.\n"
        ".env\n"
    )
    _run_git(["add", ".gitkeep", ".gitignore"], cwd=workspace_path)
    _run_git(["commit", "-m", "outer-loop: project init (seed commit)"], cwd=workspace_path)
    worktrees_root.mkdir(parents=True)
    if assign_port:
        # allocate_and_write_port, not the two calls separately -- see
        # ports._allocation_lock: it closes a real scan-then-write race
        # between two concurrent init_project calls (e.g. two "new
        # project" schedulers landing at once) that the separate calls
        # used to leave open.
        ports.allocate_and_write_port(base_dir, project_id)
    return workspace_path


def create_run(base_dir: Path, project_id: str, run_number: int) -> tuple[Path, str]:
    """git worktree add -b <project_id>/run-N off current master."""
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id} (call init_project first)")
    branch_name = f"{project_id}/run-{run_number}"
    worktree_path = base_dir / "worktrees" / project_id / f"run-{run_number}"
    _run_git(
        ["worktree", "add", "-b", branch_name, str(worktree_path), "master"],
        cwd=workspace_path,
    )
    (worktree_path / OUTER_LOOP_DIR).mkdir(exist_ok=True)
    return worktree_path, branch_name


@contextmanager
def _writable_outer_loop_dir(worktree_path: Path) -> Iterator[Path]:
    d = worktree_path / OUTER_LOOP_DIR
    d.mkdir(exist_ok=True)
    d.chmod(stat.S_IRWXU)
    try:
        yield d
    finally:
        # read + execute (to list/traverse) but not write, for the owner;
        # this is the soft guard -- see module docstring.
        d.chmod(stat.S_IRUSR | stat.S_IXUSR)


def _as_main_workspace_checkout(worktree_path: Path) -> Optional[str]:
    """If worktree_path is a project's own workspace checkout (as opposed
    to a run/audit worktree linked off it), returns its project_id;
    otherwise None. Two independent signals: path shape
    (base_dir/workspace/<id>) and `.git` being a real directory (a
    workspace owns its git dir; a linked worktree's `.git` is a file)."""
    if worktree_path.parent.name != "workspace":
        return None
    if not (worktree_path / ".git").is_dir():
        return None
    return worktree_path.name


def write_and_commit_outer_loop_files(
    worktree_path: Path, files: dict[str, str | bytes], message: str
) -> str:
    """Writes {relative_filename: content} under .outer_loop/, commits,
    returns the new commit sha. Only the outer loop should ever call
    this -- it's the one thing allowed to write into that directory.

    `worktree_path` despite the name works equally for a run worktree or
    a project's workspace checkout -- both are just git working
    directories with a `.outer_loop/` subdir (see the module docstring).
    A name may include a subdirectory (e.g. "backlog/<id>.json"); parent
    directories are created as needed.

    `content` is `str` for every existing caller (JSON blobs, text
    bodies) and is written with `write_text` exactly as before. It may
    also be `bytes` -- a reference/policy artifact file (image, doc,
    whatever) -- written with `write_bytes` instead; git stages and
    commits it the same way either type, so callers can mix str and
    bytes entries in one `files` dict and get a single commit covering
    both, same as references.add_reference's own
    content.txt+metadata.json pairing."""
    with _writable_outer_loop_dir(worktree_path) as d:
        for name, content in files.items():
            path = d / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content)
        rel_paths = [f"{OUTER_LOOP_DIR}/{name}" for name in files]
        _run_git(["add", *rel_paths], cwd=worktree_path)
        # Resubmitting identical content (e.g. the same evaluation plan
        # twice) stages nothing -- committing would fail with an empty
        # "nothing to commit" error, so treat it as a no-op resubmission
        # and return the current HEAD as the baseline.
        check = subprocess.run(
            ["git", "diff", "--cached", "--quiet", "--", *rel_paths],
            cwd=worktree_path,
        )
        if check.returncode != 0:
            _run_git(["commit", "-m", message], cwd=worktree_path)
    sha = get_commit_sha(worktree_path)
    _maybe_push(worktree_path)
    return sha


def _maybe_push(worktree_path: Path) -> None:
    """Push-on-commit for a project's workspace checkout: project-level
    `.outer_loop/` writes and promote merges mirror to Gitea when
    configured, so human devices can clone, and separately mirror to
    GitHub when configured, so a cloud-run session can clone (see
    github_mirror.py's module docstring for why that's a second,
    independent remote rather than a replacement for Gitea). Run/audit
    worktrees are silently skipped for both (only master is mirrored
    either way); an unconfigured remote is a silent no-op inside that
    remote's own push(). Never raises -- both gitea.push and github_
    mirror.push already catch their own failures and return False
    rather than raise, but this function doesn't *trust* that in
    isolation: each call is wrapped so that even a remote module
    misbehaving (a bug, a future third remote that isn't as disciplined)
    can't take the write that's already committed down with it, and
    can't prevent the *other* remote's push from still being attempted
    -- the two are independent on purpose, so GitHub being unreachable
    never affects the Gitea push or vice versa, in either direction."""
    project_id = _as_main_workspace_checkout(worktree_path)
    if project_id is None:
        return
    if gitea.is_configured():
        try:
            gitea.push(worktree_path, project_id)
        except Exception as exc:  # pragma: no cover -- gitea.push's own contract is to never raise; this is a backstop, not an expected path
            print(f"outer-loop: git_ops: gitea.push raised unexpectedly, ignoring: {exc}", file=sys.stderr)
    if github_mirror.is_configured():
        try:
            github_mirror.push(worktree_path, project_id)
        except Exception as exc:  # pragma: no cover -- same backstop, github_mirror.push's own contract
            print(f"outer-loop: git_ops: github_mirror.push raised unexpectedly, ignoring: {exc}", file=sys.stderr)


def get_commit_sha(worktree_path: Path) -> str:
    return _run_git(["rev-parse", "HEAD"], cwd=worktree_path)


def verify_outer_loop_untampered(worktree_path: Path, since_commit_sha: str,
                                 allow: Optional[dict[str, Optional[str]]] = None) -> None:
    """Raises OuterLoopTamperDetected if any commit since since_commit_sha
    (i.e. the harness's own commits) touched .outer_loop/. Call this on
    every resume, before trusting whatever's in .outer_loop/.

    ``allow`` lets a node that is being RE-DRIVEN after a cut-off request tolerate its OWN earlier partial output:
    path -> exact expected content (None = any content, because the node rewrites it anyway). Anything else, or
    differing content, is still tamper."""
    changed = _run_git(
        ["diff", "--name-only", since_commit_sha, "HEAD", "--", OUTER_LOOP_DIR],
        cwd=worktree_path,
    )
    names = [n for n in changed.splitlines() if n.strip()]
    for name in names:
        if allow and name in allow:
            expected = allow[name]
            if expected is None or _run_git(["show", f"HEAD:{name}"], cwd=worktree_path) == expected.rstrip("\n"):
                continue
        raise OuterLoopTamperDetected(
            f".outer_loop/ changed by commits after {since_commit_sha}: {changed}"
        )


def create_audit_worktree(base_dir: Path, project_id: str, audit_id: str) -> Path:
    """A disposable checkout of master's current commit, for a
    north-star audit's evaluation pass to run against -- same rationale
    as create_run's per-run worktree: a grading agent gets
    sandbox_mode="danger-full-access" against whatever directory it's
    pointed at (see rubric_renderer.py), so that should never be the
    project's own live workspace checkout, only a disposable copy of it.
    Detached (no -b): an audit never promotes or merges this back, so
    there's no branch to name. Left in place afterward, same as a run
    worktree -- see promote_run's docstring for that same convention."""
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    worktree_path = base_dir / "worktrees" / project_id / f"audit-{audit_id}"
    _run_git(["worktree", "add", "--detach", str(worktree_path), "master"], cwd=workspace_path)
    # The artifact under audit often needs runtime secrets/endpoints that
    # live in the workspace's (gitignored, never committed) .env -- a fresh
    # checkout doesn't carry those, so copy it over as an untracked working
    # file. Never committed, never merged back (this worktree is detached
    # and disposable); same-machine, same-user exposure as the original.
    workspace_env = workspace_path / ".env"
    if workspace_env.is_file():
        target = worktree_path / ".env"
        shutil.copyfile(workspace_env, target)
        target.chmod(0o600)  # secrets on disk: owner-only, like any .env
    return worktree_path


def create_readonly_worktree(base_dir: Path, project_id: str, label: str, *, ref: str = "master") -> Path:
    """A disposable checkout of `ref` (master's current commit, by
    default) for any read-only investigation pass to run against -- same
    rationale as create_audit_worktree just above (never point even a
    read-only-permissioned agent at the project's own live workspace
    checkout, which other processes may be committing to concurrently),
    generalized to non-audit callers. First caller: harness_supervisor.
    run_elicitation_auto, which needs somewhere to point an unattended
    drafting agent that isn't the live workspace and isn't audit-specific
    (the resulting worktree is never referenced by any audit record).

    `ref` lets a caller pin a *specific* historical commit instead of
    always "whatever master's HEAD is right now" -- added for
    golden_runner.py's shadow-mode replay, which must re-score a golden
    case against the exact source_commit it was captured at, not
    master's current state (master may have moved on since). Any
    git-resolvable ref works (a commit sha, same as master); the
    original master-only behavior is preserved exactly when `ref` is
    left at its default, so every existing caller is unaffected.

    `label` becomes the worktree's own directory name under
    worktrees/<project_id>/ -- pass something that won't collide with a
    run's `run-N` or an audit's `audit-<id>` (e.g. f"elicit-
    {uuid4().hex[:8]}" or f"replay-{uuid4().hex[:8]}"). Detached, left in
    place afterward, same as create_audit_worktree and create_run."""
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    worktree_path = base_dir / "worktrees" / project_id / label
    _run_git(["worktree", "add", "--detach", str(worktree_path), ref], cwd=workspace_path)
    return worktree_path


def create_branch_worktree(base_dir: Path, project_id: str, branch: str, label: str, *, ref: str = "master") -> Path:
    """A writable worktree on a NEW branch cut from `ref` -- where a
    proposal job (the dream, Level 7 Gate 2) writes through
    write_and_commit_outer_loop_files without touching master. Nothing
    reaches master until merge_branch. Refuses an existing branch name so a
    retry never silently reuses half-finished work."""
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    worktree_path = base_dir / "worktrees" / project_id / label
    _run_git(["worktree", "add", "-b", branch, str(worktree_path), ref], cwd=workspace_path)
    return worktree_path


def merge_branch(base_dir: Path, project_id: str, branch: str) -> str:
    """Merge a proposal branch into master (same guard-lifting as promote_run)."""
    return promote_run(base_dir, project_id, branch)


def remove_branch_worktree(base_dir: Path, project_id: str, label: str, branch: Optional[str] = None) -> None:
    """Drop a proposal worktree and (optionally) its branch -- the rejected-
    proposal path. Unmerged work is discarded; the decision record stays."""
    workspace_path = base_dir / "workspace" / project_id
    worktree_path = base_dir / "worktrees" / project_id / label
    if worktree_path.exists():
        guarded = worktree_path / OUTER_LOOP_DIR
        if guarded.is_dir():
            guarded.chmod(stat.S_IRWXU)  # lifted so git can delete the files
        _run_git(["worktree", "remove", "--force", str(worktree_path)], cwd=workspace_path)
    if branch:
        _run_git(["branch", "-D", branch], cwd=workspace_path)


def promote_run(base_dir: Path, project_id: str, branch_name: str) -> str:
    """git merge <branch_name> into master, run from the workspace repo
    (which stays checked out on master; the branch lives in its own
    worktree). Leaves the worktree/branch in place afterward."""
    workspace_path = base_dir / "workspace" / project_id
    # FR-001: additive, opt-in guard (OUTER_LOOP_FROZEN_REVIEW_GATE=enforce). It can only add a
    # refusal; it never relaxes any existing promotion check.
    from . import frozen_review as _fr
    merge_target = branch_name
    if _fr.gate_mode() == "enforce":
        # Gate one resolved SHA and merge exactly that SHA: merging the mutable branch name would let the
        # branch move between the check and the merge. Refuse (fail closed) if it moved.
        merge_target = _run_git(["rev-parse", branch_name], cwd=workspace_path)
        _fr.enforce_promotion_gate(base_dir, project_id, merge_target, repo_path=workspace_path)
        if _run_git(["rev-parse", branch_name], cwd=workspace_path) != merge_target:
            raise _fr.FrozenReviewError("BRANCH_MOVED", "branch changed after the FR-001 gate; nothing was merged")
    # The workspace's .outer_loop/ is left read-only by
    # write_and_commit_outer_loop_files (soft tamper guard) -- but a merge
    # that brings in the run's .outer_loop/ files needs to write there,
    # so temporarily lift the guard around the merge itself.
    with _writable_outer_loop_dir(workspace_path):
        _run_git(["merge", "--no-ff", merge_target, "-m", f"promote: {branch_name}"], cwd=workspace_path)
    sha = get_commit_sha(workspace_path)
    _maybe_push(workspace_path)
    return sha


class GitHubPromoteError(Exception):
    pass


def fetch_github_branch(base_dir: Path, project_id: str, branch_name: str) -> str:
    """Fetch ``branch_name`` from the project's ``github`` remote and pin it
    under ``refs/outer-loop/github/<branch>``; returns the fetched commit sha.
    Merges nothing. Shared by ``promote_from_github`` (legacy, ungated) and
    ``promoter`` (Level 7: gated). Raises GitHubPromoteError."""
    workspace_path = base_dir / "workspace" / project_id
    if not github_mirror.is_configured():
        raise GitHubPromoteError(
            "OUTER_LOOP_GITHUB_TOKEN isn't set -- nothing to fetch a branch from"
        )
    if not github_mirror.ensure_remote(workspace_path, project_id):
        raise GitHubPromoteError(
            f"couldn't reach the `github` remote for {project_id} -- check connectivity to github.com "
            "and that OUTER_LOOP_GITHUB_TOKEN is still valid"
        )
    fetch = subprocess.run(
        ["git", "fetch", github_mirror._REMOTE_NAME, branch_name],
        cwd=workspace_path,
        capture_output=True,
        text=True,
    )
    if fetch.returncode != 0:
        raise GitHubPromoteError(
            f"git fetch {github_mirror._REMOTE_NAME} {branch_name} failed: {fetch.stderr.strip()[-500:]}"
        )
    # FETCH_HEAD is this fetch's own result regardless of what else is in
    # the remote-tracking namespace -- same reasoning a plain `git fetch
    # <remote> <ref>` is always followed by FETCH_HEAD, not
    # <remote>/<ref>, when the caller cares about exactly what this one
    # fetch brought down.
    tracking_ref = f"refs/outer-loop/github/{branch_name}"
    _run_git(["update-ref", tracking_ref, "FETCH_HEAD"], cwd=workspace_path)
    return _run_git(["rev-parse", tracking_ref], cwd=workspace_path)


def promote_from_github(base_dir: Path, project_id: str, branch_name: str) -> str:
    """The inner-loop-in-the-cloud counterpart to promote_run: instead of
    merging a branch that already lives in a local worktree off this
    workspace (the normal, locally-driven-run case), fetches a branch by
    name from the `github` remote -- one a cloud session pushed directly
    to GitHub on its own, this device having never seen it before -- and
    merges that into master. This is the one step that makes Gitea
    "stay authoritative" an actual fact rather than a hope: without it,
    github_mirror.py's push is one-way (this device -> GitHub only), so
    a cloud-produced branch would just sit on GitHub indefinitely, never
    reflected in Gitea at all. Nothing about this is automatic/polling --
    it's a deliberate, one-off call, same as promote_run itself; see the
    setup guide for when to call it (once a cloud-run branch is actually
    ready to land, not on every push to it).

    Raises GitHubPromoteError if GitHub isn't configured, the remote
    can't be reached, or the named branch doesn't exist there -- all
    three are the caller's problem to fix (set OUTER_LOOP_GITHUB_TOKEN,
    check connectivity, check the branch name), not something to retry
    silently the way a routine mirror push is. Leaves a local-only
    tracking ref (`refs/outer-loop/github/<branch_name>`) pointing at the
    fetched commit, mirroring promote_run's own "leaves the branch in
    place afterward" posture -- nothing here deletes anything on GitHub."""
    workspace_path = base_dir / "workspace" / project_id
    # FR-001: additive, opt-in guard. The mode is validated BEFORE any network activity so a
    # misconfiguration fails closed early. When enforcing, merge exactly the gated SHA (not
    # FETCH_HEAD), so a concurrent fetch cannot swap the commit between the check and the merge.
    from . import frozen_review as _fr
    gate = _fr.gate_mode()
    fetched_sha = fetch_github_branch(base_dir, project_id, branch_name)
    merge_target = "FETCH_HEAD"
    if gate == "enforce":
        _fr.enforce_promotion_gate(base_dir, project_id, fetched_sha, repo_path=workspace_path)
        merge_target = fetched_sha
    with _writable_outer_loop_dir(workspace_path):
        _run_git(
            ["merge", "--no-ff", merge_target, "-m", f"promote (from github): {branch_name}"],
            cwd=workspace_path,
        )
    sha = get_commit_sha(workspace_path)
    _maybe_push(workspace_path)
    return sha


def check_makefile_precondition(worktree_path: Path) -> tuple[bool, str]:
    """Existence-only check: does Makefile define install, run, test,
    ready, and stop targets, does AGENTS.md exist. Does not execute
    `make test` -- trusts the inner loop's own retry loop already ran it.
    `install` is checked for existence here same as the others, but --
    unlike them -- it is actually executed, once, by run_makefile_install
    below; see that function's docstring for why.

    `ready`/`stop` are standardized the same as `install`/`run`/`test` --
    required unconditionally, whether or not this particular task
    actually involves a live artifact, rather than only when an
    evaluation plan happens to mark some criterion use-live-artifact.
    That keeps the contract simple and uniform (one Makefile shape,
    always) instead of conditional on a stage that runs later and that
    this function has no visibility into anyway. A task with nothing
    live to bring up can make both targets trivial no-ops (`@true`) --
    see the two demo scenarios for exactly that.

    `ready`/`stop` are executed, per criterion and deterministically, by
    the live-artifact isolation loop in evaluate()/evaluate_northstar()
    -- see start_live_artifact/wait_live_artifact_ready/
    stop_live_artifact below -- never left to a grading agent to invoke
    itself, same reasoning as `install`."""
    makefile = worktree_path / "Makefile"
    agents_md = worktree_path / "AGENTS.md"
    if not makefile.exists():
        return False, "Makefile is missing"
    if not agents_md.exists():
        return False, "AGENTS.md is missing"
    text = makefile.read_text()
    targets = {
        line.split(":", 1)[0].strip()
        for line in text.splitlines()
        if line and not line.startswith(("\t", " ", "#")) and ":" in line
    }
    missing = {"install", "run", "test", "ready", "stop"} - targets
    if missing:
        return False, f"Makefile is missing target(s): {', '.join(sorted(missing))}"
    return True, "ok"


def _make_timeout(env_name: str, default: float) -> float:
    try:
        return float(os.environ.get(env_name, default))
    except ValueError:
        return float(default)


def _run_make(
    worktree_path: Path, target: str, env: Optional[dict[str, str]], profile: str, timeout_env: str, default_timeout: float
) -> subprocess.CompletedProcess:
    """`make <target>` with a hard wall clock. On timeout the whole process
    group gets SIGTERM, then SIGKILL (rails.run_with_deadline) and
    subprocess.TimeoutExpired is raised. When OUTER_LOOP_SANDBOX_MAKE=1 and
    systemd-run is usable the call is additionally confined per `profile`
    (opt-in: confining `make install` blocks writes to ~/.cache and similar
    on many stacks)."""
    timeout = _make_timeout(timeout_env, default_timeout)
    from .runtime_guardrails import mode
    if mode() == "strict":
        return sandbox.strict_artifact_run(["make", target], cwd=worktree_path, timeout=timeout)
    if os.environ.get("OUTER_LOOP_SANDBOX_MAKE") == "1" and sandbox.is_available():
        return sandbox.sandboxed_run(["make", target], cwd=worktree_path, profile=profile, env=env, timeout=timeout)
    return rails.run_with_deadline(["make", target], cwd=worktree_path, timeout_s=timeout, env=env)


def run_makefile_test(worktree_path: Path, env: Optional[dict[str, str]] = None) -> tuple[bool, str]:
    """Evidence gate (Level 7 plan, Gate 0): actually runs `make test` and
    trusts its exit code, instead of check_makefile_precondition's
    existence-only check. Called from nodes.check_precondition when
    OUTER_LOOP_VERIFY_MAKE_TEST=1. Same (bool, reason) shape as
    run_makefile_install; the tail of the output is the reason on failure."""
    merged_env = {**os.environ, **(env or {})} if env else None
    try:
        result = _run_make(worktree_path, "test", merged_env, sandbox.WORKTREE_WRITE, "OUTER_LOOP_TEST_TIMEOUT_S", 900)
    except subprocess.TimeoutExpired as exc:
        return False, f"make test timed out after {exc.timeout:g}s (process group terminated)"
    except sandbox.RuntimeGuardViolation as exc:
        return False, str(exc)
    if result.returncode == 0:
        return True, "ok"
    output = (result.stdout + result.stderr).strip()
    return False, f"make test failed (exit {result.returncode})" + (f": {output[-4000:]}" if output else "")


def run_makefile_install(worktree_path: Path, env: Optional[dict[str, str]] = None) -> tuple[bool, str]:
    """Runs `make install` once, deterministically, against a freshly cut
    worktree (run or audit) -- never assumed to already be set up. A
    fresh `git worktree add` only ever carries over tracked, committed
    content: no venv, no node_modules, no build cache, regardless of
    stack, regardless of whether this is a run's own worktree or an
    audit's disposable one. For a run this is mostly a deterministic
    reconfirmation (the inner-loop harness almost always already
    bootstrapped this worktree as a side effect of its own dev/test
    cycle, and re-running here also correctly picks up any dependency
    change a retry's spec delta introduced); for an audit it's the very
    first thing that ever touches that worktree, since nothing precedes
    it there. Trusts the exit code as-is, same discipline as plan_
    executor._run_script -- nothing here second-guesses a nonzero exit,
    so a flaky-but-harmless step belongs in the Makefile's own recipe
    (handled narrowly there), not papered over here.

    `env`, if given, is merged over this process's own environment --
    see load_project_env below for where a project's own secrets come
    from."""
    merged_env = {**os.environ, **(env or {})} if env else None
    try:
        result = _run_make(worktree_path, "install", merged_env, sandbox.WORKTREE_WRITE, "OUTER_LOOP_INSTALL_TIMEOUT_S", 1800)
    except subprocess.TimeoutExpired as exc:
        return False, f"make install timed out after {exc.timeout:g}s (process group terminated)"
    except sandbox.RuntimeGuardViolation as exc:
        return False, str(exc)
    if result.returncode == 0:
        return True, "ok"
    output = (result.stdout + result.stderr).strip()
    # Tail, not head: for an install/build log the actual error is
    # normally the last thing printed, not the first line of installer
    # noise (package-manager banners, resolution chatter, etc.).
    tail = output[-4000:] if output else ""
    reason = f"make install failed (exit {result.returncode})" + (f": {tail}" if tail else "")
    return False, reason


def load_project_env(base_dir: Path, project_id: str) -> dict[str, str]:
    """Reads workspace/<project_id>/.env (plain KEY=VALUE lines, '#'
    comments and blank lines ignored) if it exists. This file is
    untracked and never committed -- init_project seeds a .gitignore
    that excludes it -- so it's invisible to every worktree by the exact
    same git-worktree-only-carries-committed-content mechanism that makes
    a venv/node_modules invisible too. No worktree ever reads this file
    itself: outer_loop reads it here and merges the result directly into
    the environment of whichever subprocess it's about to spawn on that
    project's behalf (run_makefile_install, evaluation_runner.
    run_promptfoo_eval) -- by design, a project never needs its own
    dotenv loader for this to work, and two different projects under the
    same base_dir can never see each other's values, since each call
    site reads this file scoped to one specific project_id. Returns {}
    if the file doesn't exist. Deliberately no quoting/interpolation
    support -- the simplest KEY=VALUE shape only."""
    env_path = base_dir / "workspace" / project_id / ".env"
    if not env_path.exists():
        return {}
    result: dict[str, str] = {}
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            result[key] = value.strip()
    return result


def generate_repo_digest(worktree_path: Path) -> str:
    """Shells out to `repomix` (https://github.com/yamadashy/repomix) --
    an outer-loop-side dependency, installed wherever outer_loop itself
    runs, same posture as `promptfoo` and `make` themselves: never a
    project dependency, nothing any evaluated project's own Makefile
    needs to know about. Packs this worktree's tracked content into one
    deterministic digest (compressed: signatures/structure over full
    bodies, so the digest itself doesn't just relocate the scan-time
    problem into one enormous read) and returns it as text -- the
    digest's one durable home is EVAL_CONTEXT.md (see rubric_renderer.
    render_eval_context), written by whoever calls this; nothing is left
    behind on disk by this function itself. `.outer_loop/` is excluded --
    that's outer-loop bookkeeping, not project content, and repomix would
    otherwise happily fold EVAL_CONTEXT.md's own previous run into
    itself.

    Raises RuntimeError on failure -- treated the same as a failed `make
    install`: something the grading agent will actually depend on (the
    rubric templates tell it not to re-scan the repo itself, relying on
    this digest instead), so a silent degrade would leave it worse off
    than not having this feature at all. Callers fold this into the same
    environment-prep (ok, reason) pattern as run_makefile_install."""
    with tempfile.TemporaryDirectory() as tmp:
        output_path = Path(tmp) / "repomix-output.md"
        result = subprocess.run(
            [
                "repomix",
                "--style", "markdown",
                "--compress",
                "--ignore", OUTER_LOOP_DIR,
                "-o", str(output_path),
            ],
            cwd=worktree_path,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not output_path.exists():
            output = (result.stdout + result.stderr).strip()
            tail = output[-2000:] if output else ""
            raise RuntimeError(f"repomix failed (exit {result.returncode})" + (f": {tail}" if tail else ""))
        return output_path.read_text()


def start_live_artifact(worktree_path: Path, env: Optional[dict[str, str]] = None) -> subprocess.Popen:
    """Starts `make run` in the background, for one criterion's isolated
    live-artifact check -- every use-live-artifact criterion gets its own
    fresh start -> wait-ready -> single-criterion evaluation -> stop
    cycle, driven by outer_loop itself, never left to the grading agent
    -- a single `promptfoo eval` invocation is opaque to outer_loop (no
    mid-run hooks), so any reset has to happen outside/around individual
    promptfoo calls, not inside one.

    Launched in its own process group (`start_new_session=True`) so
    stop_live_artifact can reliably kill the whole tree -- `make run`
    itself, and whatever it in turn spawns -- even if `make stop` doesn't
    fully clean up on its own. Doesn't wait for readiness; that's
    wait_live_artifact_ready's job, kept separate so a caller can poll
    without needing to know how the process itself was started."""
    merged_env = {**os.environ, **(env or {})} if env else None
    from .runtime_guardrails import mode
    if mode() == "strict":
        return sandbox.strict_artifact_popen(["make", "run"], cwd=worktree_path)
    if os.environ.get("OUTER_LOOP_SANDBOX_MAKE") == "1" and sandbox.is_available():
        return sandbox.sandboxed_popen(["make", "run"], cwd=worktree_path, profile=sandbox.ARTIFACT_RUNTIME, env=merged_env)
    return subprocess.Popen(
        ["make", "run"],
        cwd=worktree_path,
        env=merged_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def wait_live_artifact_ready(
    worktree_path: Path,
    env: Optional[dict[str, str]] = None,
    timeout: float = 60.0,
    poll_interval: float = 2.0,
) -> tuple[bool, str]:
    """Polls `make ready` (a real subprocess call, repeated -- not a
    one-shot existence check like check_makefile_precondition's) until it
    exits 0 or `timeout` elapses. Trusts its exit code as-is, same
    discipline as run_makefile_install -- nothing here second-guesses a
    nonzero exit beyond retrying until the deadline.

    On success, returns (True, <ready's own captured stdout, tailed>).
    That stdout is the one deterministic source of "how do I reach this
    running artifact" -- rather than outer_loop guessing at or hardcoding
    a port, the convention (see outer_loop_inner_loop_harness_prompt.md)
    is that `make ready`'s recipe prints exactly that once it confirms
    the artifact is actually up, and outer_loop passes it straight
    through into LIVE_ARTIFACT.md for the grading agent to read. On
    failure/timeout, returns (False, <failure detail>) instead, same
    (bool, str) shape as run_makefile_install."""
    merged_env = {**os.environ, **(env or {})} if env else None
    deadline = time.monotonic() + timeout
    last_output = ""
    while True:
        # -s (silent): make's default behavior echoes each recipe line
        # before running it, which would otherwise leak straight into the
        # one piece of stdout that's actually load-bearing here --
        # relying on every project's Makefile to remember `@` on this one
        # target isn't safe to assume, so this suppresses it at the call
        # site instead.
        try:
            from .runtime_guardrails import mode
            if mode() == "strict":
                result = sandbox.strict_artifact_run(
                    ["make", "-s", "ready"], cwd=worktree_path,
                    timeout=max(5.0, min(60.0, timeout)),
                )
            else:
                result = rails.run_with_deadline(
                    ["make", "-s", "ready"], cwd=worktree_path, env=merged_env,
                    timeout_s=max(5.0, min(60.0, timeout)),
                )
        except subprocess.TimeoutExpired:
            result = subprocess.CompletedProcess(["make", "-s", "ready"], 124, "", "make ready poll timed out")
        if result.returncode == 0:
            return True, result.stdout.strip()[-2000:]
        last_output = (result.stdout + result.stderr).strip()
        if time.monotonic() >= deadline:
            break
        time.sleep(poll_interval)
    tail = last_output[-2000:] if last_output else ""
    reason = f"make ready did not succeed within {timeout}s" + (f": {tail}" if tail else "")
    return False, reason


def stop_live_artifact(
    worktree_path: Path,
    process: Optional[subprocess.Popen] = None,
    env: Optional[dict[str, str]] = None,
) -> tuple[bool, str]:
    """Runs `make stop`, then kills the process group start_live_artifact
    launched, regardless of `make stop`'s own result -- belt-and-
    suspenders: a live process is exactly the kind of thing that shouldn't
    be left to a single teardown mechanism, since a leaked process from
    one criterion's isolated instance would silently contaminate the next
    criterion's supposedly-fresh one. `process`, if given, is the Popen
    start_live_artifact returned; safe to omit (e.g. after a
    wait_live_artifact_ready failure where no process reference survived)
    -- `make stop` alone still runs."""
    merged_env = {**os.environ, **(env or {})} if env else None
    try:
        from .runtime_guardrails import mode
        if mode() == "strict":
            result = sandbox.strict_artifact_run(
                ["make", "stop"], cwd=worktree_path,
                timeout=_make_timeout("OUTER_LOOP_STOP_TIMEOUT_S", 120),
            )
        else:
            result = rails.run_with_deadline(
                ["make", "stop"], cwd=worktree_path, timeout_s=_make_timeout("OUTER_LOOP_STOP_TIMEOUT_S", 120), env=merged_env
            )
    except subprocess.TimeoutExpired:
        result = subprocess.CompletedProcess(["make", "stop"], 124, "", "make stop timed out; process group terminated")
    except sandbox.RuntimeGuardViolation as exc:
        # Do not run unsandboxed cleanup commands. The process group
        # below still has to be terminated even when the sandbox refuses.
        result = subprocess.CompletedProcess(["make", "stop"], 126, "", str(exc))
    ok = result.returncode == 0
    output = (result.stdout + result.stderr).strip()
    reason = "ok" if ok else f"make stop failed (exit {result.returncode})" + (f": {output[-2000:]}" if output else "")

    # SIGTERM, a short grace period, then SIGKILL: a hung artifact must not
    # survive into the next criterion's supposedly-fresh instance.
    if process is not None and process.poll() is None:
        rails.terminate_process_group(process, grace_s=_make_timeout("OUTER_LOOP_STOP_GRACE_S", 5))
    return ok, reason


def code_unchanged_since(workspace_path: Path, old_commit: str, new_commit: str, *, exclude_dir: str) -> bool:
    """True if nothing changed between old_commit and new_commit except
    possibly under exclude_dir.

    A project's workspace_path master branch carries both kinds of
    commits in the same linear history: actual code (via promote_run
    merging a completed run's branch in) and outer-loop's own
    bookkeeping (evaluation plans, findings, observations -- all
    written straight onto master by write_and_commit_outer_loop_files,
    same as everything else under OUTER_LOOP_DIR). A raw commit-sha
    equality check can't tell those apart -- two audits run back to
    back, with zero runs promoted in between, will still see different
    HEAD shas, because the first audit's own findings/plan/pointer-file
    commits already moved HEAD before the second audit ever starts. This
    is what resolve_plan_reuse (northstar_graph.py) actually needs to
    ask -- not "is the commit sha identical" but "has the artifact being
    audited (everything outside OUTER_LOOP_DIR) actually changed" --
    since only that, not bookkeeping, could affect a criterion's
    verdict."""
    if old_commit == new_commit:
        return True
    result = subprocess.run(
        ["git", "diff", "--quiet", old_commit, new_commit, "--", ".", f":(exclude){exclude_dir}"],
        cwd=workspace_path,
        capture_output=True,
        text=True,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(
            f"git diff --quiet {old_commit} {new_commit} failed in {workspace_path}:\n{result.stderr.strip()}"
        )
    return result.returncode == 0


def commit_all(worktree_path: Path, message: str) -> str:
    """Generic 'the harness committed its own work' helper -- stages and
    commits everything OUTSIDE .outer_loop/ (which stays under the outer
    loop's own control). Used by fake/demo harnesses in scenarios/, not
    by any core node."""
    _run_git(["add", "-A", "--", ".", f":!{OUTER_LOOP_DIR}"], cwd=worktree_path)
    _run_git(["commit", "-m", message, "--allow-empty"], cwd=worktree_path)
    return get_commit_sha(worktree_path)


def read_worktree_file(worktree_path: Path, relative_path: str) -> str | None:
    p = worktree_path / relative_path
    return p.read_text() if p.exists() else None


def dump_json(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=False) + "\n"
