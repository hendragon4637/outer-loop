import json, sys, hashlib, pathlib
sys.path.insert(0, "/w")
from langgraph.types import Command
from outer_loop.graph import build_checkpointer
from outer_loop.quality_graph import build_quality_graph
from outer_loop.intelligence.store import FIESStore
from outer_loop.intelligence import artifact_quality as q
IN = pathlib.Path("/scratch/in"); OUT = pathlib.Path("/scratch/out"); OUT.mkdir(exist_ok=True)
PAIRS = json.load(open(IN / "pairs.json"))
PID = "ui-behavior/1"; POL = q.SCORE_POLICIES[PID]
PINNED_POLICY_SHA = "5d92671daf22d907c2e07ff2285b98f620bec3f23128bf5af422f7cedbbb2b3a"  # frozen literal: code drift fails loudly
assert q.policy_sha256(PID) == PINNED_POLICY_SHA, "policy drifted from pinned sha"
def sub(html, r): return {"html": html, "scores": {"clean_gates": r["gates_passed"]}, "tasks_passed": r["tasks_passed"], "layout": {"h_overflow": r["h_overflow"]}}
def sub2(html, r): return {"html": html, "layout": {"h_overflow": r["h_overflow"]}, "dimensions": r["dimensions"], "evaluator": r["evaluator"]}
def proxy2(b, c, seed):
    """Deterministic pair proxy derived from the SAME policy composite (not an evaluator judgment)."""
    labels = q.assign_labels(seed)
    a = q.composite_v2(b["dimensions"], POL)["composite"]; z = q.composite_v2(c["dimensions"], POL)["composite"]
    pref = "tie" if a is None or z is None or abs(z - a) < 1e-9 else ("candidate" if z > a else "baseline")
    def pos(first):
        if pref == "tie": return "tie"
        return "first" if labels[first] == pref else "second"
    return {"order_xy": pos("X"), "order_yx": pos("Y"), "labels": labels}
def verified(p):
    """Runner-side evidence check before anything is submitted: recompute artifact hashes against the frozen score records."""
    for side in ("base", "cand"):
        h = hashlib.sha256(open(IN / (p[side] + ".html"), "rb").read()).hexdigest()
        if h != p[side + "_rec"]["sha256"]: return f"{side} artifact sha256 mismatch"
    return None
def inputs2(p, rid): return {"project_id": "aq006b-shadow", "run_id": rid, "artifact_ref": "aq006b-" + p["run"], "profile": "interactive_widget", "tasks_sha256": hashlib.sha256(json.dumps(p["task"]).encode()).hexdigest(), "max_iterations": 3, "policy_id": PID, "policy_sha256": PINNED_POLICY_SHA}
def inputs1(p, rid): return {k: v for k, v in inputs2(p, rid).items() if k not in ("policy_id", "policy_sha256")}
def stage2(stage, p, i):
    bh = open(IN / (p["base"] + ".html")).read(); ch = open(IN / (p["cand"] + ".html")).read()
    if stage == "await_baseline": return sub2(bh, p["base_rec"])
    if stage == "await_critique": return {"defects": [{"id": k, "evidence": "failed in baseline"} for k in (p["base_rec"]["failed"] or ["none"])], "playbook_ref": "AQ006-" + p["kind"]}
    if stage == "await_candidate": return sub2(ch, p["cand_rec"])
    if stage == "await_comparison": return proxy2(p["base_rec"], p["cand_rec"], 3000 + i)
    raise SystemExit("unknown stage " + stage)
def stage1(stage, p, i):
    bh = open(IN / (p["base"] + ".html")).read(); ch = open(IN / (p["cand"] + ".html")).read()
    if stage == "await_baseline": return sub(bh, p["base_rec"])
    if stage == "await_critique": return {"defects": [{"id": k, "evidence": "failed in baseline"} for k in (p["base_rec"]["failed"] or ["none"])], "playbook_ref": "legacy"}
    if stage == "await_candidate": return sub(ch, p["cand_rec"])
    if stage == "await_comparison":
        labels = q.assign_labels(1000 + i); sb, sc = p["base_rec"]["gates_passed"] + p["base_rec"]["tasks_passed"], p["cand_rec"]["gates_passed"] + p["cand_rec"]["tasks_passed"]
        pref = "candidate" if sc > sb else ("baseline" if sc < sb else "tie")
        pos = lambda f: "tie" if pref == "tie" else ("first" if labels[f] == pref else "second")
        return {"order_xy": pos("X"), "order_yx": pos("Y"), "labels": labels}
def drive(g, cfg, p, i, fn, stop_at=None):
    log = []
    while True:
        st = g.get_state(cfg)
        if not st.next: break
        stage = st.tasks[0].interrupts[0].value["stage"]
        if stop_at and stage == stop_at: return log, True
        log.append(stage); g.invoke(Command(resume=fn(stage, p, i)), cfg)
    return log, False
def row(g, cfg, p, log):
    d = g.get_state(cfg).values.get("decision", {})
    cmp_ = (d.get("policy") or {}).get("comparison") or {}
    return {"run": p["run"], "kind": p["kind"], "stages": log, "action": d.get("action"), "reason": d.get("reason"), "pair": d.get("pair"),
            "composite_gain": cmp_.get("composite_gain"), "base_composite": (cmp_.get("base") or {}).get("composite"), "cand_composite": (cmp_.get("cand") or {}).get("composite"),
            "policy": (d.get("policy") or {}).get("id")}
