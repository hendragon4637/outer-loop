"""Artifact-quality evaluation contract (AQ-001, Lane E). Pure and deterministic: no network, no LLM call, no browser launch.

An evaluator (human, subagent or judge model) is an INPUT here. This module only (1) inspects an HTML artifact statically,
(2) computes deterministic gates, (3) scores frozen user tasks, (4) applies the regression / blind-comparison / refinement
rules, and (5) records the result in FIES as ordinary events. Gates are necessary, never sufficient: a passing gate set
cannot raise a rubric score. Protected criteria and hidden holdouts must never be placed in a payload built here.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import statistics
from html.parser import HTMLParser
from typing import Any

CONTRACT_VERSION = "artifact-quality/1"
RUBRIC_VERSION = "html-dashboard-rubric/0.1"
MAX_ITERATIONS = 3
MIN_FONT_PX = 12.0
RUBRIC = {
    "D1": "answer-first / hierarchy", "D2": "task success (computed)", "D3": "legibility", "D4": "scan-ability / structure",
    "D5": "chart / table fit", "D6": "accessibility (static subset)", "D7": "robustness / freshness",
}
EVENT_TYPES = ("artifact_quality.inspection_recorded", "artifact_quality.evaluation_recorded",
               "artifact_quality.comparison_recorded", "artifact_quality.refinement_decision")
PROTECTED_MARKERS = (".outer_loop/golden", ".outer_loop/holdout", "holdout", "frozen_tests", ".env", "BEGIN PRIVATE KEY")


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def rubric_sha256() -> str:
    return sha256_text(json.dumps({"v": RUBRIC_VERSION, "dims": RUBRIC}, sort_keys=True))


# ------------------------------------------------------------------ static inspection adapter
class _P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: dict[str, int] = {}
        self.headings: list[tuple[int, str]] = []
        self.text: list[str] = []
        self.style: list[str] = []
        self._skip = 0
        self._in_style = False
        self._h: list[Any] | None = None
        self.ids = 0
        self.anchors = 0
        self.lang = ""
        self.viewport = False
        self.title: list[str] = []
        self._in_title = False
        self.label_for: set[str] = set()
        self.controls: list[dict] = []
        self._btn: dict | None = None

    def handle_starttag(self, tag, attrs):
        self.tags[tag] = self.tags.get(tag, 0) + 1
        d = dict(attrs)
        if tag == "html":
            self.lang = (d.get("lang") or "").strip()
        if tag == "meta" and (d.get("name") or "").lower() == "viewport":
            self.viewport = True
        if tag == "title":
            self._in_title = True
        if tag == "label" and d.get("for"):
            self.label_for.add(d["for"])
        named = bool((d.get("aria-label") or "").strip() or d.get("aria-labelledby") or (d.get("title") or "").strip())
        itype = (d.get("type") or "text").lower()
        if tag in ("select", "textarea") or (tag == "input" and itype not in ("hidden", "submit", "button", "reset", "image")):
            self.controls.append({"tag": tag, "id": d.get("id"), "named": named})
        if tag == "input" and itype in ("submit", "button", "reset"):
            self.controls.append({"tag": "input", "id": d.get("id"), "named": named or bool((d.get("value") or "").strip())})
        if tag == "button":
            self._btn = {"tag": "button", "id": d.get("id"), "named": named, "text": []}
        if "id" in d:
            self.ids += 1
        if tag == "a" and (d.get("href") or "").startswith("#"):
            self.anchors += 1
        if tag == "style":
            self._in_style = True
        if tag in ("script", "style", "title"):
            self._skip += 1
        if re.fullmatch(r"h[1-6]", tag):
            self._h = [int(tag[1]), []]
        if tag in ("p", "tr", "li", "div", "section", "h1", "h2", "h3", "h4", "br", "table"):
            self.text.append("\n")
        if tag in ("td", "th"):
            self.text.append("\t")
        if "style" in d and d["style"]:
            self.style.append(d["style"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == "button" and self._btn is not None:
            self._btn["named"] = self._btn["named"] or bool("".join(self._btn.pop("text")).strip())
            self.controls.append(self._btn)
            self._btn = None
        if tag == "style":
            self._in_style = False
        if tag in ("script", "style", "title") and self._skip:
            self._skip -= 1
        if re.fullmatch(r"h[1-6]", tag) and self._h:
            self.headings.append((self._h[0], re.sub(r"\s+", " ", "".join(self._h[1])).strip()))
            self._h = None

    def handle_data(self, data):
        if self._in_title:
            self.title.append(data)
        if self._btn is not None:
            self._btn["text"].append(data)
        if self._in_style:
            self.style.append(data)
        if self._skip:
            return
        self.text.append(data)
        if self._h is not None:
            self._h[1].append(data)


def inspect_html(html: str) -> dict:
    p = _P()
    p.feed(html)
    css = "\n".join(p.style)
    sizes = [float(x) for x in re.findall(r"font-size\s*:\s*([0-9.]+)px", css)]
    sizes += [float(x) for x in re.findall(r"font\s*:\s*(?:[a-z0-9-]+\s+)*([0-9.]+)px", css)]
    text = re.sub(r"[ \t]+\n", "\n", re.sub(r"\n{3,}", "\n\n", "".join(p.text))).strip()
    outline = p.headings
    skips = sum(1 for (a, _), (b, _) in zip(outline, outline[1:]) if b - a > 1)
    seen: dict[str, int] = {}
    for _, t in outline:
        seen[t] = seen.get(t, 0) + 1
    return {
        "contract": CONTRACT_VERSION, "artifact_sha256": sha256_text(html), "bytes": len(html.encode("utf-8")),
        "landmarks": {k: p.tags.get(k, 0) for k in ("main", "nav", "header", "footer")},
        "headings": [{"level": a, "text": t} for a, t in outline], "heading_level_skips": skips,
        "duplicate_headings": sorted(t for t, n in seen.items() if n > 1 and t),
        "min_font_px": min(sizes) if sizes else None, "anchors": p.anchors, "ids": p.ids,
        "tables": p.tags.get("table", 0), "details": p.tags.get("details", 0), "svg": p.tags.get("svg", 0),
        "has_script": p.tags.get("script", 0) > 0, "text_chars": len(text), "text": text,
        "lang": p.lang, "has_viewport_meta": p.viewport, "title": "".join(p.title).strip(), "h1_count": sum(1 for a, _ in outline if a == 1),
        "unnamed_controls": sum(1 for c in p.controls if not (c["named"] or (c.get("id") and c["id"] in p.label_for))),
        "focus_outline_suppressed": bool(re.search(r"outline\s*:\s*(none|0)\b", css)) and not re.search(r":focus(-visible)?\s*\{[^}]*outline\s*:\s*[^;}]*[1-9]", css),
    }


def evaluate_gates(report: dict, *, headline_phrases: list[str], layout: dict | None = None) -> list[dict]:
    """Deterministic gates. `layout` is optional browser-probe output ({'h_overflow': bool}); absent => G1 not_measured."""
    low = report["text"].lower()
    g = []
    if layout is None or "h_overflow" not in layout:
        g.append({"id": "G1", "name": "no horizontal page overflow", "status": "not_measured", "evidence": "no layout probe supplied"})
    else:
        g.append({"id": "G1", "name": "no horizontal page overflow", "status": "fail" if layout["h_overflow"] else "pass", "evidence": f"h_overflow={layout['h_overflow']}"})
    mf = report["min_font_px"]
    g.append({"id": "G2", "name": f"min font >= {MIN_FONT_PX:g}px", "status": "not_measured" if mf is None else ("pass" if mf >= MIN_FONT_PX else "fail"), "evidence": f"min_font_px={mf}"})
    miss = [h for h in headline_phrases if h.lower() not in low]
    g.append({"id": "G3", "name": "headline answer present in text", "status": "pass" if not miss else "fail", "evidence": f"missing={miss}"})
    d = report["duplicate_headings"]
    g.append({"id": "G4", "name": "no duplicated heading text", "status": "pass" if not d else "fail", "evidence": f"duplicates={len(d)}"})
    lm = report["landmarks"]
    g.append({"id": "G5", "name": "main and nav landmarks present", "status": "pass" if lm["main"] >= 1 and lm["nav"] >= 1 else "fail", "evidence": f"main={lm['main']} nav={lm['nav']}"})
    g.append({"id": "G6", "name": "no skipped heading levels", "status": "pass" if report["heading_level_skips"] == 0 else "fail", "evidence": f"skips={report['heading_level_skips']}"})
    g.append({"id": "G7", "name": "no script in artifact", "status": "fail" if report["has_script"] else "pass", "evidence": f"has_script={report['has_script']}"})
    return g


PROFILES = {"html_dashboard": "universal + dashboard gates (G3 headline, G4 unique headings, G5 main+nav, G7 no script)",
            "interactive_widget": "universal + widget gates (W1 one h1, W2 main landmark); script and repeated headings are allowed"}


def evaluate_profile(report: dict, profile: str, *, headline_phrases: list[str] | None = None, layout: dict | None = None) -> list[dict]:
    """Artifact-type profile = universal gates U1-U8 (any HTML UI) + type-specific gates. The profile is chosen by artifact
    type BEFORE evaluation, never by looking at which gate an artifact fails."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile}")

    def gate(i, name, ok, ev):
        return {"id": i, "name": name, "status": "pass" if ok else "fail", "evidence": ev}
    mf = report["min_font_px"]
    g = [gate("U1", "html lang attribute", bool(report["lang"]), f"lang={report['lang']!r}"),
         gate("U2", "non-empty title", bool(report["title"]), f"title={report['title'][:40]!r}"),
         gate("U3", "viewport meta", report["has_viewport_meta"], str(report["has_viewport_meta"])),
         {"id": "U4", "name": f"min font >= {MIN_FONT_PX:g}px", "status": "not_measured" if mf is None else ("pass" if mf >= MIN_FONT_PX else "fail"), "evidence": f"min_font_px={mf}"},
         gate("U5", "no skipped heading levels", report["heading_level_skips"] == 0, f"skips={report['heading_level_skips']}"),
         gate("U6", "every form control has an accessible name", report["unnamed_controls"] == 0, f"unnamed={report['unnamed_controls']}"),
         gate("U7", "focus outline not suppressed", not report["focus_outline_suppressed"], str(report["focus_outline_suppressed"]))]
    if layout is not None and "h_overflow" in layout:
        g.append(gate("U8", "no horizontal page overflow", not layout["h_overflow"], f"h_overflow={layout['h_overflow']}"))
    else:
        g.append({"id": "U8", "name": "no horizontal page overflow", "status": "not_measured", "evidence": "no layout probe supplied"})
    if profile == "html_dashboard":
        low = report["text"].lower()
        miss = [h for h in (headline_phrases or []) if h.lower() not in low]
        g += [gate("G3", "headline answer present in text", not miss, f"missing={miss}"),
              gate("G4", "no duplicated heading text", not report["duplicate_headings"], f"duplicates={len(report['duplicate_headings'])}"),
              gate("G5", "main and nav landmarks present", report["landmarks"]["main"] >= 1 and report["landmarks"]["nav"] >= 1, f"main={report['landmarks']['main']} nav={report['landmarks']['nav']}"),
              gate("G7", "no script in artifact", not report["has_script"], f"has_script={report['has_script']}")]
    else:
        g += [gate("W1", "exactly one h1", report["h1_count"] == 1, f"h1={report['h1_count']}"),
              gate("W2", "main landmark present", report["landmarks"]["main"] >= 1, f"main={report['landmarks']['main']}")]
    return g


# ------------------------------------------------------------------ frozen user tasks
def score_tasks(tasks: list[dict], answers: dict[str, str]) -> dict:
    """Task: {id, must_contain:[...], must_not_contain:[...], unanswerable:bool}. Case-insensitive substring rules; missing answer = fail."""
    res = {}
    for t in tasks:
        a = (answers.get(t["id"]) or "").lower()
        ok = bool(a) and all(m.lower() in a for m in t.get("must_contain", [])) and not any(m.lower() in a for m in t.get("must_not_contain", []))
        if t.get("unanswerable"):
            ok = ok and any(w in a for w in ("cannot", "unavailable", "not available", "no data"))
        res[t["id"]] = ok
    return {"per_task": res, "passed": sum(res.values()), "total": len(tasks), "rate": (sum(res.values()) / len(tasks)) if tasks else None}


# ------------------------------------------------------------------ comparison, regression, blind pairs, refinement
def dim_median(samples: dict[str, list[float]]) -> dict:
    out = {}
    for d, v in samples.items():
        out[d] = {"median": statistics.median(v), "spread": max(v) - min(v), "n": len(v), "unstable": (max(v) - min(v) > 1) or len(v) < 3}
    return out


def regression_check(prev: dict, cur: dict) -> list[str]:
    """prev/cur: {'scores':{D:int}, 'gates':{G:'pass'|'fail'|'not_measured'}, 'tasks_passed':int}. Returns reasons to REJECT cur (empty = no regression)."""
    why = []
    for d, s in prev.get("scores", {}).items():
        if d in cur.get("scores", {}) and cur["scores"][d] <= s - 1:
            why.append(f"{d} dropped {s}->{cur['scores'][d]}")
    for g, s in prev.get("gates", {}).items():
        if s == "pass" and cur.get("gates", {}).get(g) == "fail":
            why.append(f"gate {g} pass->fail")
    if cur.get("tasks_passed", 0) < prev.get("tasks_passed", 0):
        why.append(f"tasks_passed {prev['tasks_passed']}->{cur['tasks_passed']}")
    return why


def improvement(prev: dict, cur: dict) -> dict:
    ups = {d: cur["scores"][d] - s for d, s in prev.get("scores", {}).items() if d in cur.get("scores", {}) and cur["scores"][d] - s >= 1}
    gates_fixed = [g for g, s in prev.get("gates", {}).items() if s == "fail" and cur.get("gates", {}).get(g) == "pass"]
    return {"dimensions_up_by_1_or_more": ups, "gates_fixed": gates_fixed, "improved": bool(ups) or bool(gates_fixed)}


def assign_labels(seed: int) -> dict:
    """Deterministic blind label assignment: which artifact is shown as X."""
    r = random.Random(seed).random() < 0.5
    return {"X": "baseline" if r else "candidate", "Y": "candidate" if r else "baseline", "seed": seed}


def decide_pair(preferred_in_order_xy: str, preferred_in_order_yx: str, labels: dict) -> str:
    """Each argument is 'first'|'second'|'tie' = which POSITION the judge preferred when X was first (xy) or Y was first (yx).
    Win only when the same artifact is preferred in both orders; otherwise tie."""
    def art(pref, first, second):
        return {"first": labels[first], "second": labels[second], "tie": "tie"}[pref]
    a, b = art(preferred_in_order_xy, "X", "Y"), art(preferred_in_order_yx, "Y", "X")
    return a if a == b and a != "tie" else "tie"


def tally(results: list[str]) -> dict:
    w, l, t = results.count("candidate"), results.count("baseline"), results.count("tie")
    n = w + l
    p = None if n == 0 else sum(math.comb(n, k) for k in range(w, n + 1)) / 2 ** n  # one-sided exact binomial vs 0.5
    return {"candidate_wins": w, "baseline_wins": l, "ties": t, "decisive": n, "one_sided_p": p,
            "significant_at_0.05": bool(p is not None and p < 0.05), "note": "owner label is the tie-breaker of record; small n is never proof"}


# ------------------------------------------------------------------ v2 score policy (AQ-006B, artifact-quality/2)
# A policy is declared IN CODE and pinned by sha256 in the graph input. A submission (benchmark output) can only carry raw
# per-dimension counts; it can never carry, select or alter policy, weights or thresholds. Legacy (artifact-quality/1)
# decisions are unchanged: refinement_decision(history) without a policy runs the original rules byte for byte.
SCORE_CONTRACT_V2 = "artifact-quality/2"
SCORE_POLICIES: dict[str, dict] = {
    "ui-behavior/1": {
        "contract": SCORE_CONTRACT_V2,
        # group: dimensions sharing a group are POOLED and counted once (use it for correlated metrics, never double count)
        "dimensions": {
            "functional": {"class": "primary", "group": "functional"},
            "interaction": {"class": "primary", "group": "interaction"},
            "error_states": {"class": "primary", "group": "error_states"},
            "accessibility": {"class": "secondary", "group": "accessibility"},
            "keyboard": {"class": "secondary", "group": "keyboard"},
            "responsive": {"class": "secondary", "group": "responsive"},
            "text": {"class": "secondary", "group": "text"},
            "cross": {"class": "secondary", "group": "cross"},
        },
        "class_weights": {"primary": 0.6, "secondary": 0.4},
        "min_improvement": 0.02,                                   # composite units (0..1)
        "regression_tolerance": {"primary": 0.0, "secondary": 0.2},  # allowed group pass-rate drop
    },
}


def policy_sha256(policy_id: str) -> str:
    return sha256_text(json.dumps({"id": policy_id, **SCORE_POLICIES[policy_id]}, sort_keys=True))


FORBIDDEN_SUBMISSION_KEYS = ("policy", "policy_id", "weights", "class_weights", "min_improvement", "regression_tolerance", "thresholds")


def _count_ok(v) -> bool:
    """Strict raw-count validation: real ints (not bool/str/float/NaN), 0 <= passed <= total."""
    return (isinstance(v, dict) and type(v.get("passed")) is int and type(v.get("total")) is int and 0 <= v["passed"] <= v["total"])


def _evaluator_ok(ev) -> bool:
    return (isinstance(ev, dict) and isinstance(ev.get("id"), str) and 0 < len(ev["id"]) <= 120 and isinstance(ev.get("version"), str) and 0 < len(ev["version"]) <= 120
            and isinstance(ev.get("sha256"), str) and bool(re.fullmatch(r"[0-9a-f]{64}", ev["sha256"])) and len(json.dumps(ev, default=str)) <= 1000)


def _invalid_dims(dims: dict | None, policy: dict) -> list[str]:
    bad = []
    for d in policy["dimensions"]:
        v = (dims or {}).get(d)
        if isinstance(v, dict) and v.get("abstain"):
            continue
        if v is not None and not _count_ok(v):
            bad.append(d)
    return bad


def _group_rates(dims: dict | None, policy: dict) -> dict:
    """{group: (class, rate)} over MEASURED groups only. A dimension is unmeasured if absent, abstained, malformed or total == 0."""
    acc: dict[str, list] = {}
    for d, spec in policy["dimensions"].items():
        v = (dims or {}).get(d)
        if not isinstance(v, dict) or v.get("abstain") or not _count_ok(v) or not v["total"]:
            continue
        a = acc.setdefault(spec["group"], [spec["class"], 0, 0])
        a[1] += v["passed"]; a[2] += v["total"]
    return {g: (c, p / t) for g, (c, p, t) in acc.items() if t > 0}


def _group_totals(dims: dict | None, policy: dict) -> dict:
    out: dict[str, int] = {}
    for d, spec in policy["dimensions"].items():
        v = (dims or {}).get(d)
        if isinstance(v, dict) and not v.get("abstain") and _count_ok(v) and v["total"]:
            out[spec["group"]] = out.get(spec["group"], 0) + v["total"]
    return out


def composite_v2(dims: dict | None, policy: dict, only_groups: set | None = None) -> dict:
    rates = {g: v for g, v in _group_rates(dims, policy).items() if only_groups is None or g in only_groups}
    by_class: dict[str, float] = {}
    for c in ("primary", "secondary"):
        xs = [r for (cc, r) in rates.values() if cc == c]
        if xs:
            by_class[c] = sum(xs) / len(xs)
    w = {c: policy["class_weights"][c] for c in by_class}
    tot = sum(w.values())
    comp = sum(by_class[c] * w[c] for c in by_class) / tot if tot else None
    return {"composite": comp, "by_class": by_class, "by_group": {g: r for g, (c, r) in rates.items()}}


def _insufficient_v2(prev: dict, cur: dict, policy: dict) -> list[str]:
    why = []
    for name, e in (("baseline", prev), ("candidate", cur)):
        if not _evaluator_ok(e.get("evaluator")):
            why.append(f"{name} has no valid evaluator provenance (id, version, 64-hex sha256)")
        bad = _invalid_dims(e.get("dimensions"), policy)
        if bad:
            why.append(f"{name} has malformed dimension counts: {bad}")
    pg, cg = _group_rates(prev.get("dimensions"), policy), _group_rates(cur.get("dimensions"), policy)
    if not any(c == "primary" for c, _ in pg.values()):
        why.append("baseline has no measured primary dimension")
    why += [f"group {g} measured in baseline but not in candidate" for g in pg if g not in cg]
    if not any(c == "primary" for c, _ in cg.values()):
        why.append("candidate has no measured primary dimension")
    pt, ct = _group_totals(prev.get("dimensions"), policy), _group_totals(cur.get("dimensions"), policy)
    why += [f"group {g} total checks differ (baseline {pt[g]}, candidate {ct[g]}): not the same frozen task set" for g in pt if g in ct and pt[g] != ct[g]]
    return why


def regression_check_v2(prev: dict, cur: dict, policy: dict) -> list[str]:
    why = []
    for g, s in prev.get("gates", {}).items():           # structural gates keep their legacy meaning
        if s == "pass" and cur.get("gates", {}).get(g) == "fail":
            why.append(f"gate {g} pass->fail")
    pg, cg = _group_rates(prev.get("dimensions"), policy), _group_rates(cur.get("dimensions"), policy)
    for g, (c, r) in pg.items():
        if g in cg and cg[g][1] < r - policy["regression_tolerance"][c] - 1e-9:
            why.append(f"{c} group {g} dropped {r:.3f}->{cg[g][1]:.3f}")
    return why


def improvement_v2(prev: dict, cur: dict, policy: dict) -> dict:
    insuff = _insufficient_v2(prev, cur, policy)
    common = set(_group_rates(prev.get("dimensions"), policy)) & set(_group_rates(cur.get("dimensions"), policy))
    a, b = composite_v2(prev.get("dimensions"), policy, common), composite_v2(cur.get("dimensions"), policy, common)
    gain = None if a["composite"] is None or b["composite"] is None else b["composite"] - a["composite"]
    gates_fixed = [g for g, s in prev.get("gates", {}).items() if s == "fail" and cur.get("gates", {}).get(g) == "pass"]
    # a fixed structural gate counts as improvement only if measured behaviour did not get worse
    improved = not insuff and ((gain is not None and gain >= policy["min_improvement"] - 1e-9) or (bool(gates_fixed) and (gain is None or gain >= -1e-9)))
    return {"improved": improved, "insufficient": insuff, "composite_gain": gain, "base": a, "cand": b, "gates_fixed": gates_fixed}


def refinement_decision(history: list[dict], *, max_iterations: int = MAX_ITERATIONS, policy: dict | None = None) -> dict:
    """history: oldest first, each {'iteration','artifact_sha256','scores','gates','tasks_passed'[, 'dimensions','evaluator']}; index 0 is the
    frozen baseline. policy=None => legacy artifact-quality/1 rules (unchanged). policy=SCORE_POLICIES[...] => v2 rules.
    Returns the next action. Never lets a regression become 'best'."""
    if policy is None:
        reg = regression_check
        imp = improvement
    else:
        def reg(a, b):  # also bounded against the frozen baseline (index 0): tolerated secondary drops cannot accumulate across steps
            return regression_check_v2(a, b, policy) + [f"vs frozen baseline: {w}" for w in regression_check_v2(history[0], b, policy) if a is not history[0]]
        def imp(a, b): return improvement_v2(a, b, policy)
    if len(history) < 2:
        return {"action": "continue", "reason": "baseline only", "best_index": 0}
    best = 0
    for i in range(1, len(history)):
        if not reg(history[best], history[i]) and imp(history[best], history[i])["improved"]:
            best = i
    cur = history[-1]
    if len(history) >= 3 and cur["artifact_sha256"] == history[-3]["artifact_sha256"]:
        return {"action": "stop", "reason": "hash_repeat (oscillation)", "best_index": best}
    if reg(history[best], cur) and best != len(history) - 1:
        reasons = reg(history[best], cur)
        if len(history) - 1 >= max_iterations:
            return {"action": "stop", "reason": "max_iterations", "best_index": best, "rejected": reasons}
        return {"action": "revert_and_retry", "reason": "regression", "best_index": best, "rejected": reasons}
    if policy is not None and best != len(history) - 1:
        ins = imp(history[best], cur)["insufficient"]
        if ins:
            return {"action": "stop", "reason": "insufficient_evidence", "best_index": best, "insufficient": ins}
    if len(history) - 1 >= max_iterations:
        return {"action": "stop", "reason": "max_iterations", "best_index": best, "final_is_best": best == len(history) - 1}
    if best != len(history) - 1 and not imp(history[best], cur)["improved"]:
        return {"action": "stop", "reason": "no_improvement", "best_index": best}
    return {"action": "continue", "reason": "improving", "best_index": best}


# ------------------------------------------------------------------ FIES recording (append-only events; no new store)
def assert_no_protected(payload: Any) -> None:
    blob = json.dumps(payload, sort_keys=True, default=str)
    for m in PROTECTED_MARKERS:
        if m in blob:
            raise ValueError(f"payload contains protected marker {m!r}; hidden criteria/holdouts/secrets must not enter evidence")


def record(store, event_type: str, payload: dict, *, project_id: str | None = None, run_id: str | None = None, artifact_id: str | None = None) -> dict:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event type {event_type}")
    # provenance keys are set last so a caller payload can never override them
    body = {**payload, "contract": CONTRACT_VERSION, "rubric_version": RUBRIC_VERSION, "rubric_sha256": rubric_sha256()}
    for k in ("evaluator_id", "artifact_sha256"):
        if k not in body and event_type != "artifact_quality.refinement_decision":
            raise ValueError(f"payload requires {k}")
    assert_no_protected(body)
    return store.record_event(event_type, body, project_id=project_id, run_id=run_id, artifact_id=artifact_id)


def main(argv=None) -> int:
    import argparse
    import sys
    ap = argparse.ArgumentParser(description="Static artifact inspection (no browser, no network).")
    ap.add_argument("html")
    ap.add_argument("--headline", action="append", default=[])
    a = ap.parse_args(argv)
    from pathlib import Path
    rep = inspect_html(Path(a.html).read_text(encoding="utf-8"))
    out = {k: v for k, v in rep.items() if k != "text"}
    out["gates"] = evaluate_gates(rep, headline_phrases=a.headline)
    sys.stdout.write(json.dumps(out, indent=1, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
