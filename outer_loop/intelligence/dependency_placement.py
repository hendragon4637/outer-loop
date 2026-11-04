"""Read-only, fail-closed dependency placement and readiness validation.

A declaration is not proof of installation. A readiness observation must come
from a real, trusted probe performed in the declared host/client; this module
validates the supplied evidence record but cannot itself authenticate the probe.
No installation, shell execution, network calls, task routing, or promotion.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

HOSTS = {"claude_desktop", "human_device", "ubuntu_ai_device", "external_service"}
KINDS = {"mcp_service", "factory_interface", "api", "cli", "methodology",
         "desktop_app", "skill", "library"}
BANNED = {"opencode", "ubuntu-opencode"}
REQUIRED = {"id", "kind", "installation_host", "execution_host",
            "invocation_host", "transport", "readiness_probe", "permission", "fallback"}
DEFAULT_MANIFEST = (Path(__file__).resolve().parent / "seed" /
                    "principal-profiles" / "v0.3" / "dependency-placement.json")


def validate_manifest(data: dict) -> list[str]:
    errors = []
    if data.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    declared = data.get("capabilities")
    if not isinstance(declared, list) or not declared:
        return errors + ["capabilities must be a nonempty list"]
    seen = set()
    for n, item in enumerate(declared):
        if not isinstance(item, dict):
            errors.append(f"capabilities[{n}] must be object")
            continue
        cid = item.get("id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"capabilities[{n}].id missing")
            continue
        if cid in seen:
            errors.append(f"duplicate capability id {cid}")
        seen.add(cid)
        for k in REQUIRED:
            if not isinstance(item.get(k), str) or not item[k].strip():
                errors.append(f"{cid}.{k} missing")
        if item.get("kind") not in KINDS:
            errors.append(f"{cid}: unknown kind")
        for k in ("installation_host", "execution_host", "invocation_host"):
            if item.get(k) not in HOSTS:
                errors.append(f"{cid}: invalid {k}")
        if cid.lower() in BANNED or "opencode" in cid.lower():
            errors.append(f"{cid}: inactive OpenCode forbidden as capability")
        # Infrastructure work on Ubuntu is supported, but model-driven work is not.
        if item.get("execution_host") == "ubuntu_ai_device" and item.get("kind") in {"skill", "methodology", "cli"}:
            errors.append(f"{cid}: LLM-capable skill/method/CLI cannot execute on Ubuntu by default")
        if item.get("invocation_host") != "claude_desktop":
            errors.append(f"{cid}: Claude Desktop Principal is required for invocation")
        if item.get("installation_host") == "ubuntu_ai_device" and item.get("kind") == "skill":
            errors.append(f"{cid}: Claude Skill must not be installed on Ubuntu")
    domains = data.get("domains")
    if not isinstance(domains, dict) or len(domains) != 12:
        errors.append("domains must map all 12 pilot domains")
    else:
        for domain, ids in domains.items():
            if not isinstance(ids, list) or len(ids) != len(set(ids)):
                errors.append(f"{domain}: dependency references must be unique list")
                continue
            for cid in ids:
                if cid not in seen:
                    errors.append(f"{domain}: undeclared {cid}")
    return errors


def preflight(data: dict, domain: str, selected: list[str], observations: dict) -> dict:
    """Explicit selection, not blanket installation of every domain catalog item.

    observations schema: {"observations": [{"capability_id": str,
      "installation_host": str, "execution_host": str, "invocation_host": str,
      "readiness_probe": str, "status": "pass", "evidence": str,
      "verified_by": str}]}. 'pass' alone is insufficient.

    Only asserts shape/placement consistency. Caller must trust the producer
    of evidence, independently establish reachability and enforce host routing.
    """
    errors = validate_manifest(data)
    if errors:
        return {"ready": False, "errors": errors, "checked": []}
    allowed = data["domains"].get(domain)
    if allowed is None:
        return {"ready": False, "errors": [f"unknown domain {domain}"], "checked": []}
    idx = {c["id"]: c for c in data["capabilities"]}
    if not selected or len(selected) != len(set(selected)):
        return {"ready": False, "errors": ["select nonempty unique dependencies"], "checked": []}
    supplied = observations.get("observations", [])
    if not isinstance(supplied, list):
        return {"ready": False, "errors": ["observations must be a list"], "checked": []}
    by_id = {}
    for record in supplied:
        if isinstance(record, dict) and isinstance(record.get("capability_id"), str):
            by_id.setdefault(record["capability_id"], []).append(record)
    checked = []
    for cid in selected:
        if cid not in allowed:
            errors.append(f"{cid}: not declared for {domain}")
            continue
        spec = idx[cid]
        matches = by_id.get(cid, [])
        if len(matches) != 1:
            errors.append(f"{cid}: expected one independent real smoke observation, found {len(matches)}")
            continue
        obs = matches[0]
        for field in ("installation_host", "execution_host", "invocation_host", "readiness_probe"):
            if obs.get(field) != spec[field]:
                errors.append(f"{cid}: {field} mismatch")
        if obs.get("status") != "pass":
            errors.append(f"{cid}: smoke probe did not pass")
        for field in ("evidence", "verified_by"):
            if not isinstance(obs.get(field), str) or not obs[field].strip():
                errors.append(f"{cid}: missing {field}")
        checked.append(cid)
    return {"ready": not errors, "errors": errors, "checked": checked,
            "warning": "This validates attestations, not their authenticity; enforce with trusted probes and scoped tool permissions."}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only runtime placement contract validator")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--domain", help="Domain to preflight (otherwise validate manifest only)")
    parser.add_argument("--selected", help="Comma-separated selected capability IDs")
    parser.add_argument("--observations", type=Path, help="Trusted smoke-observation JSON")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.manifest.read_text(encoding="utf-8"))
        if args.domain:
            if not args.selected or not args.observations:
                parser.error("--domain requires --selected and --observations")
            result = preflight(data, args.domain, args.selected.split(","),
                               json.loads(args.observations.read_text(encoding="utf-8")))
        else:
            errors = validate_manifest(data)
            result = {"ready": not errors, "errors": errors}
    except (OSError, ValueError, TypeError) as exc:
        result = {"ready": False, "errors": [str(exc)]}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
