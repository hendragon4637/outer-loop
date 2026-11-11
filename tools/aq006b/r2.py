exec(open("/scratch/common2.py").read())
store = FIESStore(pathlib.Path("/scratch/fies")); g = build_quality_graph(build_checkpointer("/scratch/ck.db"), store)  # new process, same checkpoint db
p = PAIRS[2]; rid = "aq006b-shadow/recovery"; cfg = {"configurable": {"thread_id": rid}}
pending = g.get_state(cfg).tasks[0].interrupts[0].value["stage"]
n0 = len(store.list_events(event_type="artifact_quality.refinement_decision", limit=1000))
log, _ = drive(g, cfg, p, 2, stage2); r = row(g, cfg, p, log)
n1 = len(store.list_events(event_type="artifact_quality.refinement_decision", limit=1000))
json.dump({"pending_at_resume": pending, "resumed": log, "row": r, "decisions_before": n0, "decisions_after": n1}, open(OUT / "r2.json", "w"), indent=1, sort_keys=True)
