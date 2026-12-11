package server

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"unicode/utf8"
)

func TestReadOutputWindowEmptyFile(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	if err := os.WriteFile(path, []byte{}, 0644); err != nil {
		t.Fatal(err)
	}

	w, err := ReadOutputWindow(path, 0, 1024)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	if w.Output != "" {
		t.Errorf("expected empty output, got %q", w.Output)
	}
	if w.Offset != 0 {
		t.Errorf("expected offset=0, got %d", w.Offset)
	}
	if w.Truncated {
		t.Error("expected truncated=false")
	}
}

func TestReadOutputWindowNonexistentFile(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "nonexistent.log")

	w, err := ReadOutputWindow(path, 0, 1024)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	if w.Output != "" {
		t.Errorf("expected empty output, got %q", w.Output)
	}
}

func TestReadOutputWindowFullContent(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	content := "hello\nworld\n"
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	w, err := ReadOutputWindow(path, 0, 1024)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	if w.Output != content {
		t.Errorf("expected %q, got %q", content, w.Output)
	}
	if w.Truncated {
		t.Error("expected truncated=false")
	}
}

func TestReadOutputWindowWithOffset(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	content := "hello\nworld\n"
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	w, err := ReadOutputWindow(path, 6, 1024)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	if w.Output != "world\n" {
		t.Errorf("expected 'world\\n', got %q", w.Output)
	}
	if w.Offset != len(content) {
		t.Errorf("expected offset=%d, got %d", len(content), w.Offset)
	}
}

func TestReadOutputWindowTruncated(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	content := "0123456789"
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	// Read only 5 bytes
	w, err := ReadOutputWindow(path, 0, 5)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	if w.Output != "01234" {
		t.Errorf("expected '01234', got %q", w.Output)
	}
	if !w.Truncated {
		t.Error("expected truncated=true")
	}
	if w.Offset != 5 {
		t.Errorf("expected offset=5, got %d", w.Offset)
	}
}

func TestReadOutputWindowOffsetExceedsSize(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	if err := os.WriteFile(path, []byte("short"), 0644); err != nil {
		t.Fatal(err)
	}

	_, err := ReadOutputWindow(path, 100, 1024)
	if err == nil {
		t.Error("expected error for offset > size")
	}
}

func TestReadOutputWindowOffsetAtEnd(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	content := "hello"
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	w, err := ReadOutputWindow(path, len(content), 1024)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	if w.Output != "" {
		t.Errorf("expected empty output at end, got %q", w.Output)
	}
	if w.Offset != len(content) {
		t.Errorf("expected offset=%d, got %d", len(content), w.Offset)
	}
}

func TestReadOutputWindowMultibyteUTF8(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	content := "hello 世界\n"
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	w, err := ReadOutputWindow(path, 0, 1024)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	if w.Output != content {
		t.Errorf("expected %q, got %q", content, w.Output)
	}
}

func TestReadOutputWindowMultibyteTruncated(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	// "世" = 3 bytes (E4 B8 96), "界" = 3 bytes (E7 95 8C)
	content := "世界"
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	// Read only 4 bytes — should not split a multibyte char
	w, err := ReadOutputWindow(path, 0, 4)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	// Should get "世" (3 bytes), not partial "界"
	if w.Output != "世" {
		t.Errorf("expected '世', got %q", w.Output)
	}
	if !w.Truncated {
		t.Error("expected truncated=true")
	}
}

func TestTailOutputWindow(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	content := "line1\nline2\nline3\n"
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	w, err := TailOutputWindow(path, 100)
	if err != nil {
		t.Fatalf("TailOutputWindow: %v", err)
	}
	if w.Output != content {
		t.Errorf("expected %q, got %q", content, w.Output)
	}
}

func TestTailOutputWindowLimited(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	content := "0123456789"
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	w, err := TailOutputWindow(path, 5)
	if err != nil {
		t.Fatalf("TailOutputWindow: %v", err)
	}
	if w.Output != "56789" {
		t.Errorf("expected '56789', got %q", w.Output)
	}
}

func TestTailOutputWindowNonexistent(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "nonexistent.log")

	w, err := TailOutputWindow(path, 100)
	if err != nil {
		t.Fatalf("TailOutputWindow: %v", err)
	}
	if w.Output != "" {
		t.Errorf("expected empty, got %q", w.Output)
	}
}

func TestTailOutputWindowEmpty(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "empty.log")
	if err := os.WriteFile(path, []byte{}, 0644); err != nil {
		t.Fatal(err)
	}

	w, err := TailOutputWindow(path, 100)
	if err != nil {
		t.Fatalf("TailOutputWindow: %v", err)
	}
	if w.Output != "" {
		t.Errorf("expected empty, got %q", w.Output)
	}
}

func TestIsUTF8Continuation(t *testing.T) {
	// ASCII bytes are not continuation bytes
	if isUTF8Continuation('a') {
		t.Error("'a' should not be a continuation byte")
	}
	// 0x80-0xBF are continuation bytes
	if !isUTF8Continuation(0x80) {
		t.Error("0x80 should be a continuation byte")
	}
	if !isUTF8Continuation(0xBF) {
		t.Error("0xBF should be a continuation byte")
	}
	// 0xC0 is not a continuation byte (it's a lead byte)
	if isUTF8Continuation(0xC0) {
		t.Error("0xC0 should not be a continuation byte")
	}
}

func TestAdvanceToUTF8Boundary(t *testing.T) {
	// "世" = E4 B8 96, continuation bytes at index 1 and 2
	data := []byte{0xE4, 0xB8, 0x96, 0x41} // 世 + A
	// Start at 1, should advance to 3 (the 'A')
	result := advanceToUTF8Boundary(data, 1)
	if result != 3 {
		t.Errorf("expected 3, got %d", result)
	}
	// Start at 0 (lead byte), should stay at 0
	result = advanceToUTF8Boundary(data, 0)
	if result != 0 {
		t.Errorf("expected 0, got %d", result)
	}
}

func TestReadOutputWindowNonUTF8BytesAdvanceWithoutStalling(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	// Latin-1 'é' (0xE9) followed by ASCII and a binary 0xFF byte.
	raw := []byte{'c', 'a', 'f', 0xE9, ' ', 'o', 'k', 0xFF, '\n'}
	if err := os.WriteFile(path, raw, 0644); err != nil {
		t.Fatal(err)
	}

	w, err := ReadOutputWindow(path, 0, 1024)
	if err != nil {
		t.Fatalf("ReadOutputWindow: %v", err)
	}
	if w.Offset != len(raw) {
		t.Fatalf("expected offset=%d, got %d (output=%q, truncated=%v)", len(raw), w.Offset, w.Output, w.Truncated)
	}
	if w.Truncated {
		t.Errorf("expected truncated=false, got true")
	}
	if w.Output != "caf\uFFFD ok\uFFFD\n" {
		t.Errorf("expected %q, got %q", "caf\uFFFD ok\uFFFD\n", w.Output)
	}

	// Reading starting directly on an invalid non-continuation byte must also advance.
	w2, err := ReadOutputWindow(path, 3, 1024)
	if err != nil {
		t.Fatalf("ReadOutputWindow(offset=3): %v", err)
	}
	if w2.Offset != len(raw) || w2.Truncated || w2.Output != "\uFFFD ok\uFFFD\n" {
		t.Errorf("unexpected window from offset=3: %+v", w2)
	}
}

func TestReadOutputWindowPaginationMixedAndOrphanedBytes(t *testing.T) {
	dir := t.TempDir()

	paginate := func(t *testing.T, path string, rawLen, limit int) string {
		t.Helper()
		var out strings.Builder
		offset := 0
		for step := 0; step <= rawLen+1; step++ {
			w, err := ReadOutputWindow(path, offset, limit)
			if err != nil {
				t.Fatalf("ReadOutputWindow(offset=%d, limit=%d): %v", offset, limit, err)
			}
			if !utf8.ValidString(w.Output) {
				t.Fatalf("page output is not valid UTF-8 at offset=%d limit=%d: %x", offset, limit, []byte(w.Output))
			}
			if w.Offset <= offset {
				t.Fatalf("offset did not advance at offset=%d limit=%d: got %d", offset, limit, w.Offset)
			}
			out.WriteString(w.Output)
			offset = w.Offset
			if !w.Truncated {
				if offset != rawLen {
					t.Fatalf("truncated=false before EOF: offset=%d want=%d", offset, rawLen)
				}
				return out.String()
			}
		}
		t.Fatalf("pagination did not terminate for limit=%d", limit)
		return ""
	}

	t.Run("mixed ASCII multibyte invalid lead bytes and genuine U+FFFD", func(t *testing.T) {
		raw := []byte{'a', 0xE9}
		raw = append(raw, []byte("世🌍")...)
		raw = append(raw, 0xFF)
		raw = append(raw, []byte("\uFFFDz")...)

		path := filepath.Join(dir, "mixed.log")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		const want = "a\uFFFD世🌍\uFFFD\uFFFDz"
		for _, limit := range []int{1, 2, 3, 4} {
			got := paginate(t, path, len(raw), limit)
			if got != want {
				t.Errorf("limit=%d: got %q, want %q", limit, got, want)
			}
		}
	})

	t.Run("stops at budget before out-of-budget invalid byte", func(t *testing.T) {
		raw := []byte{'a', 'b', 0xE9, 'c'}
		path := filepath.Join(dir, "budget_stop.log")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		w1, err := ReadOutputWindow(path, 0, 2)
		if err != nil {
			t.Fatalf("ReadOutputWindow page 1: %v", err)
		}
		if w1.Output != "ab" || w1.Offset != 2 || !w1.Truncated {
			t.Fatalf("page 1 = %+v, want {Output:\"ab\" Offset:2 Truncated:true}", w1)
		}

		w2, err := ReadOutputWindow(path, w1.Offset, 2)
		if err != nil {
			t.Fatalf("ReadOutputWindow page 2: %v", err)
		}
		if w2.Output != "\uFFFDc" || w2.Offset != len(raw) || w2.Truncated {
			t.Fatalf("page 2 = %+v, want {Output:\"\\uFFFDc\" Offset:%d Truncated:false}", w2, len(raw))
		}
	})

	t.Run("orphaned continuation bytes mid-stream", func(t *testing.T) {
		raw := []byte{'a', 0x80, 'b', 0x80, 'c'}
		path := filepath.Join(dir, "orphan_mid.log")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		// When a page starts directly on 0x80, advanceToUTF8Boundary skips it;
		// when 0x80 appears inside a page, consumeUTF8Window replaces it with U+FFFD.
		wantByLimit := map[int]string{
			1: "abc",
			2: "a\uFFFDb\uFFFDc",
			3: "a\uFFFDbc",
			4: "a\uFFFDb\uFFFDc",
		}
		for _, limit := range []int{1, 2, 3, 4} {
			got := paginate(t, path, len(raw), limit)
			if got != wantByLimit[limit] {
				t.Errorf("limit=%d: got %q, want %q", limit, got, wantByLimit[limit])
			}
		}
	})

	t.Run("orphaned continuation bytes filling full read buffer", func(t *testing.T) {
		raw := append(bytes.Repeat([]byte{0x80}, 10), 'o', 'k')
		path := filepath.Join(dir, "orphan_buf.log")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		for _, limit := range []int{1, 2, 3, 4} {
			got := paginate(t, path, len(raw), limit)
			if got != "ok" {
				t.Errorf("limit=%d: got %q, want %q", limit, got, "ok")
			}
		}
	})
}

func TestReadOutputWindowPreservesMultibyteAcrossBoundaryAndSmallLimit(t *testing.T) {
	dir := t.TempDir()

	t.Run("startShift exceeds limit with incomplete multibyte tail and hasMore", func(t *testing.T) {
		// "🌍" (4 bytes) + "世" (3 bytes) + "界" (3 bytes) = 10 bytes.
		// Starting at offset=1 with limit=1 reads 5 bytes: 3 continuation bytes of "🌍"
		// followed by the incomplete 2-byte prefix [0xE4, 0xB8] of "世".
		path := filepath.Join(dir, "emoji_cjk.log")
		raw := []byte("🌍世界")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		w1, err := ReadOutputWindow(path, 1, 1)
		if err != nil {
			t.Fatalf("page 1: %v", err)
		}
		if w1.Output != "" || w1.Offset != 4 || !w1.Truncated {
			t.Fatalf("page 1 = %+v, want {Output:\"\" Offset:4 Truncated:true}", w1)
		}

		w2, err := ReadOutputWindow(path, w1.Offset, 1)
		if err != nil {
			t.Fatalf("page 2: %v", err)
		}
		if w2.Output != "世" || w2.Offset != 7 || !w2.Truncated {
			t.Fatalf("page 2 = %+v, want {Output:\"世\" Offset:7 Truncated:true}", w2)
		}

		w3, err := ReadOutputWindow(path, w2.Offset, 1)
		if err != nil {
			t.Fatalf("page 3: %v", err)
		}
		if w3.Output != "界" || w3.Offset != len(raw) || w3.Truncated {
			t.Fatalf("page 3 = %+v, want {Output:\"界\" Offset:%d Truncated:false}", w3, len(raw))
		}
	})

	t.Run("leading orphaned continuations before incomplete multibyte tail", func(t *testing.T) {
		raw := []byte{0x80, 0x80, 0x80, 0xE4, 0xB8, 0x96, 'x'}
		path := filepath.Join(dir, "orphan_cjk.log")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		w1, err := ReadOutputWindow(path, 0, 1)
		if err != nil {
			t.Fatalf("page 1: %v", err)
		}
		if w1.Output != "" || w1.Offset != 3 || !w1.Truncated {
			t.Fatalf("page 1 = %+v, want {Output:\"\" Offset:3 Truncated:true}", w1)
		}

		w2, err := ReadOutputWindow(path, w1.Offset, 1)
		if err != nil {
			t.Fatalf("page 2: %v", err)
		}
		if w2.Output != "世" || w2.Offset != 6 || !w2.Truncated {
			t.Fatalf("page 2 = %+v, want {Output:\"世\" Offset:6 Truncated:true}", w2)
		}

		w3, err := ReadOutputWindow(path, w2.Offset, 1)
		if err != nil {
			t.Fatalf("page 3: %v", err)
		}
		if w3.Output != "x" || w3.Offset != len(raw) || w3.Truncated {
			t.Fatalf("page 3 = %+v, want {Output:\"x\" Offset:%d Truncated:false}", w3, len(raw))
		}
	})

	t.Run("limit smaller than rune size consumes one complete rune", func(t *testing.T) {
		raw := []byte("世界")
		path := filepath.Join(dir, "small_limit.log")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		for _, limit := range []int{1, 2} {
			w1, err := ReadOutputWindow(path, 0, limit)
			if err != nil {
				t.Fatalf("limit=%d page 1: %v", limit, err)
			}
			if w1.Output != "世" || w1.Offset != 3 || !w1.Truncated {
				t.Fatalf("limit=%d page 1 = %+v, want {Output:\"世\" Offset:3 Truncated:true}", limit, w1)
			}

			w2, err := ReadOutputWindow(path, w1.Offset, limit)
			if err != nil {
				t.Fatalf("limit=%d page 2: %v", limit, err)
			}
			if w2.Output != "界" || w2.Offset != len(raw) || w2.Truncated {
				t.Fatalf("limit=%d page 2 = %+v, want {Output:\"界\" Offset:%d Truncated:false}", limit, w2, len(raw))
			}
		}
	})
}

func TestReadOutputWindowGenuineReplacementCharAdvancesThreeRawBytes(t *testing.T) {
	dir := t.TempDir()
	// Genuine 3-byte U+FFFD (0xEF 0xBF 0xBD) flanked by ASCII.
	raw := []byte("a\uFFFDbcdef")
	path := filepath.Join(dir, "genuine_fffd.log")
	if err := os.WriteFile(path, raw, 0644); err != nil {
		t.Fatal(err)
	}

	// Tight limit=2 leaves genuine U+FFFD straddling the budget on page 1,
	// then page 2 (with hasMore=true) must decode it as a single U+FFFD
	// advancing Offset by all 3 raw bytes.
	w1, err := ReadOutputWindow(path, 0, 2)
	if err != nil {
		t.Fatalf("page 1: %v", err)
	}
	if w1.Output != "a" || w1.Offset != 1 || !w1.Truncated {
		t.Fatalf("page 1 = %+v, want {Output:\"a\" Offset:1 Truncated:true}", w1)
	}

	w2, err := ReadOutputWindow(path, w1.Offset, 2)
	if err != nil {
		t.Fatalf("page 2: %v", err)
	}
	if w2.Output != "\uFFFD" || w2.Offset != 4 || !w2.Truncated {
		t.Fatalf("page 2 = %+v, want {Output:\"\\uFFFD\" Offset:4 Truncated:true}", w2)
	}

	w3, err := ReadOutputWindow(path, w2.Offset, 10)
	if err != nil {
		t.Fatalf("page 3: %v", err)
	}
	if w3.Output != "bcdef" || w3.Offset != len(raw) || w3.Truncated {
		t.Fatalf("page 3 = %+v, want {Output:\"bcdef\" Offset:%d Truncated:false}", w3, len(raw))
	}
}

func TestOutputWindowsTrailingIncompleteUTF8AtEOF(t *testing.T) {
	dir := t.TempDir()
	cases := []struct {
		name string
		raw  []byte
		want string
	}{
		{
			name: "single trailing lead byte",
			raw:  []byte{'a', 'b', 0xE9},
			want: "ab\uFFFD",
		},
		{
			name: "two-byte truncated 3-byte sequence",
			raw:  []byte{'a', 0xE4, 0xB8},
			want: "a\uFFFD\uFFFD",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			path := filepath.Join(dir, strings.ReplaceAll(tc.name, " ", "_")+".log")
			if err := os.WriteFile(path, tc.raw, 0644); err != nil {
				t.Fatal(err)
			}

			rw, err := ReadOutputWindow(path, 0, 1024)
			if err != nil {
				t.Fatalf("ReadOutputWindow: %v", err)
			}
			if !utf8.ValidString(rw.Output) || rw.Output != tc.want || rw.Offset != len(tc.raw) || rw.Truncated {
				t.Errorf("ReadOutputWindow = %+v, want {Output:%q Offset:%d Truncated:false}", rw, tc.want, len(tc.raw))
			}

			tw, err := TailOutputWindow(path, 1024)
			if err != nil {
				t.Fatalf("TailOutputWindow: %v", err)
			}
			if !utf8.ValidString(tw.Output) || tw.Output != tc.want || tw.Offset != len(tc.raw) || tw.Truncated {
				t.Errorf("TailOutputWindow = %+v, want {Output:%q Offset:%d Truncated:false}", tw, tc.want, len(tc.raw))
			}
		})
	}
}

func TestReadOutputWindowNegativeLimitClamped(t *testing.T) {
	dir := t.TempDir()
	raw := []byte("🌍世")
	raw = append(raw, 0xE9, 'z')
	path := filepath.Join(dir, "neg_limit.log")
	if err := os.WriteFile(path, raw, 0644); err != nil {
		t.Fatal(err)
	}

	// Negative limits (including <= -5 that would otherwise underflow limit+4)
	// must not panic and must strictly advance to EOF.
	for _, limit := range []int{-1, -10} {
		t.Run(fmt.Sprintf("limit_%d", limit), func(t *testing.T) {
			var out strings.Builder
			offset := 0
			for step := 0; step <= len(raw)+1; step++ {
				w, err := ReadOutputWindow(path, offset, limit)
				if err != nil {
					t.Fatalf("ReadOutputWindow(offset=%d, limit=%d): %v", offset, limit, err)
				}
				if !utf8.ValidString(w.Output) {
					t.Fatalf("invalid UTF-8 output at offset=%d: %x", offset, []byte(w.Output))
				}
				if w.Offset <= offset {
					t.Fatalf("offset stalled at %d for limit=%d", offset, limit)
				}
				out.WriteString(w.Output)
				offset = w.Offset
				if !w.Truncated {
					break
				}
			}
			if offset != len(raw) {
				t.Fatalf("final offset=%d, want %d", offset, len(raw))
			}
			const want = "🌍世\uFFFDz"
			if out.String() != want {
				t.Errorf("reconstructed output=%q, want %q", out.String(), want)
			}
		})
	}
}

func TestTailOutputWindowPreservesTextAfterNonUTF8Bytes(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "output.log")
	raw := []byte{0xFF, 'h', 'e', 'l', 'l', 'o', 0xE9, 'w', 'o', 'r', 'l', 'd'}
	if err := os.WriteFile(path, raw, 0644); err != nil {
		t.Fatal(err)
	}

	w, err := TailOutputWindow(path, 1024)
	if err != nil {
		t.Fatalf("TailOutputWindow: %v", err)
	}
	if w.Offset != len(raw) {
		t.Fatalf("expected offset=%d, got %d", len(raw), w.Offset)
	}
	if w.Truncated {
		t.Error("expected truncated=false")
	}
	if !utf8.ValidString(w.Output) {
		t.Fatalf("output is not valid UTF-8: %x", []byte(w.Output))
	}
	if w.Output != "\uFFFDhello\uFFFDworld" {
		t.Errorf("expected %q, got %q", "\uFFFDhello\uFFFDworld", w.Output)
	}
}

func TestTailOutputWindowSlicedWithNonUTF8AndMultibyte(t *testing.T) {
	dir := t.TempDir()

	t.Run("start lands inside multibyte rune before invalid byte", func(t *testing.T) {
		// "hello" (5) + "世" (3: 5..7) + "界" (3: 8..10) + 0xE9 (11) + "ok" (12..13) = 14 bytes.
		// limit=8 sets start=6 (middle of "世"), paddedStart=2, advancing relativeStart to "界".
		raw := append([]byte("hello世界"), 0xE9, 'o', 'k')
		path := filepath.Join(dir, "tail_mid_rune.log")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		w, err := TailOutputWindow(path, 8)
		if err != nil {
			t.Fatalf("TailOutputWindow: %v", err)
		}
		const want = "界\uFFFDok"
		if !utf8.ValidString(w.Output) || w.Output != want || w.Offset != len(raw) || w.Truncated {
			t.Errorf("TailOutputWindow = %+v, want {Output:%q Offset:%d Truncated:false}", w, want, len(raw))
		}
	})

	t.Run("start lands directly on invalid bytes", func(t *testing.T) {
		// "prefix" (0..5) + 0xE9 (6) + 'a' (7) + 0xFF (8) + "bc" (9..10) = 11 bytes.
		raw := []byte{'p', 'r', 'e', 'f', 'i', 'x', 0xE9, 'a', 0xFF, 'b', 'c'}
		path := filepath.Join(dir, "tail_invalid_start.log")
		if err := os.WriteFile(path, raw, 0644); err != nil {
			t.Fatal(err)
		}

		// limit=5 sets start=6 (0xE9), paddedStart=2.
		w1, err := TailOutputWindow(path, 5)
		if err != nil {
			t.Fatalf("TailOutputWindow(limit=5): %v", err)
		}
		if !utf8.ValidString(w1.Output) || w1.Output != "\uFFFDa\uFFFDbc" || w1.Offset != len(raw) || w1.Truncated {
			t.Errorf("limit=5: got %+v, want {Output:\"\\uFFFDa\\uFFFDbc\" Offset:%d Truncated:false}", w1, len(raw))
		}

		// limit=3 sets start=8 (0xFF), paddedStart=4.
		w2, err := TailOutputWindow(path, 3)
		if err != nil {
			t.Fatalf("TailOutputWindow(limit=3): %v", err)
		}
		if !utf8.ValidString(w2.Output) || w2.Output != "\uFFFDbc" || w2.Offset != len(raw) || w2.Truncated {
			t.Errorf("limit=3: got %+v, want {Output:\"\\uFFFDbc\" Offset:%d Truncated:false}", w2, len(raw))
		}
	})
}
