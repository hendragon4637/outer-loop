exec(open("/scratch/common2.py").read())
# (a) idempotent replay of three completed v2 runs with a FRESH checkpointer into the same FIES
store = FIESStore(pathlib.Path("/scratch/fies"))
n0 = len(store.list_events(limit=5000)); g = build_quality_graph(build_checkpointer("/scratch/ck_replay.db"), store); res = []
for i in (0, 1, 8):
    p = PAIRS[i]; rid = f"aq006b-shadow/run-{i+1}"; cfg = {"configurable": {"thread_id": rid}}
    g.invoke(inputs2(p, rid), cfg); log, _ = drive(g, cfg, p, i, stage2); res.append(row(g, cfg, p, log))
n1 = len(store.list_events(limit=5000))
# (b) historical reconstruction: the 9 AQ-006 pairs under the LEGACY policy (no policy_id) in a SEPARATE scratch FIES
store1 = FIESStore(pathlib.Path("/scratch/fies_legacy")); g1 = build_quality_graph(build_checkpointer("/scratch/ck_legacy.db"), store1); legacy = []
for i, p in enumerate(PAIRS[:9]):
    rid = f"aq006-shadow/run-{i+1}"; cfg = {"configurable": {"thread_id": rid}}
    g1.invoke(inputs1(p, rid), cfg); log, _ = drive(g1, cfg, p, i, stage1); legacy.append(row(g1, cfg, p, log))
json.dump({"events_before": n0, "events_after": n1, "replayed": res, "legacy_reconstruction": legacy}, open(OUT / "r3.json", "w"), indent=1, sort_keys=True)
