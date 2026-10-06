package main

import (
	"fmt"
	"strings"
	"time"
)

// crashRestartSentinel matches mcp_server.py's own job-tracking message
// (see _load_jobs_from_disk) verbatim -- stamped on a job's error field
// only when that job's own record was still "running" in a leftover file
// at process start, i.e. the MCP server process itself died and
// restarted mid-job. This is the one failure class runForward treats as
// retryable: it says nothing about the run/harness itself having failed,
// only that the process tracking it didn't survive to report the real
// outcome. Any other error text is a genuine failure and still stops the
// batch immediately, same as before.
const crashRestartSentinel = "MCP server process restarted while this job was still running"

func isCrashRestart(err error) bool {
	return err != nil && strings.Contains(err.Error(), crashRestartSentinel)
}

// runForward drives a whole batch of TaskSpecJobs sequentially. Stops the
// batch on the first spec that doesn't reach a clean "promoted" outcome --
// per the design discussion, later specs are assumed to build on earlier
// ones landing on master, so pressing on past a failure just compounds it.
//
// One exception: a spec whose job died only because the MCP server
// process itself restarted mid-run gets a fresh run instead of failing
// the batch outright, up to cfg.MaxCrashRetries times (default 1) --
// exactly what worked by hand against the real AI device: one fresh
// run_start/bootstrap_run_from_backlog call for the same task_spec_id,
// no other intervention. Each fresh attempt cuts its own new worktree,
// so a harness process the dead run may have left running (it can
// survive the MCP server's own restart -- see sandbox.py's systemd-run
// --scope docstring) never collides with the retry: it's still writing
// into the old run's now-abandoned worktree, not the new one. Nothing
// here hunts it down or kills it; that's a resource-cleanup concern for
// later, not something blocking a correct retry today.
func runForward(client *MCPClient, cfg *Config, log *Logger, batch ForwardBatch) error {
	for i, spec := range batch.Specs {
		var outcome string
		var err error
		for attempt := 0; attempt <= cfg.MaxCrashRetries; attempt++ {
			log.Event("spec_start", map[string]interface{}{
				"index": i, "attempt": attempt, "project_id": spec.ProjectID, "task_spec_id": spec.TaskSpecID,
				"inner_loop_harness": spec.InnerLoopHarness, "eval_plan_harness": spec.EvalPlanHarness,
			})
			outcome, err = runOneSpec(client, cfg, log, spec)
			if err == nil || !isCrashRestart(err) || attempt == cfg.MaxCrashRetries {
				break
			}
			log.Event("spec_crash_retry", map[string]interface{}{
				"index": i, "task_spec_id": spec.TaskSpecID, "attempt": attempt, "error": err.Error(),
			})
		}
		if err != nil {
			log.Event("spec_error", map[string]interface{}{"index": i, "task_spec_id": spec.TaskSpecID, "error": err.Error()})
			return fmt.Errorf("spec %d (%s/%s): %w -- stopping batch, %d of %d specs not attempted",
				i, spec.ProjectID, spec.TaskSpecID, err, len(batch.Specs)-i-1, len(batch.Specs))
		}
		log.Event("spec_done", map[string]interface{}{"index": i, "task_spec_id": spec.TaskSpecID, "outcome": outcome})
		if outcome != "promoted" {
			return fmt.Errorf("spec %d (%s/%s) ended with outcome %q, not \"promoted\" -- stopping batch, %d of %d specs not attempted",
				i, spec.ProjectID, spec.TaskSpecID, outcome, len(batch.Specs)-i-1, len(batch.Specs))
		}
	}
	log.Event("batch_done", map[string]interface{}{"specs": len(batch.Specs)})
	return nil
}

// runOneSpec drives one task spec through the run graph to a terminal
// outcome ("promoted" or "escalated"). Harness selection (opencode,
// claude-code, or a mix of the two across the inner-loop/eval-plan
// stages) now lives entirely server-side, inside harness_supervisor.py --
// see ai_device_patches/harness_multi_backend.patch and the README's
// "Harness spawning" section. That replaced an earlier version of this
// function that spawned claude-code/antigravity itself, directly on the
// AI device over a second SSH connection (see git history / the README's
// "Harness spawning -- retired the human_device_wrapper package" section
// for that design and why it was replaced): every harness combination
// now goes through the exact same shape opencode's own fast path always
// used -- one MCP call to kick the work off, one poll for the result.
func runOneSpec(client *MCPClient, cfg *Config, log *Logger, spec TaskSpecJob) (string, error) {
	// Fully opencode: stay on the existing monolithic path -- it already
	// cuts its own worktree and does inner loop + eval plan (auto) +
	// eval execution + promote in one job. Calling run_start first would
	// just cut a second, unused worktree, since bootstrap_run_from_
	// backlog cuts its own; skip straight to it instead.
	if spec.InnerLoopHarness == HarnessOpencode && spec.EvalPlanHarness == HarnessOpencode {
		jobResult, err := client.CallTool("bootstrap_run_from_backlog", map[string]interface{}{
			"project_id": spec.ProjectID, "task_spec_id": spec.TaskSpecID,
		}, 60*time.Second)
		if err != nil {
			return "", fmt.Errorf("bootstrap_run_from_backlog: %w", err)
		}
		jobID, _ := jobResult["job_id"].(string)
		result, err := pollJob(client, cfg, log, jobID)
		if err != nil {
			return "", fmt.Errorf("bootstrap_run_from_backlog job: %w", err)
		}
		status, _ := result["status"].(string)
		switch status {
		case "audited", "run_promoted_no_audit":
			return "promoted", nil
		default: // "run_not_promoted"
			return status, nil
		}
	}

	// Any other harness combination (claude-code for either or both
	// stages) goes through run_start + run_drive instead of the
	// monolithic bootstrap path, so each stage's harness choice can
	// differ -- but it's still just one MCP call to start the work and
	// one poll for the terminal outcome. run_drive now accepts
	// inner_loop_harness/eval_plan_harness directly (see
	// harness_supervisor.drive_run_to_outcome) and internally drives
	// however many await_inner_loop <-> await_evaluation_plan cycles
	// the run needs, same retry budget (cfg.MaxInnerLoopRetries) as the
	// opencode fast path above gets from bootstrap_run_from_backlog.
	started, err := client.CallTool("run_start", map[string]interface{}{
		"project_id": spec.ProjectID, "task_spec_id": spec.TaskSpecID,
	}, 60*time.Second)
	if err != nil {
		return "", fmt.Errorf("run_start: %w", err)
	}
	runNumberF, _ := started["run_number"].(float64) // JSON numbers decode as float64
	runNumber := int(runNumberF)

	driveArgs := map[string]interface{}{
		"project_id": spec.ProjectID, "run_number": runNumber,
		"max_retries":        cfg.MaxInnerLoopRetries,
		"inner_loop_harness": spec.InnerLoopHarness,
		"eval_plan_harness":  spec.EvalPlanHarness,
	}
	if spec.Instruction != "" {
		// Only meaningful for a non-opencode inner-loop harness --
		// opencode's own agent always reads task_spec.json itself
		// regardless of what's passed here. See TaskSpecJob's own
		// doc comment.
		driveArgs["inner_loop_task"] = spec.Instruction
	}
	log.Event("run_drive_start", map[string]interface{}{
		"project_id": spec.ProjectID, "run_number": runNumber,
		"inner_loop_harness": spec.InnerLoopHarness, "eval_plan_harness": spec.EvalPlanHarness,
	})
	jobResult, err := client.CallTool("run_drive", driveArgs, 60*time.Second)
	if err != nil {
		return "", fmt.Errorf("run_drive: %w", err)
	}
	jobID, _ := jobResult["job_id"].(string)
	result, err := pollJob(client, cfg, log, jobID)
	if err != nil {
		return "", fmt.Errorf("run_drive job: %w", err)
	}
	status, _ := result["status"].(string)
	switch status {
	case "finished":
		outcome, _ := result["outcome"].(string)
		return outcome, nil // "promoted" | "escalated"
	case "stopped":
		return "", fmt.Errorf("run_drive stopped: %v (paused_at=%v, attempts=%v)",
			result["reason"], result["paused_at"], result["attempts"])
	default:
		return "", fmt.Errorf("run_drive job: unrecognized status %q in result %v", status, result)
	}
}
