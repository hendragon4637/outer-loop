"""Persistent, idempotent lifecycle step: handed-off run -> gate -> review -> authorized merge.

process_run() is safe to call repeatedly (timer, restart, duplicate event): the gate is
claimed once per (project, run, SHA) in the sqlite ledger, the gate record is stored
durably, and a crash between gate and review is resumed from the stored record.
Low-risk only: protected tier never gets a gate review and waits for an authenticated
independent reviewer. A gate FAIL submits a failing review (run escalates, nothing merges)
and returns a bounded repair request; exhausting the budget escalates to the Principal.
"""
from __future__ import annotations

import json
import os
from contextlib import closing
from pathlib import Path
from typing import Any

from . import acceptance_gate_v1, autonomy_controller_v1 as ctl, autonomy_policy_v1 as pol, graph as graph_mod


# Scope/history violations by the builder end the run: failing review, lock released, counted as a repair.
TERMINAL_CODES = frozenset({"FORBIDDEN_PATH", "PATH_OUT_OF_SCOPE", "FROZEN_FILE_MODIFIED", "POST_VERIFICATION_CHANGE",
                            "HISTORY_REWRITTEN", "SYMLINK_OR_SUBMODULE", "BRANCH_HEAD_MISMATCH", "NO_RUN_BASE", "PATH_ESCAPE"})


def _reject(base, graph, config, v, project, run_id, sha, exc) -> dict[str, Any]:
    import hashlib
    gate = {"passed": False, "results": [], "error": exc.code,
            "gate_sha256": hashlib.sha256(f"reject:{exc.code}:{sha}".encode()).hexdigest()}
    ids = sorted(c["id"] for c in v["task_spec"]["acceptance_criteria"])
    with closing(ctl._db(base)) as conn:
        ctl._claim(conn, (project, run_id, "-", sha), "repair")
    if graph.get_state(config).next == ("await_external_review",):
        graph_mod.resume_external_review(graph, config, _receipt(sha, gate, ids), authenticated_client=pol.GATE_ID)
    return {"status": "REJECTED", "code": exc.code, "reason": exc.message, "sha": sha}


def _store(base: Path, sha: str) -> Path:
    d = base / ".autonomy" / "gates"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d / f"{sha}.json"


def _receipt(sha: str, gate: dict[str, Any], criteria: list[str]) -> dict[str, Any]:
    return {
        "artifact_commit_sha": sha, "reviewer_actor": pol.GATE_ID,
        "reviewer_session_id": "gate-" + gate["gate_sha256"][:16],
        "review_evidence_ref": "gate://" + gate["gate_sha256"],
        "review_kind": "deterministic_gate", "independent_human_or_model_review": False,
        "findings": [{"acceptance_criterion_id": c, "pass": bool(r and r["pass"] and gate["passed"]),
                      "reason": (f"deterministic check rc={r['returncode']} tests_run={r['tests_run']}" if r
                                 else f"gate did not run: {gate.get('error', 'unknown')}"),
                      "evidence_ref": f"gate://{gate['gate_sha256']}/{c}"}
                     for c in criteria for r in [next((x for x in gate["results"] if x["criterion_id"] == c), None)]],
    }


def process_run(base_dir: str | Path, graph, config: dict[str, Any], signed_policy: dict[str, Any] | None) -> dict[str, Any]:
    if os.environ.get(ctl.FLAG) != "1":
        return {"status": "DISABLED"}
    base = Path(base_dir).resolve(strict=True)
    snap = graph.get_state(config)
    v = snap.values
    project, run_id = v["project_id"], f"run-{v['run_number']}"
    if not snap.next and v.get("outcome") == "escalated" and v.get("precondition_status") == "failed":
        return _repair_after_precondition(base, v, signed_policy, project, run_id)
    if snap.next != ("await_external_review",):
        return {"status": "NOT_AWAITING_REVIEW", "next": list(snap.next)}
    sha = (v.get("submission") or {}).get("commit_sha", "")
    try:
        _, _, paths = ctl.changed_paths(v["worktree_path"], v["run_branch"], sha, v.get("run_base_sha", ""))
        auth = pol.authorize_merge(signed_policy, project_id=project,
                                   manifest_sha256=ctl.manifest_sha256(v["task_spec"]), changed_paths=paths)
    except pol.PolicyDenied as exc:
        if exc.code in TERMINAL_CODES:
            return _reject(base, graph, config, v, project, run_id, sha, exc)
        return {"status": "BLOCKED", "code": exc.code, "reason": exc.message}  # e.g. no/expired policy: run stays paused
    policy = auth["policy"]
    if policy["tier"] != "autonomous_low_risk":
        return {"status": "NEEDS_INDEPENDENT_REVIEW", "tier": policy["tier"]}
    key = (project, run_id, "-", sha)
    stored = _store(base, sha)
    with closing(ctl._db(base)) as conn:
        spent = conn.execute("SELECT COUNT(*) FROM ledger WHERE project_id=? AND ((stage='gate' AND state='FAIL') OR stage='repair')",
                             (project,)).fetchone()[0]
        if spent > policy["budget"]["max_repair_attempts"] and ctl.gate_row(base, project, run_id, sha) is None:
            return {"status": "ESCALATE_PRINCIPAL", "reason": "repair budget exhausted before gating"}  # no more gate runs
        won = ctl._claim(conn, key, "gate")
        if won:
            gate = acceptance_gate_v1.run_gate(v["worktree_path"], sha, policy)
            tmp = stored.with_suffix(".tmp")
            tmp.write_text(json.dumps(gate, sort_keys=True))
            os.replace(tmp, stored)  # atomic: readers never see a partial record
            ctl._finish(conn, key, "gate", "PASS" if gate["passed"] else "FAIL",
                        {"gate_sha256": gate["gate_sha256"], "policy_sha256": auth["policy_sha256"]})
        elif stored.is_file():  # replay / crash recovery: reuse the durable record, never re-grade differently
            gate = json.loads(stored.read_text())
        else:
            return {"status": "DUPLICATE", "ledger_state": "CLAIMED"}
    # Graph CAS: resume only works while paused at await_external_review, so a second call is inert.
    if graph.get_state(config).next == ("await_external_review",):
        graph_mod.resume_external_review(graph, config, _receipt(sha, gate, sorted(policy["criterion_checks"])),
                                         authenticated_client=pol.GATE_ID)
    final = graph.get_state(config).values
    esc = final.get("escalation") or {}
    if gate["passed"] and esc.get("trigger_reason") == "merge_policy_denied":
        return {"status": "BLOCKED", "code": esc["context"]["code"], "reason": esc["context"]["detail"], "sha": sha}
    if gate["passed"]:
        return {"status": "MERGED" if final.get("outcome") == "promoted" else "NOT_MERGED",
                "sha": sha, "gate_sha256": gate["gate_sha256"], "outcome": final.get("outcome"),
                "promoted_commit_sha": final.get("promoted_commit_sha")}
    with closing(ctl._db(base)) as conn:
        fails = conn.execute("SELECT COUNT(*) FROM ledger WHERE project_id=? AND stage='gate' AND state='FAIL'", (project,)).fetchone()[0]
    failed = [r["criterion_id"] for r in gate["results"] if not r["pass"]] or ["suite/frozen-files"]
    if fails <= policy["budget"]["max_repair_attempts"]:
        return {"status": "REPAIR_REQUIRED", "attempt": fails, "failed_criteria": failed, "sha": sha,
                "gate_sha256": gate["gate_sha256"]}
    return {"status": "ESCALATE_PRINCIPAL", "reason": "repair budget exhausted", "failed_criteria": failed}


def _repair_after_precondition(base: Path, v: dict[str, Any], signed: dict[str, Any] | None, project: str, run_id: str) -> dict[str, Any]:
    """The run's own `make test`/install precondition failed, so it never reached review. Count it
    against the same bounded repair budget; one ledger row per run keeps replays idempotent."""
    try:
        policy = pol.load_verified(signed)
        pol.validate_shape(policy)
    except pol.PolicyDenied as exc:
        return {"status": "BLOCKED", "code": exc.code, "reason": exc.message}
    key = (project, run_id, "-", (v.get("submission") or {}).get("commit_sha", "none"))
    with closing(ctl._db(base)) as conn:
        ctl._claim(conn, key, "repair")
        n = conn.execute("SELECT COUNT(*) FROM ledger WHERE project_id=? AND ((stage='gate' AND state='FAIL') OR stage='repair')",
                         (project,)).fetchone()[0]
    reason = v.get("precondition_fail_reason") or "precondition failed"
    if n <= policy["budget"]["max_repair_attempts"]:
        return {"status": "REPAIR_REQUIRED", "attempt": n, "failed_criteria": [], "reason": reason[:300]}
    return {"status": "ESCALATE_PRINCIPAL", "reason": "repair budget exhausted", "last_failure": reason[:300]}
