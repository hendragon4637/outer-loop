"""Conservative read-only operation snapshot for human/Principal polling.

This is NOT the existing FIES analytics dashboard, a live conversation viewer,
or a control surface. It exposes only bounded job metadata and rail decision.
No process probing, replay, pause, web call, authentication change or write.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

SCHEMA = "factory-operations-snapshot.v1"
STATUSES = frozenset({"queued", "running", "done", "error"})
SAFE_FIELDS = ("job_id", "tool", "status", "started_at", "finished_at", "durable")


def project(jobs: list[dict[str, Any]], rails: dict[str, Any], *,
            worker_alive: bool, limit: int = 20) -> dict[str, Any]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("limit must be 1..50")
    if not isinstance(jobs, list) or not isinstance(rails, dict):
        raise ValueError("jobs list and rails snapshot required")
    counts = Counter()
    visible: list[dict[str, Any]] = []
    for job in jobs:
        if not isinstance(job, dict):
            raise ValueError("job entry must be an object")
        status = job.get("status")
        counts[status if isinstance(status, str) and status in STATUSES else "unknown"] += 1
        if len(visible) < limit:
            visible.append({k: job[k] for k in SAFE_FIELDS if k in job})
    decision = rails.get("decision")
    if not isinstance(decision, str) or decision not in ("NO_ACTION", "ELIGIBLE"):
        decision = "UNKNOWN"
    return {
        "schema_version": SCHEMA,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "source": "existing MCP job_list + rails_snapshot(no heartbeat) + durable worker heartbeat",
        "worker_heartbeat_present": bool(worker_alive),
        "rail_decision": decision,
        "job_counts": {name: counts[name] for name in ("queued", "running", "done", "error", "unknown")},
        "total_jobs_visible_to_source": len(jobs),
        "jobs": visible,
        "truncated": len(jobs) > len(visible),
        "live_agent_conversations": "NOT_INSTRUMENTED",
        "live_steering": "NOT_VERIFIED",
        "dashboard_write_controls": False,
        "read_only": True,
        "note": "A worker heartbeat and queued jobs do not prove live Claude execution or E2E acceptance.",
    }
