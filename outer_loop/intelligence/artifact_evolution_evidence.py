"""Build a private, offline evidence bundle from existing artifact history.

The importer is deliberately read-only.  It verifies allow-listed source files,
never executes an artifact, never writes FIES, and creates a new owner-private
directory rather than modifying a source tree.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import principal_artifact_evolution as sealed

SCHEMA = "outer-loop.artifact-evolution-evidence/1"
HASH = re.compile(r"^[0-9a-f]{64}$")
GIT_SHA = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")  # SHA-1 or SHA-256 object format
PNG = b"\x89PNG\r\n\x1a\n"
MAX_JSON = 2_000_000
MAX_IMAGE = 8_000_000


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _inside(root: Path, rel: str) -> Path:
    """Resolve an untrusted relative manifest path without following symlinks."""
    if not rel or "\\" in rel:
        raise ValueError("invalid relative path")
    candidate = Path(rel)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("path traversal in evidence manifest")
    current = root
    for part in candidate.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("symlink in evidence path: " + rel)
    resolved = current.resolve(strict=True)
    if not resolved.is_file() or root.resolve() not in resolved.parents:
        raise ValueError("evidence path escaped source root")
    return resolved


def _json(path: Path) -> Any:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_JSON:
        raise ValueError("unsafe JSON source: " + str(path))
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("malformed JSON source: " + str(path)) from exc


def _git_head(root: Path) -> str | None:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    try:
        top = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            check=True, capture_output=True, text=True, timeout=10, env=env,
        ).stdout.strip()
        # Only a repository rooted exactly at the source: never adopt a parent repository's commit.
        if not top or Path(top).resolve() != root.resolve():
            return None
        value = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True, timeout=10, env=env,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return value if GIT_SHA.fullmatch(value) else None


def import_project(root: Path) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    """Import a PrivasiSiap-style hash manifest as a real single snapshot."""
    if root.is_symlink():
        raise ValueError("project source root must not be a symlink")
    root = root.resolve(strict=True)
    manifest_path = _inside(root, "evidence-report/manifest.json")
    manifest = _json(manifest_path)
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("project evidence manifest has no entries")
    verified: list[dict[str, Any]] = []
    images: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError("invalid project evidence entry")
        rel, expected = row.get("path"), row.get("sha256")
        if not isinstance(rel, str) or rel in seen or not isinstance(expected, str) or not HASH.fullmatch(expected):
            raise ValueError("invalid project evidence entry")
        seen.add(rel)
        path = _inside(root, rel)
        raw = path.read_bytes()
        if _sha(raw) != expected or row.get("bytes") != len(raw):
            raise ValueError("project evidence digest or size mismatch: " + rel)
        verified.append({"path": rel, "sha256": expected, "bytes": len(raw), "exit_code": row.get("exit_code")})
        if rel.endswith("/app-intake-1280.png"):
            if len(raw) > MAX_IMAGE or not raw.startswith(PNG):
                raise ValueError("invalid project screenshot")
            images.append(("project-current.png", raw))
    if not images:
        raise ValueError("project manifest has no selected screenshot")
    return ({
        "id": "project-privasisiap",
        "kind": "real-project",
        "title": "PrivasiSiap PDP readiness toolkit",
        "source_revision": _git_head(root),
        "snapshot": {"label": "current", "artifacts": verified},
        "comparison": None,
        "outcome": "VERIFIED_SINGLE_SNAPSHOT",
        "gaps": ["NO_BASELINE_SCREENSHOT", "NO_INDEPENDENT_PROJECT_REVIEW"],
    }, images)


def import_research(root: Path) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    """Reuse the existing strict sealed-history collector."""
    if root.is_symlink():
        raise ValueError("research source root must not be a symlink")
    root = root.resolve(strict=True)
    generations = sealed.collect(root)
    paired = []
    fies_records = []
    decisions = []
    for generation in generations:
        gd = root / generation["id"]
        fies_path = gd / "fies.json"
        if fies_path.exists():
            record = _json(fies_path)
            if not isinstance(record, dict):
                raise ValueError("invalid sealed FIES record")
            fies_records.append({
                "generation": generation["id"],
                "experiment_id": str(record.get("experiment_id", "")),
                "status": str(record.get("fies_status", "")),
                "record_sha256": _sha(fies_path.read_bytes()),
            })
        decision_path = gd / "decision.json"
        if decision_path.exists():
            record = _json(decision_path)
            if not isinstance(record, dict):
                raise ValueError("invalid sealed decision record")
            decision = record.get("decision", {})
            signals = record.get("signals", {})
            decisions.append({
                "generation": generation["id"],
                "action": str(decision.get("action", "")) if isinstance(decision, dict) else "",
                "verdict": str(signals.get("verdict", "")) if isinstance(signals, dict) else "",
                "independent": signals.get("independent") if isinstance(signals, dict) else None,
                "record_sha256": _sha(decision_path.read_bytes()),
            })
        for case, arms in sorted(generation["cases"].items()):
            if arms["baseline"] and arms["candidate"]:
                paired.append({
                    "generation": generation["id"], "case": case,
                    "baseline_files": sorted(arms["baseline"]),
                    "candidate_files": sorted(arms["candidate"]),
                    "quality": generation["quality"],
                    "verdict": generation.get("verdict"),
                    "note": generation["note"],
                })
    if not paired:
        raise ValueError("sealed research source has no genuine pair")
    return ({
        "id": "sealed-principal-research", "kind": "sealed-research",
        "title": "Principal artifact evolution research", "pairs": paired,
        "fies_records": fies_records, "promotion_decisions": decisions,
        "outcome": "HISTORICAL_EVIDENCE_ONLY",
        "gaps": ["NOT_PROOF_OF_GENERAL_IMPROVEMENT", "SAME_SYSTEM_REVIEW_IS_NOT_INDEPENDENT"],
    }, [])


def import_experiment(path: Path) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    if path.is_symlink():
        raise ValueError("experiment source must not be a symlink")
    data = _json(path.resolve(strict=True))
    required = {"experiment_id", "baseline", "candidate", "threshold", "decision"}
    if not isinstance(data, dict) or not required <= data.keys():
        raise ValueError("experiment record is missing required fields")
    if any(isinstance(data[k], bool) for k in ("baseline", "candidate", "threshold")):
        raise ValueError("experiment scores must be finite numbers")
    try:
        baseline = float(data["baseline"])
        candidate = float(data["candidate"])
        threshold = float(data["threshold"])
    except (TypeError, ValueError) as exc:
        raise ValueError("experiment scores must be finite numbers") from exc
    # NaN compares false with everything, which would otherwise yield ACCEPTED.
    if not all(math.isfinite(v) for v in (baseline, candidate, threshold)):
        raise ValueError("experiment scores must be finite numbers")
    delta = round(candidate - baseline, 12)
    decision = "REJECTED" if delta < threshold else "ACCEPTED"
    if decision != data["decision"]:
        raise ValueError("experiment decision is inconsistent with scores")
    return ({
        "id": str(data["experiment_id"]), "kind": "experiment",
        "title": str(data.get("title", data["experiment_id"])),
        "baseline": baseline, "candidate": candidate, "delta": delta,
        "threshold": threshold, "outcome": decision,
        "gaps": list(data.get("gaps", [])),
    }, [])


def collect(specs: list[str]) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    cases, assets = [], []
    for spec in specs:
        try:
            kind, raw = spec.split("=", 1)
        except ValueError as exc:
            raise ValueError("source must be KIND=PATH") from exc
        path = Path(raw)
        if kind == "project":
            case, found = import_project(path)
        elif kind == "research":
            case, found = import_research(path)
        elif kind == "experiment":
            case, found = import_experiment(path)
        else:
            raise ValueError("unsupported source kind: " + kind)
        cases.append(case)
        assets.extend(found)
    return {"schema": SCHEMA, "read_only": True, "cases": cases}, assets


def _page(model: dict[str, Any]) -> str:
    cards = []
    for case in model["cases"]:
        details = html.escape(json.dumps(case, indent=2, sort_keys=True), quote=True)
        image = '<img src="project-current.png" alt="Verified current project screenshot">' if case["id"] == "project-privasisiap" else ""
        if case["id"] == "sealed-principal-research":
            image = '<p><a href="sealed-research/index.html">Inspect the verified sealed artifact pairs</a></p>'
        gaps = "".join("<li>" + html.escape(str(x), quote=True) + "</li>" for x in case.get("gaps", []))
        cards.append("<article><h2>" + html.escape(case["title"], quote=True) + "</h2>" + image +
                     "<p><strong>Outcome:</strong> " + html.escape(case["outcome"], quote=True) +
                     "</p><h3>Known gaps</h3><ul>" + gaps + "</ul><details><summary>Verified record</summary><pre>" + details + "</pre></details></article>")
    return """<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>
<meta http-equiv=Content-Security-Policy content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Artifact Evolution Evidence Bundle</title><style>body{font:15px/1.5 system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem;background:#111827;color:#e5e7eb}article{border:1px solid #475569;border-radius:10px;padding:1rem;margin:1rem 0}img{max-width:100%;border:1px solid #64748b}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#020617;padding:1rem}.warn{border-left:4px solid #f59e0b;padding:.8rem}</style></head><body>
<h1>Artifact Evolution Evidence Bundle</h1><p class=warn>Read-only historical evidence. No artifact is executed. Missing evidence remains explicit. This is not an independent review and not proof of general improvement.</p>""" + "".join(cards) + "</body></html>\n"


def render(specs: list[str], output: Path) -> dict[str, Any]:
    model, assets = collect(specs)
    output = output.absolute()
    if output.exists():
        raise FileExistsError(output)
    if output.parent.is_symlink() or not output.parent.is_dir():
        raise ValueError("output parent must be an existing real directory")
    output.mkdir(mode=0o700, parents=False)
    try:
        for spec in specs:
            kind, raw = spec.split("=", 1)
            if kind == "research":
                sealed.render(raw, output / "sealed-research", live_preview=False)
        for name, raw in assets:
            path = output / name
            path.write_bytes(raw)
            path.chmod(0o600)
        data = json.dumps(model, indent=2, sort_keys=True) + "\n"
        for name, raw in (("evidence.json", data.encode()), ("index.html", _page(model).encode())):
            path = output / name
            path.write_bytes(raw)
            path.chmod(0o600)
        manifest = {
            str(p.relative_to(output)): _sha(p.read_bytes())
            for p in sorted(output.rglob("*")) if p.is_file()
        }
        path = output / "SHA256SUMS.json"
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        path.chmod(0o600)
        return {"cases": len(model["cases"]), "output": str(output), "manifest_sha256": _sha(path.read_bytes())}
    except Exception:
        shutil.rmtree(output, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a private read-only artifact evolution evidence bundle")
    parser.add_argument("--source", action="append", required=True, metavar="KIND=PATH")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run:
        model, _ = collect(args.source)
        print(json.dumps({"valid": True, "cases": len(model["cases"]), "schema": SCHEMA}, sort_keys=True))
        return 0
    if args.output is None:
        parser.error("--output is required unless --dry-run is used")
    print(json.dumps(render(args.source, args.output), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
