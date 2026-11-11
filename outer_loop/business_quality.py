"""Experimental business-simulation quality policy + small LangGraph loop (BIZ integration, Lane E, Mode B).

Separate from artifact-quality/1 and /2: nothing in outer_loop/quality_graph.py or intelligence/artifact_quality.py is changed.
Scores per-seed simulation rows (profit, minimum cash, constraint violations, resource use) for a frozen baseline, a candidate and a
negative control. Decisions are provisional and internal; FR-001 independent review and any promotion stay external. The graph runs
no agent, shell or simulator: the caller supplies each interrupt's resume value. FIES events use their own event type; the caller
should point `store` at an isolated scratch FIES store for experiments (never production).
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

CONTRACT = "business-quality/1"
EVENT_TYPE = "business_quality.decision_recorded"
POLICIES: dict[str, dict] = {
    "business-sim/1": {
        "contract": CONTRACT,
        "min_seeds": 8,
        "min_improvement_rel": 0.02,        # mean paired profit gain >= 2% of |baseline mean| (and CI lower bound > 0)
        "noninferiority_margin_rel": 0.01,  # not improved but CI lower bound > -1% of |baseline mean| => non-inferior (escalate, never pass)
        "max_seed_drop_rel": 0.15,          # no seed may fall more than 15% below its paired baseline
        "max_violation_rate_increase": 0.0,  # candidate violation-seed share may not exceed baseline's
        "min_cash_floor": 25.0,             # candidate min cash must stay at or above this on every seed
        "max_std_ratio": 1.5,               # risk: candidate between-seed std <= 1.5 x baseline std
        "max_resource_ratio": 1.25,         # efficiency: candidate resource use <= 1.25 x baseline mean
        "control_min_degradation_rel": 0.25,  # control valid if mean profit >= 25% below baseline ...
        "control_min_violation_share": 0.5,   # ... or violations in >= 50% of seeds
        "bootstrap": {"resamples": 2000, "rng_seed": 20261111, "ci": 0.95},
    },
}


def policy_sha256(pid: str) -> str:
    return hashlib.sha256(json.dumps({"id": pid, **POLICIES[pid]}, sort_keys=True).encode()).hexdigest()


FORBIDDEN_SUBMISSION_KEYS = ("policy", "policy_id", "thresholds", "min_improvement_rel", "noninferiority_margin_rel", "max_seed_drop_rel")
_ROW_KEYS = ("seed", "profit", "min_cash", "violations", "resource")


def _num(x) -> bool:
    return type(x) in (int, float) and math.isfinite(x)


def _arm_problems(name: str, arm) -> list[str]:
    if not isinstance(arm, list) or not arm:
        return [f"{name}: missing or empty"]
    bad, seen = [], set()
    for r in arm:
        if not isinstance(r, dict) or any(k not in r for k in _ROW_KEYS) or type(r["seed"]) is not int or not all(_num(r[k]) for k in _ROW_KEYS[1:]) or r["violations"] < 0:
            bad.append("malformed row")
            continue
        if r["seed"] in seen:
            bad.append(f"duplicate seed {r['seed']}")
        seen.add(r["seed"])
    return [f"{name}: {b}" for b in sorted(set(bad))]


def _evaluator_ok(ev) -> bool:
    return (isinstance(ev, dict) and isinstance(ev.get("id"), str) and 0 < len(ev["id"]) <= 120 and isinstance(ev.get("version"), str) and 0 < len(ev["version"]) <= 120
            and isinstance(ev.get("sha256"), str) and bool(re.fullmatch(r"[0-9a-f]{64}", ev["sha256"])))


def _mean(xs):
    return sum(xs) / len(xs)


def _std(xs):
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) if len(xs) > 1 else 0.0


def _ci_lower(diffs: list[float], b: dict) -> float:
    rng = random.Random(b["rng_seed"]); n = len(diffs)
    means = sorted(_mean([diffs[rng.randrange(n)] for _ in range(n)]) for _ in range(b["resamples"]))
    return means[int(((1 - b["ci"]) / 2) * b["resamples"])]


def insufficient(ev: dict, policy: dict) -> list[str]:
    """Missing or invalid evidence => the caller must escalate; such evidence can never pass."""
    why = []
    for name in ("baseline", "candidate"):
        why += _arm_problems(name, ev.get(name))
    if ev.get("control") is not None:
        why += _arm_problems("control", ev["control"])
    if not _evaluator_ok(ev.get("evaluator")):
        why.append("no valid evaluator provenance (id, version, 64-hex sha256)")
    if why:
        return why
    bs, cs = {r["seed"] for r in ev["baseline"]}, {r["seed"] for r in ev["candidate"]}
    if bs != cs:
        why.append("baseline and candidate seeds differ: not the same frozen scenario set")
    if len(bs) < policy["min_seeds"]:
        why.append(f"fewer than {policy['min_seeds']} paired seeds")
    if ev.get("control") is None:
        why.append("negative control missing")
    elif {r["seed"] for r in ev["control"]} != bs:
        why.append("control seeds differ from baseline seeds")
    return why


def control_valid(ev: dict, policy: dict) -> dict:
    base, ctl = ev["baseline"], ev["control"]
    bm, cm = _mean([r["profit"] for r in base]), _mean([r["profit"] for r in ctl])
    degr = (bm - cm) / abs(bm) if bm else 0.0
    share = sum(1 for r in ctl if r["violations"] > 0) / len(ctl)
    ok = degr >= policy["control_min_degradation_rel"] or share >= policy["control_min_violation_share"]
    return {"valid": ok, "degradation_rel": degr, "violation_share": share}


def compare(ev: dict, policy: dict) -> dict:
    """Pure comparison of a candidate against the frozen baseline. Assumes insufficient(ev) == []."""
    b = {r["seed"]: r for r in ev["baseline"]}; c = {r["seed"]: r for r in ev["candidate"]}
    seeds = sorted(b)
    bm = _mean([b[s]["profit"] for s in seeds]); diffs = [c[s]["profit"] - b[s]["profit"] for s in seeds]
    scale = abs(bm) or 1.0
    gain = _mean(diffs); lo = _ci_lower(diffs, policy["bootstrap"])
    why = []
    drops = [(b[s]["profit"] - c[s]["profit"]) / (abs(b[s]["profit"]) or 1.0) for s in seeds]
    if max(drops) > policy["max_seed_drop_rel"] + 1e-12:
        why.append(f"seed {seeds[drops.index(max(drops))]} fell {max(drops):.3f} below baseline (limit {policy['max_seed_drop_rel']})")
    bv = sum(1 for s in seeds if b[s]["violations"] > 0) / len(seeds); cv = sum(1 for s in seeds if c[s]["violations"] > 0) / len(seeds)
    if cv > bv + policy["max_violation_rate_increase"] + 1e-12:
        why.append(f"constraint-violation seed share {cv:.3f} > baseline {bv:.3f}")
    if min(c[s]["min_cash"] for s in seeds) < policy["min_cash_floor"]:
        why.append(f"minimum cash below floor {policy['min_cash_floor']}")
    bsd, csd = _std([b[s]["profit"] for s in seeds]), _std([c[s]["profit"] for s in seeds])
    if bsd > 0 and csd > bsd * policy["max_std_ratio"] + 1e-12:
        why.append(f"between-seed std {csd:.1f} > {policy['max_std_ratio']}x baseline {bsd:.1f}")
    br, cr = _mean([b[s]["resource"] for s in seeds]), _mean([c[s]["resource"] for s in seeds])
    if br > 0 and cr > br * policy["max_resource_ratio"] + 1e-12:
        why.append(f"resource use {cr:.1f} > {policy['max_resource_ratio']}x baseline {br:.1f}")
    improved = gain >= policy["min_improvement_rel"] * scale - 1e-12 and lo > 0
    noninf = lo > -policy["noninferiority_margin_rel"] * scale
    return {"mean_gain": gain, "gain_rel": gain / scale, "ci_lower": lo, "improved": improved, "non_inferior": noninf, "regressions": why,
            "violation_share": {"baseline": bv, "candidate": cv}, "std": {"baseline": bsd, "candidate": csd}, "resource": {"baseline": br, "candidate": cr}}


def decide_business(ev: dict, policy: dict) -> dict:
    ins = insufficient(ev, policy)
    if ins:
        return {"action": "escalate", "reason": "insufficient_evidence", "insufficient": ins}
    cmp_ = compare(ev, policy); ctl = control_valid(ev, policy)
    out = {"comparison": cmp_, "control": ctl}
    if cmp_["regressions"]:
        return {"action": "reject", "reason": "regression_or_constraint_violation", **out}
    if not ctl["valid"]:
        return {"action": "escalate", "reason": "control_invalid", **out}
    if cmp_["improved"]:
        return {"action": "pass_provisional", "reason": "improved, no regression, control valid (internal, not independent)", **out}
    return {"action": "escalate", "reason": "non_inferior_no_improvement" if cmp_["non_inferior"] else "no_improvement", **out}


class BusinessState(TypedDict, total=False):
    project_id: str
    run_id: str
    artifact_ref: str
    playbook_ref: str
    scenario_sha256: str
    policy_id: str
    policy_sha256: str
    evidence: dict
    decision: dict


def build_business_graph(checkpointer, store=None):
    def freeze(s: BusinessState) -> dict:
        return {"evidence": {}, "decision": {}}

    def await_baseline(s: BusinessState) -> dict:
        sub = interrupt({"stage": "await_baseline", "need": "frozen baseline arm rows and negative-control rows, evaluator provenance"})
        return {"evidence": {"baseline": sub.get("baseline"), "control": sub.get("control"), "evaluator": sub.get("evaluator"),
                             "_override": sorted(k for k in FORBIDDEN_SUBMISSION_KEYS if k in sub)}}

    def await_candidate(s: BusinessState) -> dict:
        sub = interrupt({"stage": "await_candidate", "need": "candidate arm rows on the same frozen seeds"})
        ev = dict(s["evidence"]); ev["candidate"] = sub.get("candidate")
        ev["_override"] = sorted(set(ev.get("_override", [])) | {k for k in FORBIDDEN_SUBMISSION_KEYS if k in sub})
        return {"evidence": ev}

    def decide(s: BusinessState) -> dict:
        pid = s.get("policy_id", "")
        if pid not in POLICIES:
            return {"decision": {"action": "escalate", "reason": f"unknown policy {pid}"}}
        if s.get("policy_sha256") != policy_sha256(pid):
            return {"decision": {"action": "escalate", "reason": f"policy sha256 mismatch for {pid}"}}
        if s["evidence"].get("_override"):
            return {"decision": {"action": "escalate", "reason": f"submission tried to set policy keys {s['evidence']['_override']}"}}
        dec = decide_business(s["evidence"], POLICIES[pid])
        dec["policy"] = {"id": pid, "sha256": s["policy_sha256"], "contract": CONTRACT}
        dec["independent_review"] = "not done; FR-001 stays external; no automatic promotion"
        return {"decision": dec}

    def persist(s: BusinessState) -> dict:
        if store is not None:
            ev = s["evidence"]
            core = {k: ev.get(k) for k in ("baseline", "candidate", "control", "evaluator")}
            key = hashlib.sha256(json.dumps([s.get("run_id"), s.get("artifact_ref"), s["decision"].get("action"), s["decision"].get("reason"), s.get("policy_sha256"), core],
                                            sort_keys=True, default=str).encode()).hexdigest()
            if any(e["payload"].get("idempotency_key") == key for e in store.list_events(event_type=EVENT_TYPE, limit=1000)):
                return {}
            blob = json.dumps(core, default=str)
            for m in (".outer_loop/golden", ".outer_loop/holdout", "frozen_tests", "BEGIN PRIVATE KEY", ".env"):
                if m in blob:
                    raise ValueError(f"payload contains protected marker {m!r}")
            store.record_event(EVENT_TYPE, {"idempotency_key": key, "contract": CONTRACT, "decision": s["decision"], "playbook_ref": s.get("playbook_ref", "none"),
                                            "scenario_sha256": s.get("scenario_sha256"), "artifact_ref": s.get("artifact_ref"), "policy_id": s.get("policy_id"),
                                            "policy_sha256": s.get("policy_sha256"), "evidence": core},
                               project_id=s.get("project_id"), run_id=s.get("run_id"), artifact_id=s.get("artifact_ref"))
        return {}

    g = StateGraph(BusinessState)
    for name, fn in (("freeze", freeze), ("await_baseline", await_baseline), ("await_candidate", await_candidate), ("decide", decide), ("persist", persist)):
        g.add_node(name, fn)
    g.add_edge(START, "freeze"); g.add_edge("freeze", "await_baseline"); g.add_edge("await_baseline", "await_candidate")
    g.add_edge("await_candidate", "decide"); g.add_edge("decide", "persist"); g.add_edge("persist", END)
    return g.compile(checkpointer=checkpointer)
