"""Factory performance KPIs from recorded FIES events. Read-only, deterministic, no LLM, no network, no script in the output.

Every metric states numerator, denominator, source fields and inclusion rule. Status is one of:
  computed                  value measured from recorded events
  unavailable               never instrumented; nothing is estimated or backfilled
  insufficient_evidence     records exist but cannot support the claim
  undefined_zero_denominator  a rate with no denominator. This is NOT a rate of zero.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .principal_dashboard import CSS, UNAVAILABLE, _e, wrap_tables

SCHEMA = "factory-performance/1"
COMPUTED, UNAVAIL, INSUFFICIENT, UNDEFINED = "computed", "unavailable", "insufficient_evidence", "undefined_zero_denominator"
DISPOSABLE_PREFIXES = ("dt-", "disposable-")
MIN_TREND_POINTS = 3
RUN_EVENTS = ("inner_loop.run_started", "inner_loop.run_submitted", "inner_loop.evaluation_plan_submitted")
TERMINAL_PASS, TERMINAL_FAIL = {"pass", "passed", "passed_non_independent"}, {"fail", "failed"}
AI_PREFIXES, DET_PREFIXES = ("claude-", "chatgpt", "gpt-", "ai-"), ("deterministic-",)
BLOCKERS = Path(__file__).with_name("factory_performance_blockers.json")


# ------------------------------------------------------------------ statistics
def parse_ts(v):
    """UTC datetime, or None for missing/unparseable/timezone-less values (never guessed)."""
    if not isinstance(v, str):
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(timezone.utc) if t.tzinfo else None


def wilson(k: int, n: int, z: float = 1.96):
    if n <= 0:
        return None
    p, d = k / n, 1 + z * z / n
    c, h = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0.0, (c - h) / d), 4), round(min(1.0, (c + h) / d), 4)]


def percentile(vals, q: float):
    """Nearest-rank percentile; None for an empty sample."""
    if not vals:
        return None
    s = sorted(vals)
    return s[max(1, math.ceil(q / 100 * len(s))) - 1]


def sign_test_p(wins: int, losses: int):
    """Exact two-sided sign test (ties excluded); None when there is nothing to test."""
    n = wins + losses
    if n == 0:
        return None
    k = min(wins, losses)
    return round(min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n), 6)


# ---------------------------------------------------------------- metric shape
def M(mid, cat, label, *, status, value=None, unit="", num=None, den=None, defn, source, rule="", note="", refs=(), ci=None, n=None):
    return {"id": mid, "category": cat, "label": label, "status": status, "value": value, "unit": unit, "numerator": num,
            "denominator": den, "n": n, "ci95": ci, "definition": defn, "source": source, "inclusion": rule, "note": note,
            "refs": sorted(set(refs))[:8]}


def RATE(mid, cat, label, num, den, **kw):
    if den == 0:
        return M(mid, cat, label, status=UNDEFINED, num=num, den=den, n=0, **kw)
    return M(mid, cat, label, status=COMPUTED, value=round(num / den, 4), unit="ratio", num=num, den=den, ci=wilson(num, den), n=den, **kw)


def NA(mid, cat, label, *, defn, source, note, status=UNAVAIL, **kw):
    return M(mid, cat, label, status=status, defn=defn, source=source, note=note, **kw)


# --------------------------------------------------------------------- loading
def load(db_path) -> dict:
    """Open FIES strictly read-only; nothing is written, created or migrated."""
    c = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    try:
        return {t: [dict(r) for r in c.execute(f"SELECT * FROM {t}")]
                for t in ("events", "experiments", "assessments", "approvals")}
    finally:
        c.close()


def clean_events(rows):
    """Deduplicate, verify source hashes, drop disposable demos. Every drop is counted, never silent."""
    st, seen_id, seen_sig, out = Counter(), set(), set(), []
    for r in sorted(rows, key=lambda r: (str(r.get("occurred_at")), str(r.get("event_id")))):
        if r.get("event_id") in seen_id:
            st["duplicate_event_id"] += 1
            continue
        seen_id.add(r.get("event_id"))
        pj = r.get("payload_json")
        if not isinstance(pj, str):
            st["payload_missing"] += 1
            continue
        if hashlib.sha256(pj.encode()).hexdigest() != r.get("payload_sha256"):
            st["source_hash_mismatch"] += 1
            continue
        try:
            p = json.loads(pj)
        except ValueError:
            st["payload_unparseable"] += 1
            continue
        p = p if isinstance(p, dict) else {}
        if p.get("disposable") is True or str(r.get("project_id") or "").lower().startswith(DISPOSABLE_PREFIXES):
            st["excluded_disposable"] += 1
            continue
        sig = (r["event_type"], r.get("project_id"), r.get("run_id"), r["payload_sha256"])
        if sig in seen_sig:
            st["replayed_duplicate"] += 1
            continue
        seen_sig.add(sig)
        ts = parse_ts(r.get("occurred_at"))
        if ts is None:
            st["missing_or_naive_timestamp"] += 1
        out.append({**r, "payload": p, "ts": ts})
    st["input_events"], st["used_events"] = len(rows), len(out)
    return out, dict(st)


def _j(s):
    try:
        v = json.loads(s) if isinstance(s, str) else s
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _first(a, b, pick):
    return b if a is None else a if b is None else pick(a, b)


# ------------------------------------------------------------------------ runs
def build_runs(events):
    runs = {}
    for e in events:
        if e["event_type"] not in RUN_EVENTS or not e.get("project_id") or not e.get("run_id"):
            continue
        r = runs.setdefault((e["project_id"], e["run_id"]), {"project": e["project_id"], "run_id": e["run_id"], "refs": []})
        p, t = e["payload"], e["event_type"]
        r["refs"].append(e["event_id"])
        if t == "inner_loop.run_started":
            r.update(has_started=True, run_number=p.get("run_number"), started=_first(r.get("started"), e["ts"], min))
        elif t == "inner_loop.run_submitted":
            r.update(has_submitted=True, submitted=_first(r.get("submitted"), e["ts"], min), outcome=p.get("outcome"),
                     gate=p.get("inner_loop_gate_status"), commit=bool(p.get("commit_sha")), phase=p.get("phase"))
        else:
            r.update(has_plan=True, plan=p.get("outcome"))
    return list(runs.values())


def _hours(r):
    a, b = r.get("started"), r.get("submitted")
    return None if a is None or b is None or b < a else (b - a).total_seconds() / 3600


# --------------------------------------------------------------------- compute
def compute(data: dict, *, as_of=None, window_days=None, tz: str = "Asia/Jakarta") -> dict:
    events, integrity = clean_events(data["events"])
    stamped = [e["ts"] for e in events if e["ts"]]
    end = as_of or (max(stamped) if stamped else None)
    start = end - timedelta(days=window_days) if window_days and end else None
    inwin = (lambda ts: True) if window_days is None else (lambda ts: ts is not None and end is not None and start <= ts <= end)
    ev = [e for e in events if inwin(e["ts"])]
    ex = [x for x in data["experiments"] if inwin(parse_ts(x.get("created_at")))]
    asm = [x for x in data["assessments"] if inwin(parse_ts(x.get("created_at")))]
    by = defaultdict(list)
    for e in ev:
        by[e["event_type"]].append(e)
    ids = lambda es: [e["event_id"] for e in es]  # noqa: E731
    zone = ZoneInfo(tz)
    runs = build_runs(ev)
    started = [r for r in runs if r.get("has_started")]
    m: list[dict] = []

    # ---- productivity
    m.append(M("runs_started", "productivity", "Runs started", status=COMPUTED, value=len(started), unit="runs", n=len(started),
               defn="Distinct (project_id, run_id) with an inner_loop.run_started event.", source="events.inner_loop.run_started",
               refs=[x for r in started for x in r["refs"]]))
    m.append(RATE("run_completion", "productivity", "Started runs that were submitted", sum(1 for r in started if r.get("has_submitted")), len(started),
                  defn="Started runs that also have inner_loop.run_submitted / started runs.", source="events.inner_loop.run_started, run_submitted",
                  rule="Submissions without a start event are counted in integrity.orphan_submissions, not here."))
    hrs = [h for h in map(_hours, started) if h is not None]
    paused = sum(1 for r in started if r.get("phase") == "paused")
    if hrs:
        m.append(M("lead_time_median_h", "productivity", "Lead time, median (start to submit)", status=COMPUTED, value=round(percentile(hrs, 50), 3), unit="hours", n=len(hrs),
                   defn="Recorded time between run_started and run_submitted, nearest-rank median.", source="events.occurred_at of run_started, run_submitted",
                   rule="Only runs with both timestamps, submit not before start.",
                   note=f"Event-record time, includes pauses ({paused} of {len(started)} runs were in phase 'paused'). Not human wait time."))
        m.append(M("lead_time_p90_h", "productivity", "Lead time, 90th percentile", status=COMPUTED, value=round(percentile(hrs, 90), 3), unit="hours", n=len(hrs),
                   defn="Nearest-rank 90th percentile of the same sample.", source="events.occurred_at", note="Small samples make high percentiles unstable." if len(hrs) < 10 else ""))
    else:
        m.append(NA("lead_time_median_h", "productivity", "Lead time, median (start to submit)", status=INSUFFICIENT, defn="Recorded time between run_started and run_submitted.",
                    source="events.occurred_at", note="No run has both valid timestamps."))
    plans = [r for r in runs if r.get("has_plan") and r.get("plan") is not None]
    m.append(RATE("locally_promoted", "productivity", "Runs locally promoted (not independent)", sum(1 for r in plans if r["plan"] == "promoted"), len(plans),
                  defn="Runs whose evaluation_plan_submitted outcome is 'promoted' / runs with a recorded plan outcome.", source="events.inner_loop.evaluation_plan_submitted.outcome",
                  note="Local factory promotion. It is NOT independent acceptance.", refs=[x for r in plans for x in r["refs"]]))
    m.append(M("artifacts_registered", "productivity", "Artifacts registered", status=COMPUTED, value=len(by["capability.artifact_registered"]), unit="artifacts", n=len(by["capability.artifact_registered"]),
               defn="capability.artifact_registered events.", source="events.capability.artifact_registered", refs=ids(by["capability.artifact_registered"])))
    blocked = Counter(x["status"] for x in ex if x.get("status") == "blocked")
    props = Counter((e["payload"].get("review_status") or "unknown") for e in by["self_improvement.proposal_created"])
    m.append(M("backlog_blocked", "productivity", "Blocked items (experiments + self-improvement proposals)", status=COMPUTED, value=blocked["blocked"] + sum(v for k, v in props.items() if k.startswith(("blocked", "requires"))),
               unit="items", defn="Experiments with status 'blocked' plus proposals with review_status blocked_* or requires_*.", source="experiments.status, events.self_improvement.proposal_created.review_status",
               note="Blocked DURATION is unavailable: no unblock events are recorded."))
    m.append(NA("artifact_reuse", "productivity", "Artifact reuse", defn="Share of runs that reused a prior artifact.", source="none",
                note="Reuse is not a structured field; it exists only in free-text task notes."))
    m.append(NA("review_wait", "productivity", "Time waiting for review", defn="Time from candidate to review decision.", source="none",
                note="No review-request or review-decision events exist."))

    # ---- quality
    fr_cand, fr_owner = by["frozen_review.candidate_registered"], [e for e in by["frozen_review.owner_decision_recorded"] if e["payload"].get("status") == "owner_authorized"]
    ind_exp = [x for x in ex if _j(x.get("gate_json")).get("independent_evaluation") is True]
    ind_exp_acc = sum(1 for x in ind_exp if _j(x.get("gate_json")).get("verdict") in ("accept", "accepted", "pass"))
    ind_acc = len(fr_owner)
    m.append(M("independent_accepted", "quality", "Independently accepted artifacts", status=COMPUTED, value=ind_acc, unit="artifacts", n=ind_acc,
               defn="frozen_review.owner_decision_recorded events with status owner_authorized (FR-001 path only).", source="events.frozen_review.*",
               note="Device-side owner_authorized is a claim until verified off-device with the owner's own keys.", refs=ids(fr_owner)))
    m.append(RATE("independent_acceptance", "quality", "Independent acceptance rate (FR-001)", ind_acc, len(fr_cand),
                  defn="FR-001 owner_authorized / candidates registered for FR-001 review.", source="events.frozen_review.candidate_registered",
                  note="Zero denominator means no artifact has been submitted for FR-001 review. The rate is undefined, not 0%." if not fr_cand else ""))
    m.append(RATE("exp_gate_accepted", "quality", "Experiments flagged independent_evaluation that the gate accepted", ind_exp_acc, len(ind_exp),
                  defn="experiments with gate_json.independent_evaluation=true and verdict accept/accepted/pass / experiments with that flag true.", source="experiments.gate_json",
                  note="The flag is a recorded field set by the evaluation harness. It is not an authenticated independent review and is not FR-001. Verdicts such as 'provisional' or 'inconclusive' are not acceptance."))
    proj_runs = defaultdict(list)
    for r in started:
        proj_runs[r["project"]].append(r)
    first = []
    for p, rs in proj_runs.items():
        rs.sort(key=lambda r: (r.get("run_number") if _num(r.get("run_number")) else 10 ** 9, str(r.get("started"))))
        if rs[0].get("plan") is not None:
            first.append(rs[0])
    m.append(RATE("first_pass", "quality", "First-pass local promotion", sum(1 for r in first if r["plan"] == "promoted"), len(first),
                  defn="Projects whose earliest run (lowest run_number) was promoted / projects whose earliest run has a plan outcome.", source="events.inner_loop.*",
                  note="Local promotion, not independent acceptance."))
    m.append(RATE("rework", "quality", "Projects needing more than one run (rework proxy)", sum(1 for rs in proj_runs.values() if len(rs) > 1), len(proj_runs),
                  defn="Projects with 2 or more started runs / projects with at least one started run.", source="events.inner_loop.run_started",
                  note="A proxy: a second run can also be a planned extension, which FIES does not distinguish."))
    complete = [r for r in started if r.get("has_submitted") and r.get("commit") and r.get("has_plan")]
    m.append(RATE("run_evidence_complete", "quality", "Runs with complete lifecycle evidence", len(complete), len(started),
                  defn="Runs with start, submit (with commit_sha) and evaluation plan events / started runs.", source="events.inner_loop.*"))
    sr = by["scenario.result"]
    term = [e for e in sr if e["payload"].get("status") in TERMINAL_PASS | TERMINAL_FAIL]
    m.append(RATE("scenario_pass", "quality", "Scenario results passing", sum(1 for e in term if e["payload"]["status"] in TERMINAL_PASS), len(term),
                  defn="scenario.result with a pass-type status / scenario.result with a terminal status.", source="events.scenario.result.status",
                  rule="Status 'candidate' is not terminal and is excluded.",
                  note=("No failing result is recorded. Failures may not be written to FIES, so this can be recording bias, not perfection."
                        if term and not any(e["payload"]["status"] in TERMINAL_FAIL for e in term) else ""),
                  refs=ids(term)))
    ck = by["self_improvement.check_completed"]
    m.append(RATE("si_check_pass", "quality", "Self-improvement checks passing", sum(1 for e in ck if e["payload"].get("passed") is True), len(ck),
                  defn="self_improvement.check_completed with passed=true / all such events.", source="events.self_improvement.check_completed.passed", refs=ids(ck)))
    gated = [x for x in ex if "regression_detected" in _j(x.get("gate_json"))]
    m.append(RATE("regression", "quality", "Experiments with a detected regression", sum(1 for x in gated if _j(x["gate_json"])["regression_detected"] is True), len(gated),
                  defn="experiments whose gate records regression_detected=true / experiments that record the field.", source="experiments.gate_json.regression_detected"))
    cls = lambda r: "ai_proxy" if str(r).lower().startswith(AI_PREFIXES) else "deterministic" if str(r).lower().startswith(DET_PREFIXES) else "named_other"  # noqa: E731
    for k, lab in (("ai_proxy", "AI-proxy"), ("named_other", "named (human or other, identity unverified)"), ("deterministic", "deterministic validator")):
        rows = [a for a in asm if cls(a.get("reviewer_id")) == k]
        m.append(RATE(f"assess_revision_{k}", "quality", f"Case assessments requesting revision, {lab} reviewers",
                      sum(1 for a in rows if a.get("decision") == "needs_revision"), len(rows),
                      defn="assessments with decision 'needs_revision' / assessments by this reviewer class.", source="assessments.decision, reviewer_id",
                      note="Assessments of seed evaluation cases. Not independent artifact review."))

    # ---- autonomy
    ha = by["human_authorization"]
    m.append(M("human_auth_records", "autonomy", "Recorded human authorizations", status=COMPUTED, value=len(ha), unit="records", n=len(ha),
               defn="human_authorization events.", source="events.human_authorization", note="Free-form records, none linked to a run_id: a lower bound, not an intervention count.", refs=ids(ha)))
    m.append(NA("runs_without_human", "autonomy", "Runs completed without human intervention", status=INSUFFICIENT, defn="Runs with no human action / runs.", source="none per run",
                note="Interventions are not recorded per run, so this ratio cannot be computed."))
    m.append(NA("handback_success", "autonomy", "Agent handback success", defn="Successful subagent handbacks / handbacks.", source="none", note="Plugin handbacks are not written to FIES."))
    m.append(NA("manual_recovery", "autonomy", "Manual recovery frequency", defn="Owner recoveries per period.", source="none", note="Not instrumented."))
    ab = by["audit.abandoned"]
    m.append(M("audits_abandoned", "autonomy", "Audits abandoned by recorded decision", status=COMPUTED, value=len(ab), unit="audits", n=len(ab),
               defn="audit.abandoned events.", source="events.audit.abandoned", note="Counts a decision, not the cause of any failure.", refs=ids(ab)))

    # ---- efficiency
    extra = len(started) - len(proj_runs)
    m.append(RATE("retry_overhead", "efficiency", "Retry overhead (extra runs)", extra, len(started),
                  defn="(started runs - projects) / started runs.", source="events.inner_loop.run_started", note="Counts extra runs only, not retried steps inside a run."))
    for mid, lab in (("compute_use", "Compute / resource use"), ("token_use", "Token use"), ("api_cost", "API cost"), ("cost_per_accepted", "Cost per accepted artifact")):
        m.append(NA(mid, "efficiency", lab, defn=f"{lab}.", source="none", note="No cost, token or resource events are recorded in FIES. Not estimated."))
    m.append(NA("lane_time", "efficiency", "Time per lane", status=INSUFFICIENT, defn="Elapsed time by lane U/R/E.", source="events.scenario.result.lane",
                note=f"Lane is recorded on {sum(1 for e in sr if 'lane' in e['payload'])} of {len(sr)} scenario results only."))

    # ---- self-improvement
    n_ex, appr = len(ex), sum(1 for x in ex if x.get("approved_by"))
    m.append(RATE("exp_approved", "self_improvement", "Experiments approved by the owner", appr, n_ex, defn="experiments with approved_by set / experiments.", source="experiments.approved_by",
                  note="Zero here is a measured zero over a known denominator."))
    exv = []
    for x in ex:
        mm, g = _j(x.get("metrics_json")), _j(x.get("gate_json"))
        b, c = mm.get("baseline_mean"), mm.get("candidate_mean")
        d = round(c - b, 9) if _num(b) and _num(c) else None
        deltas = [(p if _num(p) else p.get("delta") if isinstance(p, dict) else None) for p in (mm.get("pairs") if isinstance(mm.get("pairs"), list) else [])]
        deltas = [p for p in deltas if _num(p)]
        exv.append({"name": x.get("name"), "generation": mm.get("generation"), "domain": mm.get("domain"), "status": x.get("status"), "baseline": b, "candidate": c,
                    "delta": d, "recorded_delta": mm.get("delta_mean"), "pairs": len(mm["pairs"]) if isinstance(mm.get("pairs"), list) else mm.get("pairs"),
                    "wins": sum(1 for p in deltas if p > 0), "losses": sum(1 for p in deltas if p < 0), "evidence_level": g.get("evidence_level"),
                    "independent": g.get("independent_evaluation"), "approved": bool(x.get("approved_by")), "experiment_id": x.get("experiment_id")})
    for v in exv:
        v["sign_p"] = sign_test_p(v["wins"], v["losses"])
    incons = [v["name"] for v in exv if v["delta"] is not None and _num(v["recorded_delta"]) and abs(v["delta"] - v["recorded_delta"]) > 5e-4]
    integrity["delta_inconsistent"] = len(incons)
    measured = [v for v in exv if v["delta"] is not None]
    m.append(M("exp_measured", "self_improvement", "Experiments with both scores measured", status=COMPUTED, value=len(measured), unit="experiments", n=len(measured),
               defn="experiments with numeric baseline_mean and candidate_mean.", source="experiments.metrics_json",
               note="Deltas are listed per generation and never pooled: metrics and datasets differ between generations."))
    m.append(M("exp_status", "self_improvement", "Experiments by status", status=COMPUTED, value=dict(sorted(Counter(x.get("status") for x in ex).items())), unit="experiments", n=n_ex,
               defn="count of experiments per status.", source="experiments.status"))
    m.append(NA("playbook_effectiveness", "self_improvement", "Playbook version effectiveness", status=INSUFFICIENT, defn="Outcome change after a playbook version was activated.",
                source="events.playbook_activation.*", note=f"{len(by['playbook_activation.activated'])} activation(s) recorded, with no matched before/after outcomes."))
    doms = defaultdict(list)
    for v in measured:
        doms[v["domain"] or "unknown"].append(v)
    enough = {d: vs for d, vs in doms.items() if len(vs) >= MIN_TREND_POINTS and d != "unknown"}
    note = "; ".join(f"{d}: {len(vs)} point(s)" for d, vs in sorted(doms.items())) or "No measured generation."
    if enough:
        series = {d: " ".join(f"{v['delta']:+.4f}" for v in sorted(vs, key=lambda v: str(v["generation"]))) for d, vs in sorted(enough.items())}
        m.append(M("domain_trend", "self_improvement", "Per-generation candidate-minus-baseline deltas by domain", status=COMPUTED, value=series, unit="deltas", n=sum(len(v) for v in enough.values()),
                   defn=f"Domains with at least {MIN_TREND_POINTS} measured generations, deltas ordered by generation id.", source="experiments.metrics_json",
                   note="Listed, not fitted: no trend or improvement is claimed. Scores saturate near 1.0 and generations use different cases. " + note))
    else:
        m.append(NA("domain_trend", "self_improvement", "Per-generation deltas by domain", status=INSUFFICIENT, defn=f"Needs at least {MIN_TREND_POINTS} measured generations in one domain.", source="experiments.metrics_json.domain", note=note))

    # ---- evidence coverage
    n_ev = len(ev)
    for mid, lab, num, defn in (("cov_project", "Events linked to a project", sum(1 for e in ev if e.get("project_id")), "events with project_id / events"),
                                ("cov_run", "Events linked to a run", sum(1 for e in ev if e.get("run_id")), "events with run_id / events"),
                                ("cov_artifact", "Events linked to an artifact id", sum(1 for e in ev if e.get("artifact_id")), "events with artifact_id / events")):
        m.append(RATE(mid, "evidence", lab, num, n_ev, defn=defn, source="events"))
    m.append(M("independent_reviews_recorded", "evidence", "Independent review events recorded", status=COMPUTED, value=len(by["frozen_review.review_recorded"]), unit="events",
               n=len(by["frozen_review.review_recorded"]), defn="frozen_review.review_recorded events.", source="events.frozen_review.review_recorded"))

    series_days = Counter(e["ts"].astimezone(zone).date().isoformat() for e in by["inner_loop.run_started"] if e["ts"])
    dom_rows = defaultdict(lambda: {"results": 0, "pass": 0})
    for e in term:
        for d in (e["payload"].get("domain") if isinstance(e["payload"].get("domain"), list) else []):
            dom_rows[str(d)]["results"] += 1
            dom_rows[str(d)]["pass"] += e["payload"]["status"] in TERMINAL_PASS
    arts = [{"event_id": e["event_id"], "at": e["ts"].isoformat() if e["ts"] else None, "kind": e["payload"].get("kind"), "producer": e["payload"].get("producer"),
             "size_bytes": e["payload"].get("size_bytes"), "sha256": e["payload"].get("artifact_sha256")} for e in by["capability.artifact_registered"]]
    return {"schema": SCHEMA, "as_of": end.isoformat() if end else None, "tz": tz,
            "window": {"days": window_days, "start": start.isoformat() if start else None, "end": end.isoformat() if end else None},
            "integrity": {**integrity, "orphan_submissions": sum(1 for r in runs if r.get("has_submitted") and not r.get("has_started")),
                          "runs_unlinked_events": sum(1 for e in ev if e["event_type"] in RUN_EVENTS and not (e.get("project_id") and e.get("run_id"))),
                          "delta_inconsistent_names": incons},
            "metrics": m, "experiments": exv, "series": {"runs_started_per_day": sorted(series_days.items())},
            "tables": {"domains": {d: v for d, v in sorted(dom_rows.items())}, "artifacts": arts,
                       "projects": [{"project": p, "runs": len(rs), "plans": [r.get("plan") for r in rs]} for p, rs in sorted(proj_runs.items())]}}


# ---------------------------------------------------------------------- render
EXTRA_CSS = (":root{--lk:#0b5cad}@media(prefers-color-scheme:dark){:root{--lk:#79b8ff}}"
             ".kpi small{color:var(--fg);font-size:13px}.tabs>input{position:absolute;opacity:0}.tabs>label{display:inline-block;padding:.4em .9em;border:1px solid var(--bd);border-radius:6px;margin:0 .4em .6em 0;cursor:pointer}"
             ".tabs>input:checked+label{background:var(--hd);font-weight:600}.tabs>input:focus-visible+label{outline:2px solid var(--fg)}"
             ".panel{display:none}#w-all:checked~.p-all,#w-7:checked~.p-7{display:block}"
             ".st-computed{color:var(--ok)}.st-unavailable,.st-insufficient_evidence{color:var(--wn)}.st-undefined_zero_denominator{color:var(--bad)}"
             "td.v{white-space:nowrap}svg text{font:12px sans-serif;fill:currentColor}svg{max-width:100%;height:auto}.cap{margin:.8em 0 .2em;font-weight:600}.lead{font-size:18px}.toc,.jump{display:flex;flex-wrap:wrap;gap:6px 14px;margin:8px 0}a{color:var(--lk);text-decoration:underline}.tw th,.tw td{padding:4px 4px}.tw th{white-space:nowrap}@media(min-width:601px){.tw th{white-space:normal}}.tw2{overflow-x:auto;max-width:100%}.tw2 svg{max-width:none}.toc summary{font-weight:600}.hint{display:none;font-size:13px;color:var(--mut);margin:.5em 0 .1em}@media(max-width:600px){.hint{display:block}}.tw th:first-child,.tw td:first-child{position:sticky;left:0;background:var(--bg);box-shadow:1px 0 0 var(--bd)}.toc nav{margin-top:6px}.skip{position:absolute;left:-999px}.skip:focus{left:8px}summary{cursor:pointer}")
CATS = (("productivity", "Throughput and lead time"), ("quality", "Quality of results"), ("autonomy", "Autonomy and intervention"), ("efficiency", "Efficiency and resources"),
        ("self_improvement", "Self-improvement and playbook evolution"), ("evidence", "Evidence coverage"))


def show(x: dict) -> str:
    s, v = x["status"], x["value"]
    if s == UNAVAIL:
        return UNAVAILABLE
    if s == INSUFFICIENT:
        return "Insufficient evidence"
    if s == UNDEFINED:
        return f"Undefined (denominator {x['denominator']})"
    if x["unit"] == "ratio":
        ci = x["ci95"]
        return f"{v * 100:.1f}% ({x['numerator']}/{x['denominator']}; 95% CI {ci[0] * 100:.0f}-{ci[1] * 100:.0f}%)"
    if isinstance(v, dict):
        return ", ".join(f"{k}: {n}" for k, n in v.items()) or "none"
    return f"{v} {x['unit']}".strip()


def _rows(ms) -> str:
    out = []
    for x in ms:
        why = "".join(f"<p><b>{k}:</b> {_e(x[f])}</p>" for k, f in (("Definition", "definition"), ("Source", "source"), ("Inclusion", "inclusion"), ("Note", "note")) if x[f])
        refs = f"<p><b>Event refs:</b> <small>{_e(', '.join(r[:8] for r in x['refs']))}{' ...' if x['n'] and x['n'] > len(x['refs']) else ''}</small></p>" if x["refs"] else ""
        out.append(f"<tr><th scope=row>{_e(x['label'])}</th><td class=v>{_e(show(x))}</td><td class=\"st-{x['status']}\">{_e(x['status'].replace('_', ' '))}</td>"
                   f"<td><details><summary>definition and sources</summary>{why}{refs}</details></td></tr>")
    return "<table><thead><tr><th scope=col>Metric</th><th scope=col>Value</th><th scope=col>Status</th><th scope=col>How computed</th></tr></thead><tbody>" + "".join(out) + "</tbody></table>"


def bars(items, title: str) -> str:
    if not items:
        return f"<p class=mut>{_e(title)}: no data in this window.</p>"
    top, w, h = max(c for _, c in items) or 1, 36, 120
    bs = "".join(f"<g><rect x={i * w + 4} y={h - int(c / top * (h - 20))} width={w - 10} height={int(c / top * (h - 20))} fill=currentColor opacity=.55 />"
                 f"<text x={i * w + 4} y={h - int(c / top * (h - 20)) - 3}>{c}</text><text x={i * w + 2} y={h + 12} transform=\"rotate(35 {i * w + 2} {h + 12})\">{_e(d[5:])}</text></g>"
                 for i, (d, c) in enumerate(items))
    return f"<p class=cap>{_e(title)}</p><svg role=img aria-label=\"{_e(title)}\" viewBox=\"0 0 {len(items) * w + 10} {h + 40}\" width=\"{min(len(items) * w + 10, 900)}\" height={h + 40}><title>{_e(title)}</title>{bs}</svg>"


EVIDENCE_LABELS = {"objective_verified": "Objective checks passed", "objective_verified_non_independent": "Objective checks, not independent",
                   "provisional_single_session": "Provisional, one session"}


def _ev(v) -> str:
    return EVIDENCE_LABELS.get(v, str(v).replace("_", " ")) if v else UNAVAILABLE


def _gen_label(v: dict, latest) -> str:
    """Generation plus short experiment id, so unlabeled or duplicate-generation rows are distinguishable; newest labeled generation is marked."""
    g = v.get("generation")
    base = str(g) if g not in (None, "") else "unlabeled generation"
    eid = str(v.get("experiment_id") or "")[:8]
    return f"{base} [{eid}]" + (" (latest)" if latest and g == latest else "") if eid else base + (" (latest)" if latest and g == latest else "")


def _hint_wide_tables(h: str) -> str:
    """Phones: say that wide tables scroll sideways (no script on this page, so the hint is CSS-gated to narrow screens)."""
    return h.replace('<div class="tw">', '<p class=hint>Wide tables scroll sideways; the first column stays in view.</p><div class="tw" tabindex="0" role="region" aria-label="Scrollable table">')


def _blank(v) -> str:
    return str(v) if v not in (None, "") else "(not recorded)"


def delta_bars(exps, title: str) -> str:
    """One slot per generation row (labelled with generation + short experiment id). Rows without a measured delta get a 'no score' slot, never silently dropped."""
    pts = [(_gen_label(v, None).replace("unlabeled generation", "unlabeled"), v["delta"] if isinstance(v.get("delta"), (int, float)) else None) for v in exps]
    if not any(d is not None for _, d in pts):
        return ""
    top = max(max((abs(d) for _, d in pts if d is not None), default=0.1), 0.1)
    w, h, mid = 72, 150, 75
    bs = []
    for i, (g, d) in enumerate(pts):
        lx, ly = i * w + 8, h + 14
        lab = f"<text x={lx} y={ly} transform=\"rotate(30 {lx} {ly})\">{_e(g)}</text>"
        if d is None:
            bs.append(f"<g><text x={i * w + 4} y={mid - 4}>no score</text>{lab}</g>")
            continue
        bh = int(abs(d) / top * (mid - 20))
        y = mid - bh if d >= 0 else mid
        ty = y - 4 if d >= 0 else y + max(bh, 1) + 13
        bs.append(f"<g><rect x={i * w + 8} y={y} width={w - 24} height={max(bh, 1)} fill=currentColor opacity=.55 /><text x={i * w + 4} y={ty}>{d:+.3f}</text>{lab}</g>")
    return (f"<p class=cap>{_e(title)}</p><p class=hint>Swipe the chart sideways to see every generation.</p><div class=tw2 tabindex=0 role=region aria-label='Scrollable chart'><svg role=img aria-label=\"{_e(title)}\" viewBox=\"0 0 {len(pts) * w + 130} {h + 70}\" width={len(pts) * w + 130} height={h + 70}>"
            f"<title>{_e(title)}</title><line x1=0 y1={mid} x2={len(pts) * w + 8} y2={mid} stroke=currentColor opacity=.4 />{''.join(bs)}</svg></div>")


def _pct(x: dict):
    if x["status"] == COMPUTED and x["unit"] == "ratio":
        return f"{x['value'] * 100:.1f}%", f"{x['numerator']} of {x['denominator']}"
    return show(x), ""


def _verdict(r: dict, blockers: list[dict]) -> str:
    g = {x["id"]: x for x in r["metrics"]}
    acc = g["independent_accepted"]["value"]
    open_n = sum(1 for b in blockers if str(b["status"]).startswith(("open", "blocked", "deployed")))
    own_n = sum(1 for b in blockers if str(b.get("owner_action", "")).startswith("Yes"))
    lead = ("<b>The recorded evidence does not demonstrate independently accepted work.</b> Runs are being submitted, but no result has passed independent review, so the page cannot show the factory improving."
            if acc == 0 else f"<b>{_e(acc)} independently accepted artifact(s) are recorded.</b> See the evidence below for how far that supports the factory working.")
    sub, sub_s = _pct(g["run_completion"])
    ea = g["exp_approved"]
    cards = (f"<div class=kpi><b>{_e(g['runs_started']['value'])}</b><small>runs started</small></div>"
             f"<div class=kpi><b>{_e(sub)}</b><small>submitted ({_e(sub_s)})</small></div>"
             f"<div class=kpi><b>{_e(acc)}</b><small>independently accepted; rate {_e(show(g['independent_acceptance']))}</small></div>"
             f"<div class=kpi><b>{_e(str(ea['numerator']) + ' of ' + str(ea['denominator'])) if ea['status'] == COMPUTED else _e(show(ea))}</b><small>experiments approved by the owner</small></div>"
             f"<div class=kpi><b>{open_n} open</b><small>{own_n} need owner action (see blockers)</small></div>")
    return f"<section id=verdict aria-labelledby=vh><h2 id=vh>Verdict</h2><p class=lead>{lead}</p><div class=kpis>{cards}</div></section>"


def _panel(r: dict, label: str, pre: str = "a", suffix: str = "") -> str:
    by_cat = defaultdict(list)
    for x in r["metrics"]:
        by_cat[x["category"]].append(x)
    g = {x["id"]: x for x in r["metrics"]}
    head = (f"<p><b>{_e(label)}.</b> {_e(show(g['runs_started']))}; {_e(show(g['run_completion']))} submitted; {_e(show(g['locally_promoted']))} locally promoted. "
            f"Independently accepted artifacts: <b>{_e(g['independent_accepted']['value'])}</b>. Independent acceptance rate: <b>{_e(show(g['independent_acceptance']))}</b>. "
            f"Experiments approved by the owner: {_e(show(g['exp_approved']))}.</p>")
    if g["independent_accepted"]["value"] == 0:
        head += "<p>Local promotion and same-session results are not independent validation.</p>"
    latest_gen = max((str(v['generation']) for v in r["experiments"] if v.get('generation')), default=None)
    exps = "".join(f"<tr><td>{_e(_gen_label(v, latest_gen))}</td><td>{_e(_blank(v['domain']))}</td><td>{_e(v['status'])}</td><td>{_e(v['baseline'] if v['baseline'] is not None else UNAVAILABLE)}</td>"
                   f"<td>{_e(v['candidate'] if v['candidate'] is not None else UNAVAILABLE)}</td><td>{_e(v['delta'] if v['delta'] is not None else UNAVAILABLE)}</td>"
                   f"<td>{_e(v['pairs'] if v['pairs'] is not None else UNAVAILABLE)}</td><td>{_e(v['sign_p'] if v['sign_p'] is not None else UNAVAILABLE)}</td>"
                   f"<td>{_e(_ev(v['evidence_level']))}</td><td>{'yes' if v['independent'] is True else 'no/unknown'}</td><td>{'yes' if v['approved'] else 'no'}</td></tr>" for v in r["experiments"])
    exp_t = (delta_bars(r["experiments"], "Candidate minus baseline score, per generation (not pooled; scores near 1.0 saturate)")
             + "<table><thead><tr><th scope=col>Gen</th><th scope=col>Domain</th><th scope=col>Status</th><th scope=col>Baseline</th><th scope=col>Candidate</th><th scope=col>Delta</th>"
             "<th scope=col>Pairs</th><th scope=col>Sign-test p</th><th scope=col>Evidence</th><th scope=col>Independent evaluation flag (not acceptance)</th><th scope=col>Approved</th></tr></thead><tbody>" + exps + "</tbody></table>") if exps else "<p>No experiment in this window.</p>"
    dom = "".join(f"<tr><th scope=row>{_e(d)}</th><td>{v['results']}</td><td>{v['pass']}</td></tr>" for d, v in r["tables"]["domains"].items())
    dom_t = ("<table><thead><tr><th scope=col>Domain</th><th scope=col>Terminal results</th><th scope=col>Passing</th></tr></thead><tbody>" + dom + "</tbody></table>") if dom else "<p>No domain-tagged result.</p>"
    art = "".join(f"<tr><td>{_e((a['event_id'] or '')[:8])}</td><td>{_e(a['at'] or UNAVAILABLE)}</td><td>{_e(a['kind'])}</td><td>{_e(a['producer'])}</td><td>{_e(a['size_bytes'])}</td><td><small>{_e(a['sha256'])}</small></td></tr>"
                  for a in r["tables"]["artifacts"])
    art_t = ("<table><thead><tr><th scope=col>Event</th><th scope=col>Recorded</th><th scope=col>Kind</th><th scope=col>Producer</th><th scope=col>Bytes</th><th scope=col>SHA-256</th></tr></thead><tbody>" + art + "</tbody></table>") if art else "<p>No artifact registered in this window.</p>"
    proj = "".join(f"<tr><th scope=row>{_e(p['project'])}</th><td>{p['runs']}</td><td>{_e(', '.join(str(x) for x in p['plans']))}</td></tr>" for p in r["tables"]["projects"])
    proj_t = ("<table><thead><tr><th scope=col>Project</th><th scope=col>Runs</th><th scope=col>Plan outcomes</th></tr></thead><tbody>" + proj + "</tbody></table>") if proj else "<p>No project run in this window.</p>"
    ig = r["integrity"]
    integ = "<table><tbody>" + "".join(f"<tr><th scope=row>{_e(k)}</th><td>{_e(v)}</td></tr>" for k, v in sorted(ig.items()) if k != "delta_inconsistent_names") + "</tbody></table>"
    secs = [("overview", "Executive overview", head + bars(r["series"]["runs_started_per_day"], f"Runs started per day ({r['tz']})"))]
    secs += [(c, t, _rows(by_cat[c])) for c, t in CATS if by_cat[c]]
    secs += [("domains", "Domain comparison", dom_t), ("experiments", "Experiments, one row per generation (never pooled)", exp_t),
             ("playbook", "Playbook and domain evidence", "<p class=mut>Playbook effectiveness is shown in the self-improvement table above; it stays Insufficient evidence until matched before/after outcomes are recorded. Domain results are in the domain comparison table.</p>"),
             ("projects", "Projects", proj_t), ("artifacts", "Artifact explorer (registered artifacts)", art_t),
             ("integrity", "Data integrity of this slice", "<p class=mut>Events dropped before any metric, with the reason.</p>" + integ)]
    toc = f"<details class=toc><summary>Sections in {_e(label)}</summary><nav aria-label=\"Sections in {_e(label)}\" class=jump>" + " ".join(f"<a href=\"#{pre}-{i}\">{_e(t)}</a>" for i, t, _ in secs) + "</nav></details>"
    return toc + "".join(f"<section><h2 id=\"{pre}-{i}\">{_e(t)}{suffix}</h2>{h}</section>" for i, t, h in secs)


def render(all_t: dict, last7: dict, blockers: list[dict]) -> str:
    bl = sorted(blockers, key=lambda x: 0 if str(x.get("owner_action", "")).startswith("Yes") else 1)
    b = "".join(f"<tr><th scope=row>{_e(x['title'])}</th><td>{_e(x['status'])}</td><td>{_e(x.get('owner_action', 'Not recorded'))}</td><td>{_e(x['as_of'])}</td><td>{_e(x['source'])}</td></tr>" for x in bl)
    b_t = (f"<table><thead><tr><th scope=col>Item</th><th scope=col>Status</th><th scope=col>Needs owner action</th><th scope=col>As of</th><th scope=col>Source</th></tr></thead><tbody>{b}</tbody></table>"
           if b else "<p>No blocker list supplied.</p>")
    return _hint_wide_tables(wrap_tables(
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        f"<title>AI Factory performance</title><style>{CSS}{EXTRA_CSS}</style></head><body>"
        "<a class=skip href=#main>Skip to content</a>"
        "<header><h1>AI Factory performance</h1><p>Is the factory effective, efficient, reliable, autonomous and improving, and what evidence says so?</p></header>"
        '<nav class=jump aria-label="Page"><a href="#verdict">Verdict</a> <a href="#how">How to read this page</a> <a href="#window">Time window</a> <a href="#blockers">Blockers</a> <a href="#limits">Definitions</a></nav>'
        f"<main id=main><div class=ribbon role=status><span><b>As of:</b> {_e(all_t['as_of'] or UNAVAILABLE)}</span><span><b>Day buckets:</b> {_e(all_t['tz'])}</span><span><b>Schema:</b> {SCHEMA}</span><span><b>Source:</b> read-only FIES snapshot as of the time above. Not evidence of self-improvement.</span></div>"
        f"{_verdict(all_t, blockers)}"
        "<details id=how class=warn><summary><b>How to read this page</b></summary><p>Only recorded FIES events are used. Nothing is estimated, backfilled or illustrative. Unavailable means never instrumented. "
        "Undefined means a rate has no denominator, which is different from zero. Local promotion and same-session results are never counted as independent acceptance. "
        "Plane and Gotify are not sources. Disposable plugin demonstrations are excluded. The page runs no script and calls no service; filters are the two time-window tabs plus per-project, per-domain and per-generation tables.</p></details>"
        '<section id=window aria-label="Time window"><div class=tabs><input type=radio name=w id=w-all checked><label for=w-all>All recorded time</label><input type=radio name=w id=w-7><label for=w-7>Last 7 days</label>'
        f'<div class="panel p-all">{_panel(all_t, "All recorded time", "a", "")}</div><div class="panel p-7">{_panel(last7, "Last 7 days", "w7", " (last 7 days)")}</div></div></section>'
        f"<section id=blockers><h2>Reliability and security blockers (declared, not measured)</h2><p class=mut>Entered by the Principal from observation on the stated date. They are not computed from FIES and can go stale; items that need your action are listed first.</p>{b_t}</section>"
        "<section id=limits><h2>Metric definitions and limitations</h2><ul><li>Every metric row has a <b>definition and sources</b> panel with its definition, source fields, inclusion rule and event references.</li>"
        "<li><b>Computed</b>: measured from recorded events. <b>Unavailable</b>: never instrumented. <b>Insufficient evidence</b>: records exist but cannot support the claim. <b>Undefined</b>: a rate with no denominator, not zero.</li>"
        "<li>Local promotion is the factory's own outcome. It is not independent acceptance and is never added to it.</li>"
        "<li>Rates over few events carry wide intervals. Generations are never pooled. Scores near 1.0 saturate.</li>"
        "<li>Lead time is the span between recorded events. It is not human effort or waiting time.</li></ul></section></main>"
        "<footer><p class=mut>Generated by outer_loop.intelligence.factory_performance from a read-only FIES snapshot. Output is deterministic for a given snapshot and as-of time.</p></footer></body></html>\n"))


def build(db_path, *, as_of=None, tz: str = "Asia/Jakarta"):
    data = load(db_path)
    a, w = compute(data, as_of=as_of, tz=tz), None
    w = compute(data, as_of=parse_ts(a["as_of"]), window_days=7, tz=tz)
    blockers = json.loads(BLOCKERS.read_text(encoding="utf-8")) if BLOCKERS.is_file() else []
    return a, w, blockers


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Render the read-only AI Factory performance dashboard from a FIES database.")
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--json", help="also write the machine-readable metrics")
    ap.add_argument("--as-of", help="ISO timestamp with timezone; default is the latest event")
    ap.add_argument("--tz", default="Asia/Jakarta")
    a = ap.parse_args(argv)
    as_of = parse_ts(a.as_of) if a.as_of else None
    if a.as_of and as_of is None:
        ap.error("--as-of must be an ISO timestamp with a timezone")
    r_all, r_7, blockers = build(a.db, as_of=as_of, tz=a.tz)
    Path(a.out).write_text(render(r_all, r_7, blockers), encoding="utf-8")
    if a.json:
        Path(a.json).write_text(json.dumps({"all": r_all, "last_7_days": r_7}, sort_keys=True, indent=1, default=str) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
