#!/usr/bin/env python3
import json, hashlib, sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
errors=[]
for fn in ["datasets/seed_eval_cases.v0.1.jsonl","datasets/seed_knowledge.v0.1.jsonl"]:
    seen=set(); count=0
    for n,line in enumerate((root/fn).read_text(encoding="utf-8").splitlines(),1):
        try: row=json.loads(line)
        except Exception as e: errors.append(f"{fn}:{n}: invalid JSON: {e}"); continue
        key=row.get("case_id") or row.get("knowledge_id")
        if not key: errors.append(f"{fn}:{n}: missing stable id")
        elif key in seen: errors.append(f"{fn}:{n}: duplicate id {key}")
        seen.add(key); count+=1
        if fn.endswith("seed_eval_cases.v0.1.jsonl"):
            for k in ("domain","capability","source","inputs","expected_outcomes","evaluation"):
                if k not in row: errors.append(f"{fn}:{n}: missing {k}")
            if row.get("evaluation",{}).get("gold_status") != "not_gold": errors.append(f"{fn}:{n}: seed must not be marked gold")
    print(f"{fn}: {count} records")
for fn in ["registries/benchmark_sources.v0.1.json","registries/tool_ecosystem.v0.1.json","graph/factory_seed_graph.v0.1.json","openmetadata/seed_catalog_bundle.v0.1.json"]:
    try: json.loads((root/fn).read_text(encoding="utf-8"))
    except Exception as e: errors.append(f"{fn}: {e}")
if errors:
    print("\n".join(errors)); sys.exit(1)
print("Validation passed")
