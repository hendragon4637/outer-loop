"""AQ-007 scorer. Splits checks into PRIMARY (functional, interaction, error_states) and SECONDARY (keyboard, accessibility, responsive, text, cross + gates G1-G10).
primary = primary checks passed / primary checks total. secondary = (secondary checks passed + gates passed)/(secondary checks + 10 gates).
Also emits dims {dim:[passed,total]} for artifact-quality/2 (ui-behavior/1). Missing artifact => 0 handled by stats7.py. INTERNAL evidence.
Usage: python3 score7.py --probe P --extra E --behavior B --tasks T... --map map.json --out scores.json"""
import argparse, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "aq005"))
import score as g5  # noqa: E402
PRIMARY = ("functional", "interaction", "error_states")


def score_one(task, probe_rec, extra_rec, beh_rec):
    ev = g5.evaluate(task, probe_rec, extra_rec)
    gates_ok = [g for g in g5.GATES if ev[g][0]]
    checks = beh_rec["checks"]
    dims = {}
    for k, v in checks.items():
        d = dims.setdefault(v["dim"], [0, 0]); d[1] += 1; d[0] += 1 if v["ok"] else 0
    pp = sum(d[0] for k, d in dims.items() if k in PRIMARY); pt = sum(d[1] for k, d in dims.items() if k in PRIMARY)
    sp = sum(d[0] for k, d in dims.items() if k not in PRIMARY) + len(gates_ok); st = sum(d[1] for k, d in dims.items() if k not in PRIMARY) + len(g5.GATES)
    return {"task": task["id"], "primary": round(pp / pt, 6) if pt else 0.0, "secondary": round(sp / st, 6), "primary_counts": [pp, pt], "secondary_counts": [sp, st],
            "dims": dict(sorted(dims.items())), "gates_passed": len(gates_ok), "failed_gates": [g for g in g5.GATES if not ev[g][0]],
            "failed_checks": sorted(k for k, v in checks.items() if not v["ok"]), "check_msgs": {k: v["msg"] for k, v in checks.items() if not v["ok"]},
            "gate_detail": {g: ev[g][1] for g in g5.GATES if not ev[g][0]}, "sha256": beh_rec["sha256"], "probe_sha256": probe_rec["sha256"]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    for k in ("probe", "extra", "behavior", "map", "out"): ap.add_argument("--" + k, required=True)
    ap.add_argument("--tasks", nargs="+", required=True)
    a = ap.parse_args(argv)
    probe = json.load(open(a.probe)); extra = json.load(open(a.extra)); beh = json.load(open(a.behavior)); mp = json.load(open(a.map))
    tasks = {t["id"]: t for f in a.tasks for t in json.load(open(f))["tasks"]}
    res = {}
    for aid, rec in probe["artifacts"].items():
        r = score_one(tasks[mp[aid]], rec, extra[aid], beh[aid])
        if r["sha256"] != rec["sha256"]: r["hash_mismatch"] = True
        res[aid] = r
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True)
    print(json.dumps({k: [v["primary"], v["secondary"]] for k, v in sorted(res.items())}))


if __name__ == "__main__":
    sys.exit(main())
