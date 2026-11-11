"""BIZ-002: run ACC evidence through business-sim/1 on an ISOLATED scratch FIES (tempdir). Six demos. No production writes."""
import copy, hashlib, json, sys, tempfile
from pathlib import Path
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from outer_loop import business_quality as bq
from outer_loop.intelligence.store import FIESStore

PID = "business-sim/1"
E = json.loads((Path(__file__).parent / "acc_evidence.json").read_text())
EVAL = {"id": "biz002_eval.py", "version": "1", "sha256": "8b087e38513f9f0c7555c46b1509ee5dd565ef10b86eed3a38c178c5101830f1"}
BASE, CTL, B2 = E["B1"], E["N"], E["B2"]

def graph(store, saver=None): return bq.build_business_graph(saver or MemorySaver(), store)
def start(g, cfg, run): return g.invoke({"project_id": "biz002", "run_id": run, "artifact_ref": "acc-201-208", "scenario_sha256": "stall-af648796",
    "policy_id": PID, "policy_sha256": bq.policy_sha256(PID)}, cfg)
def run(store, cand, ctl=CTL, base=BASE, thread="t", runid="biz002/acc"):
    cfg = {"configurable": {"thread_id": thread}}; g = graph(store); start(g, cfg, runid)
    resume = {"baseline": base, "evaluator": EVAL}
    if ctl is not None: resume["control"] = ctl
    g.invoke(Command(resume=resume), cfg)
    return g.invoke(Command(resume={"candidate": cand}), cfg)
def n(store): return store._connect().execute("select count(*) from events where event_type=?", (bq.EVENT_TYPE,)).fetchone()[0]
def brief(o):
    d = o["decision"]; c = d.get("comparison") or {}
    return {"action": d["action"], "reasons": d.get("reasons"), "mean_gain_pct": c.get("mean_gain_pct", c.get("gain_pct")), "ci_lower": c.get("ci_lower"), "control_valid": (d.get("control") or {}).get("valid")}

tmp = Path(tempfile.mkdtemp(prefix="biz002_scratch_fies_")); store = FIESStore(tmp / "fies")
out = {"scratch_dir_is_tmp": str(tmp).startswith("/tmp"), "policy_sha256": bq.policy_sha256(PID)}
out["demo1_actual_ACC_B2_vs_B1"] = brief(run(store, B2, thread="d1", runid="biz002/acc-real"))
synth = copy.deepcopy(BASE)
for r in synth: r["profit"] = round(r["profit"] * 1.15, 2)
out["demo2_synthetic_positive_pipeline_check"] = brief(run(store, synth, thread="d2", runid="biz002/synth-pos"))
out["demo3_negative_control_as_candidate"] = brief(run(store, CTL, thread="d3", runid="biz002/neg"))
viol = copy.deepcopy(synth); viol[0]["violations"] = 1; viol[0]["min_cash"] = 10.0
out["demo4_violation_candidate"] = brief(run(store, viol, thread="d4", runid="biz002/viol"))
out["demo5_missing_control_evidence"] = brief(run(store, synth, ctl=None, thread="d5", runid="biz002/miss"))
db = str(tmp / "ck.db"); cfg = {"configurable": {"thread_id": "d6"}}; s2 = FIESStore(tmp / "fies2")
with SqliteSaver.from_conn_string(db) as sv:
    g = graph(s2, sv); start(g, cfg, "biz002/recover"); g.invoke(Command(resume={"baseline": BASE, "control": CTL, "evaluator": EVAL}), cfg)
with SqliteSaver.from_conn_string(db) as sv:
    g2 = graph(s2, sv); nxt = g2.get_state(cfg).next; o6 = g2.invoke(Command(resume={"candidate": synth}), cfg)
run(s2, synth, thread="d6b", runid="biz002/recover"); run(s2, synth, thread="d6c", runid="biz002/recover")
out["demo6_recovery_and_idempotent_replay"] = {"resumed_at": list(nxt), **brief(o6), "events_after_replays": n(s2)}
out["scratch_events_main_store"] = n(store)
print(json.dumps(out, indent=1, sort_keys=True))
