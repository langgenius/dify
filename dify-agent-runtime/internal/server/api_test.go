package server

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/langgenius/dify/dify-agent-runtime/internal/jobmode"
)

// We can't fully test the Service without tmux, but we can test the HTTP
// layer wiring, error handling, and JSON serialization.

func TestWriteJSON(t *testing.T) {
	w := httptest.NewRecorder()
	writeJSON(w, 200, HealthResponse{Status: "ok"})

	if w.Code != 200 {
		t.Errorf("expected 200, got %d", w.Code)
	}
	if w.Header().Get("Content-Type") != "application/json" {
		t.Errorf("expected application/json, got %s", w.Header().Get("Content-Type"))
	}

	var result HealthResponse
	if err := json.NewDecoder(w.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if result.Status != "ok" {
		t.Errorf("expected status=ok, got %s", result.Status)
	}
}

func TestWriteError(t *testing.T) {
	w := httptest.NewRecorder()
	writeError(w, 400, "bad_request", "missing field")

	if w.Code != 400 {
		t.Errorf("expected 400, got %d", w.Code)
	}

	var result ErrorResponse
	if err := json.NewDecoder(w.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if result.Error.Code != "bad_request" {
		t.Errorf("expected code=bad_request, got %s", result.Error.Code)
	}
	if result.Error.Message != "missing field" {
		t.Errorf("expected message='missing field', got %s", result.Error.Message)
	}
}

func TestWriteServerError(t *testing.T) {
	w := httptest.NewRecorder()
	err := NewServerError(404, "job_not_found", "Unknown job id")
	writeServerError(w, err)

	if w.Code != 404 {
		t.Errorf("expected 404, got %d", w.Code)
	}

	var result ErrorResponse
	if err := json.NewDecoder(w.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if result.Error.Code != "job_not_found" {
		t.Errorf("expected code=job_not_found, got %s", result.Error.Code)
	}
}

func TestWriteServerErrorGeneric(t *testing.T) {
	w := httptest.NewRecorder()
	writeServerError(w, &json.SyntaxError{Offset: 5})

	if w.Code != 500 {
		t.Errorf("expected 500, got %d", w.Code)
	}

	var result ErrorResponse
	if err := json.NewDecoder(w.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if result.Error.Code != "internal_error" {
		t.Errorf("expected code=internal_error, got %s", result.Error.Code)
	}
}

func TestAuthMiddlewareNoToken(t *testing.T) {
	// When no token configured, auth middleware should pass through
	handler := authMiddleware("")(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(200)
	})

	req := httptest.NewRequest("GET", "/v1/jobs", nil)
	w := httptest.NewRecorder()
	handler(w, req)

	if w.Code != 200 {
		t.Errorf("expected 200 without auth, got %d", w.Code)
	}
}

func TestAuthMiddlewareWithToken(t *testing.T) {
	handler := authMiddleware("secret")(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(200)
	})

	// Without auth header
	req := httptest.NewRequest("GET", "/v1/jobs", nil)
	w := httptest.NewRecorder()
	handler(w, req)
	if w.Code != 401 {
		t.Errorf("expected 401 without auth, got %d", w.Code)
	}

	// With correct auth header
	req = httptest.NewRequest("GET", "/v1/jobs", nil)
	req.Header.Set("Authorization", "Bearer secret")
	w = httptest.NewRecorder()
	handler(w, req)
	if w.Code != 200 {
		t.Errorf("expected 200 with correct auth, got %d", w.Code)
	}

	// With wrong auth header
	req = httptest.NewRequest("GET", "/v1/jobs", nil)
	req.Header.Set("Authorization", "Bearer wrong")
	w = httptest.NewRecorder()
	handler(w, req)
	if w.Code != 401 {
		t.Errorf("expected 401 with wrong auth, got %d", w.Code)
	}
}

func TestHealthzHandler(t *testing.T) {
	// Create a handler with a nil service (healthz doesn't use it)
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", handleHealthz)

	req := httptest.NewRequest("GET", "/healthz", nil)
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	if w.Code != 200 {
		t.Errorf("expected 200, got %d", w.Code)
	}

	body := w.Body.String()
	if !strings.Contains(body, "ok") {
		t.Errorf("expected body to contain 'ok', got %s", body)
	}
}

func TestListJobsReturnsArray(t *testing.T) {
	cfg := mustDefaultConfig(t)
	cfg.AuthToken = ""
	cfg.StateDir = t.TempDir()
	cfg.RuntimeDir = t.TempDir()
	svc := NewService(cfg)
	svc.db = setupTestDB(t, cfg.StateDir)
	t.Cleanup(svc.Shutdown)
	handler := Handler(svc, cfg)

	list := func(path string) []JobInfo {
		t.Helper()
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest(http.MethodGet, path, nil))
		if w.Code != http.StatusOK {
			t.Fatalf("GET %s: HTTP %d: %s", path, w.Code, w.Body)
		}
		var result ListJobsResponse
		if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
			t.Fatal(err)
		}
		if result.Jobs == nil {
			t.Errorf("GET %s: expected jobs to be a JSON array, got %s", path, w.Body)
		}
		return result.Jobs
	}

	if jobs := list("/v1/jobs"); len(jobs) != 0 {
		t.Errorf("empty database: got %v", jobs)
	}

	// The exited job has no live tmux session.
	bin := t.TempDir()
	if err := os.WriteFile(filepath.Join(bin, "tmux"), []byte("#!/bin/sh\nexit 0\n"), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", bin)
	insertTestJob(t, svc.db, "finished", StatusExited)
	if jobs := list("/v1/jobs?status=running"); len(jobs) != 0 {
		t.Errorf("expected no running jobs, got %v", jobs)
	}
	if jobs := list("/v1/jobs?status=exited"); len(jobs) != 1 || jobs[0].JobID != "finished" {
		t.Errorf("expected the exited job, got %v", jobs)
	}
}

func TestRunJobRejectsInvalidModeBeforeCallingService(t *testing.T) {
	handler := handleRunJob(nil)
	req := httptest.NewRequest("POST", "/v1/jobs/run", strings.NewReader(`{"script":"true","mode":"stdout"}`))
	w := httptest.NewRecorder()

	handler(w, req)

	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422, got %d", w.Code)
	}
	var result ErrorResponse
	if err := json.NewDecoder(w.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if result.Error.Code != "validation_error" {
		t.Errorf("expected validation_error, got %q", result.Error.Code)
	}
}

// readTrackingReader detects body consumption even when decoding errors are ignored.
type readTrackingReader struct {
	io.Reader
	reads int
}

func (r *readTrackingReader) Read(p []byte) (int, error) {
	r.reads++
	return r.Reader.Read(p)
}

func TestJobRoutesRejectMalformedIDsBeforeCallingService(t *testing.T) {
	config := mustDefaultConfig(t)
	config.AuthToken = "secret"
	handler := Handler(nil, config)
	routes := []struct {
		method string
		suffix string
	}{
		{http.MethodPost, "/wait"},
		{http.MethodGet, "/log/tail"},
		{http.MethodGet, ""},
		{http.MethodPost, "/input"},
		{http.MethodPost, "/terminate"},
		{http.MethodDelete, ""},
	}
	ids := []string{
		"not-a-job-id", "0123456789abcde", "0123456789abcdef0", "ABCDEF0123456789",
		"0123456789abcdeg", "0123456789abcde%2F", "0123456789abcde%5C",
		"%2e%2e", "%2e%2e%2F%2e%2e%2Fetc%2Fpasswd", "%2Ftmp%2Fshellctl-job",
		"-123456789abcdef", "0123456789abcde%20", "0123456789abcde%00",
		"0123456789abcde%3B", "0123456789abcde%3A", "0123456789abcde.",
		"0123456789abcde%24", "0123456789abcde%27", "0123456789abcde%22",
	}
	for _, route := range routes {
		for _, id := range ids {
			t.Run(route.method+"/"+id+route.suffix, func(t *testing.T) {
				body := ""
				if route.method == http.MethodPost {
					// Path validation must precede JSON decoding and any service call.
					body = "invalid JSON"
				}
				bodyReader := &readTrackingReader{Reader: strings.NewReader(body)}
				req := httptest.NewRequest(route.method, "/v1/jobs/"+id+route.suffix, bodyReader)
				req.Header.Set("Authorization", "Bearer secret")
				w := httptest.NewRecorder()
				handler.ServeHTTP(w, req)
				if bodyReader.reads != 0 {
					t.Errorf("expected no request body reads for malformed job ID, got %d", bodyReader.reads)
				}
				if w.Code != http.StatusBadRequest {
					t.Fatalf("expected 400, got %d: %s", w.Code, w.Body)
				}
				var result ErrorResponse
				// A recovered panic can append another error after the 400 response.
				if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
					t.Fatal(err)
				}
				if result.Error.Code != "invalid_job_id" || result.Error.Message != "job id must be 16 lowercase hexadecimal characters" {
					t.Errorf("unexpected error: %+v", result.Error)
				}
			})
		}
	}
}

func TestJobRoutesReturnNotFoundForValidUnknownIDs(t *testing.T) {
	config := mustDefaultConfig(t)
	config.AuthToken = "secret"
	svc := NewService(config)
	svc.db = setupTestDB(t, t.TempDir())
	t.Cleanup(func() { _ = svc.db.Close() })
	handler := Handler(svc, config)
	for _, route := range []struct {
		method string
		suffix string
	}{
		{http.MethodPost, "/wait"},
		{http.MethodGet, "/log/tail"},
		{http.MethodGet, ""},
		{http.MethodPost, "/input"},
		{http.MethodPost, "/terminate"},
		{http.MethodDelete, ""},
	} {
		t.Run(route.method+route.suffix, func(t *testing.T) {
			req := httptest.NewRequest(route.method, "/v1/jobs/0000000000000000"+route.suffix, strings.NewReader(`{}`))
			req.Header.Set("Authorization", "Bearer secret")
			w := httptest.NewRecorder()
			handler.ServeHTTP(w, req)
			if w.Code != http.StatusNotFound {
				t.Fatalf("expected 404, got %d: %s", w.Code, w.Body)
			}
			var result ErrorResponse
			if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
				t.Fatal(err)
			}
			if result.Error.Code != "job_not_found" {
				t.Errorf("expected job_not_found, got %q", result.Error.Code)
			}
		})
	}
}

func TestWaitJobCancellationLeavesJobRunning(t *testing.T) {
	svc, row := setupModeTestService(t, jobmode.Stdio, StatusStarting)
	svc.config.AuthToken = ""
	svc.config.PollInterval = 3 * time.Second
	svc.config.MaxPollInterval = svc.config.PollInterval
	// Keep the session alive without starting a real tmux server.
	bin := t.TempDir()
	if err := os.WriteFile(filepath.Join(bin, "tmux"), []byte("#!/bin/sh\necho "+row.SessionName+"\n"), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", bin+":"+os.Getenv("PATH"))
	output := svc.outputLogPath(row)
	if err := os.WriteFile(output, []byte("old"), 0600); err != nil {
		t.Fatal(err)
	}

	handler := Handler(svc, svc.config)
	path := "/v1/jobs/" + string(row.JobID) + "/wait"
	ctx, cancel := context.WithCancel(t.Context())
	req := httptest.NewRequestWithContext(ctx, http.MethodPost, path, strings.NewReader(`{"offset":3,"timeout":3}`))
	w := httptest.NewRecorder()
	done := make(chan struct{})
	go func() {
		defer close(done)
		handler.ServeHTTP(w, req)
	}()
	defer func() { cancel(); <-done }()

	// The first status poll promotes the job from starting to running.
	deadline := time.Now().Add(2 * time.Second)
	for {
		job, err := svc.db.GetJob(row.JobID)
		if err != nil {
			t.Fatal(err)
		}
		if job.Status == StatusRunning {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("wait did not poll the job")
		}
		time.Sleep(time.Millisecond)
	}
	cancel()
	select {
	case <-done:
		if w.Body.Len() != 0 {
			t.Fatalf("canceled wait wrote a response: %s", w.Body.String())
		}
	case <-time.After(time.Second):
		t.Fatal("handler kept polling after client cancellation")
	}

	// The next wait can still read from the caller's original offset.
	if err := os.WriteFile(output, []byte("oldnew"), 0600); err != nil {
		t.Fatal(err)
	}
	next := httptest.NewRecorder()
	handler.ServeHTTP(next, httptest.NewRequest(http.MethodPost, path, strings.NewReader(`{"offset":3,"timeout":0}`)))
	var result JobResult
	if err := json.NewDecoder(next.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if next.Code != http.StatusOK || result.Done || result.Status != StatusRunning || result.Output != "new" || result.Offset != 6 {
		t.Fatalf("next wait: HTTP %d, result = %+v", next.Code, result)
	}
}

func TestServerErrorFormat(t *testing.T) {
	err := NewServerError(422, "validation_error", "bad input")
	expected := "[422] validation_error: bad input"
	if err.Error() != expected {
		t.Errorf("expected %q, got %q", expected, err.Error())
	}
}

func TestIsNotFound(t *testing.T) {
	if !isNotFound(ErrJobNotFound) {
		t.Error("ErrJobNotFound should be detected as not found")
	}
	if isNotFound(NewServerError(500, "internal_error", "x")) {
		t.Error("500 error should not be detected as not found")
	}
}

func TestStatusRecorderUnwrap(t *testing.T) {
	w := httptest.NewRecorder()
	rec := &statusRecorder{ResponseWriter: w, statusCode: 200}
	if rec.Unwrap() != w {
		t.Fatal("Unwrap must return the wrapped ResponseWriter")
	}
}

func TestRecoveryMiddlewareRepanicsAbortHandler(t *testing.T) {
	srv := httptest.NewServer(requestLoggingMiddleware(recoveryMiddleware(
		http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(200)
			_, _ = w.Write([]byte("partial"))
			panic(http.ErrAbortHandler)
		}))))
	defer srv.Close()

	resp, err := http.Get(srv.URL)
	if err == nil {
		_, readErr := io.ReadAll(resp.Body)
		_ = resp.Body.Close()
		if readErr == nil {
			t.Fatal("expected aborted connection, got clean response")
		}
	}
}

func TestRecoveryMiddlewareStillCatchesOtherPanics(t *testing.T) {
	srv := httptest.NewServer(recoveryMiddleware(
		http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			panic("boom")
		})))
	defer srv.Close()

	resp, err := http.Get(srv.URL)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != 500 {
		t.Fatalf("expected 500, got %d", resp.StatusCode)
	}
}
