package main

import (
	"encoding/json"
	"fmt"
	"os"
	"sync"
	"time"
)

// Logger appends newline-delimited JSON events to LogPath and echoes a
// human-readable line to stderr. Deliberately not a "proper" logging
// library -- this needs to be readable with plain grep/tail from a shell,
// per the wrapper's own "inspectable" philosophy.
type Logger struct {
	mu   sync.Mutex
	file *os.File
}

func NewLogger(path string) (*Logger, error) {
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0644)
	if err != nil {
		return nil, fmt.Errorf("opening log file %s: %w", path, err)
	}
	return &Logger{file: f}, nil
}

func (l *Logger) Event(kind string, fields map[string]interface{}) {
	l.mu.Lock()
	defer l.mu.Unlock()
	rec := map[string]interface{}{"ts": time.Now().UTC().Format(time.RFC3339), "event": kind}
	for k, v := range fields {
		rec[k] = v
	}
	line, _ := json.Marshal(rec)
	fmt.Fprintln(os.Stderr, string(line))
	if l.file != nil {
		l.file.Write(line)
		l.file.Write([]byte("\n"))
	}
}

func (l *Logger) Close() {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.file != nil {
		l.file.Close()
	}
}
