import json, sys, hashlib, pathlib
sys.path.insert(0, "/w")
from langgraph.types import Command
from outer_loop.graph import build_checkpointer
from outer_loop.quality_graph import build_quality_graph
from outer_loop.intelligence.store import FIESStore
from outer_loop.intelligence import artifact_quality as q
IN = pathlib.Path("/scratch/in"); OUT = pathlib.Path("/scratch/out"); OUT.mkdir(exist_ok=True)
PAIRS = json.load(open(IN / "pairs.json"))
def sub(html, r): return {"html": html, "scores": {"clean_gates": r["gates_passed"]}, "tasks_passed": r["tasks_passed"], "layout": {"h_overflow": r["h_overflow"]}}
def proxy(b, c, seed):
    labels = q.assign_labels(seed)
    sb, sc = b["gates_passed"] + b["tasks_passed"], c["gates_passed"] + c["tasks_passed"]
    pref = "candidate" if sc > sb else ("baseline" if sc < sb else "tie")
    def pos(first):
        if pref == "tie": return "tie"
        return "first" if labels[first] == pref else "second"
    return {"order_xy": pos("X"), "order_yx": pos("Y"), "labels": labels}
def inputs(p, rid, i): return {"project_id": "aq006-shadow", "run_id": rid, "artifact_ref": "aq006-" + p["run"], "profile": "interactive_widget", "tasks_sha256": hashlib.sha256(json.dumps(p["task"]).encode()).hexdigest(), "max_iterations": 3}
def stage_result(stage, p, i):
    bh = open(IN / (p["base"] + ".html")).read(); ch = open(IN / (p["cand"] + ".html")).read()
    if stage == "await_baseline": return sub(bh, p["base_rec"])
    if stage == "await_critique": return {"defects": [{"id": k, "evidence": "failed in baseline"} for k in (p["base_rec"]["failed"] or ["none"])], "playbook_ref": "AQ006-PB-2" if p["kind"] == "improvement_A2" else "AQ006-" + p["kind"]}
    if stage == "await_candidate": return sub(ch, p["cand_rec"])
    if stage == "await_comparison": return proxy(p["base_rec"], p["cand_rec"], 2000 + i)
    raise SystemExit("unknown stage " + stage)
def drive(g, cfg, p, i, stop_at=None):
    log = []
    while True:
        st = g.get_state(cfg)
        if not st.next: break
        stage = st.tasks[0].interrupts[0].value["stage"]
        if stop_at and stage == stop_at: return log, True
        log.append(stage); g.invoke(Command(resume=stage_result(stage, p, i)), cfg)
    return log, False
def row(g, cfg, p, log):
    d = g.get_state(cfg).values.get("decision", {})
    return {"run": p["run"], "kind": p["kind"], "stages": log, "action": d.get("action"), "reason": d.get("reason"), "pair": d.get("pair"), "independent_review": d.get("independent_review")}
