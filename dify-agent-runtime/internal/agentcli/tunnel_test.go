package agentcli

import (
	"bytes"
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestParseEndpoint_Unix(t *testing.T) {
	ep, err := ParseEndpoint("unix:///tmp/shellctl/runtime/proxy.sock?tunnel=abc_123-XYZ")
	if err != nil {
		t.Fatalf("ParseEndpoint valid unix: %v", err)
	}
	if ep.URL != "http://agent-stub.local/agent-stub" {
		t.Errorf("URL = %q, want http://agent-stub.local/agent-stub", ep.URL)
	}
	if ep.SocketPath != "/tmp/shellctl/runtime/proxy.sock" {
		t.Errorf("SocketPath = %q", ep.SocketPath)
	}
	wantToken := filepath.Join("/tmp/shellctl/runtime", "tunnels", "abc_123-XYZ", "token")
	if ep.TokenFile != wantToken {
		t.Errorf("TokenFile = %q, want %q", ep.TokenFile, wantToken)
	}

	invalid := []struct {
		name string
		raw  string
	}{
		{"host present", "unix://localhost/tmp/proxy.sock?tunnel=abc"},
		{"userinfo present", "unix://user@/tmp/proxy.sock?tunnel=abc"},
		{"fragment present", "unix:///tmp/proxy.sock?tunnel=abc#frag"},
		{"relative path", "unix:relative/proxy.sock?tunnel=abc"},
		{"missing query", "unix:///tmp/proxy.sock"},
		{"empty tunnel", "unix:///tmp/proxy.sock?tunnel="},
		{"extra query param", "unix:///tmp/proxy.sock?tunnel=abc&foo=bar"},
		{"duplicate tunnel param", "unix:///tmp/proxy.sock?tunnel=abc&tunnel=def"},
		{"path traversal dots", "unix:///tmp/proxy.sock?tunnel=.."},
		{"path traversal slash", "unix:///tmp/proxy.sock?tunnel=a/b"},
		{"path traversal encoded", "unix:///tmp/proxy.sock?tunnel=..%2Fetc"},
		{"backslash in tunnel", "unix:///tmp/proxy.sock?tunnel=a%5Cb"},
	}
	for _, tc := range invalid {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := ParseEndpoint(tc.raw); err == nil {
				t.Fatalf("ParseEndpoint(%q) succeeded, want error", tc.raw)
			}
		})
	}
}

func TestReadAndHasEnvironment_UnixIgnoresJWE(t *testing.T) {
	rawURL := "unix:///tmp/rt/proxy.sock?tunnel=deadbeef01"
	t.Setenv(EnvAPIBaseURL, rawURL)
	t.Setenv(EnvAuthJWE, "")

	if !HasEnvironment() {
		t.Fatal("HasEnvironment() = false for valid unix:// without JWE, want true")
	}
	env, err := ReadEnvironment()
	if err != nil {
		t.Fatalf("ReadEnvironment() error = %v", err)
	}
	if env.URL != "http://agent-stub.local/agent-stub" {
		t.Errorf("env.URL = %q", env.URL)
	}
	if env.AuthJWE != "" {
		t.Errorf("env.AuthJWE = %q, want empty", env.AuthJWE)
	}
	if env.Endpoint == nil || env.Endpoint.SocketPath != "/tmp/rt/proxy.sock" {
		t.Fatalf("unexpected env.Endpoint: %+v", env.Endpoint)
	}

	// Even if JWE is set in env, unix:// ignores it.
	t.Setenv(EnvAuthJWE, "stale-jwe-must-be-ignored")
	env2, err := ReadEnvironment()
	if err != nil {
		t.Fatalf("ReadEnvironment() with stale JWE: %v", err)
	}
	if env2.AuthJWE != "" {
		t.Fatalf("env2.AuthJWE = %q, want empty in unix mode", env2.AuthJWE)
	}

	// Direct HTTP still requires JWE.
	t.Setenv(EnvAPIBaseURL, "http://127.0.0.1:8000")
	t.Setenv(EnvAuthJWE, "")
	if HasEnvironment() {
		t.Fatal("HasEnvironment() = true for http:// without JWE, want false")
	}
	if _, err := ReadEnvironment(); err == nil {
		t.Fatal("ReadEnvironment() succeeded for http:// without JWE")
	}
}

func TestUnixControlPlaneClientAndKnowledgeAndDirectDataPlane(t *testing.T) {
	runtimeDir := t.TempDir()
	socketPath := filepath.Join(runtimeDir, "proxy.sock")
	tunnelID := "0123456789abcdef0123456789abcdef"
	tokenDir := filepath.Join(runtimeDir, "tunnels", tunnelID)
	if err := os.MkdirAll(tokenDir, 0700); err != nil {
		t.Fatal(err)
	}
	const secretToken = "secret-tunnel-token-xyz"
	if err := os.WriteFile(filepath.Join(tokenDir, "token"), []byte(secretToken+"\n"), 0600); err != nil {
		t.Fatal(err)
	}

	// Set a broken HTTP_PROXY to prove UDS transport ignores proxy env vars.
	t.Setenv("HTTP_PROXY", "http://127.0.0.1:1")
	t.Setenv("http_proxy", "http://127.0.0.1:1")

	ln, err := net.Listen("unix", socketPath)
	if err != nil {
		t.Fatalf("listen unix: %v", err)
	}
	defer func() { _ = ln.Close() }()

	srv := &http.Server{
		Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if got := r.Header.Get(headerTunnelToken); got != secretToken {
				t.Errorf("X-Dify-Tunnel-Token = %q, want %q", got, secretToken)
			}
			if got := r.Header.Get("Authorization"); got != "" {
				t.Errorf("Authorization must not be sent over UDS tunnel, got %q", got)
			}
			switch r.URL.Path {
			case "/agent-stub/connections":
				_ = json.NewEncoder(w).Encode(ConnectResponse{ConnectionID: "conn-uds-1", Status: "connected"})
			case "/agent-stub/knowledge/commands":
				var req map[string]any
				_ = json.NewDecoder(r.Body).Decode(&req)
				_ = json.NewEncoder(w).Encode(map[string]any{
					"version":    1,
					"command_id": req["command_id"],
					"command":    req["command"],
					"status":     "ok",
					"data":       map[string]any{"spaces": []string{"docs"}},
				})
			default:
				http.NotFound(w, r)
			}
		}),
	}
	go func() { _ = srv.Serve(ln) }()
	defer func() { _ = srv.Close() }()

	t.Setenv(EnvAPIBaseURL, "unix://"+socketPath+"?tunnel="+tunnelID)
	t.Setenv(EnvAuthJWE, "")
	env, err := ReadEnvironment()
	if err != nil {
		t.Fatalf("ReadEnvironment: %v", err)
	}

	client, err := NewStubClient(env)
	if err != nil {
		t.Fatalf("NewStubClient: %v", err)
	}
	defer func() { _ = client.Close() }()

	connResp, err := client.Connect(context.Background(), []string{"dify-agent", "connect"}, "")
	if err != nil {
		t.Fatalf("Connect over UDS: %v", err)
	}
	if connResp.ConnectionID != "conn-uds-1" {
		t.Fatalf("ConnectionID = %q, want conn-uds-1", connResp.ConnectionID)
	}

	// Knowledge command over UDS
	var kOut bytes.Buffer
	if err := RunKnowledge(context.Background(), env, map[string]any{
		"version":    1,
		"command_id": "cmd-uds-1",
		"command":    "spaces",
	}, &kOut); err != nil {
		t.Fatalf("RunKnowledge over UDS: %v", err)
	}
	if !strings.Contains(kOut.String(), `"cmd-uds-1"`) {
		t.Fatalf("unexpected knowledge output: %s", kOut.String())
	}

	// Data-plane DownloadFromURL stays on direct HTTP (does not dial UDS).
	t.Setenv("HTTP_PROXY", "")
	t.Setenv("http_proxy", "")
	fileServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get(headerTunnelToken) != "" {
			t.Errorf("data-plane download must not send tunnel token")
		}
		_, _ = w.Write([]byte("file-payload"))
	}))
	defer fileServer.Close()

	downloaded, err := client.DownloadFromURL(fileServer.URL + "/signed-file")
	if err != nil {
		t.Fatalf("DownloadFromURL: %v", err)
	}
	if string(downloaded) != "file-payload" {
		t.Fatalf("downloaded = %q, want file-payload", string(downloaded))
	}
}

func TestCheckAgentStubHTTPError_TunnelCodes(t *testing.T) {
	cases := []struct {
		status int
		code   string
		want   string
	}{
		{503, "tunnel_unavailable", "tunnel is unavailable"},
		{503, "tunnel_closed", "tunnel is closed"},
		{502, "tunnel_disconnected", "tunnel disconnected"},
	}
	for _, tc := range cases {
		body, _ := json.Marshal(map[string]any{
			"detail": map[string]string{
				"code":    tc.code,
				"message": "detail msg",
			},
		})
		err := checkAgentStubHTTPError(body, tc.status)
		if err == nil {
			t.Fatalf("%s: expected error", tc.code)
		}
		if !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%s: error = %q, want substring %q", tc.code, err.Error(), tc.want)
		}
		if strings.Contains(err.Error(), "5 minutes") {
			t.Errorf("%s: must not misreport JWE 5-minute expiration: %q", tc.code, err.Error())
		}
	}
}
