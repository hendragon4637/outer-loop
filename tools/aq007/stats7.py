"""AQ-007 pre-registered statistics (amendment 0, pre-freeze: two co-endpoints). rows: [{"arm","task","rep","primary","secondary"}]
(missing artifacts present with 0/0). F = "primary" = functional behaviour fraction; Q = "secondary" = quality composite
(keyboard/accessibility/responsive/text/cross checks + gates G1-G10). Task-level paired inference: per-task mean over replicates;
bootstrap over tasks (10000, seed 20271111) + exact one-sided sign-flip permutation test.
Usage: python3 stats7.py rows.json --a X --base Y --tasks T1,T2 --out out.json [--neg N]. INTERNAL evidence."""
import json, random, sys, argparse, itertools
from collections import defaultdict
TH = {"q_min_mean_diff": 0.04, "q_min_tasks_pos_frac": 0.75, "task_regression": -0.10, "f_noninferior": -0.02, "neg_margin": 0.15,
      "ceiling_q": 0.95, "ceiling_f": 0.90, "failed_q_below": 0.01, "failed_f_harm": -0.05, "failed_task": -0.20, "boot_n": 10000, "seed": 20271111}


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
    v = list(v); obs = sum(v) / len(v); k = len(v); c = tot = 0
    for s in itertools.product((1, -1), repeat=k):
        tot += 1
        if sum(si * x for si, x in zip(s, v)) / k >= obs - 1e-12: c += 1
    return c / tot


def endpoint(rows, a, base, key, tasks):
    d = paired(rows, a, base, key, tasks); n = len(d); lo, hi = boot_ci(d.values())
    return {"per_task_diff": d, "mean_diff": sum(d.values()) / n, "ci95": [lo, hi], "p_signflip_onesided": signflip_p(d.values()),
            "tasks_positive": sum(x > 0 for x in d.values()), "worst_task_diff": min(d.values()),
            "base_mean": sum(tmeans(rows, base, key, tasks).values()) / n, "n_tasks": n}


def compare(rows, a, base, tasks, neg=None):
    F = endpoint(rows, a, base, "primary", tasks); Q = endpoint(rows, a, base, "secondary", tasks); n = Q["n_tasks"]
    c = {"Q_mean_diff>=0.04": Q["mean_diff"] >= TH["q_min_mean_diff"], "Q_ci_lower>0": Q["ci95"][0] > 0,
         "Q_tasks_positive>=75%": Q["tasks_positive"] >= TH["q_min_tasks_pos_frac"] * n - 1e-9, "Q_no_task_regression": Q["worst_task_diff"] > TH["task_regression"],
         "F_noninferior(mean>=-0.02)": F["mean_diff"] >= TH["f_noninferior"], "F_no_task_regression": F["worst_task_diff"] > TH["task_regression"]}
    out = {"a": a, "base": base, "F": F, "Q": Q, "criteria": c, "F_improvement_claimable": F["base_mean"] <= TH["ceiling_f"] and F["mean_diff"] >= 0.05 and F["ci95"][0] > 0}
    nok = None
    if neg:
        nf = paired(rows, neg, base, "primary", tasks); nq = paired(rows, neg, base, "secondary", tasks)
        if nf and nq:
            out["neg_F_mean_diff"] = sum(nf.values()) / len(nf); out["neg_Q_mean_diff"] = sum(nq.values()) / len(nq)
            nok = out["neg_F_mean_diff"] <= -TH["neg_margin"] or out["neg_Q_mean_diff"] <= -TH["neg_margin"]; out["neg_control_ok"] = nok
    if Q["base_mean"] > TH["ceiling_q"]: out["verdict"] = "INCONCLUSIVE_CEILING"
    elif neg and not nok: out["verdict"] = "INCONCLUSIVE_NEG_CONTROL"
    elif all(c.values()): out["verdict"] = "SUPPORTED_PROVISIONAL"
    elif Q["mean_diff"] < TH["failed_q_below"] or F["mean_diff"] <= TH["failed_f_harm"] or min(F["worst_task_diff"], Q["worst_task_diff"]) <= TH["failed_task"]: out["verdict"] = "FAILED"
    else: out["verdict"] = "INCONCLUSIVE_PARTIAL"
    return out


def arm_table(rows):
    t = {}
    for a in sorted({r["arm"] for r in rows}):
        rs = [r for r in rows if r["arm"] == a]
        t[a] = {"n": len(rs), "F": sum(r["primary"] for r in rs) / len(rs), "Q": sum(r["secondary"] for r in rs) / len(rs)}
    return t


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("rows"); ap.add_argument("--a", required=True); ap.add_argument("--base", required=True)
    ap.add_argument("--tasks", required=True); ap.add_argument("--neg"); ap.add_argument("--out", required=True)
    x = ap.parse_args(); rows = json.load(open(x.rows))
    res = {"thresholds": TH, "arms": arm_table(rows), "comparison": compare(rows, x.a, x.base, set(x.tasks.split(",")), x.neg)}
    json.dump(res, open(x.out, "w"), indent=1, sort_keys=True); print(res["comparison"]["verdict"], round(res["comparison"]["Q"]["mean_diff"], 4), round(res["comparison"]["F"]["mean_diff"], 4))
