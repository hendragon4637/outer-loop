"""
Judge-quality metrics (Level 7 plan, Gate 1): everything needed to say,
with error bars, whether the judge can be trusted -- stdlib only, pure
functions, deterministic (bootstrap uses a seeded RNG).

Vocabulary
----------
A *pair* is ``(human, judge)``:

  * ``human``  -- ground truth for one (case, criterion), ``True`` = pass.
  * ``judge``  -- ``True`` / ``False`` / ``"unknown"`` (or ``None``): the
    judge may decline to call it (``EvaluationFinding.verdict``).

Conventions (stated once, used everywhere)
------------------------------------------
* **TPR** = P(judge says pass | human says pass).
* **TNR** = P(judge says fail | human says fail).
* An ``unknown`` judge verdict is a *miss* for both (the judge did not give
  the right answer), and is also reported as ``unknown_rate``. This is the
  conservative reading; pass ``unknown="exclude"`` to drop unknowns instead
  (then report ``unknown_rate`` next to it so exclusion cannot hide them).
* **kappa** is Cohen's kappa over all labels seen, so ``unknown`` is its own
  judge category and lowers kappa when overused.
* **pass^k** (Yao et al., tau-bench): for a case with ``n`` repeated trials
  of which ``c`` were correct, the probability that ``k`` trials drawn
  without replacement are all correct is ``C(c, k) / C(n, k)``; the metric
  is the mean over cases. pass^1 is plain accuracy; it falls as ``k``
  grows, and it falls fast for an unreliable judge -- which is the point.
* **intra-rater kappa** is kappa between the *same* human's first and
  second labelling of the same item: a ceiling on how much agreement with
  any judge can be expected.

Gate thresholds
---------------
``DEFAULT_THRESHOLDS`` carries the plan's kappa floor (0.6). The plan lists
the TPR/TNR floors as still open; the 0.7 values and the other limits below
are placeholders chosen to be easy to find and change, not recommendations
from the plan -- override per call or via ``OUTER_LOOP_JUDGE_*`` env vars.
"""
from __future__ import annotations

import math
import os
import random
from collections import defaultdict
from typing import Any, Iterable, Optional, Sequence

from . import flags
from .kappa import cohens_kappa

UNKNOWN = "unknown"

DEFAULT_THRESHOLDS: dict[str, Optional[float]] = {
    "kappa_min": 0.6,          # plan: hold-out kappa >= 0.6
    "tpr_min": 0.7,            # PLACEHOLDER: plan leaves TPR floor open
    "tnr_min": 0.7,            # PLACEHOLDER: plan leaves TNR floor open
    "unknown_max": 0.15,       # PLACEHOLDER: share of items the judge may decline
    "n_min": 20,               # plan: milestone labeling at 20, then 40
    "pass_hat_k_min": None,    # reported, not gated, unless set
    "consecutive_rounds": 3,   # plan: three consecutive rounds
    # Level 7 review C6 (OUTER_LOOP_L7_GATE1_BOUNDS): a point estimate on ~20-40
    # items says little, so the *lower* confidence bounds must clear a floor too.
    # PLACEHOLDERS, deliberately below the ladder's L3 bars (0.70 / 0.4).
    "lb_min": 0.5,             # Wilson lower bound for TPR and TNR
    "kappa_lb_min": 0.3,       # bootstrap lower bound for kappa
    "round_max_overlap": 0.5,  # share of a round's items already seen in a counted round
}


def thresholds(overrides: Optional[dict[str, Any]] = None) -> dict[str, Optional[float]]:
    out = dict(DEFAULT_THRESHOLDS)
    for key, env in (
        ("kappa_min", "OUTER_LOOP_JUDGE_KAPPA_MIN"),
        ("tpr_min", "OUTER_LOOP_JUDGE_TPR_MIN"),
        ("tnr_min", "OUTER_LOOP_JUDGE_TNR_MIN"),
        ("unknown_max", "OUTER_LOOP_JUDGE_UNKNOWN_MAX"),
        ("n_min", "OUTER_LOOP_JUDGE_N_MIN"),
        ("pass_hat_k_min", "OUTER_LOOP_JUDGE_PASS_K_MIN"),
        ("consecutive_rounds", "OUTER_LOOP_JUDGE_ROUNDS"),
        ("lb_min", "OUTER_LOOP_JUDGE_LB_MIN"),
        ("kappa_lb_min", "OUTER_LOOP_JUDGE_KAPPA_LB_MIN"),
        ("round_max_overlap", "OUTER_LOOP_JUDGE_ROUND_MAX_OVERLAP"),
    ):
        raw = os.environ.get(env)
        if raw not in (None, ""):
            try:
                out[key] = float(raw)
            except ValueError:
                pass
    out.update({k: v for k, v in (overrides or {}).items() if k in out})
    return out


# ---------------------------------------------------------------------------
# normalisation
# ---------------------------------------------------------------------------

def norm_judge(v: Any) -> Any:
    """True / False / 'unknown'. Accepts bool, 'pass'/'fail'/'unknown', None."""
    if v is None:
        return UNKNOWN
    if isinstance(v, str):
        low = v.strip().lower()
        if low in ("pass", "true", "yes", "1"):
            return True
        if low in ("fail", "false", "no", "0"):
            return False
        return UNKNOWN
    return bool(v)


def norm_pairs(pairs: Iterable[tuple[Any, Any]]) -> list[tuple[bool, Any]]:
    out = []
    for human, judge in pairs:
        if human is None:  # an unlabeled item has no ground truth: not a pair
            continue
        out.append((bool(human), norm_judge(judge)))
    return out


# ---------------------------------------------------------------------------
# intervals
# ---------------------------------------------------------------------------

def wilson_interval(k: int, n: int, z: float = 1.96) -> Optional[tuple[float, float]]:
    """95% Wilson score interval for a proportion k/n (None if n == 0)."""
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def kappa_bootstrap_ci(
    pairs: Sequence[tuple[Any, Any]], *, n_boot: int = 2000, alpha: float = 0.05, seed: int = 0
) -> Optional[tuple[float, float]]:
    """Percentile bootstrap CI for Cohen's kappa. Deterministic for a given
    seed. Resamples where kappa is undefined (a single label drawn) are
    skipped; returns None if fewer than half of the resamples were usable
    (data too thin or too one-sided to say anything honest)."""
    pairs = list(pairs)
    n = len(pairs)
    if n < 4:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        sample = [pairs[rng.randrange(n)] for _ in range(n)]
        k = cohens_kappa(sample)
        if k is not None:
            vals.append(k)
    if len(vals) < n_boot / 2:
        return None
    vals.sort()
    lo = vals[int((alpha / 2) * len(vals))]
    hi = vals[min(len(vals) - 1, int((1 - alpha / 2) * len(vals)))]
    return (lo, hi)


# ---------------------------------------------------------------------------
# core metrics
# ---------------------------------------------------------------------------

def rates(pairs: Iterable[tuple[Any, Any]], *, unknown: str = "miss") -> dict[str, Any]:
    """TPR / TNR / unknown_rate / accuracy with Wilson intervals.
    ``unknown='miss'`` (default) counts an unknown as wrong; ``'exclude'``
    drops unknown-judged items from TPR/TNR/accuracy (unknown_rate still
    counts them)."""
    ps = norm_pairs(pairs)
    n_total = len(ps)
    n_unknown = sum(1 for _, j in ps if j == UNKNOWN)
    if unknown == "exclude":
        ps_eff = [(h, j) for h, j in ps if j != UNKNOWN]
    else:
        ps_eff = ps
    pos = [(h, j) for h, j in ps_eff if h]
    neg = [(h, j) for h, j in ps_eff if not h]
    tp = sum(1 for _, j in pos if j is True)
    tn = sum(1 for _, j in neg if j is False)
    correct = sum(1 for h, j in ps_eff if j == h and j != UNKNOWN)
    return {
        "n": n_total,
        "n_pos": len(pos),
        "n_neg": len(neg),
        "tpr": (tp / len(pos)) if pos else None,
        "tpr_ci": wilson_interval(tp, len(pos)),
        "tnr": (tn / len(neg)) if neg else None,
        "tnr_ci": wilson_interval(tn, len(neg)),
        "accuracy": (correct / len(ps_eff)) if ps_eff else None,
        "unknown": n_unknown,
        "unknown_rate": (n_unknown / n_total) if n_total else None,
    }


def kappa(pairs: Iterable[tuple[Any, Any]], *, with_ci: bool = True, seed: int = 0) -> dict[str, Any]:
    ps = norm_pairs(pairs)
    value = cohens_kappa(ps)
    return {"kappa": value, "kappa_ci": kappa_bootstrap_ci(ps, seed=seed) if (with_ci and value is not None) else None}


def pass_hat_k(trials: dict[str, Sequence[bool]], k: int) -> Optional[float]:
    """Mean over cases of C(c, k) / C(n, k), where ``trials[case]`` is the
    list of per-trial correctness booleans. Cases with fewer than k trials
    cannot estimate pass^k and are skipped; None if no case qualifies."""
    vals = []
    for outcomes in trials.values():
        n = len(outcomes)
        if n < k or k < 1:
            continue
        c = sum(1 for o in outcomes if o)
        vals.append(math.comb(c, k) / math.comb(n, k))
    return (sum(vals) / len(vals)) if vals else None


def intra_rater_kappa(label_pairs: Sequence[tuple[Any, Any]]) -> Optional[float]:
    """Kappa between one human's first and second labels of the same items.
    ``label_pairs`` = [(first, second), ...]; None-labelled items skipped."""
    ps = [(bool(a), bool(b)) for a, b in label_pairs if a is not None and b is not None]
    return cohens_kappa(ps)


def inter_rater_kappa(label_pairs: Sequence[tuple[Any, Any]]) -> Optional[float]:
    """Same computation as intra_rater_kappa, named for two *different*
    humans (the double-labelling check)."""
    return intra_rater_kappa(label_pairs)


# ---------------------------------------------------------------------------
# summary + gate
# ---------------------------------------------------------------------------

def summarize(
    pairs: Iterable[tuple[Any, Any]],
    *,
    trials: Optional[dict[str, Sequence[bool]]] = None,
    k_values: Sequence[int] = (1, 3),
    unknown: str = "miss",
    seed: int = 0,
    thresh: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """All headline numbers plus a pass/fail ``gate`` block naming every
    criterion that failed (so a round that fails says exactly why)."""
    ps = list(pairs)
    th = thresholds(thresh)
    out: dict[str, Any] = {}
    out.update(rates(ps, unknown=unknown))
    out.update(kappa(ps, seed=seed))
    if trials:
        out["pass_hat_k"] = {str(k): pass_hat_k(trials, k) for k in k_values}
    failed: list[str] = []

    def need(name: str, ok: bool, detail: str) -> None:
        if not ok:
            failed.append(f"{name}: {detail}")

    n = out["n"]
    need("n", n >= (th["n_min"] or 0), f"{n} labelled items < {th['n_min']:g}")
    kv = out["kappa"]
    need("kappa", kv is not None and kv >= th["kappa_min"], f"kappa={'n/a' if kv is None else f'{kv:.3f}'} < {th['kappa_min']:g}")
    for key, label in (("tpr", "TPR"), ("tnr", "TNR")):
        v = out[key]
        need(label, v is not None and v >= th[f"{key}_min"], f"{label}={'n/a' if v is None else f'{v:.3f}'} < {th[f'{key}_min']:g}")
    ur = out["unknown_rate"]
    need("unknown_rate", ur is not None and ur <= th["unknown_max"], f"unknown_rate={'n/a' if ur is None else f'{ur:.3f}'} > {th['unknown_max']:g}")
    if flags.enabled("OUTER_LOOP_L7_GATE1_BOUNDS"):
        for key, label in (("tpr", "TPR"), ("tnr", "TNR")):
            ci = out.get(f"{key}_ci")
            lo = ci[0] if ci else None
            need(f"{label}_lower", lo is not None and lo >= th["lb_min"], f"{label} lower bound={'n/a' if lo is None else f'{lo:.3f}'} < {th['lb_min']:g}")
        kci = out.get("kappa_ci")
        klo = kci[0] if kci else None
        need("kappa_lower", klo is not None and klo >= th["kappa_lb_min"], f"kappa lower bound={'n/a' if klo is None else f'{klo:.3f}'} < {th['kappa_lb_min']:g}")
    if th["pass_hat_k_min"] is not None and trials:
        kmax = str(max(k_values))
        pk = out["pass_hat_k"].get(kmax)
        need(f"pass^{kmax}", pk is not None and pk >= th["pass_hat_k_min"], f"pass^{kmax}={'n/a' if pk is None else f'{pk:.3f}'} < {th['pass_hat_k_min']:g}")
    out["gate"] = {"ok": not failed, "failed": failed, "thresholds": th}
    return out


def group_pairs(records: Iterable[dict[str, Any]], key: str = "dimension") -> dict[str, list[tuple[Any, Any]]]:
    """records = [{'dimension': ..., 'human': bool, 'judge': ...}, ...] ->
    {dimension: [(human, judge), ...]} (missing key grouped as '(none)')."""
    groups: dict[str, list[tuple[Any, Any]]] = defaultdict(list)
    for r in records:
        groups[str(r.get(key) or "(none)")].append((r["human"], r["judge"]))
    return dict(groups)


def rounds_gate(history: Sequence[dict[str, Any]], *, need: Optional[int] = None) -> dict[str, Any]:
    """The plan's exit criterion: the last ``need`` hold-out rounds must all
    have passed their gate. ``history`` is oldest-first, each item having
    ``ok`` (bool). Returns {'ok', 'streak', 'need', 'rounds'}.

    Level 7 review C6: with OUTER_LOOP_L7_GATE1_BOUNDS on, a passing round only
    adds to the streak if most of its items (``item_keys``) are new relative to
    the rounds already counted -- three re-scorings of the same 30 items are one
    round of evidence, not three. Repeats neither add to nor break the streak
    (``repeats`` reports how many were ignored)."""
    th = thresholds()
    need_n = int(need if need is not None else (th["consecutive_rounds"] or 3))
    distinct = flags.enabled("OUTER_LOOP_L7_GATE1_BOUNDS")
    streak, repeats = 0, 0
    seen: set[str] = set()
    for r in reversed(history):
        if not r.get("ok"):
            break
        keys = set(r.get("item_keys") or [])
        if distinct and keys and seen:
            overlap = len(keys & seen) / len(keys)
            if overlap > (th["round_max_overlap"] if th["round_max_overlap"] is not None else 0.5):
                repeats += 1
                continue
        streak += 1
        seen |= keys
    return {"ok": streak >= need_n, "streak": streak, "need": need_n, "rounds": len(history), "repeats": repeats}
