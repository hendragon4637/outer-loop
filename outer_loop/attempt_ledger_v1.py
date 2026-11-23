"""Atomic shared repair-attempt budget for daemon and Principal recovery.

Reservations are durable before queueing. The daemon reconstructs a job from a
stored immutable request after an interruption, avoiding a second attempt.
"""
from __future__ import annotations

import json
import re
from contextlib import closing
from pathlib import Path
from typing import Any

from . import autonomy_controller_v1 as controller

_ATTEMPT = re.compile(r"^(.+)-a([1-9][0-9]{0,7})$")


class AttemptDenied(ValueError):
    pass


def _used(conn, project: str) -> int:
    attempts = conn.execute(
        "SELECT COUNT(*) FROM ledger WHERE project_id=? AND stage='attempt'", (project,)).fetchone()[0]
    failures = conn.execute(
        "SELECT COUNT(*) FROM ledger WHERE project_id=? AND ((stage='gate' AND state='FAIL') OR stage='repair')",
        (project,)).fetchone()[0]
    return max(attempts, failures)


def used(base: str | Path, project: str) -> int:
    with closing(controller._db(Path(base))) as conn:
        return _used(conn, project)


def existing(base: str | Path, project: str, run_id: str) -> dict[str, Any] | None:
    with closing(controller._db(Path(base))) as conn:
        row = conn.execute(
            "SELECT detail FROM ledger WHERE project_id=? AND run_id=? AND job_id='-' AND sha='-' AND stage='attempt'",
            (project, run_id)).fetchone()
    return json.loads(row[0]) if row and row[0] else None


def reserve(base: str | Path, project: str, run_id: str, max_attempts: int,
            detail: dict[str, Any]) -> bool:
    """Reserve exactly one sequential project-wide attempt. True=new, False=identical replay.

    BEGIN IMMEDIATE protects the budget check against concurrent Principal/daemon callers.
    A reservation with no queued job is intentionally *spent* and recoverable by daemon.
    """
    match = _ATTEMPT.fullmatch(run_id)
    if not match:
        raise AttemptDenied("INVALID_ATTEMPT_ID")
    key = (project, run_id, "-", "-")
    with closing(controller._db(Path(base))) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT detail FROM ledger WHERE project_id=? AND run_id=? AND job_id='-' AND sha='-' AND stage='attempt'",
                (project, run_id)).fetchone()
            if row:
                if row[0] and json.loads(row[0]) == detail:
                    conn.execute("COMMIT")
                    return False
                raise AttemptDenied("ATTEMPT_ID_ALREADY_CLAIMED")
            expected = _used(conn, project) + 1
            if expected > max_attempts:
                raise AttemptDenied("SIGNED_REPAIR_BUDGET_EXHAUSTED")
            if int(match.group(2)) != expected:
                raise AttemptDenied("NONSEQUENTIAL_ATTEMPT_ID")
            if not controller._claim(conn, key, "attempt"):
                raise AttemptDenied("ATTEMPT_ID_ALREADY_CLAIMED")
            conn.execute(
                "UPDATE ledger SET detail=? WHERE project_id=? AND run_id=? AND job_id='-' AND sha='-' AND stage='attempt'",
                (json.dumps(detail, sort_keys=True, separators=(",", ":")), project, run_id))
            conn.execute("COMMIT")
            return True
        except BaseException:
            conn.execute("ROLLBACK")
            raise
