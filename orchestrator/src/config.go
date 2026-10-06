package main

import (
	"encoding/json"
	"fmt"
	"os"
)

// Config is everything this binary needs that isn't per-invocation payload.
// Loaded from a JSON file (default ./orchestrator_config.json, override with
// -config). Kept deliberately small -- see README for why each field exists.
//
// As of the harness_supervisor.py multi-backend patch (see
// ai_device_patches/harness_multi_backend.patch and the README's "Harness
// spawning" section), this orchestrator no longer talks to the AI device
// over anything but the one MCP connection below: harness selection
// (opencode vs. claude-code), sandboxing, and every gate/commit-sha check
// all happen server-side now, inside harness_supervisor.py, the same way
// they always did for opencode. The AI-device-host/SSH/systemd-run fields
// this struct used to carry (AIDeviceHost/User/Port/Identity,
// SandboxUserUnits, SpawnTimeoutSeconds, MakeTargetTimeoutSeconds) are gone
// -- nothing in this binary opens a second SSH connection or shells out to
// systemd-run directly anymore.
type Config struct {
	// MCPCommand is the exact command this machine's Claude Desktop uses
	// to reach the outer_loop MCP server. Confirmed against the real
	// deployment (mcp-ssh.sh, in the AI-device repo root): that script
	// sources the repo .env, pins PATH to the working Node/opencode
	// build, force-sets OUTER_LOOP_MCP_TRANSPORT=stdio (the module's own
	// default is streamable-HTTP with a bearer token -- wrong for a
	// piped SSH process), then execs the venv's python -m
	// outer_loop.mcp_server. So this must invoke that script remotely,
	// not a bare python invocation, e.g.:
	//   ["ssh", "ai-device", "bash", "/opt/aipc/meta-outer-loop-system/mcp-ssh.sh"]
	// Adjust the host alias and script path to match your own ssh config.
	// This is the ONLY way this binary ever reaches the AI device.
	MCPCommand []string `json:"mcp_command"`

	// MaxInnerLoopRetries is passed straight through as run_drive's own
	// max_retries argument (and bootstrap_run_cycle/bootstrap_run_from_
	// backlog's, for the fully-opencode fast path) -- how many separate
	// await_inner_loop harness attempts a run gets before
	// harness_supervisor.drive_run_to_outcome stops and leaves it
	// paused for a human. Enforced server-side now for every harness,
	// not just opencode -- see harness_supervisor.py. Default 3 if
	// unset/zero.
	MaxInnerLoopRetries int `json:"max_inner_loop_retries,omitempty"`

	// PollIntervalSeconds between job_status checks for every async
	// (bootstrap_*, run_drive, run_auto_*, northstar_audit_auto_eval_plan)
	// call this orchestrator makes. Default 5.
	PollIntervalSeconds float64 `json:"poll_interval_seconds,omitempty"`

	// MaxCrashRetries bounds how many times runForward retries a single
	// spec with a brand-new run after its job died specifically because
	// the MCP server process itself restarted mid-run (see forward.go's
	// crashRestartSentinel) -- never for any other kind of failure, which
	// still stops the batch immediately regardless of this setting.
	// Default 1 (same zero-means-apply-default convention as
	// MaxInnerLoopRetries below, for consistency): one fresh run after
	// one such crash, matching what's actually been needed by hand so
	// far -- not independently settable to a literal 0 under this
	// convention; raise it if a batch is seen crash-looping past 1.
	MaxCrashRetries int `json:"max_crash_retries,omitempty"`

	// LogPath: newline-delimited JSON progress events get appended here.
	// Default "./orchestrator.log" if unset.
	LogPath string `json:"log_path,omitempty"`
}

func loadConfig(path string) (*Config, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("reading config %s: %w", path, err)
	}
	var c Config
	if err := json.Unmarshal(raw, &c); err != nil {
		return nil, fmt.Errorf("parsing config %s: %w", path, err)
	}
	if len(c.MCPCommand) == 0 {
		return nil, fmt.Errorf("config %s: mcp_command is required and empty", path)
	}
	if c.MaxInnerLoopRetries == 0 {
		c.MaxInnerLoopRetries = 3
	}
	if c.PollIntervalSeconds == 0 {
		c.PollIntervalSeconds = 5
	}
	if c.MaxCrashRetries == 0 {
		c.MaxCrashRetries = 1
	}
	if c.LogPath == "" {
		c.LogPath = "./orchestrator.log"
	}
	return &c, nil
}
