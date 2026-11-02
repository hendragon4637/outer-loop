#!/usr/bin/env python3
"""Static validation of the Claude Desktop Principal operating system pack v0.3 and (optionally) FIES registration.

Proves only what a file check can: every file matches MANIFEST.json, 12 domain playbooks have the required sections and say
"not installed", gates G0-G6 are present, URLs are https, no invented-tool names, no credentials. It does NOT prove any named
method, skill, plugin or MCP is installed or works anywhere -- the pack says so itself. Runs in the cloud sandbox or on the AI
device; it inspects nothing on the human device.

  validate_pack.py                                  # validate; exit 1 on errors (warnings do not fail)
  validate_pack.py --publish --base-dir <home>      # also publish factory-principal-profiles@0.3,
                                                    # factory-principal-tool-sources@0.2 and register events (AI device FIES)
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
SECTIONS = ["Workflow owner and decision rule", "Existing projects and official references", "Exactly when to invoke the methods/tools",
            "Placement, dependencies and connection plan", "Domain quality gates", "Principal operating lifecycle",
            "Principal startup checklist", "Failure / fallback plan"]
GATES = [f"G{i}" for i in range(7)]
ROOT_DOCS = ["README.md", "CLAUDE_DESKTOP_DEPLOYMENT.md", "PRINCIPAL_CORE_OPERATIONS.md", "METHOD_SELECTION_MATRIX.md",
             "SOURCES_AND_VERIFICATION.md", "VALIDATION_PLAN.md"]
# names the rejected v0.1 pack introduced as if they were real
INVENTED = re.compile(r"factory-bridge|factory-provisioner|codebase-inventory|adr-and-threat-model|contract-first-api-design"
                      r"|dependency-license-audit", re.I)
CREDENTIAL = re.compile(r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}"
                        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[A-Za-z0-9-]{10,}")
URL = re.compile(r"https?://[^\s)>\]]+")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def validate(pack: Path = PACK) -> tuple[list[str], list[str], list[dict], list[dict], dict]:
    errors: list[str] = []
    warns: list[str] = []
    mf = pack / "MANIFEST.json"
    if not mf.is_file():
        return ["MANIFEST.json missing"], warns, [], [], {}
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    if manifest.get("version") != "0.3":
        errors.append(f"MANIFEST version {manifest.get('version')!r} != '0.3'")
    if manifest.get("domains") != 12:
        errors.append(f"MANIFEST domains {manifest.get('domains')!r} != 12")
    listed = manifest.get("files", {})
    for rel, want in listed.items():
        f = pack / rel
        if not f.is_file():
            errors.append(f"{rel}: listed in MANIFEST but missing")
        elif sha(f.read_bytes()) != want:
            errors.append(f"{rel}: sha256 differs from MANIFEST")
    # MANIFEST cannot list itself; scripts/ is ours; dot-dirs are tool caches
    on_disk = {p.relative_to(pack).as_posix() for p in pack.rglob("*")
               if p.is_file() and not any(x in ("scripts", "__pycache__") or x.startswith(".") for x in p.relative_to(pack).parts)}
    for rel in sorted(on_disk - set(listed) - {"MANIFEST.json"}):
        errors.append(f"{rel}: on disk but not in MANIFEST")
    for rel in ROOT_DOCS:
        if not (pack / rel).is_file():
            errors.append(f"{rel} missing")

    readme = (pack / "README.md").read_text(encoding="utf-8") if (pack / "README.md").is_file() else ""
    if "No custom MCP server" not in readme:
        errors.append("README no longer states 'No custom MCP server' (the pack's no-invention promise)")

    files = sorted((pack / "domains").glob("*.md"))
    if len(files) != 12:
        errors.append(f"expected 12 domain files, found {len(files)}")
    domains: list[dict] = []
    url_domains: dict[str, set[str]] = {}
    for f in files:
        stem = f.stem
        text = f.read_text(encoding="utf-8")
        heads = [l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")]
        missing = [s for s in SECTIONS if not any(h.startswith(s) for h in heads)]
        if missing:
            errors.append(f"{stem}: missing sections {missing}")
        if "not installed" not in text.lower():
            errors.append(f"{stem}: does not state 'not installed'")
        gmiss = [g for g in GATES if not re.search(rf"\b{g}\b", text)]
        if gmiss:
            errors.append(f"{stem}: lifecycle gates missing {gmiss}")
        urls = sorted(set(u.rstrip(".,;") for u in URL.findall(text)))
        for u in urls:
            if not u.startswith("https://"):
                errors.append(f"{stem}: non-https url {u}")
            url_domains.setdefault(u, set()).add(stem)
        for n, line in enumerate(text.splitlines(), 1):
            if INVENTED.search(line):
                errors.append(f"{stem}:{n}: invented-tool name from rejected v0.1")
            if CREDENTIAL.search(line):
                errors.append(f"{stem}:{n}: credential-like string")
        title = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), stem)
        domains.append({"case_id": stem, "source": {"type": "authored_pack", "pack": "principal-operating-system", "version": "0.3"},
                        "inputs": {"title": title, "file": f"domains/{f.name}", "sha256": sha(f.read_bytes()), "urls": urls,
                                   "sections_found": len(SECTIONS) - len(missing), "sections_required": len(SECTIONS)}})

    src_text = (pack / "SOURCES_AND_VERIFICATION.md").read_text(encoding="utf-8") if (pack / "SOURCES_AND_VERIFICATION.md").is_file() else ""
    src_urls = {u.rstrip(".,;") for u in URL.findall(src_text)}
    for rel in ROOT_DOCS:
        f = pack / rel
        if not f.is_file():
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if INVENTED.search(line):
                errors.append(f"{rel}:{n}: invented-tool name from rejected v0.1")
            if CREDENTIAL.search(line):
                errors.append(f"{rel}:{n}: credential-like string")
    for u in src_urls:
        url_domains.setdefault(u, set())
    outside = sorted(u for u, d in url_domains.items() if d and u not in src_urls)
    if outside:
        warns.append(f"{len(outside)} of {len(url_domains)} urls named in domains are not in SOURCES_AND_VERIFICATION (pack says its list is focused)")
    sources = [{"case_id": "u-" + hashlib.sha1(u.encode()).hexdigest()[:12],
                "source": {"type": "pack_reference_url", "pack": "principal-operating-system", "version": "0.3"},
                "inputs": {"url": u, "domains": sorted(d), "in_sources_doc": u in src_urls, "verified_live": False}}
               for u, d in sorted(url_domains.items())]
    meta = {"manifest_sha256": sha(mf.read_bytes()), "core_sha256": sha((pack / "PRINCIPAL_CORE_OPERATIONS.md").read_bytes())
            if (pack / "PRINCIPAL_CORE_OPERATIONS.md").is_file() else None}
    return errors, warns, domains, sources, meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", default=str(PACK))
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--base-dir")
    args = ap.parse_args()
    errors, warns, domains, sources, meta = validate(Path(args.pack))
    for w in warns:
        print("WARN ", w)
    for e in errors:
        print("ERROR", e)
    print(f"{len(domains)} domains, {len(sources)} reference urls, {len(warns)} warnings, {len(errors)} errors")
    if errors:
        return 1
    if args.publish:
        spec = importlib.util.spec_from_file_location("fies_store_pp", REPO / "outer_loop" / "intelligence" / "store.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        st = mod.FIESStore(args.base_dir)
        note = {"validation": "static only; no method, skill, plugin or MCP installed or connection-tested by this check", **meta}
        d1 = st.publish_dataset("factory-principal-profiles", "0.3",
                                "Principal operating system v0.3: 12 domain playbooks (static-validated, researched proposals).",
                                domains, manifest=note)
        d2 = st.publish_dataset("factory-principal-tool-sources", "0.2",
                                "Reference URLs named by Principal operating system v0.3 (not live-verified).",
                                sources, manifest=note)
        ref = dict(project_id="factory-self-improvement", run_id="principal-os-v0.3-2026-11-02")
        st.record_event("principal_pack.registered", {"datasets": ["factory-principal-profiles@0.3", "factory-principal-tool-sources@0.2"],
                        "sha256": [d1["content_sha256"], d2["content_sha256"]], "domains": len(domains), "urls": len(sources),
                        "recorded_by": "claude-ai-proxy"}, **ref)
        st.record_event("principal_pack.superseded", {"dataset": "factory-principal-profiles@0.2", "by": "factory-principal-profiles@0.3",
                        "reason": "owner supplied v0.3 'Claude Desktop Principal Operating System' on 2026-11-02 15:57 and said to proceed with the new one",
                        "recorded_by": "claude-ai-proxy per owner instruction"}, **ref)
        print("published factory-principal-profiles@0.3 sha256=" + d1["content_sha256"])
        print("published factory-principal-tool-sources@0.2 sha256=" + d2["content_sha256"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
