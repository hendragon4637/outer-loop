"""
Authority ladder for the judge (Level 7 bootstrapping).

The owner chose "the judge acts first, I audit a small sample". That is only safe
if the judge's authority is *earned and revocable*, so it is a ladder with
automatic demotion rather than a switch:

=====  ============  ==============================================================
Level  Name          What the judge may do
=====  ============  ==============================================================
L0     shadow        Grade and log. Nothing it says blocks or promotes anything.
L1     block-only    A FAIL blocks a candidate. It can never approve.
L2     auto-promote  A PASS may auto-promote work that is reversible and low-stakes.
L3     broader       A PASS may promote larger / less reversible work (still never
                     the always-human list).
=====  ============  ==============================================================

Evidence is **only blind, random-slice PASS labels** (the owner judged the artifact
before seeing the judge: ``review.commit_verdict(anchored=False)``) for the
*current judge fingerprint*:

* L1: at least ``OUTER_LOOP_AUTH_L1_MIN_FINDINGS`` (10) judged findings on file.
* L2 entry: ``OUTER_LOOP_AUTH_L2_ENTER`` (14) consecutive clean labels. After any
  demotion, re-entry needs ``OUTER_LOOP_AUTH_L2_HOLD`` (29) -- 29 clean labels bound
  the false-pass rate under 10% at 95% confidence (own calculation).
* L3 entry: a 29-clean streak AND the Gate 1 bars on blind labels: TPR/TNR >= 0.85
  with Wilson lower bounds >= 0.70, kappa >= 0.6 with bootstrap lower bound >= 0.4,
  unknown <= 0.20, n >= 40.

Automatic demotion to L1 (recorded with the reason): any false pass in the random
PASS slice, a CUSUM alarm on that stream, or a change of judge fingerprint (model,
prompt version, policy snapshot). A demotion is never silently reversed.

``decide`` turns (audit, level, reversibility, action kind) into one of ``block``,
``advise_block``, ``hold_for_owner`` or ``auto_promote_ok``; the always-human list
(money out, new external recipients, legal commitments, credentials, deletion,
public posting) always holds for the owner, at every level.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import audit_sampler, drift, flags, judge_metrics

LEVELS = {0: "L0 shadow", 1: "L1 block-only", 2: "L2 auto-promote (reversible, low stakes)", 3: "L3 broader authority"}
ALWAYS_HUMAN = ("money_out", "new_external_recipient", "legal_commitment", "credentials", "deletion", "public_posting")

L3_BARS = {"kappa_min": 0.6, "tpr_min": 0.85, "tnr_min": 0.85, "lb_min": 0.70, "kappa_lb_min": 0.4, "unknown_max": 0.20, "n_min": 40}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _state_path(base_dir: Path, scope: str) -> Path:
    return Path(base_dir) / "authority" / f"{scope.replace('/', '_')}.json"


def load_state(base_dir: Path, scope: str) -> dict[str, Any]:
    try:
        return json.loads(_state_path(base_dir, scope).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"scope": scope, "level": 0, "fingerprint": None, "demotions": 0, "history": []}


def _save(base_dir: Path, st: dict[str, Any]) -> None:
    p = _state_path(base_dir, st["scope"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, indent=2, sort_keys=True))


def _scope_labels(base_dir: Path, scope: str, project_ids: Optional[list[str]]) -> tuple[list[dict], list[dict]]:
    findings = [f for f in audit_sampler.judged_findings(base_dir, project_ids) if scope in ("default", "all") or f["domain"] == scope]
    labels = [l for l in audit_sampler.labels(base_dir, project_ids) if scope in ("default", "all") or l["domain"] == scope]
    return findings, labels


def current_fingerprint(findings: list[dict[str, Any]]) -> Optional[str]:
    """Fingerprint of the most recently judged findings (by audit id order)."""
    if not findings:
        return None
    f = sorted(findings, key=lambda x: (x["audit_id"], x["criterion"]))[-1]
    return drift.fingerprint(f["judge_model"], f["judge_prompt_version"], f["policy_snapshot"])


def evaluate(base_dir: Path, scope: str = "default", *, project_ids: Optional[list[str]] = None, persist: bool = True) -> dict[str, Any]:
    """Recompute the judge's level for ``scope`` (a project domain, or
    ``default`` for everything) from the labels on file, apply demotions, and
    store the result. Returns level, permissions, evidence and reasons."""
    base_dir = Path(base_dir)
    st = load_state(base_dir, scope)
    findings, labels = _scope_labels(base_dir, scope, project_ids)
    fp = current_fingerprint(findings)
    reasons: list[str] = []
    if not flags.enabled("OUTER_LOOP_L7_AUTHORITY"):
        return {"scope": scope, "enabled": False, "level": 0, "name": LEVELS[0], "reasons": ["OUTER_LOOP_L7_AUTHORITY is off: the judge advises only"], **permissions(0)}

    cur = [l for l in labels if drift.fingerprint(l["judge_model"], l["judge_prompt_version"], l["policy_snapshot"]) == fp] if fp else []
    blind = [l for l in cur if l["provenance"] == "blind"]
    rand_pass = [l for l in blind if (l["selection"] or {}).get("slice") == "random" and l["judge_verdict"] == "pass"]
    stream = [0 if l["human_pass"] else 1 for l in rand_pass]
    streak = 0
    for y in reversed(stream):
        if y:
            break
        streak += 1
    false_passes = sum(stream)
    cus = drift.cusum(stream)
    cus_now = cus["statistic"] >= cus["h"]  # the statistic decays with clean labels, so this is "alarming now", not "ever alarmed"
    last_label_at = max((l["reviewed_at"] for l in rand_pass), default=None)
    new_false_pass = any(not l["human_pass"] and l["reviewed_at"] > (st.get("last_label_at") or "") for l in rand_pass)
    est = audit_sampler.false_pass_estimate(rand_pass)
    pairs = [(l["human_pass"], l["judge_verdict"]) for l in blind]
    metrics = judge_metrics.summarize(pairs, thresh=L3_BARS) if pairs else None

    enter = _env_int("OUTER_LOOP_AUTH_L2_ENTER", 14)
    hold = _env_int("OUTER_LOOP_AUTH_L2_HOLD", 29)
    need_streak = hold if st.get("demotions", 0) else enter
    l1_min = _env_int("OUTER_LOOP_AUTH_L1_MIN_FINDINGS", 10)

    prev_level = int(st.get("level", 0))
    level = 0
    if len(findings) >= l1_min:
        level = 1
    else:
        reasons.append(f"{len(findings)} judged findings on file, L1 needs {l1_min}")
    if level >= 1 and streak >= need_streak and not cus_now:
        level = 2
    elif level >= 1:
        reasons.append(f"L2 needs {need_streak} consecutive clean blind random-PASS labels; has {streak}")
    if level >= 2:
        if streak >= hold and metrics and metrics["gate"]["ok"]:
            level = 3
        else:
            why = "; ".join(metrics["gate"]["failed"][:3]) if metrics else "no blind labels with a judge verdict yet"
            reasons.append(f"L3 needs a {hold}-clean streak and the Gate 1 bars on blind labels ({why})")

    # automatic demotions (recorded, and the stricter re-entry bar applies afterwards)
    demote: list[str] = []
    if st.get("fingerprint") and fp and st["fingerprint"] != fp and prev_level > 1:
        demote.append(f"judge fingerprint changed ({st['fingerprint']} -> {fp})")
    if prev_level >= 2 and new_false_pass:
        demote.append("a false pass in the random PASS slice")
    if prev_level >= 2 and cus_now:
        demote.append("CUSUM alarm on the false-pass stream")
    if demote:
        level = min(level, 1)
        reasons = demote + reasons
    if st.get("fingerprint") and fp and st["fingerprint"] != fp:
        reasons.append("fingerprint changed: labels from the previous judge configuration no longer count")

    out = {
        "scope": scope, "enabled": True, "level": level, "name": LEVELS[level], "fingerprint": fp, "previous_level": prev_level,
        "demoted": bool(demote), "reasons": reasons,
        "evidence": {
            "judged_findings": len(findings), "labels_current_judge": len(cur), "blind_labels": len(blind), "random_pass_blind": len(rand_pass),
            "clean_streak": streak, "false_passes": false_passes, "false_pass_estimate": est, "cusum": {"statistic": cus["statistic"], "alarm_now": cus_now, "h": cus["h"]},
            "streak_bound_false_pass_95": round(audit_sampler.clean_bound(streak), 4), "streak_needed": need_streak,
            "gate1_on_blind": None if not metrics else {"ok": metrics["gate"]["ok"], "failed": metrics["gate"]["failed"], "n": metrics["n"]},
        },
        **permissions(level),
    }
    if persist and (level != prev_level or fp != st.get("fingerprint") or last_label_at != st.get("last_label_at")):
        if demote and flags.enabled("OUTER_LOOP_L7_PAUSE_AUTO_ON_DEMOTION"):
            from . import dream  # local: dream imports the whole policy stack

            dream.auto_pause(base_dir, f"judge demoted in scope {scope}: " + "; ".join(demote)[:200])
        if demote:
            st["demotions"] = int(st.get("demotions", 0)) + 1
        if level != prev_level or demote:
            st["history"] = (st.get("history") or []) + [{"at": _now(), "from": prev_level, "to": level, "reasons": reasons[:4], "fingerprint": fp}]
        st["level"], st["fingerprint"], st["last_label_at"] = level, fp, last_label_at
        _save(base_dir, st)
    return out


def permissions(level: int) -> dict[str, Any]:
    return {
        "may_block": level >= 1,
        "may_auto_promote_reversible": level >= 2,
        "may_auto_promote_broader": level >= 3,
    }


def decide(
    base_dir: Path, project_id: str, audit_id: str, *, reversible: bool = True, stakes: str = "low", action_kind: Optional[str] = None,
    scope: Optional[str] = None,
) -> dict[str, Any]:
    """What the judge's verdict on an audit is allowed to do right now."""
    from . import policy_lifecycle  # local: policy_lifecycle imports a lot

    base_dir = Path(base_dir)
    scope = scope or policy_lifecycle.project_domain(base_dir, project_id) or "default"
    fs = [f for f in audit_sampler.judged_findings(base_dir, [project_id]) if f["audit_id"] == audit_id]
    if not fs:
        raise FileNotFoundError(f"no findings for {project_id}/{audit_id}")
    verdicts = {f["verdict"] for f in fs}
    overall = "fail" if "fail" in verdicts else ("unknown" if "unknown" in verdicts else "pass")
    auth = evaluate(base_dir, scope)
    level = auth["level"]
    if action_kind in ALWAYS_HUMAN:
        action, why = "hold_for_owner", f"{action_kind} is on the always-human list"
    elif overall == "fail":
        action, why = ("block", "the judge failed it and may block (L1+)") if level >= 1 else ("advise_block", "the judge failed it, but at L0 it only advises")
    elif overall == "unknown":
        action, why = "hold_for_owner", "the judge could not tell (unknown never passes)"
    elif level >= 3 or (level == 2 and reversible and stakes == "low"):
        action, why = "auto_promote_ok", f"judge passed it at {LEVELS[level]}"
    else:
        action, why = "hold_for_owner", f"judge passed it, but {LEVELS[level]} does not cover reversible={reversible}, stakes={stakes}"
    return {"project_id": project_id, "audit_id": audit_id, "judge_overall": overall, "action": action, "reason": why, "level": level, "level_name": LEVELS[level], "scope": scope}


def status(base_dir: Path) -> dict[str, Any]:
    d = Path(base_dir) / "authority"
    return {"scopes": {p.stem: json.loads(p.read_text()) for p in sorted(d.glob("*.json")) if p.name != "anchors.json"} if d.is_dir() else {}}
