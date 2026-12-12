package server

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/coder/websocket"

	"github.com/langgenius/dify/dify-agent-runtime/internal/envvar"
	"github.com/langgenius/dify/dify-agent-runtime/internal/jobmode"
)

func newTunnelTestService(t *testing.T, authToken string) (*Service, *Config) {
	t.Helper()
	stateDir := t.TempDir()
	cfg := mustDefaultConfig(t)
	cfg.StateDir = stateDir
	cfg.RuntimeDir = filepath.Join(stateDir, "runtime")
	cfg.DefaultCwd = t.TempDir()
	cfg.AllowedCwdRoots = nil
	cfg.AuthToken = authToken
	svc := NewService(cfg)
	if err := svc.tunnels.Start(); err != nil {
		t.Fatalf("start tunnels: %v", err)
	}
	t.Cleanup(func() {
		svc.Shutdown()
	})
	return svc, cfg
}

func TestHealthzAdvertisesTunnelV1Capability(t *testing.T) {
	svc, cfg := newTunnelTestService(t, "secret-token")
	ts := httptest.NewServer(Handler(svc, cfg))
	defer ts.Close()

	resp, err := http.Get(ts.URL + "/healthz")
	if err != nil {
		t.Fatalf("GET /healthz: %v", err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d, want 200", resp.StatusCode)
	}
	var payload HealthResponse
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		t.Fatalf("decode healthz: %v", err)
	}
	if payload.Status != HealthStatus {
		t.Fatalf("status = %q, want %q", payload.Status, HealthStatus)
	}
	if len(payload.Capabilities) != 1 || payload.Capabilities[0] != "tunnel_v1" {
		t.Fatalf("capabilities = %v, want [tunnel_v1]", payload.Capabilities)
	}
}

func TestTunnelHTTPControlPlaneLifecycleAndAuth(t *testing.T) {
	svc, cfg := newTunnelTestService(t, "secret-token")
	ts := httptest.NewServer(Handler(svc, cfg))
	defer ts.Close()

	// Unauthenticated POST /v1/tunnels -> 401
	resp, err := http.Post(ts.URL+"/v1/tunnels", "application/json", strings.NewReader(`{}`))
	if err != nil {
		t.Fatalf("POST /v1/tunnels unauth: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("unauth POST status = %d, want 401", resp.StatusCode)
	}

	// Authenticated POST /v1/tunnels -> 201 with tunnel_id only (never tunnel_token)
	req, _ := http.NewRequest(http.MethodPost, ts.URL+"/v1/tunnels", nil)
	req.Header.Set("Authorization", "Bearer secret-token")
	resp, err = http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("POST /v1/tunnels auth: %v", err)
	}
	rawBody, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusCreated {
		t.Fatalf("POST /v1/tunnels status = %d body=%s, want 201", resp.StatusCode, string(rawBody))
	}
	var created map[string]any
	if err := json.Unmarshal(rawBody, &created); err != nil {
		t.Fatalf("unmarshal create response: %v", err)
	}
	tunnelID, ok := created["tunnel_id"].(string)
	if !ok || tunnelID == "" {
		t.Fatalf("missing tunnel_id in response: %s", string(rawBody))
	}
	if _, hasToken := created["tunnel_token"]; hasToken {
		t.Fatalf("POST /v1/tunnels must never return tunnel_token: %s", string(rawBody))
	}
	if len(created) != 1 {
		t.Fatalf("unexpected extra fields in create response: %s", string(rawBody))
	}

	// Unauthenticated and wrong-token GET /v1/tunnels/{id}/stream -> 401
	for _, authHeader := range []string{"", "Bearer wrong-token"} {
		unauthStreamReq, _ := http.NewRequest(http.MethodGet, ts.URL+"/v1/tunnels/"+tunnelID+"/stream", nil)
		if authHeader != "" {
			unauthStreamReq.Header.Set("Authorization", authHeader)
		}
		unauthStreamResp, err := http.DefaultClient.Do(unauthStreamReq)
		if err != nil {
			t.Fatalf("GET stream unauth (%q): %v", authHeader, err)
		}
		_ = unauthStreamResp.Body.Close()
		if unauthStreamResp.StatusCode != http.StatusUnauthorized {
			t.Fatalf("unauth GET stream (%q) status = %d, want 401", authHeader, unauthStreamResp.StatusCode)
		}
	}

	// Unauthenticated and wrong-token DELETE /v1/tunnels/{id} -> 401
	for _, authHeader := range []string{"", "Bearer wrong-token"} {
		unauthDelReq, _ := http.NewRequest(http.MethodDelete, ts.URL+"/v1/tunnels/"+tunnelID, nil)
		if authHeader != "" {
			unauthDelReq.Header.Set("Authorization", authHeader)
		}
		unauthDelResp, err := http.DefaultClient.Do(unauthDelReq)
		if err != nil {
			t.Fatalf("DELETE tunnel unauth (%q): %v", authHeader, err)
		}
		_ = unauthDelResp.Body.Close()
		if unauthDelResp.StatusCode != http.StatusUnauthorized {
			t.Fatalf("unauth DELETE tunnel (%q) status = %d, want 401", authHeader, unauthDelResp.StatusCode)
		}
	}

	// Stream endpoint for unknown tunnel -> 404 tunnel_not_found
	unknownReq, _ := http.NewRequest(http.MethodGet, ts.URL+"/v1/tunnels/does-not-exist/stream", nil)
	unknownReq.Header.Set("Authorization", "Bearer secret-token")
	unknownResp, err := http.DefaultClient.Do(unknownReq)
	if err != nil {
		t.Fatalf("GET unknown stream: %v", err)
	}
	unknownBody, _ := io.ReadAll(unknownResp.Body)
	_ = unknownResp.Body.Close()
	if unknownResp.StatusCode != http.StatusNotFound || !strings.Contains(string(unknownBody), "tunnel_not_found") {
		t.Fatalf("unknown stream = %d %s, want 404 tunnel_not_found", unknownResp.StatusCode, string(unknownBody))
	}

	// WebSocket upgrade succeeds through statusRecorder.Unwrap
	wsURL := "ws" + strings.TrimPrefix(ts.URL, "http") + "/v1/tunnels/" + tunnelID + "/stream"
	wsConn, _, err := websocket.Dial(context.Background(), wsURL, &websocket.DialOptions{
		HTTPHeader: http.Header{"Authorization": []string{"Bearer secret-token"}},
	})
	if err != nil {
		t.Fatalf("websocket.Dial valid tunnel: %v", err)
	}
	_ = wsConn.CloseNow()

	// DELETE /v1/tunnels/{id} -> 204 and idempotent
	for i := 0; i < 2; i++ {
		delReq, _ := http.NewRequest(http.MethodDelete, ts.URL+"/v1/tunnels/"+tunnelID, nil)
		delReq.Header.Set("Authorization", "Bearer secret-token")
		delResp, err := http.DefaultClient.Do(delReq)
		if err != nil {
			t.Fatalf("DELETE tunnel attempt %d: %v", i, err)
		}
		_ = delResp.Body.Close()
		if delResp.StatusCode != http.StatusNoContent {
			t.Fatalf("DELETE tunnel attempt %d status = %d, want 204", i, delResp.StatusCode)
		}
	}
}

func TestRunJobRejectsUnknownTunnelID(t *testing.T) {
	svc, cfg := newTunnelTestService(t, "")
	if err := os.MkdirAll(cfg.JobsDir(), 0700); err != nil {
		t.Fatal(err)
	}
	db := setupTestDB(t, cfg.StateDir)
	t.Cleanup(func() { _ = db.Close() })
	svc.db = db

	cwd := cfg.DefaultCwd
	_, err := svc.RunJob(&RunJobRequest{
		Script:   "echo hi",
		Cwd:      &cwd,
		TunnelID: "nonexistent-tunnel",
		Mode:     jobmode.Stdio,
	})
	if err == nil {
		t.Fatal("expected error for unknown tunnel_id")
	}
	se, ok := err.(*ServerError)
	if !ok || se.StatusCode != 404 || se.Code != "tunnel_not_found" {
		t.Fatalf("got error %v, want 404 tunnel_not_found", err)
	}
}

func TestBuildRunnerArgsIncludesROFileForTunnel(t *testing.T) {
	cfg := &Config{RuntimeDir: "/tmp/rt"}
	tc := NewTmuxController(cfg)

	withoutTunnel := tc.buildRunnerArgs("/jobs/1", "1", "/cwd", jobmode.PTY, "")
	if len(withoutTunnel) != 5 || withoutTunnel[0] != cfg.RunnerPath() {
		t.Fatalf("unexpected args without tunnel: %v", withoutTunnel)
	}

	tokenPath := "/tmp/rt/tunnels/abc/token"
	withTunnel := tc.buildRunnerArgs("/jobs/1", "1", "/cwd", jobmode.Stdio, tokenPath)
	expected := []string{cfg.RunnerPath(), "--ro-file", tokenPath, "/jobs/1", "1", "/cwd", "stdio"}
	if strings.Join(withTunnel, "|") != strings.Join(expected, "|") {
		t.Fatalf("args with tunnel = %v, want %v", withTunnel, expected)
	}
}

func TestRunJobTunnelEnvInjectionStripsJWEAndDoesNotMutateRequest(t *testing.T) {
	svc, cfg := newTunnelTestService(t, "")
	if err := os.MkdirAll(cfg.JobsDir(), 0700); err != nil {
		t.Fatal(err)
	}
	db := setupTestDB(t, cfg.StateDir)
	t.Cleanup(func() { _ = db.Close() })
	svc.db = db

	// Intercept tmux invocations with a deterministic stub binary so no real host
	// tmux server is started and we can assert the exact --ro-file command args.
	fakeBinDir := t.TempDir()
	tmuxLog := filepath.Join(fakeBinDir, "tmux.log")
	fakeTmux := filepath.Join(fakeBinDir, "tmux")
	script := fmt.Sprintf(`#!/bin/sh
printf '%%s\n' "$*" >> %q
for arg in "$@"; do
  if [ "$arg" = "list-sessions" ]; then
    echo "no server running" >&2
    exit 1
  fi
done
echo "stub tmux refused session launch" >&2
exit 1
`, tmuxLog)
	if err := os.WriteFile(fakeTmux, []byte(script), 0700); err != nil {
		t.Fatalf("write fake tmux: %v", err)
	}
	t.Setenv("PATH", fakeBinDir+":"+os.Getenv("PATH"))

	tunnelID, err := svc.CreateTunnel()
	if err != nil {
		t.Fatalf("CreateTunnel: %v", err)
	}
	wantTokenPath, ok := svc.tunnels.TokenPath(tunnelID)
	if !ok {
		t.Fatal("missing tunnel token path")
	}

	cwd := cfg.DefaultCwd
	origEnv := map[string]string{
		"FOO":                         "bar",
		envvar.EnvAgentStubAuthJWE:    "must-be-stripped",
		envvar.EnvAgentStubAPIBaseURL: "http://old.example.com",
	}
	req := &RunJobRequest{
		Script:   "true",
		Cwd:      &cwd,
		Env:      origEnv,
		TunnelID: tunnelID,
		Mode:     jobmode.Stdio,
		Timeout:  0.1,
	}
	res, err := svc.RunJob(req)
	if err != nil {
		t.Fatalf("RunJob returned unexpected error: %v", err)
	}
	if res == nil || res.Status != StatusFailed {
		t.Fatalf("RunJob result = %+v, want StatusFailed from stub tmux", res)
	}

	// Caller env map must not be mutated.
	if origEnv[envvar.EnvAgentStubAuthJWE] != "must-be-stripped" {
		t.Fatal("RunJob mutated caller req.Env")
	}

	entries, err := os.ReadDir(cfg.JobsDir())
	if err != nil || len(entries) != 1 {
		t.Fatalf("expected 1 job dir, got entries=%v err=%v", entries, err)
	}
	envBytes, err := os.ReadFile(filepath.Join(cfg.JobsDir(), entries[0].Name(), ".job-env.json"))
	if err != nil {
		t.Fatalf("read .job-env.json: %v", err)
	}
	var written map[string]string
	if err := json.Unmarshal(envBytes, &written); err != nil {
		t.Fatalf("unmarshal .job-env.json: %v", err)
	}
	wantURL := "unix://" + cfg.ProxySocket() + "?tunnel=" + tunnelID
	if written[envvar.EnvAgentStubAPIBaseURL] != wantURL {
		t.Fatalf("%s = %q, want %q", envvar.EnvAgentStubAPIBaseURL, written[envvar.EnvAgentStubAPIBaseURL], wantURL)
	}
	if _, exists := written[envvar.EnvAgentStubAuthJWE]; exists {
		t.Fatalf("%s must be stripped in tunnel mode", envvar.EnvAgentStubAuthJWE)
	}
	if written["FOO"] != "bar" {
		t.Fatalf("FOO = %q, want bar", written["FOO"])
	}

	tmuxCalls, err := os.ReadFile(tmuxLog)
	if err != nil {
		t.Fatalf("read tmux log: %v", err)
	}
	if !strings.Contains(string(tmuxCalls), "--ro-file") || !strings.Contains(string(tmuxCalls), wantTokenPath) {
		t.Fatalf("expected tmux invocation to pass --ro-file %s, got:\n%s", wantTokenPath, string(tmuxCalls))
	}
}

func TestRunJobTunnelIDAndSuspendLatchInteraction(t *testing.T) {
	svc, cfg := newTunnelTestService(t, "")
	cwd := cfg.DefaultCwd

	// 1) Invalid tunnel_id must fail with 404 without interrupting an in-flight suspension save.
	interrupted := false
	if err := svc.suspend.begin(func() (bool, error) { return false, nil }, func() { interrupted = true }); err != nil {
		t.Fatalf("suspend.begin: %v", err)
	}
	_, err := svc.RunJob(&RunJobRequest{
		Script:   "true",
		Cwd:      &cwd,
		TunnelID: "missing-tunnel",
		Mode:     jobmode.Stdio,
	})
	se, ok := err.(*ServerError)
	if !ok || se.StatusCode != 404 || se.Code != "tunnel_not_found" {
		t.Fatalf("RunJob with missing tunnel err = %v, want 404 tunnel_not_found", err)
	}
	if interrupted {
		t.Fatal("invalid tunnel_id must not interrupt in-flight suspension save")
	}

	// 2) Once the suspension latch is sealed, even a valid tunnel_id must fail with 503 sandbox_suspending.
	if !svc.suspend.seal() {
		t.Fatal("expected suspend.seal() to succeed")
	}
	tunnelID, err := svc.CreateTunnel()
	if err != nil {
		t.Fatalf("CreateTunnel: %v", err)
	}
	_, err = svc.RunJob(&RunJobRequest{
		Script:   "true",
		Cwd:      &cwd,
		TunnelID: tunnelID,
		Mode:     jobmode.Stdio,
	})
	se, ok = err.(*ServerError)
	if !ok || se.StatusCode != 503 || se.Code != "sandbox_suspending" {
		t.Fatalf("RunJob on sealed sandbox err = %v, want 503 sandbox_suspending", err)
	}
}
