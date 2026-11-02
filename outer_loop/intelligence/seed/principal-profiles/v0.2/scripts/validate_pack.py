#!/usr/bin/env python3
"""Static validation of the Principal "existing tools" pack v0.2 and (optionally) registration in FIES.

Proves only what a file check can: every file matches MANIFEST.json, 12 profiles are indexed and well-formed, every tool a
profile names is in SOURCE_REGISTRY.json with the same URL and a matching appears_in, no invented-tool names, no credentials.
It does NOT prove any listed tool or MCP server is installed, current, licensed or works -- the pack itself says so.

  validate_pack.py                                  # validate; exit 1 on errors (warnings do not fail)
  validate_pack.py --publish --base-dir <home>      # also publish factory-principal-profiles@0.2,
                                                    # factory-principal-tool-sources@0.1 and register events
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
SECTIONS = ["Expertise and boundaries", "Existing skillsets", "Existing tools", "MCP selection",
            "Recommended domain operating sequence", "Expected deliverables", "Acceptance / evaluation",
            "Mandatory human approval", "Exact setup checklist", "Shared references"]
MATURITY = {"pilot", "starter"}
# names the rejected v0.1 pack introduced as if they were real; v0.2 must not contain them
INVENTED = re.compile(r"factory-bridge|factory-provisioner|codebase-inventory|adr-and-threat-model|contract-first-api-design"
                      r"|red-green-refactor|structured-code-review|dependency-license-audit", re.I)
CREDENTIAL = re.compile(r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}"
                        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[A-Za-z0-9-]{10,}")
ROW = re.compile(r"\[(.+?)\]\((.+?)\)")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def validate(pack: Path = PACK) -> tuple[list[str], list[str], list[dict], list[dict], dict]:
    errors: list[str] = []
    warns: list[str] = []
    need = ("MANIFEST.json", "PROFILE_INDEX.json", "SOURCE_REGISTRY.json", "PRINCIPAL_CORE.md")
    for n in need:
        if not (pack / n).is_file():
            return [f"{n} missing"], warns, [], [], {}
    manifest = json.loads((pack / "MANIFEST.json").read_text(encoding="utf-8"))
    index = json.loads((pack / "PROFILE_INDEX.json").read_text(encoding="utf-8"))
    registry = json.loads((pack / "SOURCE_REGISTRY.json").read_text(encoding="utf-8"))["sources"]

    if manifest.get("version") != "0.2":
        errors.append(f"MANIFEST version {manifest.get('version')!r} != '0.2'")
    listed = manifest.get("files", {})
    for rel, want in listed.items():
        f = pack / rel
        if not f.is_file():
            errors.append(f"{rel}: listed in MANIFEST but missing")
        elif sha(f.read_bytes()) != want:
            errors.append(f"{rel}: sha256 differs from MANIFEST")
    # MANIFEST cannot list itself; scripts/ is ours; dot-dirs are tool caches (.ruff_cache etc.)
    on_disk = {p.relative_to(pack).as_posix() for p in pack.rglob("*")
               if p.is_file() and not any(x == "scripts" or x == "__pycache__" or x.startswith(".") for x in p.relative_to(pack).parts)}
    for rel in sorted(on_disk - set(listed) - {"MANIFEST.json"}):
        errors.append(f"{rel}: on disk but not in MANIFEST")

    if len(index) != 12:
        errors.append(f"expected 12 profiles in PROFILE_INDEX, found {len(index)}")
    if sum(e.get("maturity") == "pilot" for e in index) != 4:
        errors.append("expected exactly 4 pilot profiles")

    profiles: list[dict] = []
    referenced: set[str] = set()
    for e in index:
        rel = e.get("file", "")
        stem = Path(rel).stem
        if e.get("maturity") not in MATURITY:
            errors.append(f"{stem}: maturity {e.get('maturity')!r} not in {sorted(MATURITY)}")
        f = pack / rel
        if not f.is_file():
            errors.append(f"{stem}: file {rel!r} missing")
            continue
        text = f.read_text(encoding="utf-8")
        heads = [l[3:].strip() for l in text.splitlines() if l.startswith("## ")]
        missing = [s for s in SECTIONS if not any(h.startswith(s) for h in heads)]
        if missing:
            errors.append(f"{stem}: missing sections {missing}")
        if "not installed" not in text.lower():
            errors.append(f"{stem}: does not state 'not installed'")
        if "PRINCIPAL_CORE.md" not in text:
            errors.append(f"{stem}: does not link PRINCIPAL_CORE.md")
        tools: list[dict] = []
        if "## Existing tools" in text:
            sec = text.split("## Existing tools", 1)[1].split("\n## ", 1)[0]
            for line in sec.splitlines():
                if not line.startswith("|") or line.startswith("|---") or line.startswith("| Tool"):
                    continue
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                m = ROW.match(cells[0])
                if not m:
                    errors.append(f"{stem}: unparsable tool row {cells[0]!r}")
                    continue
                name, url = m.groups()
                reg = registry.get(name)
                if reg is None:
                    errors.append(f"{stem}: tool {name!r} not in SOURCE_REGISTRY")
                    continue
                referenced.add(name)
                if reg["url"] != url:
                    errors.append(f"{stem}: tool {name!r} url differs from registry")
                if stem not in reg["appears_in"]:
                    errors.append(f"{stem}: registry appears_in lacks {name!r}")
                if reg["status"] != cells[-1]:
                    warns.append(f"{stem}: {name!r} claim {cells[-1]!r} != registry {reg['status']!r} (wording)")
                tools.append({"name": name, "url": url, "claim": cells[-1]})
        for n, line in enumerate(text.splitlines(), 1):
            if INVENTED.search(line):
                errors.append(f"{stem}:{n}: invented-tool name from rejected v0.1")
            if CREDENTIAL.search(line):
                errors.append(f"{stem}:{n}: credential-like string")
        profiles.append({"case_id": stem, "source": {"type": "authored_pack", "pack": "principal-existing-tools", "version": "0.2"},
                         "inputs": {"name": e.get("name"), "file": rel, "maturity": e.get("maturity"), "sha256": sha(f.read_bytes()),
                                    "tools": tools, "sections_found": len(SECTIONS) - len(missing), "sections_required": len(SECTIONS)}})

    for rel in ("PRINCIPAL_CORE.md", "INSTALLATION_AND_SECURITY.md", "README.md", "RESEARCH_METHOD_AND_GAPS.md"):
        f = pack / rel
        if f.is_file():
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if INVENTED.search(line):
                    errors.append(f"{rel}:{n}: invented-tool name from rejected v0.1")
                if CREDENTIAL.search(line):
                    errors.append(f"{rel}:{n}: credential-like string")

    stems = {Path(e.get("file", "")).stem for e in index}
    sources: list[dict] = []
    for name, reg in registry.items():
        for a in reg["appears_in"]:
            if a != "shared" and a not in stems:
                errors.append(f"registry {name!r}: appears_in unknown profile {a!r}")
        if name not in referenced and "shared" not in reg["appears_in"]:
            warns.append(f"registry {name!r} is not named in any profile table")
        sources.append({"case_id": re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-"),
                        "source": {"type": "registry_entry", "pack": "principal-existing-tools", "version": "0.2"},
                        "inputs": {"name": name, "url": reg["url"], "status": reg["status"], "appears_in": reg["appears_in"]}})
    if len({s["case_id"] for s in sources}) != len(sources):
        errors.append("registry names collide after id normalisation")
    meta = {"manifest_sha256": sha((pack / "MANIFEST.json").read_bytes()), "core_sha256": sha((pack / "PRINCIPAL_CORE.md").read_bytes())}
    return errors, warns, profiles, sources, meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", default=str(PACK))
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--base-dir")
    args = ap.parse_args()
    errors, warns, profiles, sources, meta = validate(Path(args.pack))
    for w in warns:
        print("WARN ", w)
    for e in errors:
        print("ERROR", e)
    print(f"{len(profiles)} profiles, {len(sources)} registry sources, {len(warns)} warnings, {len(errors)} errors")
    if errors:
        return 1
    if args.publish:
        spec = importlib.util.spec_from_file_location("fies_store_pp", REPO / "outer_loop" / "intelligence" / "store.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        st = mod.FIESStore(args.base_dir)
        note = {"validation": "static only; no tool installed or connection-tested", **meta}
        d1 = st.publish_dataset("factory-principal-profiles", "0.2",
                                "Principal existing-tools pack v0.2: 12 profiles with their named existing tools (static-validated).",
                                profiles, manifest=note)
        d2 = st.publish_dataset("factory-principal-tool-sources", "0.1",
                                "Source registry of the Principal existing-tools pack v0.2: name, url, integration claim.",
                                sources, manifest=note)
        ref = dict(project_id="factory-self-improvement", run_id="principal-pack-v0.2-2026-11-02")
        st.record_event("principal_pack.registered", {"datasets": ["factory-principal-profiles@0.2", "factory-principal-tool-sources@0.1"],
                        "sha256": [d1["content_sha256"], d2["content_sha256"]], "profiles": len(profiles), "sources": len(sources),
                        "recorded_by": "claude-ai-proxy"}, **ref)
        st.record_event("principal_pack.superseded", {"dataset": "factory-principal-profiles@0.1", "by": "factory-principal-profiles@0.2",
                        "reason": "v0.1 proposed custom factory-bridge/factory-provisioner MCPs and 7 skill titles that do not exist; "
                                  "owner directed: never invent skills or tools. Dataset kept (immutable), not to be used.",
                        "recorded_by": "claude-ai-proxy per owner instruction 2026-11-02 15:28"}, **ref)
        print("published factory-principal-profiles@0.2 sha256=" + d1["content_sha256"])
        print("published factory-principal-tool-sources@0.1 sha256=" + d2["content_sha256"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
