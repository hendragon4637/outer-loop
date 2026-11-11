exec(open("/scratch/common2.py").read())
store = FIESStore(pathlib.Path("/scratch/fies")); g = build_quality_graph(build_checkpointer("/scratch/ck.db"), store)
rows = []; blocked = []
for i, p in enumerate(PAIRS):
    bad = verified(p)
    if bad: blocked.append({"run": p["run"], "kind": p["kind"], "excluded": bad, "action": "not_submitted"}); continue
    rid = f"aq006b-shadow/run-{i+1}"; cfg = {"configurable": {"thread_id": rid}}
    g.invoke(inputs2(p, rid), cfg); log, _ = drive(g, cfg, p, i, stage2); rows.append(row(g, cfg, p, log))
p = PAIRS[2]; rid = "aq006b-shadow/recovery"; cfg = {"configurable": {"thread_id": rid}}
g.invoke(inputs2(p, rid), cfg); log, stopped = drive(g, cfg, p, 2, stage2, stop_at="await_comparison")
evs = store.list_events(limit=5000)
json.dump({"rows": rows, "blocked": blocked, "recovery_p1": {"stages_done": log, "stopped": stopped, "next": g.get_state(cfg).next}, "events_after": len(evs)}, open(OUT / "r1.json", "w"), indent=1, sort_keys=True)
