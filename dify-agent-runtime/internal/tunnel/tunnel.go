// Package tunnel manages reversed HTTP/2-over-WebSocket tunnels between the
// host dify-agent server and sandbox-local Agent Stub CLI clients.
//
// Each tunnel pairs a public tunnel_id (used in REST paths and job env URLs)
// with a 256-bit local tunnel_token stored only in process memory (indexed by
// SHA-256) and in a 0600 file protected per-job by Landlock (ABI v2, with v1 fallback).
package tunnel

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net"
	"net/http"
	"net/http/httputil"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/coder/websocket"
)

const (
	// HeaderTunnelToken carries the local tunnel token from the sandbox CLI
	// over the shared UDS proxy. It is validated and stripped before forwarding.
	HeaderTunnelToken = "X-Dify-Tunnel-Token"

	// DefaultGraceWindow is how long a tunnel stays alive waiting for initial
	// attachment or reconnection after an unexpected WebSocket disconnect.
	DefaultGraceWindow = 30 * time.Second

	// DefaultPendingWaitTimeout is the maximum time an incoming UDS request
	// waits for a reconnecting tunnel before returning 503 tunnel_unavailable.
	DefaultPendingWaitTimeout = 5 * time.Second

	// DefaultPingInterval and DefaultPingTimeout configure WebSocket keepalive.
	DefaultPingInterval = 20 * time.Second
	DefaultPingTimeout  = 10 * time.Second
)

// ErrTunnelNotFound indicates the requested tunnel_id does not exist or is closed.
var ErrTunnelNotFound = errors.New("tunnel not found")

// Option customizes Manager timing parameters (primarily for tests).
type Option func(*Manager)

// WithGraceWindow overrides the tunnel disconnect/attach grace window.
func WithGraceWindow(d time.Duration) Option {
	return func(m *Manager) {
		if d > 0 {
			m.graceWindow = d
		}
	}
}

// WithPendingWaitTimeout overrides how long UDS requests wait for reconnection.
func WithPendingWaitTimeout(d time.Duration) Option {
	return func(m *Manager) {
		if d > 0 {
			m.pendingWaitTimeout = d
		}
	}
}

// WithPingKeepalive overrides WebSocket ping interval and timeout.
// Passing interval <= 0 disables server-initiated pings (client pings are still answered).
func WithPingKeepalive(interval, timeout time.Duration) Option {
	return func(m *Manager) {
		m.pingInterval = interval
		if timeout > 0 {
			m.pingTimeout = timeout
		}
	}
}

// Tunnel holds the runtime state of a single reversed-H2 tunnel.
type Tunnel struct {
	ID        string
	tokenHash [32]byte
	tokenPath string

	mu          sync.Mutex
	conn        *http.ClientConn
	wsCancel    context.CancelFunc
	readyCh     chan struct{}
	readyClosed bool
	graceTimer  *time.Timer
	gen         uint64
	closed      bool
}

func (t *Tunnel) isClosed() bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.closed
}

// detachLocked marks the tunnel closed, stops any grace timer, wakes pending
// waiters, and detaches the active stream. Caller must hold t.mu.
func (t *Tunnel) detachLocked() (*http.ClientConn, context.CancelFunc) {
	t.closed = true
	t.gen++
	if t.graceTimer != nil {
		t.graceTimer.Stop()
		t.graceTimer = nil
	}
	if !t.readyClosed {
		close(t.readyCh)
		t.readyClosed = true
	}
	conn := t.conn
	wsCancel := t.wsCancel
	t.conn = nil
	t.wsCancel = nil
	return conn, wsCancel
}

func closeAttachedStream(conn *http.ClientConn, wsCancel context.CancelFunc) {
	if conn != nil {
		_ = conn.Close()
	}
	if wsCancel != nil {
		wsCancel()
	}
}

// close terminates the tunnel, stops any pending grace timer, wakes waiting
// proxy requests, and closes the active WebSocket/H2 stream.
func (t *Tunnel) close() {
	t.mu.Lock()
	if t.closed {
		t.mu.Unlock()
		return
	}
	conn, wsCancel := t.detachLocked()
	t.mu.Unlock()

	closeAttachedStream(conn, wsCancel)
}

// Manager coordinates active tunnels and serves the shared UDS reverse proxy.
type Manager struct {
	runtimeDir         string
	socketPath         string
	tunnelsDir         string
	graceWindow        time.Duration
	pendingWaitTimeout time.Duration
	pingInterval       time.Duration
	pingTimeout        time.Duration

	// onAcquireWait is an unexported test hook invoked right before acquireConn
	// blocks on readyCh so tests can synchronize deterministically without sleep.
	onAcquireWait func()

	mu          sync.RWMutex
	byID        map[string]*Tunnel
	byTokenHash map[[32]byte]*Tunnel
	listener    net.Listener
	proxyServer *http.Server
	closed      bool
}

// NewManager creates a Manager rooted at runtimeDir (<RuntimeDir>/proxy.sock
// and <RuntimeDir>/tunnels/). Call Start() to begin serving the UDS proxy.
func NewManager(runtimeDir string, opts ...Option) *Manager {
	m := &Manager{
		runtimeDir:         runtimeDir,
		socketPath:         filepath.Join(runtimeDir, "proxy.sock"),
		tunnelsDir:         filepath.Join(runtimeDir, "tunnels"),
		graceWindow:        DefaultGraceWindow,
		pendingWaitTimeout: DefaultPendingWaitTimeout,
		pingInterval:       DefaultPingInterval,
		pingTimeout:        DefaultPingTimeout,
		byID:               make(map[string]*Tunnel),
		byTokenHash:        make(map[[32]byte]*Tunnel),
	}
	for _, opt := range opts {
		if opt != nil {
			opt(m)
		}
	}
	return m
}

// SocketPath returns the shared Unix domain socket path.
func (m *Manager) SocketPath() string {
	return m.socketPath
}

// Start cleans stale socket/token artifacts, creates the tunnels directory,
// and starts listening on the shared UDS reverse proxy with 0600 permissions.
func (m *Manager) Start() error {
	m.mu.Lock()
	defer m.mu.Unlock()

	if m.closed {
		return errors.New("tunnel manager is closed")
	}
	if m.listener != nil {
		return nil
	}

	if err := os.MkdirAll(m.runtimeDir, 0700); err != nil {
		return fmt.Errorf("create runtime dir: %w", err)
	}
	_ = os.Remove(m.socketPath)
	_ = os.RemoveAll(m.tunnelsDir)
	if err := os.MkdirAll(m.tunnelsDir, 0700); err != nil {
		return fmt.Errorf("create tunnels dir: %w", err)
	}

	ln, err := net.Listen("unix", m.socketPath)
	if err != nil {
		return fmt.Errorf("listen proxy socket %s: %w", m.socketPath, err)
	}
	if err := os.Chmod(m.socketPath, 0600); err != nil {
		_ = ln.Close()
		_ = os.Remove(m.socketPath)
		return fmt.Errorf("chmod proxy socket %s: %w", m.socketPath, err)
	}

	srv := &http.Server{
		Handler:           http.HandlerFunc(m.serveProxyHTTP),
		ReadHeaderTimeout: 30 * time.Second,
	}
	m.listener = ln
	m.proxyServer = srv

	go func() {
		if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) && !errors.Is(err, net.ErrClosed) {
			log.Printf("tunnel proxy server error: %v", err)
		}
	}()
	return nil
}

// Create allocates a new tunnel with a 128-bit hex tunnel_id and a 256-bit
// CSPRNG tunnel_token persisted only to <tunnelsDir>/<id>/token (0600).
// The tunnel_token is never returned to callers.
func (m *Manager) Create() (string, error) {
	var idBytes [16]byte
	if _, err := rand.Read(idBytes[:]); err != nil {
		return "", fmt.Errorf("generate tunnel id: %w", err)
	}
	tunnelID := hex.EncodeToString(idBytes[:])

	var tokenBytes [32]byte
	if _, err := rand.Read(tokenBytes[:]); err != nil {
		return "", fmt.Errorf("generate tunnel token: %w", err)
	}
	tunnelToken := base64.RawURLEncoding.EncodeToString(tokenBytes[:])
	tokenHash := sha256.Sum256([]byte(tunnelToken))

	tunnelDir := filepath.Join(m.tunnelsDir, tunnelID)
	if err := os.MkdirAll(tunnelDir, 0700); err != nil {
		return "", fmt.Errorf("create tunnel dir: %w", err)
	}
	if err := os.Chmod(tunnelDir, 0700); err != nil {
		_ = os.RemoveAll(tunnelDir)
		return "", fmt.Errorf("chmod tunnel dir: %w", err)
	}

	tokenPath := filepath.Join(tunnelDir, "token")
	if err := writeSecretFileAtomic(tokenPath, []byte(tunnelToken)); err != nil {
		_ = os.RemoveAll(tunnelDir)
		return "", fmt.Errorf("write tunnel token: %w", err)
	}

	t := &Tunnel{
		ID:        tunnelID,
		tokenHash: tokenHash,
		tokenPath: tokenPath,
		readyCh:   make(chan struct{}),
	}

	m.mu.Lock()
	if m.closed {
		m.mu.Unlock()
		_ = os.RemoveAll(tunnelDir)
		return "", errors.New("tunnel manager is closed")
	}
	m.byID[tunnelID] = t
	m.byTokenHash[tokenHash] = t
	t.mu.Lock()
	initialGen := t.gen
	t.graceTimer = time.AfterFunc(m.graceWindow, func() {
		m.expireTunnel(tunnelID, initialGen)
	})
	t.mu.Unlock()
	m.mu.Unlock()

	return tunnelID, nil
}

// TokenPath returns the on-disk token file path for an active tunnel.
func (m *Manager) TokenPath(tunnelID string) (string, bool) {
	m.mu.RLock()
	t, ok := m.byID[tunnelID]
	m.mu.RUnlock()
	if !ok || t == nil || t.isClosed() {
		return "", false
	}
	return t.tokenPath, true
}

// Delete immediately removes and closes a tunnel and its token directory.
// It is idempotent: deleting an unknown tunnel returns nil.
func (m *Manager) Delete(tunnelID string) error {
	m.mu.Lock()
	t, ok := m.byID[tunnelID]
	if ok {
		delete(m.byID, tunnelID)
		delete(m.byTokenHash, t.tokenHash)
	}
	m.mu.Unlock()

	if !ok || t == nil {
		return nil
	}
	t.close()
	return os.RemoveAll(filepath.Dir(t.tokenPath))
}

func (m *Manager) expireTunnel(tunnelID string, expectedGen uint64) {
	m.mu.Lock()
	t, ok := m.byID[tunnelID]
	if !ok || t == nil {
		m.mu.Unlock()
		return
	}
	t.mu.Lock()
	if t.closed || t.gen != expectedGen {
		t.mu.Unlock()
		m.mu.Unlock()
		return
	}
	conn, wsCancel := t.detachLocked()
	tokenPath := t.tokenPath
	t.mu.Unlock()

	delete(m.byID, tunnelID)
	delete(m.byTokenHash, t.tokenHash)
	m.mu.Unlock()

	closeAttachedStream(conn, wsCancel)
	_ = os.RemoveAll(filepath.Dir(tokenPath))
	log.Printf("tunnel %s expired after grace window", tunnelID)
}

// ServeStream upgrades an HTTP request to WebSocket, wraps it as a reversed
// HTTP/2 ClientConn, attaches it to tunnelID, and blocks until disconnection
// or tunnel closure.
//
// Returns ErrTunnelNotFound (without writing to w) if tunnelID does not exist
// or is already closed so the HTTP handler can emit a 404 JSON error.
func (m *Manager) ServeStream(w http.ResponseWriter, r *http.Request, tunnelID string) error {
	m.mu.RLock()
	t, ok := m.byID[tunnelID]
	closedMgr := m.closed
	m.mu.RUnlock()
	if closedMgr || !ok || t == nil || t.isClosed() {
		return ErrTunnelNotFound
	}

	wsConn, err := websocket.Accept(w, r, &websocket.AcceptOptions{
		// Skips browser CORS Origin check (not TLS cert verification); route is authenticated by bearer token.
		InsecureSkipVerify: true,
	})
	if err != nil {
		// websocket.Accept already wrote the HTTP error response.
		return nil
	}

	// Do not bind websocket.NetConn to r.Context(); after HTTP hijack,
	// request context behavior is unspecified.
	wsCtx, wsCancel := context.WithCancel(context.Background())
	rawConn := websocket.NetConn(wsCtx, wsConn, websocket.MessageBinary)
	connDone := make(chan struct{})
	wrappedConn := &notifyCloseConn{Conn: rawConn, done: connDone}

	protocols := new(http.Protocols)
	protocols.SetUnencryptedHTTP2(true)
	var dialOnce sync.Once
	h2Transport := &http.Transport{
		Protocols:          protocols,
		DisableCompression: true,
		// Prevent HTTP_PROXY/HTTPS_PROXY from intercepting the in-memory WebSocket conn.
		Proxy: nil,
		HTTP2: &http.HTTP2Config{
			StrictMaxConcurrentRequests: true,
		},
		DialContext: func(context.Context, string, string) (net.Conn, error) {
			var dialed net.Conn
			dialOnce.Do(func() {
				dialed = wrappedConn
			})
			if dialed == nil {
				return nil, errors.New("tunnel connection already dialed")
			}
			return dialed, nil
		},
	}
	cc, err := h2Transport.NewClientConn(wsCtx, "http", "agent-stub.local:80")
	if err != nil {
		wsCancel()
		_ = wsConn.Close(websocket.StatusInternalError, "h2 init failed")
		return nil
	}

	// Attach this H2 ClientConn to the tunnel, superseding any previous stream.
	t.mu.Lock()
	if t.closed {
		t.mu.Unlock()
		_ = cc.Close()
		wsCancel()
		_ = wsConn.Close(websocket.StatusNormalClosure, "tunnel closed")
		return nil
	}
	t.gen++
	myGen := t.gen
	if t.graceTimer != nil {
		t.graceTimer.Stop()
		t.graceTimer = nil
	}
	oldConn := t.conn
	oldCancel := t.wsCancel
	t.conn = cc
	t.wsCancel = wsCancel
	if !t.readyClosed {
		close(t.readyCh)
		t.readyClosed = true
	}
	t.mu.Unlock()

	closeAttachedStream(oldConn, oldCancel)

	pingDone := make(chan struct{})
	if m.pingInterval > 0 {
		go m.runPingLoop(wsCtx, wsConn, wsCancel, pingDone)
	} else {
		close(pingDone)
	}

	// Block until the H2 read loop sees EOF/error or the stream is cancelled.
	select {
	case <-connDone:
	case <-wsCtx.Done():
	}

	wsCancel()
	<-pingDone
	_ = cc.Close()
	_ = wsConn.CloseNow()

	// If this stream is still the active stream and the tunnel was not explicitly
	// closed, enter the grace window so dify-agent can reconnect cleanly.
	t.mu.Lock()
	if !t.closed && t.gen == myGen {
		t.conn = nil
		t.wsCancel = nil
		t.readyCh = make(chan struct{})
		t.readyClosed = false
		t.gen++
		graceGen := t.gen
		t.graceTimer = time.AfterFunc(m.graceWindow, func() {
			m.expireTunnel(t.ID, graceGen)
		})
	}
	t.mu.Unlock()

	return nil
}

func (m *Manager) runPingLoop(ctx context.Context, wsConn *websocket.Conn, cancel context.CancelFunc, done chan struct{}) {
	defer close(done)
	ticker := time.NewTicker(m.pingInterval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			pingCtx, pingCancel := context.WithTimeout(ctx, m.pingTimeout)
			err := wsConn.Ping(pingCtx)
			pingCancel()
			if err != nil {
				cancel()
				return
			}
		}
	}
}

// Close terminates all active tunnels (including hijacked WebSocket streams),
// shuts down the local UDS reverse proxy, and removes the socket file.
func (m *Manager) Close() error {
	m.mu.Lock()
	if m.closed {
		m.mu.Unlock()
		return nil
	}
	m.closed = true
	tunnels := make([]*Tunnel, 0, len(m.byID))
	for _, t := range m.byID {
		tunnels = append(tunnels, t)
	}
	m.byID = make(map[string]*Tunnel)
	m.byTokenHash = make(map[[32]byte]*Tunnel)
	srv := m.proxyServer
	ln := m.listener
	m.proxyServer = nil
	m.listener = nil
	socketPath := m.socketPath
	m.mu.Unlock()

	for _, t := range tunnels {
		t.close()
		_ = os.RemoveAll(filepath.Dir(t.tokenPath))
	}

	var closeErr error
	if srv != nil {
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		if err := srv.Shutdown(ctx); err != nil {
			closeErr = srv.Close()
		}
		cancel()
	} else if ln != nil {
		closeErr = ln.Close()
	}
	_ = os.Remove(socketPath)
	return closeErr
}

func (m *Manager) lookupByToken(token string) *Tunnel {
	hash := sha256.Sum256([]byte(token))
	m.mu.RLock()
	t := m.byTokenHash[hash]
	m.mu.RUnlock()
	return t
}

func (m *Manager) firstConnectedTunnel() *Tunnel {
	m.mu.RLock()
	defer m.mu.RUnlock()
	if m.closed {
		return nil
	}
	for _, t := range m.byID {
		if t == nil {
			continue
		}
		t.mu.Lock()
		connected := !t.closed && t.conn != nil
		t.mu.Unlock()
		if connected {
			return t
		}
	}
	return nil
}

// isPublicDifyctlMetadataRequest identifies read-only difyctl discovery
// endpoints that may route over an active tunnel without a caller token.
func isPublicDifyctlMetadataRequest(r *http.Request) bool {
	if r.Method != http.MethodGet {
		return false
	}
	return r.URL.Path == "/difyctl/openapi/v1/_catalog" || r.URL.Path == "/difyctl/openapi/v1/_version"
}

// extractDifyctlToken extracts the per-run tunnel token for /difyctl/* requests,
// accepting either X-Dify-Tunnel-Token or standard Authorization: Bearer <token>
// (used by unmodified difyctl). Non-Bearer Authorization headers are marked
// present with an empty token so callers fail closed with 401.
func extractDifyctlToken(r *http.Request) (token string, present bool) {
	if raw := strings.TrimSpace(r.Header.Get(HeaderTunnelToken)); raw != "" {
		return raw, true
	}
	auth := strings.TrimSpace(r.Header.Get("Authorization"))
	if auth == "" {
		return "", false
	}
	scheme, rest, ok := strings.Cut(auth, " ")
	if !ok || !strings.EqualFold(scheme, "Bearer") {
		return "", true
	}
	return strings.TrimSpace(rest), true
}

func (m *Manager) resolveProxyTunnel(r *http.Request) (*Tunnel, int, string, string) {
	if strings.HasPrefix(r.URL.Path, "/difyctl/") {
		rawToken, hasAuth := extractDifyctlToken(r)
		if !hasAuth {
			// Allow unauthenticated GET /_catalog and /_version to fall back to any connected tunnel.
			if isPublicDifyctlMetadataRequest(r) {
				if t := m.firstConnectedTunnel(); t != nil {
					return t, 0, "", ""
				}
				return nil, http.StatusServiceUnavailable, "tunnel_unavailable", "No active agent stub tunnel is connected"
			}
			return nil, http.StatusUnauthorized, "tunnel_unauthorized", "Missing tunnel token"
		}
		if rawToken == "" {
			return nil, http.StatusUnauthorized, "tunnel_unauthorized", "Invalid tunnel token"
		}
		if t := m.lookupByToken(rawToken); t != nil {
			return t, 0, "", ""
		}
		return nil, http.StatusUnauthorized, "tunnel_unauthorized", "Invalid tunnel token"
	}

	rawToken := strings.TrimSpace(r.Header.Get(HeaderTunnelToken))
	if rawToken == "" {
		return nil, http.StatusUnauthorized, "tunnel_unauthorized", "Missing tunnel token"
	}
	if t := m.lookupByToken(rawToken); t != nil {
		return t, 0, "", ""
	}
	return nil, http.StatusUnauthorized, "tunnel_unauthorized", "Invalid tunnel token"
}

func (m *Manager) acquireConn(ctx context.Context, t *Tunnel) (*http.ClientConn, string, error) {
	deadline := time.NewTimer(m.pendingWaitTimeout)
	defer deadline.Stop()

	for {
		t.mu.Lock()
		if t.closed {
			t.mu.Unlock()
			return nil, "tunnel_closed", errors.New("agent stub tunnel is closed")
		}
		if t.conn != nil {
			cc := t.conn
			t.mu.Unlock()
			return cc, "", nil
		}
		readyCh := t.readyCh
		t.mu.Unlock()

		if m.onAcquireWait != nil {
			m.onAcquireWait()
		}

		select {
		case <-readyCh:
			// Reconnected or closed; re-check state.
		case <-deadline.C:
			return nil, "tunnel_unavailable", errors.New("agent stub tunnel is temporarily unavailable")
		case <-ctx.Done():
			return nil, "", ctx.Err()
		}
	}
}

func (m *Manager) serveProxyHTTP(w http.ResponseWriter, r *http.Request) {
	t, status, errCode, errMsg := m.resolveProxyTunnel(r)
	if t == nil {
		writeProxyDetailError(w, status, errCode, errMsg)
		return
	}

	cc, errCode, err := m.acquireConn(r.Context(), t)
	if err != nil {
		if r.Context().Err() != nil {
			return
		}
		writeProxyDetailError(w, http.StatusServiceUnavailable, errCode, err.Error())
		return
	}

	proxy := &httputil.ReverseProxy{
		Transport:     cc,
		FlushInterval: -1,
		Rewrite: func(pr *httputil.ProxyRequest) {
			pr.Out.URL.Scheme = "http"
			pr.Out.URL.Host = "agent-stub.local"
			pr.Out.Host = "agent-stub.local"
			// Unconditionally strip sandbox-supplied auth headers before forwarding
			// over the tunnel so local tunnel tokens never leak upstream and callers
			// cannot spoof upstream Bearer credentials.
			pr.Out.Header.Del(HeaderTunnelToken)
			pr.Out.Header.Del("Authorization")
			// ReverseProxy already strips RFC 2616 and Connection-listed hop-by-hop headers;
			// clear HTTP/2-forbidden connection/upgrade/te headers defensively.
			pr.Out.Header.Del("Connection")
			pr.Out.Header.Del("Upgrade")
			pr.Out.Header.Del("Te")
		},
		ErrorHandler: func(rw http.ResponseWriter, req *http.Request, proxyErr error) {
			if req.Context().Err() != nil || errors.Is(proxyErr, context.Canceled) {
				return
			}
			// Never auto-retry in-flight requests across a tunnel disconnect.
			writeProxyDetailError(
				rw,
				http.StatusBadGateway,
				"tunnel_disconnected",
				"Agent stub tunnel disconnected while forwarding request",
			)
		},
	}
	proxy.ServeHTTP(w, r)
}

type notifyCloseConn struct {
	net.Conn
	done chan struct{}
	once sync.Once
}

func (c *notifyCloseConn) markDone() {
	c.once.Do(func() {
		close(c.done)
	})
}

func (c *notifyCloseConn) Read(p []byte) (int, error) {
	n, err := c.Conn.Read(p)
	if err != nil {
		c.markDone()
	}
	return n, err
}

func (c *notifyCloseConn) Close() error {
	c.markDone()
	return c.Conn.Close()
}

func writeProxyDetailError(w http.ResponseWriter, status int, code, message string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"detail": map[string]string{
			"code":    code,
			"message": message,
		},
	})
}

func writeSecretFileAtomic(dest string, data []byte) error {
	dir := filepath.Dir(dest)
	tmp, err := os.CreateTemp(dir, ".token-*")
	if err != nil {
		return err
	}
	tmpPath := tmp.Name()
	cleanup := func() {
		_ = os.Remove(tmpPath)
	}
	if err := tmp.Chmod(0600); err != nil {
		_ = tmp.Close()
		cleanup()
		return err
	}
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		cleanup()
		return err
	}
	if err := tmp.Close(); err != nil {
		cleanup()
		return err
	}
	if err := os.Rename(tmpPath, dest); err != nil {
		cleanup()
		return err
	}
	return nil
}
