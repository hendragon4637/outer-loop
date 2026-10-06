package main

import (
	"fmt"
	"time"
)

// runAudit triggers one fresh north-star audit for job.ProjectID and
// drives it to real findings (or a real error) under job.EvalPlanHarness,
// then stops. Never records a FindingReview -- same reasoning as
// bootstrap_run_audit's own docstring: that's the human-gated step, done
// by Claude Desktop after this returns, not here.
//
// Harness selection now lives entirely server-side (see
// ai_device_patches/harness_multi_backend.patch and
// harness_supervisor.run_audit_only), the same way it does for
// runOneSpec in forward.go: one MCP call to kick the audit off, one poll
// for the result, regardless of whether EvalPlanHarness is "opencode" or
// "claude-code". This replaced an earlier version of this function that
// split into an opencode-only fast path and a hand-rolled
// northstar_audit_start/status/submit_plan polling loop with its own
// direct-SSH harness spawn in between -- see the README's "Harness
// spawning" section for that design and why it was replaced.
func runAudit(client *MCPClient, cfg *Config, log *Logger, job AuditJob) (map[string]interface{}, error) {
	args := map[string]interface{}{
		"project_id": job.ProjectID,
	}
	if job.EvalPlanHarness != "" && job.EvalPlanHarness != "opencode" {
		args["eval_plan_harness"] = job.EvalPlanHarness
	}
	if job.Instruction != "" {
		args["task"] = job.Instruction
	}
	jobResult, err := client.CallTool("bootstrap_run_audit", args, 60*time.Second)
	if err != nil {
		return nil, fmt.Errorf("bootstrap_run_audit: %w", err)
	}
	jobID, _ := jobResult["job_id"].(string)
	result, err := pollJob(client, cfg, log, jobID)
	if err != nil {
		return nil, fmt.Errorf("bootstrap_run_audit job: %w", err)
	}
	return result, nil // {"status": "audited", "audit_id", "audit"}
}
