package main

import (
	"bytes"
	"errors"
	"log"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/langgenius/dify/dify-agent-runtime/internal/envvar"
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

func TestWarnIfLandlockUnavailable(t *testing.T) {
	origCheck := checkLandlockSupport
	origOutput := log.Writer()
	t.Cleanup(func() {
		checkLandlockSupport = origCheck
		log.SetOutput(origOutput)
	})

	t.Run("logs warning when enabled and unsupported", func(t *testing.T) {
		t.Setenv(envvar.EnvEnablePathIsolation, "true")
		checkLandlockSupport = func() error { return errors.New("operation not supported") }
		var buf bytes.Buffer
		log.SetOutput(&buf)

		warnIfLandlockUnavailable()

		got := buf.String()
		for _, want := range []string{
			"operation not supported",
			"exit code 125",
			envvar.EnvEnablePathIsolation + "=false",
		} {
			if !strings.Contains(got, want) {
				t.Errorf("warning log %q missing %q", got, want)
			}
		}
	})

	t.Run("run logs warning with unset env default and continues to initialize", func(t *testing.T) {
		t.Setenv(envvar.EnvEnablePathIsolation, "")
		if err := os.Unsetenv(envvar.EnvEnablePathIsolation); err != nil {
			t.Fatal(err)
		}
		t.Setenv("SHELLCTL_SNAPSHOT_TIMEOUT", "")
		checkLandlockSupport = func() error { return errors.New("operation not supported") }
		var buf bytes.Buffer
		log.SetOutput(&buf)

		stateDir := filepath.Join(t.TempDir(), "state")
		if err := os.WriteFile(stateDir, nil, 0600); err != nil {
			t.Fatal(err)
		}
		originalArgs := os.Args
		t.Cleanup(func() { os.Args = originalArgs })
		os.Args = []string{"shellctl", "serve", "--state-dir", stateDir}

		err := run()
		if err == nil || !strings.HasPrefix(err.Error(), "initialize:") {
			t.Fatalf("run() err = %v, want initialize: error after warning", err)
		}

		got := buf.String()
		for _, want := range []string{
			"operation not supported",
			"exit code 125",
			envvar.EnvEnablePathIsolation + "=false",
		} {
			if !strings.Contains(got, want) {
				t.Errorf("warning log %q missing %q", got, want)
			}
		}
	})

	t.Run("silent when disabled", func(t *testing.T) {
		t.Setenv(envvar.EnvEnablePathIsolation, "false")
		checkLandlockSupport = func() error {
			t.Fatal("CheckSupport should not be called when path isolation is disabled")
			return nil
		}
		var buf bytes.Buffer
		log.SetOutput(&buf)

		warnIfLandlockUnavailable()

		if buf.Len() != 0 {
			t.Errorf("unexpected log output: %q", buf.String())
		}
	})

	t.Run("silent when supported", func(t *testing.T) {
		t.Setenv(envvar.EnvEnablePathIsolation, "true")
		checkLandlockSupport = func() error { return nil }
		var buf bytes.Buffer
		log.SetOutput(&buf)

		warnIfLandlockUnavailable()

		if buf.Len() != 0 {
			t.Errorf("unexpected log output: %q", buf.String())
		}
	})
}

func TestServeAuthTokenValidationBeforeInitialization(test *testing.T) {
	for _, testCase := range []struct {
		name        string
		envToken    *string
		flags       []string
		wantAuthErr bool
	}{
		{name: "unset", flags: []string{"--require-auth-token"}, wantAuthErr: true},
		{name: "empty", envToken: new(""), flags: []string{"--require-auth-token"}, wantAuthErr: true},
		{name: "whitespace", envToken: new(" \t\n"), flags: []string{"--require-auth-token"}, wantAuthErr: true},
		{name: "environment", envToken: new(" env-secret "), flags: []string{"--require-auth-token"}},
		{name: "cli override", envToken: new(""), flags: []string{"--require-auth-token", "--token", " cli-secret "}},
		{name: "blank cli override", envToken: new("env-secret"), flags: []string{"--require-auth-token", "--token", " \t"}, wantAuthErr: true},
		{name: "empty cli preserves environment", envToken: new("env-secret"), flags: []string{"--require-auth-token", "--token", ""}},
		{name: "default permits unset"},
	} {
		test.Run(testCase.name, func(test *testing.T) {
			if testCase.envToken == nil {
				test.Setenv("SHELLCTL_AUTH_TOKEN", "")
				if err := os.Unsetenv("SHELLCTL_AUTH_TOKEN"); err != nil {
					test.Fatal(err)
				}
			} else {
				test.Setenv("SHELLCTL_AUTH_TOKEN", *testCase.envToken)
			}
			test.Setenv("SHELLCTL_SNAPSHOT_TIMEOUT", "")
			stateDir := filepath.Join(test.TempDir(), "state")
			if !testCase.wantAuthErr {
				if err := os.WriteFile(stateDir, nil, 0600); err != nil {
					test.Fatal(err)
				}
			}
			originalArgs := os.Args
			test.Cleanup(func() { os.Args = originalArgs })
			os.Args = append([]string{"shellctl", "serve", "--state-dir", stateDir}, testCase.flags...)
			err := run()
			if err == nil {
				test.Fatal("expected startup error")
			}
			if testCase.wantAuthErr {
				if err.Error() != "auth token is required: set SHELLCTL_AUTH_TOKEN or --token" {
					test.Fatalf("expected token error before initialization, got %v", err)
				}
				if _, statErr := os.Stat(stateDir); !os.IsNotExist(statErr) {
					test.Fatalf("state directory created before token validation: %v", statErr)
				}
			} else if !strings.HasPrefix(err.Error(), "initialize:") {
				test.Fatalf("expected initialization after accepted token, got %v", err)
			}
		})
	}
}
