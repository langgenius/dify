package server

import (
	"os"
	"path/filepath"
	"testing"
)

// Standalone continuation bytes are invalid UTF-8, not the tail of a valid rune.
func TestB395InvalidContinuationAtFileStart(t *testing.T) {
	p := filepath.Join(t.TempDir(), "output.log")
	if err := os.WriteFile(p, []byte{0x80, 'x'}, 0600); err != nil {
		t.Fatal(err)
	}
	t.Run("read", func(t *testing.T) {
		w, e := ReadOutputWindow(p, 0, 16)
		if e != nil {
			t.Fatal(e)
		}
		if w.Output != "\ufffdx" || w.Offset != 2 || w.Truncated {
			t.Fatalf("want replacement + x, offset2; got %#v", w)
		}
	})
	t.Run("tail", func(t *testing.T) {
		w, e := TailOutputWindow(p, 16)
		if e != nil {
			t.Fatal(e)
		}
		if w.Output != "\ufffdx" || w.Offset != 2 || w.Truncated {
			t.Fatalf("want replacement + x, offset2; got %#v", w)
		}
	})
}

// An offset inside a real multi-byte rune should still skip to its end.
func TestB395ValidContinuationBoundaryControls(t *testing.T) {
	p := filepath.Join(t.TempDir(), "output.log")
	if err := os.WriteFile(p, []byte("€x"), 0600); err != nil {
		t.Fatal(err)
	}
	t.Run("read_inside_valid_rune", func(t *testing.T) {
		w, e := ReadOutputWindow(p, 1, 16)
		if e != nil {
			t.Fatal(e)
		}
		if w.Output != "x" || w.Offset != 4 || w.Truncated {
			t.Fatalf("got %#v", w)
		}
	})
	t.Run("tail_inside_valid_rune", func(t *testing.T) {
		w, e := TailOutputWindow(p, 2)
		if e != nil {
			t.Fatal(e)
		}
		if w.Output != "x" || w.Offset != 4 || w.Truncated {
			t.Fatalf("got %#v", w)
		}
	})
}
