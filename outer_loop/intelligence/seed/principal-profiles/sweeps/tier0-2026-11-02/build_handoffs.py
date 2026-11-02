#!/usr/bin/env python3
"""Build handoff.json for each Tier 0 domain from the v0.3 seed eval case + Core 'durable handoff minimum'.

Handoffs are generated from data (seed case acceptance checks / must_not) plus the per-domain tool-availability notes below,
so they are not hand-copied. Tool availability = what was visible to the Principal session on 2026-11-02 (not installed-and-tested).
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = HERE.parents[2] / "v0.3" / "datasets" / "seed_eval_cases.v0.3.jsonl"
SWEEP = "tier0-2026-11-02"

# domain dir -> (case_id, playbook lead method, visible, not visible, fallback used, ratified)
DOMAINS = {
    "01-software-engineering": ("SE-SW-001", "BMAD / Matt Pocock diagnosing-bugs + tdd + code-review",
                                ["mattpocock-skills:diagnosing-bugs", "mattpocock-skills:tdd", "mattpocock-skills:code-review"],
                                ["Spec Kit (excluded by owner)"], "minimal fix, tests, buggy-vs-fixed proof; lead skills visible but not invoked", True),
    "02-ux-product-design": ("UX-001", "BMAD UX", ["bmad-method:bmad-ux", "ui-ux-pro-max"],
                             ["Figma MCP", "Claude Design Skills", "OpenDesign", "Impeccable"], "analysis table + hypotheses; bmad-ux not invoked", True),
    "03-data-science-ml": ("DS-001", "K-Dense / Open Science / MLflow / DVC", [],
                           ["K-Dense", "Open Science", "MLflow", "DVC"], "written leakage review and evaluation plan", True),
    "04-scientific-research": ("SR-001", "K-Dense / Zotero / Open Science", [],
                               ["K-Dense", "Zotero", "Open Science"], "evidence-synthesis plan; no literature search", True),
    "05-business-strategy": ("BS-001", "product-management plugin + BMAD Analyst", ["product-management", "bmad-method:bmad-agent-analyst", "bmad-method:bmad-prfaq"],
                             [], "decision framework by hand; skills visible but not invoked; no market data gathered", True),
    "06-marketing-content": ("MK-001", "marketing plugin", ["marketing"], ["Ahrefs/Similarweb connectors"],
                             "claim review by hand; plugin visible but not invoked", False),
    "07-finance-modeling": ("FN-001", "finance plugin + built-in Excel skill", ["anthropic-skills:xlsx"], ["finance plugin"],
                            "table + arithmetic; no spreadsheet file", True),
    "08-education-training": ("ED-001", "instructional-design skill", [], ["instructional-design skill"],
                              "Bloom/ABCD/alignment applied by hand", False),
    "09-engineering-technical-design": ("EN-001", "K-Dense engineering + FreeCAD/OpenSCAD/CalculiX/OpenFOAM", [],
                                        ["K-Dense", "FreeCAD", "OpenSCAD", "CalculiX", "OpenFOAM"], "requirements elicitation only", False),
    "10-legal-policy-research": ("LG-001", "legal plugin + primary authority", [], ["legal plugin", "legal database"],
                                 "intake + research plan; no authority cited", True),
    "11-operations-process-improvement": ("OP-001", "productivity/small-business plugins + Lean/DMAIC", [],
                                          ["productivity plugin", "Camunda Modeler", "PM4Py"], "queueing analysis by hand", True),
    "12-multimedia-production": ("MM-001", "Remotion + Blender MCP + FFmpeg", ["ecc:remotion-video-creation (not claimed equal)"],
                                 ["first-party Remotion skills", "Blender MCP", "FFmpeg"], "written beat sheet; nothing rendered", False),
}


def main() -> None:
    cases = {}
    for line in SEED.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            cases[row["case_id"]] = row
    for d, (cid, lead, visible, missing, fallback, ratified) in DOMAINS.items():
        c = cases[cid]
        exp = c.get("expected_outcomes", {})
        handoff = {
            "task_id": f"{SWEEP}/{cid}",
            "parent_goal_id": "principal-os-v0.3-validation",
            "source_of_truth": {"dataset": "factory-seed-eval-cases@0.3", "case_id": cid, "case_ratified_by_human": ratified},
            "domain": d,
            "current_gate": "G4-artifact-produced (Tier 0: no G5/G6 before human review)",
            "acceptance_checks": [a["criterion"] for a in exp.get("acceptance_checks", [])],
            "must_not": list(exp.get("must_not", [])),
            "worker_runtime": "Claude in the Principal session (human device); not Antigravity/ChatGPT/OpenCode",
            "tool_approvals": "none requested; no installs for this task",
            "playbook_lead_method": lead,
            "tools_visible_on_account": visible,
            "tools_not_visible": missing,
            "fallback_used": fallback,
            "output_location": f"{SWEEP}/{d}/artifact.md",
            "cost_time_ceiling": "one in-session pass; no external paid calls",
            "withheld_secrets": "all tokens and credentials",
            "desired_evidence": "deterministic checks (check_artifacts.py) + human review packet",
            "independent_review_criteria": "mechanical checks for numbers/regex; human reviewer for judgement; no model grader (OpenCode free quota 429)",
            "escalation_conditions": "any unsupported factual/legal/safety claim; any invented tool; any real-world action",
        }
        (HERE / d / "handoff.json").write_text(json.dumps(handoff, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("wrote", d, cid, len(handoff["acceptance_checks"]), "checks")


if __name__ == "__main__":
    main()
