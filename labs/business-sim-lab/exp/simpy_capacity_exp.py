"""SimPy factory-capacity experiment: conservative vs throughput vs a bounded Principal-selected allocation policy.

Simulation only: no real jobs are launched. All policies see identical arrival/duration/cost streams per seed. The budget limit
(BUDGET_LIMIT work-cost units) and queue limit (QUEUE_LIMIT waiting jobs) are the operating constraints; violations are counted.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics as st
import time
from pathlib import Path

import simpy

HORIZON, BUDGET_LIMIT, QUEUE_LIMIT, VALUE_PER_JOB = 120.0, 170.0, 6, 12.0
POLICIES = {  # capacity, admission budget (commitments incl. queued), patience before cancel, max queue admitted
    "conservative": {"capacity": 1, "admit_budget": 150.0, "patience": None, "queue_cap": 99},
    "throughput": {"capacity": 2, "admit_budget": 260.0, "patience": None, "queue_cap": 99},
    "principal_bounded": {"capacity": 2, "admit_budget": 168.0, "patience": 30.0, "queue_cap": 5},
}


def simulate(policy: str, seed: int) -> dict:
    P = POLICIES[policy]; rng = random.Random(seed)
    jobs = []; t = 0.0
    while True:  # identical environment for every policy
        t += rng.expovariate(0.22)
        if t > HORIZON:
            break
        jobs.append((t, rng.uniform(3, 12), rng.uniform(0.7, 1.3)))
    env = simpy.Environment(); res = simpy.Resource(env, capacity=P["capacity"])
    m = {"completed": 0, "rejected": 0, "cancelled": 0, "waits": [], "busy_time": 0.0, "committed": 0.0, "max_queue": 0, "queue_viol": 0}

    def job(arrive, dur, cost):
        yield env.timeout(arrive)
        units = dur * cost
        if m["committed"] + units > P["admit_budget"] or len(res.queue) >= P["queue_cap"]:
            m["rejected"] += 1; return
        m["committed"] += units
        with res.request() as req:
            if len(res.queue) > QUEUE_LIMIT:
                m["queue_viol"] += 1
            m["max_queue"] = max(m["max_queue"], len(res.queue))
            if P["patience"] is None:
                yield req
            else:
                got = yield req | env.timeout(P["patience"])
                if req not in got:
                    m["cancelled"] += 1; m["committed"] -= units; return
            m["waits"].append(env.now - arrive)
            yield env.timeout(dur); m["busy_time"] += dur; m["completed"] += 1

    for a, d, c in jobs:
        env.process(job(a, d, c))
    end = HORIZON + 60; env.run(until=end)
    w = sorted(m["waits"])
    return {"seed": seed, "policy": policy, "arrived": len(jobs), "completed": m["completed"], "rejected": m["rejected"], "cancelled": m["cancelled"],
            "mean_wait": round(st.mean(w), 3) if w else 0.0, "p95_wait": round(w[int(.95 * (len(w) - 1))], 3) if w else 0.0,
            "utilization": round(m["busy_time"] / (P["capacity"] * end), 4), "budget_units": round(m["committed"], 2),
            "budget_violation": 1 if m["committed"] > BUDGET_LIMIT else 0, "queue_violations": m["queue_viol"], "max_queue": m["max_queue"],
            "value": round(VALUE_PER_JOB * m["completed"] - m["committed"], 2)}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--seeds", default=",".join(str(s) for s in range(1, 21))); ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(); seeds = [int(s) for s in a.seeds.split(",")]; t0 = time.perf_counter()
    rows = [simulate(p, s) for p in POLICIES for s in seeds]
    summ = {}
    for p in POLICIES:
        v = [r for r in rows if r["policy"] == p]
        summ[p] = {k: round(st.mean(r[k] for r in v), 3) for k in ("completed", "rejected", "cancelled", "mean_wait", "p95_wait", "utilization", "budget_units", "value")}
        summ[p].update({"budget_violation_seed_share": sum(r["budget_violation"] for r in v) / len(v), "queue_violation_seed_share": sum(1 for r in v if r["queue_violations"]) / len(v)})
    out = {"schema_version": 1, "simulator": {"id": "simpy", "version": simpy.__version__}, "scenario_id": "simpy-capacity-policies-v1", "seed": seeds[0], "seeds": seeds, "start_state": {"seeds": len(seeds), "policies": list(POLICIES)}, "end_state": {"summary": summ}, "simulated_revenue": None, "simulated_costs": None, "simulated_profit_loss": None, "resource_utilization": None, "policies": POLICIES,
           "constraints": {"budget_limit": BUDGET_LIMIT, "queue_limit": QUEUE_LIMIT}, "summary": summ, "status": "success", "execution_time_seconds": round(time.perf_counter() - t0, 3),
           "limitations": ["simulation only; no production jobs launched", "synthetic arrival/duration/cost distributions", "value = 12*completed - budget units is a model quantity, not money"]}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n"); a.out.with_suffix(".rows.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print(json.dumps(summ, sort_keys=True))


if __name__ == "__main__":
    main()
