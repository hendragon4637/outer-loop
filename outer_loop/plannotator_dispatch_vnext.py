"""Opt-in Plannotator Inbox task admission for native Claude Code jobs.

Explicit marker + registered thread + permitted author are mandatory.
Progress and final agent messages never recursively trigger work.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from .executor_evidence import _plannotator
from .executor_vnext import enqueue, ID, THREAD

TASK_RE = re.compile(r"~~~outer-loop-exec-v1\s*(\{.*?\})\s*~~~", re.DOTALL)


def load_config(path: Path) -> dict[str, Any]:
    config = json.loads(path.read_text(encoding="utf-8"))
    if config.get("schema_version") != "executor-dispatch.v1":
        raise ValueError("unsupported dispatch config")
    if not isinstance(config.get("threads"), list) or not config["threads"]:
        raise ValueError("registered threads required")
    for entry in config["threads"]:
        if (not THREAD.fullmatch(entry.get("thread_id", "")) or
                not ID.fullmatch(entry.get("project_id", ""))):
            raise ValueError("invalid dispatch thread/project")
        if entry.get("target", "workspace") != "workspace" and not re.fullmatch(
                r"run-[1-9][0-9]{0,7}", entry.get("target", "")):
            raise ValueError("invalid dispatch target")
    return config


def _db(base_dir: Path) -> sqlite3.Connection:
    path = base_dir / "executor" / "dispatch.sqlite3"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=20)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS seen("
               "thread_id TEXT NOT NULL, message_id TEXT NOT NULL,"
               "message_sha256 TEXT NOT NULL, status TEXT NOT NULL,"
               "job_id TEXT, PRIMARY KEY(thread_id,message_id))")
    return db


def _authorized(message: dict, thread_config: dict) -> bool:
    author = message.get("author") or {}
    kind = author.get("kind", "")
    if kind in ("human", "user"):
        return bool(thread_config.get("allow_human", False))
    if kind == "agent":
        return author.get("session") in thread_config.get("allowed_agent_sessions", [])
    return False


def poll_once(base_dir: str | Path, config: dict[str, Any]) -> list[dict[str, Any]]:
    """Read only approved threads. Exactly-once job effects through run ID dedup."""
    if os.environ.get("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT") != "1":
        raise RuntimeError("executor dispatcher disabled")
    base = Path(base_dir).resolve(strict=True)
    cli = config.get("plannotator_cli", "/home/aipc/.local/bin/plannotator")
    session = config.get("plannotator_session", "outer-loop-dispatcher")
    results: list[dict[str, Any]] = []
    with _db(base) as db:
        for registered in config["threads"]:
            thread_id = registered["thread_id"]
            response = _plannotator(cli, session, "read_thread",
                                   {"thread_id": thread_id, "limit": 100, "format": "full"})
            messages = (response.get("thread") or response).get("messages", [])
            for msg in messages:
                message_id = msg.get("id", "")
                if not THREAD.fullmatch(message_id):
                    continue
                content = msg.get("body", "")
                if not isinstance(content, str):
                    continue
                match = TASK_RE.search(content)
                if not match:
                    continue
                payload_sha = hashlib.sha256(content.encode()).hexdigest()
                if db.execute("SELECT 1 FROM seen WHERE thread_id=? AND message_id=?",
                              (thread_id, message_id)).fetchone():
                    continue
                status, job_id = "REJECTED", None
                try:
                    if not _authorized(msg, registered):
                        raise ValueError("author not in allowed senders")
                    item = json.loads(match.group(1))
                    if item.get("kind") != "execute":
                        raise ValueError("unsupported task kind")
                    if not isinstance(item.get("task"), str):
                        raise ValueError("task must be text")
                    resume = ""
                    previous = item.get("resume_from_run_id")
                    if previous:
                        if not ID.fullmatch(previous):
                            raise ValueError("invalid previous run ID")
                        result_path = (base / "executor-evidence" / registered["project_id"] /
                                       previous / "result.json")
                        result = json.loads(result_path.read_text(encoding="utf-8"))
                        resume = result.get("session_id") or ""
                        if not resume:
                            raise ValueError("previous run has no resumable session")
                    record = enqueue(
                        base, project_id=registered["project_id"],
                        run_id=item["run_id"], target=registered.get("target", "workspace"),
                        thread_id=thread_id, task=item["task"],
                        playbooks=item.get("playbooks", []),
                        resume_session_id=resume,
                        timeout_s=int(item.get("timeout_s", 3600)),
                        max_turns=int(item.get("max_turns", 48)),
                    )
                    status, job_id = "ENQUEUED", record["job_id"]
                except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as exc:
                    status = "REJECTED:" + type(exc).__name__
                with db:
                    db.execute("INSERT OR IGNORE INTO seen VALUES(?,?,?,?,?)",
                               (thread_id, message_id, payload_sha, status, job_id))
                results.append({"thread_id": thread_id, "message_id": message_id,
                                "status": status, "job_id": job_id})
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base-dir", default=os.environ.get("OUTER_LOOP_BASE_DIR",
                    "/opt/aipc/meta-outer-loop-system/outer-loop-home"))
    ap.add_argument("--config", default="/home/aipc/.config/outer-loop/executor-dispatch.json")
    ap.add_argument("action", choices=["poll", "check-config"])
    args = ap.parse_args(argv)
    config = load_config(Path(args.config))
    results = {"config_valid": True, "threads": len(config["threads"])} if args.action == "check-config" else poll_once(args.base_dir, config)
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
