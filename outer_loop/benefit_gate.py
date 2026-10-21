"""
The benefit gate (Level 7 plan, Gate 2 item 3): a lesson is accepted only
when it measurably helps, never on the model's say-so.

    "Run the goldens with and without the proposed lesson against a frozen
     baseline. Accept only if the target failure is fixed and the selection
     split does not regress."

How, given that the judge is a Desktop session outer_loop cannot call
(see judge_replay): the gate is two replays that differ in exactly one
thing -- the policy snapshot.

    prepare   freeze two snapshots (store without / with the candidates),
              create a replay for each over the SAME tasks, prompt version
              and trials; record a pending gate.
    ...       the Desktop judge grades both replays (one session per task).
    decide    join the two replays' consensus verdicts per (case, criterion),
              diff them with calibration_diff, and accept only if there is
              no per-criterion regression, at least one fix (and every
              named target fixed), kappa does not fall and the unknown rate
              does not rise.
    apply     accepted candidates become ``active`` (gate_id recorded);
              rejected ones become ``rejected`` and are remembered so the
              same rule is not proposed again.

Split discipline: gating happens on ``select``. The ``test`` split is touched
only by ``prepare(split="test", after_gate=<accepted select gate>)`` -- the
"final accept" -- and never by policy retrieval. A test gate does not append
a Gate 1 hold-out round.

Global promotion needs evidence from at least two projects and an accepted
gate in each (``promote_global``).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from . import calibration_diff, flags, git_ops, golden_labels, judge_metrics, judge_replay, policy as policy_mod, policy_lifecycle as lc

GATE_DIR = "benefit_gates"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ws(base_dir: Path, project_id: str) -> Path:
    ws = Path(base_dir) / "workspace" / project_id
    if not ws.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    return ws


def _gpath(ws: Path, gate_id: str) -> Path:
    return ws / git_ops.OUTER_LOOP_DIR / GATE_DIR / f"{gate_id}.json"


def load(base_dir: Path, project_id: str, gate_id: str) -> dict[str, Any]:
    p = _gpath(_ws(base_dir, project_id), gate_id)
    if not p.is_file():
        raise FileNotFoundError(f"no benefit gate {gate_id!r} in {project_id}")
    return json.loads(p.read_text())


def _save(base_dir: Path, project_id: str, rec: dict[str, Any], message: str) -> None:
    git_ops.write_and_commit_outer_loop_files(_ws(base_dir, project_id), {f"{GATE_DIR}/{rec['gate_id']}.json": git_ops.dump_json(rec)}, message=message)


def list_gates(base_dir: Path, project_id: str) -> list[dict[str, Any]]:
    d = _ws(base_dir, project_id) / git_ops.OUTER_LOOP_DIR / GATE_DIR
    return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))] if d.is_dir() else []


def prepare(
    base_dir: Path, project_id: str, candidate_ids: Iterable[str], *, root: Optional[Path] = None, split: str = "select", scope: str = "audit",
    trials: int = 3, judge_prompt_version: Optional[str] = None, targets: Optional[list[tuple[str, str]]] = None, after_gate: Optional[str] = None,
    only_trusted: bool = False, gate_id: Optional[str] = None,
) -> dict[str, Any]:
    """Create the two replays (without / with the candidates). ``root`` is the
    dream-branch worktree the candidates live in (None = they are candidate
    entries on master). ``targets`` are (case_id, criterion_id) pairs the
    lesson is meant to fix."""
    base_dir = Path(base_dir)
    cands = list(candidate_ids)
    if not cands:
        raise ValueError("no candidate ids")
    if split == "train":
        raise ValueError("the benefit gate never gates on the train split (lessons are derived from it)")
    if split == "test":
        prior = load(base_dir, project_id, after_gate) if after_gate else None
        if not prior or prior.get("decision", {}).get("accepted") is not True or prior["split"] != "select" or set(prior["candidates"]) != set(cands):
            raise ValueError("the test split is touched only for the final accept of candidates that already passed on `select` (after_gate=<that gate id>)")
    base_snap = lc.snapshot(base_dir, project_id, root=root, exclude_ids=cands)
    cand_snap = lc.snapshot(base_dir, project_id, root=root, include_candidate_ids=cands)
    if base_snap == cand_snap:
        raise ValueError("candidates change nothing a judge would see (wrong dimension, domain, consumer or leakage-filtered) -- nothing to gate")
    gid = gate_id or f"gate-{uuid.uuid4().hex[:8]}"
    common = dict(scope=scope, split=split, trials=trials, judge_prompt_version=judge_prompt_version, only_trusted=only_trusted)
    r_base = judge_replay.prepare(base_dir, project_id, policy_snapshot=base_snap, replay_id=f"{gid}-base", **common)
    r_cand = judge_replay.prepare(base_dir, project_id, policy_snapshot=cand_snap, replay_id=f"{gid}-cand", **common)
    rec = {
        "gate_id": gid, "created_at": _now(), "project_id": project_id, "split": split, "scope": scope, "trials": trials,
        "candidates": cands, "targets": [list(t) for t in (targets or [])], "after_gate": after_gate,
        "base": {"replay_id": f"{gid}-base", "snapshot": base_snap}, "cand": {"replay_id": f"{gid}-cand", "snapshot": cand_snap},
        "judge_prompt": r_base["judge_prompt"], "tasks_per_replay": r_base["tasks"], "status": "pending", "decision": None,
    }
    _save(base_dir, project_id, rec, f"outer-loop: benefit gate {gid} prepared ({len(cands)} candidate(s), {split})")
    return rec


def _items(base_dir: Path, project_id: str, replay_id: str) -> tuple[dict[str, Any], dict[tuple[str, str], dict[str, Any]]]:
    header, tasks, results = judge_replay._load(_ws(base_dir, project_id), replay_id)
    if len(results) < len(tasks):
        raise ValueError(f"replay {replay_id} is incomplete ({len(results)}/{len(tasks)} graded)")
    cases = golden_labels.load_cases(base_dir, project_id, header["scope"])
    items: dict[tuple[str, str], dict[str, Any]] = {}
    for t in tasks:
        e = next(x for x in cases[t["case_id"]]["golden_evaluation_result"] if x["acceptance_criterion_id"] == t["criterion_id"])
        ref = e.get("reference_verdict") if e.get("reference_verdict") is not None else e.get("pass")
        it = items.setdefault((t["case_id"], t["criterion_id"]), {"human": bool(ref), "dimension": t["dimension"], "verdicts": []})
        it["verdicts"].append(results[t["task_id"]]["verdict"])
    for it in items.values():
        it["judge"] = judge_replay._consensus(it["verdicts"])
    return header, items


def _report(items: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    """A golden_runner.score_cases-shaped report so calibration_diff applies."""
    cases: dict[str, list[dict[str, Any]]] = {}
    for (cid, crit), it in sorted(items.items()):
        j = it["judge"]
        cases.setdefault(cid, []).append({
            "acceptance_criterion_id": crit, "golden_pass": it["human"],
            "candidate_pass": None if j == "unknown" else (j == "pass"), "candidate_verdict": j,
            "verdict_agree": j == ("pass" if it["human"] else "fail"),  # unknown is a miss
        })
    pairs = [(it["human"], it["judge"]) for it in items.values()]
    return {
        "cases": [{"case_id": c, "per_criterion": pc} for c, pc in cases.items()],
        "kappa": judge_metrics.kappa(pairs, with_ci=False)["kappa"], "pairs": pairs,
    }


def decide(base_dir: Path, project_id: str, gate_id: str, *, min_fixed: int = 1) -> dict[str, Any]:
    """Compare the two replays and record the decision (does not change any
    entry -- see apply). Accept iff every rule holds; every failed rule is
    named in ``reasons``."""
    base_dir = Path(base_dir)
    rec = load(base_dir, project_id, gate_id)
    _, base_items = _items(base_dir, project_id, rec["base"]["replay_id"])
    _, cand_items = _items(base_dir, project_id, rec["cand"]["replay_id"])
    rb, rc = _report(base_items), _report(cand_items)
    diff = calibration_diff.compute_calibration_diff(rb, rc)
    reasons: list[str] = []
    if diff["regressed"]:
        reasons.append("REGRESSION: " + ", ".join(f"{r['case_id']}/{r['acceptance_criterion_id']}" for r in diff["regressed"]))
    if len(diff["fixed"]) < min_fixed:
        reasons.append(f"NO_FIX: fixed {len(diff['fixed'])} criteria, need >= {min_fixed}")
    fixed_keys = {(f["case_id"], f["acceptance_criterion_id"]) for f in diff["fixed"]}
    if flags.enabled("OUTER_LOOP_L7_GATE1_BOUNDS"):
        # Level 7 review C7: an item the baseline judge answered inconsistently
        # across its own trials can "flip" with no lesson at all. Only items the
        # baseline got wrong *every time* count as evidence the lesson helped.
        stable = {k for k in fixed_keys if k in base_items and len(set(base_items[k]["verdicts"])) == 1}
        noisy = sorted("/".join(k) for k in fixed_keys - stable)
        if len(stable) < min_fixed:
            reasons.append(f"NOISE_FLOOR: only {len(stable)} stably-wrong item(s) fixed (need >= {min_fixed}); {len(noisy)} flipped item(s) were already inconsistent in the baseline: {', '.join(noisy[:5])}")
    missing_targets = [t for t in rec["targets"] if tuple(t) not in fixed_keys]
    if missing_targets:
        reasons.append("TARGET_NOT_FIXED: " + ", ".join("/".join(t) for t in missing_targets))
    if diff["missing"] or diff["new"]:
        reasons.append("REPLAYS_DIFFER: the two replays did not cover the same criteria")
    kb, kc = rb["kappa"], rc["kappa"]
    if kc is not None and kb is not None and kc < kb:
        reasons.append(f"KAPPA_DROP: {kc:.3f} < {kb:.3f}")
    unk = lambda items: sum(1 for i in items.values() if i["judge"] == "unknown") / max(1, len(items))  # noqa: E731
    if unk(cand_items) > unk(base_items):
        reasons.append(f"UNKNOWN_UP: {unk(cand_items):.2f} > {unk(base_items):.2f}")
    # flakiness: per-trial accuracy must not fall (consensus can hide a lesson that destabilises the judge)
    def trial_acc(items):  # noqa: E306
        ok = n = 0
        for it in items.values():
            want = "pass" if it["human"] else "fail"
            ok += sum(v == want for v in it["verdicts"])
            n += len(it["verdicts"])
        return ok / max(1, n)
    ta_b, ta_c = trial_acc(base_items), trial_acc(cand_items)
    if ta_c < ta_b:
        reasons.append(f"TRIAL_ACCURACY_DROP: {ta_c:.3f} < {ta_b:.3f}")
    decision = {
        "at": _now(), "accepted": not reasons, "reasons": reasons, "fixed": len(diff["fixed"]), "regressed": len(diff["regressed"]),
        "unchanged": len(diff["unchanged"]), "kappa_base": kb, "kappa_cand": kc, "trial_accuracy_base": round(ta_b, 4), "trial_accuracy_cand": round(ta_c, 4),
        "fixed_items": sorted("/".join(k) for k in fixed_keys), "regressed_items": sorted(f"{r['case_id']}/{r['acceptance_criterion_id']}" for r in diff["regressed"]),
    }
    rec["decision"], rec["status"] = decision, "accepted" if decision["accepted"] else "rejected"
    _save(base_dir, project_id, rec, f"outer-loop: benefit gate {gate_id} {rec['status']}")
    return decision


def apply(base_dir: Path, project_id: str, gate_id: str, *, require_final: bool = False) -> dict[str, Any]:
    """Act on a decided gate: accepted -> candidates active (gate_id recorded);
    rejected -> candidates rejected and the rules remembered. Candidates must
    already be entries on master (a dream's finalize merges the branch first).
    ``require_final`` refuses to activate on a ``select`` gate: the final
    accept must come from a passing ``test`` gate."""
    base_dir = Path(base_dir)
    rec = load(base_dir, project_id, gate_id)
    if rec["decision"] is None:
        raise ValueError(f"gate {gate_id} has no decision yet -- run decide after both replays are graded")
    if rec.get("applied"):
        return {"gate_id": gate_id, "applied": False, "reason": "already applied"}
    if require_final and rec["split"] != "test" and rec["decision"]["accepted"]:
        return {"gate_id": gate_id, "applied": False, "reason": "select gate passed; run the final accept on the test split first"}
    changed = []
    for eid in rec["candidates"]:
        e = lc.find(base_dir, project_id, eid)
        if e["status"] != "candidate":
            continue
        if rec["decision"]["accepted"]:
            changed.append(lc.transition(base_dir, project_id, eid, "active", actor="gate", gate_id=gate_id, reason="benefit gate accepted"))
        else:
            changed.append(lc.transition(base_dir, project_id, eid, "rejected", actor="gate", gate_id=gate_id, reason="; ".join(rec["decision"]["reasons"])[:300]))
            lc.remember_rejection(base_dir, project_id, e.get("rule") or e.get("statement") or "", "; ".join(rec["decision"]["reasons"])[:300])
    rec["applied"] = True
    _save(base_dir, project_id, rec, f"outer-loop: benefit gate {gate_id} applied ({len(changed)} entries)")
    return {"gate_id": gate_id, "applied": True, "status": rec["status"], "entries": [{"entry_id": e["entry_id"], "status": e["status"]} for e in changed]}


# ---------------------------------------------------------------------------
# global promotion
# ---------------------------------------------------------------------------

def promote_global(base_dir: Path, entry_id: str, evidence: list[tuple[str, str]]) -> dict[str, Any]:
    """Promote a project lesson to the global tier. ``evidence`` is a list of
    (project_id, gate_id): the lesson must have an accepted gate in at least
    two distinct projects (each gate must list the entry or an entry with the
    same rule), and must carry a domain. Writes an *active* global copy with
    ``gate_id`` = the joined gate ids."""
    base_dir = Path(base_dir)
    projects = {p for p, _ in evidence}
    if len(projects) < 2:
        # A domain's calibration project is the one place a single project's evidence is
        # accepted, and only from a passed final accept on the held-out test split. The
        # promoted copy stays probationary + tighten-only and domain-scoped.
        only = next(iter(projects), None)
        single_ok = (
            flags.enabled("OUTER_LOOP_CALIB_SINGLE_PROJECT_PROMOTE") and len(projects) == 1 and lc.is_calibration(only)
            and all(load(base_dir, pid, gid).get("split") == "test" for pid, gid in evidence)
        )
        if not single_ok:
            raise lc.PolicyViolation("NEEDS_TWO_PROJECTS", "global promotion needs accepted benefit gates in at least two projects (or a passed test-split gate in a calibration project)")
    src: Optional[dict[str, Any]] = None
    rule_h = None
    for pid, gid in evidence:
        g = load(base_dir, pid, gid)
        if not (g.get("decision") or {}).get("accepted"):
            raise lc.PolicyViolation("GATE_NOT_ACCEPTED", f"gate {gid} in {pid} was not accepted")
        ents = [lc.find(base_dir, pid, c) for c in g["candidates"]]
        mine = next((e for e in ents if e["entry_id"] == entry_id), None)
        if src is None:
            if mine is None:
                raise lc.PolicyViolation("GATE_MISSING_ENTRY", f"gate {gid} does not cover {entry_id}")
            src, rule_h = mine, lc.rule_hash(mine["rule"])
        elif not any(lc.rule_hash(e["rule"]) == rule_h for e in ents):
            raise lc.PolicyViolation("GATE_MISSING_ENTRY", f"gate {gid} in {pid} does not cover the same rule")
    assert src is not None
    if not src.get("domain"):
        raise lc.PolicyViolation("GLOBAL_NEEDS_DOMAIN", "set a domain on the lesson before promoting it")
    pid0 = evidence[0][0]
    promoted = policy_mod.promote_entry(base_dir, pid0, entry_id)
    promoted = lc.find(base_dir, None, promoted["entry_id"])
    promoted["status"], promoted["gate_id"] = "active", "+".join(g for _, g in evidence)
    if src.get("probation"):  # a promoted lesson keeps its probation: only a human or a gate graduates it
        promoted["probation"], promoted["tighten_only"] = True, bool(src.get("tighten_only", True))
    lc._hist(promoted, "promoted", projects=sorted(projects), gates=[g for _, g in evidence])
    lc._save(base_dir, promoted, f"policy: promote {entry_id} to global as {promoted['entry_id']}")
    return promoted
