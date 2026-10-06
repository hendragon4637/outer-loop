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

from . import git_ops

POLICY_SUBDIR = "evaluation_policy"
_ENTRY_TYPES = frozenset({"golden_example", "lesson"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class InvalidPolicyEntry(ValueError):
    """Raised when an entry is missing a field its own entry_type
    requires. Deliberately checked here, before anything touches disk --
    same fail-fast-and-synchronous rule every other manual handoff in
    this package follows (see llm.call_json_validated, review.
    record_review)."""


def _validate_entry(entry: dict[str, Any]) -> None:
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
    }
    _validate_entry(entry)
    return entry


def _global_dir(base_dir: Path) -> Path:
    return Path(base_dir) / "evaluation_policy" / "global"


def _project_dir(base_dir: Path, project_id: str) -> Path:
    return Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / POLICY_SUBDIR


def write_entry(base_dir: Path, entry: dict[str, Any]) -> Path:
    """Writes one already-built entry (see build_entry) to its scope's
    home. Project-scoped entries are git-committed (write_and_commit_
    outer_loop_files); global entries are a plain file write -- see
    module docstring for why the two tiers differ here."""
    _validate_entry(entry)
    base_dir = Path(base_dir)
    entry_id = entry["entry_id"]
    if entry["scope"] == "global":
        target_dir = _global_dir(base_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{entry_id}.json"
        target.write_text(git_ops.dump_json(entry))
        return target

    project_id = entry.get("project_id")
    if not project_id:
        raise InvalidPolicyEntry("project-scoped entries require project_id")
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {f"{POLICY_SUBDIR}/{entry_id}.json": git_ops.dump_json(entry)},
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
        if _matches(e, acceptance_criterion_id=acceptance_criterion_id, classification=classification)
    ]


def promote_entry(base_dir: Path, project_id: str, entry_id: str) -> dict[str, Any]:
    """Copies one project-scoped entry to global scope -- a new
    entry_id, scope="global", project_id cleared (a global entry isn't
    about any one project anymore), promoted_from recording where it
    came from. Never automatic -- always a separate, deliberate call,
    same as golden.py's own project -> package promotion is described
    (still unbuilt there; built here). The original project-level entry
    is untouched -- it stays valid for that project either way, same
    "doesn't have to be promoted to be useful" principle."""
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
    _validate_entry(promoted)
    write_entry(base_dir, promoted)
    return promoted
