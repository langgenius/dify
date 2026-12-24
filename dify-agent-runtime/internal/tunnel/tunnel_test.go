package tunnel

import (
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/coder/websocket"
)

func dialUDSClient(socketPath string) *http.Client {
	return &http.Client{
		Transport: &http.Transport{
			DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
				return (&net.Dialer{}).DialContext(ctx, "unix", socketPath)
			},
			Proxy: nil,
		},
	}
}

type singleConnListener struct {
	mu       sync.Mutex
	conn     net.Conn
	accepted bool
	closed   chan struct{}
	once     sync.Once
	addr     net.Addr
}

func newSingleConnListener(conn net.Conn) *singleConnListener {
	return &singleConnListener{
		conn:   conn,
		closed: make(chan struct{}),
		addr:   conn.LocalAddr(),
	}
}

func (l *singleConnListener) Accept() (net.Conn, error) {
	l.mu.Lock()
	if l.conn != nil {
		conn := l.conn
		l.conn = nil
		l.accepted = true
		l.mu.Unlock()
		return conn, nil
	}
	l.mu.Unlock()

	<-l.closed
	return nil, net.ErrClosed
}

func (l *singleConnListener) Accepted() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.accepted
}

func (l *singleConnListener) Close() error {
	l.mu.Lock()
	l.conn = nil
	l.mu.Unlock()
	l.once.Do(func() {
		close(l.closed)
	})
	return nil
}

func (l *singleConnListener) Addr() net.Addr {
	return l.addr
}

func startTestH2OverWSClient(
	t *testing.T,
	wsURL string,
	handler http.Handler,
) (cancel func(), done <-chan struct{}) {
	t.Helper()

	ctx, cancelFn := context.WithCancel(context.Background())
	wsConn, _, err := websocket.Dial(ctx, wsURL, nil)
	if err != nil {
		cancelFn()
		t.Fatalf("websocket.Dial(%s): %v", wsURL, err)
	}
	netConn := websocket.NetConn(ctx, wsConn, websocket.MessageBinary)
	ln := newSingleConnListener(netConn)
	connClosed := make(chan struct{})
	var closeConnOnce sync.Once
	protocols := new(http.Protocols)
	protocols.SetUnencryptedHTTP2(true)
	srv := &http.Server{
		Handler:   handler,
		Protocols: protocols,
		ConnState: func(_ net.Conn, state http.ConnState) {
			if state == http.StateClosed {
				closeConnOnce.Do(func() { close(connClosed) })
				_ = ln.Close()
			}
		},
	}
	doneCh := make(chan struct{})
	go func() {
		defer close(doneCh)
		_ = srv.Serve(ln)
		if ln.Accepted() {
			<-connClosed
		}
	}()
	return func() {
		cancelFn()
		_ = srv.Close()
		_ = ln.Close()
		_ = netConn.Close()
		_ = wsConn.CloseNow()
	}, doneCh
}

func TestManagerCreateTokenPermissionsAndDelete(t *testing.T) {
	runtimeDir := t.TempDir()
	mgr := NewManager(runtimeDir)
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}
	defer func() { _ = mgr.Close() }()

	// Verify proxy.sock has 0600 permissions.
	sockInfo, err := os.Stat(mgr.SocketPath())
	if err != nil {
		t.Fatalf("stat proxy.sock: %v", err)
	}
	if perm := sockInfo.Mode().Perm(); perm != 0600 {
		t.Fatalf("proxy.sock perm = %o, want 0600", perm)
	}

	tunnelID, err := mgr.Create()
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	if !regexp.MustCompile(`^[0-9a-f]{32}$`).MatchString(tunnelID) {
		t.Fatalf("tunnel_id = %q, want 32 lowercase hex chars", tunnelID)
	}

	tokenPath, ok := mgr.TokenPath(tunnelID)
	if !ok {
		t.Fatal("TokenPath returned !ok for active tunnel")
	}
	dirInfo, err := os.Stat(filepath.Dir(tokenPath))
	if err != nil {
		t.Fatalf("stat tunnel dir: %v", err)
	}
	if perm := dirInfo.Mode().Perm(); perm != 0700 {
		t.Fatalf("tunnel dir perm = %o, want 0700", perm)
	}
	fileInfo, err := os.Stat(tokenPath)
	if err != nil {
		t.Fatalf("stat token file: %v", err)
	}
	if perm := fileInfo.Mode().Perm(); perm != 0600 {
		t.Fatalf("token file perm = %o, want 0600", perm)
	}
	tokenBytes, err := os.ReadFile(tokenPath)
	if err != nil {
		t.Fatalf("read token file: %v", err)
	}
	if len(strings.TrimSpace(string(tokenBytes))) < 32 {
		t.Fatalf("token too short: %q", string(tokenBytes))
	}

	if err := mgr.Delete(tunnelID); err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if _, ok := mgr.TokenPath(tunnelID); ok {
		t.Fatal("TokenPath returned ok after Delete")
	}
	if _, err := os.Stat(filepath.Dir(tokenPath)); !os.IsNotExist(err) {
		t.Fatalf("tunnel dir still exists after Delete: %v", err)
	}
	// Idempotent delete.
	if err := mgr.Delete(tunnelID); err != nil {
		t.Fatalf("second Delete: %v", err)
	}
}

func TestReversedH2OverWSForwardingHeadersConcurrencyAndCancel(t *testing.T) {
	runtimeDir := t.TempDir()
	mgr := NewManager(runtimeDir, WithPingKeepalive(0, 0))
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}
	defer func() { _ = mgr.Close() }()

	tunnelID, err := mgr.Create()
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	tokenPath, _ := mgr.TokenPath(tunnelID)
	rawToken, err := os.ReadFile(tokenPath)
	if err != nil {
		t.Fatalf("read token: %v", err)
	}
	token := strings.TrimSpace(string(rawToken))

	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/tunnels/{id}/stream", func(w http.ResponseWriter, r *http.Request) {
		if err := mgr.ServeStream(w, r, r.PathValue("id")); err != nil {
			http.Error(w, err.Error(), http.StatusNotFound)
		}
	})
	ts := httptest.NewServer(mux)
	defer ts.Close()

	hangEntered := make(chan struct{})
	cancelled := make(chan struct{}, 1)
	h2Handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get(HeaderTunnelToken) != "" {
			t.Errorf("X-Dify-Tunnel-Token leaked to H2 server")
		}
		if r.Host != "agent-stub.local" {
			t.Errorf("Host = %q, want agent-stub.local", r.Host)
		}
		if r.Header.Get("X-Custom-Hop") != "" {
			t.Errorf("hop-by-hop X-Custom-Hop leaked to H2 server: %q", r.Header.Get("X-Custom-Hop"))
		}
		if r.Header.Get("Connection") != "" {
			t.Errorf("Connection header leaked to H2 server: %q", r.Header.Get("Connection"))
		}
		if r.URL.Path == "/agent-stub/hang" {
			close(hangEntered)
			<-r.Context().Done()
			select {
			case cancelled <- struct{}{}:
			default:
			}
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("X-Test-Echo", r.URL.RawQuery)
		_ = json.NewEncoder(w).Encode(map[string]any{
			"path":   r.URL.Path,
			"query":  r.URL.RawQuery,
			"method": r.Method,
		})
	})

	wsURL := "ws" + strings.TrimPrefix(ts.URL, "http") + "/v1/tunnels/" + tunnelID + "/stream"
	cancelWS, wsDone := startTestH2OverWSClient(t, wsURL, h2Handler)
	defer func() {
		cancelWS()
		<-wsDone
	}()

	udsClient := dialUDSClient(mgr.SocketPath())

	// Missing token -> 401
	req, _ := http.NewRequest(http.MethodGet, "http://agent-stub.local/agent-stub/config/manifest", nil)
	resp, err := udsClient.Do(req)
	if err != nil {
		t.Fatalf("missing token request: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("missing token status = %d, want 401", resp.StatusCode)
	}

	// Wrong token -> 401
	req, _ = http.NewRequest(http.MethodGet, "http://agent-stub.local/agent-stub/config/manifest", nil)
	req.Header.Set(HeaderTunnelToken, "wrong-token")
	resp, err = udsClient.Do(req)
	if err != nil {
		t.Fatalf("wrong token request: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("wrong token status = %d, want 401", resp.StatusCode)
	}

	// Valid multiplexed concurrent requests with forged Host and hop-by-hop headers.
	var wg sync.WaitGroup
	for i := 0; i < 6; i++ {
		wg.Add(1)
		go func(idx int) {
			defer wg.Done()
			req, _ := http.NewRequest(http.MethodPost, "http://forged.example/agent-stub/files/upload-request?expose_expiration=true", strings.NewReader(`{}`))
			req.Header.Set(HeaderTunnelToken, token)
			req.Header.Set("Connection", "X-Custom-Hop")
			req.Header.Set("X-Custom-Hop", "drop-me")
			resp, err := udsClient.Do(req)
			if err != nil {
				t.Errorf("concurrent req %d failed: %v", idx, err)
				return
			}
			defer func() { _ = resp.Body.Close() }()
			if resp.StatusCode != http.StatusOK {
				body, _ := io.ReadAll(resp.Body)
				t.Errorf("concurrent req %d status = %d body=%s", idx, resp.StatusCode, string(body))
				return
			}
			if gotEcho := resp.Header.Get("X-Test-Echo"); gotEcho != "expose_expiration=true" {
				t.Errorf("concurrent req %d X-Test-Echo = %q, want expose_expiration=true", idx, gotEcho)
			}
			var decoded map[string]any
			if err := json.NewDecoder(resp.Body).Decode(&decoded); err != nil {
				t.Errorf("decode req %d: %v", idx, err)
				return
			}
			if decoded["path"] != "/agent-stub/files/upload-request" || decoded["query"] != "expose_expiration=true" {
				t.Errorf("unexpected decoded response: %+v", decoded)
			}
		}(i)
	}
	wg.Wait()

	// Cancellation propagation via RST_STREAM, synchronized on handler entry.
	reqCtx, reqCancel := context.WithCancel(context.Background())
	hangReq, _ := http.NewRequestWithContext(reqCtx, http.MethodPost, "http://agent-stub.local/agent-stub/hang", nil)
	hangReq.Header.Set(HeaderTunnelToken, token)
	hangDone := make(chan struct{})
	go func() {
		defer close(hangDone)
		_, _ = udsClient.Do(hangReq)
	}()

	select {
	case <-hangEntered:
	case <-time.After(3 * time.Second):
		t.Fatal("hang request did not reach H2 server")
	}
	reqCancel()

	select {
	case <-cancelled:
	case <-time.After(3 * time.Second):
		t.Fatal("H2 server did not observe cancellation from UDS client disconnect")
	}
	<-hangDone
}

func TestDisconnectInFlightReturns502AndReconnectWakesPendingRequest(t *testing.T) {
	runtimeDir := t.TempDir()
	pendingWaiting := make(chan struct{}, 1)
	mgr := NewManager(
		runtimeDir,
		WithGraceWindow(2*time.Second),
		WithPendingWaitTimeout(2*time.Second),
		WithPingKeepalive(0, 0),
	)
	mgr.onAcquireWait = func() {
		select {
		case pendingWaiting <- struct{}{}:
		default:
		}
	}
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}
	defer func() { _ = mgr.Close() }()

	tunnelID, err := mgr.Create()
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	tokenPath, _ := mgr.TokenPath(tunnelID)
	rawToken, _ := os.ReadFile(tokenPath)
	token := strings.TrimSpace(string(rawToken))

	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/tunnels/{id}/stream", func(w http.ResponseWriter, r *http.Request) {
		if err := mgr.ServeStream(w, r, r.PathValue("id")); err != nil {
			http.Error(w, err.Error(), http.StatusNotFound)
		}
	})
	ts := httptest.NewServer(mux)
	defer ts.Close()
	wsURL := "ws" + strings.TrimPrefix(ts.URL, "http") + "/v1/tunnels/" + tunnelID + "/stream"

	var calls atomic.Int32
	inFlightStarted := make(chan struct{})
	h2Handler1 := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		close(inFlightStarted)
		<-r.Context().Done()
	})

	cancelWS1, wsDone1 := startTestH2OverWSClient(t, wsURL, h2Handler1)
	udsClient := dialUDSClient(mgr.SocketPath())

	// Start in-flight request, then disconnect WS1 abruptly.
	inFlightRespCh := make(chan *http.Response, 1)
	inFlightErrCh := make(chan error, 1)
	go func() {
		req, _ := http.NewRequest(http.MethodPost, "http://agent-stub.local/agent-stub/knowledge/commands", strings.NewReader(`{}`))
		req.Header.Set(HeaderTunnelToken, token)
		resp, err := udsClient.Do(req)
		if err != nil {
			inFlightErrCh <- err
			return
		}
		inFlightRespCh <- resp
	}()

	select {
	case <-inFlightStarted:
	case <-time.After(3 * time.Second):
		t.Fatal("in-flight request did not reach H2 server")
	}
	cancelWS1()
	<-wsDone1

	select {
	case err := <-inFlightErrCh:
		t.Fatalf("unexpected transport error instead of 502: %v", err)
	case resp := <-inFlightRespCh:
		body, _ := io.ReadAll(resp.Body)
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusBadGateway {
			t.Fatalf("in-flight disconnect status = %d, want 502; body=%s", resp.StatusCode, string(body))
		}
		if !strings.Contains(string(body), `"tunnel_disconnected"`) {
			t.Fatalf("expected tunnel_disconnected code, got %s", string(body))
		}
	case <-time.After(3 * time.Second):
		t.Fatal("timed out waiting for 502 on disconnected in-flight request")
	}
	if calls.Load() != 1 {
		t.Fatalf("expected exactly 1 upstream invocation (no auto-retry), got %d", calls.Load())
	}

	// Drain any earlier signal from initial attach if it raced before WS1 attached.
	select {
	case <-pendingWaiting:
	default:
	}

	// Now tunnel is in grace window: send a new UDS request, wait until it enters
	// acquireConn's wait state, then reconnect WS2.
	pendingRespCh := make(chan *http.Response, 1)
	pendingErrCh := make(chan error, 1)
	go func() {
		req, _ := http.NewRequest(http.MethodGet, "http://agent-stub.local/agent-stub/config/manifest", nil)
		req.Header.Set(HeaderTunnelToken, token)
		resp, err := udsClient.Do(req)
		if err != nil {
			pendingErrCh <- err
			return
		}
		pendingRespCh <- resp
	}()

	select {
	case <-pendingWaiting:
	case <-time.After(3 * time.Second):
		t.Fatal("pending request did not enter acquireConn wait")
	}
	h2Handler2 := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"ok":true}`))
	})
	cancelWS2, wsDone2 := startTestH2OverWSClient(t, wsURL, h2Handler2)
	defer func() {
		cancelWS2()
		<-wsDone2
	}()

	select {
	case err := <-pendingErrCh:
		t.Fatalf("pending request error: %v", err)
	case resp := <-pendingRespCh:
		body, _ := io.ReadAll(resp.Body)
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusOK || string(body) != `{"ok":true}` {
			t.Fatalf("reconnected response = %d %s, want 200 {\"ok\":true}", resp.StatusCode, string(body))
		}
	case <-time.After(3 * time.Second):
		t.Fatal("pending request did not complete after reconnect")
	}
}

func TestGraceWindowExpiryAndPendingTimeoutAndExplicitDelete(t *testing.T) {
	runtimeDir := t.TempDir()
	mgr := NewManager(
		runtimeDir,
		WithGraceWindow(250*time.Millisecond),
		WithPendingWaitTimeout(80*time.Millisecond),
		WithPingKeepalive(0, 0),
	)
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}
	defer func() { _ = mgr.Close() }()

	// 1) Pending wait timeout -> 503 tunnel_unavailable, then grace expiry deletes token dir.
	tunnelID, err := mgr.Create()
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	tokenPath, _ := mgr.TokenPath(tunnelID)
	rawToken, _ := os.ReadFile(tokenPath)
	token := strings.TrimSpace(string(rawToken))

	udsClient := dialUDSClient(mgr.SocketPath())
	req, _ := http.NewRequest(http.MethodGet, "http://agent-stub.local/agent-stub/config/manifest", nil)
	req.Header.Set(HeaderTunnelToken, token)
	resp, err := udsClient.Do(req)
	if err != nil {
		t.Fatalf("pending timeout req: %v", err)
	}
	body, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusServiceUnavailable || !strings.Contains(string(body), `"tunnel_unavailable"`) {
		t.Fatalf("got %d %s, want 503 tunnel_unavailable", resp.StatusCode, string(body))
	}

	// Wait for grace window to expire tunnel and remove token dir.
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		if _, ok := mgr.TokenPath(tunnelID); !ok {
			if _, statErr := os.Stat(filepath.Dir(tokenPath)); os.IsNotExist(statErr) {
				break
			}
		}
		time.Sleep(20 * time.Millisecond)
	}
	if _, ok := mgr.TokenPath(tunnelID); ok {
		t.Fatal("tunnel did not expire after grace window")
	}

	// 2) Explicit Delete while a request is waiting -> 503 tunnel_closed immediately.
	deleteWaiting := make(chan struct{}, 1)
	mgr2 := NewManager(
		t.TempDir(),
		WithGraceWindow(5*time.Second),
		WithPendingWaitTimeout(5*time.Second),
		WithPingKeepalive(0, 0),
	)
	mgr2.onAcquireWait = func() {
		select {
		case deleteWaiting <- struct{}{}:
		default:
		}
	}
	if err := mgr2.Start(); err != nil {
		t.Fatalf("Start mgr2: %v", err)
	}
	defer func() { _ = mgr2.Close() }()

	tid2, err := mgr2.Create()
	if err != nil {
		t.Fatalf("Create tid2: %v", err)
	}
	tp2, _ := mgr2.TokenPath(tid2)
	tok2Bytes, _ := os.ReadFile(tp2)
	tok2 := strings.TrimSpace(string(tok2Bytes))

	udsClient2 := dialUDSClient(mgr2.SocketPath())
	go func() {
		<-deleteWaiting
		_ = mgr2.Delete(tid2)
	}()
	req2, _ := http.NewRequest(http.MethodGet, "http://agent-stub.local/agent-stub/config/manifest", nil)
	req2.Header.Set(HeaderTunnelToken, tok2)
	resp2, err := udsClient2.Do(req2)
	if err != nil {
		t.Fatalf("deleted tunnel req: %v", err)
	}
	body2, _ := io.ReadAll(resp2.Body)
	_ = resp2.Body.Close()
	if resp2.StatusCode != http.StatusServiceUnavailable || !strings.Contains(string(body2), `"tunnel_closed"`) {
		t.Fatalf("got %d %s, want 503 tunnel_closed", resp2.StatusCode, string(body2))
	}
}

func TestActiveStreamReplacementSupersedesOldWithoutEnteringGraceWindow(t *testing.T) {
	mgr := NewManager(
		t.TempDir(),
		WithGraceWindow(120*time.Millisecond),
		WithPendingWaitTimeout(1*time.Second),
		WithPingKeepalive(0, 0),
	)
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}
	defer func() { _ = mgr.Close() }()

	tunnelID, err := mgr.Create()
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	tokenPath, _ := mgr.TokenPath(tunnelID)
	rawToken, _ := os.ReadFile(tokenPath)
	token := strings.TrimSpace(string(rawToken))

	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/tunnels/{id}/stream", func(w http.ResponseWriter, r *http.Request) {
		if err := mgr.ServeStream(w, r, r.PathValue("id")); err != nil {
			http.Error(w, err.Error(), http.StatusNotFound)
		}
	})
	ts := httptest.NewServer(mux)
	defer ts.Close()
	wsURL := "ws" + strings.TrimPrefix(ts.URL, "http") + "/v1/tunnels/" + tunnelID + "/stream"

	cancelWS1, wsDone1 := startTestH2OverWSClient(t, wsURL, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte("ws1"))
	}))
	defer cancelWS1()

	udsClient := dialUDSClient(mgr.SocketPath())
	req1, _ := http.NewRequest(http.MethodGet, "http://agent-stub.local/agent-stub/ping", nil)
	req1.Header.Set(HeaderTunnelToken, token)
	resp1, err := udsClient.Do(req1)
	if err != nil {
		t.Fatalf("req1: %v", err)
	}
	body1, _ := io.ReadAll(resp1.Body)
	_ = resp1.Body.Close()
	if string(body1) != "ws1" {
		t.Fatalf("req1 body = %q, want ws1", string(body1))
	}

	// Attach WS2 while WS1 is still active: WS1 must be superseded and closed,
	// and WS1's teardown must NOT start the grace timer (guarded by t.gen == myGen).
	cancelWS2, wsDone2 := startTestH2OverWSClient(t, wsURL, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte("ws2"))
	}))
	defer func() {
		cancelWS2()
		<-wsDone2
	}()

	select {
	case <-wsDone1:
	case <-time.After(3 * time.Second):
		t.Fatal("WS1 was not closed when superseded by WS2")
	}

	// Wait longer than graceWindow to confirm the tunnel did not expire.
	time.Sleep(220 * time.Millisecond)

	req2, _ := http.NewRequest(http.MethodGet, "http://agent-stub.local/agent-stub/ping", nil)
	req2.Header.Set(HeaderTunnelToken, token)
	resp2, err := udsClient.Do(req2)
	if err != nil {
		t.Fatalf("req2: %v", err)
	}
	body2, _ := io.ReadAll(resp2.Body)
	_ = resp2.Body.Close()
	if resp2.StatusCode != http.StatusOK || string(body2) != "ws2" {
		t.Fatalf("req2 = %d %q, want 200 ws2", resp2.StatusCode, string(body2))
	}
}

func TestManagerCloseTerminatesActiveHijackedStreamAndCleansArtifacts(t *testing.T) {
	mgr := NewManager(t.TempDir(), WithPingKeepalive(0, 0))
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}

	tunnelID, err := mgr.Create()
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	tokenPath, _ := mgr.TokenPath(tunnelID)
	rawToken, err := os.ReadFile(tokenPath)
	if err != nil {
		t.Fatalf("read token: %v", err)
	}
	token := strings.TrimSpace(string(rawToken))
	tunnelDir := filepath.Dir(tokenPath)
	sockPath := mgr.SocketPath()

	serveDone := make(chan struct{})
	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/tunnels/{id}/stream", func(w http.ResponseWriter, r *http.Request) {
		defer close(serveDone)
		_ = mgr.ServeStream(w, r, r.PathValue("id"))
	})
	ts := httptest.NewServer(mux)
	defer ts.Close()
	wsURL := "ws" + strings.TrimPrefix(ts.URL, "http") + "/v1/tunnels/" + tunnelID + "/stream"

	cancelWS, wsDone := startTestH2OverWSClient(t, wsURL, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	defer cancelWS()

	// Complete one UDS request over the tunnel to deterministically confirm the
	// stream is attached and serving before invoking Manager.Close().
	udsClient := dialUDSClient(sockPath)
	req, _ := http.NewRequest(http.MethodGet, "http://agent-stub.local/agent-stub/ping", nil)
	req.Header.Set(HeaderTunnelToken, token)
	resp, err := udsClient.Do(req)
	if err != nil {
		t.Fatalf("probe request before Close: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("probe status = %d, want 200", resp.StatusCode)
	}

	if err := mgr.Close(); err != nil {
		t.Fatalf("Close: %v", err)
	}

	select {
	case <-serveDone:
	case <-time.After(3 * time.Second):
		t.Fatal("ServeStream did not return after Manager.Close()")
	}
	select {
	case <-wsDone:
	case <-time.After(3 * time.Second):
		t.Fatal("WS peer did not observe close after Manager.Close()")
	}
	if _, err := os.Stat(sockPath); !os.IsNotExist(err) {
		t.Fatalf("proxy.sock still exists after Close: %v", err)
	}
	if _, err := os.Stat(tunnelDir); !os.IsNotExist(err) {
		t.Fatalf("tunnel dir still exists after Close: %v", err)
	}
}

func TestPingKeepaliveTimeoutCancelsStalledConnection(t *testing.T) {
	mgr := NewManager(
		t.TempDir(),
		WithGraceWindow(2*time.Second),
		WithPingKeepalive(20*time.Millisecond, 30*time.Millisecond),
	)
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}
	defer func() { _ = mgr.Close() }()

	tunnelID, err := mgr.Create()
	if err != nil {
		t.Fatalf("Create: %v", err)
	}

	serveDone := make(chan struct{})
	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/tunnels/{id}/stream", func(w http.ResponseWriter, r *http.Request) {
		defer close(serveDone)
		_ = mgr.ServeStream(w, r, r.PathValue("id"))
	})
	ts := httptest.NewServer(mux)
	defer ts.Close()
	wsURL := "ws" + strings.TrimPrefix(ts.URL, "http") + "/v1/tunnels/" + tunnelID + "/stream"

	// Dial WebSocket without starting any Read loop on wsConn so client never answers server Pings.
	wsConn, _, err := websocket.Dial(context.Background(), wsURL, nil)
	if err != nil {
		t.Fatalf("websocket.Dial: %v", err)
	}
	defer func() { _ = wsConn.CloseNow() }()

	select {
	case <-serveDone:
	case <-time.After(2 * time.Second):
		t.Fatal("ServeStream did not terminate after ping keepalive timeout")
	}

	// Tunnel must remain alive in its grace window for reconnection.
	if _, ok := mgr.TokenPath(tunnelID); !ok {
		t.Fatal("tunnel should remain active in grace window after ping timeout")
	}
}

func TestDifyctlProxyBearerAuthStripsHeadersAndPreservesPath(t *testing.T) {
	mgr := NewManager(t.TempDir(), WithGraceWindow(2*time.Second), WithPingKeepalive(0, 0))
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}
	defer func() { _ = mgr.Close() }()

	tunnelID, err := mgr.Create()
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	tokenPath, ok := mgr.TokenPath(tunnelID)
	if !ok {
		t.Fatal("TokenPath returned false")
	}
	tokenBytes, err := os.ReadFile(tokenPath)
	if err != nil {
		t.Fatalf("read token: %v", err)
	}
	token := strings.TrimSpace(string(tokenBytes))

	var (
		gotMu         sync.Mutex
		gotPath       string
		gotAuthHeader string
		gotTokHeader  string
	)
	readGot := func() (string, string, string) {
		gotMu.Lock()
		defer gotMu.Unlock()
		return gotPath, gotAuthHeader, gotTokHeader
	}
	h2Handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotMu.Lock()
		gotPath = r.URL.RequestURI()
		gotAuthHeader = r.Header.Get("Authorization")
		gotTokHeader = r.Header.Get(HeaderTunnelToken)
		gotMu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"ok":true}`)
	})

	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/tunnels/{id}/stream", func(w http.ResponseWriter, r *http.Request) {
		_ = mgr.ServeStream(w, r, r.PathValue("id"))
	})
	ts := httptest.NewServer(mux)
	defer ts.Close()

	wsURL := "ws" + strings.TrimPrefix(ts.URL, "http") + "/v1/tunnels/" + tunnelID + "/stream"
	cancelWS, wsDone := startTestH2OverWSClient(t, wsURL, h2Handler)
	defer func() {
		cancelWS()
		<-wsDone
	}()

	udsClient := dialUDSClient(mgr.SocketPath())

	// 1a. Pure Authorization: Bearer <tunnel_token> (without X-Dify-Tunnel-Token) authenticates, preserves path, and strips auth headers.
	req, _ := http.NewRequest(http.MethodGet, "http://localhost/difyctl/openapi/v1/workspaces?limit=5", nil)
	req.Header.Set("Authorization", "Bearer "+token)
	resp, err := udsClient.Do(req)
	if err != nil {
		t.Fatalf("difyctl bearer request: %v", err)
	}
	_, _ = io.Copy(io.Discard, resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d, want 200", resp.StatusCode)
	}
	path, authHdr, tokHdr := readGot()
	if path != "/difyctl/openapi/v1/workspaces?limit=5" {
		t.Fatalf("forwarded path = %q, want verbatim /difyctl/openapi/v1/workspaces?limit=5", path)
	}
	if authHdr != "" || tokHdr != "" {
		t.Fatalf("expected stripped auth headers on bearer path, got Authorization=%q X-Dify-Tunnel-Token=%q", authHdr, tokHdr)
	}

	// 1b. X-Dify-Tunnel-Token takes precedence over a differing/invalid Authorization header and both headers are stripped upstream.
	dualReq, _ := http.NewRequest(http.MethodGet, "http://localhost/difyctl/openapi/v1/workspaces?limit=10", nil)
	dualReq.Header.Set(HeaderTunnelToken, token)
	dualReq.Header.Set("Authorization", "Bearer ignored-when-tunnel-header-present")
	dualResp, err := udsClient.Do(dualReq)
	if err != nil {
		t.Fatalf("difyctl dual-header request: %v", err)
	}
	_, _ = io.Copy(io.Discard, dualResp.Body)
	_ = dualResp.Body.Close()
	if dualResp.StatusCode != http.StatusOK {
		t.Fatalf("dual-header status = %d, want 200", dualResp.StatusCode)
	}
	path, authHdr, tokHdr = readGot()
	if path != "/difyctl/openapi/v1/workspaces?limit=10" {
		t.Fatalf("dual-header forwarded path = %q, want verbatim /difyctl/openapi/v1/workspaces?limit=10", path)
	}
	if authHdr != "" || tokHdr != "" {
		t.Fatalf("expected both headers stripped on dual-header path, got Authorization=%q X-Dify-Tunnel-Token=%q", authHdr, tokHdr)
	}

	// 2. /difyctl/* without token on protected path returns 401 tunnel_unauthorized.
	unauthReq, _ := http.NewRequest(http.MethodGet, "http://localhost/difyctl/openapi/v1/workspaces", nil)
	unauthResp, err := udsClient.Do(unauthReq)
	if err != nil {
		t.Fatalf("unauth request: %v", err)
	}
	_ = unauthResp.Body.Close()
	if unauthResp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("unauth status = %d, want 401", unauthResp.StatusCode)
	}

	// 3. Unauthenticated GET /difyctl/openapi/v1/_catalog & /_version route to active tunnel.
	for _, pubPath := range []string{"/difyctl/openapi/v1/_catalog", "/difyctl/openapi/v1/_version"} {
		pubReq, _ := http.NewRequest(http.MethodGet, "http://localhost"+pubPath, nil)
		pubResp, err := udsClient.Do(pubReq)
		if err != nil {
			t.Fatalf("public %s request: %v", pubPath, err)
		}
		_ = pubResp.Body.Close()
		if pubResp.StatusCode != http.StatusOK {
			t.Fatalf("public %s status = %d, want 200", pubPath, pubResp.StatusCode)
		}
		if pubGotPath, _, _ := readGot(); pubGotPath != pubPath {
			t.Fatalf("public path = %q, want %q", pubGotPath, pubPath)
		}
	}

	// 4. Invalid token on public metadata path still returns 401.
	badPubReq, _ := http.NewRequest(http.MethodGet, "http://localhost/difyctl/openapi/v1/_catalog", nil)
	badPubReq.Header.Set("Authorization", "Bearer wrong-token")
	badPubResp, err := udsClient.Do(badPubReq)
	if err != nil {
		t.Fatalf("bad token public request: %v", err)
	}
	_ = badPubResp.Body.Close()
	if badPubResp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("bad token public status = %d, want 401", badPubResp.StatusCode)
	}

	// 4b. Non-GET on public metadata path without token returns 401.
	postPubReq, _ := http.NewRequest(http.MethodPost, "http://localhost/difyctl/openapi/v1/_catalog", nil)
	postPubResp, err := udsClient.Do(postPubReq)
	if err != nil {
		t.Fatalf("POST public metadata request: %v", err)
	}
	_ = postPubResp.Body.Close()
	if postPubResp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("POST public metadata status = %d, want 401", postPubResp.StatusCode)
	}

	// 4c. Non-Bearer Authorization header on /difyctl/* returns 401.
	basicReq, _ := http.NewRequest(http.MethodGet, "http://localhost/difyctl/openapi/v1/_catalog", nil)
	basicReq.Header.Set("Authorization", "Basic dXNlcjpwYXNz")
	basicResp, err := udsClient.Do(basicReq)
	if err != nil {
		t.Fatalf("Basic auth request: %v", err)
	}
	_ = basicResp.Body.Close()
	if basicResp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("Basic auth status = %d, want 401", basicResp.StatusCode)
	}

	// 5. /agent-stub/* still rejects Authorization: Bearer without X-Dify-Tunnel-Token.
	stubReq, _ := http.NewRequest(http.MethodGet, "http://localhost/agent-stub/ping", nil)
	stubReq.Header.Set("Authorization", "Bearer "+token)
	stubResp, err := udsClient.Do(stubReq)
	if err != nil {
		t.Fatalf("agent-stub bearer request: %v", err)
	}
	_ = stubResp.Body.Close()
	if stubResp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("agent-stub bearer status = %d, want 401", stubResp.StatusCode)
	}
}

func TestDifyctlPublicMetadataReturns503WhenNoTunnelConnected(t *testing.T) {
	mgr := NewManager(t.TempDir(), WithGraceWindow(2*time.Second), WithPingKeepalive(0, 0))
	if err := mgr.Start(); err != nil {
		t.Fatalf("Start: %v", err)
	}
	defer func() { _ = mgr.Close() }()

	// Create a tunnel that has NOT yet attached a WebSocket stream.
	if _, err := mgr.Create(); err != nil {
		t.Fatalf("Create: %v", err)
	}

	udsClient := dialUDSClient(mgr.SocketPath())
	req, _ := http.NewRequest(http.MethodGet, "http://localhost/difyctl/openapi/v1/_catalog", nil)
	resp, err := udsClient.Do(req)
	if err != nil {
		t.Fatalf("catalog request: %v", err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusServiceUnavailable {
		t.Fatalf("status = %d, want 503", resp.StatusCode)
	}
	var body struct {
		Detail struct {
			Code string `json:"code"`
		} `json:"detail"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		t.Fatalf("decode 503 body: %v", err)
	}
	if body.Detail.Code != "tunnel_unavailable" {
		t.Fatalf("code = %q, want tunnel_unavailable", body.Detail.Code)
	}
}
