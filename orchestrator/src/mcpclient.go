package main

// Minimal MCP client over the stdio transport: newline-delimited JSON-RPC
// 2.0 against a subprocess. Hand-rolled rather than pulling in a third-party
// Go MCP SDK on purpose -- MCP's core surface (initialize + tools/call) is
// small, and a dependency-free client is easier to audit and won't drift
// out of sync with whatever protocol version outer_loop's own FastMCP
// server speaks. If this doesn't work against the real server, the most
// likely culprit is the transport assumption itself (stdio-over-SSH) --
// see config.go's MCPCommand doc and README.

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"os/exec"
	"sync"
	"sync/atomic"
	"time"
)

type rpcRequest struct {
	JSONRPC string      `json:"jsonrpc"`
	ID      int64       `json:"id,omitempty"`
	Method  string      `json:"method"`
	Params  interface{} `json:"params,omitempty"`
}

type rpcResponse struct {
	JSONRPC string          `json:"jsonrpc"`
	ID      int64           `json:"id"`
	Result  json.RawMessage `json:"result,omitempty"`
	Error   *rpcError       `json:"error,omitempty"`
}

type rpcError struct {
	Code    int    `json:"code"`
	Message string `json:"message"`
}

type callToolResult struct {
	Content           []contentBlock  `json:"content"`
	StructuredContent json.RawMessage `json:"structuredContent,omitempty"`
	IsError           bool            `json:"isError,omitempty"`
}

type contentBlock struct {
	Type string `json:"type"`
	Text string `json:"text,omitempty"`
}

type MCPClient struct {
	cmd     *exec.Cmd
	stdin   *bufio.Writer
	nextID  int64
	mu      sync.Mutex
	pending map[int64]chan rpcResponse
	readErr chan error
}

// NewMCPClient launches cmdArgs[0] with cmdArgs[1:], performs the MCP
// initialize handshake, and returns a ready client. Caller must call
// Close() when done.
func NewMCPClient(cmdArgs []string) (*MCPClient, error) {
	if len(cmdArgs) == 0 {
		return nil, fmt.Errorf("empty mcp_command")
	}
	cmd := exec.Command(cmdArgs[0], cmdArgs[1:]...)
	stdinPipe, err := cmd.StdinPipe()
	if err != nil {
		return nil, fmt.Errorf("stdin pipe: %w", err)
	}
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		return nil, fmt.Errorf("stdout pipe: %w", err)
	}
	// Server's own stderr (logs, tracebacks) passes through to this
	// process's stderr untouched -- useful for debugging a bad handshake.

	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("starting mcp server (%v): %w", cmdArgs, err)
	}

	c := &MCPClient{
		cmd:     cmd,
		stdin:   bufio.NewWriter(stdinPipe),
		pending: make(map[int64]chan rpcResponse),
		readErr: make(chan error, 1),
	}
	go c.readLoop(stdoutPipe)

	if _, err := c.call("initialize", map[string]interface{}{
		"protocolVersion": "2024-11-05",
		"capabilities":    map[string]interface{}{},
		"clientInfo":      map[string]interface{}{"name": "outer-loop-orchestrator", "version": "0.1.0"},
	}, 30*time.Second); err != nil {
		return nil, fmt.Errorf("mcp initialize: %w", err)
	}
	if err := c.notify("notifications/initialized", map[string]interface{}{}); err != nil {
		return nil, fmt.Errorf("mcp initialized notification: %w", err)
	}
	return c, nil
}

// readLoop reads newline-delimited JSON-RPC messages from the server's
// stdout for as long as the process lives, and dispatches each one to
// whichever call() is waiting on that id. Runs until stdout closes (process
// exit) or a malformed line breaks the connection, at which point every
// still-pending call is unblocked via readErr.
func (c *MCPClient) readLoop(stdout io.Reader) {
	scanner := bufio.NewScanner(stdout)
	scanner.Buffer(make([]byte, 0, 64*1024), 16*1024*1024) // tool results can be large
	for scanner.Scan() {
		line := scanner.Bytes()
		if len(line) == 0 {
			continue
		}
		var resp rpcResponse
		if err := json.Unmarshal(line, &resp); err != nil {
			continue // a non-JSON-RPC line (server log noise on stdout) -- skip, don't kill the connection
		}
		if resp.ID == 0 {
			continue // notification from the server -- nothing we currently act on
		}
		c.mu.Lock()
		ch, ok := c.pending[resp.ID]
		if ok {
			delete(c.pending, resp.ID)
		}
		c.mu.Unlock()
		if ok {
			ch <- resp
		}
	}
	err := scanner.Err()
	if err == nil {
		err = fmt.Errorf("mcp server closed its stdout (process exited)")
	}
	select {
	case c.readErr <- err:
	default:
	}
}

func (c *MCPClient) call(method string, params interface{}, timeout time.Duration) (json.RawMessage, error) {
	id := atomic.AddInt64(&c.nextID, 1)
	respCh := make(chan rpcResponse, 1)
	c.mu.Lock()
	c.pending[id] = respCh
	c.mu.Unlock()

	req := rpcRequest{JSONRPC: "2.0", ID: id, Method: method, Params: params}
	line, err := json.Marshal(req)
	if err != nil {
		return nil, err
	}
	c.mu.Lock()
	_, werr := c.stdin.Write(append(line, '\n'))
	if werr == nil {
		werr = c.stdin.Flush()
	}
	c.mu.Unlock()
	if werr != nil {
		return nil, fmt.Errorf("writing request: %w", werr)
	}

	select {
	case resp := <-respCh:
		if resp.Error != nil {
			return nil, fmt.Errorf("mcp error %d: %s", resp.Error.Code, resp.Error.Message)
		}
		return resp.Result, nil
	case err := <-c.readErr:
		return nil, fmt.Errorf("mcp server connection: %w", err)
	case <-time.After(timeout):
		c.mu.Lock()
		delete(c.pending, id)
		c.mu.Unlock()
		return nil, fmt.Errorf("timed out waiting for %s response after %s", method, timeout)
	}
}

func (c *MCPClient) notify(method string, params interface{}) error {
	req := rpcRequest{JSONRPC: "2.0", Method: method, Params: params} // no ID => notification
	line, err := json.Marshal(req)
	if err != nil {
		return err
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if _, err := c.stdin.Write(append(line, '\n')); err != nil {
		return err
	}
	return c.stdin.Flush()
}

// CallTool invokes one MCP tool and returns its result unmarshaled into a
// map. Handles both structuredContent (preferred, when the server declares
// an output schema) and a single JSON text content block (FastMCP's
// default for a tool returning a plain dict) -- see the module comment for
// why both are handled.
func (c *MCPClient) CallTool(name string, arguments map[string]interface{}, timeout time.Duration) (map[string]interface{}, error) {
	raw, err := c.call("tools/call", map[string]interface{}{
		"name":      name,
		"arguments": arguments,
	}, timeout)
	if err != nil {
		return nil, fmt.Errorf("calling tool %s: %w", name, err)
	}
	var result callToolResult
	if err := json.Unmarshal(raw, &result); err != nil {
		return nil, fmt.Errorf("parsing tool result for %s: %w", name, err)
	}
	if result.IsError {
		msg := ""
		for _, b := range result.Content {
			msg += b.Text
		}
		return nil, fmt.Errorf("tool %s returned an error: %s", name, msg)
	}
	if len(result.StructuredContent) > 0 {
		var out map[string]interface{}
		if err := json.Unmarshal(result.StructuredContent, &out); err != nil {
			return nil, fmt.Errorf("parsing structuredContent for %s: %w", name, err)
		}
		return out, nil
	}
	for _, b := range result.Content {
		if b.Type == "text" && b.Text != "" {
			var out map[string]interface{}
			if err := json.Unmarshal([]byte(b.Text), &out); err == nil {
				return out, nil
			}
			// Not JSON -- return it under a synthetic key rather than fail
			// outright, so callers can still see what came back.
			return map[string]interface{}{"_raw_text": b.Text}, nil
		}
	}
	return map[string]interface{}{}, nil
}

func (c *MCPClient) Close() {
	if c.cmd != nil && c.cmd.Process != nil {
		_ = c.cmd.Process.Kill()
	}
}
