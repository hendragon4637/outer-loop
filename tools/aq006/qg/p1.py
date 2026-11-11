exec(open("/scratch/common.py").read())
store = FIESStore(pathlib.Path("/scratch/fies")); g = build_quality_graph(build_checkpointer("/scratch/ck.db"), store)
rows = []
for i, p in enumerate(PAIRS):
    rid = f"aq006-shadow/run-{i+1}"; cfg = {"configurable": {"thread_id": rid}}
    g.invoke(inputs(p, rid, i), cfg); log, _ = drive(g, cfg, p, i); rows.append(row(g, cfg, p, log))
# checkpoint-recovery run: stop at await_comparison and exit
p = PAIRS[2]; rid = "aq006-shadow/recovery"; cfg = {"configurable": {"thread_id": rid}}
g.invoke(inputs(p, rid, 2), cfg); log, stopped = drive(g, cfg, p, 2, stop_at="await_comparison")
evs = store.list_events(limit=5000)
json.dump({"rows": rows, "recovery_p1": {"stages_done": log, "stopped_at_await_comparison": stopped, "next": g.get_state(cfg).next},
           "events_after_p1": len(evs), "event_types": sorted({e["event_type"] for e in evs})}, open(OUT / "p1.json", "w"), indent=1, sort_keys=True)
