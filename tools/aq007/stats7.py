"""AQ-007 pre-registered statistics. rows: [{"arm","task","rep","primary","secondary"}] (missing artifacts present with 0/0).
Task-level paired inference: per-task mean over replicates; bootstrap over tasks (10000, seed 20271111) + exact sign-flip permutation test.
Usage: python3 stats7.py rows.json --a X --base Y --tasks T1,T2 --out out.json [--neg N] [--prereg-profile c1|c2|a1]. INTERNAL evidence."""
import json, random, sys, argparse, itertools
from collections import defaultdict
TH = {"min_mean_diff": 0.05, "min_tasks_pos_frac": 0.75, "max_task_regression": -0.10, "sec_floor": -0.03, "neg_margin": 0.15, "ceiling": 0.90, "boot_n": 10000, "seed": 20271111, "alpha": 0.05}


def tmeans(rows, arm, key, tasks):
    d = defaultdict(list)
    for r in rows:
        if r["arm"] == arm and r["task"] in tasks: d[r["task"]].append(r[key])
    return {t: sum(v) / len(v) for t, v in d.items()}


def paired(rows, a, b, key, tasks):
    ma, mb = tmeans(rows, a, key, tasks), tmeans(rows, b, key, tasks)
    return {t: ma[t] - mb[t] for t in sorted(set(ma) & set(mb))}


def boot_ci(v, n=TH["boot_n"], seed=TH["seed"]):
    rng = random.Random(seed); v = list(v); k = len(v)
    ms = sorted(sum(rng.choice(v) for _ in range(k)) / k for _ in range(n))
    return ms[int(0.025 * n)], ms[int(0.975 * n) - 1]


def signflip_p(v):
    v = list(v); obs = sum(v) / len(v); k = len(v); c = 0; tot = 0
    for s in itertools.product((1, -1), repeat=k):
        tot += 1
        if sum(si * x for si, x in zip(s, v)) / k >= obs - 1e-12: c += 1
    return c / tot  # one-sided


def compare(rows, a, base, tasks, neg=None):
    dp = paired(rows, a, base, "primary", tasks); ds = paired(rows, a, base, "secondary", tasks)
    n = len(dp); mean = sum(dp.values()) / n; lo, hi = boot_ci(dp.values()); smean = sum(ds.values()) / n
    bm = sum(tmeans(rows, base, "primary", tasks).values()) / n
    c = {"mean_diff>=0.05": mean >= TH["min_mean_diff"], "ci_lower>0": lo > 0,
         "tasks_positive>=75%": sum(x > 0 for x in dp.values()) >= TH["min_tasks_pos_frac"] * n - 1e-9,
         "no_task_regression<=-0.10": min(dp.values()) > TH["max_task_regression"], "secondary>=-0.03": smean >= TH["sec_floor"]}
    out = {"a": a, "base": base, "n_tasks": n, "per_task_primary_diff": dp, "per_task_secondary_diff": ds, "mean_primary_diff": mean, "ci95": [lo, hi],
           "p_signflip_onesided": signflip_p(dp.values()), "mean_secondary_diff": smean, "base_primary_mean": bm, "criteria": c,
           "tasks_positive": sum(x > 0 for x in dp.values()), "worst_task_diff": min(dp.values())}
    if neg:
        dn = paired(rows, neg, base, "primary", tasks)
        if dn:
            out["neg_mean_diff_vs_base"] = sum(dn.values()) / len(dn); out["neg_control_ok"] = out["neg_mean_diff_vs_base"] <= -TH["neg_margin"]
    if bm > TH["ceiling"]: out["verdict"] = "INCONCLUSIVE_CEILING"
    elif neg and not out.get("neg_control_ok", False): out["verdict"] = "INCONCLUSIVE_NEG_CONTROL"
    elif all(c.values()): out["verdict"] = "SUPPORTED_PROVISIONAL"
    elif mean < 0.02 or out["worst_task_diff"] <= -0.20: out["verdict"] = "FAILED"
    else: out["verdict"] = "INCONCLUSIVE_PARTIAL"
    return out


def arm_table(rows):
    t = {}
    for a in sorted({r["arm"] for r in rows}):
        rs = [r for r in rows if r["arm"] == a]
        t[a] = {"n": len(rs), "primary": sum(r["primary"] for r in rs) / len(rs), "secondary": sum(r["secondary"] for r in rs) / len(rs)}
    return t


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("rows"); ap.add_argument("--a", required=True); ap.add_argument("--base", required=True)
    ap.add_argument("--tasks", required=True); ap.add_argument("--neg"); ap.add_argument("--out", required=True)
    x = ap.parse_args(); rows = json.load(open(x.rows))
    res = {"thresholds": TH, "arms": arm_table(rows), "comparison": compare(rows, x.a, x.base, set(x.tasks.split(",")), x.neg)}
    json.dump(res, open(x.out, "w"), indent=1, sort_keys=True); print(res["comparison"]["verdict"], round(res["comparison"]["mean_primary_diff"], 4))
