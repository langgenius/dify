package server

import (
	"bytes"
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

func TestRunJobRejectsOutsideCwdBeforeExecution(t *testing.T) {
	base := t.TempDir()
	workspace := filepath.Join(base, "workspace")
	outside := filepath.Join(base, "outside")
	for _, dir := range []string{workspace, outside} {
		if err := os.Mkdir(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	config := &Config{DefaultCwd: workspace, AllowedCwdRoots: []string{workspace}, StateDir: filepath.Join(base, "state")}
	if err := os.MkdirAll(config.JobsDir(), 0700); err != nil {
		t.Fatal(err)
	}
	// Leave DB uninitialized: invalid cwd must be rejected before execution.
	service := NewService(config)
	isolationCases := []struct {
		name  string
		value string
		unset bool
	}{
		{name: "default", unset: true},
		{name: "path_isolation_disabled", value: "false"},
	}
	for _, iso := range isolationCases {
		t.Run(iso.name, func(t *testing.T) {
			t.Setenv("SHELLCTL_ENABLE_PATH_ISOLATION", iso.value)
			if iso.unset {
				if err := os.Unsetenv("SHELLCTL_ENABLE_PATH_ISOLATION"); err != nil {
					t.Fatal(err)
				}
			}
			for _, mode := range []string{"pty", "stdio"} {
				t.Run(mode, func(t *testing.T) {
					body, err := json.Marshal(map[string]string{"script": "true", "cwd": outside, "mode": mode})
					if err != nil {
						t.Fatal(err)
					}
					req := httptest.NewRequest("POST", "/v1/jobs/run", bytes.NewReader(body))
					w := httptest.NewRecorder()
					Handler(service, config).ServeHTTP(w, req)
					if w.Code != http.StatusBadRequest {
						t.Fatalf("status = %d, want 400: %s", w.Code, w.Body.String())
					}
					var result ErrorResponse
					if err := json.NewDecoder(w.Body).Decode(&result); err != nil {
						t.Fatal(err)
					}
					if result.Error.Code != "invalid_cwd" {
						t.Errorf("error code = %q, want invalid_cwd", result.Error.Code)
					}
					if !strings.Contains(result.Error.Message, "outside allowed workspace roots") {
						t.Errorf("error message = %q, want outside allowed workspace roots", result.Error.Message)
					}
					entries, err := os.ReadDir(config.JobsDir())
					if err != nil {
						t.Fatal(err)
					}
					if len(entries) != 0 {
						t.Errorf("invalid cwd created job artifacts: %v", entries)
					}
				})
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
	path := "/v1/jobs/" + row.JobID + "/wait"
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
