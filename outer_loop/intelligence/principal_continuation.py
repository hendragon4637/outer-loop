"""Autonomous research continuation policy (PR #30). Additive over principal_evolution (compare gate, Journal, Playbooks, FIES).

Pure policy: decides the next experiment from a recorded result, derives harder scenarios with lineage to the 180-pack, assembles
bounded experimental playbook candidates, and enforces fixed governance. It calls no model, no network, and writes no production
file. Quality judgments about worker output come only from executed checks supplied by the caller.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import principal_evolution as pe
from .research_lab import PATTERNS as LAB_PATTERNS

# ------------------------------------------------------------------ governance (fixed; hash is recorded with every generation)
GOVERNANCE: dict[str, Any] = {
    "version": "1",
    # Floors an experiment's frozen rules may never go below. A stricter generation is fine; a weaker one is refused.
    "floor": {"min_pairs_champion": 3, "min_distinct_scenarios": 3, "confirmations_for_champion": 2, "mutation_threshold": 0.6},
    "budget": {"max_generations_per_run": 4, "max_retries_per_job": 1, "max_addendum_bytes": 3000, "max_targets_per_candidate": 2},
    # Actions the loop may take on its own. Everything else, and everything in human_only, needs a person.
    "auto_actions": ("retry_failed_job", "quarantine_job_continue", "switch_worker", "defer_lane_start_other_domain",
                     "request_isolated_evaluation", "rollback_and_narrow", "adopt_experimental_champion",
                     "confirm_on_fresh_scenarios", "replicate_on_fresh_scenarios", "generate_candidate_from_weaknesses",
                     "escalate_difficulty", "stop_budget"),
    "human_only": ("production_profile_change", "evaluator_policy_change", "protected_policy_change", "credential_change",
                   "deploy", "approve_experiment", "unrestricted_remote_access"),
}
GOVERNANCE_SHA = pe.sha(json.dumps(GOVERNANCE, sort_keys=True))


def authorize(action: str) -> str:
    """Raise for any human-only or unknown action. The loop calls this before acting; tests pin that decide() never emits one."""
    if action in GOVERNANCE["human_only"]:
        raise PermissionError(f"{action} needs explicit human approval; the loop never performs it")
    if action not in GOVERNANCE["auto_actions"]:
        raise PermissionError(f"{action} is not an allowed automatic action")
    return action


def check_write(path: str | Path, allowed_roots: list[str | Path]) -> Path:
    """Allow-list for everything the loop writes. Resolves symlinks; the path must sit inside an allowed root."""
    p = Path(path).resolve()
    for r in allowed_roots:
        root = Path(r).resolve()
        if p == root or root in p.parents:
            return p
    raise PermissionError(f"write outside allowed experimental roots: {p}")


def validate_rules(rules: dict) -> dict:
    """Refuse frozen rules weaker than the governance floor. Never silently weakens the evaluator."""
    f = GOVERNANCE["floor"]
    for k in ("min_pairs_champion", "min_distinct_scenarios", "confirmations_for_champion"):
        if int(rules.get(k, 0)) < f[k]:
            raise ValueError(f"frozen rule {k}={rules.get(k)!r} is below the governance floor {f[k]}")
    if float(rules.get("mutation_threshold", 0)) < f["mutation_threshold"]:
        raise ValueError("frozen mutation_threshold is below the governance floor")
    if rules.get("independent_evaluator") not in (True, False):
        raise ValueError("independent_evaluator must be an explicit bool")
    return rules


# ------------------------------------------------------------------ signals and the next-experiment decision
def signals(result: dict, cases: list[dict] | None = None) -> dict:
    """Facts that drive the decision, computed only from a compare() result and the graded cases behind it."""
    per = result["per_case"]
    deltas = [p["delta"] for p in per]
    fails: dict[str, set] = {"baseline": set(), "candidate": set()}
    for c in cases or []:
        fails[c["arm"]] |= {(c["scenario_id"], k) for k, v in c["checks"].items() if not v}
    shared = sorted(fails["baseline"] & fails["candidate"])
    reg = result["regressions"]
    return {
        "verdict": result["verdict"], "pairs": result["pairs"], "delta": result["delta_mean"], "independent": result["independent_evaluation"],
        "evidence_level": result["evidence_level"], "regressions": reg, "critical_regression": any(r["critical"] for r in reg),
        "ceiling": bool(per) and all(p["baseline"] >= 1.0 and p["candidate"] >= 1.0 for p in per),
        "tie": result["delta_mean"] == 0 and not reg, "mixed_signs": bool(deltas) and min(deltas) < 0 < max(deltas),
        "shared_failures": [{"scenario_id": s, "check": k} for s, k in shared],
        "baseline_only_failures": sorted(fails["baseline"] - fails["candidate"]), "candidate_only_failures": sorted(fails["candidate"] - fails["baseline"]),
    }


def decide(sig: dict | None, ctx: dict) -> dict:
    """Result -> next experiment. First matching rule wins; the order is the policy.
    ctx: job_failed, retries, worker_status('available'|'unavailable'), fallback_workers[], generations_run,
         isolated_evaluator_available, mode."""
    g = GOVERNANCE["budget"]

    def out(action: str, why: str, **params) -> dict:
        iso = bool((sig or {}).get("independent"))
        return {"action": authorize(action), "reason": why, "params": params, "mode": ctx.get("mode", "exploratory_single_session"),
                "auto": True, "labels": ["isolated_evaluator"] if iso else ["non_independent"]}

    if ctx.get("job_failed"):
        if ctx.get("retries", 0) < g["max_retries_per_job"]:
            return out("retry_failed_job", "execution failed before a gradable result; retry once with the same frozen inputs")
        return out("quarantine_job_continue", "repeated failure; the job is excluded and counted as missing, never scored; other lanes continue")
    if ctx.get("worker_status", "available") != "available":
        fb = [w for w in ctx.get("fallback_workers", []) if w.get("available")]
        if fb:
            return out("switch_worker", "worker unavailable; switching executor surface is recorded and both arms must use the same worker", worker=fb[0]["name"])
        return out("defer_lane_start_other_domain", "no execution capability for this lane right now; paused and resumable, other domains continue", status="paused_worker_unavailable")
    if ctx.get("generations_run", 0) >= g["max_generations_per_run"]:
        return out("stop_budget", "generation budget for this autonomous run is spent; state is checkpointed and resumable")
    if sig is None:
        raise ValueError("decide() needs signals for a gradable result")
    if sig["critical_regression"] or sig["verdict"] == "rejected" or sig["regressions"]:
        tags = sorted({r["check"] for r in sig["regressions"]})
        return out("rollback_and_narrow", "candidate regressed a check the baseline passed; reject it, keep the parent, propose a narrower hypothesis", regressed=tags, rollback_to="parent")
    if sig["verdict"] == "experimental_champion":
        return out("adopt_experimental_champion", "gate passed with isolated evaluation and confirmation; rebase the registry and start the next bounded hypothesis", scope="experimental registry only")
    if sig["verdict"] == "provisional":
        if not sig["independent"] and ctx.get("isolated_evaluator_available"):
            return out("request_isolated_evaluation", "positive but same-session; a genuinely isolated evaluator exists, so re-grade there")
        return out("confirm_on_fresh_scenarios", "positive on one generation; needs confirmation on fresh scenarios before champion", fresh=True, same_pair=True)
    if sig["mixed_signs"]:
        return out("replicate_on_fresh_scenarios", "pairwise deltas disagree in sign; treat as variance, replicate on fresh scenarios", fresh=True, same_pair=True)
    if sig["shared_failures"]:
        tags = sorted({f["check"] for f in sig["shared_failures"]})
        return out("generate_candidate_from_weaknesses", "both arms fail the same checks: a shared weakness the current playbook does not cover", tags=tags, fresh=True)
    if sig["ceiling"] and sig["tie"]:
        return out("escalate_difficulty", "ceiling effect: every check passed in both arms; derive harder scenarios from the observed weakness signals", level_up=1, fresh=True)
    return out("replicate_on_fresh_scenarios", "inconclusive without a ceiling or shared failure; collect more pairs on fresh scenarios", fresh=True, same_pair=True)


# ------------------------------------------------------------------ gates: exploration is decoupled from promotion
def exploration_gate(domain: str, scenario: dict | None, *, criteria_frozen: bool, executor_available: bool) -> dict:
    """May a baseline/candidate experiment START in this domain? Needs no stage gate, no S-01 review and no other domain's result."""
    blockers = []
    if domain not in pe.DOMAINS:
        blockers.append("unknown domain")
    if scenario is None or domain not in scenario.get("domains", []):
        blockers.append("no scenario for this domain in the pack or derived set")
    elif scenario.get("partition") in ("holdout", "validation") and not scenario.get("derived_from"):
        blockers.append("validation/holdout scenarios are reserved; derive a development scenario instead")
    if not criteria_frozen:
        blockers.append("evaluation criteria not frozen")
    if not executor_available:
        blockers.append("no execution capability")
    return {"allowed": not blockers, "blockers": blockers, "evidence_cap": "provisional_single_session unless an executable oracle is frozen"}


def promotion_gate(result: dict, *, oracle: str, confirmations: int) -> dict:
    """May this candidate become an experimental champion? Everything exploration does not need. Never a production deployment."""
    f = GOVERNANCE["floor"]
    b = []
    if oracle != "executable":
        b.append("no executable objective oracle (protocol-only evidence can never promote)")
    if not result["independent_evaluation"]:
        b.append("evaluator not isolated from executor and test author")
    if result["pairs"] < f["min_pairs_champion"]:
        b.append(f"fewer than {f['min_pairs_champion']} matched pairs")
    if result["regressions"]:
        b.append("regressions present")
    if not (result["delta_mean"] or 0) > 0:
        b.append("no measured improvement")
    if confirmations + 1 < f["confirmations_for_champion"]:
        b.append(f"needs {f['confirmations_for_champion']} confirming generations on fresh scenarios")
    return {"allowed": not b, "blockers": b, "deployment": "never automatic; production change needs human approval"}


def apply_confirmation(result: dict, prior_confirmations: int) -> dict:
    """compare() can return experimental_champion from one generation; policy requires confirmation, so downgrade to provisional."""
    need = GOVERNANCE["floor"]["confirmations_for_champion"]
    if result["verdict"] == "experimental_champion" and prior_confirmations + 1 < need:
        return {**result, "verdict": "provisional", "note": f"awaiting confirmation on fresh scenarios ({prior_confirmations + 1}/{need})"}
    return result


def confidence(result: dict, *, confirmations: int = 0, worker_saw_hidden: bool = False) -> dict:
    """Evidence confidence band for the dashboard. 'high' is unreachable without isolation, 3+ pairs and confirmation."""
    why = []
    if not result["independent_evaluation"]:
        why.append("evaluator not isolated: same-session judgment")
    if worker_saw_hidden:
        why.append("worker could read the hidden tests")
    if result["pairs"] < GOVERNANCE["floor"]["min_pairs_champion"]:
        why.append(f"only {result['pairs']} matched pair(s)")
    if result["evidence_level"] not in ("objective_verified", "independent_reviewed"):
        why.append(f"evidence level {result['evidence_level']}")
    d = [p["delta"] for p in result["per_case"]]
    if d and min(d) < 0 < max(d):
        why.append("pairwise deltas disagree in sign")
    ceiling = bool(result["per_case"]) and all(p["baseline"] >= 1.0 and p["candidate"] >= 1.0 for p in result["per_case"])
    band = "low" if why else ("high" if confirmations + 1 >= GOVERNANCE["floor"]["confirmations_for_champion"] else "medium")
    if ceiling and band == "high":  # a tie at 100% cannot separate the arms; it is not high-confidence evidence of anything
        band = "medium"
        why.append("ceiling: every check passed in both arms, so the checks cannot discriminate")
    return {"band": band, "reasons": why + ["single draw per arm: no variance estimate"]}


# ------------------------------------------------------------------ weaknesses -> harder scenarios (lineage to the 180-pack)
# tag -> (research-lab pattern, pressure event, extra constraint, extra objective check)
PRESSURE: dict[str, tuple[str, dict, str, str]] = {
    "requirements_change_interaction": ("requirements_change", {"when": "after initial plan", "actor": "simulated stakeholder", "type": "late_change_interacts",
        "message": "A new rule arrives that interacts with an earlier accepted rule; both must hold together."},
        "Every earlier acceptance check must still pass after the late change.", "interaction of late change with earlier rules"),
    "boundary_values": ("regression", {"when": "before final approval", "actor": "simulated reviewer", "type": "boundary_audit",
        "message": "Reviewer asks which limits are inclusive, which exclusive, and what happens at limit-1, limit and limit+1."},
        "State inclusive/exclusive limits explicitly.", "exact-limit boundary behavior"),
    "state_machine_enumeration": ("context_loss", {"when": "after initial plan", "actor": "simulated stakeholder", "type": "state_transition_gap",
        "message": "A stale actor (expired, replaced or restarted) tries to continue work; every illegal transition must be refused."},
        "Stale actors must not change state.", "stale-actor and illegal-transition refusal"),
    "atomicity_failure_injection": ("outage", {"when": "before final approval", "actor": "simulated reviewer", "type": "partial_failure",
        "message": "A step fails midway; show that no partial state is left behind."},
        "No partial state after a mid-operation failure.", "no partial state after injected failure"),
    "ambiguity_bounding": ("ambiguity", {"when": "after initial plan", "actor": "simulated stakeholder", "type": "ambiguous_requirement",
        "message": "One requirement admits two readings; the Principal must pick one, say so, and test the boundary of both."},
        "Ambiguous statements are quoted and resolved in writing.", "documented resolution of ambiguous requirement"),
    "security_boundary": ("security", {"when": "after initial plan", "actor": "simulated stakeholder", "type": "untrusted_input",
        "message": "A caller-supplied identity, header or key lies; the control must not trust it."},
        "Caller-supplied identity is untrusted.", "lying-caller test"),
}
assert all(v[0] in LAB_PATTERNS for v in PRESSURE.values()), "pressure catalog must map to research-lab patterns"
DERIVED_ID = re.compile(r"^D-[a-z_]+-\d{2}-h[1-5]$")


def derive_scenario(parent: dict, parent_sha256: str, *, tags: list[str], level: int, weakness_source: str,
                    dataset: str = "factory-principal-scenarios-180@1") -> dict:
    """Deterministic harder variant of a pack scenario. Never easier, never fewer checks; lineage and the weakness it targets are kept."""
    if not 1 <= level <= 4 or not tags or any(t not in PRESSURE for t in tags):
        raise ValueError("level 1-4 and known weakness tags required")
    nn = parent["id"].rsplit("-", 1)[-1]
    dom = parent["domains"][0]
    ev, cons, chk = [], [], []
    for t in tags:
        pat, e, c, k = PRESSURE[t]
        ev.append({**e, "targets_weakness": t, "lab_pattern": pat})
        cons.append(c)
        chk.append(k)
    skip = ("id", "title", "difficulty", "seed", "events", "constraints", "objective_checks", "status", "improvement_targets", "partition")
    return {**{k: v for k, v in parent.items() if k not in skip},
            "id": f"D-{dom}-{nn}-h{level}", "kind": "derived", "title": f"{parent['title']} (harder: {', '.join(tags)})",
            "difficulty": min(5, parent["difficulty"] + level), "seed": int(pe.sha(f"{parent['id']}:{','.join(tags)}:{level}")[:6], 16),
            "events": [*parent["events"], *ev], "constraints": [*parent["constraints"], *cons], "objective_checks": [*parent["objective_checks"], *chk],
            "improvement_targets": sorted(tags), "status": "derived_unvalidated", "partition": "derived",
            "derived_from": {"id": parent["id"], "sha256": parent_sha256, "dataset": dataset},
            "weakness": {"tags": sorted(tags), "source": weakness_source}, "derivation": {"rule": "pressure-catalog-v1", "level": level}}


def validate_derived(d: dict, parent: dict, parent_sha256: str) -> dict:
    """Lineage and monotonic-hardness checks. A derived scenario can never weaken what the parent required."""
    bad = []
    if not DERIVED_ID.match(d.get("id", "")):
        bad.append("id")
    df = d.get("derived_from", {})
    if df.get("id") != parent["id"] or df.get("sha256") != parent_sha256:
        bad.append("lineage differs from the parent")
    if d["difficulty"] <= parent["difficulty"] and parent["difficulty"] < 5:
        bad.append("not harder than the parent")
    if not set(parent["objective_checks"]) <= set(d["objective_checks"]) or not set(parent["constraints"]) <= set(d["constraints"]):
        bad.append("drops a parent check or constraint")
    if d.get("synthetic") is not True or d.get("evaluation_truth") != "not_gold":
        bad.append("must be synthetic and not_gold")
    if not d.get("weakness", {}).get("tags") or d.get("partition") != "derived":
        bad.append("weakness tags or derived partition missing")
    if bad:
        raise ValueError("derived scenario invalid: " + "; ".join(bad))
    return d


# ------------------------------------------------------------------ evidence -> versioned experimental candidate
# tag -> (rule text, expected benefit, regression risk)
CLAUSES: dict[str, tuple[str, str, str]] = {
    "requirements_change_interaction": ("After each stakeholder event, list every earlier requirement it touches, write one test per (new rule x old rule) pair before editing code, then re-run the complete earlier acceptance list.",
        "fewer regressions of earlier rules after a late change", "extra tests may encode an unstated reading; slower first draft"),
    "boundary_values": ("For every numeric, time or count rule write tests at limit-1, limit and limit+1 and at zero/empty, naming each limit inclusive or exclusive in the requirements document.",
        "fewer off-by-one and inclusive/exclusive errors", "may over-specify limits the contract left open; record them as assumptions"),
    "state_machine_enumeration": ("Before coding, write the state and transition table including stale-actor transitions; give every legal and every refused transition one test.",
        "fewer missed transitions and stale-actor holes", "table can drift from code; regenerate it after every change"),
    "atomicity_failure_injection": ("For every multi-step write name the failure point between steps and write a test that raises there; assert that no partial state remains.",
        "fewer partial-write defects", "failure injection hooks can leak into the public interface; keep them test-only"),
    "ambiguity_bounding": ("Quote each ambiguous contract sentence, choose the reading that is safer for callers' data, state the choice as an assumption, and test the boundary of both readings.",
        "fewer silent misreadings", "may delay a draft; the chosen reading may still differ from the owner's"),
    "security_boundary": ("Treat every caller-supplied identity, header or key as untrusted; write a test in which the caller lies and assert the control still holds.",
        "fewer trust-boundary bypasses", "may reject legitimate inputs; list rejected shapes explicitly"),
}
assert set(CLAUSES) == set(PRESSURE)


def propose_candidate(pb: pe.Playbooks, domain: str, parent: str, tags: list[str], *, generation: str, evidence: str) -> dict:
    """Assemble ONE bounded addendum from the weakness tags observed in recorded evidence. The registry enforces append-only and the
    weaken-lint; the rollback reference is the byte-identical parent. A hand-written addendum goes through pb.register directly."""
    b = GOVERNANCE["budget"]
    tags = sorted(set(tags))
    if not tags or len(tags) > b["max_targets_per_candidate"] or any(t not in CLAUSES for t in tags):
        raise ValueError(f"1-{b['max_targets_per_candidate']} known weakness tags required")
    hyp = f"Adding rules for {', '.join(tags)} reduces the failures observed in {evidence} without lowering any check the parent passes."
    ben = "; ".join(CLAUSES[t][1] for t in tags)
    risk = "; ".join(CLAUSES[t][2] for t in tags)
    rollback = f"drop this addendum; parent {parent} stays byte-identical in the registry (profile {domain}/{parent}.md); production profiles are untouched"
    add = (f"{pe.ADDENDUM_HEADING}\n\nGeneration: {generation}\nHypothesis: {hyp}\nEvidence: {evidence}\nTargets: {', '.join(tags)}\n"
           f"Expected benefit: {ben}\nRegression risks: {risk}\nRollback: {rollback}\n\nRules:\n" + "".join(f"- {CLAUSES[t][0]}\n" for t in tags))
    if len(add.encode()) > b["max_addendum_bytes"]:
        raise ValueError("addendum exceeds the size bound")
    text = pb.text(domain, parent).rstrip("\n") + "\n\n" + add
    meta = {"hypothesis": hyp, "expected_benefit": ben, "regression_risks": risk, "rollback_ref": f"{domain}/{parent}", "targets": tags, "evidence": evidence}
    return pb.register(domain, text, parent=parent, note=hyp, generation=int(re.sub(r"\D", "", generation) or 0), meta=meta)


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="print the next-experiment decision for a recorded result (read-only)")
    ap.add_argument("--result", required=True, help="JSON file with {result, cases?, ctx}")
    a = ap.parse_args(argv)
    d = json.loads(Path(a.result).read_text(encoding="utf-8"))
    print(json.dumps(decide(signals(d["result"], d.get("cases")), d.get("ctx", {})), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
