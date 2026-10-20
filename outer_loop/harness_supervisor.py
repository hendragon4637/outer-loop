"""
Closes the copy-paste gap between an unattended opencode stage (see
opencode/) finishing and outer_loop actually resuming with its result.
Deliberately outside the "no logic lives here that doesn't already live
in graph.py/backlog_graph.py/status.py" boundary cli.py's own docstring
draws -- this is harness glue, the same way opencode/ itself is, not a
second implementation of anything in those modules. It imports and
calls outer_loop's own public graph functions rather than reaching
around them.

What it does, per call: spawn the right opencode agent (see
opencode/opencode.json) against the right worktree, under the matching
sandbox.py profile; wait for it to finish; extract its required final
fenced JSON block from stdout; and call the matching resume function
(resume_run / resume_evaluation_plan / northstar_graph.submit_northstar_plan)
with it -- replacing "read the harness's terminal output and paste the
JSON into the control-plane UI by hand" with one function call.

`run_inner_loop_auto`/`run_eval_plan_auto` each resolve exactly one
pause, same as the manual "open opencode, do the step, paste the result
back in" workflow they replace did. `drive_run_to_outcome` is one level
up: given an already-started run sitting at whichever pause it's
currently at, it keeps calling whichever of those two functions the
run's current pause point needs -- across as many await_inner_loop <->
await_evaluation_plan cycles as check_precondition/evaluate's own
translate_spec_delta retry routing produces -- until the run reaches a
real terminal outcome (promoted/escalated) or a `max_retries` budget on
inner-loop attempts is spent. That budget lives here, not in graph.py:
the graph itself has no concept of "give up after N attempts" (nothing
in nodes.py ever triggers the unused "structural_precondition_repeated_
failure" escalation reason state.py already reserves for it) -- it will
retry via translate_spec_delta forever if nothing external stops it.
Spending the budget, or the underlying harness call raising
SupervisorError for any reason (a "blocked" report, a missing binary,
a timeout), both stop the loop by simply returning -- the run stays
exactly where it's paused, same as it would after any single manual
step, ready for a human (or a later call to this same function) to pick
up. This function never starts a fresh *run* against the same backlog
entry after an escalation -- that's a materially bigger decision (is the
backlog entry itself wrong, not just this attempt) than an unattended
retry budget should make on its own; escalation is where this function's
responsibility ends, same as everywhere else in this codebase that stops
and reports rather than guessing past a real decision point.

Independent-fact discipline (see the automation discussion this shipped
from -- fewer things trusted to an LLM's self-report is better whenever
there's an independent, deterministic way to get the same fact):
`commit_sha` for an inner-loop submission comes from `git rev-parse
HEAD` in the worktree itself, never from whatever the harness's own
JSON claims, and a nonzero opencode exit code is treated as a hard
failure rather than something the harness's self-report could talk its
way past.

Parsing caveat, stated plainly: opencode's `--format json` event-stream
shape was not verified against a live opencode process in this
environment -- opencode isn't installed here, and a real run needs
provider credentials this environment doesn't have either (see
opencode.ai/docs/cli/ for the documented shape as of when this was
written). `_extract_final_json()` below is deliberately defensive: it
tries newline-delimited JSON-event parsing first, and falls back to
scanning raw stdout for the last fenced ```json ... ``` block
regardless of whether the event stream parsed cleanly, since every
prompt in opencode/prompts/ requires the agent's own final message to
be exactly one such block either way. Verify this against a real run
on a device that actually has opencode installed before relying on it
unattended -- see scenarios/scenario_5_harness_supervisor.py for how
this is tested here instead: a fake `opencode` stand-in script, the
same "fake harness" pattern scenarios 1 & 2 already use for the coding-
harness side, standing in for a real opencode binary this environment
can't run.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from . import backlog_graph as backlog_graph_mod
from . import data_routing, flags, git_ops, rails
from . import graph as graph_mod
from . import northstar_graph as northstar_graph_mod
from . import sandbox
from . import status as status_mod

_OPENCODE_DIR = Path(__file__).parent / "opencode"
_OPENCODE_CONFIG = _OPENCODE_DIR / "opencode.json"
_DEFAULT_TIMEOUT = 1800.0  # 30 minutes -- generous; a genuinely stuck unattended session
                           # should be caught by this rather than hanging the supervisor forever

# Every default `task` string below is deliberately short and generic --
# the actual, complete work order lives in the system prompt (this
# stage's opencode.json `prompt` file) and the files it tells the agent
# to read, never in this one line. _FOLLOW_SYSTEM_PROMPT is appended to
# each default so that's explicit rather than assumed: a short task
# string competing against 40-70 lines of system prompt has no guarantee
# of being read as "go re-derive all of that yourself" without saying so
# outright. Centralized here, once, so cli.py's own --task defaults
# import these instead of duplicating (and risking drifting from) the
# same literal strings.
_FOLLOW_SYSTEM_PROMPT = (
    " Follow your system prompt's instructions exactly -- it is the complete, "
    "authoritative work order for this session; this one line is not a summary of it "
    "or a replacement for reading it in full."
)

DEFAULT_INNER_LOOP_TASK = "Do the work described in .outer_loop/task_spec.json." + _FOLLOW_SYSTEM_PROMPT
DEFAULT_EVAL_PLAN_RUN_TASK = "Compile the evaluation plan for this run's task_spec." + _FOLLOW_SYSTEM_PROMPT
DEFAULT_EVAL_PLAN_NORTHSTAR_TASK = "Compile the evaluation plan for this north-star audit." + _FOLLOW_SYSTEM_PROMPT
DEFAULT_ELICITATION_TASK = "Draft the next backlog item for this project." + _FOLLOW_SYSTEM_PROMPT


class SupervisorError(Exception):
    """Raised when a run/audit isn't actually paused where expected, or
    the harness's output can't be turned into a valid resume call --
    surfaced as-is rather than guessed past, same fail-fast-and-
    synchronous discipline resume_run's own ArtifactSubmission
    validation already follows."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _opencode_env() -> dict[str, str]:
    """Environment for every supervisor-spawned opencode run.

    Empirically verified (opencode 1.18.31, see probes in the task
    tracker): `opencode run --dir <worktree>` resolves project config
    (and therefore `--agent` definitions) from `--dir`, ignoring the
    child process's cwd -- so the previous `cwd=_OPENCODE_DIR` did
    nothing and every auto leg fell back to the default agent (which
    denies bash). `OPENCODE_CONFIG` pointing at this package's own
    opencode.json makes the custom agents resolve regardless of
    `--dir`, with zero worktree mutation; the global config (model,
    providers) still merges, so nothing else about the run changes."""
    return {**os.environ, "OPENCODE_CONFIG": str(_OPENCODE_CONFIG.resolve())}


def _run_opencode(agent: str, worktree_path: Path, task: str, *, profile: str, timeout: float) -> str:
    """Runs opencode non-interactively against worktree_path, sandboxed
    per `profile`, and returns its raw stdout. Raises SupervisorError on
    a missing binary, a timeout, or a nonzero exit -- none of these get
    silently retried or worked around here; that's a human decision."""
    pinned = os.environ.get("OPENCODE_BINARY")
    if pinned and os.path.isfile(pinned) and os.access(pinned, os.X_OK):
        binary = pinned
    else:
        binary = shutil.which("opencode")
    if binary is None:
        raise SupervisorError(
            "opencode not found: OPENCODE_BINARY is unset or not executable and "
            "no opencode binary on PATH -- see opencode/README.md"
        )
    # Gate 0: every unattended harness spawn passes the PAUSE rail and the
    # data-routing check first. Worktrees are always
    # <base_dir>/worktrees/<project_id>/<label>.
    wt = Path(worktree_path).resolve()
    base_dir, project_id = wt.parents[2], wt.parents[1].name
    try:
        rails.require_not_paused(base_dir, f"spawning opencode agent {agent!r}")
        data_routing.enforce(base_dir, project_id, agent, _OPENCODE_CONFIG)
    except (rails.RailsRefusal, data_routing.DataRoutingRefusal) as exc:
        raise SupervisorError(str(exc)) from exc
    started = time.monotonic()
    try:
        # Hard wall clock: sandboxed_run already passes `timeout` to
        # subprocess.run, which raises TimeoutExpired (and kills only the
        # direct child); surface it as a SupervisorError like every other
        # harness failure instead of letting a raw TimeoutExpired escape.
        # active_run registers the confined child's process group so the
        # manager's kill_run can actually terminate it (review C2).
        with rails.active_run(base_dir, project_id):
            result = sandbox.sandboxed_run(
                [binary, "run", "--agent", agent, "--dir", str(worktree_path), "--format", "json", task],
                cwd=_OPENCODE_DIR,
                profile=profile,
                timeout=timeout,
                env=sandbox.scrub_env(_opencode_env()),
            )
    except subprocess.TimeoutExpired as exc:
        raise SupervisorError(f"opencode --agent {agent} timed out after {timeout:g}s") from exc
    finally:
        try:
            rails.charge(base_dir, harness_seconds=time.monotonic() - started)
        except OSError:
            pass
    if result.returncode != 0:
        raise SupervisorError(
            f"opencode --agent {agent} exited {result.returncode}:\n"
            f"{(result.stdout or '')[-2000:]}\n{(result.stderr or '')[-2000:]}"
        )
    return result.stdout or ""


_FENCED_JSON_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)


def _iter_top_level_json_values(buf: str):
    """Yields every top-level JSON value in buf via raw_decode, whatever
    line breaks the event stream uses -- single-line JSONL or
    pretty-printed multi-line events alike. Narrative (non-JSON) bytes
    between events are skipped, not parsed."""
    decoder = json.JSONDecoder()
    idx, n = 0, len(buf)
    while idx < n:
        open_brace = buf.find("{", idx)
        open_bracket = buf.find("[", idx)
        if open_brace == -1:
            nxt = open_bracket
        elif open_bracket == -1:
            nxt = open_brace
        else:
            nxt = min(open_brace, open_bracket)
        if nxt == -1:
            return
        try:
            value, end = decoder.raw_decode(buf, nxt)
        except json.JSONDecodeError:
            idx = nxt + 1
            continue
        yield value
        idx = end if end > nxt else nxt + 1


def _collect_fenced_blobs(value: Any) -> list[str]:
    """Recursively collects every string nested anywhere inside a decoded
    event that could carry the agent's final message -- any depth, any
    key name, not just top-level text/content/message."""
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, str):
            if "```json" in node:
                found.append(node)
        elif isinstance(node, dict):
            for sub in node.values():
                walk(sub)
        elif isinstance(node, list):
            for sub in node:
                walk(sub)

    walk(value)
    return found


def _extract_final_json(raw_stdout: str) -> dict:
    """See module docstring's parsing caveat."""
    decoded_blobs: list[str] = []
    for event in _iter_top_level_json_values(raw_stdout):
        decoded_blobs.extend(_collect_fenced_blobs(event))

    # Decoded payloads first (newest event first -- their escapes are
    # already resolved, so the fenced regex sees real quotes/newlines),
    # raw stdout last as the bare-fence fallback.
    for blob in [*reversed(decoded_blobs), raw_stdout]:
        matches = _FENCED_JSON_RE.findall(blob)
        for match in reversed(matches):
            try:
                return json.loads(match)
            except json.JSONDecodeError:
                continue
    raise SupervisorError(
        "could not find a fenced ```json block in opencode's output -- see "
        "harness_supervisor.py's parsing caveat; raw output follows:\n" + raw_stdout[-4000:]
    )


def run_inner_loop_auto(
    base_dir: Path,
    project_id: str,
    run_number: int,
    *,
    task: str = DEFAULT_INNER_LOOP_TASK,
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict:
    """Drives one await_inner_loop pause end to end: spawns
    inner-loop-auto against the run's worktree (sandbox.WORKTREE_WRITE),
    derives commit_sha independently, and calls resume_run. Raises
    SupervisorError if the run isn't actually paused at
    await_inner_loop, or if the harness reported "blocked" rather than
    "done" -- that's not a bug to route around, it's the harness doing
    exactly what opencode/prompts/inner_loop_auto.txt asked."""
    graph = graph_mod.build_graph(graph_mod.build_checkpointer(str(base_dir / "checkpoints.db")))
    config = {"configurable": {"thread_id": f"{project_id}/run-{run_number}", "base_dir": str(base_dir)}}
    snapshot = graph.get_state(config)
    if not snapshot.next or snapshot.next[0] != "await_inner_loop":
        raise SupervisorError(f"{project_id}/run-{run_number} is not paused at await_inner_loop right now")
    worktree_path = Path(snapshot.values["worktree_path"])

    stdout = _run_opencode("inner-loop-auto", worktree_path, task, profile=sandbox.WORKTREE_WRITE, timeout=timeout)
    report = _extract_final_json(stdout)

    if report.get("status") == "blocked":
        raise SupervisorError(f"inner-loop-auto reported blocked: {report.get('summary', '(no summary given)')}")

    commit_sha = git_ops.get_commit_sha(worktree_path)  # independently derived -- see module docstring
    submission = {
        "harness_used": "opencode:inner-loop-auto",
        "commit_sha": commit_sha,
        "inner_loop_gate_status": report.get("inner_loop_gate_status", "failed"),
        "submitted_at": _now(),
    }
    return graph_mod.resume_run(graph, config, submission)


def run_eval_plan_auto(
    base_dir: Path,
    project_id: str,
    run_number: int,
    *,
    task: str = DEFAULT_EVAL_PLAN_RUN_TASK,
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict:
    """Drives one await_evaluation_plan pause end to end: spawns
    eval-plan-auto-run (sandbox.GRADER_READONLY -- see that profile's
    nesting caveat in sandbox.py if this stage's own investigation
    brings up a live artifact) and calls resume_evaluation_plan."""
    graph = graph_mod.build_graph(graph_mod.build_checkpointer(str(base_dir / "checkpoints.db")))
    config = {"configurable": {"thread_id": f"{project_id}/run-{run_number}", "base_dir": str(base_dir)}}
    snapshot = graph.get_state(config)
    if not snapshot.next or snapshot.next[0] != "await_evaluation_plan":
        raise SupervisorError(f"{project_id}/run-{run_number} is not paused at await_evaluation_plan right now")
    worktree_path = Path(snapshot.values["worktree_path"])

    stdout = _run_opencode(
        "eval-plan-auto-run", worktree_path, task, profile=sandbox.GRADER_READONLY, timeout=timeout
    )
    plan = _extract_final_json(stdout)
    plan.pop("unresolved", None)  # supervisor-facing only -- not part of EvaluationPlan's own schema
    return graph_mod.resume_evaluation_plan(graph, config, plan)


def run_northstar_eval_plan_auto(
    base_dir: Path,
    project_id: str,
    audit_id: str,
    *,
    task: str = DEFAULT_EVAL_PLAN_NORTHSTAR_TASK,
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict:
    """Audit-side equivalent of run_eval_plan_auto -- same shape, just
    the north-star graph/config construction (mirrors mcp_server.py's
    _get_northstar_graph/_northstar_config, which are module-private
    there so reconstructed here rather than imported)."""
    ng = northstar_graph_mod.build_northstar_graph(
        northstar_graph_mod.build_northstar_checkpointer(str(base_dir / "northstar.db"))
    )
    config = {"configurable": {"thread_id": f"{project_id}/northstar-{audit_id}", "base_dir": str(base_dir)}}
    snapshot = ng.get_state(config)
    if not snapshot.next or snapshot.next[0] != "await_northstar_plan":
        raise SupervisorError(f"{project_id}/{audit_id} is not paused at await_northstar_plan right now")
    worktree_path = Path(snapshot.values["audit_worktree_path"])  # NOT workspace_path -- see state.NorthStarAuditState

    stdout = _run_opencode(
        "eval-plan-auto-northstar", worktree_path, task, profile=sandbox.GRADER_READONLY, timeout=timeout
    )
    plan = _extract_final_json(stdout)
    plan.pop("unresolved", None)
    if "source_commit" not in plan:
        plan["source_commit"] = snapshot.values.get("source_commit")
    return northstar_graph_mod.submit_northstar_plan(ng, config, plan)


def run_elicitation_auto(
    base_dir: Path,
    draft_id: str,
    *,
    project_id: Optional[str] = None,
    task: str = DEFAULT_ELICITATION_TASK,
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict:
    """Drives one await_elicitation pause end to end: spawns
    elicitation-auto (sandbox.GRADER_READONLY, against a disposable
    checkout of master -- see git_ops.create_readonly_worktree, never the
    project's own live workspace) and calls supply_elicitation. Raises
    SupervisorError if the draft session isn't actually paused at
    await_elicitation right now, or if the agent reports "blocked" --
    same shape as run_inner_loop_auto's own blocked handling.

    `draft_id` is backlog_graph.start_backlog_draft's own returned
    thread_id -- unlike a run's `run_number`, a backlog-draft session's
    thread_id carries a random suffix chosen at start time, so it can't
    be reconstructed from project_id alone the way _run_config/
    _northstar_config are; the caller (run_bootstrap_cycle below, or
    the `draft auto-elicit` CLI/MCP entry point) is the one holding onto
    it, same as a human driving `draft elicit` by hand already has to.

    This is never reachable for await_north_star: that pause only exists
    for a project's plain-string-north-star legacy path (backlog_nodes.
    await_north_star). run_bootstrap_cycle always sets a structured north
    star directly via backlog_graph.update_north_star first, so a fresh
    draft session for it is always already past that pause by the time
    this function is called -- if it isn't, that is a genuine precondition
    violation, surfaced as SupervisorError rather than silently handled
    here (this function does not know how to invent a legacy plain-string
    north star, and shouldn't guess one)."""
    bg = backlog_graph_mod.build_backlog_graph(
        backlog_graph_mod.build_backlog_checkpointer(str(base_dir / "backlog.db"))
    )
    config: dict[str, Any] = {"configurable": {"thread_id": draft_id, "base_dir": str(base_dir)}}
    snapshot = bg.get_state(config)
    if not snapshot.next or snapshot.next[0] != "await_elicitation":
        raise SupervisorError(f"{draft_id} is not paused at await_elicitation right now")
    pid = project_id or snapshot.values.get("project_id")
    if not pid:
        raise SupervisorError(f"{draft_id}'s project_id could not be determined from its own checkpointed state")

    scratch_worktree = git_ops.create_readonly_worktree(base_dir, pid, f"elicit-{uuid4().hex[:8]}")
    stdout = _run_opencode("elicitation-auto", scratch_worktree, task, profile=sandbox.GRADER_READONLY, timeout=timeout)
    report = _extract_final_json(stdout)

    if report.get("status") == "blocked":
        raise SupervisorError(f"elicitation-auto reported blocked: {report.get('summary', '(no summary given)')}")

    return backlog_graph_mod.supply_elicitation(
        bg, config,
        new_personas=report.get("new_personas") or [],
        task_spec_draft=report["task_spec_draft"],
    )


_DRIVABLE_STAGES = ("await_inner_loop", "await_evaluation_plan")


def drive_run_to_outcome(
    base_dir: Path,
    project_id: str,
    run_number: int,
    *,
    max_retries: int = 3,
    inner_loop_task: str = DEFAULT_INNER_LOOP_TASK,
    eval_plan_task: str = DEFAULT_EVAL_PLAN_RUN_TASK,
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict:
    """Drives an already-started run from wherever it's currently paused
    all the way to a terminal outcome (promoted/escalated), or until this
    call decides to stop and hand control back to a human -- see the
    module docstring for why that budget lives here rather than in
    graph.py. Assumes the run was already started (graph.start_run /
    the `run start` CLI command / mcp_server.run_start) -- same
    assumption run_inner_loop_auto/run_eval_plan_auto already make, just
    applied across however many of their calls this run's own retry
    routing needs.

    `max_retries` counts await_inner_loop harness invocations for this
    run, including the first one -- i.e. how many separate coding-agent
    attempts get spawned before this function stops rather than keep
    retrying. await_evaluation_plan invocations are never counted
    against it: compiling a plan is cheap, read-only investigation, not
    a coding attempt, and a run can legitimately need a fresh plan after
    every retry (see nodes.translate_spec_delta's own comment on why a
    stale plan is cleared on every spec-delta) without that costing any
    of the coding budget.

    Returns a dict shaped one of three ways -- callers should branch on
    `status`, not guess from what other keys are present:

      - {"status": "finished", "outcome": "promoted" | "escalated",
         "attempts": <int>} -- the run reached a real terminal outcome.
      - {"status": "stopped", "reason": <str>, "paused_at": <stage>,
         "attempts": <int>} -- max_retries was spent, or a harness call
        raised SupervisorError (a "blocked" report, a missing binary, a
        timeout) -- the run is left exactly where it's paused, untouched,
        the same as after any single manual resume step. Not an
        exception: spending a retry budget or a harness declining to
        guess is an expected, honest outcome here, not a bug to raise
        past the caller.

    Raises SupervisorError only for something this function genuinely
    can't make sense of: the run isn't paused at all when this is first
    called (nothing to drive), or it's paused somewhere neither
    run_inner_loop_auto nor run_eval_plan_auto knows how to resume --
    which would mean this graph grew a third interrupt stage this
    function hasn't been taught about, not a normal runtime condition."""
    base_dir = Path(base_dir)
    graph = graph_mod.build_graph(graph_mod.build_checkpointer(str(base_dir / "checkpoints.db")))
    config = {"configurable": {"thread_id": f"{project_id}/run-{run_number}", "base_dir": str(base_dir)}}

    snapshot = graph.get_state(config)
    if not snapshot.next:
        return {"status": "finished", "outcome": snapshot.values.get("outcome"), "attempts": 0}

    attempts = 0
    rails.begin_attempt(base_dir, project_id, run_number)
    while True:
        snapshot = graph.get_state(config)
        if not snapshot.next:
            return {"status": "finished", "outcome": snapshot.values.get("outcome"), "attempts": attempts}

        stage = snapshot.next[0]

        # Gate 0 rails, checked between every harness attempt: PAUSE stops
        # the loop without counting as a failure; the per-run wall clock
        # releases the lock and feeds the circuit breaker.
        try:
            rails.require_not_paused(base_dir, f"driving {project_id}/run-{run_number}")
            rails.check_wallclock(base_dir, project_id)
        except rails.RailsRefusal as exc:
            if exc.code == "WALLCLOCK":
                rails.release_run(base_dir, project_id, outcome="timeout", detail=str(exc), run_number=run_number)
            return {"status": "stopped", "reason": str(exc), "rail": exc.code, "paused_at": stage, "attempts": attempts}

        if stage not in _DRIVABLE_STAGES:
            raise SupervisorError(
                f"{project_id}/run-{run_number} is paused at {stage!r}, which drive_run_to_outcome doesn't "
                "know how to resume -- only await_inner_loop/await_evaluation_plan are handled"
            )

        if stage == "await_inner_loop":
            if attempts >= max_retries:
                _stop_failed(base_dir, project_id, run_number, f"max_retries ({max_retries}) spent")
                return {
                    "status": "stopped",
                    "reason": f"max_retries ({max_retries}) spent on await_inner_loop attempts",
                    "paused_at": "await_inner_loop",
                    "attempts": attempts,
                }
            attempts += 1
            try:
                run_inner_loop_auto(base_dir, project_id, run_number, task=inner_loop_task, timeout=timeout)
            except SupervisorError as exc:
                if "PAUSED" not in str(exc):  # a PAUSE refusal is not a failure of the run
                    _stop_failed(base_dir, project_id, run_number, str(exc))
                return {"status": "stopped", "reason": str(exc), "paused_at": "await_inner_loop", "attempts": attempts}
        else:  # await_evaluation_plan
            try:
                run_eval_plan_auto(base_dir, project_id, run_number, task=eval_plan_task, timeout=timeout)
            except SupervisorError as exc:
                if "PAUSED" not in str(exc):
                    _stop_failed(base_dir, project_id, run_number, str(exc))
                return {
                    "status": "stopped",
                    "reason": str(exc),
                    "paused_at": "await_evaluation_plan",
                    "attempts": attempts,
                }


def _stop_failed(base_dir: Path, project_id: str, run_number: int, detail: str) -> None:
    """The supervisor gives up on a run for a reason other than PAUSE.

    Before Level 7 review C3 this only fed the breaker and left the run lock
    held until its 6 h TTL, so the project looked "active" (and counted
    against the WIP cap) with nothing running. Now the lock is released too,
    and the breaker is fed once for this run (``release_run`` is
    idempotent per run number)."""
    if flags.enabled("OUTER_LOOP_L7_RELEASE_ON_STOP"):
        rails.release_run(base_dir, project_id, outcome="failed", detail=detail, run_number=run_number)
    else:
        rails.record_outcome(base_dir, project_id, False, detail=detail)


def _next_run_number(base_dir: Path, project_id: str) -> int:
    """Same scan cli.py's and mcp_server.py's own private helpers of the
    same name already do -- duplicated here rather than imported, same
    "reconstruct rather than reach into another module's private helper"
    convention run_northstar_eval_plan_auto's own docstring already
    states for _northstar_config."""
    root = base_dir / "worktrees" / project_id
    if not root.exists():
        return 1
    nums = []
    for p in root.iterdir():
        if p.is_dir() and p.name.startswith("run-"):
            try:
                nums.append(int(p.name.split("run-", 1)[1]))
            except ValueError:
                continue
    return (max(nums) + 1) if nums else 1


def run_audit_only(
    base_dir: Path,
    project_id: str,
    *,
    northstar_eval_plan_task: str = DEFAULT_EVAL_PLAN_NORTHSTAR_TASK,
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict:
    """Triggers one fresh north-star audit for project_id and drives it to
    completion -- real findings (or a real error.json) landed on disk --
    then stops. Never writes a FindingReview itself, same boundary run_
    bootstrap_cycle's own docstring already draws: auto-tagging a finding
    is a real judgment call, out of scope for this function same as it's
    out of scope there.

    This is the audit leg run_bootstrap_cycle itself calls when it
    decides to audit (see that function's `run_audit`/
    `run_audit_probability`) -- pulled out on its own so it can also be
    triggered directly, independent of any elicit-run cycle: this is the
    "audit-first" scheduled-cycle entry point (trigger a fresh audit,
    have it reviewed immediately by whoever/whatever is driving that
    cycle, then use the review to inform the next elicitation) -- see the
    two-cycle-script design discussion this shipped from. Deliberately
    does not review anything itself; the invariant that keeps that
    two-script design from chaining into an infinite loop is that
    reviewing only ever happens as the very first step of a caller's own
    audit-first cycle, on the audit *that cycle itself* just triggered by
    calling this function -- never automatically inside this function,
    and never as a side effect of run_bootstrap_cycle's own optional
    audit leg.

    Returns {"status": "audited", "audit_id": <str>, "audit": <dict>} --
    "audit" is that one audit's own status.list_audits_for_project entry
    (status/passed/total/score/as_of). Raises SupervisorError/ValueError/
    FileNotFoundError for anything the audit leg itself raises -- not
    caught and turned into a status here, same split run_bootstrap_cycle
    and drive_run_to_outcome already follow."""
    base_dir = Path(base_dir)
    ng = northstar_graph_mod.build_northstar_graph(
        northstar_graph_mod.build_northstar_checkpointer(str(base_dir / "northstar.db"))
    )
    ns_result, ns_config = northstar_graph_mod.start_northstar_audit(ng, project_id=project_id, base_dir=base_dir)
    audit_id = ns_config["metadata"]["audit_id"]
    if northstar_graph_mod.is_paused(ns_result):
        run_northstar_eval_plan_auto(base_dir, project_id, audit_id, task=northstar_eval_plan_task, timeout=timeout)
    # else: resolve_plan_reuse already resolved every criterion from a
    # prior audit's locked plan entries and evaluate_northstar already
    # ran to completion inside start_northstar_audit's own graph.invoke
    # call above -- see northstar_graph.resolve_plan_reuse's own
    # docstring for when this happens on a recurring project.

    audits = status_mod.list_audits_for_project(base_dir, project_id)
    audit_summary = next((a for a in audits if a["audit_id"] == audit_id), None)
    return {"status": "audited", "audit_id": audit_id, "audit": audit_summary}


def run_from_backlog_entry(
    base_dir: Path,
    project_id: str,
    task_spec_id: str,
    *,
    inner_loop_task: str = DEFAULT_INNER_LOOP_TASK,
    eval_plan_task: str = DEFAULT_EVAL_PLAN_RUN_TASK,
    northstar_eval_plan_task: str = DEFAULT_EVAL_PLAN_NORTHSTAR_TASK,
    max_retries: int = 3,
    timeout: float = _DEFAULT_TIMEOUT,
    run_audit: Optional[bool] = None,
    run_audit_probability: float = 0.3,
    enable_evaluation_plan: bool = True,
) -> dict:
    """The "run it, then maybe audit it" half of run_bootstrap_cycle,
    pulled out on its own so elicitation is genuinely swappable: a caller
    who already has a drafted, run-ready backlog entry -- from opencode's
    elicitation-auto (run_elicitation_auto, run_bootstrap_cycle's own
    default), from a live draft_start/draft_elicit session driven by a
    human or by Claude Desktop itself reading real project state and
    drafting live (no opencode involved at all), or from anything else
    that ends in a real BacklogEntry committed to disk -- calls this
    directly instead of going through run_bootstrap_cycle's own baked-in
    opencode elicitation leg. run_bootstrap_cycle itself is just one
    caller of this function now, not the only way to reach it.

    task_spec_id must already exist in project_id's backlog (see
    backlog_graph.start_backlog_draft/supply_elicitation, or the
    `draft_start`/`draft_elicit` MCP tools/CLI commands) -- this function
    only ever reads it. graph.start_run's own lookup is what actually
    validates this (raises FileNotFoundError if missing, same as always);
    the backlog entry is read back once more afterward purely to include
    in this function's own return dict, not re-validated a second time.

    `run_audit`/`run_audit_probability`/`enable_evaluation_plan` are
    identical in meaning to run_bootstrap_cycle's own same-named
    parameters -- see that function's docstring for the full explanation
    of the probabilistic audit decision and the evaluation-plan default.

    Returns the same `status`-keyed dict shape run_bootstrap_cycle
    documents ("audited" / "run_promoted_no_audit" / "run_not_promoted"),
    minus the "note" key -- nothing here ever invents or ignores a
    north_star, that's run_bootstrap_cycle's own concern, one level up.
    Raises SupervisorError/FileNotFoundError for anything the run/audit
    legs themselves raise, same split as everywhere else in this module."""
    base_dir = Path(base_dir)
    workspace_path = base_dir / "workspace" / project_id
    backlog_path = workspace_path / git_ops.OUTER_LOOP_DIR / "backlog" / f"{task_spec_id}.json"

    run_number = _next_run_number(base_dir, project_id)
    g = graph_mod.build_graph(graph_mod.build_checkpointer(str(base_dir / "checkpoints.db")))
    graph_mod.start_run(
        g, project_id=project_id, run_number=run_number, base_dir=base_dir,
        task_spec_id=task_spec_id, enable_evaluation_plan=enable_evaluation_plan,
    )
    # start_run's own lookup already validated task_spec_id exists (and
    # raised FileNotFoundError otherwise) -- safe to read back here.
    backlog_entry = json.loads(backlog_path.read_text())

    run_outcome = drive_run_to_outcome(
        base_dir, project_id, run_number, max_retries=max_retries,
        inner_loop_task=inner_loop_task, eval_plan_task=eval_plan_task, timeout=timeout,
    )

    cycle: dict[str, Any] = {
        "project_id": project_id,
        "backlog_entry": backlog_entry,
        "run_number": run_number,
        "run_outcome": run_outcome,
    }

    promoted = run_outcome.get("status") == "finished" and run_outcome.get("outcome") == "promoted"
    if not promoted:
        cycle["status"] = "run_not_promoted"
        return cycle

    decided_run_audit = run_audit if run_audit is not None else (random.random() < run_audit_probability)
    cycle["audit_decided"] = decided_run_audit
    if not decided_run_audit:
        cycle["status"] = "run_promoted_no_audit"
        return cycle

    audit_result = run_audit_only(base_dir, project_id, northstar_eval_plan_task=northstar_eval_plan_task, timeout=timeout)
    cycle.update(audit_result)  # status="audited", audit_id, audit
    return cycle


def run_bootstrap_cycle(
    base_dir: Path,
    project_id: str,
    *,
    north_star: Optional[dict] = None,
    elicitation_task: str = DEFAULT_ELICITATION_TASK,
    inner_loop_task: str = DEFAULT_INNER_LOOP_TASK,
    eval_plan_task: str = DEFAULT_EVAL_PLAN_RUN_TASK,
    northstar_eval_plan_task: str = DEFAULT_EVAL_PLAN_NORTHSTAR_TASK,
    max_retries: int = 3,
    timeout: float = _DEFAULT_TIMEOUT,
    run_audit: Optional[bool] = None,
    run_audit_probability: float = 0.3,
    enable_evaluation_plan: bool = True,
) -> dict:
    """One full invent-elicit-run-audit cycle -- the mechanical half of
    the "gather experience data" bootstrap flow. Deliberately stops the
    moment a north-star audit finishes with real findings on disk: it
    never writes a FindingReview itself. Auto-tagging a finding is a real
    judgment call (see calibration.py's auto/human split and status.
    get_operator_score's own docstring for why that split exists at all)
    -- this function's job ends at "here are real findings, ready to be
    reviewed," the same boundary drive_run_to_outcome already draws at
    "here is a terminal outcome" rather than deciding what it means.

    project_id may be brand-new or already on file:

      - new (workspace/<project_id>/ doesn't exist yet): `north_star` is
        required -- a full structured NorthStar dict (state.NorthStar),
        invented by the caller, with at least one acceptance_criteria
        entry (northstar_graph.start_northstar_audit refuses an audit
        otherwise). This function calls graph.init_project and
        backlog_graph.update_north_star with it before drafting.
      - existing (a recurring bootstrap project): `north_star`, if given,
        is ignored -- never silently discarded (it's echoed back in the
        returned dict's "note"), but never overwritten either.
        update_north_star's own docstring already calls overwriting "a
        deliberate act"; a recurring cycle re-using an existing project
        has no business making that call on the caller's behalf.

    The trailing audit leg (run_audit_only, called only after the run is
    promoted) is optional and, by default, probabilistic -- a real
    north-star audit can take a while (a fresh eval-plan compile plus a
    full evaluate_northstar pass), so a "forward cycle" (this function's
    own scheduled-automation role -- see the two-cycle-script design this
    shipped from: a "forward cycle" that starts from project-init/
    elicitation and never reviews anything, vs. a separate "audit-first
    cycle" that starts by triggering *and immediately reviewing* a fresh
    audit) doesn't always want to pay that cost:

      - `run_audit=None` (the default): the decision is randomized --
        `random.random() < run_audit_probability` (default probability
        0.3). Deterministic callers (tests, or a caller that already
        knows it wants an audit this time) should pass an explicit
        True/False instead of relying on the coin flip.
      - `run_audit=True`/`False`: forces the decision, `run_audit_
        probability` is ignored.

    `enable_evaluation_plan` (default True, same default graph.start_run
    itself now carries as of v3 -- see that function's own docstring and
    cli.py's --disable-evaluation-plan) is passed straight through to the
    run leg's own graph.start_run call: pass False for the old, pre-v3,
    always-full-agentic-pass behavior on runs this cycle starts. Has no
    effect on the audit leg -- a north-star audit always compiles its own
    evaluation plan (run_northstar_eval_plan_auto), unconditionally,
    unrelated to this flag.

    Whatever the source, the decision is echoed back in the returned
    dict's "audit_decided" key (bool) so a caller can always tell which
    way it went without guessing from `status` alone.

    Returns a dict with a `status` field -- branch on that, not on which
    other keys are present, same contract drive_run_to_outcome's own
    return value already follows:

      - "audited": the cycle ran all the way through a north-star audit
        (via run_audit_only) with real findings (or a real error.json) on
        disk. Keys: project_id, backlog_entry, run_number, run_outcome
        (drive_run_to_outcome's own dict), audit_decided (True), audit_id,
        audit (that one audit's entry from status.list_audits_for_project
        -- status/passed/total/score/as_of).
      - "run_promoted_no_audit": the run was promoted but the audit leg
        was skipped this cycle (the run_audit decision -- random or
        forced -- came out False). Nothing was reviewed and nothing new
        was triggered beyond the run itself; a later audit-first cycle
        (run_audit_only, or another run_bootstrap_cycle call) can always
        pick this project up later. Keys: project_id, backlog_entry,
        run_number, run_outcome, audit_decided (False).
      - "run_not_promoted": the run reached a terminal outcome other than
        "promoted" (i.e. "escalated"), or drive_run_to_outcome itself
        gave up (max_retries spent, or a harness call failed) -- either
        way nothing new landed on master, so the run_audit decision was
        never even made (no audit_decided key). Keys: project_id,
        backlog_entry, run_number, run_outcome.

    Raises SupervisorError/ValueError/FileNotFoundError for anything the
    elicitation/run/audit legs themselves raise -- not caught and turned
    into a status here, same "raise for what can't be made sense of,
    return a status for a real, expected outcome" split drive_run_to_
    outcome already follows."""
    base_dir = Path(base_dir)
    workspace_path = base_dir / "workspace" / project_id
    note: Optional[str] = None

    if not workspace_path.exists():
        if north_star is None:
            raise ValueError(
                f"{project_id} doesn't exist yet -- a brand-new bootstrap project needs a "
                "north_star (a full structured NorthStar dict, state.NorthStar) to invent it from"
            )
        graph_mod.init_project(base_dir, project_id)
        backlog_graph_mod.update_north_star(base_dir, project_id, north_star)
    elif north_star is not None:
        note = f"{project_id} already exists -- the supplied north_star was ignored, not overwritten"

    bg = backlog_graph_mod.build_backlog_graph(
        backlog_graph_mod.build_backlog_checkpointer(str(base_dir / "backlog.db"))
    )
    result, config = backlog_graph_mod.start_backlog_draft(bg, project_id=project_id, base_dir=base_dir)
    draft_id = config["configurable"]["thread_id"]
    if backlog_graph_mod.is_paused(result) and bg.get_state(config).next[0] == "await_north_star":
        raise SupervisorError(
            f"{draft_id} paused at await_north_star -- {project_id} has no structured north_star.json "
            "on file even though this function either just wrote one or found the project pre-existing; "
            "this shouldn't happen for a project reached through run_bootstrap_cycle"
        )
    elicit_result = run_elicitation_auto(base_dir, draft_id, project_id=project_id, task=elicitation_task, timeout=timeout)
    backlog_entry = elicit_result["backlog_entry"]

    # The run+audit half is identical to run_from_backlog_entry's own job
    # -- delegate rather than duplicate it here. This function's only
    # remaining responsibility, beyond that delegation, is everything
    # above this line: inventing/reusing project_id and driving opencode's
    # elicitation-auto to actually produce backlog_entry in the first
    # place. A caller with its own already-drafted backlog_entry (a live
    # draft_start/draft_elicit session, human or Claude-driven, no
    # opencode involved) skips straight to run_from_backlog_entry instead
    # of coming through this function at all.
    cycle = run_from_backlog_entry(
        base_dir, project_id, backlog_entry["task_spec_id"],
        inner_loop_task=inner_loop_task, eval_plan_task=eval_plan_task,
        northstar_eval_plan_task=northstar_eval_plan_task, max_retries=max_retries, timeout=timeout,
        run_audit=run_audit, run_audit_probability=run_audit_probability,
        enable_evaluation_plan=enable_evaluation_plan,
    )
    if note:
        cycle["note"] = note
    return cycle
