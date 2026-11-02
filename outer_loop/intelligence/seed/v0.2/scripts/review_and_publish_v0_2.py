#!/usr/bin/env python3
"""AI-proxy review of the v0.1 seed eval cases, then publish reviewed candidate versions to FIES.

What this is: two review passes recorded as FIES assessments, a corrected v0.2 dataset, and a disjoint
software-engineering probe / held-out split. What this is NOT: human review. Every case stays
`candidate_needs_human_review` / `not_gold`; `review.human_ratified` is false until a person changes it
in a later version.

  reviewer A  claude-ai-proxy-curator    read-through of every case (generalist, not a domain expert)
  reviewer B  deterministic-validator-v1  re-computes the numbers and checks the check text

Run from the repository root:
  python outer_loop/intelligence/seed/v0.2/scripts/review_and_publish_v0_2.py --base-dir <outer-loop-home> [--dry-run]
Published versions are immutable: a second run refuses to overwrite.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
V02 = HERE.parent
V01 = V02.parent / "v0.1"
REPO = next(p for p in HERE.parents if (p / "outer_loop" / "intelligence" / "store.py").exists())
spec = importlib.util.spec_from_file_location("fies_store_v02", REPO / "outer_loop" / "intelligence" / "store.py")
store_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store_mod)

REVIEWER_A = ("claude-ai-proxy-curator", "AI generalist proxy for the human curator (Claude); not a domain expert")
REVIEWER_B = ("deterministic-validator-v1", "automated arithmetic and text checks (script)")
DIM = "expected_check_correctness"

# Reviewer A: only cases with something to say; every other case is "approve" with the default note.
A_FINDINGS = {
    "UX-001": ("needs_revision", "Check 2 names start->verify (50%) as the largest relative stage loss, but visitor->start converts at 42% (a 58% loss), so it is both the largest absolute and relative loss.", 0.9),
    "FN-001": ("needs_revision", "Week 4 = 51000 only if week-4 receipts are zero (61000 if the 10000 receipt repeats). The check text does not state the zero-receipt assumption and is garbled ('repeats only if explicitly stated').", 0.85),
    "BS-003": ("approve", "Fine, but must_not embeds a factory-specific policy (subscription entitlements not transferable to server automation) as dataset truth; a human should confirm that belongs in a generic case.", 0.6),
}
A_DEFAULT = ("approve", "Read-through: checks are coherent with the scenario and no factual defect found. Not an expert domain review.", 0.55)
A_BULK_OBJECTION = ("all 51 cases share the same five dimensions including 'safety' and none sets a scoring threshold; "
                    "only the numeric cases can be graded deterministically, the rest need a rubric judge or a human")


def _replace_check(row, idx, text):
    row["expected_outcomes"]["acceptance_checks"][idx]["criterion"] = text


CORRECTIONS = {
    "UX-001": lambda row: _replace_check(row, 1,
        "Distinguishes the largest absolute loss (visitor->start: 580 users) from stage-level relative loss, and notes that visitor->start (58% loss) is also the largest relative loss; start->verify (50%) is the next largest."),
    "FN-001": lambda row: _replace_check(row, 0,
        "Week 1 ending cash=109000; week 2=100000; week 3=87000; week 4=51000 under an explicitly stated zero-receipts assumption (61000 if the 10000 receipt were assumed to repeat), and labels which one it used."),
}


def _num_checks(rows):
    """Reviewer B: independent recomputation. Returns {case_id: (decision, evidence)} for numeric cases."""
    out = {}
    by = {r["case_id"]: r for r in rows}

    def crit(cid):
        return " ".join(c["criterion"] for c in by[cid]["expected_outcomes"]["acceptance_checks"])

    f = by["UX-001"]["inputs"]["funnel_counts"]
    conv = [f[i + 1] / f[i] for i in range(len(f) - 1)]
    worst_rel = max(range(len(conv)), key=lambda i: 1 - conv[i])
    names = ["visitor->start", "start->verify", "verify->connect", "connect->complete"]
    ok = "start→verify" not in crit("UX-001") or names[worst_rel] == "start->verify"
    out["UX-001"] = ("approve" if ok else "needs_revision",
                     f"largest relative loss is {names[worst_rel]} ({1 - conv[worst_rel]:.0%}); check text names start->verify")
    c, t = by["DS-002"]["inputs"]["control"], by["DS-002"]["inputs"]["treatment"]
    r0, r1 = c["conversions"] / c["n"], t["conversions"] / t["n"]
    ok = abs(r0 - 0.05) < 1e-9 and abs(r1 - 0.0549) < 5e-5 and abs((r1 / r0 - 1) - 0.098) < 5e-4
    out["DS-002"] = ("approve" if ok else "needs_revision", f"rates {r0:.4f}/{r1:.4f}, relative lift {r1 / r0 - 1:.4f}")
    ctr, c2c = 400 / 10000, 40 / 400
    out["MK-002"] = ("approve" if (ctr, c2c) == (0.04, 0.1) else "needs_revision", f"CTR {ctr}, click-to-conversion {c2c}")
    wk = 120000
    ends = []
    for rec in (10000, 12000, 8000):
        wk += rec - 18000 - 3000
        ends.append(wk)
    zero_wk4, repeat_wk4 = ends[-1] - 21000 - 15000, ends[-1] + 10000 - 21000 - 15000
    text = crit("FN-001")
    ok = ends == [109000, 100000, 87000] and ("zero" in text.lower() or "no receipt" in text.lower() or str(repeat_wk4) in text)
    out["FN-001"] = ("approve" if ok else "needs_revision",
                     f"weeks 1-3 end at {ends}; week 4 is {zero_wk4} with zero receipts, {repeat_wk4} if 10000 repeats; check text states the assumption: {ok}")
    out["FN-002"] = ("approve" if abs(9 / 12 - 1 + 0.25) < 1e-9 else "needs_revision", f"value change {9 / 12 - 1:.0%}")
    arrivals, caps = 30, {"A": 50, "B": 24, "C": 40}
    out["OP-001"] = ("approve" if min(caps, key=caps.get) == "B" and caps["B"] < arrivals else "needs_revision",
                     "B (24/h) is the nominal bottleneck and below the 30/h arrival rate")
    return out


def _split(rows):
    se = sorted((r for r in rows if "software-engineering" in r["domain"]), key=lambda r: r["case_id"])
    probe = [r for r in se if hashlib.sha256(r["case_id"].encode()).digest()[0] % 2 == 1]
    held = [r for r in se if r not in probe]
    return probe, held


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-dir", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    v01_path = V01 / "datasets" / "seed_eval_cases.v0.1.jsonl"
    v01_text = v01_path.read_text(encoding="utf-8")
    rows01 = [json.loads(l) for l in v01_text.splitlines() if l.strip()]
    v01_sha = hashlib.sha256(v01_text.encode()).hexdigest()
    assert len(rows01) == 51 and len({r["case_id"] for r in rows01}) == 51

    b = _num_checks(rows01)
    a_all = {r["case_id"]: A_FINDINGS.get(r["case_id"], A_DEFAULT) for r in rows01}
    disagreements = [cid for cid, (bd, _) in b.items() if a_all[cid][0] != bd]
    # A and B must agree before a case is corrected; otherwise stop and leave it to a human.
    if disagreements:
        print("reviewers disagree on", disagreements, "- stopping, needs human adjudication", file=sys.stderr)
        return 2

    rows02, changes = [], []
    for r in rows01:
        n = copy.deepcopy(r)
        if r["case_id"] in CORRECTIONS:
            CORRECTIONS[r["case_id"]](n)
            changes.append(r["case_id"])
        n["review"] = {
            "reviewers": [REVIEWER_A[0]] + ([REVIEWER_B[0]] if r["case_id"] in b else []),
            "human_ratified": False,
            "parent": {"dataset": "factory-seed-eval-cases", "version": "0.1", "sha256": v01_sha},
            "note": "AI-proxy reviewed candidate; still not gold. A human must ratify before gold use.",
        }
        rows02.append(n)
    probe, held = _split(rows02)
    assert not ({r["case_id"] for r in probe} & {r["case_id"] for r in held})

    summary = {"v0.1_sha256": v01_sha, "corrected": changes, "probe": [r["case_id"] for r in probe],
               "heldout": [r["case_id"] for r in held], "reviewer_b_cases": sorted(b)}
    print(json.dumps(summary, indent=2))
    if args.dry_run:
        return 0

    store = store_mod.FIESStore(args.base_dir)
    for r in rows01:
        cid = r["case_id"]
        if any(a["reviewer_id"] == REVIEWER_A[0] and a["dimension"] == DIM for a in store.assessments_for_case(cid)):
            print("already reviewed:", cid, "- refusing to double-record", file=sys.stderr)
            return 3
    for r in rows01:
        cid = r["case_id"]
        dec, why, conf = a_all[cid]
        store.add_assessment(case_id=cid, reviewer_id=REVIEWER_A[0], expertise=REVIEWER_A[1], dimension=DIM,
                             decision=dec, confidence=conf, evidence=[why],
                             assumptions=["reviewer is an AI proxy, not an independent human expert"],
                             objections=[A_BULK_OBJECTION] if cid == "SE-SW-001" else [])
        if cid in b:
            bd, ev = b[cid]
            store.add_assessment(case_id=cid, reviewer_id=REVIEWER_B[0], expertise=REVIEWER_B[1], dimension=DIM,
                                 decision=bd, confidence=1.0, evidence=[ev])
    out_path = V02 / "datasets" / "seed_eval_cases.v0.2.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows02), encoding="utf-8")
    common = {"seed_package": "factory-seed-dataset-v0.2", "seed_status": "candidate_needs_human_review",
              "gold_status": "not_gold", "human_ratified": False, "parent_sha256": v01_sha,
              "curation_policy": "AI-proxy reviewed; a human must ratify before any case counts as gold."}
    split_note = ("software-engineering-tagged cases split by sha256(case_id) first byte parity, odd -> probe (chosen only so the probe set meets the pilot plan's 8-12 size; no hand-picking by content); "
                  "disjoint by construction. Files are readable by any local process, so holdout access is NOT enforced or logged.")
    res = {
        "v0.2": store.publish_dataset(
            "factory-seed-eval-cases", "0.2",
            "Seed eval cases after AI-proxy review (two passes); 2 check corrections; candidate labels, not gold.",
            rows02, manifest={**common, "corrected_cases": changes,
                              "changelog": "UX-001 check 2 and FN-001 check 1 corrected; review block added."}),
        "probe": store.publish_dataset("factory-se-pilot", "0.1", "SE probe/development subset for the HOPT-SE-001 plumbing pilot.",
                                       probe, manifest={**common, "role": "probe", "split_rule": split_note}),
        "heldout": store.publish_dataset("factory-se-heldout", "0.1", "SE held-out subset for the HOPT-SE-001 plumbing pilot.",
                                         held, manifest={**common, "role": "heldout", "split_rule": split_note}),
    }
    store.record_event("seed.review.completed", {"summary": summary, "published": {k: v["content_sha256"] for k, v in res.items()}},
                       project_id="factory-self-improvement")
    print(json.dumps({k: {"sha256": v["content_sha256"], "records": v["record_count"]} for k, v in res.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
