"""Mesa market-economy experiment: synthetic customers, two scripted competitors, demand shocks, three business policies.

Seed-controlled and paired: every policy sees the same customers, competitors and demand path for a given seed (the demand RNG is
independent of the policy). Profit/revenue come only from this synthetic model; costs are explicit model parameters, not calibrated.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics as st
import time
from pathlib import Path

import mesa

DAYS, N_CUST, UNIT_COST, FIXED, HOLD, START_CASH, CASH_FLOOR = 30, 60, 5.5, 20.0, 0.2, 500.0, 25.0
POLICIES = {
    "static": {"price": 8.5, "stock": 22},
    "adaptive": {"price_margin": 1.8, "price_lo": 7.0, "price_hi": 10.0, "cover": 1.15, "stock_lo": 8, "stock_hi": 30},
    "aggressive": {"price": 7.0, "stock": 30},
}


class Seller(mesa.Agent):
    def __init__(self, model, name, price, quality, capacity):
        super().__init__(model); self.name, self.price, self.quality, self.capacity, self.sold = name, price, quality, capacity, 0


class Customer(mesa.Agent):
    def __init__(self, model, budget, qw):
        super().__init__(model); self.budget, self.qw = budget, qw


class Market(mesa.Model):
    def __init__(self, seed: int, policy: str):
        super().__init__(seed=seed)
        self.pol = POLICIES[policy]; self.pname = policy; self.day = 0
        env = random.Random(seed * 7919 + 1)  # policy-independent environment stream (customers, shocks)
        self.customers = [Customer(self, env.uniform(6, 16), env.uniform(8, 18)) for _ in range(N_CUST)]
        self.rivals = [Seller(self, "rival_value", 6.5, 0.60, 25), Seller(self, "rival_premium", 11.0, 0.92, 18)]
        self.us = Seller(self, "us", 8.5, 0.75, 0)
        self.demand = []
        shock_start = env.randrange(8, 20)
        for d in range(DAYS):
            f = env.uniform(0.75, 1.2) * (0.6 if shock_start <= d < shock_start + 5 else 1.0)  # 5-day demand shock
            self.demand.append(env.sample(range(N_CUST), k=min(N_CUST, max(1, int(N_CUST * f)))))
        self.cash, self.min_cash, self.rev, self.cost, self.missed, self.ordered, self.viol_days = START_CASH, START_CASH, 0.0, 0.0, 0, 0, 0
        self.ema = 15.0

    def _policy_today(self):
        p = self.pol
        if self.pname == "adaptive":
            price = min(p["price_hi"], max(p["price_lo"], min(r.price for r in self.rivals) + p["price_margin"]))
            stock = int(min(p["stock_hi"], max(p["stock_lo"], math.ceil(self.ema * p["cover"]))))
            return price, stock
        return p["price"], p["stock"]

    def step(self):
        price, stock = self._policy_today()
        stock = min(stock, int(max(0.0, self.cash - FIXED) // UNIT_COST))  # cannot order beyond cash
        self.us.price, self.us.capacity, self.us.sold = price, stock, 0
        for r in self.rivals:
            r.sold = 0
        self.cash -= stock * UNIT_COST + FIXED; self.cost += stock * UNIT_COST + FIXED; self.ordered += stock
        for i in self.demand[self.day]:
            c = self.customers[i]
            opts = [s for s in (self.us, *self.rivals) if s.price <= c.budget and s.sold < s.capacity]
            if not opts:
                self.missed += 1; continue
            s = max(opts, key=lambda s: (c.qw * s.quality - s.price, -s.price, s.name))
            s.sold += 1
            if s is self.us:
                self.cash += s.price; self.rev += s.price
        leftover = self.us.capacity - self.us.sold
        self.cash -= leftover * HOLD; self.cost += leftover * HOLD
        self.ema = 0.7 * self.ema + 0.3 * self.us.sold
        self.min_cash = min(self.min_cash, self.cash)
        self.viol_days += 1 if self.cash < CASH_FLOOR else 0
        self.day += 1


def run_one(seed: int, policy: str) -> dict:
    m = Market(seed, policy)
    for _ in range(DAYS):
        m.step()
    return {"seed": seed, "policy": policy, "revenue": round(m.rev, 2), "cost": round(m.cost, 2), "profit": round(m.rev - m.cost, 2),
            "min_cash": round(m.min_cash, 2), "violations": m.viol_days, "resource": m.ordered, "missed_demand": m.missed}


def boot(diffs, rs=20261111, n=10000):
    r = random.Random(rs); k = len(diffs)
    ms = sorted(st.mean([diffs[r.randrange(k)] for _ in range(k)]) for _ in range(n))
    return [round(ms[int(.025 * n)], 2), round(ms[int(.975 * n)], 2)]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--seeds", default=",".join(str(s) for s in range(1, 21))); ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(); seeds = [int(s) for s in a.seeds.split(",")]; t0 = time.perf_counter()
    rows = [run_one(s, p) for p in POLICIES for s in seeds]
    by = {p: [r for r in rows if r["policy"] == p] for p in POLICIES}
    summ = {p: {"mean_profit": round(st.mean(r["profit"] for r in v), 2), "mean_revenue": round(st.mean(r["revenue"] for r in v), 2), "mean_missed": round(st.mean(r["missed_demand"] for r in v), 2),
                "violation_seed_share": sum(1 for r in v if r["violations"]) / len(v), "min_cash_min": min(r["min_cash"] for r in v)} for p, v in by.items()}
    cmp_ = {}
    for p in ("adaptive", "aggressive"):
        d = [y["profit"] - x["profit"] for x, y in zip(by["static"], by[p])]
        cmp_[f"{p}_minus_static"] = {"mean": round(st.mean(d), 2), "ci95": boot(d), "wins": sum(1 for x in d if x > 0), "n": len(d)}
    out = {"schema_version": 1, "simulator": {"id": "mesa", "version": mesa.__version__}, "scenario_id": "mesa-market-policies-v1", "seed": seeds[0], "seeds": seeds, "start_state": {"seeds": len(seeds), "policies": list(POLICIES)}, "end_state": {"summary": summ, "paired_vs_static": cmp_}, "simulated_revenue": None, "simulated_costs": None, "simulated_profit_loss": None, "resource_utilization": None,
           "policies": POLICIES, "summary": summ, "paired_vs_static": cmp_, "status": "success", "execution_time_seconds": round(time.perf_counter() - t0, 3),
           "limitations": ["synthetic customers/competitors, uncalibrated cost parameters", "profit is simulated within this model only", "policies authored by the Principal; not independent"]}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n"); a.out.with_suffix(".rows.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print(json.dumps({"summary": summ, "paired_vs_static": cmp_}, sort_keys=True))


if __name__ == "__main__":
    main()
