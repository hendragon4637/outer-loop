"""Publish pipeline for the Principal Evolution dashboard and the Playbook Studio.

enrich      add evidence dimensions, comparison metadata, artifact links and Git refs, all read from recorded FIES/Git files
reference   map to the presentation-only reference-v1 contract and validate it against the vendored schema (no extra dependency)
bundle      one static directory: index.html, studio.html, data/, artifacts/, studio/graphs, manifest.json (hashes), with a leak scan
refresh     build off to the side, publish as releases/<hash>, swap the `current` symlink atomically, keep status.json;
            on failure keep the last good release readable and stamp it STALE

Executes no agent, calls no model, starts no server and never writes outside the publish directory. Hooks are opt-in through
PRINCIPAL_DASHBOARD_PUBLISH_DIR and can never make a checkpoint or a record() call fail.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import principal_dashboard as dash
from . import principal_studio as ps

ENV_PUBLISH = "PRINCIPAL_DASHBOARD_PUBLISH_DIR"
BUNDLE_SCHEMA = "dashboard-bundle-v1"
ARTIFACT_FILES = ("results.json", "decision.json", "attestation.json", "FROZEN.json", "ARMS.json")
PROFILE_FILES = ("baseline.md", "candidate.md")
LEAK = re.compile(r"(/home/|/opt/|/tmp/|/Users/|/root/|/mnt/|[A-Za-z]:\\|ghp_[A-Za-z0-9]{20,}|github_pat_|AKIA[0-9A-Z]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
                  r"xox[bp]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{20,}|[Bb]earer\s+[A-Za-z0-9._-]{20,})")
STATE_OK = {"running", "paused", "blocked", "completed"}
SECONDARY = "<!--STALE-->"
GEN_RE = re.compile(r"^gen-\d{3}$")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _clean(msg: str) -> str:
    """Error text safe to publish: no absolute paths, bounded."""
    return re.sub(r"(?:[A-Za-z]:)?(?:[\\/][^\s:'\"]+)+", "<path>", str(msg))[:200]


def _git(evo: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(evo), *args], capture_output=True, text=True, timeout=15, check=False)
        return r.stdout.strip() or None if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


# ---------------------------------------------------------------- enrich
def _jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def enrich(data: dict, evo_dir: str | Path, *, studio_model: dict | None = None, campaign: dict | None = None, trigger: str = "manual",
           source_label: str = "FIES export snapshot committed in Git") -> dict:
    """Returns a deep copy of the evolution data with presentation fields added. Every added value is read from a recorded file; a missing file means 'unknown'."""
    from . import principal_experiment as px
    from . import principal_evidence_quality as eq
    evo = Path(evo_dir)
    d = json.loads(json.dumps(data))
    lim = _jload(evo / "dashboard" / "limitations.json") or {}
    commit = _git(evo, "rev-parse", "--short=12", "HEAD")
    prod_ok = None
    if studio_model:
        prod_ok = all(v.get("manifest_ok") for v in studio_model["versions"] if v["lifecycle"] == "production")
    for g in d["generations"]:
        gd = evo / g["id"]
        res, dec = _jload(gd / "results.json"), _jload(gd / "decision.json")
        att_ok, att = False, _jload(gd / "attestation.json")
        problems: list[str] = []
        if att is not None:
            try:
                att_ok, why = px.verify_attestation(px.Gen(gd))
                problems = list(why or [])
            except Exception as ex:  # a checkout without the files verify needs: say so, do not guess
                att_ok, problems = False, [f"attestation not verifiable here: {_clean(ex)}"]
        has_arms = (gd / "arm-sources").is_dir() and any((gd / "arm-sources").iterdir())
        hidden_in_repo_pre = bool(res) and att is None and (gd / "frozen").is_dir()
        g["dims"] = {"execution": "actual_worker" if has_arms else "unknown",
                     "review": "isolated_context" if att_ok else ("same_session_provisional" if res else "unknown"),
                     "exposure": ("access_isolated" if att_ok and att.get("hidden_tracked_in_repo_at_grading") is False else
                                  "worker_exposed" if hidden_in_repo_pre else "unknown"),
                     "decision": (dec or {}).get("decision", {}).get("action") or "unknown",
                     "production": "unchanged" if prod_ok else "unknown"}
        cmp: dict = {"metric_id": "mean_scenario_check_pass_fraction", "metric_version": "1",
                     "dataset_version": "derived/" + g["id"] + ":" + ",".join(sorted(x["id"] for x in g.get("derived_scenarios") or [])) if g.get("derived_scenarios") else "factory-principal-scenarios-180@1",
                     "rubric_hash": (res or {}).get("frozen_sha256"), "baseline": g.get("baseline_score"), "candidate": g.get("candidate_score"),
                     "delta": (round(g["candidate_score"] - g["baseline_score"], 4) if dash._num(g.get("baseline_score")) and dash._num(g.get("candidate_score")) else None),
                     "units": "fraction of frozen checks passed per scenario, mean over pairs", "pair_count": int(g.get("pairs") or 0)}
        if res and dec is None and g["id"] == "gen-001":  # pre-continuation record, reported as check counts
            arms = {a: [c for c in res["cases"] if c["arm"] == a] for a in ("baseline", "candidate")}
            tot = sum(len(c["checks"]) for c in arms["baseline"])
            got = {a: sum(1 for c in arms[a] for v in c["checks"].values() if v is True) for a in arms}
            if tot and got["baseline"] / tot == g.get("baseline_score") and got["candidate"] / tot == g.get("candidate_score") and tot == sum(len(c["checks"]) for c in arms["candidate"]):
                cmp.update(metric_id="frozen_outcome_checks", metric_version="counts-v1", baseline=got["baseline"], candidate=got["candidate"],
                           delta=got["candidate"] - got["baseline"], units=f"checks passed of {tot}", dataset_version="factory-principal-scenarios-180@1")
            else:
                problems.append("gen-001 check counts do not match the FIES scores; showing the FIES fractions")
        g["comparison"] = cmp
        g["evidence_quality"] = eq.effective(evo, g["id"])
        if not (g.get("hypothesis") or {}).get("hypothesis") and lim.get("hypotheses", {}).get(g["id"]):
            g["hypothesis"] = {**(g.get("hypothesis") or {}), "hypothesis": lim["hypotheses"][g["id"]]}
        extra = [*lim.get("common", []), *lim.get(g["id"], []), *(lim.get("continuation", []) if g["id"] != "gen-001" else []), *((att or {}).get("limits") or []), *problems]
        if g.get("pairs") is not None and g["pairs"] < 3:
            extra.append(f"{g['pairs']} pairs, below the champion minimum of three")
        extra.extend(g["evidence_quality"]["blockers"])
        g["limitations"] = list(dict.fromkeys(extra))
        files = [(n, f"{g['id']}/{n}") for n in ARTIFACT_FILES if (gd / n).is_file()] + [(f"profiles/{n}", f"{g['id']}/profiles/{n}") for n in PROFILE_FILES if (gd / "profiles" / n).is_file()]
        g["artifacts"] = [{"label": n, "href": f"artifacts/{p}"} for n, p in files]
        g["artifact_url"] = f"artifacts/{g['id']}/index.html" if files else None
        gc = _git(evo, "log", "-1", "--format=%h", "--", g["id"])
        g["git"] = {"commit": gc} if gc else None
    d["production"] = {"unchanged": bool(prod_ok), "checked": len([v for v in (studio_model or {"versions": []})["versions"] if v["lifecycle"] == "production"])} if prod_ok is not None else None
    d["campaign"] = campaign or d.get("campaign")
    d["source"] = {"label": source_label, "git_commit": commit, "trigger": trigger}
    d["links"] = {"studio": "studio.html", "data": {"evolution.json": "data/evolution.json", "reference-v1.json": "data/reference-v1.json", "manifest.json": "manifest.json"}}
    return d


def campaign_from_state(s: dict | None) -> dict | None:
    """resume.json -> campaign block. A checkpoint id is where work stood, never progress."""
    if not s:
        return None
    return {"phase": f"stage_{s.get('stage', '?')}, generation {s.get('generation', '?')}", "checkpoint": s.get("last_checkpoint"),
            "state": s.get("status") if s.get("status") in STATE_OK else "unknown", "next_hypothesis": s.get("next_step"),
            "outcome": s.get("outcome"), "blockers": list(s.get("blockers") or [])}


# ---------------------------------------------------------------- reference-v1
def _ts(v, t) -> bool:
    return {"string": isinstance(v, str), "number": isinstance(v, (int, float)) and not isinstance(v, bool), "integer": isinstance(v, int) and not isinstance(v, bool),
            "object": isinstance(v, dict), "array": isinstance(v, list), "boolean": isinstance(v, bool), "null": v is None}[t]


def validate_schema(doc, schema: dict, root: dict | None = None, path: str = "$") -> list[str]:
    """The JSON-Schema subset the reference contract uses: type, enum, const, required, properties, additionalProperties, items, min/maxItems, uniqueItems, minimum, local $ref."""
    root, bad = root or schema, []
    if "$ref" in schema:
        node = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node[part]
        return validate_schema(doc, node, root, path)
    if "const" in schema and doc != schema["const"]:
        bad.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and doc not in schema["enum"]:
        bad.append(f"{path}: {doc!r} not in enum")
    t = schema.get("type")
    if t and not any(_ts(doc, x) for x in ([t] if isinstance(t, str) else t)):
        return bad + [f"{path}: wrong type"]
    if isinstance(doc, dict):
        bad += [f"{path}: missing {k}" for k in schema.get("required", []) if k not in doc]
        props = schema.get("properties", {})
        for k, v in doc.items():
            if k in props:
                bad += validate_schema(v, props[k], root, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                bad.append(f"{path}: unexpected key {k}")
            elif isinstance(schema.get("additionalProperties"), dict):
                bad += validate_schema(v, schema["additionalProperties"], root, f"{path}.{k}")
    if isinstance(doc, list):
        if len(doc) < schema.get("minItems", 0) or len(doc) > schema.get("maxItems", 10 ** 9):
            bad.append(f"{path}: wrong item count {len(doc)}")
        if schema.get("uniqueItems") and len({json.dumps(x, sort_keys=True) for x in doc}) != len(doc):
            bad.append(f"{path}: items not unique")
        if "items" in schema:
            for i, x in enumerate(doc):
                bad += validate_schema(x, schema["items"], root, f"{path}[{i}]")
    if dash._num(doc) and "minimum" in schema and doc < schema["minimum"]:
        bad.append(f"{path}: below minimum")
    return bad


EVID = {"same_session_provisional": "same_session_provisional", "isolated_context": "isolated_context", "independent_author": "independent_author"}


def to_reference_v1(d: dict, *, source_label: str = "reported_record") -> dict:
    gens = []
    for g in d["generations"]:
        dm, c = dash.dims(g), g["comparison"]
        dec, hyp = g.get("decision") or {}, g.get("hypothesis") or {}
        refs = {k: str(v) for k, v in (("fies_experiment", g.get("experiment_id")), ("git_commit", (g.get("git") or {}).get("commit"))) if v}
        x = {"generation_id": g["id"], "domain": dash.ref_domain(g["domain"]), "verdict": ("inconclusive" if (g.get("evidence_quality") or {}).get("eligible_for_confirmation") is False else {"accepted_experimental": "better", "provisional": "better", "rejected": "worse", "inconclusive": "inconclusive"}.get(g["status"], "not_evaluated")),
             "evidence_level": "fixture" if g.get("evidence_level") == "fixture" else EVID.get(dm["review"], "unknown"),
             "baseline_profile": g["baseline_profile"], "candidate_profile": g["candidate_profile"],
             "comparison": {k: c.get(k) for k in ("metric_id", "metric_version", "dataset_version", "rubric_hash", "baseline", "candidate", "delta", "units", "pair_count")},
             "limitations": list(g.get("limitations") or []), "hypothesis": hyp.get("hypothesis"), "decision_reason": dec.get("reason"), "next_action": dec.get("action"), "refs": refs}
        if dm["production"] in ("unchanged", "approval_pending", "approved", "deployed_verified"):
            x["production_status"] = dm["production"]
        gens.append(x)
    camp = d.get("campaign")
    out = {"schema_version": "reference-v1", "source_label": source_label, "generated_at": d["generated_at"], "domains": list(dash.REF_DOMAINS), "generations": gens}
    if camp:
        out["campaign"] = {k: camp.get(k) for k in ("phase", "checkpoint", "state", "next_hypothesis")}
    return out


def validate_reference(doc: dict, evo_dir: str | Path) -> list[str]:
    schema = json.loads((Path(evo_dir) / "dashboard" / "DASHBOARD_DATA_CONTRACT.schema.json").read_text(encoding="utf-8"))
    return validate_schema(doc, schema)


# ---------------------------------------------------------------- bundle
def _artifact_index(gen: str, names: list[str]) -> str:
    e = dash._e
    lis = "".join(f'<li><a href="{e(n)}">{e(n)}</a></li>' for n in names)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'\"><title>{e(gen)} artifacts</title><style>{dash.CSS}</style></head>"
            f'<body><h1>{e(gen)} artifacts</h1><p><a href="../../index.html#gen-{e(gen)}">Back to the dashboard entry</a></p><ul>{lis}</ul>'
            "<p class=mut>Hidden tests, oracle solutions, worker source and local paths are not published here.</p></body></html>\n")


def leak_scan(root: Path) -> list[str]:
    hits = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix in (".html", ".json", ".md"):
            m = LEAK.search(p.read_text(encoding="utf-8", errors="replace"))
            if m:
                hits.append(f"{p.relative_to(root)}: matches {m.group(0)!r}")
    return hits


def build_bundle(data: dict, evo_dir: str | Path, out: str | Path, *, campaign: dict | None = None, trigger: str = "manual", registry: str | Path | None = None,
                 source_label: str = "FIES export snapshot committed in Git", reference_label: str = "reported_record") -> dict:
    evo, out = Path(evo_dir), Path(out)
    if out.exists():
        raise FileExistsError("bundle directory must not exist")
    model = ps.build_model(evo, data, registry, source_prefix="outer_loop/intelligence/seed/principal-profiles/")
    d = enrich(data, evo, studio_model=model, campaign=campaign, trigger=trigger, source_label=source_label)
    ref = to_reference_v1(d, source_label=reference_label)
    bad = validate_reference(ref, evo)
    if bad:
        raise ValueError("reference-v1 validation failed: " + "; ".join(bad[:5]))
    out.mkdir(parents=True)
    (out / "index.html").write_text(dash.render(d), encoding="utf-8")
    ps.write_bundle(model, out, generated_at=d["generated_at"])
    (out / "data").mkdir()
    (out / "data" / "evolution.json").write_text(json.dumps(d, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "data" / "reference-v1.json").write_text(json.dumps(ref, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for g in d["generations"]:
        names = []
        for a in g["artifacts"]:
            rel = a["href"][len("artifacts/"):]
            src = evo / rel
            if not GEN_RE.match(g["id"]) or not src.is_file():
                continue
            dst = out / "artifacts" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            names.append(rel[len(g["id"]) + 1:])
        if names:
            (out / "artifacts" / g["id"] / "index.html").write_text(_artifact_index(g["id"], names), encoding="utf-8")
    hits = leak_scan(out)
    if hits:
        shutil.rmtree(out, ignore_errors=True)
        raise ValueError("leak scan failed: " + "; ".join(hits[:3]))
    files = {str(p.relative_to(out)): _sha(p.read_bytes()) for p in sorted(out.rglob("*")) if p.is_file()}
    man = {"schema": BUNDLE_SCHEMA, "generated_at": d["generated_at"], "source_commit": d["source"]["git_commit"], "trigger": trigger, "generations": [g["id"] for g in d["generations"]],
           "files": files, "bundle_sha256": _sha(json.dumps(files, sort_keys=True).encode())}
    (out / "manifest.json").write_text(json.dumps(man, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return man


# ---------------------------------------------------------------- refresh
def _swap_current(root: Path, rid: str) -> None:
    tmp = root / f".current-{os.getpid()}-{time.time_ns()}"
    os.symlink(f"releases/{rid}", tmp)
    os.replace(tmp, root / "current")


def _status(root: Path, **kw) -> dict:
    p = root / "status.json"
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    new = {**old, **kw, "last_attempt_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    _atomic(p, json.dumps(new, indent=2, sort_keys=True) + "\n")
    return new


def _prune(root: Path, keep: int) -> None:
    rel = root / "releases"
    cur = (root / "current").resolve() if (root / "current").exists() else None
    old = sorted((p for p in rel.iterdir() if p.is_dir() and p != cur), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in old[max(0, keep - 1):]:
        shutil.rmtree(p, ignore_errors=True)


def refresh(data: dict, evo_dir: str | Path, publish_dir: str | Path, *, campaign: dict | None = None, trigger: str = "manual", registry: str | Path | None = None,
            keep: int = 5, **kw) -> dict:
    root = Path(publish_dir)
    (root / "releases").mkdir(parents=True, exist_ok=True)
    tmp = root / f".build-{os.getpid()}-{time.time_ns()}"
    try:
        man = build_bundle(data, evo_dir, tmp, campaign=campaign, trigger=trigger, registry=registry, **kw)
        rid = man["bundle_sha256"][:12]
        final = root / "releases" / rid
        if final.exists():
            shutil.rmtree(tmp, ignore_errors=True)
            changed = False
        else:
            os.replace(tmp, final)
            changed = True
        _swap_current(root, rid)
        st = _status(root, state="ok", release=rid, changed=changed, trigger=trigger, last_success_at=man["generated_at"], error=None)
        _prune(root, keep)
        return st
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def mark_stale(publish_dir: str | Path, reason: str) -> dict:
    """The last good release stays readable; a copy with a visible STALE banner replaces it as `current`. No data is regenerated."""
    root = Path(publish_dir)
    cur = root / "current"
    why = _clean(reason)
    if not cur.exists():
        return _status(root, state="stale", error=why)
    src = cur.resolve()
    st = json.loads((root / "status.json").read_text(encoding="utf-8")) if (root / "status.json").exists() else {}
    if "-stale-" in src.name:
        return _status(root, state="stale", error=why)
    rid = f"{src.name}-stale-{hashlib.sha256(why.encode()).hexdigest()[:6]}"
    dst = root / "releases" / rid
    if not dst.exists():
        tmp = root / f".stale-{os.getpid()}-{time.time_ns()}"
        shutil.copytree(src, tmp)
        banner = (f'<div class="stale" role="alert">STALE: the last refresh failed ({dash._e(why)}). This page shows the last good data'
                  f' (generated {dash._e(st.get("last_success_at") or "time Unavailable")}) and does not include newer records.</div>')
        for name in ("index.html", "studio.html"):
            p = tmp / name
            if p.exists():
                p.write_text(p.read_text(encoding="utf-8").replace(SECONDARY, banner, 1), encoding="utf-8")
        (tmp / "stale.json").write_text(json.dumps({"stale": True, "reason": why, "based_on": src.name}) + "\n", encoding="utf-8")
        os.replace(tmp, dst)
    _swap_current(root, rid)
    return _status(root, state="stale", release=rid, error=why)


def refresh_safe(data: dict, evo_dir, publish_dir, *, store=None, **kw) -> dict:
    """Never raises. Failure keeps the last good release and marks it stale; the outcome is also a FIES event when a store is given."""
    try:
        st = refresh(data, evo_dir, publish_dir, **kw)
    except Exception as ex:  # noqa: BLE001  (a render or IO fault must not take the experiment record down with it)
        st = mark_stale(publish_dir, f"{type(ex).__name__}: {ex}")
    if store is not None:
        try:
            store.record_event("principal_dashboard.refresh", {k: st.get(k) for k in ("state", "release", "trigger", "error")}, project_id="factory-self-improvement")
        except Exception:  # noqa: BLE001
            pass
    return st


MEANINGFUL = ("state", "phase", "outcome", "blockers")


def refresh_campaign(publish_dir: str | Path, campaign: dict, *, trigger: str) -> dict | None:
    """Checkpoint refresh: reuse the current release's data, swap only the campaign block, re-render. Returns None when nothing meaningful changed or no release exists."""
    root = Path(publish_dir)
    cur = root / "current"
    if not campaign or not cur.exists() or (cur / "stale.json").exists():
        return None  # nothing published yet, or the data is stale: a checkpoint must not hide a failed refresh
    d = json.loads((cur / "data" / "evolution.json").read_text(encoding="utf-8"))
    old = d.get("campaign") or {}
    if all(old.get(k) == campaign.get(k) for k in MEANINGFUL):
        return None
    d["campaign"] = campaign
    d["source"] = {**d.get("source", {}), "trigger": trigger}
    tmp = root / f".build-{os.getpid()}-{time.time_ns()}"
    shutil.copytree(cur.resolve(), tmp)
    ref = to_reference_v1(d)
    (tmp / "data" / "evolution.json").write_text(json.dumps(d, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (tmp / "data" / "reference-v1.json").write_text(json.dumps(ref, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (tmp / "index.html").write_text(dash.render(d), encoding="utf-8")
    files = {str(p.relative_to(tmp)): _sha(p.read_bytes()) for p in sorted(tmp.rglob("*")) if p.is_file() and p.name != "manifest.json"}
    man = {**json.loads((tmp / "manifest.json").read_text(encoding="utf-8")), "files": files, "trigger": trigger, "bundle_sha256": _sha(json.dumps(files, sort_keys=True).encode())}
    (tmp / "manifest.json").write_text(json.dumps(man, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    hits = leak_scan(tmp)
    if hits:
        shutil.rmtree(tmp, ignore_errors=True)
        raise ValueError("leak scan failed: " + "; ".join(hits[:3]))
    rid = man["bundle_sha256"][:12]
    final = root / "releases" / rid
    if final.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        os.replace(tmp, final)
    _swap_current(root, rid)
    st = _status(root, state="ok", release=rid, changed=True, trigger=trigger, error=None)
    _prune(root, 5)
    return st


def refresh_campaign_safe(publish_dir, state: dict, *, trigger: str) -> None:
    try:
        refresh_campaign(publish_dir, campaign_from_state(state) or {}, trigger=trigger)
    except Exception as ex:  # noqa: BLE001
        try:
            mark_stale(publish_dir, f"{type(ex).__name__}: {ex}")
        except Exception:  # noqa: BLE001
            pass


def publish_dir_from_env() -> str | None:
    return os.environ.get(ENV_PUBLISH) or None


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="build and atomically publish the Principal Evolution dashboard and Playbook Studio (static files only)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh")
    r.add_argument("--data", help="evolution.json (FIES export snapshot)")
    r.add_argument("--base-dir", help="FIES home: export live instead of reading --data")
    r.add_argument("--playbooks")
    r.add_argument("--pack")
    r.add_argument("--evolution-dir", required=True)
    r.add_argument("--publish-dir", required=True)
    r.add_argument("--state", help="campaign resume.json")
    r.add_argument("--trigger", default="manual")
    s = sub.add_parser("status")
    s.add_argument("--publish-dir", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "status":
        print((Path(a.publish_dir) / "status.json").read_text(encoding="utf-8"))
        return 0
    kw: dict = {}
    if a.base_dir:
        from . import principal_evolution as pe
        from . import principal_experiment as px
        from .store import FIESStore
        st = FIESStore(a.base_dir)
        scen = pe.load_pack(a.pack, st)[0] if a.pack else None
        data = px.export(st, pe.Playbooks(st, a.playbooks), scen, title="Principal Evolution (synthetic; experimental only)")
        kw = {"source_label": "Live FIES export", "reference_label": "live_fies"}
    elif a.data:
        data = json.loads(Path(a.data).read_text(encoding="utf-8"))
    else:
        ap.error("need --data or --base-dir")
    camp = campaign_from_state(json.loads(Path(a.state).read_text(encoding="utf-8"))) if a.state else None
    res = refresh_safe(data, a.evolution_dir, a.publish_dir, campaign=camp, trigger=a.trigger, **kw)
    print(json.dumps({k: res.get(k) for k in ("state", "release", "changed", "error")}))
    return 0 if res.get("state") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
