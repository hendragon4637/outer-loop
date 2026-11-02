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
        f"<td>{_e(x.get('best_evidence'))}</td><td class=n>{_e(x.get('generations'))}</td><td><code>{_e(x.get('champion'))}</code></td></tr>" for x in cov)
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
            f"<th>Generations</th><th>Champion / baseline</th></tr>{covrows or '<tr><td colspan=6>No coverage data.</td></tr>'}</table>"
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
