"""Outbox reconciler for executor Plannotator publication.

Unlike Claude, this service persists after a headless run and can retry
publication without re-executing the task. Run as a oneshot timer under aipc.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .executor_evidence import EvidenceRun


def publish_pending(base_dir: str | Path, limit: int = 20) -> list[dict]:
    base = Path(base_dir).resolve(strict=True)
    root = base / "executor-evidence"
    if not root.exists():
        return []
    outcomes: list[dict] = []
    for record in sorted(root.glob("*/*/publication.json")):
        if len(outcomes) >= limit:
            break
        if record.is_symlink() or record.parent.is_symlink():
            continue
        try:
            state = json.loads(record.read_text(encoding="utf-8"))
            if state.get("status") not in {"PUBLISH_PENDING", "SENT"}:
                continue
            thread = state.get("thread_id")
            if not thread:
                continue
            project = record.parent.parent.name
            run_id = record.parent.name
            receipt = EvidenceRun(base, project, run_id).publish(thread)
            outcomes.append({"project_id": project, "run_id": run_id,
                             "status": receipt["status"],
                             "message_id": receipt.get("message_id")})
        except Exception as exc:
            outcomes.append({"path": str(record.relative_to(root)),
                             "status": "RETRY_PENDING", "reason": type(exc).__name__})
    return outcomes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-dir", default=os.environ.get("OUTER_LOOP_BASE_DIR",
                        "/opt/aipc/meta-outer-loop-system/outer-loop-home"))
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    print(json.dumps(publish_pending(args.base_dir, max(1, min(args.limit, 100))), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
