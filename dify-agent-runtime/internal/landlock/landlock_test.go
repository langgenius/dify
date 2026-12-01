//go:build linux

package landlock

import (
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"syscall"
	"testing"

	golandlock "github.com/landlock-lsm/go-landlock/landlock"
)

func TestBuildRulesIncludesExistingROFilesAndSkipsMissing(t *testing.T) {
	dir := t.TempDir()
	tokenFile := filepath.Join(dir, "token")
	if err := os.WriteFile(tokenFile, []byte("secret"), 0600); err != nil {
		t.Fatal(err)
	}
	missingFile := filepath.Join(dir, "missing-token")

	for _, refer := range []bool{false, true} {
		name := "v1_no_refer"
		if refer {
			name = "v2_with_refer"
		}
		t.Run(name, func(t *testing.T) {
			cfgWithoutROFiles := &Config{
				Home: dir,
				Cwd:  dir,
			}
			baseRules := buildRules(cfgWithoutROFiles, refer)

			cfgWithMissingOnly := &Config{
				Home:    dir,
				Cwd:     dir,
				ROFiles: []string{missingFile},
			}
			missingRules := buildRules(cfgWithMissingOnly, refer)
			if !reflect.DeepEqual(missingRules, baseRules) {
				t.Fatalf("expected missing ROFiles to be skipped: got %#v, want %#v", missingRules, baseRules)
			}

			cfgWithExisting := &Config{
				Home:    dir,
				Cwd:     dir,
				ROFiles: []string{tokenFile, missingFile},
			}
			existingRules := buildRules(cfgWithExisting, refer)
			if len(existingRules) != len(baseRules)+1 {
				t.Fatalf("expected ROFiles rule to be appended: got %d rules, want %d", len(existingRules), len(baseRules)+1)
			}
			wantRule := golandlock.ROFiles(tokenFile)
			if gotRule := existingRules[len(existingRules)-1]; !reflect.DeepEqual(gotRule, wantRule) {
				t.Fatalf("appended rule = %#v, want %#v", gotRule, wantRule)
			}
		})
	}
}

func TestLandlockKernelROFileIsolationAndUDSDial(t *testing.T) {
	if os.Getenv("LANDLOCK_HELPER_MODE") == "1" {
		runLandlockHelper(t)
		return
	}

	for _, abi := range []string{"real", "1"} {
		t.Run("abi_"+abi, func(t *testing.T) {
			root := t.TempDir()
			homeDir := filepath.Join(root, "home")
			runtimeDir := filepath.Join(root, "runtime")
			tunnelADir := filepath.Join(runtimeDir, "tunnels", "a")
			tunnelBDir := filepath.Join(runtimeDir, "tunnels", "b")
			for _, d := range []string{homeDir, tunnelADir, tunnelBDir} {
				if err := os.MkdirAll(d, 0700); err != nil {
					t.Fatal(err)
				}
			}

			tokenA := filepath.Join(tunnelADir, "token")
			tokenB := filepath.Join(tunnelBDir, "token")
			if err := os.WriteFile(tokenA, []byte("token-a-secret"), 0600); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(tokenB, []byte("token-b-secret"), 0600); err != nil {
				t.Fatal(err)
			}

			proxySock := filepath.Join(runtimeDir, "proxy.sock")
			ln, err := net.Listen("unix", proxySock)
			if err != nil {
				t.Fatalf("listen unix %s: %v", proxySock, err)
			}
			defer func() { _ = ln.Close() }()
			go func() {
				conn, acceptErr := ln.Accept()
				if acceptErr != nil {
					return
				}
				_, _ = conn.Write([]byte("uds-ok"))
				_ = conn.Close()
			}()

			cmd := exec.Command(os.Args[0], "-test.run=^TestLandlockKernelROFileIsolationAndUDSDial$", "-test.v")
			cmd.Env = append(
				os.Environ(),
				"LANDLOCK_HELPER_MODE=1",
				"LANDLOCK_TEST_ABI="+abi,
				"LANDLOCK_TEST_HOME="+homeDir,
				"LANDLOCK_TEST_TOKEN_A="+tokenA,
				"LANDLOCK_TEST_TOKEN_B="+tokenB,
				"LANDLOCK_TEST_PROXY_SOCK="+proxySock,
			)
			out, err := cmd.CombinedOutput()
			if strings.Contains(string(out), "LANDLOCK_UNSUPPORTED:") {
				t.Skipf("kernel does not support Landlock: %s", strings.TrimSpace(string(out)))
			}
			if err != nil {
				t.Fatalf("landlock helper subprocess failed: %v\n%s", err, string(out))
			}
		})
	}
}

func runLandlockHelper(t *testing.T) {
	t.Helper()
	homeDir := os.Getenv("LANDLOCK_TEST_HOME")
	tokenA := os.Getenv("LANDLOCK_TEST_TOKEN_A")
	tokenB := os.Getenv("LANDLOCK_TEST_TOKEN_B")
	proxySock := os.Getenv("LANDLOCK_TEST_PROXY_SOCK")
	if abi := os.Getenv("LANDLOCK_TEST_ABI"); abi != "" && abi != "real" {
		forced, err := strconv.Atoi(abi)
		if err != nil {
			t.Fatalf("invalid LANDLOCK_TEST_ABI %q: %v", abi, err)
		}
		getABIVersion = func() (int, error) { return forced, nil }
	}

	err := Restrict(&Config{
		Home:    homeDir,
		Cwd:     homeDir,
		ROFiles: []string{tokenA},
	})
	if err != nil {
		if errors.Is(err, syscall.ENOSYS) || errors.Is(err, syscall.EOPNOTSUPP) || strings.Contains(strings.ToLower(err.Error()), "not supported") {
			t.Logf("LANDLOCK_UNSUPPORTED: %v", err)
			return
		}
		t.Fatalf("Restrict: %v", err)
	}

	// 1) Granted ROFile tokenA can be read.
	got, err := os.ReadFile(tokenA)
	if err != nil {
		t.Fatalf("expected ReadFile(%s) to succeed under Landlock, got: %v", tokenA, err)
	}
	if string(got) != "token-a-secret" {
		t.Fatalf("ReadFile(%s) = %q, want token-a-secret", tokenA, string(got))
	}

	// 2) Granted ROFile tokenA cannot be opened for writing.
	f, err := os.OpenFile(tokenA, os.O_WRONLY, 0)
	if err == nil {
		_ = f.Close()
		t.Fatalf("expected OpenFile(%s, O_WRONLY) to fail with EACCES under Landlock", tokenA)
	}
	if !errors.Is(err, syscall.EACCES) {
		t.Fatalf("OpenFile(%s, O_WRONLY) err = %v, want EACCES", tokenA, err)
	}

	// 3) Sibling tunnel tokenB is denied.
	if _, err := os.ReadFile(tokenB); !errors.Is(err, syscall.EACCES) {
		t.Fatalf("ReadFile(%s) err = %v, want EACCES", tokenB, err)
	}

	// 4) UDS connect outside Home/Cwd still succeeds under Landlock V1 and V2.
	conn, err := net.Dial("unix", proxySock)
	if err != nil {
		t.Fatalf("net.Dial(unix, %s) failed under Landlock: %v", proxySock, err)
	}
	defer func() { _ = conn.Close() }()
	reply, err := io.ReadAll(conn)
	if err != nil {
		t.Fatalf("read from proxy.sock: %v", err)
	}
	if string(reply) != "uds-ok" {
		t.Fatalf("proxy.sock reply = %q, want uds-ok", string(reply))
	}
}
