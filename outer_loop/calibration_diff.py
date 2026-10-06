"""
Calibration diff + gate -- turns two golden_runner.replay_golden_set (or
score_cases) reports, "before" and "after" the same frozen set, into an
accept/reject decision for whatever changed between them (a policy edit,
a retrieval change, a prompt revision).

Gated at the per-case, per-criterion level, not the aggregate kappa
number -- see compute_calibration_diff's own docstring for why: an
aggregate can hide a real regression behind an unrelated, coincidental
improvement, especially with a small frozen set where kappa is already
volatile (kappa.py's own docstring: a single pair can swing it a lot).

Scoped to verdict_agree only, honestly -- not reasoning. See golden_
runner.py's own "what replay does NOT score" note: reasoning_agree is a
human's own single judgment with no second, independent rater to re-pair
against in a mechanical replay, so there is nothing here to diff for it.
A reasoning regression is caught a different way -- live review data,
via calibration.tally_reviews's reasoning_agreement_rate, watched over
time -- not through this module.
"""
from __future__ import annotations

from typing import Any, Optional


def _index(report: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    """(case_id, acceptance_criterion_id) -> that criterion's per_criterion
    entry, for one score_cases-shaped report."""
    return {
        (case["case_id"], c["acceptance_criterion_id"]): c
        for case in report["cases"]
        for c in case["per_criterion"]
    }


def compute_calibration_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Diffs two score_cases-shaped reports (golden_runner.score_cases or
    replay_golden_set), both scored against the SAME frozen set -- a
    caller's job to ensure, not checked here beyond "the same case_id/
    criterion pairs appear in both" (see `missing`/`new` below, which
    flag when they don't).

    For every (case_id, acceptance_criterion_id) present in both
    reports, classifies the transition:
      - "regressed": verdict_agree was True in `before`, False in `after`
      - "fixed": verdict_agree was False in `before`, True in `after`
      - "unchanged": same verdict_agree in both

    The gate: `accepted` is True only when regressions is empty AND
    fixed is non-empty -- a change that fixes nothing has no reason to
    be accepted over the status quo, and a change that regresses even
    one previously-correct case is rejected outright, regardless of how
    many other cases it fixed. This is deliberately a per-case check,
    not "did the aggregate kappa go up": an aggregate can stay flat (or
    even improve) while one case quietly regresses and a different,
    unrelated case happens to improve at the same time -- the kind of
    cancellation an aggregate number can never reveal on its own kappa
    is also simply noisier than a per-case diff on a small set (see
    kappa.py's own docstring on how little it takes to swing it), so
    it's reported here for context, never as the gate itself.

    `missing`/`new` list any (case_id, criterion) pair present in only
    one report -- almost always a sign the two reports weren't actually
    scored against the same frozen set, worth surfacing rather than
    silently ignoring."""
    before_idx = _index(before)
    after_idx = _index(after)
    before_keys = set(before_idx)
    after_keys = set(after_idx)

    regressed: list[dict[str, Any]] = []
    fixed: list[dict[str, Any]] = []
    unchanged: list[dict[str, Any]] = []

    for key in sorted(before_keys & after_keys):
        case_id, criterion_id = key
        b, a = before_idx[key], after_idx[key]
        entry = {
            "case_id": case_id,
            "acceptance_criterion_id": criterion_id,
            "before_verdict_agree": b["verdict_agree"],
            "after_verdict_agree": a["verdict_agree"],
            "golden_pass": a["golden_pass"],
            "before_candidate_pass": b["candidate_pass"],
            "after_candidate_pass": a["candidate_pass"],
        }
        if b["verdict_agree"] and not a["verdict_agree"]:
            regressed.append(entry)
        elif not b["verdict_agree"] and a["verdict_agree"]:
            fixed.append(entry)
        else:
            unchanged.append(entry)

    missing = sorted(before_keys - after_keys)  # in before, not after
    new = sorted(after_keys - before_keys)       # in after, not before

    return {
        "regressed": regressed,
        "fixed": fixed,
        "unchanged": unchanged,
        "missing": [{"case_id": c, "acceptance_criterion_id": a} for c, a in missing],
        "new": [{"case_id": c, "acceptance_criterion_id": a} for c, a in new],
        "before_kappa": before.get("kappa"),
        "after_kappa": after.get("kappa"),
        "accepted": len(regressed) == 0 and len(fixed) > 0,
    }


def print_diff_report(diff: dict[str, Any], *, label: str = "calibration diff") -> None:
    verdict = "ACCEPT" if diff["accepted"] else "REJECT"
    print(f"    {label}: {verdict}  (regressed={len(diff['regressed'])}, fixed={len(diff['fixed'])}, unchanged={len(diff['unchanged'])})")
    bk = f"{diff['before_kappa']:.3f}" if diff["before_kappa"] is not None else "n/a"
    ak = f"{diff['after_kappa']:.3f}" if diff["after_kappa"] is not None else "n/a"
    print(f"      kappa: before={bk} after={ak}")
    for r in diff["regressed"]:
        print(f"      REGRESSED: {r['case_id']} / {r['acceptance_criterion_id']} (was agree, now disagree)")
    for f in diff["fixed"]:
        print(f"      fixed:     {f['case_id']} / {f['acceptance_criterion_id']} (was disagree, now agree)")
    for m in diff["missing"]:
        print(f"      MISSING from 'after': {m['case_id']} / {m['acceptance_criterion_id']}")
    for n in diff["new"]:
        print(f"      NEW in 'after' only: {n['case_id']} / {n['acceptance_criterion_id']}")
