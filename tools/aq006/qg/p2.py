exec(open("/scratch/common.py").read())
store = FIESStore(pathlib.Path("/scratch/fies")); g = build_quality_graph(build_checkpointer("/scratch/ck.db"), store)  # NEW process, same checkpoint db
p = PAIRS[2]; rid = "aq006-shadow/recovery"; cfg = {"configurable": {"thread_id": rid}}
st = g.get_state(cfg); pending = st.tasks[0].interrupts[0].value["stage"]
n0 = len(store.list_events(event_type="artifact_quality.refinement_decision", limit=1000))
log, _ = drive(g, cfg, p, 2); r = row(g, cfg, p, log)
n1 = len(store.list_events(event_type="artifact_quality.refinement_decision", limit=1000))
json.dump({"pending_at_resume": pending, "resumed_stages": log, "row": r, "decision_events_before": n0, "decision_events_after": n1}, open(OUT / "p2.json", "w"), indent=1, sort_keys=True)
