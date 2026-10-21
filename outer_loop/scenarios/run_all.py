"""
Runs all thirty-three scenarios back to back and prints a one-line summary.

Run:  python -m outer_loop.scenarios.run_all
Expected total runtime: scenarios 1 & 2 are independently under 10
minutes each (a couple of minutes of real API time together, for the
spec-delta retry); scenarios 3-20 need no credential and no network call
at all (18/20 spin up a short-lived local HTTP/git server instead), so
they're near-instant.
"""

from __future__ import annotations

import sys

from . import (
    scenario_1_readme_quickstart,
    scenario_2_imgshrink_cli,
    scenario_3_golden_calibration,
    scenario_4_sandbox,
    scenario_5_harness_supervisor,
    scenario_6_gitea,
    scenario_7_calibration,
    scenario_8_backlog_kanban,
    scenario_9_project_score,
    scenario_10_drive_run_to_outcome,
    scenario_11_review_calibration,
    scenario_12_list_audits,
    scenario_13_operator_score,
    scenario_14_bootstrap_cycle,
    scenario_15_mcp_job_registry,
    scenario_16_evaluation_policy_calibration,
    scenario_17_e2e_calibration_cycle,
    scenario_18_github_mirror,
    scenario_19_port_allocation,
    scenario_20_cloud_findings_audit,
    scenario_21_rails,
    scenario_22_judge,
    scenario_23_lessons,
    scenario_24_manager,
    scenario_25_two_weeks,
    scenario_26_custody,
    scenario_27_labels_ladder,
    scenario_28_seed_and_cases,
    scenario_29_dream_auto,
    scenario_30_sim,
    scenario_31_mcp_parity,
    scenario_32_multi_domain,
    scenario_33_domain_registry,
)


def main() -> int:
    results = {
        "1. README quick-start": scenario_1_readme_quickstart.main() == 0,
        "2. imgshrink CLI tool": scenario_2_imgshrink_cli.main() == 0,
        "3. golden-run calibration scaffold": scenario_3_golden_calibration.main() == 0,
        "4. sandbox plumbing": scenario_4_sandbox.main() == 0,
        "5. harness supervisor (fake opencode)": scenario_5_harness_supervisor.main() == 0,
        "6. gitea push integration (fake gitea server)": scenario_6_gitea.main() == 0,
        "7. calibration + kappa": scenario_7_calibration.main() == 0,
        "8. backlog kanban aggregator": scenario_8_backlog_kanban.main() == 0,
        "9. project score (audit + calibration)": scenario_9_project_score.main() == 0,
        "10. drive_run_to_outcome (fake opencode)": scenario_10_drive_run_to_outcome.main() == 0,
        "11. review-based calibration (auto/human split)": scenario_11_review_calibration.main() == 0,
        "12. list_audits_for_project": scenario_12_list_audits.main() == 0,
        "13. operator score (cross-project auto/human agreement)": scenario_13_operator_score.main() == 0,
        "14. bootstrap cycle (auto-elicitation + invent/recur + audit)": scenario_14_bootstrap_cycle.main() == 0,
        "15. mcp_server background job registry": scenario_15_mcp_job_registry.main() == 0,
        "16. evaluation-policy calibration loop (golden_runner/policy/reasoning_agree/calibration_diff)": scenario_16_evaluation_policy_calibration.main() == 0,
        "17. e2e evaluation-policy calibration cycle": scenario_17_e2e_calibration_cycle.main() == 0,
        "18. github_mirror.py + promote_from_github (fake GitHub server)": scenario_18_github_mirror.main() == 0,
        "19. per-project port allocation + validation (ports.py)": scenario_19_port_allocation.main() == 0,
        "20. cloud-findings north-star audit flow (end to end)": scenario_20_cloud_findings_audit.main() == 0,
        "21. Gate 0 rails (PAUSE, lock, WIP, dedup, breaker, budget, timeouts)": scenario_21_rails.main() == 0,
        "22. Gate 1 judge measurement (metrics, splits, labels, prompts, replay, rounds)": scenario_22_judge.main() == 0,
        "23. Gate 2 lessons (lifecycle, retrieval, snapshots, benefit gate, dream, curriculum, entropy)": scenario_23_lessons.main() == 0,
        "24. Gate 3 manager (snapshot, alert catalogue, autonomy gating, fixtures, playbooks)": scenario_24_manager.main() == 0,
        "25. Gate 4 fourteen unattended days (simulated clock, real rails + manager)": scenario_25_two_weeks.main() == 0,
        "26. Level 7 custody (safety fixes, durable jobs + worker, gated promoter, PAUSE, tier 0)": scenario_26_custody.main() == 0,
        "27. Level 7 labels (provenance, audit sampler, authority ladder, drift, probation, Gate 1 bounds)": scenario_27_labels_ladder.main() == 0,
        "28. Seeding + calibration cases (screened seed lessons, golden_case_create, domains, artifact replay)": scenario_28_seed_and_cases.main() == 0,
        "29. Dream auto-approval (refusal codes, success path, global waiver, digest/revert, demotion pause)": scenario_29_dream_auto.main() == 0,
        "30. Simulated company (checker == truth, grouped/held-out calibration cases, harness separates oracle from rubber stamp)": scenario_30_sim.main() == 0,
        "31. CLI parity over MCP (every command has a tool; human-only controls confirmed, named, logged, switchable)": scenario_31_mcp_parity.main() == 0,
        "32. Multi-domain projects (any matching tag receives a lesson, retry-safe apply, new domains, suggestions)": scenario_32_multi_domain.main() == 0,
        "33. Domain registry (a new domain is a data change: domains.json, domains_add, fail-safe, usable end to end)": scenario_33_domain_registry.main() == 0,
    }

    print(f"\n{'=' * 72}\nSUMMARY\n{'=' * 72}")
    for label, ok in results.items():
        print(f"  {'PASS/SKIP' if ok else 'FAIL':10} {label}")

    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
