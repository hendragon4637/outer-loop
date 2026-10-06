package main

// Smoke test against testdata/fake_mcp_server.py -- validates the hand-
// rolled JSON-RPC/stdio framing (initialize handshake, tools/call id
// matching, structuredContent vs. plain-JSON-text parsing, isError, and
// unknown-method errors) without needing a real outer_loop server. Not a
// test of outer_loop's own tool semantics -- see forward.go/audit.go's own
// reasoning for those; this only proves the transport works.

import (
	"os/exec"
	"testing"
	"time"
)

func TestMCPClientProtocol(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 not available")
	}
	client, err := NewMCPClient([]string{"python3", "testdata/fake_mcp_server.py"})
	if err != nil {
		t.Fatalf("NewMCPClient: %v", err)
	}
	defer client.Close()

	t.Run("plain JSON text result", func(t *testing.T) {
		res, err := client.CallTool("echo_text", map[string]interface{}{"a": 1}, 5*time.Second)
		if err != nil {
			t.Fatalf("CallTool: %v", err)
		}
		echoed, ok := res["echoed"].(map[string]interface{})
		if !ok || echoed["a"].(float64) != 1 {
			t.Fatalf("unexpected result: %#v", res)
		}
	})

	t.Run("job_status shape", func(t *testing.T) {
		res, err := client.CallTool("job_status", map[string]interface{}{"job_id": "j1"}, 5*time.Second)
		if err != nil {
			t.Fatalf("CallTool: %v", err)
		}
		if res["status"] != "done" {
			t.Fatalf("unexpected status: %#v", res)
		}
	})

	t.Run("isError surfaces as Go error", func(t *testing.T) {
		_, err := client.CallTool("boom", nil, 5*time.Second)
		if err == nil {
			t.Fatalf("expected an error from the boom tool")
		}
	})

	t.Run("unknown tool surfaces JSON-RPC error", func(t *testing.T) {
		_, err := client.CallTool("does_not_exist", nil, 5*time.Second)
		if err == nil {
			t.Fatalf("expected an error for an unknown tool")
		}
	})
}
