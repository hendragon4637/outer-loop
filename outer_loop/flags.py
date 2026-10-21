"""
Feature switches for the Level 7 "custody" changes (branch feat/level7-custody).

Every behaviour change in that branch sits behind one of these flags so it can
be turned off in ``.env`` without a code change. All default to ON (the owner
asked for "everything ON first"); set a flag to ``0``/``false``/``off`` to get
the previous behaviour back. Flags are re-read on every call, so a test or a
scheduled session can flip one without a restart.

=============================  ==================================================
Flag                           What it switches
=============================  ==================================================
OUTER_LOOP_L7_VERIFIED_EXECUTE manager_execute re-plans server-side and runs only
                               an action the current snapshot really prescribes (C1)
OUTER_LOOP_L7_REAL_KILL        kill_run terminates the run's process group and
                               resets the kill counter on a clean release (C2)
OUTER_LOOP_L7_RELEASE_ON_STOP  drive_run_to_outcome releases the lock when it stops
                               for a non-PAUSE reason; breaker is fed once per run (C3, C13)
OUTER_LOOP_L7_RESTRICT_OUTCOMES policy_record_outcome needs a recorded human review;
                               dream votes no longer move retirement counters (C4)
OUTER_LOOP_L7_PROMOTE_GATE     promote_from_github runs through the promoter: rails,
                               run lock, diff sensors, verify, compare-and-swap (C5)
OUTER_LOOP_DURABLE_JOBS        long jobs go to the SQLite job table and the detached
                               worker (falls back to a thread if no worker is alive)
OUTER_LOOP_L7_PROVENANCE       reviews carry provenance + commit-before-reveal; labels
                               record where they came from; splits group by app
OUTER_LOOP_L7_AUTHORITY        authority ladder / drift alarms are computed and enforced
OUTER_LOOP_L7_PROBATION        lessons mined by the dream are probationary, tighten-only
OUTER_LOOP_L7_GATE1_BOUNDS     Gate 1 and the benefit gate use lower confidence bounds
                               and a noise floor instead of point estimates (C6, C7)
OUTER_LOOP_L7_AUTO_APPROVE     Claude Desktop may approve a dream whose lessons are all
                               tighten-only, as the separate actor ``desktop-auto``
OUTER_LOOP_AUTO_PROMOTE_GLOBAL an auto-approved calibration lesson is also copied to the
                               global tier (domain-scoped, still probationary)
OUTER_LOOP_CALIB_SINGLE_PROJECT_PROMOTE
                               a passed test-split gate in ONE calibration project is
                               enough for global promotion (otherwise two projects)
OUTER_LOOP_L7_PAUSE_AUTO_ON_DEMOTION
                               a judge demotion pauses auto-approval until a human resumes
OUTER_LOOP_MCP_HUMAN_CONTROLS  the human-only controls (dream approve, activate/retire a lesson,
                               unfreeze, judge prompt, resume auto-approval) are callable over
                               MCP with human_confirmed + a named approver, logged as via=mcp
=============================  ==================================================
"""
from __future__ import annotations

import os

_OFF = {"0", "false", "off", "no", "n"}


def enabled(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() not in _OFF


ALL_FLAGS = (
    "OUTER_LOOP_L7_VERIFIED_EXECUTE",
    "OUTER_LOOP_L7_REAL_KILL",
    "OUTER_LOOP_L7_RELEASE_ON_STOP",
    "OUTER_LOOP_L7_RESTRICT_OUTCOMES",
    "OUTER_LOOP_L7_PROMOTE_GATE",
    "OUTER_LOOP_DURABLE_JOBS",
    "OUTER_LOOP_L7_PROVENANCE",
    "OUTER_LOOP_L7_AUTHORITY",
    "OUTER_LOOP_L7_PROBATION",
    "OUTER_LOOP_L7_GATE1_BOUNDS",
    "OUTER_LOOP_L7_AUTO_APPROVE",
    "OUTER_LOOP_AUTO_PROMOTE_GLOBAL",
    "OUTER_LOOP_CALIB_SINGLE_PROJECT_PROMOTE",
    "OUTER_LOOP_L7_PAUSE_AUTO_ON_DEMOTION",
    "OUTER_LOOP_MCP_HUMAN_CONTROLS",
)


def snapshot() -> dict[str, bool]:
    """Effective value of every flag (for rails_snapshot and the digest)."""
    return {n: enabled(n) for n in ALL_FLAGS}
