package server

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"runtime/debug"
	"strconv"
	"strings"
	"time"

	"github.com/langgenius/dify/dify-agent-runtime/internal/jobmode"
	"github.com/langgenius/dify/dify-agent-runtime/internal/tunnel"
)

// Handler creates the HTTP handler (mux) for the shellctl API.
func Handler(svc *Service, config *Config) http.Handler {
	mux := http.NewServeMux()

	auth := authMiddleware(config.AuthToken)

	mux.HandleFunc("GET /healthz", handleHealthz)
	mux.HandleFunc("POST /v1/jobs/run", auth(handleRunJob(svc)))
	mux.HandleFunc("POST /v1/jobs/{job_id}/wait", auth(handleWaitJob(svc, config)))
	mux.HandleFunc("GET /v1/jobs/{job_id}/log/tail", auth(handleTailJob(svc, config)))
	mux.HandleFunc("GET /v1/jobs/{job_id}", auth(handleJobStatus(svc)))
	mux.HandleFunc("GET /v1/jobs", auth(handleListJobs(svc, config)))
	mux.HandleFunc("POST /v1/jobs/{job_id}/input", auth(handleInputJob(svc, config)))
	mux.HandleFunc("POST /v1/jobs/{job_id}/terminate", auth(handleTerminateJob(svc, config)))
	mux.HandleFunc("DELETE /v1/jobs/{job_id}", auth(handleDeleteJob(svc, config)))

	mux.HandleFunc("POST /v1/tunnels", auth(handleCreateTunnel(svc)))
	mux.HandleFunc("GET /v1/tunnels/{tunnel_id}/stream", auth(handleTunnelStream(svc)))
	mux.HandleFunc("DELETE /v1/tunnels/{tunnel_id}", auth(handleDeleteTunnel(svc)))

	{ // Snapshot handlers
		snap := newSnapshotHandlers(config)
		snap.service = svc
		mux.HandleFunc("POST /v1/snapshot/save", auth(snap.handleSnapshotSave()))
		mux.HandleFunc("POST /v1/snapshot/restore", auth(snap.handleSnapshotRestore()))
		mux.HandleFunc("POST /v1/state/save", stateTransferAuth(config.AuthToken, snap.handleStateSave()))
		mux.HandleFunc("POST /v1/state/restore", stateTransferAuth(config.AuthToken, snap.handleStateRestore()))
	}

	return requestLoggingMiddleware(recoveryMiddleware(mux))
}

func handleHealthz(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, HealthResponse{
		Status:       HealthStatus,
		Capabilities: []string{"tunnel_v1"},
	})
}

func handleCreateTunnel(svc *Service) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Body != nil {
			var payload map[string]any
			if err := json.NewDecoder(r.Body).Decode(&payload); err != nil && !errors.Is(err, io.EOF) {
				writeError(w, http.StatusBadRequest, "invalid_request", "Invalid JSON body")
				return
			}
		}
		tunnelID, err := svc.CreateTunnel()
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusCreated, CreateTunnelResponse{TunnelID: tunnelID})
	}
}

func handleTunnelStream(svc *Service) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		tunnelID := r.PathValue("tunnel_id")
		if err := svc.ServeTunnelStream(w, r, tunnelID); err != nil {
			if errors.Is(err, tunnel.ErrTunnelNotFound) {
				writeError(w, http.StatusNotFound, "tunnel_not_found", fmt.Sprintf("Unknown or closed tunnel id: %s", tunnelID))
				return
			}
			writeServerError(w, err)
		}
	}
}

func handleDeleteTunnel(svc *Service) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		tunnelID := r.PathValue("tunnel_id")
		if err := svc.DeleteTunnel(tunnelID); err != nil {
			writeServerError(w, err)
			return
		}
		w.WriteHeader(http.StatusNoContent)
	}
}

func handleRunJob(svc *Service) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var req RunJobRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			writeError(w, 400, "invalid_request", "Invalid JSON body")
			return
		}
		if req.Script == "" {
			writeError(w, 400, "invalid_request", "script is required")
			return
		}
		mode, err := jobmode.Parse(string(req.Mode))
		if err != nil {
			writeError(w, 422, "validation_error", err.Error())
			return
		}
		req.Mode = mode
		// Validate env
		if req.Env != nil {
			for name, value := range req.Env {
				if name == "" {
					writeError(w, 422, "validation_error", "env names must be non-empty")
					return
				}
				if strings.Contains(name, "=") {
					writeError(w, 422, "validation_error", fmt.Sprintf("env name must not contain '=': %q", name))
					return
				}
				if strings.Contains(name, "\x00") || strings.Contains(value, "\x00") {
					writeError(w, 422, "validation_error", "env entries must not contain NUL")
					return
				}
			}
		}

		result, err := svc.RunJob(&req)
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, result)
	}
}

func handleWaitJob(svc *Service, config *Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		jobID, ok := parsePathJobID(w, r)
		if !ok {
			return
		}
		var req WaitJobRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			writeError(w, 400, "invalid_request", "Invalid JSON body")
			return
		}
		if req.IdleFlushSeconds == 0 {
			req.IdleFlushSeconds = DefaultIdleFlushSeconds
		}
		result, err := svc.WaitJob(r.Context(), jobID, &req)
		if r.Context().Err() != nil {
			return
		}
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, result)
	}
}

func handleTailJob(svc *Service, config *Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		jobID, ok := parsePathJobID(w, r)
		if !ok {
			return
		}
		outputLimit := config.DefaultOutputLimitBytes
		if v := r.URL.Query().Get("output_limit"); v != "" {
			if parsed, err := strconv.Atoi(v); err == nil && parsed > 0 {
				outputLimit = parsed
			}
		}
		if outputLimit > config.MaxOutputLimitBytes {
			outputLimit = config.MaxOutputLimitBytes
		}
		result, err := svc.TailJob(jobID, outputLimit)
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, result)
	}
}

func handleJobStatus(svc *Service) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		jobID, ok := parsePathJobID(w, r)
		if !ok {
			return
		}
		view, err := svc.GetJobStatus(jobID)
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, view)
	}
}

func handleListJobs(svc *Service, config *Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var status *JobStatusName
		if v := r.URL.Query().Get("status"); v != "" {
			s := JobStatusName(v)
			status = &s
		}
		limit := config.DefaultListLimit
		if v := r.URL.Query().Get("limit"); v != "" {
			if parsed, err := strconv.Atoi(v); err == nil && parsed > 0 {
				limit = parsed
			}
		}
		if limit > config.MaxListLimit {
			limit = config.MaxListLimit
		}

		result, err := svc.ListJobs(status, limit)
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, result)
	}
}

func handleInputJob(svc *Service, config *Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		jobID, ok := parsePathJobID(w, r)
		if !ok {
			return
		}
		var req InputJobRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			writeError(w, 400, "invalid_request", "Invalid JSON body")
			return
		}
		if req.IdleFlushSeconds == 0 {
			req.IdleFlushSeconds = DefaultIdleFlushSeconds
		}
		if req.Timeout == 0 {
			req.Timeout = DefaultTimeoutSeconds
		}
		result, err := svc.SendInput(jobID, &req)
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, result)
	}
}

func handleTerminateJob(svc *Service, config *Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		jobID, ok := parsePathJobID(w, r)
		if !ok {
			return
		}
		var req TerminateJobRequest
		_ = json.NewDecoder(r.Body).Decode(&req)
		graceSeconds := config.DefaultTerminateGraceSeconds
		if req.GraceSeconds != nil {
			graceSeconds = *req.GraceSeconds
		}
		view, err := svc.TerminateJob(jobID, graceSeconds)
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, view)
	}
}

func handleDeleteJob(svc *Service, config *Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		jobID, ok := parsePathJobID(w, r)
		if !ok {
			return
		}
		force := r.URL.Query().Get("force") == "true"
		graceSeconds := config.DefaultTerminateGraceSeconds
		if v := r.URL.Query().Get("grace_seconds"); v != "" {
			if parsed, err := strconv.ParseFloat(v, 64); err == nil {
				graceSeconds = parsed
			}
		}
		result, err := svc.DeleteJob(jobID, force, graceSeconds)
		if err != nil {
			writeServerError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, result)
	}
}

// parsePathJobID rejects malformed IDs before handlers decode bodies or queries.
func parsePathJobID(w http.ResponseWriter, r *http.Request) (JobID, bool) {
	jobID, err := ParseJobID(r.PathValue("job_id"))
	if err != nil {
		writeServerError(w, err)
		return "", false
	}
	return jobID, true
}

// Middleware

// statusRecorder wraps ResponseWriter to capture the status code.
type statusRecorder struct {
	http.ResponseWriter
	statusCode int
}

func (sr *statusRecorder) WriteHeader(code int) {
	sr.statusCode = code
	sr.ResponseWriter.WriteHeader(code)
}

// Unwrap exposes the underlying writer so http.ResponseController works
// (flushes, Hijack for WebSocket upgrades, and per-request deadlines reach the real connection).
func (sr *statusRecorder) Unwrap() http.ResponseWriter { return sr.ResponseWriter }

func requestLoggingMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		rec := &statusRecorder{ResponseWriter: w, statusCode: 200}
		next.ServeHTTP(rec, r)
		log.Printf("%s %s -> %d (%s)", r.Method, r.URL.Path, rec.statusCode, time.Since(start).Round(time.Millisecond))
	})
}

func recoveryMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			if rec := recover(); rec != nil {
				if rec == http.ErrAbortHandler {
					// Deliberate connection abort (e.g. failed snapshot
					// stream): let net/http tear the connection down.
					panic(rec)
				}
				stack := debug.Stack()
				log.Printf("PANIC %s %s: %v\n%s", r.Method, r.URL.Path, rec, stack)
				writeError(w, 500, "internal_panic", fmt.Sprintf("internal server error: %v", rec))
			}
		}()
		next.ServeHTTP(w, r)
	})
}

func authMiddleware(token string) func(http.HandlerFunc) http.HandlerFunc {
	return func(next http.HandlerFunc) http.HandlerFunc {
		if token == "" {
			return next // No auth configured
		}
		expected := "Bearer " + token
		return func(w http.ResponseWriter, r *http.Request) {
			if r.Header.Get("Authorization") != expected {
				writeError(w, 401, "unauthorized", "Missing or invalid bearer token")
				return
			}
			next(w, r)
		}
	}
}

func stateTransferAuth(token string, next http.HandlerFunc) http.HandlerFunc {
	if token == "" {
		return func(w http.ResponseWriter, _ *http.Request) {
			writeError(w, 401, "unauthorized", "State transfer requires a configured bearer token")
		}
	}
	return authMiddleware(token)(next)
}

// Response helpers

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, ErrorResponse{Error: ErrorDetail{Code: code, Message: message}})
}

func writeServerError(w http.ResponseWriter, err error) {
	if se, ok := err.(*ServerError); ok {
		log.Printf("ERROR [%d] %s: %s", se.StatusCode, se.Code, se.Message)
		writeError(w, se.StatusCode, se.Code, se.Message)
		return
	}
	log.Printf("ERROR [500] internal_error: %v", err)
	writeError(w, 500, "internal_error", err.Error())
}
