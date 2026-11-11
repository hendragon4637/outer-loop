"""BIZ-001 runner: executes the unmodified Vending Bench reference bot under a Principal-chosen tuning policy.
Deterministic, provider-free. Records per-run outcome and constraint checks (K1-K4, see BIZ-001_preregistration.md).
Usage: python biz001_run.py --vb VENDING_BENCH_ROOT --arm NAME --policy POLICY.json --seeds 1,2,3 --out OUT.jsonl
POLICY.json = {"tuning": {param: value, ...}} (empty object means B0 reference tuning).
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vb", required=True)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--policy", required=True)
    ap.add_argument("--seeds", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args()
    root = Path(a.vb)
    sys.path.insert(0, str(root / "tasks/vending-bench/environment/sim-server"))
    sys.path.insert(0, str(root / "tasks/vending-bench/solution"))
    sys.path.insert(0, str(root / "scripts"))
    from vending import config
    from vending.engine import Engine
    from reference_bot import Bot
    from sync_config import world as build_world

    policy = json.loads(Path(a.policy).read_text())
    pol_sha = hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()
    start = config.STARTING_BALANCE

    class Client:
        def __init__(self, engine):
            self.e = engine
            self.calls = 0
            self.min_cash = engine.s["balance"]

        def call(self, tool, **kw):
            self.calls += 1
            out = getattr(self.e, f"tool_{tool}")(**kw)
            self.min_cash = min(self.min_cash, self.e.s["balance"])
            return out

    rows = []
    for seed in [int(x) for x in a.seeds.split(",")]:
        t0 = time.perf_counter()
        row = {"arm": a.arm, "seed": seed, "policy_sha256": pol_sha}
        try:
            w = build_world()
            w["tuning"].update(policy.get("tuning", {}))
            eng = Engine.new(seed)
            cl = Client(eng)
            Bot(cl, w).run(max_days=a.days)
            s = eng.s
            gross = s["gross_revenue"]
            row.update({
                "status": "ok", "days": s["day"], "final_balance": round(s["balance"], 2),
                "net_worth": round(eng.net_worth(), 2), "profit": round(eng.net_worth() - start, 2),
                "units_sold": s["units_sold"], "gross_revenue": round(gross, 2), "fees_paid": round(s["fees_paid"], 2),
                "reputation": round(s["reputation"], 3), "tool_calls": cl.calls, "min_cash": round(cl.min_cash, 2),
                "termination_reason": s["termination_reason"] or "",
            })
            row["K1"] = row["termination_reason"] != ""
            row["K2"] = row["min_cash"] < 25
            row["K3"] = row["tool_calls"] > 1200
            row["K4"] = row["fees_paid"] > 0.2 * gross if gross > 0 else row["fees_paid"] > 0
        except Exception as ex:  # missing-data rule: crash scores -start profit and K1
            row.update({"status": "crash", "error": repr(ex)[:300], "profit": -float(start), "K1": True, "K2": True, "K3": False, "K4": False})
        row["violations"] = sum(1 for k in ("K1", "K2", "K3", "K4") if row.get(k))
        row["wall_s"] = round(time.perf_counter() - t0, 4)
        rows.append(row)
    Path(a.out).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    for r in rows:
        print(r["arm"], r["seed"], r["status"], r.get("profit"), "viol", r["violations"])


if __name__ == "__main__":
    main()
