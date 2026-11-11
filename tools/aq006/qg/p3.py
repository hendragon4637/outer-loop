exec(open("/scratch/common.py").read())
store = FIESStore(pathlib.Path("/scratch/fies"))
n0 = len(store.list_events(limit=5000)); d0 = len(store.list_events(event_type="artifact_quality.refinement_decision", limit=1000))
g = build_quality_graph(build_checkpointer("/scratch/ck_replay.db"), store)  # FRESH checkpointer: full replay of identical run
res = []
for i in (0, 1, 8):
    p = PAIRS[i]; rid = f"aq006-shadow/run-{i+1}"; cfg = {"configurable": {"thread_id": rid}}
    g.invoke(inputs(p, rid, i), cfg); log, _ = drive(g, cfg, p, i); res.append(row(g, cfg, p, log))
n1 = len(store.list_events(limit=5000)); d1 = len(store.list_events(event_type="artifact_quality.refinement_decision", limit=1000))
json.dump({"events_before": n0, "events_after": n1, "decisions_before": d0, "decisions_after": d1, "replayed": res}, open(OUT / "p3.json", "w"), indent=1, sort_keys=True)
