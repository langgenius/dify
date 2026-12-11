package main

import (
	"reflect"
	"strings"
	"testing"
)

func TestParseParentArgsWithAndWithoutROFile(t *testing.T) {
	roFiles, jobDir, jobID, cwd, modeRaw, err := parseParentArgs([]string{"/job", "j1", "/cwd", "stdio"})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(roFiles) != 0 || jobDir != "/job" || jobID != "j1" || cwd != "/cwd" || modeRaw != "stdio" {
		t.Fatalf("got (%v, %q, %q, %q, %q)", roFiles, jobDir, jobID, cwd, modeRaw)
	}

	roFiles, jobDir, jobID, cwd, modeRaw, err = parseParentArgs([]string{
		"--ro-file", "/rt/tunnels/t1/token",
		"/job", "j2", "/cwd", "pty",
	})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if !reflect.DeepEqual(roFiles, []string{"/rt/tunnels/t1/token"}) || jobDir != "/job" || jobID != "j2" || cwd != "/cwd" || modeRaw != "pty" {
		t.Fatalf("got (%v, %q, %q, %q, %q)", roFiles, jobDir, jobID, cwd, modeRaw)
	}

	if _, _, _, _, _, err := parseParentArgs([]string{"--ro-file"}); err == nil {
		t.Fatal("expected error for dangling --ro-file")
	} else if !strings.Contains(err.Error(), "--ro-file") {
		t.Fatalf("dangling --ro-file error = %q, want mention of --ro-file", err.Error())
	}
	if _, _, _, _, _, err := parseParentArgs([]string{"--ro-file", "", "/job", "j", "/cwd"}); err == nil {
		t.Fatal("expected error for empty --ro-file path")
	} else if !strings.Contains(err.Error(), "--ro-file") {
		t.Fatalf("empty --ro-file error = %q, want mention of --ro-file", err.Error())
	}
}

func TestBuildAndParseChildArgsRoundTrip(t *testing.T) {
	cases := []struct {
		name      string
		isolation bool
		stdio     bool
		roFiles   []string
		script    string
		cwd       string
		wantArgs  []string
	}{
		{
			name:      "landlock_and_pty",
			isolation: true,
			stdio:     false,
			roFiles:   []string{"/rt/tunnels/abc/token"},
			script:    "/job/script",
			cwd:       "/cwd",
			wantArgs:  []string{"--exec", "--landlock", "--ro-file", "/rt/tunnels/abc/token", "/job/script", "/cwd"},
		},
		{
			name:      "landlock_and_stdio",
			isolation: true,
			stdio:     true,
			roFiles:   []string{"/rt/tunnels/abc/token"},
			script:    "/job/script",
			cwd:       "/cwd",
			wantArgs:  []string{"--exec", "--landlock", "--stdio", "--ro-file", "/rt/tunnels/abc/token", "/job/script", "/cwd"},
		},
		{
			name:      "no_landlock_and_pty",
			isolation: false,
			stdio:     false,
			roFiles:   []string{"/a", "/b"},
			script:    "/s",
			cwd:       "/c",
			wantArgs:  []string{"--exec", "--ro-file", "/a", "--ro-file", "/b", "/s", "/c"},
		},
		{
			name:      "no_landlock_and_stdio",
			isolation: false,
			stdio:     true,
			roFiles:   nil,
			script:    "/s",
			cwd:       "/c",
			wantArgs:  []string{"--exec", "--stdio", "/s", "/c"},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			args := buildChildArgs(tc.isolation, tc.stdio, tc.roFiles, tc.script, tc.cwd)
			if !reflect.DeepEqual(args, tc.wantArgs) {
				t.Fatalf("buildChildArgs = %v, want %v", args, tc.wantArgs)
			}

			applyLL, stdioMode, roFiles, scriptPath, cwd, err := parseChildArgs(args[1:])
			if err != nil {
				t.Fatalf("parseChildArgs: %v", err)
			}
			if applyLL != tc.isolation || stdioMode != tc.stdio || !reflect.DeepEqual(roFiles, tc.roFiles) || scriptPath != tc.script || cwd != tc.cwd {
				t.Fatalf("got (%v, %v, %v, %q, %q)", applyLL, stdioMode, roFiles, scriptPath, cwd)
			}
		})
	}
}
