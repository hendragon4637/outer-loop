"""
Scenario 31 (CLI parity over MCP): Claude Desktop can do everything the CLI can.

  [1] parity: every CLI command maps to an MCP tool that exists (a new CLI command with no
      entry in the map fails this scenario, so parity cannot silently rot).
  [2] human-only controls: refused without human_confirmed, refused with a machine-sounding
      name, allowed with a person's name; every attempt is logged via=mcp and shows in the
      digest; freeze needs no confirmation, unfreeze does; the whole surface switches off.
  [3] the rest work end to end through the real MCP layer (setup tools, listings, replay status).

Run:  python -m outer_loop.scenarios.scenario_31_mcp_parity
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import cli as cli_mod

CLI_TO_TOOL = {
    "app init": "init_project", "app promote-from-github": "promote_from_github", "app operator-score": "operator_score",
    "draft start": "draft_start", "draft north-star": "draft_supply_north_star", "draft elicit": "draft_elicit", "draft auto-elicit": "draft_elicit_auto", "draft status": "draft_status",
    "northstar edit": "northstar_edit", "northstar audit-start": "northstar_audit_start", "northstar audit-submit-plan": "northstar_audit_submit_plan",
    "northstar audit-submit-findings": "northstar_audit_submit_findings", "northstar audit-auto-eval-plan": "northstar_audit_auto_eval_plan",
    "northstar audit-status": "northstar_audit_status", "northstar audit-list": "northstar_audit_list", "northstar project-score": "project_score",
    "findings review-run": "findings_review_run", "findings review-audit": "findings_review_audit",
    "findings list-reviews-run": "findings_list_reviews_run", "findings list-reviews-audit": "findings_list_reviews_audit",
    "backlog list": "backlog_list", "backlog kanban": "backlog_kanban", "observation log": "observation_log", "observation list": "observation_list",
    "run start": "run_start", "run resume": "run_resume", "run submit-evaluation-plan": "run_submit_evaluation_plan", "run auto-inner-loop": "run_auto_inner_loop",
    "run auto-eval-plan": "run_auto_eval_plan", "run drive": "run_drive", "run status": "run_status",
    "golden capture": "golden_capture", "golden capture-from-review-run": "golden_capture_from_review_run",
    "golden capture-from-review-audit": "golden_capture_from_review_audit", "golden run": "golden_run",
    "calibration run": "calibration_run", "calibration list": "calibration_list", "calibration from-reviews": "calibration_from_reviews",
    "calibration list-reviews": "calibration_list_reviews", "calibration diff": "calibration_diff",
    "policy add": "policy_add", "policy list": "policy_list", "policy retrieve": "policy_retrieve", "policy promote": "policy_promote",
    "bootstrap run-cycle": "bootstrap_run_cycle", "bootstrap run-audit": "bootstrap_run_audit", "bootstrap run-from-backlog": "bootstrap_run_from_backlog",
    "rails snapshot": "rails_snapshot", "rails pause": "rails_pause", "rails resume": "rails_resume", "rails reset-breaker": "rails_reset_breaker",
    "rails release": "rails_release_run", "rails check-model": "rails_check_model",
    "judge assign-splits": "golden_assign_splits", "judge label": "golden_label_add", "judge queue": "golden_label_queue", "judge stats": "golden_label_stats",
    "judge replay-prepare": "judge_replay_prepare", "judge replay-status": "judge_replay_status", "judge replay-score": "judge_replay_score",
    "judge rounds": "judge_rounds", "judge prompt": "judge_prompt_get", "judge prompt-register": "judge_prompt_register",
    "lessons migrate-global": "lessons_migrate_global", "lessons seed-starters": "lessons_seed_starters", "lessons add": "lessons_add",
    "lessons set": "lessons_set_status", "lessons list": "lessons_list", "lessons snapshot": "policy_snapshot",
    "lessons gate-prepare": "lessons_gate_prepare", "lessons gate-decide": "lessons_gate_decide", "lessons dream-prepare": "dream_prepare",
    "lessons dream-submit": "dream_submit", "lessons dream-gate": "dream_gate_start", "lessons dream-approve": "dream_approve",
    "lessons curriculum": "curriculum_propose", "lessons entropy": "lessons_entropy_sweep", "lessons for-judge": "policy_lessons_for_judge",
    "lessons set-domain": "policy_set_domain", "lessons freeze": "lessons_freeze", "lessons unfreeze": "lessons_unfreeze",
    "lessons auto-resume": "lessons_auto_resume", "lessons auto-digest": "lessons_auto_digest",
    "manager snapshot": "ol_snapshot", "manager plan": "manager_plan", "manager fixtures": "manager_fixtures",
    "sim seed-calibration": "sim_seed_calibration", "domains suggest": "domains_suggest", "domains apply": "domains_apply",
    "domains init-calibration": "calibration_projects_init", "domains add": "domains_add", "domains list": "domains_list",
    # FIES (v20.4-v20.7)
    "fies status": "fies_status",
    "fies event": "fies_event",
    "fies events": "fies_events",
    "fies dataset-publish": "fies_dataset_publish",
    "fies dataset-draft-from-events": "fies_dataset_draft_from_events",
    "fies datasets": "fies_datasets",
    "fies assess": "fies_assess",
    "fies agreement": "fies_agreement",
    "fies experiment": "fies_experiment",
    "fies experiments": "fies_experiments",
    "fies approve": "fies_approve",
    "fies self-improvement-create": "self_improvement_create",
    "fies self-improvement-list": "self_improvement_list",
    "fies self-improvement-inspect": "self_improvement_inspect",
    "fies self-improvement-check": "self_improvement_check",
    "fies self-improvement-propose": "self_improvement_propose",
    "fies harness-create": "harness_create",
    "fies harness-propose": "harness_propose",
    "fies harness-probe-record": "harness_probe_record",
    "fies harness-compose": "harness_compose",
    "fies harness-evaluate": "harness_evaluate",
    "fies harness-review-request": "harness_review_request",
    "fies harness-experience-publish": "harness_experience_publish",
    "fies harness-inspect": "harness_inspect",
    "fies harness-list": "harness_list",
}


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _cli_commands() -> set[str]:
    src = Path(cli_mod.__file__).read_text()
    groups = {"app": ""}
    for var, name in re.findall(r'app\.add_typer\((\w+), name="([^"]+)"\)', src):
        groups[var] = name
    out = set()
    for var, cmd in re.findall(r'@(\w+)\.command\("([^"]+)"\)', src):
        g = groups.get(var)
        _check(g is not None, f"command {cmd!r} is on an unknown group variable {var!r}")
        out.add(f"{g or 'app'} {cmd}")
    return out


CLIENT = r'''
import asyncio, json, os
from outer_loop import mcp_server as m

def call(n, a=None):
    try:
        return json.loads(asyncio.run(m.mcp.call_tool(n, a or {}))[0].text)
    except Exception as e:
        return {"ERROR": str(e)[:400]}

out = {}
out["tools"] = sorted(t.name for t in asyncio.run(m.mcp.list_tools()))
P = "_calibration-company-ops"
out["seed"] = call("sim_seed_calibration", {"worlds": 1})
out["init"] = call("calibration_projects_init", {"domains": ["video", "docs"]})
out["init_bad"] = call("calibration_projects_init", {"domains": ["Bad Domain"]})
out["suggest"] = call("domains_suggest", {})
out["apply"] = call("domains_apply", {"mapping": {"_calibration-video": "video"}})
out["apply_bad"] = call("domains_apply", {"mapping": {"_calibration-video": "NOPE!"}})
out["list_candidates0"] = call("lessons_list", {"project_id": P, "status": "candidate"})
out["migrate"] = call("lessons_migrate_global")
out["check_model"] = call("rails_check_model", {"model_id": "claude-sonnet-5", "data_class": "internal"})
out["fixtures"] = call("manager_fixtures")
out["audit_list"] = call("northstar_audit_list", {"project_id": P})
rep = call("judge_replay_prepare", {"project_id": P, "split": "train", "trials": 1})
out["replay_status"] = call("judge_replay_status", {"project_id": P, "replay_id": rep.get("replay_id", "x")})

# ---- human-only controls
L = {"rule": "A total that does not equal the sum of its rows is wrong even when it looks plausible.", "when": "a criterion about totals", "dimensions": ["accuracy"]}
cand = call("lessons_add", {"project_id": P, "rule": L["rule"], "when": L["when"], "dimensions": ["accuracy"]})
out["add_candidate"] = cand
eid = cand.get("entry_id", "x")
out["add_active_unconfirmed"] = call("lessons_add", {"project_id": P, "rule": "Every chart needs labelled axes with units.", "when": "a criterion about charts", "activate": True})
out["set_unconfirmed"] = call("lessons_set_status", {"project_id": P, "entry_id": eid, "status": "active"})
out["set_machine_name"] = call("lessons_set_status", {"project_id": P, "entry_id": eid, "status": "active", "human_confirmed": True, "approved_by": "claude"})
out["set_owner_word"] = call("lessons_set_status", {"project_id": P, "entry_id": eid, "status": "active", "human_confirmed": True, "approved_by": "owner"})
out["set_ok"] = call("lessons_set_status", {"project_id": P, "entry_id": eid, "status": "active", "human_confirmed": True, "approved_by": "Hendra", "reason": "test"})
out["resume_unconfirmed"] = call("lessons_auto_resume", {})
out["resume_ok"] = call("lessons_auto_resume", {"human_confirmed": True, "approved_by": "Hendra"})
out["freeze"] = call("lessons_freeze", {"reason": "test"})
out["unfreeze_unconfirmed"] = call("lessons_unfreeze", {})
out["unfreeze_ok"] = call("lessons_unfreeze", {"human_confirmed": True, "approved_by": "Hendra"})
out["approve_unconfirmed"] = call("dream_approve", {"project_id": P, "key": "k", "approved_by": "Hendra"})
out["approve_confirmed_no_run"] = call("dream_approve", {"project_id": P, "key": "nokey", "approved_by": "Hendra", "human_confirmed": True})
out["gate_apply_unconfirmed"] = call("lessons_gate_decide", {"project_id": P, "gate_id": "g", "apply": True})
out["sweep_apply_unconfirmed"] = call("lessons_entropy_sweep", {"project_id": P, "apply": True})
out["sweep_dry"] = call("lessons_entropy_sweep", {"project_id": P})
out["prompt_unconfirmed"] = call("judge_prompt_register", {"text": "You are a stricter judge.", "rationale": "t"})
out["prompt_ok"] = call("judge_prompt_register", {"text": "You are a stricter judge. Prefer unknown to a guess.", "rationale": "t", "human_confirmed": True, "approved_by": "Hendra"})
out["starters"] = call("lessons_seed_starters", {"project_id": P})
out["seed_cand"] = call("policy_seed_lessons", {"domain": "web-ui", "lessons": [{"rule": "A page whose headings skip levels is harder to scan than its layout suggests.", "when": "a criterion about page structure"}]})
out["seed_conf"] = call("policy_seed_lessons", {"domain": "web-ui", "lessons": [{"rule": "Two buttons with the same label that do different things confuse the person using the page.", "when": "a criterion about labels"}], "human_confirmed": True, "approved_by": "Hendra"})
out["digest"] = call("lessons_auto_digest", {"days": 1})
os.environ["OUTER_LOOP_MCP_HUMAN_CONTROLS"] = "0"
out["off"] = call("lessons_unfreeze", {"human_confirmed": True, "approved_by": "Hendra"})
os.environ.pop("OUTER_LOOP_MCP_HUMAN_CONTROLS")
print(json.dumps(out))
'''


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario31-"))
    try:
        # ------------------------------------------------------------------ [1]
        print("[1] every CLI command has an MCP tool ...")
        cmds = _cli_commands()
        _check(not (cmds - set(CLI_TO_TOOL)), f"CLI commands with no entry in the parity map (add a tool, then the entry): {sorted(cmds - set(CLI_TO_TOOL))}")
        _check(not (set(CLI_TO_TOOL) - cmds), f"map entries for commands that no longer exist: {sorted(set(CLI_TO_TOOL) - cmds)}")
        env = {**os.environ, "OUTER_LOOP_MCP_BASE_DIR": str(tmp), "OUTER_LOOP_MCP_TRANSPORT": "stdio"}
        env.pop("OUTER_LOOP_MCP_TOKEN", None)
        res = subprocess.run([sys.executable, "-c", CLIENT], env=env, capture_output=True, text=True, timeout=300)
        _check(res.stdout.strip(), f"client produced no output: {res.stderr[-1500:]}")
        o = json.loads(res.stdout.strip().splitlines()[-1])
        missing = sorted(t for t in set(CLI_TO_TOOL.values()) if t not in o["tools"])
        _check(not missing, f"mapped tools that do not exist: {missing}")
        print(f"    ok: {len(cmds)} CLI commands -> {len(set(CLI_TO_TOOL.values()))} tools, all present")

        # ------------------------------------------------------------------ [2]
        print("[2] human-only controls: confirmation, a person's name, a trail, a switch ...")
        err = lambda k, code: "ERROR" in o[k] and code in o[k]["ERROR"]  # noqa: E731
        _check(err("add_active_unconfirmed", "NEEDS_HUMAN_CONFIRMATION"), f"{o['add_active_unconfirmed']}")
        _check("entry_id" in o["add_candidate"] and o["add_candidate"]["status"] == "candidate", "a plain lesson add is a candidate and needs no confirmation")
        _check(err("set_unconfirmed", "NEEDS_HUMAN_CONFIRMATION"), f"{o['set_unconfirmed']}")
        _check(err("set_machine_name", "NEEDS_HUMAN_NAME") and err("set_owner_word", "NEEDS_HUMAN_NAME"), "machine-sounding names are refused")
        _check(o["set_ok"].get("status") == "active", f"{o['set_ok']}")
        _check(err("resume_unconfirmed", "NEEDS_HUMAN_CONFIRMATION") and o["resume_ok"] == {"resumed": False}, f"{o['resume_unconfirmed']} {o['resume_ok']}")
        _check(o["freeze"].get("reason") == "test" or "at" in o["freeze"], f"freeze needs no confirmation: {o['freeze']}")
        _check(err("unfreeze_unconfirmed", "NEEDS_HUMAN_CONFIRMATION") and o["unfreeze_ok"] == {"unfrozen": True}, f"{o['unfreeze_unconfirmed']} {o['unfreeze_ok']}")
        _check(err("approve_unconfirmed", "NEEDS_HUMAN_CONFIRMATION"), f"{o['approve_unconfirmed']}")
        _check("ERROR" in o["approve_confirmed_no_run"] and "no dream run" in o["approve_confirmed_no_run"]["ERROR"], f"a confirmed approve reaches the real check: {o['approve_confirmed_no_run']}")
        _check(err("gate_apply_unconfirmed", "NEEDS_HUMAN_CONFIRMATION") and err("sweep_apply_unconfirmed", "NEEDS_HUMAN_CONFIRMATION"), "apply variants are guarded")
        _check("would_retire" in o["sweep_dry"], f"a dry sweep needs no confirmation: {o['sweep_dry']}")
        _check(err("prompt_unconfirmed", "NEEDS_HUMAN_CONFIRMATION") and o["prompt_ok"].get("status") == "candidate", f"{o['prompt_unconfirmed']} {o['prompt_ok']}")
        _check(o["starters"]["probation"] is True and len(o["starters"]["created"]) + o["starters"]["skipped"] == 5, f"starters seed as candidates without confirmation: {o['starters']}")
        _check(err("off", "MCP_HUMAN_CONTROLS_OFF"), f"{o['off']}")
        log = o["digest"]["human_actions_via_mcp"]
        tools_logged = {(r["tool"], r["ok"]) for r in log}
        _check(("lessons_set_status", True) in tools_logged and ("lessons_set_status", False) in tools_logged and ("dream_approve", True) in tools_logged and ("lessons_freeze", True) in tools_logged,
               f"allowed and refused attempts are both in the digest: {sorted(tools_logged)}")
        _check(all(r["via"] == "mcp" for r in log) and any(r["approved_by"] == "Hendra" for r in log), "rows say via=mcp and name the approver")
        seeded = [r for r in log if r["tool"] == "policy_seed_lessons"]
        _check(len(seeded) == 1 and seeded[0]["approved_by"] == "Hendra" and seeded[0]["ok"], f"a confirmed interview activation is logged once, a candidate-only seed is not: {seeded}")
        print("    ok: unconfirmed / machine-named calls refused, a named person allowed, freeze unguarded, all attempts logged, switch works")

        # ------------------------------------------------------------------ [3]
        print("[3] the other tools work through the MCP layer ...")
        _check(o["seed"]["cases_created"] == 7, f"{o['seed']}")
        _check(o["init"].get("_calibration-video") == "created" and o["init"].get("_calibration-docs") == "created", f"{o['init']}")
        _check("ERROR" in o["init_bad"] and "BAD_DOMAIN" in o["init_bad"]["ERROR"], f"{o['init_bad']}")
        _check("_calibration-company-ops" not in o["suggest"] and isinstance(o["suggest"], dict), "suggest skips calibration projects")
        _check("ERROR" not in o["apply"] and "ERROR" in o["apply_bad"], f"{o['apply']} {o['apply_bad']}")
        _check(o["list_candidates0"]["lessons"] == [], f"{o['list_candidates0']}")
        _check(o["migrate"].get("migrated") in (True, False), f"{o['migrate']}")
        _check(o["check_model"]["model"] == "claude-sonnet-5" and "allowed" in o["check_model"], f"{o['check_model']}")
        _check(o["fixtures"]["ok"] is True and o["fixtures"]["results"], f"manager fixtures pass: {o['fixtures']}")
        _check(o["audit_list"]["audits"] == [], f"{o['audit_list']}")
        _check("ERROR" not in o["replay_status"] and o["replay_status"]["pending"] == o["replay_status"]["total"] > 0, f"{o['replay_status']}")
        print("    ok")

        print("\nPASS: CLI parity over MCP -- every command has a tool; human-only controls are confirmed, named, logged and switchable")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
