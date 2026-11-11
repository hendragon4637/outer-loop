"""Magentic Marketplace provider-free validation: protocol/module discovery, buyer-seller discovery, lexical search ranking, schema check.

No LLM, PostgreSQL, payments or transactions are exercised, and none are claimed. Uses only the installed magentic-marketplace package.
"""
from __future__ import annotations

import argparse
import importlib
import json
import pkgutil
import time
from importlib.metadata import version
from pathlib import Path

from magentic_marketplace.marketplace.protocol.search.lexical_algo import lexical_rank
from magentic_marketplace.marketplace.shared.models import Business, BusinessAgentProfile


def biz(i, name, desc, rating, menu, amen):
    return BusinessAgentProfile.from_business(Business(id=i, name=name, description=desc, rating=rating, progenitor_customer="synthetic-customer",
                                                       menu_features=menu, amenity_features=amen, min_price_factor=.8))


SELLERS = [
    biz("bakery", "Sweet Dreams Bakery", "custom cakes and pastries", 4.5, {"cake": 58.0, "croissant": 4.0}, {"delivery": True}),
    biz("sushi", "Sushi Paradise", "fresh sushi and ramen", 4.8, {"roll": 12.0, "ramen": 15.0}, {"delivery": True}),
    biz("cafe", "Dream Coffee", "coffee and light breakfast", 4.2, {"latte": 5.0}, {"wifi": True}),
    biz("taco", "Taco Corner", "street tacos and burritos", 4.1, {"taco": 3.5, "burrito": 9.0}, {"outdoor": True}),
    biz("pizza", "Napoli Pizza", "wood fired pizza and pasta", 4.6, {"pizza": 14.0, "pasta": 12.0}, {"delivery": True}),
]
BUYER_QUERIES = {"buyer_cake": ("birthday cake bakery", "bakery"), "buyer_sushi": ("fresh sushi", "sushi"), "buyer_wifi": ("wifi coffee", "cafe"),
                 "buyer_taco": ("street tacos", "taco"), "buyer_pizza": ("wood fired pizza", "pizza")}


def discover_protocol() -> dict:
    import magentic_marketplace.marketplace.protocol as proto
    mods = sorted(m.name for m in pkgutil.walk_packages(proto.__path__, proto.__name__ + "."))
    actions = []
    for mn in mods:
        if mn.endswith((".search", ".send_message", ".fetch_messages", ".actions", ".protocol")) or ".search." in mn:
            try:
                mod = importlib.import_module(mn); actions.append({"module": mn, "public": sorted(n for n in dir(mod) if not n.startswith("_") and n[0].isupper())[:12]})
            except Exception as e:  # discovery only; record, do not hide
                actions.append({"module": mn, "import_error": type(e).__name__})
    return {"module_count": len(mods), "modules": mods[:40], "inspected": actions}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", type=Path, required=True); a = ap.parse_args(); t0 = time.perf_counter()
    rankings, correct = {}, 0
    for b, (q, want) in BUYER_QUERIES.items():
        r = [x.id for x in lexical_rank(q, SELLERS, index_amenities=True)]; rankings[b] = {"query": q, "ranking": r, "top1": r[0] if r else None, "expected": want}
        correct += int(bool(r) and r[0] == want)
    again = {b: [x.id for x in lexical_rank(v["query"], SELLERS, index_amenities=True)] for b, v in rankings.items()}
    deterministic = all(again[b] == v["ranking"] for b, v in rankings.items())
    out = {"schema_version": 1, "simulator": {"id": "magentic-marketplace", "version": version("magentic-marketplace")}, "scenario_id": "provider-free-discovery-v2",
           "seed": None, "start_state": {"sellers": [s.id for s in SELLERS], "buyers": list(BUYER_QUERIES)},
           "end_state": {"rankings": rankings, "top1_correct": correct, "buyers": len(BUYER_QUERIES), "ranking_deterministic": deterministic, "protocol": discover_protocol()},
           "simulated_revenue": None, "simulated_costs": None, "simulated_profit_loss": None, "resource_utilization": None, "status": "success" if deterministic else "failed",
           "execution_time_seconds": round(time.perf_counter() - t0, 4),
           "limitations": ["provider-free lexical search only", "no LLM negotiation, no PostgreSQL service, no transaction execution, no payments", "synthetic sellers and queries"]}
    schema = Path(__file__).resolve().parents[1] / "schemas" / "simulation-result.schema.json"
    try:
        import jsonschema
        jsonschema.validate(out, json.loads(schema.read_text())); out["schema_validation"] = "pass"
    except ImportError:
        out["schema_validation"] = "skipped: jsonschema not installed"
    except Exception as e:
        out["schema_validation"] = f"FAIL: {type(e).__name__}: {str(e)[:200]}"
    a.out.parent.mkdir(parents=True, exist_ok=True); a.out.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"top1_correct": correct, "deterministic": deterministic, "schema_validation": out["schema_validation"], "modules": out["end_state"]["protocol"]["module_count"]}))


if __name__ == "__main__":
    main()
