// outer_loop_orchestrator: the deterministic half of the forward and
// audit cycles -- see README. Claude Desktop generates content (north
// star, backlog task specs) and hands this binary a fixed batch to work
// through; everything from here on is state-machine logic against
// outer_loop's own MCP tools, zero LLM calls.
//
// Usage:
//
//	orchestrator forward -config orchestrator_config.json -specs batch.json
//	orchestrator audit    -config orchestrator_config.json -job audit_job.json
//
// Either payload flag accepts a file path or "-" for stdin. Meant to be
// launched detached (nohup ... &, output redirected) by whatever invokes
// it -- see README for why blocking here is fine but the *invocation*
// of this binary from a short-lived tool call (e.g. device_bash) is not.
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
)

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	switch os.Args[1] {
	case "forward":
		os.Exit(runForwardCmd(os.Args[2:]))
	case "audit":
		os.Exit(runAuditCmd(os.Args[2:]))
	default:
		usage()
		os.Exit(2)
	}
}

func usage() {
	fmt.Fprintln(os.Stderr, "usage: orchestrator forward -config <path> -specs <path|->")
	fmt.Fprintln(os.Stderr, "       orchestrator audit    -config <path> -job <path|->")
}

func readPayload(path string) ([]byte, error) {
	if path == "-" {
		return io.ReadAll(os.Stdin)
	}
	return os.ReadFile(path)
}

func runForwardCmd(args []string) int {
	fs := flag.NewFlagSet("forward", flag.ExitOnError)
	configPath := fs.String("config", "./orchestrator_config.json", "path to orchestrator config JSON")
	specsPath := fs.String("specs", "-", "path to a ForwardBatch JSON payload, or - for stdin")
	fs.Parse(args)

	cfg, err := loadConfig(*configPath)
	if err != nil {
		fmt.Fprintln(os.Stderr, "config error:", err)
		return 1
	}
	raw, err := readPayload(*specsPath)
	if err != nil {
		fmt.Fprintln(os.Stderr, "reading specs payload:", err)
		return 1
	}
	var batch ForwardBatch
	if err := json.Unmarshal(raw, &batch); err != nil {
		fmt.Fprintln(os.Stderr, "parsing specs payload:", err)
		return 1
	}
	if len(batch.Specs) == 0 {
		fmt.Fprintln(os.Stderr, "specs payload has zero entries -- nothing to do")
		return 1
	}

	log, err := NewLogger(cfg.LogPath)
	if err != nil {
		fmt.Fprintln(os.Stderr, "opening log:", err)
		return 1
	}
	defer log.Close()

	client, err := NewMCPClient(cfg.MCPCommand)
	if err != nil {
		log.Event("fatal", map[string]interface{}{"error": err.Error()})
		return 1
	}
	defer client.Close()

	log.Event("forward_batch_start", map[string]interface{}{"specs": len(batch.Specs)})
	if err := runForward(client, cfg, log, batch); err != nil {
		log.Event("forward_batch_failed", map[string]interface{}{"error": err.Error()})
		fmt.Fprintln(os.Stderr, "forward batch failed:", err)
		return 1
	}
	return 0
}

func runAuditCmd(args []string) int {
	fs := flag.NewFlagSet("audit", flag.ExitOnError)
	configPath := fs.String("config", "./orchestrator_config.json", "path to orchestrator config JSON")
	jobPath := fs.String("job", "-", "path to an AuditJob JSON payload, or - for stdin")
	fs.Parse(args)

	cfg, err := loadConfig(*configPath)
	if err != nil {
		fmt.Fprintln(os.Stderr, "config error:", err)
		return 1
	}
	raw, err := readPayload(*jobPath)
	if err != nil {
		fmt.Fprintln(os.Stderr, "reading job payload:", err)
		return 1
	}
	var job AuditJob
	if err := json.Unmarshal(raw, &job); err != nil {
		fmt.Fprintln(os.Stderr, "parsing job payload:", err)
		return 1
	}
	if job.ProjectID == "" {
		fmt.Fprintln(os.Stderr, "job payload missing project_id")
		return 1
	}

	log, err := NewLogger(cfg.LogPath)
	if err != nil {
		fmt.Fprintln(os.Stderr, "opening log:", err)
		return 1
	}
	defer log.Close()

	client, err := NewMCPClient(cfg.MCPCommand)
	if err != nil {
		log.Event("fatal", map[string]interface{}{"error": err.Error()})
		return 1
	}
	defer client.Close()

	log.Event("audit_start", map[string]interface{}{"project_id": job.ProjectID, "eval_plan_harness": job.EvalPlanHarness})
	result, err := runAudit(client, cfg, log, job)
	if err != nil {
		log.Event("audit_failed", map[string]interface{}{"error": err.Error()})
		fmt.Fprintln(os.Stderr, "audit failed:", err)
		return 1
	}
	log.Event("audit_done", map[string]interface{}{"result": result})
	out, _ := json.MarshalIndent(result, "", "  ")
	fmt.Println(string(out))
	return 0
}
