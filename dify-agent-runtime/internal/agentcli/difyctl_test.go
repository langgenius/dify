package agentcli

import (
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func envSliceToMap(t *testing.T, env []string) map[string]string {
	t.Helper()
	m := make(map[string]string, len(env))
	for _, entry := range env {
		if k, v, ok := strings.Cut(entry, "="); ok {
			if prev, dup := m[k]; dup {
				t.Fatalf("duplicate env key %q (first=%q, second=%q)", k, prev, v)
			}
			m[k] = v
		}
	}
	return m
}

func TestBuildDifyctlEnv(t *testing.T) {
	base := []string{
		"HOME=/home/dify",
		"DIFY_SERVER=https://old.example.com",
		"DIFY_TOKEN=old-token",
		"DIFY_AGENT_WORKSPACE_ID=ws-from-agent",
		"DIFY_CONFIG_DIR=/custom/config",
	}

	got := envSliceToMap(t, buildDifyctlEnv(base, "/run/shellctl/proxy.sock", "tun-secret-123"))

	if want := "http+unix://%2Frun%2Fshellctl%2Fproxy.sock/difyctl"; got["DIFY_SERVER"] != want {
		t.Fatalf("DIFY_SERVER = %q, want %q", got["DIFY_SERVER"], want)
	}
	if got["DIFY_TOKEN"] != "tun-secret-123" {
		t.Fatalf("DIFY_TOKEN = %q, want %q", got["DIFY_TOKEN"], "tun-secret-123")
	}
	if got["DIFY_WORKSPACE_ID"] != "ws-from-agent" {
		t.Fatalf("DIFY_WORKSPACE_ID = %q, want %q", got["DIFY_WORKSPACE_ID"], "ws-from-agent")
	}
	if got["DIFY_CONFIG_DIR"] != "/custom/config" {
		t.Fatalf("DIFY_CONFIG_DIR was mutated: got %q", got["DIFY_CONFIG_DIR"])
	}
}

func TestBuildDifyctlEnvPreservesExplicitWorkspaceID(t *testing.T) {
	base := []string{
		"DIFY_WORKSPACE_ID=ws-explicit",
		"DIFY_AGENT_WORKSPACE_ID=ws-from-agent",
	}

	got := envSliceToMap(t, buildDifyctlEnv(base, "/tmp/proxy.sock", "tok"))
	if got["DIFY_WORKSPACE_ID"] != "ws-explicit" {
		t.Fatalf("DIFY_WORKSPACE_ID = %q, want %q", got["DIFY_WORKSPACE_ID"], "ws-explicit")
	}
}

func TestBuildDifyctlEnvOmitsWorkspaceIDWhenBothEmpty(t *testing.T) {
	got := envSliceToMap(t, buildDifyctlEnv([]string{"HOME=/home/dify"}, "/tmp/proxy.sock", "tok"))
	if _, exists := got["DIFY_WORKSPACE_ID"]; exists {
		t.Fatalf("unexpected DIFY_WORKSPACE_ID=%q", got["DIFY_WORKSPACE_ID"])
	}
	if _, exists := got["DIFY_CONFIG_DIR"]; exists {
		t.Fatalf("unexpected DIFY_CONFIG_DIR=%q", got["DIFY_CONFIG_DIR"])
	}
}

func TestRunDifyctlRejectsDirectHTTPMode(t *testing.T) {
	t.Setenv(EnvAPIBaseURL, "https://agent-stub.example.com/agent-stub")
	t.Setenv(EnvAuthJWE, "jwe-token")

	err := RunDifyctl([]string{"version"})
	if err == nil || !strings.Contains(err.Error(), "reverse-tunnel") {
		t.Fatalf("expected reverse-tunnel error, got %v", err)
	}
}

func TestRunDifyctlRejectsEmptyTokenFile(t *testing.T) {
	dir := t.TempDir()
	sockPath := filepath.Join(dir, "proxy.sock")
	tokenDir := filepath.Join(dir, "tunnels", "tun-1")
	if err := os.MkdirAll(tokenDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tokenDir, "token"), []byte("   \n"), 0o600); err != nil {
		t.Fatal(err)
	}

	t.Setenv(EnvAPIBaseURL, "unix://"+sockPath+"?tunnel=tun-1")
	t.Setenv(EnvAuthJWE, "")

	err := RunDifyctl([]string{"version"})
	if err == nil || !strings.Contains(err.Error(), "empty") {
		t.Fatalf("expected empty token error, got %v", err)
	}
}

func TestRunDifyctlExecsWithTunnelEnvAndVerbatimArgs(t *testing.T) {
	dir := t.TempDir()
	sockPath := filepath.Join(dir, "proxy.sock")
	tokenDir := filepath.Join(dir, "tunnels", "tun-42")
	if err := os.MkdirAll(tokenDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tokenDir, "token"), []byte("secret-tunnel-tok\n"), 0o600); err != nil {
		t.Fatal(err)
	}

	t.Setenv(EnvAPIBaseURL, "unix://"+sockPath+"?tunnel=tun-42")
	t.Setenv(EnvAuthJWE, "")
	t.Setenv(EnvAgentWorkspaceID, "ws-99")
	t.Setenv("DIFY_WORKSPACE_ID", "")
	t.Setenv(EnvDifyctlBin, "/custom/difyctl")

	origExec := execSyscall
	t.Cleanup(func() { execSyscall = origExec })

	var (
		gotBin  string
		gotArgv []string
		gotEnv  []string
	)
	execSyscall = func(argv0 string, argv []string, envv []string) error {
		gotBin = argv0
		gotArgv = append([]string{}, argv...)
		gotEnv = append([]string{}, envv...)
		return nil
	}

	args := []string{"help", "--json", "--help"}
	if err := RunDifyctl(args); err != nil {
		t.Fatalf("RunDifyctl returned unexpected error: %v", err)
	}

	if gotBin != "/custom/difyctl" {
		t.Fatalf("bin = %q, want /custom/difyctl", gotBin)
	}
	wantArgv := []string{"/custom/difyctl", "help", "--json", "--help"}
	if !reflect.DeepEqual(gotArgv, wantArgv) {
		t.Fatalf("argv = %v, want %v", gotArgv, wantArgv)
	}
	envMap := envSliceToMap(t, gotEnv)
	if envMap["DIFY_TOKEN"] != "secret-tunnel-tok" {
		t.Fatalf("DIFY_TOKEN = %q, want secret-tunnel-tok", envMap["DIFY_TOKEN"])
	}
	if envMap["DIFY_WORKSPACE_ID"] != "ws-99" {
		t.Fatalf("DIFY_WORKSPACE_ID = %q, want ws-99", envMap["DIFY_WORKSPACE_ID"])
	}
	if !strings.HasPrefix(envMap["DIFY_SERVER"], "http+unix://") || !strings.HasSuffix(envMap["DIFY_SERVER"], "/difyctl") {
		t.Fatalf("unexpected DIFY_SERVER = %q", envMap["DIFY_SERVER"])
	}
}
