"""Static Principal Evolution dashboard. Input: evolution.json from principal_evolution.export_evolution (or the starter
schema). Output: one self-contained HTML file, no script, no network. Deltas are shown only when both scores are measured."""
from __future__ import annotations

import html
import json
import re
import sys
import urllib.parse
from pathlib import Path

STATUS = {"accepted_experimental", "provisional", "rejected", "inconclusive", "pending"}
LEVELS = {"fixture", "provisional_single_session", "objective_verified", "objective_verified_non_independent", "independent_reviewed", "unverified", "not_evaluated"}
LEVEL_NOTE = {
    "fixture": "plumbing or example data, not a real run",
    "provisional_single_session": "executed and judged inside one session; promising at best, not independent",
    "objective_verified": "frozen deterministic checks were run; author/evaluator independence is separate",
    "objective_verified_non_independent": "frozen deterministic checks were run, but implementation and evaluation were not independent",
    "independent_reviewed": "a separate evaluator or human reviewed it",
    "unverified": "no evidence label recorded", "not_evaluated": "no run yet"}
REL = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*(#[A-Za-z0-9_-]+)?$")
ALLOWED_HOSTS = ("github.com",)  # the only external host a link may point at; anything else is shown as text
REF_DOMAINS = ("software_engineering", "ux_product_design", "data_science_ml", "scientific_research", "business_strategy", "marketing_content",
               "finance_modeling", "education_training", "engineering_technical_design", "legal_policy_research",
               "operations_process_improvement", "multimedia_production")
REF_DOMAIN = {"data_science": "data_science_ml"}  # registry name -> reference-v1 id
LABELS = {"software_engineering": "Software Engineering", "ux_product_design": "UX & Product Design", "data_science_ml": "Data Science & ML",
          "scientific_research": "Scientific Research", "business_strategy": "Business Strategy", "marketing_content": "Marketing & Content",
          "finance_modeling": "Finance & Modeling", "education_training": "Education & Training",
          "engineering_technical_design": "Engineering & Technical Design", "legal_policy_research": "Legal & Policy Research",
          "operations_process_improvement": "Operations & Process Improvement", "multimedia_production": "Multimedia Production"}
CSS = (":root{--bg:#fff;--fg:#1b1f24;--mut:#57606a;--bd:#c9d1d9;--card:#f6f8fa;--hd:#f3f4f6;--ok:#116329;--bad:#a40e26;--wn:#b45309}"
       "@media(prefers-color-scheme:dark){:root{--bg:#0f1419;--fg:#e6edf3;--mut:#9aa7b4;--bd:#39424d;--card:#151b22;--hd:#1c232b;--ok:#56d364;--bad:#ff7b72;--wn:#e3b341}}"
       "body{font:15px/1.5 system-ui,sans-serif;margin:0 auto;max-width:1100px;padding:16px;background:var(--bg);color:var(--fg)}"
       "table{border-collapse:collapse;width:100%;margin:8px 0 24px}th,td{border:1px solid var(--bd);padding:5px 8px;text-align:left;vertical-align:top}"
       "th{background:var(--hd)}caption{text-align:left;font-weight:600;padding:4px 0}.n{text-align:right}.tag{font-weight:600}.mut{color:var(--mut)}"
       ".warn{border:2px solid var(--wn);padding:8px 12px;margin:12px 0}.stale{border:3px solid var(--bad);padding:8px 12px;margin:12px 0;font-weight:700}"
       ".ribbon{display:flex;flex-wrap:wrap;gap:6px 18px;border:1px solid var(--bd);background:var(--card);padding:8px 12px;margin:10px 0;font-size:13px}"
       ".kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin:14px 0}.kpi{border:1px solid var(--bd);background:var(--card);padding:10px 12px}"
       ".kpi b{display:block;font-size:26px;line-height:1.2}.kpi small{color:var(--mut)}.card{border:1px solid var(--bd);padding:12px 16px;margin:14px 0;background:var(--card)}"
       ".bar{display:flex;align-items:center;gap:8px;margin:6px 0}.bar .tr{flex:1;height:12px;border:1px solid var(--bd)}.bar .f{height:100%;background:var(--fg)}"
       ".tw{overflow-x:auto;max-width:100%}details{border-top:1px solid var(--bd);padding:6px 0}summary{cursor:pointer;font-weight:600}"
       "a:focus-visible,summary:focus-visible{outline:3px solid #ff9f1a;outline-offset:2px}"
       "code{font-size:12px}h2{margin-top:28px}@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}")


def _e(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def wrap_tables(h: str) -> str:
    """Wide tables scroll inside their own box instead of widening the page (phones, narrow windows)."""
    return h.replace("<table", '<div class="tw"><table').replace("</table>", "</table></div>")


def ref_domain(d) -> str:
    return REF_DOMAIN.get(d, d)


def safe_external(u) -> str | None:
    """https on an allowlisted host, no credentials, no whitespace or control characters; otherwise None."""
    s = str(u or "")
    try:
        p = urllib.parse.urlsplit(s)
        host = p.hostname
    except ValueError:
        return None
    return s if p.scheme == "https" and host in ALLOWED_HOSTS and "@" not in p.netloc and all(33 <= ord(c) < 127 for c in s) else None


def safe_rel(u) -> str | None:
    s = str(u or "")
    return s if REL.match(s) and ".." not in s.split("#")[0].split("/") else None


def _link(url, label: str = "artifacts") -> str:
    if not url:
        return ""
    u = safe_external(url) or safe_rel(url)
    return f'<a href="{_e(u)}" rel="noopener">{_e(label)}</a>' if u else "(link withheld)"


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


def _legacy_body(data: dict) -> str:
    """Tabular views kept from the first dashboard: generations, coverage, continuation, lineage, evidence labels, limits."""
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
    return (
            f"<h2>Generations (baseline vs candidate)</h2><table><tr><th>Generation</th><th>Domain</th><th>Profiles</th><th>Status</th><th>Evidence</th>"
            f"<th>Pairs</th><th>Baseline</th><th>Candidate</th><th>Delta</th><th>Regress.</th><th>Artifacts</th><th>Summary</th></tr>"
            f"{''.join(rows) or '<tr><td colspan=12>No generations recorded.</td></tr>'}</table>"
            f"<h2>Domain coverage (12 profiles)</h2><table><tr><th>Domain</th><th>Single-domain scenarios</th><th>Runs</th><th>Best evidence</th>"
            f"<th>Generations</th><th>Champion / baseline</th>{covhead}</tr>{covrows or '<tr><td colspan=6>No coverage data.</td></tr>'}</table>"
            f"{_continuation(gens)}"
            f"<h2>Profile lineage</h2><table><tr><th>Profile</th><th>Domain</th><th>Parent</th><th>State</th><th>Note</th><th>When</th></tr>"
            f"{lin or '<tr><td colspan=6>No profiles registered.</td></tr>'}</table>"
            f"<h2>Evidence labels</h2><ul>{legend}</ul><h2>Known limits</h2><ul>{lim or '<li>none recorded</li>'}</ul>")


UNAVAILABLE = "Unavailable"
DIM_TEXT = {"actual_worker": "actual worker run", "fixture": "fixture (not a real run)", "same_session_provisional": "same session (provisional)",
            "isolated_context": "isolated evaluator context", "independent_author": "independent author", "public": "public", "worker_exposed": "worker could read the tests",
            "access_isolated": "hidden tests not accessible to the worker", "better": "better", "tie": "tie", "worse": "worse", "inconclusive": "inconclusive",
            "disputed": "disputed evidence", "not_evaluated": "not evaluated", "unchanged": "unchanged", "approval_pending": "approval pending", "approved": "approved", "deployed_verified": "deployed and verified"}


def outcome(g: dict) -> str:
    if (g.get("evidence_quality") or {}).get("eligible_for_confirmation") is False:
        return "disputed"
    s, b, c = g["status"], g.get("baseline_score"), g.get("candidate_score")
    if s == "rejected":
        return "worse"
    if s in ("provisional", "accepted_experimental"):
        return "better"
    if s == "inconclusive":
        return "tie" if _num(b) and _num(c) and b == c else "inconclusive"
    return "not_evaluated"


def display_status(g: dict) -> str:
    """Keep the frozen status intact while making a later evidence defect visible."""
    suffix = " (evidence disputed)" if (g.get("evidence_quality") or {}).get("eligible_for_confirmation") is False else ""
    return str(g["status"]) + suffix


def dims(g: dict) -> dict:
    """Evidence dimensions (reference EVIDENCE_CLASSIFICATION). Unknown stays 'unknown' and renders Unavailable, never a guess."""
    d, iso = dict(g.get("dims") or {}), g.get("isolation") or {}
    if "review" not in d:
        d["review"] = ("independent_author" if g.get("evidence_level") == "independent_reviewed" else "isolated_context" if iso.get("verified")
                       else "same_session_provisional" if iso else "unknown")
    if "exposure" not in d:
        d["exposure"] = ("unknown" if "worker_saw_hidden_tests" not in iso else "worker_exposed" if iso["worker_saw_hidden_tests"] else "access_isolated")
    d.setdefault("execution", "unknown")
    d["outcome"] = outcome(g)
    d.setdefault("decision", (g.get("decision") or {}).get("action") or "unknown")
    d.setdefault("production", "unknown")
    return d


def _dv(v) -> str:
    return UNAVAILABLE if v in (None, "", "unknown") else DIM_TEXT.get(v, str(v))


def evidence_class(g: dict) -> tuple[str, str]:
    quality = g.get("evidence_quality") or {}
    if quality.get("eligible_for_confirmation") is False:
        return "Evidence disputed or unverifiable (not promotion eligible)", "disputed"
    rv, lvl = dims(g)["review"], g.get("evidence_level")
    if lvl == "independent_reviewed" or rv == "independent_author":
        return "Independent validation", "independent"
    if rv == "isolated_context":
        return "Isolated evaluator, same author (not independent)", "isolated"
    if rv == "same_session_provisional":
        return "Same-session provisional", "provisional"
    if lvl == "fixture":
        return "Fixture (not a real run)", "fixture"
    if lvl == "not_evaluated":
        return "Missing data", "missing"
    return UNAVAILABLE, "unknown"


def replication(g: dict, gens: list[dict]) -> str | None:
    if g["status"] not in ("provisional", "accepted_experimental") or (g.get("evidence_quality") or {}).get("eligible_for_confirmation") is False:
        return None
    later = [x for x in gens if x["id"] > g["id"] and x["baseline_profile"] == g["baseline_profile"] and x["candidate_profile"] == g["candidate_profile"]]
    if not later:
        return "unconfirmed (no repeat on fresh scenarios yet)"
    return "replicated" if any(x["status"] in ("provisional", "accepted_experimental") and (x.get("evidence_quality") or {}).get("eligible_for_confirmation") is not False for x in later) else "did not replicate"


def comparable_series(gens: list[dict]) -> list[dict]:
    """Generations share a series only if metric, version, dataset, rubric and units all match; a trend is drawn only inside one series."""
    out: dict[tuple, list[str]] = {}
    for g in gens:
        c = g.get("comparison") or {}
        if _num(c.get("baseline")) and _num(c.get("candidate")):
            out.setdefault(tuple(c.get(k) for k in ("metric_id", "metric_version", "dataset_version", "rubric_hash", "units")), []).append(g["id"])
    return [{"key": dict(zip(("metric_id", "metric_version", "dataset_version", "rubric_hash", "units"), k)), "generations": v} for k, v in out.items()]


def kpis(data: dict) -> list[tuple[str, object, str]]:
    gens, cov = data["generations"], data.get("coverage") or []
    n = lambda f: sum(1 for g in gens if f(g))  # noqa: E731
    prod = data.get("production")
    return [("Recorded generations", len(gens), "Experiments with a FIES record. A paused checkpoint is not a generation."),
            ("Domains evaluated", f"{sum(1 for x in cov if x.get('runs'))} / 12" if cov else UNAVAILABLE, "Domains with at least one graded run."),
            ("Independently validated gains", n(lambda g: g["status"] == "accepted_experimental" and evidence_class(g)[1] == "independent"),
             "Needs an independent reviewer. Ties and provisional results never count."),
            ("Provisional gains", n(lambda g: g["status"] == "provisional" and (g.get("evidence_quality") or {}).get("eligible_for_confirmation") is not False), "Excludes historical positive deltas disqualified by evidence-quality assessments."),
            ("Experimental champions", n(lambda g: g["status"] == "accepted_experimental"), "A research label only, never a deployment."),
            ("Rejected for regression", n(lambda g: g["status"] == "rejected"), "Candidate failed a check its baseline passed."),
            ("Ties or inconclusive", n(lambda g: g["status"] == "inconclusive"), "No distinguishable difference, often a ceiling."),
            ("Production playbooks changed", (0 if prod.get("unchanged") else "CHECK FAILED") if prod else UNAVAILABLE, "Hash of every production v0.3 playbook compared with its manifest.")]


def headline(data: dict) -> str:
    gens, cov = data["generations"], data.get("coverage") or []
    if not gens:
        return "No generation is recorded. Nothing can be said about improvement."
    ind = sum(1 for g in gens if g["status"] == "accepted_experimental" and evidence_class(g)[1] == "independent")
    prov = [g for g in gens if g["status"] == "provisional" and (g.get("evidence_quality") or {}).get("eligible_for_confirmation") is not False]
    rep = [replication(g, gens) or "" for g in prov]
    parts = [f"{ind} independently validated improvement(s) recorded." if ind else "No independently validated improvement is recorded.",
             f"{len(prov)} provisional gain(s): {sum(r == 'replicated' for r in rep)} replicated, {sum(r == 'did not replicate' for r in rep)} did not replicate, "
             f"{sum(r.startswith('unconfirmed') for r in rep)} unconfirmed." if prov else "No provisional gain.",
             f"{sum(g['status'] == 'inconclusive' for g in gens)} tie/inconclusive, {sum(g['status'] == 'rejected' for g in gens)} rejected.",
             f"{sum(1 for x in cov if x.get('runs'))} of 12 domains evaluated." if cov else "Domain coverage Unavailable."]
    return " ".join(parts) + ("" if ind else " The recorded evidence does not demonstrate improvement.")


def _latest(gens: list[dict]) -> dict | None:
    return max(gens, key=lambda g: (str(g.get("created_at") or ""), g["id"])) if gens else None


def _next_objective(d: str, gens: list[dict], cov: dict | None) -> str:
    if gens:
        g = _latest(gens)
        dec = g.get("decision") or {}
        return f"Planned, not run: {dec['action']}. {dec.get('reason', '')}".strip() if dec.get("action") else UNAVAILABLE
    if not cov:
        return UNAVAILABLE
    blockers = "; ".join(cov.get("promotion_blockers") or [])
    return "Not started. " + ("Needs an executable oracle before any promotion. " if cov.get("oracle") == "protocol_only" else "") + (f"Blockers: {blockers}." if blockers else "")


def _domain_rows(data: dict) -> str:
    cov = {ref_domain(c.get("domain")): c for c in data.get("coverage") or []}
    rows = []
    for d in REF_DOMAINS:
        gens = [g for g in data["generations"] if ref_domain(g["domain"]) == d]
        lg = _latest(gens)
        c = cov.get(d)
        ec = evidence_class(lg)[0] if lg else ("Missing data (no FIES record)" if c else UNAVAILABLE)
        champ = (c or {}).get("champion")
        rows.append(f"<tr><th scope=row>{_e(LABELS[d])}</th><td>{_e(lg['id'] if lg else 'not evaluated')}</td><td>{_e(_dv(dims(lg)['outcome']) if lg else '-')}</td>"
                    f"<td>{_e(ec)}</td><td class=n>{_e(len(gens))}</td><td>{('<code>' + _e(champ) + '</code> (baseline, not a promoted champion)') if champ and not any(g['status'] == 'accepted_experimental' for g in gens) else (_e(champ) if champ else 'none')}</td>"
                    f"<td>{_e(_next_objective(d, gens, c))}</td></tr>")
    return ('<table><caption>Exactly 12 domains. A domain without a FIES record is not evaluated; it is not zero and not failed.</caption><thead><tr><th scope=col>Domain</th>'
            "<th scope=col>Latest generation</th><th scope=col>Outcome</th><th scope=col>Evidence class</th><th scope=col>Generations</th><th scope=col>Baseline / champion</th>"
            f"<th scope=col>Next research objective</th></tr></thead><tbody>{''.join(rows)}</tbody></table>")


def _bars(g: dict) -> str:
    c = g.get("comparison") or {}
    b, k = (c.get("baseline"), c.get("candidate")) if c else (g.get("baseline_score"), g.get("candidate_score"))
    top = c.get("pair_count") and c.get("units", "").startswith("checks passed of ")
    mx = float(re.sub(r"\D", "", c["units"])) if top else 1.0
    out = []
    for n, v in (("Baseline", b), ("Candidate", k)):
        if _num(v):
            out.append(f'<div class="bar"><span style="min-width:72px">{n}</span><div class="tr" role="img" aria-label="{n} {_e(v)}"><div class="f" style="width:{max(0, min(100, round(100 * v / mx)))}%"></div></div>'
                       f"<b>{_e(f'{v:g}/{mx:g}' if top else v)}</b></div>")
        else:
            out.append(f'<div class="bar"><span style="min-width:72px">{n}</span><b>{UNAVAILABLE}</b></div>')
    units = c.get("units") if c else None
    return "".join(out) + f'<p class="mut">Units: {_e(units or UNAVAILABLE)}. Pairs: {_e(g.get("pairs") if g.get("pairs") is not None else UNAVAILABLE)}.</p>'


def _gen_detail(g: dict, gens: list[dict]) -> str:
    dm, c = dims(g), g.get("comparison") or {}
    cls = evidence_class(g)[0]
    dec, cf = g.get("decision") or {}, g.get("confidence") or {}
    rep = replication(g, gens)
    arts = " ".join(_link(a.get("href"), a.get("label", "artifact")) for a in g.get("artifacts") or []) or "none published"
    gitc = (g.get("git") or {}).get("commit")
    rows = [("Profiles", f"{g['baseline_profile']} (baseline) to {g['candidate_profile']} (candidate)"), ("Change / hypothesis", (g.get("hypothesis") or {}).get("hypothesis") or c.get("change") or UNAVAILABLE),
            ("Result", f"{_dv(dm['outcome'])}; delta {c['delta']:+g}".replace("+0;", "0;") if _num(c.get("delta")) else (f"{_dv(dm['outcome'])}; delta not measured" if not _num(g.get("baseline_score")) else
                                                                                                    f"{_dv(dm['outcome'])}; delta {g['candidate_score'] - g['baseline_score']:+.3f}")),
            ("Scores (baseline vs candidate)", (f"{c['baseline']:g} vs {c['candidate']:g} ({c.get('units') or 'units Unavailable'}; {c.get('pair_count')} pairs)" if _num(c.get("baseline")) and _num(c.get("candidate")) else
                                                  f"{g['baseline_score']:g} vs {g['candidate_score']:g} (units Unavailable)" if _num(g.get("baseline_score")) and _num(g.get("candidate_score")) else "not measured")),
            ("Regressions", g.get("regressions") if g.get("regressions") is not None else UNAVAILABLE), ("Replication", rep or "not applicable"),
            ("Evidence class", cls), ("Evidence-quality assessment", (g.get("evidence_quality") or {}).get("status", "unavailable") + ": " + "; ".join((g.get("evidence_quality") or {}).get("blockers", []))), ("Execution", _dv(dm["execution"])), ("Review independence", _dv(dm["review"])), ("Exposure to the tests", _dv(dm["exposure"])),
            ("Decision (automatic)", f"{dec.get('action')}: {dec.get('reason')}" if dec.get("action") else UNAVAILABLE),
            ("Confidence", f"{cf.get('band')} ({'; '.join(cf.get('reasons', []))})" if cf.get("band") else UNAVAILABLE), ("Production status", _dv(dm["production"]))]
    lim = g.get("limitations") or []
    return (f'<details id="gen-{_e(g["id"])}"><summary>{_e(g["id"])} · {_e(str(g.get("created_at") or "date Unavailable")[:10])} · {_e(LABELS.get(ref_domain(g["domain"]), g["domain"]))} · '
            f"{_e(g['status'])} · {_e(cls)}</summary><table><tbody>"
            + "".join(f"<tr><th scope=row>{_e(k)}</th><td>{_e(v)}</td></tr>" for k, v in rows)
            + f"<tr><th scope=row>Limitations</th><td>{_ul(lim) if lim else UNAVAILABLE}</td></tr>"
            f"<tr><th scope=row>Supporting artifacts</th><td>{arts}</td></tr>"
            f"<tr><th scope=row>Git record</th><td>{('<code>' + _e(gitc) + '</code>') if gitc else UNAVAILABLE}</td></tr>"
            f"<tr><th scope=row>FIES experiment</th><td>{('<code>' + _e(g['experiment_id']) + '</code> (id only; no FIES web page is linked)') if g.get('experiment_id') else UNAVAILABLE}</td></tr>"
            "</tbody></table></details>")


def _series_html(gens: list[dict]) -> str:
    ser = comparable_series(gens)
    if not ser:
        return "<p>No comparable series: no generation has a measured baseline and candidate under a recorded metric.</p>"
    rows = "".join(f"<tr><td>{_e(' / '.join(str(v) for v in s['key'].values()))}</td><td>{_e(', '.join(s['generations']))}</td>"
                   f"<td>{'trend allowed' if len(s['generations']) > 1 else 'single generation, no trend'}</td></tr>" for s in ser)
    return ("<p>A trend is drawn only between generations whose metric, metric version, dataset, rubric hash and units are all identical. Otherwise they are separate series.</p>"
            f"<table><caption>Comparable series</caption><thead><tr><th scope=col>metric / version / dataset / rubric / units</th><th scope=col>Generations</th><th scope=col>Trend</th></tr></thead><tbody>{rows}</tbody></table>")


def render(data: dict) -> str:
    body = _legacy_body(data).replace("<th>", "<th scope=col>")  # validates the input; original tabular views, headers made explicit for screen readers
    gens = sorted(data["generations"], key=lambda g: (str(g.get("created_at") or ""), g["id"]))
    src, camp, links = data.get("source") or {}, data.get("campaign") or {}, data.get("links") or {}
    latest = _latest(gens)
    ribbon = [("Source", src.get("label") or UNAVAILABLE), ("Campaign", camp.get("state") or UNAVAILABLE), ("Checkpoint", camp.get("checkpoint") or UNAVAILABLE),
              ("Phase", camp.get("phase") or UNAVAILABLE), ("Generated", data["generated_at"]), ("Code", src.get("git_commit") or UNAVAILABLE), ("Refresh trigger", src.get("trigger") or UNAVAILABLE)]
    tiles = "".join(f"<div class=kpi><b>{_e(v)}</b>{_e(k)}<br><small>{_e(note)}</small></div>" for k, v, note in kpis(data))
    card = "<p>No generation recorded.</p>"
    if latest:
        c = latest.get("comparison") or {}
        card = (f"<h3>{_e(latest['id'])} · {_e(LABELS.get(ref_domain(latest['domain']), latest['domain']))} · {_e(display_status(latest))}</h3>{_bars(latest)}"
                f"<p><b>Evidence class:</b> {_e(evidence_class(latest)[0])}. <b>Decision:</b> {_e(((latest.get('decision') or {}).get('action')) or UNAVAILABLE)}. "
                f"<b>Metric:</b> {_e(c.get('metric_id') or UNAVAILABLE)}; this value is not comparable with other generations unless the series table says so.</p>"
                f"<p class=mut>{_e(latest.get('summary') or '')}</p>")
    nav = f' | <a href="{_e(safe_rel(links.get("studio")) or "studio.html")}">Playbook Studio (decision graphs, versions, dependencies)</a>' if links.get("studio") else ""
    raw = " | ".join(_link(v, k) for k, v in (links.get("data") or {}).items())
    return wrap_tables(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            f"<title>{_e(data['title'])}</title><style>{CSS}</style></head><body><!--STALE-->"
            f"<header><h1>{_e(data['title'])}</h1><p>Is the factory improving, what changed, and what evidence supports that?{nav}</p></header>"
            f'<div class="ribbon" role="status">' + "".join(f"<span><b>{_e(k)}:</b> {_e(v)}</span>" for k, v in ribbon) + "</div>"
            f'<p class=mut>A checkpoint records where the campaign stopped or continued. It does not mean any generation completed after it, and a paused or running state is not evidence of progress.</p>'
            f'<div class="warn"><b>Read first.</b> Only recorded FIES and Git results are shown; there is no illustrative data on this page. A delta appears only where both scores were measured. '
            f"Same-session and single-author results are provisional and are never counted as independent validation. The 180 scenarios are public, so nothing here is a confidential holdout.</div>"
            f"<h2>Answer</h2><p><b>{_e(headline(data))}</b></p><div class=kpis>{tiles}</div>"
            f"<h2>Latest recorded result</h2><div class=card>{card}</div>"
            f"<h2>Domain matrix (12 domains)</h2>{_domain_rows(data)}"
            f"<h2>Evolution timeline (chronological)</h2><p class=mut>Each entry opens to its profiles, change, evaluation, evidence dimensions, decision, limitations and supporting artifacts.</p>"
            f"{''.join(_gen_detail(g, gens) for g in gens) or '<p>No generations recorded.</p>'}"
            f"<h2>Trend comparability</h2>{_series_html(gens)}"
            f"<details><summary>Tabular views (generations, coverage detail, decisions, hypotheses, regressions, lineage, labels, limits)</summary>{body}</details>"
            f"<footer><p class=mut>Raw data: {raw or 'not published'}. Page generated from FIES and Git records by outer_loop principal_dashboard; it executes nothing and calls no service.</p></footer></body></html>\n")


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) != 2:
        print("usage: principal_dashboard.py evolution.json out.html", file=sys.stderr)
        return 2
    Path(a[1]).write_text(render(json.loads(Path(a[0]).read_text(encoding="utf-8"))), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
