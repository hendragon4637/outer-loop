"""
Operational rails (Level 7 plan, Gate 0): the guards that make it safe to
let scheduled sessions start work unattended.

Everything here is stdlib-only, deterministic and file-backed under
``<base_dir>/.rails/`` so it survives restarts and is visible to every
process (CLI, MCP server, supervisor, scheduled sessions) at once. Each
rail either admits an action or raises :class:`RailsRefusal` carrying a
stable machine-readable ``code`` -- the same codes ``snapshot()`` reports
as ``reasons`` so a scheduled session can decide ``NO_ACTION`` without
guessing.

Rails
-----
=============  ==========================================================
PAUSED         ``<base_dir>/PAUSE`` exists -> nothing new may start.
LOCKED         the project already has an active run (one run / project).
WIP_CAP        ``OUTER_LOOP_WIP_CAP`` (default 3) runs active across all
               projects.
DEDUP          the same project started a run < ``OUTER_LOOP_RUN_MIN_
               INTERVAL_S`` (default 60) seconds ago.
BREAKER_OPEN   ``OUTER_LOOP_BREAKER_THRESHOLD`` (default 3) consecutive
               failures -> project is cooled down for ``OUTER_LOOP_
               BREAKER_COOLDOWN_H`` (default 6) hours.
DAILY_BUDGET   runs / harness-seconds / estimated tokens per UTC day.
=============  ==========================================================

Lifecycle: ``admit_run_start`` (called from ``graph.start_run``) takes the
lock and charges the budget atomically under one file lock;
``release_run`` (called from the terminal graph nodes and from the
supervisor when a run is abandoned) frees it and records the outcome for
the circuit breaker. A lock whose ``touched_at`` is older than
``OUTER_LOOP_RUN_LOCK_TTL_S`` (default 6h) is *stale*: it no longer counts
against the project or the WIP cap and is replaced on the next admit.
Paused-for-a-human runs stay alive by calling ``touch_run`` on every
resume.

``0`` disables a numeric limit (except the lock/WIP/breaker structure
itself, which is always on).
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import os
import signal
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

try:  # POSIX only; on other platforms the guard degrades to a process-local lock
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]
import threading

from . import flags, jobstore

_THREAD_GUARD = threading.RLock()

RAILS_DIRNAME = ".rails"
PAUSE_FILENAME = "PAUSE"

# Reserved project ids that are infrastructure, not work: never audited,
# never counted toward WIP, never given a run lock by the scheduler.
RESERVED_PROJECTS = frozenset({"_policy"})

CODES = (
    "PAUSED",
    "LOCKED",
    "WIP_CAP",
    "DEDUP",
    "BREAKER_OPEN",
    "DAILY_BUDGET",
    "WALLCLOCK",
)


class RailsRefusal(Exception):
    """A rail refused to admit an action. ``code`` is one of CODES."""

    def __init__(self, code: str, message: str, **detail: Any):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message
        self.detail = detail

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.detail}


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

def _env_num(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def config() -> dict[str, float]:
    """Effective numeric limits (re-read from the environment on every call
    so a scheduled session or test can change them without a restart)."""
    return {
        "wip_cap": int(_env_num("OUTER_LOOP_WIP_CAP", 3)),
        "min_interval_s": _env_num("OUTER_LOOP_RUN_MIN_INTERVAL_S", 60),
        "breaker_threshold": int(_env_num("OUTER_LOOP_BREAKER_THRESHOLD", 3)),
        "breaker_cooldown_h": _env_num("OUTER_LOOP_BREAKER_COOLDOWN_H", 6),
        "runs_per_day": int(_env_num("OUTER_LOOP_RUNS_PER_DAY", 12)),
        "harness_minutes_per_day": _env_num("OUTER_LOOP_HARNESS_MINUTES_PER_DAY", 0),
        "est_tokens_per_day": int(_env_num("OUTER_LOOP_EST_TOKENS_PER_DAY", 0)),
        "run_wallclock_s": _env_num("OUTER_LOOP_RUN_WALLCLOCK_S", 4 * 3600),
        "lock_ttl_s": _env_num("OUTER_LOOP_RUN_LOCK_TTL_S", 6 * 3600),
    }


# ---------------------------------------------------------------------------
# paths / low-level helpers
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def rails_dir(base_dir: Path, *, create: bool = False) -> Path:
    """``<base_dir>/.rails``. Read-only callers (``snapshot`` and friends) get
    the path without creating it; writers go through ``_write_json`` /
    ``_guard``, which create it on demand (Level 7 review C13: a read-only
    snapshot used to leave directories behind)."""
    d = Path(base_dir) / RAILS_DIRNAME
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def _locks_dir(base_dir: Path, *, create: bool = False) -> Path:
    d = rails_dir(base_dir) / "locks"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def _safe(project_id: str) -> str:
    return project_id.replace("/", "__")


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


@contextlib.contextmanager
def _guard(base_dir: Path) -> Iterator[None]:
    """Global advisory file lock: every read-modify-write below happens
    under it, so two schedulers landing in the same second serialize."""
    path = rails_dir(base_dir, create=True) / ".guard"
    if fcntl is None:  # pragma: no cover -- non-POSIX: serialise within this process only
        with _THREAD_GUARD:
            yield
        return
    with _THREAD_GUARD, open(path, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


# ---------------------------------------------------------------------------
# PAUSE
# ---------------------------------------------------------------------------

def pause_path(base_dir: Path) -> Path:
    return Path(base_dir) / PAUSE_FILENAME


def is_paused(base_dir: Path) -> bool:
    return pause_path(base_dir).exists()


def pause_info(base_dir: Path) -> Optional[dict[str, Any]]:
    p = pause_path(base_dir)
    if not p.exists():
        return None
    return {"path": str(p), "reason": p.read_text().strip()[:500]}


def pause(base_dir: Path, reason: str = "paused by operator") -> dict[str, Any]:
    """The one action that pauses everything. Idempotent."""
    p = pause_path(base_dir)
    p.write_text(f"{reason}\n(paused at {_iso(_now())})\n")
    return pause_info(base_dir) or {}


def resume(base_dir: Path) -> bool:
    """Remove PAUSE. Returns True if it existed."""
    p = pause_path(base_dir)
    if p.exists():
        p.unlink()
        return True
    return False


def require_not_paused(base_dir: Path, what: str = "this action") -> None:
    """Cheap check for every code path that starts new work (runs, audits,
    drafts, harness spawns). Raises RailsRefusal('PAUSED')."""
    info = pause_info(base_dir)
    if info is not None:
        raise RailsRefusal(
            "PAUSED",
            f"{what} refused: {info['path']} exists ({info['reason'].splitlines()[0] if info['reason'] else 'no reason'})",
            path=info["path"],
        )


# ---------------------------------------------------------------------------
# run locks (one active run per project, WIP cap across projects)
# ---------------------------------------------------------------------------

def _lock_path(base_dir: Path, project_id: str) -> Path:
    return _locks_dir(base_dir) / f"{_safe(project_id)}.json"


def _lock_is_stale(lock: dict[str, Any], ttl_s: float) -> bool:
    touched = _parse(lock.get("touched_at"))
    if touched is None:
        return True
    return ttl_s > 0 and (_now() - touched).total_seconds() > ttl_s


def active_locks(base_dir: Path, *, include_stale: bool = False) -> list[dict[str, Any]]:
    ttl = config()["lock_ttl_s"]
    out = []
    for p in sorted(_locks_dir(base_dir).glob("*.json")):
        lock = _read_json(p, None)
        if not isinstance(lock, dict):
            continue
        lock["stale"] = _lock_is_stale(lock, ttl)
        if lock["stale"] and not include_stale:
            continue
        out.append(lock)
    return out


def touch_run(base_dir: Path, project_id: str) -> bool:
    """Keep a paused-for-a-human run's lock alive. No-op if none."""
    with _guard(base_dir):
        p = _lock_path(base_dir, project_id)
        lock = _read_json(p, None)
        if not isinstance(lock, dict):
            return False
        lock["touched_at"] = _iso(_now())
        _write_json(p, lock)
        return True


def get_lock(base_dir: Path, project_id: str) -> Optional[dict[str, Any]]:
    lock = _read_json(_lock_path(base_dir, project_id), None)
    return lock if isinstance(lock, dict) else None


# ---------------------------------------------------------------------------
# circuit breaker
# ---------------------------------------------------------------------------

def _breaker_path(base_dir: Path) -> Path:
    return rails_dir(base_dir) / "breaker.json"


def _load_breakers(base_dir: Path) -> dict[str, dict[str, Any]]:
    data = _read_json(_breaker_path(base_dir), {})
    return data if isinstance(data, dict) else {}


def breaker_state(base_dir: Path, project_id: str) -> dict[str, Any]:
    cfg = config()
    rec = _load_breakers(base_dir).get(project_id) or {}
    failures = int(rec.get("consecutive_failures", 0))
    opened_at = _parse(rec.get("opened_at"))
    cooldown = timedelta(hours=cfg["breaker_cooldown_h"])
    is_open = opened_at is not None and (_now() - opened_at) < cooldown
    # A cooldown that has elapsed moves the breaker to "half-open": one
    # attempt is admitted, and its outcome closes or re-opens it.
    half_open = opened_at is not None and not is_open
    reopens_at = _iso(opened_at + cooldown) if opened_at else None
    return {
        "project_id": project_id,
        "consecutive_failures": failures,
        "open": is_open,
        "half_open": half_open,
        "opened_at": rec.get("opened_at"),
        "reopens_at": reopens_at if is_open else None,
        "last_failure": rec.get("last_failure"),
    }


def record_outcome(
    base_dir: Path, project_id: str, ok: bool, *, detail: str = "", run_number: Optional[int] = None
) -> dict[str, Any]:
    """Feed the breaker. ``ok=True`` closes it; ``ok=False`` increments the
    consecutive-failure count and opens it at the threshold (or re-opens
    immediately if the failure came from a half-open attempt).

    ``run_number`` makes the call idempotent per run: a run that is reported
    as failed twice (e.g. the supervisor gives up *and* the manager later
    kills the same stuck run) counts once (review C13)."""
    cfg = config()
    with _guard(base_dir):
        breakers = _load_breakers(base_dir)
        rec = breakers.get(project_id) or {}
        if ok:
            breakers.pop(project_id, None)
        else:
            if (
                run_number is not None
                and flags.enabled("OUTER_LOOP_L7_RELEASE_ON_STOP")
                and run_number in (rec.get("failed_runs") or [])
            ):
                return breaker_state(base_dir, project_id)
            was_half_open = rec.get("opened_at") is not None
            rec["consecutive_failures"] = int(rec.get("consecutive_failures", 0)) + 1
            rec["last_failure"] = {"at": _iso(_now()), "detail": detail[:500]}
            if run_number is not None:
                rec["failed_runs"] = (list(rec.get("failed_runs") or []) + [run_number])[-20:]
            if was_half_open or rec["consecutive_failures"] >= max(1, int(cfg["breaker_threshold"])):
                rec["opened_at"] = _iso(_now())
            breakers[project_id] = rec
        _write_json(_breaker_path(base_dir), breakers)
    return breaker_state(base_dir, project_id)


def begin_attempt(base_dir: Path, project_id: str, run_number: int) -> None:
    """A new drive of ``run_number`` starts: forget its earlier failure report
    so this attempt's failure counts (``record_outcome`` dedupes only the
    *same* attempt being reported twice)."""
    with _guard(base_dir):
        breakers = _load_breakers(base_dir)
        rec = breakers.get(project_id)
        if rec and run_number in (rec.get("failed_runs") or []):
            rec["failed_runs"] = [r for r in rec["failed_runs"] if r != run_number]
            _write_json(_breaker_path(base_dir), breakers)


def reset_breaker(base_dir: Path, project_id: Optional[str] = None) -> int:
    """Operator override. Returns how many breakers were cleared."""
    with _guard(base_dir):
        breakers = _load_breakers(base_dir)
        if project_id is None:
            n = len(breakers)
            breakers = {}
        else:
            n = 1 if breakers.pop(project_id, None) is not None else 0
        _write_json(_breaker_path(base_dir), breakers)
    return n


# ---------------------------------------------------------------------------
# budgets
# ---------------------------------------------------------------------------

def _budget_path(base_dir: Path, day: Optional[str] = None) -> Path:
    d = rails_dir(base_dir) / "budget"
    return d / f"{day or _now().strftime('%Y-%m-%d')}.json"


def budget_state(base_dir: Path) -> dict[str, Any]:
    cfg = config()
    used = _read_json(_budget_path(base_dir), {})
    used = {
        "runs": int(used.get("runs", 0)),
        "harness_seconds": float(used.get("harness_seconds", 0.0)),
        "est_tokens": int(used.get("est_tokens", 0)),
    }
    return {
        "day": _now().strftime("%Y-%m-%d"),
        "used": used,
        "limits": {
            "runs": cfg["runs_per_day"],
            "harness_seconds": cfg["harness_minutes_per_day"] * 60,
            "est_tokens": cfg["est_tokens_per_day"],
        },
    }


def charge(base_dir: Path, *, runs: int = 0, harness_seconds: float = 0.0, est_tokens: int = 0) -> dict[str, Any]:
    """Record spend (does not refuse; ``admit_run_start`` refuses *before*
    the next run once a limit is reached)."""
    with _guard(base_dir):
        p = _budget_path(base_dir)
        cur = _read_json(p, {})
        cur["runs"] = int(cur.get("runs", 0)) + runs
        cur["harness_seconds"] = float(cur.get("harness_seconds", 0.0)) + harness_seconds
        cur["est_tokens"] = int(cur.get("est_tokens", 0)) + est_tokens
        _write_json(p, cur)
    return budget_state(base_dir)


def _budget_exhausted(base_dir: Path) -> Optional[str]:
    b = budget_state(base_dir)
    for key, label in (("runs", "runs"), ("harness_seconds", "harness seconds"), ("est_tokens", "estimated tokens")):
        limit = b["limits"][key]
        if limit and b["used"][key] >= limit:
            return f"daily {label} budget spent ({b['used'][key]:g} of {limit:g})"
    return None


# ---------------------------------------------------------------------------
# admission
# ---------------------------------------------------------------------------

def check_admit(base_dir: Path, project_id: str) -> list[RailsRefusal]:
    """Every rail that would refuse a new run for project_id right now
    (empty list == admitted). Read-only; ``snapshot()`` uses it."""
    cfg = config()
    refusals: list[RailsRefusal] = []
    info = pause_info(base_dir)
    if info is not None:
        refusals.append(RailsRefusal("PAUSED", f"{info['path']} exists", path=info["path"]))

    live = [l for l in active_locks(base_dir) if l.get("project_id") not in RESERVED_PROJECTS]
    mine = next((l for l in live if l.get("project_id") == project_id), None)
    if mine is not None:
        refusals.append(
            RailsRefusal(
                "LOCKED",
                f"{project_id} already has an active run (run-{mine.get('run_number')}, started {mine.get('started_at')})",
                run_number=mine.get("run_number"),
            )
        )
    elif cfg["wip_cap"] and len(live) >= cfg["wip_cap"]:
        refusals.append(
            RailsRefusal("WIP_CAP", f"{len(live)} runs active, cap is {int(cfg['wip_cap'])}", active=[l.get("project_id") for l in live])
        )

    st = breaker_state(base_dir, project_id)
    if st["open"]:
        refusals.append(
            RailsRefusal(
                "BREAKER_OPEN",
                f"{project_id} circuit breaker open after {st['consecutive_failures']} consecutive failures; reopens {st['reopens_at']}",
                reopens_at=st["reopens_at"],
            )
        )

    last = _read_json(rails_dir(base_dir) / "last_start.json", {}).get(project_id)
    last_dt = _parse(last)
    if last_dt is not None and cfg["min_interval_s"] > 0:
        age = (_now() - last_dt).total_seconds()
        if age < cfg["min_interval_s"]:
            refusals.append(
                RailsRefusal("DEDUP", f"{project_id} started a run {age:.0f}s ago (minimum {cfg['min_interval_s']:g}s)", age_s=round(age, 1))
            )

    why = _budget_exhausted(base_dir)
    if why:
        refusals.append(RailsRefusal("DAILY_BUDGET", why))
    return refusals


def admit_run_start(base_dir: Path, project_id: str, run_number: int, *, holder: str = "") -> dict[str, Any]:
    """Atomically check every rail and, if admitted, take the project's run
    lock, stamp the dedup clock and charge one run to today's budget.
    Raises the *first* applicable RailsRefusal otherwise (priority order:
    PAUSED, LOCKED, WIP_CAP, BREAKER_OPEN, DEDUP, DAILY_BUDGET)."""
    base_dir = Path(base_dir)
    order = {c: i for i, c in enumerate(CODES)}
    with _guard(base_dir):
        refusals = check_admit(base_dir, project_id)
        if refusals:
            raise sorted(refusals, key=lambda r: order.get(r.code, 99))[0]
        now = _iso(_now())
        lock = {
            "project_id": project_id,
            "run_number": run_number,
            "pid": os.getpid(),
            "holder": holder or f"pid-{os.getpid()}",
            "started_at": now,
            "touched_at": now,
        }
        _write_json(_lock_path(base_dir, project_id), lock)
        ls = rails_dir(base_dir) / "last_start.json"
        starts = _read_json(ls, {})
        starts[project_id] = now
        _write_json(ls, starts)
        bp = _budget_path(base_dir)
        cur = _read_json(bp, {})
        cur["runs"] = int(cur.get("runs", 0)) + 1
        _write_json(bp, cur)
    return lock


def admit_promotion(base_dir: Path, project_id: str, *, holder: str = "promoter") -> dict[str, Any]:
    """Take the project's run lock for a *promotion* (a merge into master).

    Same rails as a run start where they make sense -- PAUSED, LOCKED (a live
    run or another promotion holds the project), BREAKER_OPEN -- but it does
    not charge the daily run budget, stamp the dedup clock or count against the
    WIP cap: a promotion is minutes of verification, not a new run. The lock's
    ``run_number`` is a unique timestamp so the breaker's once-per-run
    idempotency never conflates two promotions. Release with
    ``release_run(base_dir, project_id, run_number=lock['run_number'], ...)``."""
    base_dir = Path(base_dir)
    with _guard(base_dir):
        refusals = [r for r in check_admit(base_dir, project_id) if r.code in ("PAUSED", "LOCKED", "BREAKER_OPEN")]
        if refusals:
            order = {c: i for i, c in enumerate(CODES)}
            raise sorted(refusals, key=lambda r: order.get(r.code, 99))[0]
        now = _iso(_now())
        lock = {
            "project_id": project_id, "run_number": int(time.time() * 1000), "kind": "promotion", "pid": os.getpid(),
            "holder": holder, "started_at": now, "touched_at": now,
        }
        _write_json(_lock_path(base_dir, project_id), lock)
    return lock


def release_run(
    base_dir: Path, project_id: str, *, outcome: Optional[str] = None, detail: str = "", run_number: Optional[int] = None
) -> bool:
    """Free the project's run lock. ``outcome``: 'promoted' closes the
    breaker; 'escalated' / 'failed' / 'timeout' count as a failure;
    anything else (None, 'abandoned') just releases without feeding it.
    If ``run_number`` is given and the lock belongs to a different run, the
    lock is left alone (a late terminal node of an old run must not free a
    newer run's lock) and -- with OUTER_LOOP_L7_RELEASE_ON_STOP -- the
    outcome is not fed to the breaker either. The breaker is fed at most
    once per run (see ``record_outcome``)."""
    base_dir = Path(base_dir)
    released = False
    foreign = False
    lock_run: Optional[int] = None
    with _guard(base_dir):
        p = _lock_path(base_dir, project_id)
        lock = _read_json(p, None)
        if isinstance(lock, dict):
            lock_run = lock.get("run_number")
            if run_number is None or lock.get("run_number") == run_number:
                started = _parse(lock.get("started_at"))
                p.unlink(missing_ok=True)
                released = True
                if started is not None:
                    secs = max(0.0, (_now() - started).total_seconds())
                    bp = _budget_path(base_dir)
                    cur = _read_json(bp, {})
                    cur["wall_seconds"] = float(cur.get("wall_seconds", 0.0)) + secs
                    _write_json(bp, cur)
            else:
                foreign = True
    if foreign and flags.enabled("OUTER_LOOP_L7_RELEASE_ON_STOP"):
        return False
    rn = run_number if run_number is not None else lock_run
    if outcome == "promoted":
        record_outcome(base_dir, project_id, True)
        if flags.enabled("OUTER_LOOP_L7_REAL_KILL"):
            reset_kill_attempts(base_dir, project_id)
    elif outcome in ("escalated", "failed", "timeout"):
        record_outcome(base_dir, project_id, False, detail=detail or outcome, run_number=rn)
    if released:
        clear_children(base_dir, project_id)
    return released


def check_wallclock(base_dir: Path, project_id: str) -> None:
    """Raises RailsRefusal('WALLCLOCK') if the project's active run has been
    alive longer than ``OUTER_LOOP_RUN_WALLCLOCK_S``. Called by the
    supervisor loop between harness attempts."""
    limit = config()["run_wallclock_s"]
    lock = get_lock(base_dir, project_id)
    if not lock or limit <= 0:
        return
    started = _parse(lock.get("started_at"))
    if started is None:
        return
    age = (_now() - started).total_seconds()
    if age > limit:
        raise RailsRefusal(
            "WALLCLOCK",
            f"{project_id}/run-{lock.get('run_number')} has been active {age:.0f}s, limit {limit:g}s",
            age_s=round(age),
        )


# ---------------------------------------------------------------------------
# kill counter + child-process registry (Level 7 review C2)
#
# ``kill_run`` used to only free the lock, leaving the harness process running,
# and its once-per-project counter was never reset. Now every confined child
# spawned on behalf of a run is registered (by process-group id) while it runs,
# so the manager can terminate it, and a clean promotion resets the counter.
# ---------------------------------------------------------------------------

_ACTIVE_RUN: contextvars.ContextVar[Optional[tuple[str, str]]] = contextvars.ContextVar("outer_loop_active_run", default=None)


@contextlib.contextmanager
def active_run(base_dir: Path, project_id: str) -> Iterator[None]:
    """Mark the current thread/task as working for ``project_id`` so child
    processes spawned inside are registered for ``kill_run``."""
    token = _ACTIVE_RUN.set((str(base_dir), project_id))
    try:
        yield
    finally:
        _ACTIVE_RUN.reset(token)


def _children_path(base_dir: Path, project_id: str) -> Path:
    return rails_dir(base_dir) / "children" / f"{_safe(project_id)}.json"


def track_child(proc: subprocess.Popen) -> Optional[tuple[str, str]]:
    """Register ``proc`` (a group leader: ``start_new_session=True``) under the
    active run, if any. Returns the key to pass to ``untrack_child``."""
    ctx = _ACTIVE_RUN.get()
    if ctx is None:
        return None
    base_dir, project_id = Path(ctx[0]), ctx[1]
    with _guard(base_dir):
        p = _children_path(base_dir, project_id)
        cur = _read_json(p, [])
        cur.append({"pgid": proc.pid, "at": _iso(_now())})
        _write_json(p, cur)
    return ctx


def untrack_child(ctx: Optional[tuple[str, str]], proc: subprocess.Popen) -> None:
    if ctx is None:
        return
    base_dir, project_id = Path(ctx[0]), ctx[1]
    with _guard(base_dir):
        p = _children_path(base_dir, project_id)
        cur = [c for c in _read_json(p, []) if c.get("pgid") != proc.pid]
        if cur:
            _write_json(p, cur)
        else:
            p.unlink(missing_ok=True)


def clear_children(base_dir: Path, project_id: str) -> None:
    _children_path(Path(base_dir), project_id).unlink(missing_ok=True)


def kill_children(base_dir: Path, project_id: str, *, grace_s: float = 3.0) -> list[dict[str, Any]]:
    """SIGTERM -> grace -> SIGKILL every registered process group of the
    project's run. Returns one record per group."""
    base_dir = Path(base_dir)
    out: list[dict[str, Any]] = []
    for c in _read_json(_children_path(base_dir, project_id), []):
        pgid = int(c.get("pgid", 0))
        if pgid <= 1:
            continue
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            out.append({"pgid": pgid, "result": "already-exited"})
            continue
        except PermissionError:
            out.append({"pgid": pgid, "result": "permission-denied"})
            continue
        deadline = time.monotonic() + grace_s
        alive = True
        while time.monotonic() < deadline and alive:
            try:
                os.killpg(pgid, 0)
                time.sleep(0.05)
            except ProcessLookupError:
                alive = False
        if alive:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pgid, signal.SIGKILL)
            out.append({"pgid": pgid, "result": "killed"})
        else:
            out.append({"pgid": pgid, "result": "terminated"})
    clear_children(base_dir, project_id)
    return out


def _kill_path(base_dir: Path) -> Path:
    return rails_dir(base_dir) / "kill_attempts.json"


def kill_attempts(base_dir: Path) -> dict[str, int]:
    return _read_json(_kill_path(base_dir), {}) if _kill_path(base_dir).is_file() else {}


def bump_kill_attempts(base_dir: Path, project_id: str) -> int:
    with _guard(base_dir):
        ka = kill_attempts(base_dir)
        ka[project_id] = int(ka.get(project_id, 0)) + 1
        _write_json(_kill_path(base_dir), ka)
        return ka[project_id]


def reset_kill_attempts(base_dir: Path, project_id: Optional[str] = None) -> None:
    with _guard(base_dir):
        ka = kill_attempts(base_dir)
        if project_id is None:
            ka = {}
        else:
            ka.pop(project_id, None)
        _write_json(_kill_path(base_dir), ka)


# ---------------------------------------------------------------------------
# process-tree termination (SIGTERM -> grace -> SIGKILL)
# ---------------------------------------------------------------------------

def terminate_process_group(proc: Optional[subprocess.Popen], *, grace_s: float = 5.0) -> str:
    """SIGTERM the process group, wait ``grace_s``, then SIGKILL whatever is
    left. Returns 'already-exited' | 'terminated' | 'killed'. Requires the
    process to have been started with ``start_new_session=True`` (every
    launcher in this package does)."""
    if proc is None or proc.poll() is not None:
        return "already-exited"
    try:
        pgid = os.getpgid(proc.pid)
    except ProcessLookupError:
        return "already-exited"
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return "terminated"
        time.sleep(0.05)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)
    with contextlib.suppress(Exception):
        proc.wait(timeout=5)
    return "killed"


def run_with_deadline(
    cmd: list[str], *, cwd: Path, timeout_s: float, env: Optional[dict[str, str]] = None, grace_s: float = 5.0
) -> subprocess.CompletedProcess:
    """subprocess.run replacement that, on timeout, terminates the whole
    process group with SIGTERM then SIGKILL (``subprocess.run(timeout=)``
    only kills the direct child, orphaning anything it spawned).
    Raises ``subprocess.TimeoutExpired`` after cleanup, like subprocess.run."""
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        stdin=subprocess.DEVNULL, start_new_session=True,
    )
    ctx = track_child(proc)
    try:
        out, err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        terminate_process_group(proc, grace_s=grace_s)
        out, err = proc.communicate()
        raise subprocess.TimeoutExpired(cmd, timeout_s, output=out, stderr=err) from exc
    finally:
        untrack_child(ctx, proc)
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


# ---------------------------------------------------------------------------
# snapshot / heartbeat
# ---------------------------------------------------------------------------

def _project_ids(base_dir: Path) -> list[str]:
    root = Path(base_dir) / "workspace"
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))


def snapshot(base_dir: Path, *, write_heartbeat: bool = False) -> dict[str, Any]:
    """One read-only view of every rail, for the manager / scheduler.

    ``decision`` is ``NO_ACTION`` when nothing may start (paused, WIP full,
    budget spent, or every project blocked), else ``ELIGIBLE`` with the
    list of projects that would be admitted right now. ``reasons`` are
    stable codes, so a scheduled session can log "NO_ACTION: PAUSED"
    instead of improvising.
    """
    base_dir = Path(base_dir)
    cfg = config()
    projects = [p for p in _project_ids(base_dir) if p not in RESERVED_PROJECTS]
    live = [l for l in active_locks(base_dir) if l.get("project_id") not in RESERVED_PROJECTS]
    stale = [l for l in active_locks(base_dir, include_stale=True) if l.get("stale")]
    per_project: dict[str, Any] = {}
    eligible: list[str] = []
    global_reasons: set[str] = set()
    for pid in projects:
        refusals = check_admit(base_dir, pid)
        per_project[pid] = {
            "admit": not refusals,
            "reasons": [r.code for r in refusals],
            "breaker": breaker_state(base_dir, pid),
            "active_run": next((l.get("run_number") for l in live if l.get("project_id") == pid), None),
        }
        if not refusals:
            eligible.append(pid)
        for r in refusals:
            if r.code in ("PAUSED", "WIP_CAP", "DAILY_BUDGET"):
                global_reasons.add(r.code)
    if eligible:
        decision, reasons = "ELIGIBLE", []
    else:
        decision = "NO_ACTION"
        reasons = sorted(global_reasons) or (["NO_PROJECTS"] if not projects else ["ALL_PROJECTS_BLOCKED"])
    snap = {
        "at": _iso(_now()),
        "decision": decision,
        "reasons": reasons,
        "eligible_projects": eligible,
        "paused": pause_info(base_dir),
        "wip": {"active": len(live), "cap": cfg["wip_cap"], "runs": [{k: l.get(k) for k in ("project_id", "run_number", "started_at", "touched_at")} for l in live]},
        "stale_locks": [{k: l.get(k) for k in ("project_id", "run_number", "touched_at")} for l in stale],
        "budget": budget_state(base_dir),
        "projects": per_project,
        "limits": cfg,
        "l7_flags": flags.snapshot(),
        "durable_jobs": jobstore.summary(base_dir),
    }
    if write_heartbeat:
        _write_json(rails_dir(base_dir) / "heartbeat.json", {"at": snap["at"], "decision": decision, "reasons": reasons})
    return snap


def heartbeat(base_dir: Path) -> dict[str, Any]:
    """snapshot() + persist a heartbeat record the digest can check."""
    return snapshot(base_dir, write_heartbeat=True)
