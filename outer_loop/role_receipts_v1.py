"""Derive internal-role receipts from a recorded Claude Code stream-json log.

Only actual Task/Agent tool_use events count. A role prompt is never evidence.
Read-only roles that used a writing tool are flagged as violations. Anything
not observed is UNVERIFIED, and the controller treats UNVERIFIED as blocking.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

SPAWN_TOOLS = frozenset({"Task", "Agent"})
WRITE_TOOLS = frozenset({"Edit", "Write", "NotebookEdit", "MultiEdit"})
ROLE_KEYS = {"builder": "Builder", "tester": "Tester", "reviewer": "Internal Reviewer"}
MAX_BYTES = 64 * 1024 * 1024


def _role(subagent_type: str, description: str = "") -> str | None:
    """Role from the agent type name or keywords in the Task description (Executor-chosen labels: evidence of what
    ran, never an authority; the acceptance gate is the authority). Review layers (hunter/auditor/review) count
    as Internal Reviewer."""
    text = f"{subagent_type} {description}".lower()
    if "builder" in text:
        return "Builder"
    if "tester" in text:
        return "Tester"
    if any(k in text for k in ("reviewer", "review", "audit", "hunter")):
        return "Internal Reviewer"
    return None


def _scratch(inp: Any) -> bool:
    """Writes to the Executor's own scratch/evidence dir are not source modifications."""
    path = str((inp or {}).get("file_path") or (inp or {}).get("path") or "") if isinstance(inp, dict) else ""
    return "/.executor-runtime/" in path


def summarize(events_path: Path) -> dict[str, Any]:
    if events_path.is_symlink() or not events_path.is_file() or events_path.stat().st_size > MAX_BYTES:
        return {"status": "UNVERIFIED", "reason": "event log missing, symlink or oversized", "roles": {}}
    try:  # O_NOFOLLOW closes the check/read race on the final component
        fd = os.open(events_path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        return {"status": "UNVERIFIED", "reason": "event log unreadable", "roles": {}}
    if len(raw) > MAX_BYTES:
        return {"status": "UNVERIFIED", "reason": "event log oversized", "roles": {}}
    spawned: dict[str, dict[str, Any]] = {}
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        msg = event.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        parent = event.get("parent_tool_use_id")
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                if block.get("name") in SPAWN_TOOLS and parent is None:
                    inp = block.get("input") or {}
                    spawned[block["id"]] = {
                        "subagent_type": str(inp.get("subagent_type", ""))[:80],
                        "description": str(inp.get("description", ""))[:120],
                        "tools_used": set(), "completed": False, "error": False}
                elif parent in spawned:
                    nm = block.get("name")
                    spawned[parent]["tools_used"].add(nm)
                    if nm in WRITE_TOOLS and not _scratch(block.get("input")):
                        spawned[parent].setdefault("src_writes", set()).add(nm)
            elif (block.get("type") == "tool_result" and parent is None
                  and block.get("tool_use_id") in spawned):
                rec = spawned[block["tool_use_id"]]
                rec["completed"], rec["error"] = True, bool(block.get("is_error"))
    roles: dict[str, Any] = {}
    violations: list[str] = []
    for tool_id, rec in spawned.items():
        name = _role(rec["subagent_type"], rec.get("description", ""))
        if not name or not rec["completed"] or rec["error"]:
            continue
        wrote = sorted(rec.get("src_writes", set()))
        if name != "Builder" and wrote:
            violations.append(f"{name} used writing tool(s) {wrote}")
        roles.setdefault(name, []).append({
            "tool_use_id": tool_id, "subagent_type": rec["subagent_type"], "description": rec.get("description", ""),
            "tools_used": sorted(t for t in rec["tools_used"] if t), "wrote": bool(wrote)})
    missing = [n for n in ROLE_KEYS.values() if n not in roles]
    return {
        "schema_version": "outer-loop-role-receipts.v1",
        "status": "VERIFIED" if not missing and not violations else "UNVERIFIED",
        "missing_roles": missing, "violations": violations, "roles": roles,
        "event_log_sha256": hashlib.sha256(raw).hexdigest(),
        "independent_review": False,  # an internal reviewer is never external acceptance
    }


BMAD_SKILL_PREFIXES = ("bmad-method:", "bmad-toolbox:")


def workflow_receipt_from_events(events_path: Path, preflight_report: dict[str, Any]) -> dict[str, Any] | None:
    """Evidence-backed strict workflow receipt, or None when no real primary-method invocation exists.

    Only a top-level `Skill` tool_use naming a BMAD skill that returned a non-error result counts.
    Refs point at the hash of the recorded event log (+ tool_use id) and of the preflight report,
    so an auditor can re-derive them. Never fabricated: no Skill invocation => None => handoff blocked."""
    try:
        fd = os.open(events_path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_BYTES:
        return None
    calls: dict[str, str] = {}
    ok_id = None
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        msg = event.get("message") if isinstance(event, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") == "Skill":
                name = str((block.get("input") or {}).get("skill", ""))
                if name.startswith(BMAD_SKILL_PREFIXES):
                    calls[block["id"]] = name
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in calls and not block.get("is_error"):
                ok_id = ok_id or block["tool_use_id"]
    if not ok_id or preflight_report.get("status") != "PASS":
        return None
    digest = hashlib.sha256(raw).hexdigest()
    pre = hashlib.sha256(json.dumps(preflight_report, sort_keys=True).encode()).hexdigest()
    return {"primary_method": "bmad", "selected_capabilities": ["factory-mcp", "bmad"], "method_status": "invoked",
            "invoked_skill": calls[ok_id],
            "client_invocation_ref": f"claude-events:sha256:{digest}#{ok_id}",
            "preflight_evidence_ref": f"exact-runtime-preflight:sha256:{pre}"}


def summarize_many(paths: list[Path]) -> dict[str, Any]:
    """Union of role receipts over every Executor session that worked on the same worktree/commit
    (a repair or verification pass legitimately spans sessions). Any violation or unreadable log
    keeps the result UNVERIFIED; each log's hash is recorded."""
    parts = [summarize(Path(p)) for p in paths]
    roles: dict[str, Any] = {}
    for part in parts:
        for name, rows in (part.get("roles") or {}).items():
            roles.setdefault(name, []).extend(rows)
    violations = [v for part in parts for v in part.get("violations", [])]
    unreadable = [str(p) for p, part in zip(paths, parts) if "event_log_sha256" not in part]
    missing = [n for n in ROLE_KEYS.values() if n not in roles]
    return {"schema_version": "outer-loop-role-receipts.v1",
            "status": "VERIFIED" if not missing and not violations and not unreadable else "UNVERIFIED",
            "missing_roles": missing, "violations": violations, "unreadable_logs": unreadable, "roles": roles,
            "event_log_sha256": hashlib.sha256("".join(p.get("event_log_sha256", "") for p in parts).encode()).hexdigest(),
            "event_log_sha256s": [p.get("event_log_sha256") for p in parts], "independent_review": False}


def workflow_receipt_from_report(root: Path, events_path: Path, preflight_report: dict[str, Any]) -> dict[str, Any] | None:
    """Receipt for a headless BMAD run: the task bound a `bmad-*` playbook (hash recorded in task.json)
    AND the machine-checked executor verdict (report.json) is SELF_EVALUATED_PASS with every BMAD step
    completed. Completion of the methodology is Executor-reported (labelled), not independently proven."""
    from .executor_vnext import BMAD_STEPS
    try:
        verdict = json.loads((root / "report.json").read_text())
        task = json.loads((root / "task.json").read_text())
        raw_events = Path(events_path).read_bytes()
    except (OSError, ValueError):
        return None
    books = [b for b in task.get("playbooks", []) if str(b.get("name", "")).startswith("bmad-")]
    steps = ((verdict.get("report") or {}).get("bmad") or {}).get("steps_completed")
    if verdict.get("status") != "SELF_EVALUATED_PASS" or preflight_report.get("status") != "PASS":
        return None
    # A bound BMAD playbook is a specific workflow promise, never a fallback.
    if books:
        if len(books) != 1 or not isinstance(steps, list) or any(x not in steps for x in BMAD_STEPS):
            return None
        if _completed_readonly_spawns(raw_events) < 3:
            return None
        primary, capabilities = "bmad", ["factory-mcp", "bmad"]
    else:
        # Native Claude is permitted when there is no BMAD methodology.
        # Still require genuine recorded Builder, Tester and Reviewer roles.
        if summarize(events_path)["status"] != "VERIFIED":
            return None
        primary, capabilities = "claude-native", ["factory-mcp", "claude-native"]
    rep = hashlib.sha256((root / "report.json").read_bytes()).hexdigest()
    pre = hashlib.sha256(json.dumps(preflight_report, sort_keys=True).encode()).hexdigest()
    result = {"primary_method": primary, "selected_capabilities": capabilities, "method_status": "invoked",
              "method_mode": "headless_playbook" if books else "native_claude",
              "client_invocation_ref": f"executor-report:sha256:{rep}#events:sha256:{hashlib.sha256(raw_events).hexdigest()}",
              "preflight_evidence_ref": f"exact-runtime-preflight:sha256:{pre}"}
    if books:
        result["playbook"] = books[0]
    return result


def _completed_readonly_spawns(raw: bytes) -> int:
    spawns: dict[str, dict[str, Any]] = {}
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        msg = event.get("message") if isinstance(event, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        parent = event.get("parent_tool_use_id")
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and b.get("name") in SPAWN_TOOLS and parent is None:
                spawns[b["id"]] = {"tools": set(), "done": False, "err": False}
            elif b.get("type") == "tool_use" and parent in spawns:
                if b.get("name") in WRITE_TOOLS and not _scratch(b.get("input")):
                    spawns[parent]["tools"].add(b.get("name"))
            elif b.get("type") == "tool_result" and parent is None and b.get("tool_use_id") in spawns:
                spawns[b["tool_use_id"]].update(done=True, err=bool(b.get("is_error")))
    return sum(1 for r in spawns.values() if r["done"] and not r["err"] and not (r["tools"] & WRITE_TOOLS))
