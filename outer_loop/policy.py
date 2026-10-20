"""
Evaluation policy -- the store an audit judge (or golden_runner.py's
shadow-mode replay) retrieves from at evaluation time to calibrate
itself against this project's own prior-confirmed examples and distilled
lessons, instead of grading cold every time. Two entry types, kept
deliberately separate rather than unified into one shape:

  - "golden_example": one concrete pass/fail case, optionally carrying an
    artifact_ref (a screenshot, clip, floor-plan render, motion trace --
    whatever the domain's qualitative criteria need) -- the closest thing
    to a GoldenCase, but living in the policy store because it's meant to
    be *retrieved and shown to a judge as an anchor*, not scored against.
    A golden_example and a GoldenCase can describe the same underlying
    fact; nothing here requires one to be derived from the other, though
    golden_capture_from_review (see golden.py) is the natural source for
    both.
  - "lesson": a distilled, general rule with no single artifact attached
    -- applies_to is its retrieval filter key (classification and/or
    specific acceptance_criterion_id), supersedes points forward-only at
    an older lesson it replaces (same forward-only convention
    calibration_graph.run_calibration_cycle already follows for persona
    revisions -- never edit or delete a prior lesson in place).

Storage is two-tier, deliberately asymmetric:

  - project scope: workspace/<project_id>/.outer_loop/evaluation_policy/
    -- git-backed, committed via git_ops.write_and_commit_outer_loop_files
    like everything else in that directory. This is where every entry is
    written by default.
  - global scope: <base_dir>/evaluation_policy/global/ -- NOT git-backed.
    base_dir itself isn't a single git repo (each project's workspace/
    and worktrees/ are their own separate repos -- see git_ops.py's
    module docstring), so there is no existing commit mechanism to reuse
    here the way project-level writes reuse write_and_commit_outer_loop_
    files. Plain JSON files on disk, same tier golden.py's own design
    doc describes a package-level golden/ directory living in -- except
    that one was proposed to live in the outer_loop *code* repo itself
    (sibling to scenarios/), which doesn't fit a *runtime* store that
    grows with usage. A base_dir-level directory, parallel to workspace/
    and worktrees/, is the better fit for data that accumulates at
    runtime. Promotion (project -> global) is always a separate,
    deliberate call (promote_entry) -- never automatic, same "a case
    doesn't have to be promoted to be useful" principle the golden-set
    design doc already states for GoldenCase promotion.

retrieve_policy is the one function both a real audit prompt and
golden_runner.py's replay would call -- see its own docstring for why
it's a filtered lookup, never a full dump.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional
from uuid import uuid4

from . import git_ops, policy_repo
from .references import ARTIFACT_MAX_BYTES

POLICY_SUBDIR = "evaluation_policy"
_ENTRY_TYPES = frozenset({"golden_example", "lesson"})

# --- Level 7, Gate 2: lifecycle vocabulary (see policy_lifecycle.py) --------
STATUSES = ("candidate", "active", "retired", "rejected")
CONSUMERS = ("judge", "inner_loop", "elicitation")
# Global tier location once migrated into the reserved _policy git repo
# (policy_lifecycle.migrate_global_to_repo writes the marker). Until then the
# original plain-file directory is used, unchanged.
REPO_GLOBAL_REL = "policy/global"
REPO_MARKER_REL = "policy/MIGRATED.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class InvalidPolicyEntry(ValueError):
    """Raised when an entry is missing a field its own entry_type
    requires. Deliberately checked here, before anything touches disk --
    same fail-fast-and-synchronous rule every other manual handoff in
    this package follows (see llm.call_json_validated, review.
    record_review)."""


def _validate_entry(entry: dict[str, Any]) -> None:
    if entry.get("status", "active") not in STATUSES:
        raise InvalidPolicyEntry(f"status must be one of {STATUSES}, got {entry.get('status')!r}")
    bad = [c for c in (entry.get("consumers") or []) if c not in CONSUMERS]
    if bad:
        raise InvalidPolicyEntry(f"consumers must be drawn from {CONSUMERS}, got {bad}")
    entry_type = entry.get("entry_type")
    if entry_type not in _ENTRY_TYPES:
        raise InvalidPolicyEntry(f"entry_type must be one of {sorted(_ENTRY_TYPES)}, got {entry_type!r}")
    if entry.get("scope") not in ("project", "global"):
        raise InvalidPolicyEntry(f"scope must be 'project' or 'global', got {entry.get('scope')!r}")
    if entry_type == "golden_example":
        if not entry.get("acceptance_criterion_id"):
            raise InvalidPolicyEntry("golden_example entries require acceptance_criterion_id")
        if entry.get("human_verdict") is None:
            raise InvalidPolicyEntry("golden_example entries require human_verdict")
    if entry_type == "lesson":
        if not entry.get("statement"):
            raise InvalidPolicyEntry("lesson entries require a non-empty statement")
        if not entry.get("applies_to"):
            raise InvalidPolicyEntry(
                "lesson entries require applies_to (the retrieval filter key) -- "
                "a lesson with no applies_to would never be retrieved for anything"
            )


def build_entry(
    *,
    entry_type: Literal["golden_example", "lesson"],
    scope: Literal["project", "global"] = "project",
    project_id: Optional[str] = None,
    entry_id: Optional[str] = None,
    acceptance_criterion_id: Optional[str] = None,
    criterion_classification: Optional[str] = None,
    artifact_ref: Optional[dict] = None,
    judge_verdict: Optional[dict] = None,
    human_verdict: Optional[dict] = None,
    agreement: Optional[str] = None,
    applies_to: Optional[dict] = None,
    statement: Optional[str] = None,
    derived_from: Optional[list[str]] = None,
    supersedes: Optional[str] = None,
    # --- Gate 2 lifecycle fields (all optional; legacy callers unchanged) ---
    status: str = "active",
    rule: Optional[str] = None,
    when: Optional[str] = None,
    consumers: Optional[list[str]] = None,
    evidence_runs: Optional[list[str]] = None,
    expires_at: Optional[str] = None,
    gate_id: Optional[str] = None,
    locked: bool = False,
    domain: Optional[str] = None,
    origin: str = "human",
) -> dict[str, Any]:
    """Builds and validates one policy entry dict -- doesn't write it;
    see write_entry. Every field beyond entry_type/scope is optional at
    this level (so build_entry can't by itself guess what a caller
    meant), but _validate_entry enforces what each entry_type actually
    needs before write_entry ever touches disk."""
    entry = {
        "entry_id": entry_id or f"policy-{uuid4().hex[:10]}",
        "entry_type": entry_type,
        "scope": scope,
        "project_id": project_id,
        "acceptance_criterion_id": acceptance_criterion_id,
        "criterion_classification": criterion_classification,
        "artifact_ref": artifact_ref,
        "judge_verdict": judge_verdict,
        "human_verdict": human_verdict,
        "agreement": agreement,
        "applies_to": applies_to,
        "statement": statement,
        "derived_from": derived_from or [],
        "supersedes": supersedes,
        "created_at": _now(),
        # Gate 2. `status` gates retrieval (only "active" reaches a judge);
        # `rule`/`when` split a lesson into what to do and when it applies;
        # `consumers` says which stage may read it; `evidence_runs` names the
        # runs/audits/reviews that justify it; `gate_id` is the benefit-gate
        # decision that admitted it; the counters record whether judges that
        # saw it later agreed with humans.
        "status": status,
        "rule": rule,
        "when": when,
        "consumers": consumers or ["judge"],
        "evidence_runs": evidence_runs or [],
        "expires_at": expires_at,
        "gate_id": gate_id,
        "agreed_count": 0,
        "disagreed_count": 0,
        "uses": 0,
        "locked": bool(locked),
        "domain": domain,
        "origin": origin,  # human | seed | dream -- retrieval weights "dream" (learned) below curated
        "history": [{"at": _now(), "event": "created", "status": status}],
    }
    _validate_entry(entry)
    return entry


def repo_backed(base_dir: Path) -> bool:
    """True once the global tier lives in the _policy git repo."""
    return (policy_repo.workspace(base_dir) / git_ops.OUTER_LOOP_DIR / REPO_MARKER_REL).is_file()


def _global_dir(base_dir: Path) -> Path:
    if repo_backed(base_dir):
        return policy_repo.workspace(base_dir) / git_ops.OUTER_LOOP_DIR / REPO_GLOBAL_REL
    return Path(base_dir) / "evaluation_policy" / "global"


def _project_dir(base_dir: Path, project_id: str) -> Path:
    return Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / POLICY_SUBDIR


def write_entry(base_dir: Path, entry: dict[str, Any], *, artifact_file: Optional[Path] = None) -> Path:
    """Writes one already-built entry (see build_entry) to its scope's
    home. Project-scoped entries are git-committed (write_and_commit_
    outer_loop_files); global entries are a plain file write -- see
    module docstring for why the two tiers differ here.

    artifact_file, when given, is a real file on disk (screenshot, clip,
    floor-plan render, whatever the domain's qualitative criteria need)
    -- read as bytes and written alongside the entry JSON, under this
    entry's own <entry_id>/ subdirectory (both scopes -- namespaced per
    entry_id specifically so two different global entries attaching,
    say, both a "before.png" never collide on one flat global/
    before.png; this doesn't change the existing flat global/<entry_id>.
    json layout list_entries's glob already depends on, since a
    subdirectory doesn't match that glob). entry["artifact_ref"] is
    mutated in place to record a resolvable pointer to it (project
    scope: {"stored_file": "<entry_id>/<basename>"}, relative to this
    project's evaluation_policy/ dir, read back via read_worktree_file;
    global scope: {"stored_path": "<entry_id>/<basename>"}, relative to
    evaluation_policy/global/, read back via the dedicated
    policy_read_artifact tool since global artifacts live outside any
    project's workspace) before the entry JSON itself is written, so the
    pointer is always already in the JSON that lands on disk -- never a
    separate, possibly-inconsistent follow-up write. Refuses (ValueError)
    a file over ARTIFACT_MAX_BYTES (OUTER_LOOP_ARTIFACT_MAX_BYTES), same
    guard references.add_reference applies to its own file_path."""
    artifact_bytes: Optional[bytes] = None
    artifact_basename: Optional[str] = None
    if artifact_file is not None:
        artifact_file = Path(artifact_file)
        if not artifact_file.is_file():
            raise FileNotFoundError(f"no such file: {artifact_file}")
        artifact_bytes = artifact_file.read_bytes()
        if len(artifact_bytes) > ARTIFACT_MAX_BYTES:
            raise InvalidPolicyEntry(
                f"artifact file {artifact_file.name!r} is {len(artifact_bytes)} bytes, over the "
                f"{ARTIFACT_MAX_BYTES}-byte ARTIFACT_MAX_BYTES limit (OUTER_LOOP_ARTIFACT_MAX_BYTES)"
            )
        artifact_basename = artifact_file.name

    _validate_entry(entry)
    base_dir = Path(base_dir)
    entry_id = entry["entry_id"]
    if entry["scope"] == "global" and repo_backed(base_dir):
        # Global tier in git: one commit per write, artifact beside the entry.
        files: dict[str, Any] = {}
        if artifact_bytes is not None:
            files[f"{REPO_GLOBAL_REL}/{entry_id}/{artifact_basename}"] = artifact_bytes
            entry["artifact_ref"] = {**(entry.get("artifact_ref") or {}), "stored_path": f"{entry_id}/{artifact_basename}"}
        files[f"{REPO_GLOBAL_REL}/{entry_id}.json"] = git_ops.dump_json(entry)
        policy_repo.write(base_dir, files, f"policy: global entry {entry_id} ({entry['entry_type']}, {entry.get('status', 'active')})")
        return _global_dir(base_dir) / f"{entry_id}.json"
    if entry["scope"] == "global":
        target_dir = _global_dir(base_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        if artifact_bytes is not None:
            artifact_subdir = target_dir / entry_id
            artifact_subdir.mkdir(parents=True, exist_ok=True)
            (artifact_subdir / artifact_basename).write_bytes(artifact_bytes)
            entry["artifact_ref"] = {
                **(entry.get("artifact_ref") or {}),
                "stored_path": f"{entry_id}/{artifact_basename}",
            }
        target = target_dir / f"{entry_id}.json"
        target.write_text(git_ops.dump_json(entry))
        return target

    project_id = entry.get("project_id")
    if not project_id:
        raise InvalidPolicyEntry("project-scoped entries require project_id")
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    write_files: dict[str, Any] = {}
    if artifact_bytes is not None:
        write_files[f"{POLICY_SUBDIR}/{entry_id}/{artifact_basename}"] = artifact_bytes
        entry["artifact_ref"] = {
            **(entry.get("artifact_ref") or {}),
            "stored_file": f"{entry_id}/{artifact_basename}",
        }
    # entry JSON is written last (into the same commit) so it already
    # carries the artifact_ref pointer set just above.
    write_files[f"{POLICY_SUBDIR}/{entry_id}.json"] = git_ops.dump_json(entry)
    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        write_files,
        message=f"outer-loop: evaluation-policy entry {entry_id} ({entry['entry_type']})",
    )
    return _project_dir(base_dir, project_id) / f"{entry_id}.json"


def list_entries(base_dir: Path, project_id: Optional[str] = None, *, scope: Optional[str] = None) -> list[dict[str, Any]]:
    """Every entry on file -- project-scoped for `project_id` (if given),
    plus global ones, unless `scope` narrows it to just "project" or just
    "global". Omitting project_id with scope!="global" returns only
    whatever global entries exist (there's no project to look under)."""
    base_dir = Path(base_dir)
    entries: list[dict[str, Any]] = []
    if scope in (None, "project") and project_id:
        pdir = _project_dir(base_dir, project_id)
        if pdir.exists():
            entries.extend(json.loads(p.read_text()) for p in sorted(pdir.glob("*.json")))
    if scope in (None, "global"):
        gdir = _global_dir(base_dir)
        if gdir.exists():
            entries.extend(json.loads(p.read_text()) for p in sorted(gdir.glob("*.json")))
    return entries


def _matches(entry: dict[str, Any], *, acceptance_criterion_id: Optional[str], classification: Optional[str]) -> bool:
    """One entry's own match rule against a retrieval request -- see
    retrieve_policy. A golden_example matches on an exact
    acceptance_criterion_id match only (it's about one specific
    criterion). A lesson matches via its applies_to filter: if
    applies_to lists acceptance_criterion_id values, the request's id
    must be among them; if it lists classification values, the
    request's classification must be among them. A lesson with only one
    of those two applies_to keys is filtered on that key alone; a lesson
    with neither key would have failed build_entry's validation already
    (applies_to is required and must be non-empty), so that case can't
    reach here."""
    if entry["entry_type"] == "golden_example":
        return acceptance_criterion_id is not None and entry.get("acceptance_criterion_id") == acceptance_criterion_id

    applies_to = entry.get("applies_to") or {}
    crit_filter = applies_to.get("acceptance_criterion_id")
    class_filter = applies_to.get("classification")
    if crit_filter and acceptance_criterion_id is not None and acceptance_criterion_id in crit_filter:
        return True
    if class_filter and classification is not None and classification in class_filter:
        return True
    return False


def retrieve_policy(
    base_dir: Path,
    project_id: str,
    *,
    acceptance_criterion_id: Optional[str] = None,
    classification: Optional[str] = None,
) -> list[dict[str, Any]]:
    """THE scoped retrieval function -- the one call both a real audit
    prompt and golden_runner.py's replay should use, so testing
    retrieval against a frozen golden set is representative of what a
    real audit actually sees. Returns only entries matching this one
    criterion's id and/or classification (see _matches) -- never the
    full project+global policy, which is the whole point: a judge
    grading one criterion should see examples relevant to that
    criterion, not every example on file diluting the one that
    matters (see the evaluation-policy-loop diagram's own "retrieve:
    relevant policy (per-criterion, not a full dump)" label)."""
    if acceptance_criterion_id is None and classification is None:
        raise ValueError("retrieve_policy needs at least one of acceptance_criterion_id/classification")
    candidates = list_entries(base_dir, project_id)
    return [
        e for e in candidates
        # Gate 2: only active entries ever reach a judge; entries written
        # before the status field existed have no status and count as active.
        if e.get("status", "active") == "active"
        and _matches(e, acceptance_criterion_id=acceptance_criterion_id, classification=classification)
    ]


def promote_entry(base_dir: Path, project_id: str, entry_id: str) -> dict[str, Any]:
    """Copies one project-scoped entry to global scope -- a new
    entry_id, scope="global", project_id cleared (a global entry isn't
    about any one project anymore), promoted_from recording where it
    came from. Never automatic -- always a separate, deliberate call,
    same as golden.py's own project -> package promotion is described
    (still unbuilt there; built here). The original project-level entry
    is untouched -- it stays valid for that project either way, same
    "doesn't have to be promoted to be useful" principle.

    If the source entry carries an artifact (artifact_ref["stored_file"],
    set by write_entry's own artifact_file param), the underlying file's
    bytes are read from the project's evaluation_policy/ dir and handed
    to write_entry as its own artifact_file -- not just copying the old
    artifact_ref dict forward, which would otherwise still point at the
    OLD entry_id's project-scoped path after scope has already flipped
    to "global" (a dangling reference, silently unreadable by either
    read_worktree_file or policy_read_artifact). write_entry's artifact_
    file re-namespaces it under the NEW entry_id, so the promoted copy's
    artifact_ref always resolves."""
    base_dir = Path(base_dir)
    entries = list_entries(base_dir, project_id, scope="project")
    source = next((e for e in entries if e["entry_id"] == entry_id), None)
    if source is None:
        raise FileNotFoundError(f"no project-scoped entry {entry_id!r} on file for {project_id}")

    promoted = dict(source)
    promoted["entry_id"] = f"policy-{uuid4().hex[:10]}"
    promoted["scope"] = "global"
    promoted["project_id"] = None
    promoted["promoted_from"] = {"project_id": project_id, "entry_id": entry_id}
    promoted["created_at"] = _now()

    artifact_file: Optional[Path] = None
    source_stored_file = (source.get("artifact_ref") or {}).get("stored_file")
    if source_stored_file:
        candidate = _project_dir(base_dir, project_id) / source_stored_file
        if candidate.is_file():
            artifact_file = candidate
        # else: stored_file points at something that no longer exists on
        # disk -- fall through and promote without it rather than fail
        # the whole promotion over a missing artifact.
        promoted["artifact_ref"] = None  # write_entry re-sets this from
                                          # scratch when artifact_file is
                                          # given; clear the stale
                                          # project-scoped pointer either
                                          # way so a missing-file case
                                          # above doesn't leave a
                                          # dangling reference behind.

    _validate_entry(promoted)
    write_entry(base_dir, promoted, artifact_file=artifact_file)
    return promoted
