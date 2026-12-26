// shellctl is the main server binary that exposes a REST API for managing
// tmux-backed shell jobs inside a sandbox container.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/langgenius/dify/dify-agent-runtime/internal/envvar"
	"github.com/langgenius/dify/dify-agent-runtime/internal/landlock"
	"github.com/langgenius/dify/dify-agent-runtime/internal/server"
)

// Overridden in tests.
var checkLandlockSupport = landlock.CheckSupport

func main() {
	if err := run(); err != nil {
		fmt.Fprintf(os.Stderr, "shellctl: %v\n", err)
		os.Exit(1)
	}
}

func parseServeConfig(args []string) (*server.Config, error) {
	serveCmd := flag.NewFlagSet("serve", flag.ContinueOnError)
	listen := serveCmd.String("listen", "", "address to listen on (host:port)")
	stateDir := serveCmd.String("state-dir", "", "state directory path")
	token := serveCmd.String("token", "", "bearer auth token")
	requireAuthToken := serveCmd.Bool("require-auth-token", false, "require a nonblank bearer auth token")

	if err := serveCmd.Parse(args); err != nil {
		return nil, err
	}

	config, err := server.DefaultConfig()
	if err != nil {
		return nil, fmt.Errorf("config: %w", err)
	}
	if *listen != "" {
		config.Listen = *listen
	}
	if *stateDir != "" {
		config.StateDir = *stateDir
		config.RuntimeDir = filepath.Join(*stateDir, "runtime")
	}
	if *token != "" {
		config.AuthToken = *token
	}
	if *requireAuthToken && strings.TrimSpace(config.AuthToken) == "" {
		return nil, fmt.Errorf("auth token is required: set SHELLCTL_AUTH_TOKEN or --token")
	}
	return config, nil
}

// warnIfLandlockUnavailable logs a startup warning when path isolation is
// enabled on a kernel that does not support Landlock. Startup continues so
// non-Linux environments and /healthz contracts remain unchanged.
func warnIfLandlockUnavailable() {
	if !envvar.PathIsolationEnabled() {
		return
	}
	if err := checkLandlockSupport(); err != nil {
		log.Printf(
			"warning: Landlock path isolation is enabled but unavailable on this kernel (%v); "+
				"jobs will abort with exit code 125 unless %s=false is configured",
			err, envvar.EnvEnablePathIsolation,
		)
	}
}

func run() error {
	if len(os.Args) < 2 || os.Args[1] != "serve" {
		fmt.Fprintf(os.Stderr, "Usage: shellctl serve [flags]\n")
		return nil
	}

	config, err := parseServeConfig(os.Args[2:])
	if err != nil {
		return err
	}

	warnIfLandlockUnavailable()

	// Initialize service (binds and listens on <RuntimeDir>/proxy.sock).
	svc := server.NewService(config)
	if err := svc.Initialize(); err != nil {
		return fmt.Errorf("initialize: %w", err)
	}
	defer svc.Shutdown()

	// Bind and listen on the HTTP API socket before setting PR_SET_DUMPABLE=0
	// so seccomp user-notification supervisors (e.g. OpenShell) can inspect task
	// memory and /proc/<tid>/fd during startup bind/listen for both proxy.sock
	// and the TCP listener. Hardening still runs before background loops and
	// srv.Serve(ln), so no HTTP endpoint or job is admitted while dumpable.
	ln, err := net.Listen("tcp", config.Listen)
	if err != nil {
		return err
	}
	defer func() { _ = ln.Close() }()

	if err := server.HardenProcess(); err != nil {
		log.Printf("warning: failed to harden shellctl process: %v", err)
	}

	svc.StartBackgroundGC()
	svc.StartBackgroundPipeMonitor()

	// Create HTTP server
	handler := server.Handler(svc, config)
	srv := &http.Server{
		Handler:      handler,
		ReadTimeout:  0, // Long-poll requires no read timeout
		WriteTimeout: 0,
	}

	// Graceful shutdown on signal
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	go func() {
		<-ctx.Done()
		log.Println("shutting down...")
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = srv.Shutdown(shutdownCtx)
	}()

	log.Printf("shellctl serving on %s", ln.Addr())
	if err := srv.Serve(ln); err != http.ErrServerClosed {
		return err
	}
	return nil
}
