"""Static Principal Evolution dashboard. Input: evolution.json from principal_evolution.export_evolution (or the starter
schema). Output: one self-contained HTML file, no script, no network. Deltas are shown only when both scores are measured."""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

STATUS = {"accepted_experimental", "provisional", "rejected", "inconclusive", "pending"}
LEVELS = {"fixture", "provisional_single_session", "objective_verified", "independent_reviewed", "unverified", "not_evaluated"}
LEVEL_NOTE = {
    "fixture": "plumbing or example data, not a real run",
    "provisional_single_session": "executed and judged inside one session; promising at best, not independent",
    "objective_verified": "frozen deterministic checks were run; author/evaluator independence is separate",
    "independent_reviewed": "a separate evaluator or human reviewed it",
    "unverified": "no evidence label recorded", "not_evaluated": "no run yet"}
REL = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*$")
CSS = ("body{font:15px/1.45 system-ui,sans-serif;margin:0 auto;max-width:1100px;padding:16px;background:#fff;color:#1b1f24}"
       "table{border-collapse:collapse;width:100%;margin:8px 0 24px}th,td{border:1px solid #c9d1d9;padding:5px 8px;text-align:left;vertical-align:top}"
       "th{background:#f3f4f6}.n{text-align:right}.tag{font-weight:600}.warn{border:2px solid #b45309;padding:8px 12px;margin:12px 0}"
       "code{font-size:12px}h2{margin-top:28px}@media(prefers-color-scheme:dark){body{background:#0f1419;color:#e6edf3}"
       "th{background:#1c232b}th,td{border-color:#39424d}}")


def _e(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _link(url) -> str:
    if not url:
        return ""
    u = str(url)
    ok = u.startswith(("http://", "https://")) or (REL.match(u) and ".." not in u.split("/"))
    return f'<a href="{_e(u)}" rel="noopener">artifacts</a>' if ok else "(link withheld)"


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


BANDS = {"low", "medium", "high"}


def _ul(items) -> str:
    return "<ul>" + "".join(f"<li>{_e(x)}</li>" for x in items) + "</ul>" if items else "none"


def _continuation(gens: list[dict]) -> str:
    """Optional continuation sections; absent keys render nothing, so older evolution.json files still render."""
    if not any(g.get("decision") or g.get("hypothesis") or g.get("confidence") for g in gens):
        return ""
    dec, hyp, reg, der = [], [], [], []
    for g in gens:
        d, c, iso = g.get("decision") or {}, g.get("confidence") or {}, g.get("isolation") or {}
        if c and c.get("band") not in BANDS:
            raise ValueError(f"unknown confidence band in {g['id']}")
        b, cd = g.get("baseline_score"), g.get("candidate_score")
        bar = "".join(f'<div title="{_e(n)} {_e(v)}" style="background:{col};height:8px;width:{max(0, min(100, round(v * 100)))}%"></div>'
                      for n, v, col in (("baseline", b, "#6b7280"), ("candidate", cd, "#2563eb")) if _num(v))
        dec.append(f"<tr><td>{_e(g['id'])}</td><td class=tag>{_e(g['status'])}</td><td>{bar or '-'}</td><td>{_e(d.get('action'))}</td><td>{_e(d.get('reason'))}</td>"
                   f"<td>{_e(', '.join(d.get('labels', [])))}</td><td>{'isolated evaluator' if iso.get('verified') else 'same-session (non-independent)'}</td>"
                   f"<td class=tag>{_e(c.get('band', '-'))}</td><td>{_ul(c.get('reasons', []))}</td></tr>")
        h = g.get("hypothesis") or {}
        hyp.append(f"<tr><td>{_e(g['id'])}</td><td><code>{_e(g['candidate_profile'])}</code></td><td>{_e(h.get('hypothesis'))}</td><td>{_e(h.get('expected_benefit') or '-')}</td>"
                   f"<td>{_e(h.get('regression_risks') or '-')}</td><td>{_e(h.get('rollback_ref') or 'parent profile ' + str(g['baseline_profile']))}</td><td>{_e(g['status'])}</td></tr>")
        rl = g.get("regression_list") or []
        lines = [f"{r.get('scenario_id')}: {r.get('check')}" + (" (critical)" if r.get("critical") else "") for r in rl]
        reg.append(f"<tr><td>{_e(g['id'])}</td><td class=n>{len(rl)}</td><td>{_ul(lines)}</td></tr>")
        for x in g.get("derived_scenarios") or []:
            der.append(f"<tr><td>{_e(g['id'])}</td><td>{_e(x.get('id'))}</td><td>{_e(x.get('parent'))}</td><td>{_e(', '.join(x.get('tags', [])))}</td></tr>")
    return ("<h2>Evolution timeline, next decision and evidence confidence</h2><table><tr><th>Gen</th><th>Status</th><th>Baseline / candidate score</th><th>Next action (automatic)</th>"
            f"<th>Why</th><th>Labels</th><th>Judgment</th><th>Confidence</th><th>Confidence limits</th></tr>{''.join(dec)}</table>"
            "<h2>Hypotheses, risks and rollback</h2><table><tr><th>Gen</th><th>Candidate</th><th>Hypothesis</th><th>Expected benefit</th><th>Regression risks</th><th>Rollback</th><th>Outcome</th></tr>"
            f"{''.join(hyp)}</table><h2>Regressions</h2><table><tr><th>Gen</th><th>Count</th><th>Checks the baseline passed and the candidate failed</th></tr>{''.join(reg)}</table>"
            "<h2>Derived scenarios (lineage to the 180-pack)</h2><table><tr><th>Gen</th><th>Derived scenario</th><th>Parent</th><th>Targeted weakness</th></tr>"
            f"{''.join(der) or '<tr><td colspan=4>none</td></tr>'}</table>")


def render(data: dict) -> str:
    if not isinstance(data.get("generations"), list) or not data.get("title") or not data.get("generated_at"):
        raise ValueError("data needs title, generated_at, generations[]")
    rows = []
    for g in data["generations"]:
        miss = [k for k in ("id", "domain", "baseline_profile", "candidate_profile", "status", "evidence_level") if k not in g]
        if miss:
            raise ValueError(f"generation missing {miss}")
        if g["status"] not in STATUS or g["evidence_level"] not in LEVELS:
            raise ValueError(f"unknown status/evidence_level in {g['id']}")
        b, c = g.get("baseline_score"), g.get("candidate_score")
        d = f"{c - b:+.3f}" if _num(b) and _num(c) else "not measured"
        rows.append(f"<tr><td>{_e(g['id'])}</td><td>{_e(g['domain'])}</td><td><code>{_e(g['baseline_profile'])}</code> to <code>{_e(g['candidate_profile'])}</code></td>"
                    f"<td class=tag>{_e(g['status'])}</td><td>{_e(g['evidence_level'])}</td><td class=n>{_e(g.get('pairs'))}</td>"
                    f"<td class=n>{_e(b) if _num(b) else '-'}</td><td class=n>{_e(c) if _num(c) else '-'}</td><td class=n>{d}</td>"
                    f"<td class=n>{_e(g.get('regressions'))}</td><td>{_link(g.get('artifact_url'))}</td><td>{_e(g.get('summary'))}</td></tr>")
    cov = data.get("coverage", [])
    active = sum(1 for x in cov if x.get("runs"))
    gens = data["generations"]
    tiles = (f"{len(gens)} generation(s) | {active} of {len(cov) or 12} domains with any run | "
             f"{sum(g['status'] == 'accepted_experimental' for g in gens)} experimental champion(s) | "
             f"{sum(g['status'] == 'provisional' for g in gens)} provisional | {sum(g['status'] == 'rejected' for g in gens)} rejected | "
             f"{sum(g['status'] == 'inconclusive' for g in gens)} inconclusive")
    covrows = "".join(
        f"<tr><td>{_e(x['domain'])}</td><td class=n>{_e(x.get('scenarios_single_domain'))}</td><td class=n>{_e(x.get('runs'))}</td>"
        f"<td>{_e(x.get('best_evidence'))}</td><td class=n>{_e(x.get('generations'))}</td><td><code>{_e(x.get('champion'))}</code></td>"
        + (f"<td>{'can start now' if (x.get('explore') or {}).get('allowed') else _e('; '.join((x.get('explore') or {}).get('blockers', [])))}</td>"
           f"<td>{_e(x.get('oracle'))}</td><td>{_ul(x.get('promotion_blockers'))}</td>" if "explore" in x else "") + "</tr>" for x in cov)
    covhead = "<th>Explore gate</th><th>Oracle</th><th>Promotion blockers</th>" if any("explore" in x for x in cov) else ""
    lin = "".join(
        f"<tr><td><code>{_e(str(r.get('profile_sha256'))[:12])}</code></td><td>{_e(r.get('domain'))}</td><td><code>{_e(str(r.get('parent') or '')[:12])}</code></td>"
        f"<td>{_e(r.get('state'))}</td><td>{_e(r.get('note') or r.get('reason'))}</td><td>{_e(r.get('created_at'))}</td></tr>" for r in data.get("lineage", []))
    lim = "".join(f"<li>{_e(x)}</li>" for x in data.get("limitations", []))
    legend = "".join(f"<li><b>{_e(k)}</b>: {_e(v)}</li>" for k, v in LEVEL_NOTE.items())
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            f"<title>{_e(data['title'])}</title><style>{CSS}</style></head><body><h1>{_e(data['title'])}</h1>"
            f"<p>Generated {_e(data['generated_at'])}. {_e(tiles)}</p>"
            f'<div class="warn"><b>Read first.</b> A delta is shown only where both scores were measured. Evidence labels cap what a result can mean; '
            f"same-session results are provisional and are never reported as independently validated improvement. "
            f"The 180 scenarios are public, so no result here is a confidential holdout.</div>"
            f"<h2>Generations (baseline vs candidate)</h2><table><tr><th>Generation</th><th>Domain</th><th>Profiles</th><th>Status</th><th>Evidence</th>"
            f"<th>Pairs</th><th>Baseline</th><th>Candidate</th><th>Delta</th><th>Regress.</th><th>Artifacts</th><th>Summary</th></tr>"
            f"{''.join(rows) or '<tr><td colspan=12>No generations recorded.</td></tr>'}</table>"
            f"<h2>Domain coverage (12 profiles)</h2><table><tr><th>Domain</th><th>Single-domain scenarios</th><th>Runs</th><th>Best evidence</th>"
            f"<th>Generations</th><th>Champion / baseline</th>{covhead}</tr>{covrows or '<tr><td colspan=6>No coverage data.</td></tr>'}</table>"
            f"{_continuation(gens)}"
            f"<h2>Profile lineage</h2><table><tr><th>Profile</th><th>Domain</th><th>Parent</th><th>State</th><th>Note</th><th>When</th></tr>"
            f"{lin or '<tr><td colspan=6>No profiles registered.</td></tr>'}</table>"
            f"<h2>Evidence labels</h2><ul>{legend}</ul><h2>Known limits</h2><ul>{lim or '<li>none recorded</li>'}</ul></body></html>\n")


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) != 2:
        print("usage: principal_dashboard.py evolution.json out.html", file=sys.stderr)
        return 2
    Path(a[1]).write_text(render(json.loads(Path(a[0]).read_text(encoding="utf-8"))), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
