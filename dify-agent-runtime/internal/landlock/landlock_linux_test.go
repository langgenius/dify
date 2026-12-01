//go:build linux

package landlock

import (
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"testing"

	ll "github.com/landlock-lsm/go-landlock/landlock/syscall"
)

func TestLandlockKernelROFileIsolationAndUDSDial(t *testing.T) {
	skipIfLandlockABIBelow(t, 1)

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

	cmd := exec.Command(os.Args[0], "-test.run=^TestROFileIsolationHelperProcess$",
		"--", homeDir, tokenA, tokenB, proxySock)
	cmd.Env = append(os.Environ(),
		"SHELLCTL_ROFILE_HELPER=1",
	)
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("landlock helper subprocess failed: %v\n%s", err, out)
	}
}

func skipIfLandlockABIBelow(t *testing.T, minABI int) {
	t.Helper()
	abi, err := ll.LandlockGetABIVersion()
	if err != nil || abi < minABI {
		t.Skipf("need real Landlock ABI >= %d to enforce rules, got abi=%d err=%v", minABI, abi, err)
	}
}

func TestROFileIsolationHelperProcess(t *testing.T) {
	if os.Getenv("SHELLCTL_ROFILE_HELPER") != "1" {
		return
	}
	if len(os.Args) != 7 || os.Args[2] != "--" {
		t.Fatalf("unexpected helper arguments: %q", os.Args)
	}
	homeDir, tokenA, tokenB, proxySock := os.Args[3], os.Args[4], os.Args[5], os.Args[6]

	if err := Restrict(&Config{
		Home:    homeDir,
		Cwd:     homeDir,
		ROFiles: []string{tokenA},
	}); err != nil {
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
