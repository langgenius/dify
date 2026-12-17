// Package agentcli implements the dify-agent CLI that runs inside the sandbox
// container. It communicates with the Agent Stub server over direct HTTP(S)
// with JWE auth or via the local shellctl UDS reverse proxy tunnel.
package agentcli

import (
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/langgenius/dify/dify-agent-runtime/internal/envvar"
)

const (
	EnvAPIBaseURL = envvar.EnvAgentStubAPIBaseURL
	EnvAuthJWE    = envvar.EnvAgentStubAuthJWE

	tunnelInternalBaseURL = "http://agent-stub.local/agent-stub"
)

var validTunnelIDPattern = regexp.MustCompile(`^[A-Za-z0-9_-]+$`)

// Environment holds validated Agent Stub connection parameters.
type Environment struct {
	URL      string
	AuthJWE  string
	Endpoint *Endpoint
}

// Endpoint represents a normalized Agent Stub endpoint.
// SocketPath is empty in direct HTTP(S) mode and non-empty in UDS reverse proxy mode.
type Endpoint struct {
	URL        string
	SocketPath string
	TokenFile  string
}

var ErrMissingEnvironment = errors.New("missing required Agent Stub environment variables")

func (e *Environment) resolveEndpoint() (*Endpoint, error) {
	if e == nil {
		return nil, errors.New("agent stub environment is nil")
	}
	if e.Endpoint != nil {
		return e.Endpoint, nil
	}
	return ParseEndpoint(e.URL)
}

// ReadEnvironment reads and validates the Agent Stub env vars.
// Direct HTTP(S) endpoints require DIFY_AGENT_STUB_AUTH_JWE; unix:// tunnel
// proxy endpoints ignore DIFY_AGENT_STUB_AUTH_JWE and authenticate via the
// per-tunnel local token file.
func ReadEnvironment() (*Environment, error) {
	apiURL := strings.TrimSpace(os.Getenv(EnvAPIBaseURL))
	authJWE := strings.TrimSpace(os.Getenv(EnvAuthJWE))

	if apiURL == "" {
		missing := []string{EnvAPIBaseURL}
		if authJWE == "" {
			missing = append(missing, EnvAuthJWE)
		}
		return nil, fmt.Errorf("%w: %s", ErrMissingEnvironment, strings.Join(missing, ", "))
	}

	endpoint, err := ParseEndpoint(apiURL)
	if err != nil {
		return nil, fmt.Errorf("invalid %s: %w", EnvAPIBaseURL, err)
	}

	if endpoint.SocketPath == "" {
		if authJWE == "" {
			return nil, fmt.Errorf("%w: %s", ErrMissingEnvironment, EnvAuthJWE)
		}
		return &Environment{
			URL:      endpoint.URL,
			AuthJWE:  authJWE,
			Endpoint: endpoint,
		}, nil
	}

	return &Environment{
		URL:      endpoint.URL,
		AuthJWE:  "",
		Endpoint: endpoint,
	}, nil
}

// HasEnvironment returns whether a usable Agent Stub configuration is present.
func HasEnvironment() bool {
	apiURL := strings.TrimSpace(os.Getenv(EnvAPIBaseURL))
	if apiURL == "" {
		return false
	}
	if endpoint, err := ParseEndpoint(apiURL); err == nil && endpoint.SocketPath != "" {
		return true
	}
	return strings.TrimSpace(os.Getenv(EnvAuthJWE)) != ""
}

// ParseEndpoint parses and normalizes an Agent Stub endpoint URL.
// Supports direct HTTP(S) URLs (empty path or /agent-stub) and reverse-tunnel
// UDS URLs of the form unix://<socket>?tunnel=<id>, deriving the local token
// path as <dir(socket)>/tunnels/<id>/token.
func ParseEndpoint(rawURL string) (*Endpoint, error) {
	stripped := strings.TrimSpace(rawURL)
	if stripped == "" {
		return nil, errors.New("agent stub URL must not be empty")
	}

	parsed, err := url.Parse(stripped)
	if err != nil {
		return nil, fmt.Errorf("invalid URL: %w", err)
	}

	switch parsed.Scheme {
	case "http", "https":
		return parseHTTPEndpoint(parsed)
	case "unix":
		return parseUnixEndpoint(parsed)
	default:
		return nil, errors.New("agent stub URL must use http, https, or unix")
	}
}

func parseHTTPEndpoint(parsed *url.URL) (*Endpoint, error) {
	if parsed.Host == "" {
		return nil, errors.New("agent stub URL must include a host")
	}
	if parsed.RawQuery != "" || parsed.Fragment != "" {
		return nil, errors.New("agent stub URL must not include a query string or fragment")
	}
	if parsed.User != nil {
		return nil, errors.New("agent stub URL must not include user info")
	}

	path := strings.TrimRight(parsed.Path, "/")
	if path == "" || path == "/" {
		path = "/agent-stub"
	} else if path != "/agent-stub" {
		return nil, errors.New("HTTP agent stub API base URL path must be empty or /agent-stub")
	}

	normalizedURL := fmt.Sprintf("%s://%s%s", parsed.Scheme, parsed.Host, path)
	return &Endpoint{
		URL: normalizedURL,
	}, nil
}

func parseUnixEndpoint(parsed *url.URL) (*Endpoint, error) {
	if parsed.Host != "" {
		return nil, errors.New("unix agent stub URL must not include a host")
	}
	if parsed.User != nil {
		return nil, errors.New("unix agent stub URL must not include user info")
	}
	if parsed.Fragment != "" {
		return nil, errors.New("unix agent stub URL must not include a fragment")
	}
	if parsed.Path == "" || !filepath.IsAbs(parsed.Path) || strings.Contains(parsed.Path, "\x00") {
		return nil, errors.New("unix agent stub URL must include an absolute socket path")
	}
	if parsed.RawQuery == "" {
		return nil, errors.New("unix agent stub URL must include a tunnel query parameter")
	}
	query, err := url.ParseQuery(parsed.RawQuery)
	if err != nil {
		return nil, fmt.Errorf("invalid unix agent stub URL query: %w", err)
	}
	if len(query) != 1 {
		return nil, errors.New("unix agent stub URL must only include the tunnel query parameter")
	}
	values, ok := query["tunnel"]
	if !ok || len(values) != 1 || values[0] == "" {
		return nil, errors.New("unix agent stub URL must include a single non-empty tunnel parameter")
	}
	tunnelID := values[0]
	if !validTunnelIDPattern.MatchString(tunnelID) {
		return nil, errors.New("unix agent stub URL tunnel parameter contains invalid characters")
	}

	socketPath := parsed.Path
	tokenFile := filepath.Join(filepath.Dir(socketPath), "tunnels", tunnelID, "token")
	return &Endpoint{
		URL:        tunnelInternalBaseURL,
		SocketPath: socketPath,
		TokenFile:  tokenFile,
	}, nil
}
