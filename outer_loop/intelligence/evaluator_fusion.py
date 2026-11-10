"""AQ-003 evidence fusion for browser-rendered artifact evaluation (evaluator_version aq003-0.1).

Pure functions: no subprocess, network or file writes. Inputs are probe JSON (tools/artifact_probe/probe.js),
optional visual-evaluator claims, and optional interaction evidence already inside the probe.
A visual claim never overrides a deterministic fact without a recorded contradiction.
INTERNAL evidence only; this module can neither approve nor promote anything.
"""
from __future__ import annotations

EVALUATOR_VERSION = "aq003-0.1"
CLASSES = ("overflow_h", "low_contrast", "tiny_text", "clipped_text")
# thresholds are unchanged from AQ-002 so results stay comparable
MIN_CONTRAST_NODES, MIN_TINY_NODES, MIN_CLIPPED = 3, 10, 1
STATUSES = ("deterministic_confirmed", "interactively_confirmed", "visually_suspected", "contradictory", "cannot_determine", "absent")


def _views(probe_artifact: dict) -> dict:
    return probe_artifact.get("views", {}) or {}


def _class_evidence(cls: str, v: dict) -> tuple[bool, str]:
    """(defect_present_in_this_view, evidence string) from deterministic data."""
    if cls == "overflow_h":
        if v.get("h_overflow"):
            sc = bool(v.get("page_scroll", {}).get("scrolled_x", 0) > 0)
            return True, f"document {v['document']['w']}px > viewport {v['viewport']['w']}px; offenders={v.get('h_overflow_offenders', [])}; user_scrollable={sc}"
        return False, "no document-level horizontal overflow"
    if cls == "low_contrast":
        n = v.get("contrast_nodes", 0)
        return n >= MIN_CONTRAST_NODES, f"axe color-contrast nodes={n} (threshold {MIN_CONTRAST_NODES})"
    if cls == "tiny_text":
        n = v.get("tiny_text_nodes", 0)
        return n >= MIN_TINY_NODES, f"text nodes <11px={n} (threshold {MIN_TINY_NODES}); min_font={v.get('min_font_px')}"
    if cls == "clipped_text":
        n = v.get("clipped_total", v.get("clipped_count", 0))
        return n >= MIN_CLIPPED, f"clipped elements={n} page_clip={v.get('page_clip', False)} (scroll containers and ellipsis excluded)"
    raise ValueError(cls)


def classify(probe_artifact: dict, visual: dict | None = None) -> dict:
    """visual: {class: 'yes'|'no'|'cannot_tell'} from a screenshot evaluator (optional).
    Returns {class: {verdict, status, evidence:[{source,detail}], contradiction?}} ; verdict in defect|no_defect|cannot_determine."""
    views, out = _views(probe_artifact), {}
    for cls in CLASSES:
        ev, present, anyv = [], False, bool(views)
        for w, v in sorted(views.items(), key=lambda kv: -int(kv[0])):
            hit, why = _class_evidence(cls, v)
            ev.append({"source": "deterministic", "view": w, "defect": hit, "detail": why})
            present = present or hit
        vis = (visual or {}).get(cls)
        if not anyv:
            status = "visually_suspected" if vis == "yes" else "cannot_determine"
            out[cls] = {"verdict": "cannot_determine" if vis != "yes" else "defect", "status": status, "evidence": [{"source": "visual", "detail": f"claim={vis}; no probe data"}]}
            continue
        interactive = [i for v in views.values() for i in v.get("interactions", []) if i.get("kind") == "scroll_container"]
        if present:
            ps = [v.get("page_scroll", {}).get("scrolled_x", 0) > 0 for v in views.values() if v.get("h_overflow")]
            status = "interactively_confirmed" if cls == "overflow_h" and ps and all(ps) else "deterministic_confirmed"
            out[cls] = {"verdict": "defect", "status": status, "evidence": ev}
            if vis == "no":
                out[cls].update(status="contradictory", contradiction="visual says no; deterministic confirms (deterministic fact kept)")
        else:
            out[cls] = {"verdict": "no_defect", "status": "absent", "evidence": ev}
            if vis == "yes":
                why = "visual claims defect; deterministic probe finds none"
                if cls in ("overflow_h", "clipped_text") and any(i.get("confirmed_scrollable") for i in interactive):
                    why += "; scroll container interactively confirmed scrollable (contained scroll, not a defect)"
                    ev.append({"source": "interactive", "detail": [i["target"] for i in interactive if i.get("confirmed_scrollable")]})
                out[cls].update(status="contradictory", contradiction=why + " (deterministic fact kept)")
    return out


def task_answers(probe_artifact: dict) -> dict:
    """Deterministic answers to the three frozen task questions (page title, h2 count at the widest view, first button name in DOM order, as in AQ-002)."""
    views = _views(probe_artifact)
    if not views:
        return {"title": None, "h2_count": None, "first_button_name": None}
    v = views[sorted(views, key=lambda k: -int(k))[0]]
    return {"title": v.get("title"), "h2_count": v.get("headings", {}).get("h2"), "first_button_name": (v.get("buttons", {}).get("first_name_dom") or v.get("buttons", {}).get("first_name")) or None}


def defect_set(classified: dict) -> set[str]:
    return {c for c, r in classified.items() if r["verdict"] == "defect"}


def compare(before: dict, after: dict) -> dict:
    """Regression/pair verdict from two classify() results.
    improved | regression | rejected_apparent_improvement (a class cleared but another introduced) | unchanged."""
    b, a = defect_set(before), defect_set(after)
    cleared, introduced = sorted(b - a), sorted(a - b)
    if cleared and introduced:
        verdict = "rejected_apparent_improvement"
    elif introduced:
        verdict = "regression"
    elif cleared:
        verdict = "improved"
    else:
        verdict = "unchanged"
    return {"verdict": verdict, "cleared": cleared, "introduced": introduced, "evaluator_version": EVALUATOR_VERSION}
