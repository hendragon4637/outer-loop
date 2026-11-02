#!/usr/bin/env python3
"""Static validation of the Principal Expertise Seed Pack v0.1 and (optionally) registration in FIES.

Checks only what a file check can prove: manifest shape, every profile file present and hashed, required sections
present, Principal Core referenced, all statuses still "proposed", deployment_state "design only", no credential-like
strings. It proves NOTHING about whether any proposed tool or MCP server works -- that is the connection test plan.

  validate_pack.py                                  # validate, print report, exit 1 on errors
  validate_pack.py --publish --base-dir <home>      # also publish factory-principal-profiles@0.1 + event
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
REPO = next(p for p in Path(__file__).resolve().parents if (p / "outer_loop" / "intelligence" / "store.py").exists())
REQUIRED_SECTIONS = [
    "Mission and scope", "Startup checklist", "Proposed dependency and tool inventory", "MCP and connector plan",
    "Required skill pack", "Domain procedure", "Output contract", "Quality, benchmark and FIES seeds",
    "Delegation and reviewer roles", "Approval and safety", "Connection test plan",
    "Primary resources for implementation review", "Profile-specific system instruction",
]
PHASES = {"pilot-first", "starter"}
# high-precision patterns only: the pack legitimately discusses "secrets" and "tokens" in prose
CREDENTIAL = re.compile(r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}"
                        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[A-Za-z0-9-]{10,}")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def validate(pack: Path = PACK) -> tuple[list[str], list[dict], dict]:
    errors: list[str] = []
    mf = pack / "manifest.json"
    if not mf.exists():
        return ["manifest.json missing"], [], {}
    m = json.loads(mf.read_text(encoding="utf-8"))
    if m.get("version") != "0.1":
        errors.append(f"manifest version {m.get('version')!r} != '0.1'")
    if m.get("deployment_state") != "design only":
        errors.append(f"deployment_state {m.get('deployment_state')!r} != 'design only'")
    core = pack / m.get("baseline", "")
    if not core.is_file():
        errors.append(f"baseline {m.get('baseline')!r} missing")
    for name in ("README.md", "ARCHITECTURE_AND_RESEARCH.md", "VALIDATION_CHECKLIST.md"):
        if not (pack / name).is_file():
            errors.append(f"{name} missing")

    profiles = m.get("profiles", [])
    if len(profiles) != 12:
        errors.append(f"expected 12 profiles, manifest lists {len(profiles)}")
    ids = [p.get("id") for p in profiles]
    if len(set(ids)) != len(ids):
        errors.append("duplicate profile ids")

    records: list[dict] = []
    for p in profiles:
        pid = p.get("id", "?")
        f = pack / p.get("file", "")
        if p.get("status") != "proposed":
            errors.append(f"{pid}: status {p.get('status')!r} != 'proposed' (nothing is ratified in v0.1)")
        if p.get("phase") not in PHASES:
            errors.append(f"{pid}: phase {p.get('phase')!r} not in {sorted(PHASES)}")
        if not f.is_file():
            errors.append(f"{pid}: file {p.get('file')!r} missing")
            continue
        if f.stem != pid:
            errors.append(f"{pid}: file name {f.name} does not match id")
        raw = f.read_bytes()
        text = raw.decode("utf-8")
        headings = {re.sub(r"^#+\s*", "", l).strip() for l in text.splitlines() if l.startswith("#")}
        missing = [s for s in REQUIRED_SECTIONS if not any(h.startswith(s) for h in headings)]
        if missing:
            errors.append(f"{pid}: missing sections {missing}")
        if "Principal Core" not in text and "PRINCIPAL_CORE" not in text:
            errors.append(f"{pid}: does not reference the Principal Core")
        for n, line in enumerate(text.splitlines(), 1):
            if CREDENTIAL.search(line):
                errors.append(f"{pid}:{n}: credential-like string")
        records.append({
            "case_id": pid, "source": {"type": "authored_pack", "pack": "principal-expertise-seed-pack", "version": "0.1"},
            "inputs": {"name": p.get("name"), "file": p.get("file"), "phase": p.get("phase"), "status": p.get("status"),
                       "sha256": sha(raw), "bytes": len(raw), "sections_found": len(REQUIRED_SECTIONS) - len(missing),
                       "sections_required": len(REQUIRED_SECTIONS)}})
    if core.is_file():
        for n, line in enumerate(core.read_text(encoding="utf-8").splitlines(), 1):
            if CREDENTIAL.search(line):
                errors.append(f"PRINCIPAL_CORE:{n}: credential-like string")
    meta = {"manifest_sha256": sha(mf.read_bytes()), "core_sha256": sha(core.read_bytes()) if core.is_file() else None}
    return errors, records, meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", default=str(PACK))
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--base-dir")
    args = ap.parse_args()
    errors, records, meta = validate(Path(args.pack))
    for e in errors:
        print("ERROR", e)
    print(f"{len(records)} profiles checked, {len(errors)} errors")
    if errors:
        return 1
    if args.publish:
        spec = importlib.util.spec_from_file_location("fies_store_pp", REPO / "outer_loop" / "intelligence" / "store.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        st = mod.FIESStore(args.base_dir)
        ds = st.publish_dataset("factory-principal-profiles", "0.1",
                                "Principal Expertise Seed Pack v0.1: 12 proposed domain profiles (design only, static-validated).",
                                records, manifest={**meta, "deployment_state": "design only",
                                                   "validation": "static only; no tool or MCP connectivity proven"})
        st.record_event("principal_pack.registered", {"dataset": "factory-principal-profiles@0.1", "sha256": ds["content_sha256"],
                        "profiles": len(records), "validation": "static", "recorded_by": "claude-ai-proxy"},
                        project_id="factory-self-improvement", run_id="principal-pack-2026-11-02")
        print("published factory-principal-profiles@0.1 sha256=" + ds["content_sha256"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
