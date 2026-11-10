import json, sys, os, hashlib, pathlib
sys.path.insert(0, "/w")
from langgraph.types import Command
from outer_loop.graph import build_checkpointer
from outer_loop.quality_graph import build_quality_graph
from outer_loop.intelligence.store import FIESStore
from outer_loop.intelligence import artifact_quality as q, evaluator_fusion as fu, quality_evidence as qe
IN = pathlib.Path("/scratch/in"); OUT = pathlib.Path("/scratch/out"); OUT.mkdir(exist_ok=True); (OUT / "evidence").mkdir(exist_ok=True)
HASH = json.load(open(IN / "pages/hashes.json")); NAME = {v: k for k, v in HASH.items()}
PROBE = json.load(open(IN / "probe/probe.json")); CMP = json.load(open(IN / "cmp.json"))
TASKS = [{"id": "T1", "must_contain": ["Brightwave Pricing"]}, {"id": "T2", "must_contain": ["3"]}, {"id": "T3", "must_contain": ["Get started"]}]
PLAN = {"R1": {"n": 1, "base": "B0", "cands": ["C1"], "cmp": ["R1i1"]},
        "R2": {"n": 2, "base": "B0", "cands": ["N"], "cmp": ["R2i1"]},
        "R3": {"n": 3, "base": "B1", "cands": ["C1b", "C2b"], "cmp": ["R3i1", "R3i2"]}}
def rid(r): return f"aq004-demo/run-{PLAN[r]['n']}"
def sub(name):
    a = PROBE["artifacts"][name]; cl = fu.classify(a); ta = fu.task_answers(a)
    sc = q.score_tasks(TASKS, {"T1": ta["title"], "T2": str(ta["h2_count"]), "T3": ta["first_button_name"]})
    return {"html": open(IN / f"pages/{name}.html").read(), "scores": {"clean_classes": 4 - len(fu.defect_set(cl))}, "tasks_passed": sc["passed"],
            "layout": {"h_overflow": a["views"]["390"]["h_overflow"]}}, cl
def critique(name):
    cl = fu.classify(PROBE["artifacts"][name])
    return {"defects": [{"id": c, "evidence": cl[c]["evidence"][0]["detail"]} for c in fu.CLASSES if cl[c]["verdict"] == "defect"],
            "playbook_ref": "none: disposable demo, no playbook activated"}
def evidence(run, role, name, n):
    rec = qe.build(task_id="aq004-demo-pricing", run_id=rid(run), role=role, probe=PROBE, artifact_id=name, dataset_version="aq004-demo-v1")
    assert qe.validate(rec) == []
    json.dump(rec, open(OUT / "evidence" / f"{run}_{n}_{role}_{name}.json", "w"), indent=1, sort_keys=True)
def mk(ck, fies="/scratch/fies"):
    return build_quality_graph(build_checkpointer(f"/scratch/{ck}"), FIESStore(pathlib.Path(fies)))
def drive(g, run, max_cmp):
    p = PLAN[run]; cfg = {"configurable": {"thread_id": rid(run)}}; log = []
    st = g.get_state(cfg)
    if not st.values:
        g.invoke({"project_id": "aq004-demo", "run_id": rid(run), "artifact_ref": "demo-" + HASH[p["base"]][:12], "profile": "interactive_widget",
                  "tasks_sha256": hashlib.sha256(json.dumps(TASKS).encode()).hexdigest(), "max_iterations": 3}, cfg)
    while True:
        st = g.get_state(cfg)
        if not st.next: return log, st.values
        stage = st.tasks[0].interrupts[0].value["stage"]; v = st.values
        it = v.get("iteration", 0)
        if stage == "await_baseline":
            s, _ = sub(p["base"]); evidence(run, "baseline", p["base"], 0); res = s
        elif stage == "await_critique":
            res = critique(NAME[v["history"][-1]["artifact_sha256"]]) if False else critique(p["base"] if it == 0 else p["cands"][it - 1])
        elif stage == "await_candidate":
            nm = p["cands"][it]; s, _ = sub(nm); evidence(run, "candidate", nm, it + 1); res = s
        elif stage == "await_comparison":
            if it > max_cmp: log.append(f"{run}: paused at await_comparison iteration {it} (process exit)"); return log, v
            res = CMP[p["cmp"][it - 1]]
        else: raise SystemExit("unknown stage " + stage)
        log.append(f"{run}: stage {stage} it={it}")
        g.invoke(Command(resume=res), cfg)
phase = sys.argv[1]
if phase == "A":
    g = mk("ckpt.db")
    for r in ("R1", "R2", "R3"): print(*drive(g, r, 0)[0], sep="\n")
elif phase == "B":
    g = mk("ckpt.db")
    for r in ("R1", "R2", "R3"):
        log, v = drive(g, r, 1); print(*log, sep="\n"); print(r, "decision:", v.get("decision", {}).get("action"), "| iteration", v.get("iteration"))
elif phase == "C":
    g = mk("ckpt.db"); log, v = drive(g, "R3", 2); print(*log, sep="\n"); print("R3 decision:", v["decision"]["action"], v["decision"]["reason"])
elif phase == "D":  # replay after losing the checkpoint file: same run identity, fresh checkpointer
    g = mk("ckpt_replay.db"); drive(g, "R1", 1); print("replay done")
elif phase == "E":
    store = FIESStore(pathlib.Path("/scratch/fies")); evs = store.list_events(event_type="artifact_quality.refinement_decision", limit=100)
    allev = store.list_events(limit=1000)
    rows = []
    for e in evs:
        p = e["payload"]; hist = p["history"]
        rows.append({"event_keys": sorted(e.keys()), "run_id": e.get("run_id") or p.get("run_id"), "artifact_id": e.get("artifact_id"), "action": p["decision"]["action"], "reason": p["decision"]["reason"],
                     "pair": p["decision"].get("pair"), "independent_review": p["decision"].get("independent_review"),
                     "history": [{"iteration": h["iteration"], "name": NAME.get(h["artifact_sha256"]), "sha_matches_probe": PROBE["artifacts"][NAME[h["artifact_sha256"]]]["sha256"] == h["artifact_sha256"],
                                 "gates_fail": sorted(g for g, s in h["gates"].items() if s == "fail"), "tasks_passed": h["tasks_passed"]} for h in hist],
                     "contract": p.get("contract"), "rubric_sha256": p.get("rubric_sha256", "")[:12], "idempotency_key": p["idempotency_key"][:12]})
    ev_files = sorted(os.listdir(OUT / "evidence"))
    print(json.dumps({"decision_events": len(evs), "all_event_types": sorted({e["event_type"] for e in allev}), "rows": rows, "shadow_evidence_files": ev_files}, indent=1, sort_keys=True))
