package agentcli

import (
	"errors"
	"fmt"
	"net/url"
	"os"
	"strings"
	"syscall"

	"github.com/langgenius/dify/dify-agent-runtime/internal/envvar"
)

const (
	// DefaultDifyctlBin is the default location of the bundled difyctl binary
	// outside PATH so sandbox jobs invoke it via `dify-agent difyctl`.
	DefaultDifyctlBin = "/usr/local/libexec/dify-agent/difyctl"

	// EnvDifyctlBin overrides DefaultDifyctlBin (primarily for local tests).
	EnvDifyctlBin = envvar.EnvDifyctlBin

	// EnvAgentWorkspaceID supplies the fallback workspace ID when
	// DIFY_WORKSPACE_ID is not explicitly set by the caller.
	EnvAgentWorkspaceID = envvar.EnvAgentWorkspaceID
)

// execSyscall is replaced in unit tests to verify argv/env without execing.
var execSyscall = syscall.Exec

// RunDifyctl validates the reverse-tunnel environment, prepares the difyctl
// process environment, and replaces the current process with the bundled
// difyctl binary via syscall.Exec so stdio, signals, and exit codes pass
// through directly.
func RunDifyctl(args []string) error {
	env, err := ReadEnvironment()
	if err != nil {
		return err
	}
	if env.Endpoint == nil || env.Endpoint.SocketPath == "" {
		return errors.New("dify-agent difyctl is only supported in reverse-tunnel mode")
	}

	tokenBytes, err := os.ReadFile(env.Endpoint.TokenFile)
	if err != nil {
		return fmt.Errorf("read tunnel token file: %w", err)
	}
	tunnelToken := strings.TrimSpace(string(tokenBytes))
	if tunnelToken == "" {
		return errors.New("tunnel token file is empty")
	}

	binPath := strings.TrimSpace(os.Getenv(EnvDifyctlBin))
	if binPath == "" {
		binPath = DefaultDifyctlBin
	}

	childEnv := buildDifyctlEnv(os.Environ(), env.Endpoint.SocketPath, tunnelToken)
	argv := make([]string, 0, len(args)+1)
	argv = append(argv, binPath)
	argv = append(argv, args...)

	if err := execSyscall(binPath, argv, childEnv); err != nil {
		return fmt.Errorf("exec %s: %w", binPath, err)
	}
	return nil
}

// buildDifyctlEnv constructs the child environment for difyctl over the local
// reverse-tunnel proxy socket without mutating DIFY_CONFIG_DIR.
func buildDifyctlEnv(baseEnv []string, socketPath, tunnelToken string) []string {
	difyServer := fmt.Sprintf("http+unix://%s/difyctl", url.PathEscape(socketPath))

	var (
		hasWorkspaceID   bool
		agentWorkspaceID string
		filteredBaseEnv  = make([]string, 0, len(baseEnv)+3)
	)

	for _, entry := range baseEnv {
		key, val, ok := strings.Cut(entry, "=")
		if !ok {
			continue
		}
		switch key {
		case "DIFY_SERVER", "DIFY_TOKEN":
			// Always overridden below with tunnel proxy endpoint and token.
			continue
		case "DIFY_WORKSPACE_ID":
			if strings.TrimSpace(val) != "" {
				hasWorkspaceID = true
				filteredBaseEnv = append(filteredBaseEnv, entry)
			}
			continue
		case EnvAgentWorkspaceID:
			agentWorkspaceID = strings.TrimSpace(val)
		}
		filteredBaseEnv = append(filteredBaseEnv, entry)
	}

	filteredBaseEnv = append(
		filteredBaseEnv,
		"DIFY_SERVER="+difyServer,
		"DIFY_TOKEN="+tunnelToken,
	)
	if !hasWorkspaceID && agentWorkspaceID != "" {
		filteredBaseEnv = append(filteredBaseEnv, "DIFY_WORKSPACE_ID="+agentWorkspaceID)
	}
	return filteredBaseEnv
}
