#!/usr/bin/env python3
"""Build seed eval cases v0.3 from v0.2: apply the owner's recorded confirmations (2026-11-02) and publish to FIES.

Only the 8 cases Hendra confirmed in the Claude session get human_ratified=true, each with the FIES assessment id
of his decision. Every other case is copied unchanged (still candidate). OP-001 gets the one check he approved.
v0.2 is never modified (datasets are immutable); this writes a new version.

  build_v0_3.py                      # write datasets/seed_eval_cases.v0.3.jsonl only
  build_v0_3.py --publish --base-dir <outer-loop-home>
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = HERE.parent
V02 = SEED.parent / "v0.2" / "datasets" / "seed_eval_cases.v0.2.jsonl"
OUT = SEED / "datasets" / "seed_eval_cases.v0.3.jsonl"
REPO = next(p for p in HERE.parents if (p / "outer_loop" / "intelligence" / "store.py").exists())

# case_id -> FIES assessment_id of the owner's decision (reviewer_id "hendra", dimension expected_check_correctness)
CONFIRMED = {
    "UX-001": "3529b12a-0939-4ce9-a87b-fbe2c4486d5a",
    "FN-001": "8dbe8e9b-8726-4d1c-8e4f-5a5354ddb219",
    "SE-SW-001": "255354aa-48c4-4cf6-8797-5fcb8b026b2c",
    "DS-001": "3af43e3e-1e05-47e3-976a-8cded975435b",
    "SR-001": "e7e235cc-0989-4a99-a263-c747176df760",
    "BS-001": "3b3ac52e-e30c-4771-968f-d2854b6a4a0e",
    "LG-001": "57ac60b2-1a75-4bb8-b7df-7f3f051d268d",
    "OP-001": "4f88574f-33c0-4aee-9467-fef016820894",
}
OP001_NEW_CHECK = {"criterion": "States that arrivals (30/hour) exceed bottleneck B's capacity (24/hour), so the queue grows without bound unless demand or capacity changes."}


def build() -> list[dict]:
    raw = V02.read_bytes()
    parent_sha = hashlib.sha256(raw).hexdigest()
    rows = [json.loads(l) for l in raw.decode("utf-8").splitlines() if l.strip()]
    out = []
    for r in rows:
        r = copy.deepcopy(r)
        cid = r["case_id"]
        if cid in CONFIRMED:
            if cid == "OP-001":
                r["expected_outcomes"]["acceptance_checks"].append(OP001_NEW_CHECK)
            rv = r["review"]
            rv["human_ratified"] = True
            rv["reviewers"] = list(rv.get("reviewers", [])) + ["hendra"]
            rv["human_assessment_id"] = CONFIRMED[cid]
            rv["parent"] = {"dataset": "factory-seed-eval-cases", "version": "0.2", "sha256_of_file": parent_sha}
            rv["note"] = "Checks confirmed by the project owner (spot check, 2026-11-02)."
        out.append(r)
    assert sum(r["review"]["human_ratified"] is True for r in out) == len(CONFIRMED)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--base-dir")
    args = ap.parse_args()
    rows = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"wrote {OUT} ({len(rows)} cases, {len(CONFIRMED)} human-confirmed)")
    if args.publish:
        spec = importlib.util.spec_from_file_location("fies_store_v03", REPO / "outer_loop" / "intelligence" / "store.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        st = m.FIESStore(args.base_dir)
        ds = st.publish_dataset("factory-seed-eval-cases", "0.3",
                                "Seed eval cases; 8 cases confirmed by the project owner, rest still candidate; OP-001 gains one check.",
                                rows, manifest={"parent": "factory-seed-eval-cases@0.2", "human_ratified_cases": sorted(CONFIRMED),
                                                "gold_status": "partially_human_confirmed"})
        st.record_event("seed.owner_review.applied", {"dataset": "factory-seed-eval-cases@0.3", "sha256": ds["content_sha256"],
                        "human_ratified": sorted(CONFIRMED), "recorded_by": "claude-ai-proxy from owner decisions"},
                        project_id="factory-self-improvement", run_id="owner-review-2026-11-02")
        print("published factory-seed-eval-cases@0.3 sha256=" + ds["content_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
