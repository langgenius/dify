package server

import (
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"time"
)

const (
	DefaultListen                        = "127.0.0.1:8765"
	DefaultTimeoutSeconds                = 30.0
	DefaultMaxWaitTimeoutSeconds         = 600.0
	DefaultIdleFlushSeconds              = 0.5
	DefaultTerminalCols                  = 200
	DefaultTerminalRows                  = 50
	DefaultOutputLimitBytes              = 16 * 1024
	MaxOutputLimitBytes                  = 512 * 1024
	DefaultListLimit                     = 50
	MaxListLimit                         = 200
	DefaultTerminateGraceSeconds         = 10.0
	DefaultGCIntervalSeconds             = 60.0
	DefaultGCFinishedJobRetentionSeconds = 300.0
	DefaultPollInterval                  = 5 * time.Millisecond
	DefaultMaxPollInterval               = 50 * time.Millisecond
	DefaultPipeMonitorInterval           = 1 * time.Second
	DefaultPipeReadyTimeout              = 10 * time.Second
	DefaultSQLiteBusyTimeoutMs           = 5000
	DefaultAuthTokenEnv                  = "SHELLCTL_AUTH_TOKEN"
	DefaultWorkspaceCwd                  = "/workspace"
	AllowedCwdRootsEnv                   = "SHELLCTL_ALLOWED_CWD_ROOTS"
	HealthStatus                         = "ok"
	DefaultSnapshotTimeoutSeconds        = 45.0
	SnapshotTimeoutEnv                   = "SHELLCTL_SNAPSHOT_TIMEOUT"
	workspaceDirEnv                      = "SHELLCTL_WORKSPACE_DIR"
)

// Config holds runtime configuration for the shellctl server.
type Config struct {
	Listen                       string
	AuthToken                    string
	StateDir                     string
	RuntimeDir                   string
	GCInterval                   time.Duration
	GCFinishedJobRetention       time.Duration
	DefaultTimeout               time.Duration
	MaxWaitTimeout               time.Duration
	IdleFlushDuration            time.Duration
	DefaultCwd                   string
	AllowedCwdRoots              []string // Empty uses the current DefaultCwd and WorkspaceDir (default /workspace).
	DefaultTerminalCols          int
	DefaultTerminalRows          int
	DefaultListLimit             int
	MaxListLimit                 int
	DefaultOutputLimitBytes      int
	MaxOutputLimitBytes          int
	DefaultTerminateGraceSeconds float64
	PollInterval                 time.Duration
	MaxPollInterval              time.Duration
	PipeMonitorInterval          time.Duration
	PipeReadyTimeout             time.Duration
	SQLiteBusyTimeoutMs          int
	SanitizePtyCommand           []string
	RunnerExitCommand            []string
	SnapshotTimeout              time.Duration
	WorkspaceDir                 string
}

// DefaultConfig returns a Config with sensible defaults.
func DefaultConfig() (*Config, error) {
	homeDir, _ := os.UserHomeDir()
	stateDir := defaultStateDir()
	runtimeDir := filepath.Join(stateDir, "runtime")

	snapshotTimeout, err := parseSnapshotTimeout(os.Getenv(SnapshotTimeoutEnv))
	if err != nil {
		return nil, err
	}
	allowedCwdRoots, err := parseAllowedCwdRoots(os.Getenv(AllowedCwdRootsEnv))
	if err != nil {
		return nil, err
	}
	workspaceDir := os.Getenv(workspaceDirEnv)
	if workspaceDir == "" {
		workspaceDir = DefaultWorkspaceCwd
	}

	cfg := &Config{
		Listen:                       DefaultListen,
		StateDir:                     stateDir,
		RuntimeDir:                   runtimeDir,
		GCInterval:                   time.Duration(DefaultGCIntervalSeconds * float64(time.Second)),
		GCFinishedJobRetention:       time.Duration(DefaultGCFinishedJobRetentionSeconds * float64(time.Second)),
		DefaultTimeout:               time.Duration(DefaultTimeoutSeconds * float64(time.Second)),
		MaxWaitTimeout:               time.Duration(DefaultMaxWaitTimeoutSeconds * float64(time.Second)),
		IdleFlushDuration:            time.Duration(DefaultIdleFlushSeconds * float64(time.Second)),
		DefaultCwd:                   homeDir,
		AllowedCwdRoots:              allowedCwdRoots,
		DefaultTerminalCols:          DefaultTerminalCols,
		DefaultTerminalRows:          DefaultTerminalRows,
		DefaultListLimit:             DefaultListLimit,
		MaxListLimit:                 MaxListLimit,
		DefaultOutputLimitBytes:      DefaultOutputLimitBytes,
		MaxOutputLimitBytes:          MaxOutputLimitBytes,
		DefaultTerminateGraceSeconds: DefaultTerminateGraceSeconds,
		PollInterval:                 DefaultPollInterval,
		MaxPollInterval:              DefaultMaxPollInterval,
		PipeMonitorInterval:          DefaultPipeMonitorInterval,
		PipeReadyTimeout:             DefaultPipeReadyTimeout,
		SQLiteBusyTimeoutMs:          DefaultSQLiteBusyTimeoutMs,
		SanitizePtyCommand:           []string{"shellctl-sanitize-pty"},
		RunnerExitCommand:            []string{"shellctl-runner-exit"},
		SnapshotTimeout:              snapshotTimeout,
		WorkspaceDir:                 workspaceDir,
	}

	// Auth token from environment if not set explicitly
	if cfg.AuthToken == "" {
		cfg.AuthToken = os.Getenv(DefaultAuthTokenEnv)
	}

	return cfg, nil
}

func parseAllowedCwdRoots(raw string) ([]string, error) {
	if strings.TrimSpace(raw) == "" {
		return nil, nil
	}
	roots := strings.Split(raw, ",")
	for i, root := range roots {
		root = strings.TrimSpace(root)
		if root == "" || !filepath.IsAbs(root) {
			return nil, fmt.Errorf("%s: each root must be a non-empty absolute path, got %q", AllowedCwdRootsEnv, root)
		}
		roots[i] = filepath.Clean(root)
	}
	return roots, nil
}

func (c *Config) allowedCwdRoots() []string {
	if len(c.AllowedCwdRoots) > 0 {
		return c.AllowedCwdRoots
	}
	// Derive defaults here so callers can override DefaultCwd or WorkspaceDir after DefaultConfig.
	workspaceDir := c.WorkspaceDir
	if workspaceDir == "" {
		workspaceDir = DefaultWorkspaceCwd
	}
	if c.DefaultCwd != "" {
		return []string{c.DefaultCwd, workspaceDir}
	}
	return []string{workspaceDir}
}

// JobsDir returns the path to the jobs artifact directory.
func (c *Config) JobsDir() string {
	return filepath.Join(c.StateDir, "jobs")
}

// DBPath returns the path to the SQLite database.
func (c *Config) DBPath() string {
	return filepath.Join(c.StateDir, "shellctl.db")
}

// TmuxSocket returns the path to the dedicated tmux socket.
func (c *Config) TmuxSocket() string {
	return filepath.Join(c.RuntimeDir, "tmux.sock")
}

// RunnerPath returns the path to the installed runner script.
func (c *Config) RunnerPath() string {
	return filepath.Join(c.RuntimeDir, "bin", "shellctl-runner")
}

// ProxySocket returns the path to the shared UDS reverse proxy socket.
func (c *Config) ProxySocket() string {
	return filepath.Join(c.RuntimeDir, "proxy.sock")
}

func defaultStateDir() string {
	if runtime.GOOS == "darwin" {
		home, _ := os.UserHomeDir()
		return filepath.Join(home, ".local", "share", "shellctl")
	}
	if xdg := os.Getenv("XDG_DATA_HOME"); xdg != "" {
		return filepath.Join(xdg, "shellctl")
	}
	home, _ := os.UserHomeDir()
	return filepath.Join(home, ".local", "share", "shellctl")
}

func parseSnapshotTimeout(raw string) (time.Duration, error) {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" {
		return time.Duration(DefaultSnapshotTimeoutSeconds * float64(time.Second)), nil
	}
	timeout, err := time.ParseDuration(trimmed)
	if err != nil {
		return 0, fmt.Errorf("%s: %w", SnapshotTimeoutEnv, err)
	}
	if timeout <= 0 {
		return 0, fmt.Errorf("%s: must be positive, got %q", SnapshotTimeoutEnv, trimmed)
	}
	return timeout, nil
}
