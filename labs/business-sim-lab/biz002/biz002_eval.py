"""BIZ-002 ACC/SEL evaluation. Frozen stats: paired bootstrap 10000 resamples RNG 20261111; exact one-sided sign-flip over paired diffs."""
import json, random, itertools, statistics, sys
R = "/home/aipc/biz002run/results/"
def load(f): return {json.loads(l)["seed"]: json.loads(l) for l in open(R + f)}
def stats(phase):
    P = {a: load(f"{phase}_{a}.jsonl") for a in ("B0", "N", "B1", "B2")}
    seeds = sorted(P["B1"])
    d = [P["B2"][s]["profit"] - P["B1"][s]["profit"] for s in seeds]
    rng = random.Random(20261111)
    boots = sorted(sum(rng.choice(d) for _ in d) / len(d) for _ in range(10000))
    lo, hi = boots[249], boots[9749]
    obs = sum(d) / len(d)
    n = len(d); cnt = 0
    for signs in itertools.product((1, -1), repeat=n):
        if sum(s * x for s, x in zip(signs, d)) / n >= obs - 1e-12: cnt += 1
    p = cnt / 2 ** n
    mean = {a: sum(r["profit"] for r in P[a].values()) / n for a in P}
    b1 = mean["B1"]
    reg = [s for s in seeds if P["B2"][s]["profit"] < P["B1"][s]["profit"] - 0.15 * abs(P["B1"][s]["profit"])]
    viol = {a: sum(1 for r in P[a].values() if r["violations"] > 0) for a in P}
    res = {a: sum(r["resource"] for r in P[a].values()) for a in P}
    return {"phase": phase, "seeds": seeds, "mean_profit": mean, "diffs": dict(zip(seeds, d)), "mean_diff": obs,
            "mean_diff_pct_of_B1": 100 * obs / abs(b1), "bootstrap95": [lo, hi], "signflip_p_one_sided": p,
            "wins_B2": sum(1 for x in d if x > 0), "seeds_more_than_15pct_below_B1": reg, "violation_seeds": viol,
            "std_profit": {a: statistics.pstdev([r["profit"] for r in P[a].values()]) for a in P}, "resource_units": res,
            "min_cash": {a: min(r["min_cash"] for r in P[a].values()) for a in P},
            "B2_vs_B0_pct": 100 * (mean["B2"] - mean["B0"]) / abs(mean["B0"]),
            "N_vs_B1_pct": 100 * (mean["N"] - b1) / abs(b1)}
if __name__ == "__main__":
    out = {ph: stats(ph) for ph in ("sel", "acc")}
    print(json.dumps(out, indent=1, sort_keys=True))
