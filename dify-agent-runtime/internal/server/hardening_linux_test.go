//go:build linux

package server

import (
	"testing"

	"golang.org/x/sys/unix"
)

func TestHardenProcessSetsDumpableZero(t *testing.T) {
	orig, err := unix.PrctlRetInt(unix.PR_GET_DUMPABLE, 0, 0, 0, 0)
	if err != nil {
		t.Fatalf("PR_GET_DUMPABLE before harden: %v", err)
	}
	t.Cleanup(func() {
		_ = unix.Prctl(unix.PR_SET_DUMPABLE, uintptr(orig), 0, 0, 0)
	})

	if err := HardenProcess(); err != nil {
		t.Fatalf("HardenProcess: %v", err)
	}
	got, err := unix.PrctlRetInt(unix.PR_GET_DUMPABLE, 0, 0, 0, 0)
	if err != nil {
		t.Fatalf("PR_GET_DUMPABLE after harden: %v", err)
	}
	if got != 0 {
		t.Fatalf("PR_GET_DUMPABLE = %d, want 0", got)
	}
}
