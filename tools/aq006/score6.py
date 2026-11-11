"""AQ-006 scorer. artifact_score = (behavior checks passed + gates passed) / (n_checks + 10).
Reuses AQ-005 gate evaluator. Missing artifact => score 0 (computed by stats.py, not here). INTERNAL evidence.
Usage: python3 score6.py --probe P --extra E --behavior B --tasks T [T2 ...] --map map.json --out scores.json"""
import argparse, json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "aq005"))
import score as g5  # noqa: E402


def score_one(task, probe_rec, extra_rec, beh_rec):
    ev = g5.evaluate(task, probe_rec, extra_rec)
    gates_ok = [g for g in g5.GATES if ev[g][0]]
    checks = beh_rec["checks"]
    passed = [k for k, v in checks.items() if v["ok"]]
    dims = {}
    for k, v in checks.items():
        d = dims.setdefault(v["dim"], [0, 0]); d[1] += 1; d[0] += 1 if v["ok"] else 0
    n = len(checks) + len(g5.GATES)
    return {"task": task["id"], "score": round((len(passed) + len(gates_ok)) / n, 6), "checks_passed": len(passed), "checks_total": len(checks),
            "gates_passed": len(gates_ok), "failed_checks": sorted(k for k in checks if not checks[k]["ok"]),
            "failed_gates": [g for g in g5.GATES if not ev[g][0]], "functional_all_pass": all(v["ok"] for v in checks.values()),
            "dims": {k: v for k, v in sorted(dims.items())}, "check_msgs": {k: v["msg"] for k, v in checks.items() if not v["ok"]},
            "gate_detail": {g: ev[g][1] for g in g5.GATES if not ev[g][0]}, "sha256": beh_rec["sha256"]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    for k in ("probe", "extra", "behavior", "map", "out"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--tasks", nargs="+", required=True)
    a = ap.parse_args(argv)
    probe = json.load(open(a.probe)); extra = json.load(open(a.extra)); beh = json.load(open(a.behavior)); mp = json.load(open(a.map))
    tasks = {}
    for f in a.tasks:
        for t in json.load(open(f))["tasks"]:
            tasks[t["id"]] = t
    res = {}
    for aid, rec in probe["artifacts"].items():
        r = score_one(tasks[mp[aid]], rec, extra[aid], beh[aid])
        if r["sha256"] != rec["sha256"]:
            r["hash_mismatch"] = True
        res[aid] = r
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True)
    print(json.dumps({k: v["score"] for k, v in sorted(res.items())}))


if __name__ == "__main__":
    sys.exit(main())
