"""Unattended autonomy daemon (timer-driven, idempotent, flag OFF by default).

Each tick advances every Executor chain exactly one safe step:
  Executor done + valid report -> preflight -> role/methodology receipts -> AUTHENTICATED handoff (HTTP MCP bearer)
  -> deterministic gate -> policy-authorized exact-SHA merge;
  Executor incomplete / gate FAIL -> bounded automatic continuation or repair run;
  budget exhausted / policy problems -> durable escalation record + Plannotator notice (never a merge).
Every transition is claimed in the sqlite ledger, so duplicate ticks, restarts and crashes cannot double-act.
"""
from __future__ import annotations

import argparse
import re
import shutil
from datetime import timedelta
import asyncio
import json
import os
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

from . import autonomous_preflight_v1 as pre, executor_lifecycle_vnext as lv, executor_vnext as exv
from . import autonomy_controller_v1 as ctl, autonomy_lifecycle_v1 as lc, autonomy_policy_v1 as pol, autonomy_policy_store_v1 as pstore
from . import graph as G, jobstore, role_receipts_v1 as rr, attempt_ledger_v1 as attempts
from .executor_evidence import EvidenceRun

TERMINAL_JOB = ("done", "failed", "dead", "error")
HANDOFF_TIMEOUT_S = 900
MAX_CONTINUES = 3


def _audit(base: Path, rec: dict[str, Any]) -> None:
    d = base / ".autonomy"
    d.mkdir(mode=0o700, exist_ok=True)
    with open(d / "daemon.jsonl", "a") as fh:
        fh.write(json.dumps({"at": time.time(), **rec}, default=str) + "\n")


def mcp_handoff(url: str, token: str) -> Callable[..., dict[str, Any]]:
    """Authenticated handoff channel: the MCP server derives the factory-builder identity from the bearer token."""
    async def call(kw: dict[str, Any]) -> dict[str, Any]:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client
        # check_precondition (install + make test + repo digest in the sandbox) runs inside this request: allow it to finish.
        # Closing the session early would cancel the server mid-node and strand the run.
        async with streamablehttp_client(url, headers={"Authorization": f"Bearer {token}"}, timeout=timedelta(seconds=HANDOFF_TIMEOUT_S),
                                         sse_read_timeout=timedelta(seconds=HANDOFF_TIMEOUT_S)) as (r, w, _):
            async with ClientSession(r, w, read_timeout_seconds=timedelta(seconds=HANDOFF_TIMEOUT_S)) as s:
                await s.initialize()
                res = await s.call_tool("executor_vnext_lifecycle_handoff", kw, read_timeout_seconds=timedelta(seconds=HANDOFF_TIMEOUT_S))
                text = "".join(getattr(c, "text", "") for c in res.content)  # full reply, never truncated
                if res.isError:
                    raise ValueError("MCP handoff rejected: " + text[:500])
                return json.loads(text)

    def fn(base: Path, job_id: str, **k: Any) -> dict[str, Any]:
        keys = ("gate", "expected_commit_sha", "gate_evidence_ref", "approval_ref", "evidence_manifest_sha256", "workflow_receipt")
        return asyncio.run(call({"job_id": job_id, **{x: k[x] for x in keys}}))
    return fn


def _chains(base: Path) -> dict[tuple[str, str], list[dict[str, Any]]]:
    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for j in sorted(jobstore.list_jobs(base, 2000), key=lambda r: r["created_at"]):
        if j["tool"] == "executor_vnext_run" and j["args"].get("target", "").startswith("run-"):
            out.setdefault((j["args"]["project_id"], j["args"]["target"]), []).append(j)
    return out


def _attempts(base: Path, project: str) -> int:
    """One shared budget: automatic Executor attempts and gate/precondition failures count together (max, not sum)."""
    return attempts.used(base, project)


_CRIT = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,15}$")
_BASE_RUN = re.compile(r"^(.*?)(?:-a\d+)?$")
CODES = ("EXECUTOR_INCOMPLETE", "EXECUTOR_FAILED", "GATE_FAILED", "PRECONDITION_FAILED") + exv.FAILURE_TYPES


def _note(code: str, criteria: list[str] | None = None) -> str:
    """Deterministic, untrusted-text-free continuation note: fixed code + validated criterion ids only."""
    ids = [c for c in (criteria or []) if isinstance(c, str) and _CRIT.fullmatch(c)][:12]
    return f"reason_code={code}" + (f"; failed_criteria={','.join(ids)}" if ids else "")


def _notify(base: Path, job: dict[str, Any], text: str, key: str) -> None:
    try:
        from .executor_evidence import _plannotator
        _plannotator(shutil.which("plannotator") or "/home/aipc/.local/bin/plannotator", "outer-loop-autonomy", "send_message",
                     {"reply_to": job["args"]["thread_id"], "body": text, "idempotency_key": key})
    except Exception as exc:  # notification is best-effort; the audit log and ledger are the record
        _audit(base, {"event": "notify_failed", "error": str(exc)[:200]})


def _enqueue_next(base: Path, latest: dict[str, Any], policy: dict[str, Any], *, target: str, note: str, enqueue_fn,
                  max_turns: int | None = None) -> dict[str, Any]:
    """Bounded automatic continuation/repair: new run_id bound to a re-issued goal contract; budget in the signed policy."""
    project, args = latest["args"]["project_id"], latest["args"]
    n = _attempts(base, project) + 1
    if n > policy["budget"]["max_repair_attempts"]:
        with closing(ctl._db(base)) as conn:  # escalate exactly once; later ticks are silent no-ops
            first = ctl._claim(conn, (project, latest["args"]["run_id"], "-", "-"), "escalated")
        if not first:
            return {"status": "NOOP"}
        _notify(base, latest, f"Autonomy ESCALATION for `{project}`: automatic attempt budget exhausted after {n - 1} attempts "
                "(no further retries). Principal decision needed.", f"autonomy-{project}-{latest['args']['run_id']}-budget")
        return {"status": "ESCALATE_PRINCIPAL", "reason": "automatic attempt budget exhausted", "attempts": n - 1}
    a = latest["args"]
    run_id = f"{_BASE_RUN.match(a['run_id']).group(1)}-a{n}"
    detail = {"target": target, "note": note, "template_job": latest["job_id"]}
    try:
        if not attempts.reserve(base, project, run_id, policy["budget"]["max_repair_attempts"], detail):
            return {"status": "ATTEMPT_ALREADY_CLAIMED", "run_id": run_id}
    except attempts.AttemptDenied as exc:
        return {"status": "BLOCKED", "code": str(exc), "run_id": run_id}
    contract = dict(a["goal_contract"], run_id=run_id) if a.get("goal_contract") else None
    new = enqueue_fn(base, project_id=project, run_id=run_id, target=target, thread_id=a["thread_id"], playbooks=a.get("playbooks") or [],
                     task=a["task"] + "\n\n## Automatic continuation (attempt %d)\n%s\n" % (n, note),
                     timeout_s=a["timeout_s"], max_turns=min(a["max_turns"], max_turns or a["max_turns"]), goal_contract=contract)
    return {"status": "ENQUEUED", "run_id": run_id, "job_id": new["job_id"], "attempt": n}


def tick(base_dir: str | Path, signed: dict[str, Any] | None, handoff_fn, *, enqueue_fn=exv.enqueue,
         start_run_fn=G.start_run, preflight=pre.inspect) -> list[dict[str, Any]]:
    if os.environ.get(ctl.FLAG) != "1":
        return [{"status": "DISABLED"}]
    base = Path(base_dir).resolve(strict=True)
    directory = os.environ.get(pstore.POLICY_DIR_ENV, "")
    policy = None
    if not directory:  # Legacy single-file mode retains its original validation behavior.
        try:
            policy = pol.load_verified(signed)
            pol.validate_shape(policy)
        except pol.PolicyDenied as exc:
            _audit(base, {"event": "no_valid_policy", "code": exc.code})
            return [{"status": "BLOCKED", "code": exc.code}]
    if not exv.isolation_enabled():  # never auto-advance work whose Executor can read factory secrets
        _audit(base, {"event": "executor_not_isolated"})
        return [{"status": "BLOCKED", "code": "EXECUTOR_NOT_ISOLATED"}]
    report = preflight(require_goal=True)
    if report["status"] != "PASS":  # typed infra fault: never advance anything on a broken runtime
        _audit(base, {"event": "preflight_blocked", "errors": report["errors"]})
        return [{"status": "BLOCKED", "code": "INFRA_PRECHECK", "errors": report["errors"]}]
    chains = _chains(base)
    # Reconcile attempts claimed on *previous* ticks before handling new events.
    # Moving this after the loop would recover freshly created attempts twice.
    if directory:
        authorized_projects: set[str] = set()
        for project, _ in chains:
            try:
                pstore.for_project(project, directory=directory)
            except pol.PolicyDenied:
                continue
            authorized_projects.add(project)
    else:
        authorized_projects = set(policy.get("projects") or ())
    actions: list[dict[str, Any]] = _recover_orphans(
        base, enqueue_fn, authorized_projects=authorized_projects)
    recovered = {a["project"] for a in actions}
    for (project, target), chain in chains.items():
        if project in recovered:
            continue
        latest = chain[-1]
        if latest["status"] not in TERMINAL_JOB:
            continue  # do not evaluate or touch a running Executor
        try:
            graph, config, _ = lv._factory_run(base, project, target)
            snap = graph.get_state(config)
            phase = G_status(graph, config)
        except Exception as exc:
            actions.append({"project": project, "target": target, "status": "ERROR",
                            "error": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        if phase == "finished":
            continue  # finished projects do not need a live policy
        act: dict[str, Any] = {"project": project, "target": target, "job": latest["job_id"], "phase": phase}
        try:
            if directory:
                project_signed, project_policy = pstore.for_project(project, directory=directory)
            else:
                if project not in (policy.get("projects") or []):
                    continue
                project_signed, project_policy = signed, policy
            authorized_projects.add(project)
            if phase == "awaiting_harness":
                act.update(_advance_executor(base, chain, latest, project_policy, project_signed, report, handoff_fn, enqueue_fn))
            elif snap.next == ("check_precondition",):
                act.update(_continue_pending(base, graph, config, project, f"run-{snap.values.get('run_number')}"))
            elif snap.next == ("await_external_review",):
                res = lc.process_run(base, graph, config, project_signed)
                act.update(res)
                if res["status"] == "REPAIR_REQUIRED":
                    act["repair"] = _repair_run(base, graph, config, latest, project_policy, res, start_run_fn, enqueue_fn)
                if res["status"] in ("MERGED", "ESCALATE_PRINCIPAL", "REJECTED"):
                    _notify(base, latest, f"Autonomy outcome for `{project}` run-{snap.values.get('run_number')}: **{res['status']}** "
                            f"sha `{res.get('sha', '')}` gate `{res.get('gate_sha256', '')}`", f"autonomy-{project}-{target}-{res['status']}")
        except pol.PolicyDenied as exc:
            act.update({"status": "BLOCKED", "code": exc.code, "reason": exc.message})
        except Exception as exc:  # one bad chain must not stop the others; never advance on error
            act.update({"status": "ERROR", "error": f"{type(exc).__name__}: {exc}"[:300]})
        if act.get("status") == "NOOP":
            continue
        if act.get("status") is not None:
            _audit(base, act)
        actions.append(act)
    return actions


def _continue_pending(base: Path, graph, config, project: str, run_id: str) -> dict[str, Any]:
    """The submission was recorded but the request that drove check_precondition was cut off (timeout/restart), leaving
    the node pending. Re-drive it from the checkpoint (idempotent graph step), at most MAX_CONTINUES times."""
    with closing(ctl._db(base)) as conn:
        done = conn.execute("SELECT COUNT(*) FROM ledger WHERE project_id=? AND run_id=? AND stage LIKE 'continue-%'", (project, run_id)).fetchone()[0]
        if done >= MAX_CONTINUES:
            return {"status": "BLOCKED", "code": "CONTINUE_RETRIES_EXHAUSTED"}
        ctl._claim(conn, (project, run_id, "-", "-"), f"continue-{done + 1}")
    graph.invoke(None, config=config)
    return {"status": "CONTINUED", "attempt": done + 1, "next": list(graph.get_state(config).next)}


def _recover_orphans(base: Path, enqueue_fn, *, authorized_projects: set[str] | None = None) -> list[dict[str, Any]]:
    """An attempt row with no Executor job (crash between claim and enqueue) is completed, never duplicated."""
    out = []
    have = {(j["args"]["project_id"], j["args"]["run_id"]) for j in jobstore.list_jobs(base, 5000) if j["tool"] == "executor_vnext_run"}
    with closing(ctl._db(base)) as conn:
        rows = conn.execute("SELECT project_id, run_id, detail FROM ledger WHERE stage='attempt'").fetchall()
    for project, run_id, detail in rows:
        if authorized_projects is not None and project not in authorized_projects:
            continue
        if (project, run_id) in have or not detail:
            continue
        d = json.loads(detail)
        if "canonical_args" in d:
            # Replay the exact authorized correction; never inherit the old
            # job's deficient playbook or approval reference.
            try:
                _, current = pstore.for_project(project)
                import hashlib
                if d.get("policy_sha256") != hashlib.sha256(pol.canonical(current)).hexdigest():
                    out.append({"status": "BLOCKED", "project": project, "run_id": run_id,
                                "code": "ATTEMPT_POLICY_CHANGED"})
                    continue
            except pol.PolicyDenied as exc:
                out.append({"status": "BLOCKED", "project": project, "run_id": run_id, "code": exc.code})
                continue
            new = enqueue_fn(base, **d["canonical_args"])
            out.append({"status": "ORPHAN_RECOVERED", "project": project, "run_id": run_id, "job_id": new["job_id"]})
            continue
        tmpl = jobstore.get(base, d["template_job"])
        if not tmpl:
            continue
        a = tmpl["args"]
        contract = dict(a["goal_contract"], run_id=run_id) if a.get("goal_contract") else None
        n = run_id.rsplit("-a", 1)[-1]
        new = enqueue_fn(base, project_id=project, run_id=run_id, target=d["target"], thread_id=a["thread_id"], playbooks=a.get("playbooks") or [],
                         task=a["task"] + "\n\n## Automatic continuation (attempt %s)\n%s\n" % (n, d["note"]),
                         timeout_s=a["timeout_s"], max_turns=a["max_turns"], goal_contract=contract)
        out.append({"status": "ORPHAN_RECOVERED", "project": project, "run_id": run_id, "job_id": new["job_id"]})
    return out


def G_status(graph, config) -> str:
    from . import status as status_mod
    return status_mod.get_status(graph, config).get("phase", "")


def _advance_executor(base, chain, latest, policy, signed, report, handoff_fn, enqueue_fn) -> dict[str, Any]:
    project, args = latest["args"]["project_id"], latest["args"]
    result = latest.get("result") if isinstance(latest.get("result"), dict) else {}
    if latest["status"] != "done" or result.get("status") != "SELF_EVALUATED_PASS":
        ftype = result.get("failure_type")
        if ftype in (exv.PERMISSION_REQUIRED, exv.RESOURCE_LIMIT):
            # Retrying cannot fix an authorization or resource boundary: escalate once, spend nothing more.
            with closing(ctl._db(base)) as conn:
                first = ctl._claim(conn, (project, latest["args"]["run_id"], "-", "-"), "escalated")
            if not first:
                return {"status": "NOOP"}  # already escalated: no repeat notices, no audit spam
            if first:
                _notify(base, latest, f"Autonomy ESCALATION for `{project}`: **{ftype}** on `{latest['args']['run_id']}`. No automatic retry.",
                        f"autonomy-{project}-{latest['args']['run_id']}-{ftype}")
            return {"status": "ESCALATE_PRINCIPAL", "failure_type": ftype, "retry": False}
        if ftype == exv.REPORTING_FAILURE:  # code + tests already verified: ask only for the report, with a tiny turn budget
            return _enqueue_next(base, latest, policy, target=args["target"], enqueue_fn=enqueue_fn, max_turns=12,
                                 note=_note(ftype) + "; do not change code; re-run nothing; only re-emit the final OUTER_LOOP_REPORT")
        code = ftype if ftype in exv.FAILURE_TYPES else ("EXECUTOR_FAILED" if latest["status"] != "done" else "EXECUTOR_INCOMPLETE")
        return _enqueue_next(base, latest, policy, target=args["target"], enqueue_fn=enqueue_fn, note=_note(code))
    root = base / "executor-evidence" / project / args["run_id"]
    logs = [base / "executor-evidence" / project / j["args"]["run_id"] / "raw" / "claude-events.jsonl" for j in chain]
    logs = [p for p in logs if p.is_file()]
    receipt = rr.workflow_receipt_from_report(root, root / "raw" / "claude-events.jsonl", report)
    if receipt is None:
        return {"status": "BLOCKED", "code": "NO_METHODOLOGY_RECEIPT",
                "reason": "no verifiable receipt for the selected BMAD or native workflow"}
    verified = EvidenceRun(base, project, args["run_id"]).verify()
    if result.get("evidence_manifest_sha256") != verified["manifest_sha256"]:  # evidence must match what the job row pinned at execution
        return {"status": "BLOCKED", "code": "EVIDENCE_MANIFEST_MISMATCH"}
    if args["goal_contract"]["approval_ref"] != f"policy:{policy['policy_id']}":  # delegation must cite the signed policy
        return {"status": "BLOCKED", "code": "APPROVAL_REF_NOT_POLICY"}
    step = ctl.step(base, latest["job_id"], gate_evidence_ref=f"executor-evidence:{project}/{args['run_id']}/manifest.json",
                    approval_ref=args["goal_contract"]["approval_ref"], evidence_manifest_sha256=verified["manifest_sha256"],
                    authenticated_builder="via-http-mcp-bearer", workflow_receipt=receipt, handoff_fn=handoff_fn,
                    extra_event_logs=[p for p in logs if p != root / "raw" / "claude-events.jsonl"])
    return {k: v for k, v in step.items() if k not in ("roles", "handoff")}


def _repair_run(base, graph, config, latest, policy, res, start_run_fn, enqueue_fn) -> dict[str, Any]:
    """Gate FAIL/precondition failure ended the factory run: open the next run-N (fresh worktree off master)
    and delegate a bounded repair Executor job carrying the failure facts. Budget enforced by _enqueue_next."""
    v = graph.get_state(config).values
    project, n = v["project_id"], v["run_number"] + 1
    if _attempts(base, project) + 1 > policy["budget"]["max_repair_attempts"]:
        return {"status": "ESCALATE_PRINCIPAL", "reason": "automatic attempt budget exhausted"}
    if not (base / "worktrees" / project / f"run-{n}").is_dir():
        start_run_fn(graph, project_id=project, run_number=n, base_dir=base, task_spec_id=v["backlog_entry"]["task_spec_id"])
    return _enqueue_next(base, latest, policy, target=f"run-{n}", enqueue_fn=enqueue_fn,
                         note=_note("GATE_FAILED", res.get("failed_criteria")) + "; a fresh worktree was opened off master")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--once", action="store_true", help="single tick (timer-driven)")
    a = ap.parse_args(argv)
    base = Path(os.environ["OUTER_LOOP_BASE_DIR"])
    pf = os.environ.get("OUTER_LOOP_AUTONOMY_POLICY_FILE", "")
    try:
        signed = json.loads(Path(pf).read_text()) if pf else None
    except (OSError, ValueError):
        signed = None
    url = os.environ.get("OUTER_LOOP_AUTONOMY_MCP_URL",
                         f"http://127.0.0.1:{os.environ.get('OUTER_LOOP_MCP_PORT', '8766')}/mcp")  # loopback only
    token = os.environ.get("OUTER_LOOP_MCP_TOKEN", "")
    from urllib.parse import urlparse
    if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        print(json.dumps([{"status": "BLOCKED", "code": "NON_LOOPBACK_MCP_URL"}])); return 2
    out = tick(base, signed, mcp_handoff(url, token))
    print(json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
