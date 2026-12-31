package server

import (
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/langgenius/dify/dify-agent-runtime/internal/jobmode"
)

func TestMaterializeStdioStatusDoesNotRequirePanePipe(t *testing.T) {
	service, row := setupModeTestService(t, jobmode.Stdio, StatusRunning)
	pipeInactive := false

	view, err := service.materializeStatusView(row, true, &pipeInactive)
	if err != nil {
		t.Fatalf("materializeStatusView: %v", err)
	}
	if view.Status != StatusRunning {
		t.Errorf("status = %q, want %q", view.Status, StatusRunning)
	}
}

func TestMaterializeStdioStatusUsesExitArtifactsWithoutPipeDrainMarker(t *testing.T) {
	service, row := setupModeTestService(t, jobmode.Stdio, StatusRunning)
	jobDir := filepath.Join(service.config.JobsDir(), row.JobID)
	if err := os.WriteFile(filepath.Join(jobDir, "runner-exit-code"), []byte("7\n"), 0600); err != nil {
		t.Fatal(err)
	}
	const endedAt = "2026-08-04T10:00:00Z"
	if err := os.WriteFile(filepath.Join(jobDir, "runner-ended-at"), []byte(endedAt+"\n"), 0600); err != nil {
		t.Fatal(err)
	}

	view, err := service.materializeStatusView(row, false, nil)
	if err != nil {
		t.Fatalf("materializeStatusView: %v", err)
	}
	if view.Status != StatusExited || !view.Done {
		t.Errorf("view = status %q done %v, want exited and done", view.Status, view.Done)
	}
	if view.ExitCode == nil || *view.ExitCode != 7 {
		t.Errorf("exit code = %v, want 7", view.ExitCode)
	}
	if view.EndedAt == nil || *view.EndedAt != endedAt {
		t.Errorf("ended_at = %v, want %s", view.EndedAt, endedAt)
	}
}

func TestMaterializeStdioStatusMarksMissingSessionWithIncompleteArtifactsLost(t *testing.T) {
	service, row := setupModeTestService(t, jobmode.Stdio, StatusRunning)
	jobDir := filepath.Join(service.config.JobsDir(), row.JobID)
	if err := os.WriteFile(filepath.Join(jobDir, "runner-exit-code"), []byte("0\n"), 0600); err != nil {
		t.Fatal(err)
	}

	view, err := service.materializeStatusView(row, false, nil)
	if err != nil {
		t.Fatalf("materializeStatusView: %v", err)
	}
	if view.Status != StatusLost {
		t.Errorf("status = %q, want %q", view.Status, StatusLost)
	}
}

func setupModeTestService(t *testing.T, mode jobmode.Mode, status JobStatusName) (*Service, *JobRow) {
	t.Helper()
	stateDir := t.TempDir()
	config := mustDefaultConfig(t)
	config.StateDir = stateDir
	config.RuntimeDir = filepath.Join(stateDir, "runtime")
	if err := os.MkdirAll(config.JobsDir(), 0700); err != nil {
		t.Fatal(err)
	}
	db := setupTestDB(t, stateDir)
	t.Cleanup(func() { _ = db.Close() })
	service := NewService(config)
	service.db = db

	const jobID = "mode-test-job"
	jobDir := filepath.Join(config.JobsDir(), jobID)
	if err := os.MkdirAll(jobDir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(jobDir, "output.log"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	row := &JobRow{
		JobID:        jobID,
		ScriptPath:   "jobs/mode-test-job/script",
		OutputPath:   "jobs/mode-test-job/output.log",
		Mode:         mode,
		Cwd:          "/tmp",
		TerminalCols: 80,
		TerminalRows: 24,
		Status:       status,
		SessionName:  JobSessionName(jobID),
		PaneTarget:   JobPaneTarget(jobID),
		CreatedAt:    "2026-08-04T09:00:00Z",
		UpdatedAt:    "2026-08-04T09:00:00Z",
	}
	inserted, err := db.InsertJob(row)
	if err != nil || !inserted {
		t.Fatalf("InsertJob: inserted=%v err=%v", inserted, err)
	}
	persisted, err := db.GetJob(jobID)
	if err != nil {
		t.Fatalf("GetJob: %v", err)
	}
	return service, persisted
}

// installFakeTmux puts a tmux on PATH that reports no running server, so job
// cleanup runs without a real tmux.
func installFakeTmux(t *testing.T) {
	t.Helper()
	binDir := t.TempDir()
	script := `#!/bin/sh
for arg in "$@"; do
  if [ "$arg" = "list-sessions" ]; then
    echo "no server running" >&2
    exit 1
  fi
done
exit 0
`
	if err := os.WriteFile(filepath.Join(binDir, "tmux"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", binDir+":"+os.Getenv("PATH"))
}

// lockJobDir makes the job directory's entries undeletable until the test ends.
func lockJobDir(t *testing.T, jobDir string) {
	t.Helper()
	if os.Geteuid() == 0 {
		t.Skip("running as root: permission checks are bypassed")
	}
	if err := os.Chmod(jobDir, 0500); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Chmod(jobDir, 0700) })
}

func TestDeleteJobKeepsRowWhenJobDirRemovalFails(t *testing.T) {
	installFakeTmux(t)
	service, row := setupModeTestService(t, jobmode.Stdio, StatusExited)
	jobDir := filepath.Join(service.config.JobsDir(), row.JobID)
	lockJobDir(t, jobDir)

	_, err := service.DeleteJob(row.JobID, false, 0)
	var se *ServerError
	if !errors.As(err, &se) || se.Code != "job_cleanup_failed" {
		t.Fatalf("DeleteJob error = %v, want job_cleanup_failed", err)
	}
	if _, err := service.db.GetJob(row.JobID); err != nil {
		t.Fatalf("job row removed although its directory remains: %v", err)
	}

	if err := os.Chmod(jobDir, 0700); err != nil {
		t.Fatal(err)
	}
	resp, err := service.DeleteJob(row.JobID, false, 0)
	if err != nil || !resp.Deleted {
		t.Fatalf("retry DeleteJob = %+v, %v; want deleted", resp, err)
	}
	if _, err := os.Stat(jobDir); !os.IsNotExist(err) {
		t.Fatalf("job directory still present after delete: %v", err)
	}
	if _, err := service.db.GetJob(row.JobID); !errors.Is(err, ErrJobNotFound) {
		t.Fatalf("GetJob after delete error = %v, want ErrJobNotFound", err)
	}
}

func TestGCOnceKeepsRowWhenJobDirRemovalFails(t *testing.T) {
	installFakeTmux(t)
	service, row := setupModeTestService(t, jobmode.Stdio, StatusExited)
	service.config.GCFinishedJobRetention = -time.Hour
	jobDir := filepath.Join(service.config.JobsDir(), row.JobID)
	lockJobDir(t, jobDir)

	if err := service.GCOnce(); err != nil {
		t.Fatalf("GCOnce: %v", err)
	}
	if _, err := service.db.GetJob(row.JobID); err != nil {
		t.Fatalf("job row removed although its directory remains: %v", err)
	}

	if err := os.Chmod(jobDir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := service.GCOnce(); err != nil {
		t.Fatalf("GCOnce retry: %v", err)
	}
	if _, err := os.Stat(jobDir); !os.IsNotExist(err) {
		t.Fatalf("job directory still present after GC: %v", err)
	}
	if _, err := service.db.GetJob(row.JobID); !errors.Is(err, ErrJobNotFound) {
		t.Fatalf("GetJob after GC error = %v, want ErrJobNotFound", err)
	}
}
