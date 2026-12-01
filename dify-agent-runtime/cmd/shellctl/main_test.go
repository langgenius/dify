package main

import (
	"path/filepath"
	"testing"
)

func TestParseServeConfigSyncsRuntimeDirWithStateDir(t *testing.T) {
	t.Setenv("SHELLCTL_SNAPSHOT_TIMEOUT", "")
	stateDir := filepath.Join(t.TempDir(), "custom-state")

	cfg, err := parseServeConfig([]string{"--state-dir", stateDir})
	if err != nil {
		t.Fatalf("parseServeConfig: %v", err)
	}
	if cfg.StateDir != stateDir {
		t.Fatalf("StateDir = %q, want %q", cfg.StateDir, stateDir)
	}
	wantRuntimeDir := filepath.Join(stateDir, "runtime")
	if cfg.RuntimeDir != wantRuntimeDir {
		t.Fatalf("RuntimeDir = %q, want %q", cfg.RuntimeDir, wantRuntimeDir)
	}
	if cfg.ProxySocket() != filepath.Join(wantRuntimeDir, "proxy.sock") {
		t.Fatalf("ProxySocket = %q", cfg.ProxySocket())
	}
}
