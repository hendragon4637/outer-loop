"""AQ-005 shadow quality-graph runs in an ISOLATED FIES (scratch only; never production). INTERNAL evidence.
Runs inside bwrap (run_qg.sh): /w = factory checkout (ro), /scratch = rw. Inputs in /scratch/in:
  pairs.json [{"run","base_html","cand_html","base_score","cand_score","kind"}], html files, scores keyed by artifact id.
Blinded-pair input is a DETERMINISTIC GATE PROXY (higher gate-pass count wins in both orders), not an evaluator judgment."""
import json, sys, hashlib, pathlib
sys.path.insert(0, "/w")
from langgraph.types import Command
from outer_loop.graph import build_checkpointer
from outer_loop.quality_graph import build_quality_graph
from outer_loop.intelligence.store import FIESStore
from outer_loop.intelligence import artifact_quality as q

IN = pathlib.Path("/scratch/in"); OUT = pathlib.Path("/scratch/out"); OUT.mkdir(exist_ok=True)
PAIRS = json.load(open(IN / "pairs.json"))
store = FIESStore(pathlib.Path("/scratch/fies"))
g = build_quality_graph(build_checkpointer("/scratch/ck.db"), store)

def sub(html, rec):
    return {"html": html, "scores": {"clean_gates": rec["pass_count"]}, "tasks_passed": int(rec["g9"]), "layout": {"h_overflow": rec["h_overflow"]}}

def proxy_pair(b, c, seed):
    labels = q.assign_labels(seed)
    pref = "candidate" if c["pass_count"] > b["pass_count"] else ("baseline" if c["pass_count"] < b["pass_count"] else "tie")
    def pos(first):  # which POSITION wins when `first` label is shown first
        if pref == "tie": return "tie"
        return "first" if labels[first] == pref else "second"
    return {"order_xy": pos("X"), "order_yx": "second" if pos("Y") == "first" else ("first" if pos("Y") == "second" else "tie"), "labels": labels}

rows = []
for i, p in enumerate(PAIRS):
    rid = f"aq005-shadow/run-{i + 1}"; cfg = {"configurable": {"thread_id": rid}}
    b_html = open(IN / p["base_html"]).read(); c_html = open(IN / p["cand_html"]).read()
    g.invoke({"project_id": "aq005-shadow", "run_id": rid, "artifact_ref": "aq005-" + p["run"], "profile": "interactive_widget",
              "tasks_sha256": hashlib.sha256(json.dumps(p["run"]).encode()).hexdigest(), "max_iterations": 3}, cfg)
    log = []
    while True:
        st = g.get_state(cfg)
        if not st.next: break
        stage = st.tasks[0].interrupts[0].value["stage"]
        if stage == "await_baseline": res = sub(b_html, p["base_score"])
        elif stage == "await_critique": res = {"defects": [{"id": k, "evidence": v} for k, v in (p["base_score"]["detail"] or {"none": "no failing gate; baseline"}).items()], "playbook_ref": p.get("playbook_ref", "none")}
        elif stage == "await_candidate": res = sub(c_html, p["cand_score"])
        elif stage == "await_comparison": res = proxy_pair(p["base_score"], p["cand_score"], 1000 + i)
        else: raise SystemExit("unknown stage " + stage)
        log.append(stage); g.invoke(Command(resume=res), cfg)
    d = g.get_state(cfg).values.get("decision", {})
    rows.append({"run": p["run"], "kind": p["kind"], "stages": log, "action": d.get("action"), "reason": d.get("reason"), "pair": d.get("pair"), "independent_review": d.get("independent_review")})
evs = store.list_events(event_type="artifact_quality.refinement_decision", limit=1000)
json.dump({"rows": rows, "decision_events": len(evs), "event_types": sorted({e["event_type"] for e in store.list_events(limit=5000)}), "fies": "isolated scratch store"},
          open(OUT / "qg_result.json", "w"), indent=1, sort_keys=True)
print(json.dumps(rows, indent=1)); print("events", len(evs))
