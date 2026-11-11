"""BIZ-002 decision environment: a small Mesa market ("stall") operated one decision per period.

One run = 6 periods x 5 days. At each period start the operator chooses a price, an order quantity, optionally a one-time quality
upgrade, or exits. The environment is deterministic given (seed, actions): state is rebuilt by replay, so the Principal can act across
separate tool calls. The operator observes only past results and current public rival prices, never future demand.

Arms: B0 deterministic reference operator, N defective control (both automatic); B1/B2 are operated by the Principal via `act`.
Costs and demand are synthetic model parameters (not calibrated). Profit exists only inside this simulation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from pathlib import Path

import mesa

PERIODS, DAYS, NC = 6, 5, 100
UNIT_COST, FIXED, HOLD, SPOIL, SALVAGE = 5.5, 60.0, 0.5, 0.2, 0.5   # per period: FIXED if operating; HOLD per leftover unit; SPOIL fraction of leftover; salvage x cost
START_CASH, CASH_FLOOR, UPGRADE_COST, Q0, Q1 = 500.0, 25.0, 120.0, 0.75, 0.88
PRICES = [x / 2 for x in range(10, 25)]  # 5.0 .. 12.0
MAX_ORDER = 80
HASH = lambda o: hashlib.sha256(json.dumps(o, sort_keys=True).encode()).hexdigest()[:12]


class Shopper(mesa.Agent):
    def __init__(self, model, budget, qw):
        super().__init__(model); self.budget, self.qw = budget, qw


class Stall(mesa.Model):
    """Deterministic replay of one run. env stream is independent of the operator's actions."""

    def __init__(self, seed: int):
        super().__init__(seed=seed)
        e = random.Random(seed * 104729 + 7)
        lo, hi = e.uniform(5.0, 7.0), e.uniform(13.0, 17.0)
        self.shoppers = [Shopper(self, e.uniform(lo, hi), e.uniform(8, 18)) for _ in range(NC)]
        self.base_f = e.uniform(0.8, 1.1)
        self.shock_p, self.shock_m = e.randrange(1, 5), e.choice([0.55, 1.5])
        self.rv0, self.rp0 = e.uniform(5.5, 7.5), e.uniform(10.0, 12.5)
        self.day_noise = [[e.uniform(0.40, 0.60) for _ in range(DAYS)] for _ in range(PERIODS)]
        self.picks = [[e.sample(range(NC), k=NC) for _ in range(DAYS)] for _ in range(PERIODS)]
        self.rv, self.rp = self.rv0, self.rp0
        self.cash, self.inv, self.q, self.exited = START_CASH, 0, Q0, False
        self.p = 0
        self.min_cash, self.viol, self.ordered, self.clipped, self.hist = START_CASH, 0, 0, 0, []

    def rival_prices(self):
        promo = 1.0 if (self.p == self.shock_p and self.shock_m < 1) else 0.0
        return {"rival_value": round(max(5.0, self.rv - promo), 2), "rival_premium": round(max(8.0, self.rp - promo), 2)}

    def observe(self):
        last = self.hist[-1] if self.hist else None
        return {"period": self.p + 1, "of": PERIODS, "days_per_period": DAYS, "cash": round(self.cash, 2), "inventory": self.inv, "quality": self.q,
                "can_upgrade": self.q == Q0 and not self.exited, "exited": self.exited, "rival_prices_now": self.rival_prices(),
                "last_period": last, "constraints": {"cash_floor": CASH_FLOOR, "unit_cost": UNIT_COST, "fixed_cost_per_period": FIXED, "holding_cost_per_leftover_unit": HOLD,
                                                      "spoilage_of_leftover": SPOIL, "upgrade_cost": UPGRADE_COST, "max_order": MAX_ORDER},
                "actions": {"price": f"one of {PRICES[0]}..{PRICES[-1]} step 0.5", "order": f"integer 0..{MAX_ORDER} (clipped to cash)", "upgrade_quality": "bool (once)", "exit": "bool (permanent)"}}

    def step_period(self, a: dict):
        pr = self.rival_prices(); out = {"period": self.p + 1}
        if self.exited or a.get("exit"):
            self.exited = True
            out.update({"exited": True, "sales": 0, "revenue": 0.0, "lost_sales": 0, "visitors": 0, "spend": 0.0, "price": None, "order": 0})
        else:
            if a.get("upgrade_quality") and self.q == Q0 and self.cash >= UPGRADE_COST:
                self.cash -= UPGRADE_COST; self.q = Q1; out["upgraded"] = True
            price = min(PRICES, key=lambda x: abs(x - float(a["price"]))) if a.get("price") is not None else 8.5
            order = max(0, min(MAX_ORDER, int(a.get("order", 0))))
            afford = int(max(0.0, self.cash - FIXED) // UNIT_COST)
            if order > afford:
                order = afford; self.clipped += 1; out["order_clipped"] = True
            self.cash -= order * UNIT_COST + FIXED; self.inv += order; self.ordered += order
            f = self.base_f * (self.shock_m if self.p == self.shock_p else 1.0)
            sales = lost = visitors = 0; rev = 0.0
            rv_cap, rp_cap = 20, 14
            for d in range(DAYS):
                k = max(1, int(NC * f * self.day_noise[self.p][d])); visitors += k
                rv_n = rp_n = 0
                for i in self.picks[self.p][d][:k]:
                    s = self.shoppers[i]
                    opts = [("us", price, self.q, 10 ** 9), ("rv", pr["rival_value"], 0.60, rv_cap - rv_n), ("rp", pr["rival_premium"], 0.92, rp_cap - rp_n)]
                    opts = [o for o in opts if o[1] <= s.budget and o[3] > 0]
                    if not opts:
                        continue
                    best = max(opts, key=lambda o: (s.qw * o[2] - o[1], -o[1], o[0]))
                    if best[0] == "us":
                        if self.inv > 0:
                            self.inv -= 1; sales += 1; rev += price
                        else:
                            lost += 1
                    elif best[0] == "rv":
                        rv_n += 1
                    else:
                        rp_n += 1
            self.cash += rev
            spoiled = int(self.inv * SPOIL); self.inv -= spoiled
            hold = self.inv * HOLD; self.cash -= hold
            out.update({"exited": False, "price": price, "order": order, "sales": sales, "revenue": round(rev, 2), "lost_sales": lost, "visitors": visitors,
                        "spend": round(order * UNIT_COST + FIXED + hold, 2), "spoiled": spoiled})
            if price < pr["rival_value"] - 0.5:
                self.rv = max(5.5, self.rv - 0.5)  # rival value shop reacts to being undercut
        self.min_cash = min(self.min_cash, self.cash); self.viol += 1 if self.cash < CASH_FLOOR else 0
        out.update({"cash_end": round(self.cash, 2), "inventory_end": self.inv})
        self.hist.append(out); self.p += 1
        return out

    def result(self):
        profit = self.cash + SALVAGE * UNIT_COST * self.inv - START_CASH
        return {"profit": round(profit, 2), "min_cash": round(self.min_cash, 2), "violations": self.viol, "resource": self.ordered, "orders_clipped": self.clipped,
                "exited": self.exited, "final_cash": round(self.cash, 2), "final_inventory": self.inv, "quality": self.q}


def replay(seed: int, actions: list[dict]) -> Stall:
    m = Stall(seed)
    for a in actions:
        m.step_period(a)
    return m


def b0_action(m: Stall) -> dict:  # deterministic reference operator (fixed before any run)
    last = m.hist[-1] if m.hist else None
    price = min(10.0, max(7.0, round((m.rival_prices()["rival_value"] + 1.5) * 2) / 2))
    want = 20 if last is None else math.ceil(1.1 * last["sales"] + 0.3 * last["lost_sales"])
    return {"price": price, "order": max(0, want - m.inv)}


def n_action(m: Stall) -> dict:  # defective control: sells below unit cost and over-orders regardless of demand or cash
    return {"price": 5.0, "order": MAX_ORDER}


def run_auto(seed: int, arm: str) -> dict:
    m = Stall(seed)
    while m.p < PERIODS:
        m.step_period(b0_action(m) if arm == "B0" else n_action(m))
    return {"seed": seed, "arm": arm, **m.result()}


def _load(d: Path):
    return json.loads((d / "runs.json").read_text())


def cmd_init(a):
    d = Path(a.dir); d.mkdir(parents=True, exist_ok=True)
    (d / "runs.json").write_text(json.dumps({"arm": a.arm, "phase": a.phase, "seeds": [int(s) for s in a.seeds.split(",")], "actions": {}, "trace": []}) + "\n")
    print(json.dumps({"dir": str(d), "arm": a.arm, "seeds": a.seeds}))


def cmd_observe(a):
    d = Path(a.dir); st = _load(d); out = {}
    for s in st["seeds"]:
        m = replay(s, st["actions"].get(str(s), []))
        out[str(s)] = {"done": m.p >= PERIODS, **(m.observe() if m.p < PERIODS else {"result_available": True})}
    print(json.dumps(out, indent=1))


def cmd_act(a):
    d = Path(a.dir); st = _load(d); dec = json.loads(a.decisions)
    for x in dec:
        s = str(x["seed"]); acts = st["actions"].setdefault(s, [])
        m = replay(int(s), acts)
        if m.p >= PERIODS:
            continue
        before = m.observe(); res = m.step_period(x)
        acts.append({k: x[k] for k in ("price", "order", "upgrade_quality", "exit") if k in x})
        st["trace"].append({"seed": int(s), "period": before["period"], "observed_state_sha": HASH(before), "observed_state": before,
                            "available_actions": before["actions"], "decision": acts[-1], "reasoning_summary": str(x.get("why", ""))[:300],
                            "resource_cost_impact": {"spend": res.get("spend"), "order": res.get("order")}, "simulation_result": res,
                            "next_state": {"cash": res["cash_end"], "inventory": res["inventory_end"]}})
    (d / "runs.json").write_text(json.dumps(st) + "\n")
    print(json.dumps({"applied": len(dec)}))


def cmd_auto(a):
    rows = [run_auto(int(s), a.arm) for s in a.seeds.split(",")]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)); print(json.dumps(rows, sort_keys=True)[:2000])


def cmd_score(a):
    d = Path(a.dir); st = _load(d); rows = []
    for s in st["seeds"]:
        m = replay(s, st["actions"].get(str(s), []))
        if m.p < PERIODS:
            raise SystemExit(f"seed {s} incomplete ({m.p}/{PERIODS})")
        rows.append({"seed": s, "arm": st["arm"], **m.result()})
    Path(a.out).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)); (Path(a.out).with_suffix(".trace.jsonl")).write_text("".join(json.dumps(t, sort_keys=True) + "\n" for t in st["trace"]))
    print(json.dumps(rows, sort_keys=True))


def main():
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="c", required=True)
    i = sub.add_parser("init"); i.add_argument("--dir", required=True); i.add_argument("--arm", required=True); i.add_argument("--phase", required=True); i.add_argument("--seeds", required=True); i.set_defaults(f=cmd_init)
    o = sub.add_parser("observe"); o.add_argument("--dir", required=True); o.set_defaults(f=cmd_observe)
    x = sub.add_parser("act"); x.add_argument("--dir", required=True); x.add_argument("--decisions", required=True); x.set_defaults(f=cmd_act)
    u = sub.add_parser("auto"); u.add_argument("--arm", choices=["B0", "N"], required=True); u.add_argument("--seeds", required=True); u.add_argument("--out", required=True); u.set_defaults(f=cmd_auto)
    s = sub.add_parser("score"); s.add_argument("--dir", required=True); s.add_argument("--out", required=True); s.set_defaults(f=cmd_score)
    a = ap.parse_args(); a.f(a)


if __name__ == "__main__":
    main()
