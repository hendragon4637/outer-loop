"""Offline, read-only viewer of the *actual* sealed worker artifacts.

This tool deliberately does NOT feed source files to the public/static dashboard
publisher. It creates an opt-in, local artifact review bundle in a new directory.
It never executes generated source, hidden tests, or model code on its own. The optional
live preview (--live-preview) embeds an arm page in a sandboxed, no-network frame that the
reader opts into by generating it.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import html
import json
import re
from pathlib import Path

from . import principal_evidence_quality as quality

# No paths from the research records are joined to a filesystem path.
GEN = re.compile(r"^gen-[0-9]{3,6}$")
ARM = re.compile(r"^(?P<case>[A-Za-z0-9_-]+)\.(?P<arm>baseline|candidate)\.(?P<name>[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)$")
HASH = re.compile(r"^[0-9a-f]{64}$")
# Preserve sealed source byte-for-byte; generic path literals are valid source.
# The private viewer fails closed only on credential-shaped values.
LEAK = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"AKIA[0-9A-Z]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"xox[bp]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{20,}|[Bb]earer\s+[A-Za-z0-9._-]{20,})"
)
MAX_SOURCE_BYTES = 256_000
# UI evidence: sealed PNG screenshots named <case>.<arm>-<view>.png and listed with digests in gen-NNN/ui-evidence.json.
UI_SHOT = re.compile(r"^(?P<case>S[0-9]{2})\.(?P<arm>baseline|candidate)-(?P<view>[a-z0-9-]+)\.png$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_SHOT_BYTES = 1_500_000
# Live preview is opt-in. The arm page runs inside two sandboxed iframes (opaque origin, scripts only) under a CSP with no network, no forms, no navigation.
PREVIEW_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
               "connect-src 'none'; form-action 'none'; base-uri 'none'; frame-src 'none'")
MAX_DIFF_LINES = 4000
CSS = (
    "body{font:15px/1.55 system-ui,sans-serif;max-width:1180px;margin:2rem auto;padding:0 1rem;"
    "color:#e5e7eb;background:#111827}a{color:#93c5fd}section,article{border:1px solid #475569;"
    "border-radius:10px;padding:1rem;margin:1rem 0}header{border-bottom:1px solid #475569}"
    ".muted{color:#cbd5e1}.warn{border-left:4px solid #f59e0b;padding:.8rem;background:#292524}"
    ".pair{display:grid;grid-template-columns:1fr 1fr;gap:1rem}.pair>*{min-width:0}"
    "pre{overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;padding:.8rem;background:#020617;"
    "border-radius:6px;max-height:38rem}code{font-size:.92em}nav a{margin-right:1rem}"
    "table{border-collapse:collapse;width:100%}td,th{border:1px solid #475569;padding:.4rem;text-align:left}"
    "@media(max-width:720px){.pair{grid-template-columns:1fr}}"
    ".shots{display:flex;flex-wrap:wrap;gap:.6rem}.shots figure{margin:0;max-width:100%}.shots img{max-width:100%;height:auto;"
    "border:1px solid #475569;border-radius:6px;background:#fff}.shots figcaption{font-size:.85em}"
    "iframe.live{width:100%;height:34rem;border:1px solid #475569;border-radius:6px;background:#fff}"
    ".pass{color:#86efac}.fail{color:#fca5a5}"
)


def _e(x: object) -> str:
    return html.escape(str(x), quote=True)


def _page(title: str, body: str, *, img: bool = False, frames: bool = False) -> str:
    extra = ("img-src &#39;self&#39;; " if img else "") + ("frame-src &#39;self&#39;; " if frames else "")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; '
        'style-src &#39;unsafe-inline&#39;; ' + extra + 'base-uri &#39;none&#39;; form-action &#39;none&#39;">'
        '<title>' + _e(title) + '</title><style>' + CSS + '</style></head><body>'
        '<header><h1>' + _e(title) + '</h1><p class="muted">Read-only local evidence; ' +
        ('generated code runs only inside the sandboxed, no-network preview frames on this page. ' if frames else 'no generated code is executed. ') +
        'This is not a claim of independent validation.</p></header>'
        + body + '</body></html>\n'
    )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_text(data: bytes, label: str) -> str:
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError("source exceeds viewer limit: " + label)
    try:
        value = data.decode("utf-8")
    except UnicodeError:
        raise ValueError("source is not UTF-8: " + label) from None
    if LEAK.search(value):
        raise ValueError("sensitive content detected in sealed source: " + label)
    return value


def _write_private(path: Path, text: str) -> None:
    """Write viewer output for its owner only, independent of process umask."""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)


def _records(root: Path, gen: str) -> tuple[dict, dict]:
    gd = root / gen
    if gd.is_symlink() or not gd.is_dir():
        raise ValueError("invalid generation directory: " + gen)
    for name in ("ARMS.json", "arm-lineage.json", "results.json"):
        if (gd / name).is_symlink():
            raise ValueError("symlink in recorded evidence: " + gen)
    arms_path = gd / "ARMS.json"
    lineage_path = gd / "arm-lineage.json"
    results = json.loads((gd / "results.json").read_text(encoding="utf-8"))
    if arms_path.exists():
        arms = json.loads(arms_path.read_text(encoding="utf-8"))
    elif lineage_path.exists():
        lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
        files = {}
        if lineage.get("generation") != gen or set(lineage.get("arms", {})) != {"baseline", "candidate"}:
            raise ValueError("invalid arm lineage: " + gen)
        for arm, rows in lineage["arms"].items():
            if not isinstance(rows, list):
                raise ValueError("invalid arm lineage: " + gen)
            for row in rows:
                rel = str(row.get("path", ""))
                fname = rel.removeprefix("arm-sources/")
                digest = str(row.get("sha256", ""))
                match = ARM.fullmatch(fname)
                if (rel != "arm-sources/" + fname or match is None or match.group("arm") != arm or
                        not HASH.fullmatch(digest) or row.get("byte_identical") is not True or
                        row.get("source_sha256") != digest or fname in files):
                    raise ValueError("invalid arm lineage entry: " + gen)
                files[fname] = digest
        arms = {"generation": gen, "files": files}
    elif gen == "gen-001":
        legacy = {}
        for case in results.get("cases", []):
            scenario = str(case.get("scenario_id", ""))
            match = re.fullmatch(r"S-software_engineering-([0-9]{2})", scenario)
            if match is None or case.get("arm") not in ("baseline", "candidate"):
                raise ValueError("invalid legacy arm entry")
            prefix = "S-" + match.group(1) + "." + case["arm"] + "."
            for name, digest in case["artifact_sha256"].items():
                legacy[prefix + name] = digest
        arms = {"generation": gen, "files": legacy}
    else:
        raise ValueError("missing ARMS manifest")

    if arms.get("generation") != gen:
        raise ValueError("ARMS generation mismatch: " + gen)
    return arms, results


def _ui_evidence(gd: Path, gen: str) -> dict:
    """Sealed screenshots: {(case, arm): {view: png bytes}}. Fails closed on a bad name, digest, size, symlink or non-PNG."""
    manifest = gd / "ui-evidence.json"
    if not manifest.exists():
        return {}
    folder = gd / "ui-evidence"
    if manifest.is_symlink() or folder.is_symlink() or not folder.is_dir():
        raise ValueError("unsafe UI evidence: " + gen)
    out: dict = {}
    for name, digest in sorted(json.loads(manifest.read_text(encoding="utf-8")).get("files", {}).items()):
        m = UI_SHOT.fullmatch(name)
        if m is None or not HASH.fullmatch(str(digest)):
            raise ValueError("invalid UI evidence entry: " + gen)
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("missing or unsafe UI evidence: " + gen + "/" + name)
        raw = path.read_bytes()
        if len(raw) > MAX_SHOT_BYTES or not raw.startswith(PNG_MAGIC) or _sha(raw) != digest:
            raise ValueError("UI evidence digest or format mismatch: " + gen + "/" + name)
        out.setdefault((m.group("case"), m.group("arm")), {})[m.group("view")] = raw
    return out


def _frozen_specs(gd: Path, gen: str) -> dict:
    """Frozen scenario text keyed by case (S03...), only when it still matches the hash frozen in criteria.json."""
    crit_path = gd / "frozen" / "criteria.json"
    if not crit_path.is_file() or crit_path.is_symlink():
        return {}
    specs = {}
    for sid, row in json.loads(crit_path.read_text(encoding="utf-8")).get("scenarios", {}).items():
        m = re.fullmatch(r"S-[a-z_]+-([0-9]{2})", sid)
        path = gd / "frozen" / "scenarios" / (sid + ".md")
        if m is None or path.is_symlink() or not path.is_file():
            continue
        raw = path.read_bytes()
        if _sha(raw) != row.get("spec_sha256"):
            raise ValueError("frozen scenario changed since the freeze: " + gen + "/" + sid)
        specs["S" + m.group(1)] = _safe_text(raw, gen + "/" + sid)
    return specs


def _audit(gd: Path, gen: str) -> dict | None:
    path = gd / "audit.json"
    if not path.exists():
        return None
    if path.is_symlink():
        raise ValueError("symlink in audit record: " + gen)
    data = json.loads(_safe_text(path.read_bytes(), gen + "/audit.json"))
    return {"summary": str(data.get("summary", "")), "findings": [
        {k: str(f.get(k, "")) for k in ("id", "severity", "title", "detail", "status", "case")} for f in data.get("findings", [])]}


def _checks(results: dict) -> dict:
    """{(case, arm): {check: bool}} from the recorded results (data only; nothing is re-run)."""
    out = {}
    for row in results.get("cases", []):
        m = re.fullmatch(r"S-[a-z_]+-([0-9]{2})", str(row.get("scenario_id", "")))
        if m and row.get("arm") in ("baseline", "candidate"):
            out[("S" + m.group(1), row["arm"])] = {str(k): v is True for k, v in row.get("checks", {}).items()}
    return out


def _preview_wrapper(arm_html: str, label: str) -> str:
    """Our own page (so the CSP is ours) holding the arm page in a sandboxed srcdoc iframe; it inherits this CSP, so it has no network."""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="' +
            _e(PREVIEW_CSP) + '"><title>' + _e(label) + '</title><style>html,body,iframe{margin:0;width:100%;height:100%;border:0}</style></head><body>'
            '<iframe sandbox="allow-scripts" title="' + _e(label) + '" srcdoc="' + _e(arm_html) + '"></iframe></body></html>\n')


def collect(root: str | Path) -> list[dict]:
    """Collect verified arm files. Entire bundle fails closed on an invalid digest.

    Only names listed in ARMS.json can be inspected; the hidden-test and oracle
    trees are intentionally never enumerated. No worker-supplied paths are used.
    """
    root = Path(root).resolve()
    generations = []
    for gd in sorted(root.iterdir()):
        if not gd.is_dir() or not GEN.fullmatch(gd.name):
            continue
        gen = gd.name
        arms, results = _records(root, gen)
        directory = gd / "arm-sources"
        if directory.is_symlink() or not directory.is_dir():
            continue
        cases: dict[str, dict] = {}
        for fname, expected in sorted(arms.get("files", {}).items()):
            m = ARM.fullmatch(fname)
            if not m or not HASH.fullmatch(str(expected)):
                raise ValueError("invalid sealed artifact entry: " + gen)
            path = directory / fname
            if path.is_symlink() or not path.is_file():
                raise ValueError("missing or unsafe sealed source: " + gen + "/" + fname)
            raw = path.read_bytes()
            if _sha(raw) != expected:
                raise ValueError("sealed source digest mismatch: " + gen + "/" + fname)
            case, arm, name = m.group("case", "arm", "name")
            cases.setdefault(case, {"baseline": {}, "candidate": {}})[arm][name] = _safe_text(raw, gen + "/" + fname)
        # Only scored outcomes are reported, and only as historical records.
        scored = {}
        for row in results.get("cases", []):
            if row.get("arm") not in ("baseline", "candidate"):
                continue
            # Scenario ids are not treated as paths.
            sid = str(row.get("scenario_id", ""))
            scored[(sid, row["arm"])] = {
                "passed": sum(v is True for v in row.get("checks", {}).values()),
                "total": len(row.get("checks", {})),
            }
        q = quality.effective(root, gen)
        if q["status"] in ("disputed", "unverifiable"):
            note = "Evidence " + q["status"] + ": recorded scores must not be treated as validated gains."
        else:
            note = "Evidence " + q["status"] + ": historical results are not proof of general improvement."
        generations.append({"id": gen, "cases": cases, "scored": scored, "quality": q["status"], "note": note,
                            "ui": _ui_evidence(gd, gen), "specs": _frozen_specs(gd, gen), "audit": _audit(gd, gen), "checks": _checks(results),
                            "verdict": results.get("result", {}).get("verdict"), "classification": results.get("result", {}).get("note", "")})
    return generations


def _shot_name(gen: str, case: str, arm: str, view: str) -> str:
    return "shot-" + gen + "-" + case + "-" + arm + "-" + view + ".png"


def _preview_name(gen: str, case: str, arm: str) -> str:
    return "preview-" + gen + "-" + case + "-" + arm + ".html"


def _evidence_sections(gen: dict, case: str, previews: bool) -> str:
    """Frozen scenario, screenshots, functional checks and optional live preview for one paired scenario. Data only."""
    parts = []
    if case in gen.get("specs", {}):
        parts.append('<section><h2>Frozen scenario</h2><p class="muted">Text frozen before any arm was written; hash-checked against the freeze.</p>'
                     '<details><summary>Scenario specification</summary><pre><code>' + _e(gen["specs"][case]) + '</code></pre></details></section>')
    shots = gen.get("ui", {})
    if any((case, a) in shots for a in ("baseline", "candidate")):
        cols = []
        for arm in ("baseline", "candidate"):
            figs = "".join('<figure><img src="' + _e(_shot_name(gen["id"], case, arm, v)) + '" alt="' + _e(arm + " " + v + " screenshot") + '" width="320">'
                           '<figcaption>' + _e(v) + '</figcaption></figure>' for v in sorted(shots.get((case, arm), {})))
            cols.append('<article><h3>' + arm.title() + ' UI screenshots</h3><div class="shots">' + (figs or "None recorded") + '</div></article>')
        parts.append('<section><h2>Screenshots from the frozen evaluator run</h2><p class="muted">Taken by the evaluator, sealed with SHA-256 digests.</p>'
                     '<div class="pair">' + "".join(cols) + '</div></section>')
    checks = gen.get("checks", {})
    if (case, "baseline") in checks or (case, "candidate") in checks:
        names = sorted(set(checks.get((case, "baseline"), {})) | set(checks.get((case, "candidate"), {})))
        def cell(arm: str, n: str) -> str:
            v = checks.get((case, arm), {}).get(n)
            return '<td class="pass">pass</td>' if v else ('<td class="fail">fail</td>' if v is False else '<td>n/a</td>')
        rows = "".join('<tr><td><code>' + _e(n) + '</code></td>' + cell("baseline", n) + cell("candidate", n) + '</tr>' for n in names)
        parts.append('<section><h2>Functional checks</h2><p class="muted">Recorded browser-check outcomes for this scenario. Pass counts are not a quality or usability claim.</p>'
                     '<table><tr><th>Check</th><th>Baseline</th><th>Candidate</th></tr>' + rows + '</table></section>')
    if previews and "index.html" in gen["cases"][case]["baseline"] and "index.html" in gen["cases"][case]["candidate"]:
        frames = "".join('<article><h3>' + arm.title() + ' UI (live, sandboxed)</h3><iframe class="live" sandbox="allow-scripts" title="' + _e(arm + " UI") +
                         '" src="' + _e(_preview_name(gen["id"], case, arm)) + '"></iframe></article>' for arm in ("baseline", "candidate"))
        parts.append('<section><h2>Interactive preview</h2><p class="warn">The prototype runs inside a sandboxed frame with scripts only: no network, no forms, no storage, '
                     'no access to this page. Browser storage is unavailable there, so a prototype that needs it may not work; the screenshots above are the evaluator view.</p>'
                     '<div class="pair">' + frames + '</div></section>')
    return "".join(parts)


def _case_page(gen: dict, case: str, data: dict, source_href: str, previews: bool = False) -> str:
    files = sorted(set(data["baseline"]) | set(data["candidate"]))
    blocks = []
    for name in files:
        baseline = data["baseline"].get(name)
        candidate = data["candidate"].get(name)
        pair = []
        for arm, value in (("Baseline", baseline), ("Candidate", candidate)):
            pair.append('<article><h3>' + arm + '</h3><pre><code>' +
                        (_e(value) if value is not None else "Unavailable") + '</code></pre></article>')
        if baseline is not None and candidate is not None:
            diff = "".join(difflib.unified_diff(
                baseline.splitlines(keepends=True), candidate.splitlines(keepends=True),
                fromfile="baseline/" + name, tofile="candidate/" + name))
            lines = diff.splitlines()
            if len(lines) > MAX_DIFF_LINES:
                diff = "\n".join(lines[:MAX_DIFF_LINES]) + "\n[diff truncated]\n"
        else:
            diff = "No matched file in both arms; file presence differs."
        blocks.append('<section><h2>' + _e(name) + '</h2><div class="pair">' +
                      "".join(pair) + '</div><details><summary>Actual source diff</summary><pre><code>' +
                      _e(diff or "Identical source") + '</code></pre></details></section>')
    body = ('<nav><a href="index.html">All generations</a> ' +
            '<a href="' + _e(source_href) + '">Generation overview</a></nav>'
            '<p class="warn">' + _e(gen["note"]) + '</p>'
            '<p>Baseline and candidate are independent arm outputs for one frozen scenario. '
            'A change between generations may involve different tasks; do not interpret it as a linear project revision.</p>'
            + _evidence_sections(gen, case, previews) + "".join(blocks))
    return _page(gen["id"] + " / " + case, body, img=bool(gen.get("ui")), frames=previews)


def render(root: str | Path, out: str | Path, *, live_preview: bool = False) -> dict:
    """Write a new, local-only static viewer. Existing output is never replaced."""
    root, out = Path(root).resolve(), Path(out).resolve()
    if root == out or root in out.parents or out in root.parents:
        raise ValueError("viewer output must be separate from the source records")
    if out.exists():
        raise FileExistsError("viewer output already exists")
    gens = collect(root)  # validate all source before publishing any output
    if not gens:
        raise ValueError("no recorded arm artifacts found")
    # A tree outside the source is created only after all source digests and scans pass.
    out.mkdir(parents=True, mode=0o700)
    out.chmod(0o700)
    try:
        links = []
        for g in gens:
            overview = []
            for case, data in sorted(g["cases"].items()):
                page = g["id"] + "-" + case + ".html"
                _write_private(out / page, _case_page(g, case, data, g["id"] + ".html", live_preview))
                for arm in ("baseline", "candidate"):
                    for view, raw in sorted(g["ui"].get((case, arm), {}).items()):
                        shot = out / _shot_name(g["id"], case, arm, view)
                        shot.write_bytes(raw)
                        shot.chmod(0o600)
                    if live_preview and "index.html" in data[arm]:
                        _write_private(out / _preview_name(g["id"], case, arm), _preview_wrapper(data[arm]["index.html"], g["id"] + " " + case + " " + arm))
                overview.append('<li><a href="' + _e(page) + '">' + _e(case) +
                                '</a> — ' + _e(len(data["baseline"])) + ' baseline file(s), ' +
                                _e(len(data["candidate"])) + ' candidate file(s)</li>')
            page = g["id"] + ".html"
            extra = ""
            if g.get("verdict"):
                extra += '<section><h2>Evidence verdict</h2><p><strong>' + _e(g["verdict"]) + '</strong></p><p class="muted">' + _e(g.get("classification", "")) + '</p></section>'
            if g.get("audit"):
                rows = "".join('<tr><td>' + _e(f["id"]) + '</td><td>' + _e(f["severity"]) + '</td><td>' + _e(f["case"]) + '</td><td>' + _e(f["title"]) + '</td><td>' + _e(f["detail"]) +
                               '</td><td>' + _e(f["status"]) + '</td></tr>' for f in g["audit"]["findings"])
                extra += ('<section><h2>Audit findings</h2><p>' + _e(g["audit"]["summary"]) + '</p><table><tr><th>ID</th><th>Severity</th><th>Scenario</th><th>Finding</th>'
                          '<th>Detail</th><th>Status</th></tr>' + rows + '</table></section>')
            _write_private(out / page, _page("Artifact Evolution / " + g["id"],
                '<nav><a href="index.html">All generations</a></nav><p class="warn">' +
                _e(g["note"]) + '</p><ul>' + "".join(overview) + '</ul>' + extra))
            links.append('<li><a href="' + _e(page) + '">' + _e(g["id"]) +
                         '</a> — ' + _e(len(g["cases"])) + ' paired scenario(s); ' +
                         'quality ' + _e(g["quality"]) + '</li>')
        _write_private(out / "index.html", _page("Artifact Evolution — actual worker output",
            '<p>Browse sealed implementation and verification files. Source is displayed only in this '
            'explicitly requested, local bundle; the default dashboard publisher remains unchanged.</p>'
            '<p class="warn">Generations can have different scenarios. This is an evolution of '
            'experimental outputs, not proof that a single application was incrementally upgraded.</p>'
            '<ol>' + "".join(links) + '</ol>'))
        return {"generations": len(gens), "scenarios": sum(len(g["cases"]) for g in gens),
                "pages": len(list(out.glob("*.html"))), "output": str(out)}
    except Exception:
        import shutil
        shutil.rmtree(out, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Build a LOCAL-only read-only viewer of sealed artifact evolution")
    p.add_argument("--evolution", required=True, help="path to immutable evolution directory")
    p.add_argument("--out", required=True, help="new, separate output directory (never auto published)")
    p.add_argument("--live-preview", action="store_true", help="also write sandboxed, no-network interactive previews of each arm index.html")
    a = p.parse_args(argv)
    print(json.dumps(render(a.evolution, a.out, live_preview=a.live_preview), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
