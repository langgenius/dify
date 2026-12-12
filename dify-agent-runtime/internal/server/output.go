package server

import (
	"fmt"
	"os"
	"strings"
	"unicode/utf8"
)

// OutputWindow represents a valid-UTF-8 slice of output.log.
// Invalid UTF-8 bytes in the underlying file are replaced with U+FFFD in Output,
// while Offset tracks the raw byte position in the file.
type OutputWindow struct {
	Output    string `json:"output"`
	Offset    int    `json:"offset"`
	Truncated bool   `json:"truncated"`
}

// ReadOutputWindow reads a forward valid-UTF-8 slice from an output file starting
// at raw byte offset with a raw-byte budget of limit (negative values are clamped
// to 0). Invalid UTF-8 bytes are replaced with U+FFFD while Offset advances in
// raw file bytes, guaranteeing strict forward Offset progress whenever offset < size.
func ReadOutputWindow(path string, offset, limit int) (*OutputWindow, error) {
	info, err := os.Stat(path)
	if os.IsNotExist(err) {
		if offset == 0 {
			return &OutputWindow{Output: "", Offset: 0, Truncated: false}, nil
		}
		return nil, NewServerError(400, "invalid_offset", "offset exceeds current file size 0")
	}
	if err != nil {
		return nil, err
	}

	size := int(info.Size())
	if offset > size {
		return nil, NewServerError(400, "invalid_offset",
			fmt.Sprintf("offset %d exceeds current file size %d", offset, size))
	}
	if offset == size {
		return &OutputWindow{Output: "", Offset: offset, Truncated: false}, nil
	}

	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer func() { _ = f.Close() }()

	if limit < 0 {
		limit = 0
	}

	// Read up to limit+4 raw bytes so any multi-byte rune starting at offset
	// (or within limit) is complete unless EOF is reached.
	readSize := limit + 4
	if offset+readSize > size {
		readSize = size - offset
	}

	buf := make([]byte, readSize)
	_, err = f.ReadAt(buf, int64(offset))
	if err != nil {
		return nil, err
	}

	// Advance past any UTF-8 continuation bytes at the start
	startShift := advanceToUTF8Boundary(buf, 0)
	data := buf[startShift:]
	budget := max(0, limit-startShift)

	// Decode runes within the raw-byte budget, replacing invalid UTF-8 bytes
	// with U+FFFD and deferring an incomplete multi-byte tail when more file
	// bytes remain.
	output, consumed := consumeUTF8Window(data, budget, offset+readSize < size)
	newOffset := offset + startShift + consumed
	truncated := newOffset < size

	return &OutputWindow{
		Output:    output,
		Offset:    newOffset,
		Truncated: truncated,
	}, nil
}

// TailOutputWindow reads a valid-UTF-8 tail snapshot of up to limit raw bytes
// from the end of an output file. Invalid UTF-8 bytes are replaced with U+FFFD,
// and Offset always equals the raw file size at EOF.
func TailOutputWindow(path string, limit int) (*OutputWindow, error) {
	info, err := os.Stat(path)
	if os.IsNotExist(err) {
		return &OutputWindow{Output: "", Offset: 0, Truncated: false}, nil
	}
	if err != nil {
		return nil, err
	}

	size := int(info.Size())
	if size == 0 {
		return &OutputWindow{Output: "", Offset: 0, Truncated: false}, nil
	}

	start := size - limit
	if start < 0 {
		start = 0
	}
	paddedStart := start - 4
	if paddedStart < 0 {
		paddedStart = 0
	}

	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer func() { _ = f.Close() }()

	readLen := size - paddedStart
	buf := make([]byte, readLen)
	_, err = f.ReadAt(buf, int64(paddedStart))
	if err != nil {
		return nil, err
	}

	relativeStart := advanceToUTF8Boundary(buf, start-paddedStart)
	payload := buf[relativeStart:]
	output, _ := consumeUTF8Window(payload, len(payload), false)

	return &OutputWindow{
		Output:    output,
		Offset:    size,
		Truncated: false,
	}, nil
}

// advanceToUTF8Boundary skips continuation bytes (10xxxxxx) at position start.
func advanceToUTF8Boundary(data []byte, start int) int {
	for start < len(data) && isUTF8Continuation(data[start]) {
		start++
	}
	return start
}

// isUTF8Continuation returns true if byte is a UTF-8 continuation byte.
func isUTF8Continuation(b byte) bool {
	return (b & 0xC0) == 0x80
}

// consumeUTF8Window decodes valid UTF-8 from data and returns (output, rawBytesConsumed).
// Invalid UTF-8 bytes are replaced with utf8.RuneError (U+FFFD). budget caps the
// number of raw input bytes consumed, while always consuming at least one rune or
// invalid byte unless data is empty or hasMore && !utf8.FullRune(data) defers an
// incomplete multi-byte prefix at buffer end. Callers rely on startShift > 0 or
// len(data) >= utf8.UTFMax when hasMore is true to guarantee forward progress.
func consumeUTF8Window(data []byte, budget int, hasMore bool) (string, int) {
	var out strings.Builder
	out.Grow(min(len(data), max(budget, 0)))

	i := 0
	for i < len(data) {
		rem := data[i:]
		if hasMore && !utf8.FullRune(rem) {
			break
		}
		r, size := utf8.DecodeRune(rem)
		if i > 0 && i+size > budget {
			break
		}
		out.WriteRune(r)
		i += size
		if i >= budget {
			break
		}
	}

	return out.String(), i
}
