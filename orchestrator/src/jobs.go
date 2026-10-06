package main

import (
	"fmt"
	"time"
)

// pollJob polls job_status(job_id) until the job is no longer "running",
// per job_status's own documented shape: status in {"running","done",
// "error"}, plus "result" or "error" once settled. Used for every
// bootstrap_*/run_auto_*/northstar_audit_auto_eval_plan call -- all of
// outer_loop's own async, server-side-job tools.
func pollJob(client *MCPClient, cfg *Config, log *Logger, jobID string) (map[string]interface{}, error) {
	interval := time.Duration(cfg.PollIntervalSeconds * float64(time.Second))
	for {
		rec, err := client.CallTool("job_status", map[string]interface{}{"job_id": jobID}, 30*time.Second)
		if err != nil {
			return nil, fmt.Errorf("job_status(%s): %w", jobID, err)
		}
		status, _ := rec["status"].(string)
		switch status {
		case "running":
			time.Sleep(interval)
			continue
		case "done":
			result, _ := rec["result"].(map[string]interface{})
			return result, nil
		case "error":
			return nil, fmt.Errorf("job %s failed: %v", jobID, rec["error"])
		default:
			return nil, fmt.Errorf("job %s: unrecognized status %q in record %v", jobID, status, rec)
		}
	}
}
