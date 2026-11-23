"""Declared internal role plan for a bounded Claude Code Executor.

This is a prompt/expectation contract, not a claim that subagents have been
spawned or authenticated. Real delegated parallelism needs session evidence.
The external factory reviewer remains a different role and authority.
"""
from __future__ import annotations

import json

VERSION = "executor-internal-roles.v1"
ROLES = (
    {"role": "Executor Lead", "allowed": "Coordinate bounded task and evidence", "writes": False,
     "depends_on": (), "review_authority": "none"},
    {"role": "Builder", "allowed": "Edit in approved run worktree only", "writes": True,
     "depends_on": ("Executor Lead",), "review_authority": "none"},
    {"role": "Tester", "allowed": "Test pinned Builder commit and record commands, codes and hashes", "writes": False,
     "depends_on": ("Builder",), "review_authority": "none"},
    {"role": "Internal Reviewer", "allowed": "Read-only defect inspection against pinned Builder commit", "writes": False,
     "depends_on": ("Builder",), "review_authority": "not independent"},
)


def role_plan() -> dict:
    return {
        "schema_version": VERSION,
        "roles": [dict(role) for role in ROLES],
        "parallel_safe_only_after_pinned_commit": ["Tester", "Internal Reviewer"],
        "parallel_execution_verified": False,
        "external_reviewer": "outside Executor and requires separate factory authorization",
        "allow_unbounded_subagents": False,
    }


def prompt_instructions() -> str:
    """Stable instructions suitable for both plain-prompt and /goal modes."""
    return (
        "\n## Internal role discipline (declared, not privileged credentials)\n"
        + json.dumps(role_plan(), sort_keys=True, ensure_ascii=True)
        + "\nThe writes flag denotes permission to modify source, not whether tests may create disposable outputs. Use scoped Claude Code subagents when available. Builder writes only in "
          "the approved worktree. After pinning the Builder commit, Tester and "
          "Internal Reviewer MAY inspect in parallel only if their tooling is "
          "actually read-only; otherwise run sequentially. In strict autonomous runs, "
          "actually spawn and complete the Builder, Tester and Internal Reviewer "
          "as separately recorded Claude Code Task/Agent subagents; the workflow "
          "receipt requires real event evidence for every role. If subagent "
          "execution is unavailable, report a specific BLOCKED reason rather "
          "than claiming COMPLETE. Preserve agent "
          "session/permission and test evidence. Never claim parallel workers "
          "ran unless actual separate session records exist. Internal review "
          "is NOT external independent acceptance. A failing test or audit "
          "requires repair-and-retest or explicit INCOMPLETE/BLOCKED, not PASS.\n"
    )
