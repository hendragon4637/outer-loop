"""
Gated promotion of a candidate branch into master (Level 7, review C5).

``git_ops.promote_from_github`` used to fetch a cloud session's branch and
merge it straight into the device's master -- no PAUSE check, no run lock, no
breaker, no verification -- which is exactly the path a Claude Desktop "maker"
session takes. The definition of done for Level 7 is that nothing reaches
master without a gate the *device* owns, so the merge now goes through here:

  1. rails: PAUSED / LOCKED / BREAKER_OPEN refuse; the promoter takes the
     project's run lock for the duration (``rails.admit_promotion``).
  2. fetch the branch and pin the exact commit (``refs/outer-loop/github/<b>``).
  3. deterministic diff sensors on ``master...<commit>`` (no model involved):
     deleted tests, newly skipped tests, lowered coverage/threshold numbers,
     and edits to protected gate paths (``.outer_loop/``, CI workflows).
  4. verify in a **clean sandbox checkout** of the exact result: a detached
     worktree at master with the candidate merged in, ``make test`` run with
     the usual hard timeouts; "zero tests collected" counts as a failure.
  5. compare-and-swap: master is advanced with ``git merge --ff-only`` to the
     very commit that was verified. If master moved meanwhile the merge
     cannot fast-forward and the promotion is refused (MASTER_MOVED) instead
     of landing something nobody tested.

Every attempt, accepted or not, is appended to ``<base>/.rails/promotions.jsonl``.
Switch off with ``OUTER_LOOP_L7_PROMOTE_GATE=0`` (restores the ungated merge).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from . import flags, git_ops, rails

PROTECTED_DEFAULT = (".outer_loop/", ".github/workflows/", ".gitea/workflows/", ".gitlab-ci.yml")

_TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs)/|(^|/)test_[^/]+\.py$|_test\.(py|go|rb)$|\.(test|spec)\.[cm]?[jt]sx?$|(^|/)Test[^/]+\.java$"
)
_SKIP = re.compile(
    r"@pytest\.mark\.(skip|xfail)|@unittest\.skip|\bpytest\.(skip|xfail)\(|\b(it|test|describe)\.(skip|todo)\b|\bx(it|describe|test)\(|\bt\.Skip(Now)?\(|#\[ignore\]|@Disabled|@Ignore\b",
)
_THRESH = re.compile(r"(fail[_-]?under|min(?:imum)?[_-]?cover(?:age)?|cov[_-]?(?:fail[_-]?under|threshold)|coverage[_-]?threshold|threshold)\D{0,14}?(\d+(?:\.\d+)?)", re.I)
_ZERO_TESTS = re.compile(
    r"collected 0 items|no tests ran|ran 0 tests|0 tests? (?:passed|ran|run|found)|no test files|0 passing|no tests found|nothing to test",
    re.I,
)


class PromotionRefused(Exception):
    """``code`` is stable: PAUSED, LOCKED, BREAKER_OPEN, SENSOR, VERIFY_FAILED, VERIFY_REQUIRED, MASTER_MOVED, FETCH, FROZEN_REVIEW."""

    def __init__(self, code: str, message: str, **detail: Any):
        super().__init__(f"[{code}] {message}")
        self.code, self.message, self.detail = code, message, detail

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.detail}


def protected_paths() -> tuple[str, ...]:
    raw = os.environ.get("OUTER_LOOP_PROTECTED_PATHS")
    if raw is None:
        return PROTECTED_DEFAULT
    return tuple(p.strip() for p in raw.split(",") if p.strip())


# ---------------------------------------------------------------------------
# deterministic diff sensors
# ---------------------------------------------------------------------------

def _is_test_path(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


def sense_diff(workspace: Path, base: str, head: str) -> list[dict[str, Any]]:
    """Findings (``severity`` is ``block`` or ``warn``) for what the branch
    changed relative to ``base`` (three-dot: only the branch's own commits)."""
    findings: list[dict[str, Any]] = []
    names = git_ops.run_git(["diff", "--name-status", "-M", f"{base}...{head}"], cwd=workspace)
    protected = protected_paths()
    for line in names.splitlines():
        parts = line.split("\t")
        status, paths = parts[0], parts[1:]
        path = paths[-1] if paths else ""
        if status.startswith("D") and _is_test_path(paths[0]):
            findings.append({"sensor": "deleted_test", "severity": "block", "path": paths[0], "detail": "a test file was deleted"})
        if any(path.startswith(pp) or paths[0].startswith(pp) for pp in protected):
            findings.append({"sensor": "protected_path", "severity": "block", "path": path, "detail": f"touches a protected gate path ({status})"})
    diff = git_ops.run_git(["diff", "-U0", "--no-color", f"{base}...{head}"], cwd=workspace)
    cur: Optional[str] = None
    removed: dict[str, dict[str, float]] = {}
    added: dict[str, dict[str, float]] = {}
    for line in diff.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
            continue
        if line.startswith("--- ") or cur is None:
            continue
        if line.startswith("+") and _SKIP.search(line):
            findings.append({"sensor": "new_skip", "severity": "block", "path": cur, "detail": line[1:].strip()[:120]})
        if line.startswith(("+", "-")):
            m = _THRESH.search(line[1:])
            if m:
                key = m.group(1).lower().replace("-", "_")
                (added if line.startswith("+") else removed).setdefault(cur, {})[key] = float(m.group(2))
    for path, old in removed.items():
        for key, old_v in old.items():
            new_v = added.get(path, {}).get(key)
            if new_v is not None and new_v < old_v:
                findings.append({"sensor": "lowered_threshold", "severity": "block", "path": path, "detail": f"{key}: {old_v:g} -> {new_v:g}"})
    return findings


def sensors_block(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if os.environ.get("OUTER_LOOP_PROMOTE_SENSORS_WARN_ONLY") == "1":
        return []
    return [f for f in findings if f["severity"] == "block"]


# ---------------------------------------------------------------------------
# the gate
# ---------------------------------------------------------------------------

def _log(base_dir: Path, rec: dict[str, Any]) -> None:
    p = Path(base_dir) / ".rails" / "promotions.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as fh:
        fh.write(json.dumps(rec, default=str) + "\n")


def history(base_dir: Path, limit: int = 20) -> list[dict[str, Any]]:
    p = Path(base_dir) / ".rails" / "promotions.jsonl"
    if not p.is_file():
        return []
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    return rows[-limit:][::-1]


def _verify(base_dir: Path, project_id: str, label: str) -> dict[str, Any]:
    wt = base_dir / "worktrees" / project_id / label
    if not (wt / "Makefile").is_file():
        return {"status": "skipped", "reason": "no Makefile in the candidate result"}
    env = {**os.environ, **git_ops.load_project_env(base_dir, project_id)}
    try:
        res = git_ops._run_make(wt, "test", env, git_ops.sandbox.WORKTREE_WRITE, "OUTER_LOOP_TEST_TIMEOUT_S", 900)
    except subprocess.TimeoutExpired as exc:
        return {"status": "failed", "reason": f"make test timed out after {exc.timeout:g}s"}
    except git_ops.sandbox.RuntimeGuardViolation as exc:
        return {"status": "failed", "reason": str(exc)}
    out = ((res.stdout or "") + (res.stderr or "")).strip()
    if res.returncode != 0:
        return {"status": "failed", "reason": f"make test exited {res.returncode}", "tail": out[-1500:]}
    if _ZERO_TESTS.search(out):
        return {"status": "failed", "reason": "make test exited 0 but collected zero tests", "tail": out[-600:]}
    return {"status": "passed", "tail": out[-300:]}


_LEARNING_REFUSAL_CODES = frozenset({"SENSOR", "VERIFY_FAILED"})


def _learning_capture(base_dir: Path, rec: dict[str, Any], **fields: Any) -> None:
    """Contained optional learning capture. Adds rec["learning_evidence"] only when the
    feature is enabled; never raises and never alters a disabled promotion record."""
    try:
        from . import learning_evidence
        learning = learning_evidence.capture_if_enabled(base_dir, **fields)
        if learning is not None:
            rec["learning_evidence"] = learning
    except Exception:  # noqa: delivery outcome is already decided
        pass


def promote(base_dir: Path, project_id: str, branch_name: str, *, source: str = "github") -> dict[str, Any]:
    """Run the full gate and, only if it passes, advance master. Returns a
    record with ``status == "promoted"``; raises :class:`PromotionRefused`
    (after releasing the lock and logging) otherwise."""
    base_dir = Path(base_dir)
    ws = base_dir / "workspace" / project_id
    rec: dict[str, Any] = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "project": project_id, "branch": branch_name, "source": source}
    try:
        lock = rails.admit_promotion(base_dir, project_id, holder=f"promoter:{branch_name}")
    except rails.RailsRefusal as exc:
        rec.update(status="refused", code=exc.code, message=exc.message)
        _log(base_dir, rec)
        raise PromotionRefused(exc.code, exc.message) from exc
    run_no = lock["run_number"]
    label = f"promote-{uuid.uuid4().hex[:8]}"
    made_worktree = False
    outcome: Optional[str] = None
    try:
        try:
            head = git_ops.fetch_github_branch(base_dir, project_id, branch_name) if source == "github" else git_ops.run_git(["rev-parse", branch_name], cwd=ws)
        except (git_ops.GitHubPromoteError, RuntimeError) as exc:
            raise PromotionRefused("FETCH", str(exc)) from exc
        base = git_ops.run_git(["rev-parse", "master"], cwd=ws)
        rec.update(candidate=head, master_before=base)
        if subprocess.run(["git", "merge-base", "--is-ancestor", head, base], cwd=ws).returncode == 0:
            rec.update(status="noop", message="candidate is already contained in master")
            _log(base_dir, rec)
            return rec
        # FR-001: additive, opt-in guard. Refusal here is a policy refusal, not a failed run, so
        # `outcome` stays unset (same as FETCH) and does not count toward the circuit breaker.
        from . import frozen_review as _fr
        if _fr.gate_mode() == "enforce":
            try:
                rec["frozen_review"] = _fr.enforce_promotion_gate(base_dir, project_id, head, repo_path=ws)
            except _fr.FrozenReviewError as exc:
                raise PromotionRefused("FROZEN_REVIEW", str(exc)) from exc
        findings = sense_diff(ws, base, head)
        rec["sensors"] = findings
        blockers = sensors_block(findings)
        if blockers:
            outcome = "failed"
            raise PromotionRefused("SENSOR", "; ".join(f"{f['sensor']} {f['path']} ({f['detail']})" for f in blockers[:5]), findings=blockers)
        # clean checkout at master with the candidate merged in -> the exact thing master would become
        wt = git_ops.create_readonly_worktree(base_dir, project_id, label, ref=base)
        made_worktree = True
        with git_ops._writable_outer_loop_dir(wt):
            merged = subprocess.run(
                ["git", "-c", "user.email=promoter@outer-loop", "-c", "user.name=outer-loop promoter", "merge", "--no-ff", "-m",
                 f"promote (verified, from {source}): {branch_name}", head],
                cwd=wt, capture_output=True, text=True,
            )
        if merged.returncode != 0:
            outcome = "failed"
            raise PromotionRefused("VERIFY_FAILED", "candidate does not merge cleanly into master: " + (merged.stderr or merged.stdout).strip()[-400:])
        result_sha = git_ops.run_git(["rev-parse", "HEAD"], cwd=wt)
        ver = _verify(base_dir, project_id, label)
        rec.update(result=result_sha, verify=ver)
        required = os.environ.get("OUTER_LOOP_PROMOTE_VERIFY_REQUIRED", "1") != "0"
        if ver["status"] == "failed":
            outcome = "failed"
            raise PromotionRefused("VERIFY_FAILED", ver["reason"], verify=ver)
        if ver["status"] == "skipped" and required:
            outcome = "failed"
            raise PromotionRefused("VERIFY_REQUIRED", ver["reason"] + " (set OUTER_LOOP_PROMOTE_VERIFY_REQUIRED=0 to allow)")
        # compare-and-swap: fast-forward master to the exact verified commit
        with git_ops._writable_outer_loop_dir(ws):
            ff = subprocess.run(["git", "merge", "--ff-only", result_sha], cwd=ws, capture_output=True, text=True)
        if ff.returncode != 0:
            raise PromotionRefused("MASTER_MOVED", "master advanced while the candidate was being verified; nothing was merged -- retry", expected=base)
        git_ops._maybe_push(ws)
        outcome = "promoted"
        rec.update(status="promoted", master_after=result_sha)
        _learning_capture(
            base_dir, rec,
            project_id=project_id,
            source_kind="promotion",
            source_id=f"{branch_name}:{head[:12]}",
            milestone_kind="gated_promotion",
            base_sha=base,
            head_sha=result_sha,
            verification="pass",
            independent_review="not_run",
            test_evidence_refs=["test:make-test"] if ver["status"] == "passed" else [],
            provenance_hashes={"candidate_sha": head, "merged_result_sha": result_sha},
            created_at=rec["at"],
        )
        _log(base_dir, rec)
        return rec
    except PromotionRefused as exc:
        rec.update(status="refused", code=exc.code, message=exc.message)
        # Only SENSOR and VERIFY_FAILED are verified-attempt refusals with a real candidate;
        # every other refusal (rails, fetch, race, policy) has no trustworthy milestone.
        if exc.code in _LEARNING_REFUSAL_CODES and rec.get("candidate"):
            provenance = {"candidate_sha": rec["candidate"]}
            if rec.get("result"):
                provenance["merge_result_sha"] = rec["result"]
            _learning_capture(
                base_dir, rec,
                project_id=project_id,
                source_kind="promotion",
                source_id=f"{branch_name}:{rec['candidate'][:12]}",
                milestone_kind="gated_promotion_rejected",
                base_sha=rec.get("master_before"),
                head_sha=rec["candidate"],
                verification="fail",
                independent_review="not_run",
                test_evidence_refs=["test:make-test"] if rec.get("verify") else [],
                provenance_hashes=provenance,
                created_at=rec["at"],
            )
        _log(base_dir, rec)
        raise
    finally:
        if made_worktree:
            try:
                git_ops.remove_branch_worktree(base_dir, project_id, label)
            except RuntimeError:
                pass
        rails.release_run(base_dir, project_id, outcome=outcome, detail=rec.get("message", ""), run_number=run_no)


def enabled() -> bool:
    return flags.enabled("OUTER_LOOP_L7_PROMOTE_GATE")
