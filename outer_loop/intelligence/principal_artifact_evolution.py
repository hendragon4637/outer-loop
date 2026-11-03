"""Offline, read-only viewer of the *actual* sealed worker artifacts.

This tool deliberately does NOT feed source files to the public/static dashboard
publisher. It creates an opt-in, local artifact review bundle in a new directory.
It never executes generated source, hidden tests, or model code.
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
)


def _e(x: object) -> str:
    return html.escape(str(x), quote=True)


def _page(title: str, body: str) -> str:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; '
        'style-src &#39;unsafe-inline&#39;; base-uri &#39;none&#39;; form-action &#39;none&#39;">'
        '<title>' + _e(title) + '</title><style>' + CSS + '</style></head><body>'
        '<header><h1>' + _e(title) + '</h1><p class="muted">Read-only local evidence; '
        'no generated code is executed. This is not a claim of independent validation.</p></header>'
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
        generations.append({"id": gen, "cases": cases, "scored": scored, "quality": q["status"], "note": note})
    return generations


def _case_page(gen: dict, case: str, data: dict, source_href: str) -> str:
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
            + "".join(blocks))
    return _page(gen["id"] + " / " + case, body)


def render(root: str | Path, out: str | Path) -> dict:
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
                _write_private(out / page, _case_page(g, case, data, g["id"] + ".html"))
                overview.append('<li><a href="' + _e(page) + '">' + _e(case) +
                                '</a> — ' + _e(len(data["baseline"])) + ' baseline file(s), ' +
                                _e(len(data["candidate"])) + ' candidate file(s)</li>')
            page = g["id"] + ".html"
            _write_private(out / page, _page("Artifact Evolution / " + g["id"],
                '<nav><a href="index.html">All generations</a></nav><p class="warn">' +
                _e(g["note"]) + '</p><ul>' + "".join(overview) + '</ul>'))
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
    a = p.parse_args(argv)
    print(json.dumps(render(a.evolution, a.out), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
