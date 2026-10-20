"""
Label-free and low-label drift alarms for the judge (Level 7).

Thirty owner-minutes a week cannot monitor a judge by labels alone (about 60
pooled random labels only detect an ~11-12 point accuracy drop), so cheap
alarms trigger audits and demotions instead:

* ``cusum``       -- one-sided CUSUM over the stream of blind random-PASS labels
                     (1 = the judge passed something the owner failed). Detects a
                     rise in the false-pass rate from ``p0`` towards ``p1`` much
                     sooner than waiting for a fixed-n estimate.
* ``fingerprint`` -- identity of the judge configuration (model, prompt version,
                     policy snapshot). Any change demotes the judge (authority.py).
* anchor replay   -- a frozen set of items with the verdicts the judge gave when it
                     was last trusted; ``anchor_compare`` flags flips when the same
                     items are re-judged (ground truth is not needed: a trusted
                     judge should not change its mind on frozen items).

Pure functions plus a tiny JSON store under ``<base>/authority/anchors.json``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable, Optional


def fingerprint(judge_model: Optional[str], judge_prompt_version: Optional[str], policy_snapshot: Optional[str]) -> str:
    return "|".join(str(x or "-") for x in (judge_model, judge_prompt_version, policy_snapshot))


def cusum(
    stream: Iterable[int], *, p0: float = 0.05, p1: float = 0.20, h: Optional[float] = None
) -> dict[str, Any]:
    """One-sided CUSUM on a 0/1 stream (1 = a false pass).

    ``S_t = max(0, S_{t-1} + x_t - k)`` with reference value ``k = (p0 + p1) / 2``;
    alarm when ``S_t >= h``. With the defaults (k = 0.125, h = 1.5) two false
    passes within roughly twenty labels alarm, a single one does not. ``h`` can be
    set with OUTER_LOOP_CUSUM_H. Returns the final statistic, the alarm and the
    index at which it first fired."""
    if h is None:
        try:
            h = float(os.environ.get("OUTER_LOOP_CUSUM_H", "1.5"))
        except ValueError:
            h = 1.5
    k = (p0 + p1) / 2
    s, first = 0.0, None
    path = []
    for i, x in enumerate(stream):
        s = max(0.0, s + float(x) - k)
        path.append(round(s, 4))
        if first is None and s >= h:
            first = i
    return {"statistic": round(s, 4), "alarm": first is not None, "first_alarm_index": first, "k": k, "h": h, "n": len(path), "path": path[-30:]}


def _anchors_path(base_dir: Path) -> Path:
    return Path(base_dir) / "authority" / "anchors.json"


def _load(base_dir: Path) -> dict[str, Any]:
    try:
        return json.loads(_anchors_path(base_dir).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def anchor_record(base_dir: Path, scope: str, fp: str, verdicts: dict[str, str]) -> dict[str, Any]:
    """Freeze ``verdicts`` ({item_key: pass|fail|unknown}) as the anchor for
    ``scope`` under judge fingerprint ``fp``. Call when the judge is trusted
    (e.g. right after an owner audit with no false passes)."""
    data = _load(base_dir)
    data[scope] = {"fingerprint": fp, "verdicts": dict(verdicts)}
    p = _anchors_path(base_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, sort_keys=True))
    return {"scope": scope, "fingerprint": fp, "items": len(verdicts)}


def anchor_compare(
    base_dir: Path, scope: str, current: dict[str, str], *, max_flips: Optional[int] = None, min_agreement: float = 0.9
) -> dict[str, Any]:
    """Compare today's verdicts on the anchor items with the frozen ones. A
    ``pass``<->``fail`` change is a flip; to/from ``unknown`` is drift but
    softer. Alarm when flips exceed ``max_flips`` (default: 10% of the anchor,
    at least 1) or agreement drops under ``min_agreement``."""
    anchor = _load(base_dir).get(scope)
    if not anchor:
        return {"status": "NO_ANCHOR", "alarm": False}
    base = anchor["verdicts"]
    common = [k for k in base if k in current]
    if not common:
        return {"status": "NO_OVERLAP", "alarm": False, "anchor_items": len(base)}
    flips = [k for k in common if {base[k], current[k]} == {"pass", "fail"}]
    softer = [k for k in common if base[k] != current[k] and k not in flips]
    agreement = sum(1 for k in common if base[k] == current[k]) / len(common)
    limit = max_flips if max_flips is not None else max(1, round(0.1 * len(common)))
    alarm = len(flips) > limit or agreement < min_agreement
    return {
        "status": "ALARM" if alarm else "OK", "alarm": alarm, "compared": len(common), "flips": sorted(flips), "to_or_from_unknown": sorted(softer),
        "agreement": round(agreement, 4), "anchor_fingerprint": anchor["fingerprint"],
    }
