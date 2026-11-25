"""Opt-in, reversible Plannotator Board projection from verified factory snapshots.

Projects are Plannotator's existing repository/worktree projects; agents are
real sessions, not manufactured identities. Inbox/dispatch are never touched.
This tool does not read/authorize policies, change FIES, dispatch, or merge.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

SCHEMA = "factory-plannotator-board.v1"
COLUMNS = {
    "queued": "todo", "authorized": "todo", "running": "in_progress",
    "await_external_review": "in_review", "await_owner": "in_review",
    "blocked": "in_review", "failed": "in_review", "finished": "in_review",
    "promoted": "done", "merged": "done",
}
ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")
THREAD = re.compile(r"^msg_[a-zA-Z0-9_-]{12,100}$")
SHA = re.compile(r"^[a-fA-F0-9]{40}$")
DIGEST = re.compile(r"^[a-fA-F0-9]{64}$")


def _timestamp(value: str) -> float:
    if not isinstance(value, str) or not value:
        raise ValueError("source_at must be ISO-8601 with timezone")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("source_at requires timezone")
    return stamp.timestamp()


def validate_snapshot(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Require explicit, attributed evidence; never interpret untrusted prose."""
    if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA:
        raise ValueError("unsupported projection snapshot schema")
    projects = raw.get("projects")
    if not isinstance(projects, list) or not 1 <= len(projects) <= 10000:
        raise ValueError("projects must be nonempty list of <= 10000")
    ids: set[str] = set()
    for item in projects:
        if not isinstance(item, dict):
            raise ValueError("project must be object")
        pid = item.get("project_id")
        if not isinstance(pid, str) or not ID.fullmatch(pid) or pid in ids:
            raise ValueError("invalid or duplicate project_id")
        ids.add(pid)
        path = item.get("project_path")
        if not isinstance(path, str) or not Path(path).is_absolute() or ".." in Path(path).parts:
            raise ValueError("project_path must be absolute and normalized")
        title = item.get("title")
        if not isinstance(title, str) or not 2 <= len(title) <= 90 or "\n" in title:
            raise ValueError("invalid project title")
        status = item.get("status")
        if status not in COLUMNS:
            raise ValueError("unrecognized lifecycle status")
        thread_id = item.get("thread_id")
        if thread_id is not None and (not isinstance(thread_id, str) or not THREAD.fullmatch(thread_id)):
            raise ValueError("invalid Plannotator thread id")
        for field in ("candidate_sha", "master_sha"):
            v = item.get(field)
            if v is not None and (not isinstance(v, str) or not SHA.fullmatch(v)):
                raise ValueError("invalid " + field)
        receipt = item.get("source_receipt_sha256")
        if not isinstance(receipt, str) or not DIGEST.fullmatch(receipt):
            raise ValueError("source_receipt_sha256 required from authoritative evidence")
        source_kind = item.get("source_kind")
        if source_kind not in ("fies", "autonomy", "git-and-gate"):
            raise ValueError("source_kind must identify the authoritative source")
        _timestamp(item.get("source_at"))
        if status in ("promoted", "merged") and not item.get("master_sha"):
            raise ValueError("terminal promoted snapshot requires master_sha")
    return projects


def projection_key(project: dict[str, Any]) -> str:
    raw = project["project_id"] + "\x00" + project["project_path"]
    return "factory-board.v1." + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def summary(project: dict[str, Any]) -> str:
    # Never claim acceptance from an Executor self-assessment.
    status = project["status"]
    suffix = (" master " + project["master_sha"][:12]) if status in ("promoted", "merged") else ""
    return ("Factory state: " + status + suffix + " | evidence " +
            project["source_receipt_sha256"][:12])[:220]


def plan(projects: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [{"project_id": p["project_id"], "project_path": p["project_path"],
             "thread_id": p.get("thread_id") or "", "column": COLUMNS[p["status"]],
             "evidence": p["source_receipt_sha256"], "key": projection_key(p)}
            for p in projects]


def _atomic_state(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise ValueError("state parent must not be symlink")
    fd, scratch = tempfile.mkstemp(dir=path.parent, prefix=".plannotator-board-", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, sort_keys=True, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(scratch, 0o600)
        os.replace(scratch, path)
    finally:
        if os.path.exists(scratch):
            os.unlink(scratch)


def _load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": SCHEMA, "cards": {}}
    if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise PermissionError("state file must be owner-only, non-symlink")
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("schema_version") != SCHEMA or not isinstance(state.get("cards"), dict):
        raise ValueError("invalid board projection state")
    return state


def cli_call(binary: str, argv: list[str]) -> dict[str, Any]:
    command = [binary, "card", *argv, "--json"]
    result = subprocess.run(command, capture_output=True, text=True,
                            check=False, timeout=30, env={
                                "HOME": str(Path.home()),
                                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                                **({"PLANNOTATOR_DATA_DIR": os.environ["PLANNOTATOR_DATA_DIR"]}
                                   if os.environ.get("PLANNOTATOR_DATA_DIR") else {}),
                            })
    if result.returncode:
        # Upstream error may contain user data; redact entirely.
        raise RuntimeError("plannotator card call refused (exit " + str(result.returncode) + ")")
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise RuntimeError("Plannotator card response must be object")
    return data


def sync_once(projects: list[dict[str, Any]], state_path: Path,
              call: Callable[[list[str]], dict[str, Any]]) -> list[dict[str, str]]:
    """Idempotent upsert; preserve human Board moves and manual notes."""
    if state_path.is_symlink():
        raise ValueError("state file must not be symlink")
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if lock_path.is_symlink() or (lock_path.exists() and
                                  stat.S_IMODE(lock_path.stat().st_mode) & 0o077):
        raise PermissionError("projection lock must be owner-only, non-symlink")
    with open(lock_path, "a+", encoding="utf-8") as lock:
        os.chmod(lock_path, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = _load_state(state_path)
        receipts: list[dict[str, str]] = []
        for p in projects:
            project_path = str(Path(p["project_path"]).resolve(strict=True))
            if project_path != p["project_path"] or not Path(project_path).is_dir():
                raise ValueError("project_path must be existing canonical directory")
            key = projection_key(p)
            cards = call(["list", "--anyone", "--all", "--project", project_path])
            if not isinstance(cards.get("project"), dict) or not isinstance(cards.get("cards"), list):
                raise RuntimeError("Plannotator does not recognize this project; send an Inbox message first")
            visible = {x.get("id"): x for x in cards["cards"] if isinstance(x, dict)}
            prior = state["cards"].get(key)
            target = COLUMNS[p["status"]]
            review_args = ["--you", "Review the factory evidence."] if target == "in_review" else []
            at = _timestamp(p["source_at"])
            if prior and at < prior.get("source_timestamp", -float("inf")):
                receipts.append({"project_id": p["project_id"], "result": "STALE_SKIPPED"})
                continue
            if prior:
                card_id = prior["card_id"]
                live = visible.get(card_id)
                if live is None:
                    raise RuntimeError("previous card missing; do not recreate and risk duplicate")
                if live.get("column") != prior["column"]:
                    receipts.append({"project_id": p["project_id"], "result": "HUMAN_MOVE_PRESERVED"})
                    continue
                if prior["receipt"] == p["source_receipt_sha256"] and prior["column"] == target:
                    receipts.append({"project_id": p["project_id"], "result": "UNCHANGED"})
                    continue
                result = call(["move", card_id, target, "--say", summary(p),
                               "--project", project_path, *review_args])
                returned = result.get("card")
                if not isinstance(returned, dict) or returned.get("id") != card_id:
                    raise RuntimeError("Plannotator did not confirm card update")
            else:
                args = ["create", p["title"], "--column", target, "--key", key,
                        "--say", summary(p), "--project", project_path, *review_args]
                if p.get("thread_id"):
                    args += ["--thread", p["thread_id"]]
                result = call(args)
                returned = result.get("card")
                if not isinstance(returned, dict) or not isinstance(returned.get("id"), str):
                    raise RuntimeError("Plannotator did not confirm card creation")
                card_id = returned["id"]
            if returned.get("column") != target:
                raise RuntimeError("Plannotator returned unexpected column")
            state["cards"][key] = {
                "card_id": card_id, "column": target,
                "source_timestamp": at, "receipt": p["source_receipt_sha256"],
            }
            # Persist every acknowledged operation; a failure must not erase receipts.
            _atomic_state(state_path, state)
            receipts.append({"project_id": p["project_id"], "result": "SYNCED",
                             "card_id": card_id, "column": target})
        return receipts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "apply", "state"))
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--cli", default="/home/aipc/.local/bin/plannotator")
    parser.add_argument("--allow-backfill", action="store_true",
                        help="Allow projecting historical snapshots; no FIES writes")
    args = parser.parse_args(argv)
    if args.action == "state":
        print(json.dumps(_load_state(args.state), indent=2))
        return 0
    if not args.manifest:
        parser.error("--manifest required for plan/apply")
    projects = validate_snapshot(json.loads(args.manifest.read_text(encoding="utf-8")))
    if args.action == "plan":
        print(json.dumps(plan(projects), indent=2))
        return 0
    if os.environ.get("OUTER_LOOP_PLANNOTATOR_BOARD_SYNC") != "1":
        raise RuntimeError("Board synchronization disabled (set OUTER_LOOP_PLANNOTATOR_BOARD_SYNC=1)")
    if not args.allow_backfill:
        raise RuntimeError("apply requires explicit --allow-backfill")
    if not Path(args.cli).is_file() or not os.access(args.cli, os.X_OK):
        raise RuntimeError("pinned Plannotator CLI executable missing")
    outcome = sync_once(projects, args.state, lambda argv: cli_call(args.cli, argv))
    print(json.dumps(outcome, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
