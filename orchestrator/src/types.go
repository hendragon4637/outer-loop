package main

// TaskSpecJob is one entry in a forward-cycle batch: everything the
// orchestrator needs to drive one backlog task spec through inner loop ->
// eval plan -> (evaluation runs synchronously inside the eval-plan call,
// see README) -> promote, without touching outer_loop's own schema at all.
// Claude Desktop builds this list at elicitation time and hands it to the
// orchestrator in one shot -- see README's "no queue file" design.
type TaskSpecJob struct {
	ProjectID        string `json:"project_id"`
	TaskSpecID       string `json:"task_spec_id"`
	InnerLoopHarness string `json:"inner_loop_harness"` // "opencode" | "claude-code" (see README -- "antigravity" isn't wired up server-side yet)
	EvalPlanHarness  string `json:"eval_plan_harness"`  // "opencode" | "claude-code"
	// Instruction optionally overrides the default inner-loop instruction
	// (run_drive's own inner_loop_task argument). Rarely needed: every
	// harness -- opencode via its own agent config, claude-code via the
	// same opencode/prompts/inner_loop_auto.txt text reused verbatim (see
	// harness_supervisor.py) -- reads .outer_loop/task_spec.json itself
	// from the worktree, so the default generic instruction already
	// works for both. Left empty unless a specific spec genuinely needs
	// different wording.
	Instruction string `json:"instruction,omitempty"`
}

// ForwardBatch is the whole payload for one `orchestrator forward` run.
type ForwardBatch struct {
	Specs []TaskSpecJob `json:"specs"`
}

// AuditJob is the payload for one `orchestrator audit` run.
type AuditJob struct {
	ProjectID       string `json:"project_id"`
	EvalPlanHarness string `json:"eval_plan_harness"` // "opencode" | "claude-code"
	// Instruction optionally overrides bootstrap_run_audit's default
	// instruction for compiling the audit's evaluation plan -- same
	// "rarely needed" reasoning as TaskSpecJob.Instruction.
	Instruction string `json:"instruction,omitempty"`
}

const HarnessOpencode = "opencode"

// ArtifactSubmission mirrors state.py's ArtifactSubmission -- what
// run_resume expects when submitting inner-loop work, whichever harness
// did it. Harness spawning (opencode or claude-code) happens entirely
// server-side now, inside harness_supervisor.py -- see
// ai_device_patches/harness_multi_backend.patch -- so this orchestrator
// never constructs one of these itself; it's documented here only
// because run_status's own pending payload echoes the shape back. Field
// names/JSON tags match state.py exactly; see mcp_server.py's run_resume
// for the real shape (harness_used, commit_sha, gate, or a full
// submission dict).
type ArtifactSubmission struct {
	HarnessUsed         string `json:"harness_used"`
	CommitSha           string `json:"commit_sha"`
	InnerLoopGateStatus string `json:"inner_loop_gate_status"` // "passed" | "failed"
}
