"""AQ-005 deterministic gate scorer. Reads probe.json (artifact_probe) + extra.json (probe_extra) + tasks.json.
Usage: python3 score.py --probe P --extra E --tasks T --map map.json --out scores.json
map.json: {"<artifact_id>": "<task_id>"}. INTERNAL evidence; no acceptance claim."""
import argparse, json, sys

GATES = ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G10"]


def evaluate(task, probe, extra):
    """Return {gate: (ok, detail)} for one artifact."""
    views = probe["views"]
    out = {}

    def allv(f):
        bad = [f"{w}px:{d}" for w, v in views.items() for d in [f(v)] if d]
        return (not bad, "; ".join(bad))

    out["G1"] = allv(lambda v: "horizontal overflow/page clip" if (v["h_overflow"] or v.get("page_clip")) else "")
    out["G2"] = allv(lambda v: f"{v['clipped_total']} clipped element(s)" if v["clipped_total"] else "")
    out["G3"] = allv(lambda v: f"{v['small_text_nodes']} text node(s) under 12px (min {v['min_font_px']}px)" if v["small_text_nodes"] else "")
    out["G4"] = allv(lambda v: f"{v['contrast_nodes']} low-contrast node(s)" if v["contrast_nodes"] else "")
    out["G5"] = allv(lambda v: ",".join(f"{x['id']}({x['nodes']})" for x in v["axe"] if x["id"] != "color-contrast" and x["impact"] in ("serious", "critical")))
    unl = extra.get("unlabeled_controls", 0)
    out["G6"] = allv(lambda v: f"{v['buttons']['unnamed']} unnamed button(s)" if v["buttons"]["unnamed"] else "")
    if unl:
        out["G6"] = (False, (out["G6"][1] + "; " if out["G6"][1] else "") + f"{unl} unlabelled form control(s)")
    v390 = views.get("390") or views[sorted(views)[0]]
    out["G7"] = (v390["small_targets"] == 0, f"{v390['small_targets']} target(s) under 24px at 390px" if v390["small_targets"] else "")
    fm = extra.get("focus_missing", 0)
    out["G8"] = (fm == 0, f"{fm} focusable element(s) without visible focus indicator {extra.get('focus_missing_tags', [])}" if fm else "")
    text = (extra.get("text") or "").lower(); c = extra.get("counts", {}); miss = [s for s in task["required"] if s.lower() not in text]
    for k, n in task.get("min", {}).items():
        if c.get(k, 0) < n:
            miss.append(f"{k}>={n} (got {c.get(k, 0)})")
    if c.get("h1") != 1:
        miss.append(f"exactly one h1 (got {c.get('h1')})")
    if not c.get("lang"):
        miss.append("html lang")
    if task["title"].lower() not in (c.get("title") or "").lower():
        miss.append("title")
    out["G9"] = (not miss, "missing: " + ", ".join(miss) if miss else "")
    ext = sum(v["external_requests_blocked_count"] for v in views.values())
    nsc = [i for v in views.values() for i in v["interactions"] if i["kind"] == "scroll_container" and not i["confirmed_scrollable"]]
    out["G10"] = (ext == 0 and not nsc, ("; ".join(x for x in [f"{ext} external request(s)" if ext else "", f"{len(nsc)} unconfirmed scroll container(s)" if nsc else ""] if x)))
    return out


def summarize(task, ev, heldout_gates):
    passed = [g for g in GATES if ev[g][0]]
    return {"task": task["id"], "pass_count": len(passed), "all_pass": len(passed) == len(GATES), "failed": [g for g in GATES if not ev[g][0]],
            "heldout_pass": all(ev[g][0] for g in heldout_gates), "detail": {g: ev[g][1] for g in GATES if not ev[g][0]}}


def main(argv=None):
    ap = argparse.ArgumentParser()
    for k in ("probe", "extra", "tasks", "map", "out"):
        ap.add_argument("--" + k, required=True)
    a = ap.parse_args(argv)
    probe = json.load(open(a.probe)); extra = json.load(open(a.extra)); T = json.load(open(a.tasks)); mp = json.load(open(a.map))
    tasks = {t["id"]: t for t in T["tasks"]}; res = {}
    for aid, rec in probe["artifacts"].items():
        s = summarize(tasks[mp[aid]], evaluate(tasks[mp[aid]], rec, extra[aid]), T["heldout_gates"]); s["sha256"] = rec["sha256"]; res[aid] = s
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True); print(json.dumps({k: (v["pass_count"], v["failed"]) for k, v in res.items()}, sort_keys=True))


if __name__ == "__main__":
    sys.exit(main())
