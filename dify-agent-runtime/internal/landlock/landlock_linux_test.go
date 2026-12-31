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
	"syscall"
	"testing"

	golandlock "github.com/landlock-lsm/go-landlock/landlock"
	ll "github.com/landlock-lsm/go-landlock/landlock/syscall"
)

const restrictHelperABIEnv = "SHELLCTL_RESTRICT_HELPER_ABI"

func TestCheckSupport(t *testing.T) {
	orig := getABIVersion
	t.Cleanup(func() { getABIVersion = orig })

	t.Run("supported", func(t *testing.T) {
		getABIVersion = func() (int, error) { return 2, nil }
		if err := CheckSupport(); err != nil {
			t.Fatalf("CheckSupport() = %v, want nil", err)
		}
	})

	t.Run("unsupported", func(t *testing.T) {
		getABIVersion = func() (int, error) { return -1, syscall.EOPNOTSUPP }
		if err := CheckSupport(); !errors.Is(err, syscall.EOPNOTSUPP) {
			t.Fatalf("CheckSupport() = %v, want %v", err, syscall.EOPNOTSUPP)
		}
	})
}

func TestBuildRulesScopesReferToHomeAndCwd(t *testing.T) {
	for _, cwdMode := range []string{"separate", "home", "empty"} {
		t.Run(cwdMode, func(t *testing.T) {
			home := t.TempDir()
			cwd := t.TempDir()
			extra := t.TempDir()
			readOnly := t.TempDir()
			jobDir := t.TempDir()
			device := filepath.Join(extra, "device")
			if err := os.WriteFile(device, nil, 0600); err != nil {
				t.Fatal(err)
			}
			missing := filepath.Join(extra, "missing")
			referDirs := []string{home}
			switch cwdMode {
			case "separate":
				referDirs = append(referDirs, cwd)
			case "home":
				cwd = home
			case "empty":
				cwd = ""
			}
			cfg := &Config{
				Home:       home,
				Cwd:        cwd,
				JobDir:     jobDir,
				RWPaths:    []string{extra, missing},
				ROPaths:    []string{readOnly, missing},
				RWDevPaths: []string{device, missing},
			}
			want := []golandlock.Rule{
				golandlock.RWDirs(referDirs...).WithRefer(),
				golandlock.RWDirs(extra),
				golandlock.RODirs(readOnly, jobDir),
				golandlock.RWFiles(device),
			}
			if got := buildRules(cfg, true); !reflect.DeepEqual(got, want) {
				t.Errorf("rules = %v, want %v", got, want)
			}
		})
	}
}

func TestBuildRulesWithoutRefer(t *testing.T) {
	home := t.TempDir()
	cwd := t.TempDir()
	cfg := &Config{Home: home, Cwd: cwd}
	want := []golandlock.Rule{golandlock.RWDirs(home, cwd)}
	if got := buildRules(cfg, false); !reflect.DeepEqual(got, want) {
		t.Errorf("rules = %v, want %v", got, want)
	}
}

func TestBuildRulesWithoutExtraPaths(t *testing.T) {
	home := t.TempDir()
	cfg := &Config{Home: home, Cwd: home}
	want := []golandlock.Rule{golandlock.RWDirs(home).WithRefer()}
	if got := buildRules(cfg, true); !reflect.DeepEqual(got, want) {
		t.Errorf("rules = %v, want %v", got, want)
	}
}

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
			wantHome := golandlock.RWDirs(dir)
			if refer {
				wantHome = wantHome.WithRefer()
			}

			missingRules := buildRules(&Config{
				Home:    dir,
				Cwd:     dir,
				ROFiles: []string{missingFile},
			}, refer)
			wantMissing := []golandlock.Rule{wantHome}
			if !reflect.DeepEqual(missingRules, wantMissing) {
				t.Fatalf("missing ROFiles rules = %#v, want %#v", missingRules, wantMissing)
			}

			existingRules := buildRules(&Config{
				Home:    dir,
				Cwd:     dir,
				ROFiles: []string{tokenFile, missingFile},
			}, refer)
			wantExisting := []golandlock.Rule{wantHome, golandlock.ROFiles(tokenFile)}
			if !reflect.DeepEqual(existingRules, wantExisting) {
				t.Fatalf("existing ROFiles rules = %#v, want %#v", existingRules, wantExisting)
			}
		})
	}
}

func TestRestrictV1Fallback(t *testing.T) {
	skipIfLandlockABIBelow(t, 2)
	outside := t.TempDir()
	output, err := runRestrictHelper(t, outside, "1")
	if err != nil {
		t.Fatalf("helper failed: %v\n%s", err, output)
	}
}

func TestRestrictV2Refer(t *testing.T) {
	skipIfLandlockABIBelow(t, 2)
	outside := t.TempDir()
	output, err := runRestrictHelper(t, outside, "real")
	if err != nil {
		t.Fatalf("helper failed: %v\n%s", err, output)
	}
}

func TestLandlockKernelROFileIsolationAndUDSDial(t *testing.T) {
	skipIfLandlockABIBelow(t, 1)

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

			cmd := exec.Command(os.Args[0], "-test.run=^TestROFileIsolationHelperProcess$",
				"--", homeDir, tokenA, tokenB, proxySock)
			cmd.Env = append(os.Environ(),
				"SHELLCTL_ROFILE_HELPER=1",
				restrictHelperABIEnv+"="+abi,
			)
			if out, err := cmd.CombinedOutput(); err != nil {
				t.Fatalf("landlock helper subprocess failed: %v\n%s", err, out)
			}
		})
	}
}

func skipIfLandlockABIBelow(t *testing.T, minABI int) {
	t.Helper()
	abi, err := ll.LandlockGetABIVersion()
	if err != nil || abi < minABI {
		t.Skipf("need real Landlock ABI >= %d to enforce rules, got abi=%d err=%v", minABI, abi, err)
	}
}

func overrideLandlockABI(t *testing.T, abi string) {
	t.Helper()
	if abi == "" || abi == "real" {
		return
	}
	forced, err := strconv.Atoi(abi)
	if err != nil {
		t.Fatalf("invalid abi %q: %v", abi, err)
	}
	orig := getABIVersion
	getABIVersion = func() (int, error) { return forced, nil }
	t.Cleanup(func() { getABIVersion = orig })
}

func runRestrictHelper(t *testing.T, outside, abi string) ([]byte, error) {
	t.Helper()
	home := t.TempDir()
	cmd := exec.Command(os.Args[0], "-test.run=^TestRestrictHelperProcess$",
		"--", home, outside)
	cmd.Env = append(os.Environ(),
		"SHELLCTL_RESTRICT_HELPER=1",
		restrictHelperABIEnv+"="+abi,
	)
	return cmd.CombinedOutput()
}

func TestRestrictHelperProcess(t *testing.T) {
	if os.Getenv("SHELLCTL_RESTRICT_HELPER") != "1" {
		return
	}
	if len(os.Args) != 5 || os.Args[2] != "--" {
		t.Fatalf("unexpected helper arguments: %q", os.Args)
	}
	home, outside := os.Args[3], os.Args[4]
	abi := os.Getenv(restrictHelperABIEnv)
	overrideLandlockABI(t, abi)
	if err := Restrict(&Config{Home: home, Cwd: home}); err != nil {
		t.Fatalf("Restrict: %v", err)
	}

	dirA := filepath.Join(home, "a")
	dirB := filepath.Join(home, "b")
	for _, dir := range []string{dirA, dirB} {
		if err := os.Mkdir(dir, 0700); err != nil {
			t.Fatalf("mkdir %s: %v", dir, err)
		}
	}
	src := filepath.Join(dirA, "f")
	if err := os.WriteFile(src, []byte("x"), 0600); err != nil {
		t.Fatalf("write inside home: %v", err)
	}
	if err := os.WriteFile(filepath.Join(outside, "denied"), nil, 0600); !errors.Is(err, syscall.EACCES) {
		t.Fatalf("write outside home err = %v, want EACCES", err)
	}
	if err := os.Rename(src, filepath.Join(dirA, "g")); err != nil {
		t.Fatalf("same-dir rename inside home: %v", err)
	}
	src = filepath.Join(dirA, "g")
	dst := filepath.Join(dirB, "g")
	// Link first: a successful rename moves src out from under a later link.
	linkErr := os.Link(src, dst)
	renameErr := os.Rename(src, dst)
	if abi == "1" {
		if !errors.Is(renameErr, syscall.EXDEV) {
			t.Fatalf("cross-dir rename err = %v, want EXDEV", renameErr)
		}
		if !errors.Is(linkErr, syscall.EXDEV) {
			t.Fatalf("cross-dir link err = %v, want EXDEV", linkErr)
		}
		return
	}
	if renameErr != nil {
		t.Fatalf("cross-dir rename inside home: %v", renameErr)
	}
	if linkErr != nil {
		t.Fatalf("cross-dir link inside home: %v", linkErr)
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
	overrideLandlockABI(t, os.Getenv(restrictHelperABIEnv))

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
