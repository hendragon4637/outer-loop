"""Optional read-only Loupe TV supervisor for native Executor stream-json sessions.

Observer runs OUTSIDE the Executor sandbox, as the AI-device desktop owner.
It never launches or signals Claude, reads credentials, changes job state,
modifies stream files, or influences canonical lifecycle decisions.

Loupe accepts a *directory* containing JSONL files, nonrecursively.
The live stream is <base>/executor-evidence/<project>/<run>/claude-events.jsonl
and is copied to raw/claude-events.jsonl only after the Executor exits.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

IDENTIFIER = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")
XDISPLAY = re.compile(r"^:[0-9]{1,3}(?:\.[0-9]{1,2})?$")
TARGET_TOOL = "executor_vnext_run"


@dataclass(frozen=True)
class ExecutorRun:
    job_id: str
    project_id: str
    run_id: str
    log_dir: Path
    log_file: Path


def _trusted_live_log(base: Path, project: str, run: str) -> Path | None:
    """Resolve only the known Executor-created log, never recurse/glob HOME."""
    if not all(isinstance(v, str) and IDENTIFIER.fullmatch(v) for v in (project, run)):
        return None
    evidence = base / "executor-evidence"
    project_dir = evidence / project
    run_dir = project_dir / run
    path = run_dir / "claude-events.jsonl"
    try:
        if any(p.is_symlink() for p in (evidence, project_dir, run_dir, path)):
            return None
        if not path.is_file() or not path.stat().st_size:
            return None
        if path.resolve(strict=True) != path:
            return None
        if path.stat().st_uid != os.getuid():
            return None
    except (OSError, ValueError):
        return None
    return path


def active_executor_runs(base_dir: Path, *, now: float | None = None,
                         max_jobs: int = 512) -> list[ExecutorRun]:
    """Read the canonical job ledger using SQLite mode=ro; NEVER make a DB."""
    base = Path(base_dir).expanduser().resolve(strict=True)
    db = base / "jobs" / "jobs.sqlite3"
    if not db.is_file() or db.is_symlink():
        return []
    now = time.time() if now is None else now
    rows = []
    # sqlite's URI mode=ro means no CREATE/UPDATE or journal-mode mutation.
    uri = "file:" + quote(str(db), safe="/") + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=2.0) as connection:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute(
            "SELECT job_id,args_json,lease_expires_at FROM jobs "
            "WHERE tool=? AND status='running' ORDER BY started_at DESC LIMIT ?",
            (TARGET_TOOL, max_jobs),
        ).fetchall()
    found: list[ExecutorRun] = []
    for job_id, args_json, lease_until in rows:
        # A stale running row is not proof Claude is still live.
        if lease_until is not None and float(lease_until) < now:
            continue
        if not isinstance(job_id, str) or not IDENTIFIER.fullmatch(job_id):
            continue
        try:
            args = json.loads(args_json)
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(args, dict):
            continue
        project, run = args.get("project_id"), args.get("run_id")
        path = _trusted_live_log(base, project, run)
        if path is not None:
            found.append(ExecutorRun(job_id, project, run, path.parent, path))
    return found


def _child_env(display: str) -> dict[str, str]:
    if not XDISPLAY.fullmatch(display) or display in {":98", ":99"}:
        raise ValueError("provide the real TV X11 display, not computer-use-linux :98/:99")
    env = {
        "HOME": str(Path.home()),
        "USER": str(os.environ.get("USER", "aipc")),
        "DISPLAY": display,
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "TERM": "xterm-256color",
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }
    if os.environ.get("XAUTHORITY"):
        env["XAUTHORITY"] = os.environ["XAUTHORITY"]
    return env


def launch_argv(terminal: Path, loupe: Path, run: ExecutorRun,
                display_slot: int, *, tv_x: int = 0, tv_y: int = 0,
                tv_width: int = 1920, tv_height: int = 1080) -> list[str]:
    if not terminal.is_file() or not os.access(terminal, os.X_OK):
        raise FileNotFoundError("xterm executable missing")
    if not loupe.is_file() or not os.access(loupe, os.X_OK):
        raise FileNotFoundError("Loupe executable missing")
    if display_slot < 0:
        raise ValueError("invalid slot")
    # Geometry positions for up to four windows on a full-HD TV. Only xterm
    # flags; never a shell and never an untrusted executable/argument.
    x = tv_x + (display_slot % 2) * (tv_width // 2)
    y = tv_y + (display_slot // 2) * (tv_height // 2)
    title = "Factory Executor " + run.project_id[:32] + " / " + run.run_id[:32]
    return [str(terminal), "-T", title, "-geometry",
            "100x30+%d+%d" % (x, y), "-e", str(loupe), str(run.log_dir)]


@dataclass
class Viewer:
    run: ExecutorRun
    proc: subprocess.Popen
    ended_at: float | None = None


@dataclass
class TVSupervisor:
    base_dir: Path
    terminal: Path
    loupe: Path
    display: str
    poll_seconds: float = 2.0
    close_after_seconds: float = 12.0
    max_windows: int = 4
    tv_x: int = 0
    tv_y: int = 0
    tv_width: int = 1920
    tv_height: int = 1080
    windows: dict[str, Viewer] = field(default_factory=dict)
    suppressed: set[str] = field(default_factory=set)
    stopping: bool = False

    def _terminate_viewer(self, viewer: Viewer) -> None:
        """Signal only the xterm/Loupe process group that WE created."""
        proc = viewer.proc
        if proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=2.0)

    def stop(self) -> None:
        self.stopping = True

    def tick(self, *, now: float | None = None) -> list[str]:
        """One poll: never mutate factory state, own only observer processes."""
        monotonic_now = time.monotonic() if now is None else now
        runs = active_executor_runs(self.base_dir)
        current = {r.job_id: r for r in runs}

        # A user closing xterm must not trigger an infinite reopen loop.
        self.suppressed.intersection_update(current)
        events: list[str] = []
        for job_id, viewer in list(self.windows.items()):
            if viewer.proc.poll() is not None:
                self.windows.pop(job_id)
                if job_id in current:
                    self.suppressed.add(job_id)
                events.append("VIEWER_EXITED:" + job_id)
                continue
            if job_id in current:
                viewer.ended_at = None
                continue
            if viewer.ended_at is None:
                viewer.ended_at = monotonic_now
            if monotonic_now - viewer.ended_at >= self.close_after_seconds:
                self._terminate_viewer(viewer)
                self.windows.pop(job_id)
                events.append("VIEWER_CLOSED:" + job_id)

        env = _child_env(self.display)
        for job_id, run in current.items():
            if job_id in self.windows or job_id in self.suppressed:
                continue
            if len(self.windows) >= self.max_windows:
                break
            free = next(i for i in range(self.max_windows) if i not in {
                int(getattr(v.proc, "_loupe_tv_slot", -1)) for v in self.windows.values()})
            cmd = launch_argv(self.terminal, self.loupe, run, free,
                              tv_x=self.tv_x, tv_y=self.tv_y,
                              tv_width=self.tv_width, tv_height=self.tv_height)
            try:
                proc = subprocess.Popen(
                    cmd, cwd=str(run.log_dir), env=env,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True,
                )
            except OSError as exc:
                self.suppressed.add(job_id)
                events.append("LAUNCH_FAILED:" + job_id + ":" + type(exc).__name__)
                continue
            # Keep layout metadata in the watcher only, never in job records.
            setattr(proc, "_loupe_tv_slot", free)
            self.windows[job_id] = Viewer(run=run, proc=proc)
            events.append("VIEWER_STARTED:" + job_id)
        return events

    def shutdown(self) -> None:
        for viewer in self.windows.values():
            self._terminate_viewer(viewer)
        self.windows.clear()

    def serve(self) -> None:
        _child_env(self.display)
        try:
            while not self.stopping:
                try:
                    for line in self.tick():
                        print(line, file=sys.stderr, flush=True)
                except (sqlite3.Error, OSError, ValueError) as exc:
                    # The monitor must not bring down the factory on a read
                    # error. Redact DB/agent/log content from journald.
                    print("LOUPE_OBSERVER_POLL_FAILED:" + type(exc).__name__,
                          file=sys.stderr, flush=True)
                time.sleep(self.poll_seconds)
        finally:
            self.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path,
                        default=Path(os.getenv("OUTER_LOOP_BASE_DIR",
                            "/opt/aipc/meta-outer-loop-system/outer-loop-home")))
    parser.add_argument("--terminal", type=Path, default=Path("/usr/bin/xterm"))
    parser.add_argument("--loupe", type=Path, default=Path.home() / ".cargo/bin/loupe")
    parser.add_argument("--display", default=os.getenv("DISPLAY", ""))
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    parser.add_argument("--close-after-seconds", type=float, default=12.0)
    parser.add_argument("--max-windows", type=int, default=4)
    parser.add_argument("--tv-x", type=int,
                        default=int(os.getenv("OUTER_LOOP_LOUPE_TV_X", "0")))
    parser.add_argument("--tv-y", type=int,
                        default=int(os.getenv("OUTER_LOOP_LOUPE_TV_Y", "0")))
    parser.add_argument("--tv-width", type=int,
                        default=int(os.getenv("OUTER_LOOP_LOUPE_TV_WIDTH", "1920")))
    parser.add_argument("--tv-height", type=int,
                        default=int(os.getenv("OUTER_LOOP_LOUPE_TV_HEIGHT", "1080")))
    parser.add_argument("--once", action="store_true",
                        help="Read-only preview; never launch a terminal")
    args = parser.parse_args(argv)
    if not 0.5 <= args.poll_seconds <= 30 or not 0 <= args.close_after_seconds <= 300:
        parser.error("poll and close delays are out of range")
    if not 1 <= args.max_windows <= 4:
        parser.error("max-windows must be between 1 and 4")
    if not 640 <= args.tv_width <= 16384 or not 480 <= args.tv_height <= 16384:
        parser.error("TV dimensions outside supported range")
    if abs(args.tv_x) > 16384 or abs(args.tv_y) > 16384:
        parser.error("TV display origin outside supported range")
    if args.once:
        matches = active_executor_runs(args.base_dir)
        print(json.dumps({
            "mode": "read_only_preview", "running_streams": len(matches),
            "executors": [{"job_id": r.job_id, "project_id": r.project_id,
                           "run_id": r.run_id, "loupe_directory": str(r.log_dir)}
                          for r in matches],
        }, indent=2))
        return 0
    if not args.base_dir.resolve(strict=True).is_dir():
        parser.error("base directory missing")
    if not args.loupe.is_file() or not args.terminal.is_file():
        parser.error("Loupe and xterm executables are required")
    supervisor = TVSupervisor(
        base_dir=args.base_dir, terminal=args.terminal, loupe=args.loupe,
        display=args.display, poll_seconds=args.poll_seconds,
        close_after_seconds=args.close_after_seconds, max_windows=args.max_windows,
        tv_x=args.tv_x, tv_y=args.tv_y,
        tv_width=args.tv_width, tv_height=args.tv_height,
    )
    signal.signal(signal.SIGTERM, lambda *_: supervisor.stop())
    signal.signal(signal.SIGINT, lambda *_: supervisor.stop())
    supervisor.serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
