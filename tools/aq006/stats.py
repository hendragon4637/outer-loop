"""AQ-006 pre-registered statistics. rows: [{"arm","task","rep","score","func_pass"(bool)}]. Missing (arm,task,rep) must be present with score 0.
Usage: python3 stats.py rows.json --a2 A2 --base A0 --out stats.json. INTERNAL evidence; no acceptance claim."""
import json, random, sys, argparse
from collections import defaultdict

TH = {"min_mean_diff": 0.05, "min_tasks_positive": 3, "max_task_regression": -0.05, "neg_margin": 0.10, "ceiling": 0.95, "boot_n": 10000, "seed": 20261111}


def task_means(rows, arm):
    d = defaultdict(list)
    for r in rows:
        if r["arm"] == arm:
            d[r["task"]].append(r["score"])
    return {t: sum(v) / len(v) for t, v in d.items()}


def paired(rows, a, b):
    ma, mb = task_means(rows, a), task_means(rows, b)
    ts = sorted(set(ma) & set(mb))
    return {t: ma[t] - mb[t] for t in ts}


def boot_ci(diffs, n=TH["boot_n"], seed=TH["seed"]):
    rng = random.Random(seed); v = list(diffs.values()); k = len(v)
    ms = sorted(sum(rng.choice(v) for _ in range(k)) / k for _ in range(n))
    return ms[int(0.025 * n)], ms[int(0.975 * n) - 1]


def verdict(rows, a2="A2", base="A0", neg="N"):
    d = paired(rows, a2, base); mean = sum(d.values()) / len(d); lo, hi = boot_ci(d)
    base_mean = sum(task_means(rows, base).values()) / len(task_means(rows, base))
    out = {"per_task_diff": d, "mean_diff": mean, "ci95": [lo, hi], "base_mean": base_mean,
           "tasks_positive": sum(1 for x in d.values() if x > 0), "worst_task_diff": min(d.values())}
    c = {"mean_diff>=0.05": mean >= TH["min_mean_diff"], "tasks_positive>=3": out["tasks_positive"] >= TH["min_tasks_positive"],
         "no_task_regression": out["worst_task_diff"] > TH["max_task_regression"], "ci_lower>0": lo > 0}
    out["criteria"] = c
    if base_mean > TH["ceiling"]:
        out["verdict"] = "INCONCLUSIVE_CEILING"
    else:
        out["verdict"] = "SUPPORTED_PROVISIONAL" if all(c.values()) else ("NOT_SUPPORTED" if mean <= 0 else "PARTIAL_NOT_MET")
    if neg:
        dn = paired(rows, neg, base)
        if dn:
            out["neg_control_mean_diff_vs_A0"] = sum(dn.values()) / len(dn)
            out["neg_control_degrades>=0.10"] = out["neg_control_mean_diff_vs_A0"] <= -TH["neg_margin"]
    return out


def arm_table(rows):
    arms = sorted({r["arm"] for r in rows}); t = {}
    for a in arms:
        rs = [r for r in rows if r["arm"] == a]
        t[a] = {"n": len(rs), "mean_score": sum(r["score"] for r in rs) / len(rs), "func_pass_rate": sum(1 for r in rs if r.get("func_pass")) / len(rs),
                "per_task": task_means(rows, a)}
    return t


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("rows"); ap.add_argument("--a2", default="A2"); ap.add_argument("--base", default="A0"); ap.add_argument("--out", required=True)
    a = ap.parse_args(); rows = json.load(open(a.rows))
    res = {"thresholds": TH, "arms": arm_table(rows), "primary": verdict(rows, a.a2, a.base)}
    if any(r["arm"] == "A1" for r in rows):
        res["A1_vs_A0"] = {"per_task": paired(rows, "A1", a.base)}
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True); print(res["primary"]["verdict"], round(res["primary"]["mean_diff"], 4))
