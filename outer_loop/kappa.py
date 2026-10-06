"""
Cohen's kappa: a small, dependency-free, two-rater implementation.
Nothing project-specific lives here -- pairing two raters' records into
(label_a, label_b) tuples by whatever join key makes them comparable is
each caller's own job (scenarios/_golden.py's score_golden_cases, and
calibration_graph.py's run_calibration_cycle, do this differently and
both import cohens_kappa() rather than each rolling their own formula).

Why kappa, alongside the existing LLM-judged agreement_score (see
calibration_graph.py's CALIBRATION_ANALYST prompt) rather than instead
of it: agreement_score is the analyst's own semantic read of a batch --
it can weigh severity, cluster disagreement around a persona or
criterion, and propose a revision; kappa is a purely mechanical,
chance-corrected agreement statistic over whatever paired categorical
labels exist. A batch could show high raw agreement that's mostly
chance (e.g. both raters usually say "pass") -- kappa surfaces that,
agreement_score alone wouldn't. Additive, not a replacement.

Deliberately unweighted and two-rater only -- this project has exactly
two things ever being compared per pairing (a golden/human verdict vs a
candidate/judge verdict, or a real-observation verdict vs an
evaluation-finding verdict), never three or more raters, and no case
here calls for partial-credit weighting between categories. A more
general multi-rater or weighted-kappa implementation is intentionally
not built until a real caller needs one.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence, Tuple


def cohens_kappa(pairs: Sequence[Tuple[Any, Any]]) -> Optional[float]:
    """pairs: already-joined (rater_a_label, rater_b_label) tuples --
    e.g. [(golden_pass, candidate_pass), ...] or [(real_verdict,
    evaluation_verdict), ...]. Labels must be hashable and comparable by
    equality only (booleans and short strings are the only labels this
    codebase ever feeds in); nothing here assumes an ordering between
    them.

    Returns None, not 0.0 and not NaN, when kappa is undefined or the
    input is too thin to mean anything:
      - fewer than 2 pairs
      - only one distinct label ever appears across both raters (every
        pair identical and unanimous) -- agreement was total, but
        kappa's own denominator (1 - expected_agreement) is zero there,
        so the statistic is undefined, not "1.0". Reporting None instead
        of a value keeps this indistinguishable-from-a-real-kappa
        pitfall from ever silently plotting next to real kappa values.

    This mirrors this codebase's existing insufficient_data discipline
    (calibration_graph.run_calibration_cycle's own min_batch_size gate)
    rather than inventing a second convention for "not enough signal
    here" -- callers that want a human-readable reason alongside None
    build their own message; this function's contract is just the
    number, or the honest absence of one."""
    n = len(pairs)
    if n < 2:
        return None

    labels = sorted({label for pair in pairs for label in pair}, key=repr)
    k = len(labels)
    if k < 2:
        return None

    index = {label: i for i, label in enumerate(labels)}
    confusion = [[0] * k for _ in range(k)]
    for a, b in pairs:
        confusion[index[a]][index[b]] += 1

    row_totals = [sum(row) for row in confusion]
    col_totals = [sum(confusion[i][j] for i in range(k)) for j in range(k)]

    observed_agreement = sum(confusion[i][i] for i in range(k)) / n
    expected_agreement = sum(row_totals[i] * col_totals[i] for i in range(k)) / (n * n)

    if expected_agreement >= 1.0:
        return None  # denominator (1 - expected_agreement) would be <= 0
    return (observed_agreement - expected_agreement) / (1 - expected_agreement)
