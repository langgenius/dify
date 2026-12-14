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
	args := buildChildArgs(true, []string{"/rt/tunnels/abc/token"}, "/job/script", "/cwd")
	want := []string{"--exec", "--landlock", "--ro-file", "/rt/tunnels/abc/token", "/job/script", "/cwd"}
	if !reflect.DeepEqual(args, want) {
		t.Fatalf("buildChildArgs = %v, want %v", args, want)
	}

	applyLL, roFiles, scriptPath, cwd, err := parseChildArgs(args[1:])
	if err != nil {
		t.Fatalf("parseChildArgs: %v", err)
	}
	if !applyLL || !reflect.DeepEqual(roFiles, []string{"/rt/tunnels/abc/token"}) || scriptPath != "/job/script" || cwd != "/cwd" {
		t.Fatalf("got (%v, %v, %q, %q)", applyLL, roFiles, scriptPath, cwd)
	}

	noLL := buildChildArgs(false, []string{"/a", "/b"}, "/s", "/c")
	applyLL, roFiles, scriptPath, cwd, err = parseChildArgs(noLL[1:])
	if err != nil {
		t.Fatalf("parseChildArgs without landlock: %v", err)
	}
	if applyLL || !reflect.DeepEqual(roFiles, []string{"/a", "/b"}) || scriptPath != "/s" || cwd != "/c" {
		t.Fatalf("got (%v, %v, %q, %q)", applyLL, roFiles, scriptPath, cwd)
	}
}
