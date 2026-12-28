package endpoint

import (
	"context"
	"net"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/worker"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

func testClient(t *testing.T, key string) app.ApplicationServiceClient {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	server, err := New(&worker.Pool{}, 1, key, "", nil)
	if err != nil {
		t.Fatal(err)
	}
	go func() {
		if err := server.Serve(listener); err != nil {
			t.Errorf("serve application: %v", err)
		}
	}()
	t.Cleanup(server.Stop)
	conn, err := grpc.NewClient(listener.Addr().String(), grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	return app.NewApplicationServiceClient(conn)
}

func TestEmptyKeyDenied(t *testing.T) {
	if _, err := New(&worker.Pool{}, 1, "", "", nil); err == nil {
		t.Fatal("empty key accepted")
	}
}

func TestRPCAdmission(t *testing.T) {
	client := testClient(t, "secret")
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	for _, keys := range [][]string{nil, {"wrong"}, {"secret", "secret"}} {
		invalid := metadata.NewOutgoingContext(ctx, metadata.MD{"x-inner-api-key": keys})
		if _, err := client.HealthCheck(invalid, &app.HealthCheckRequest{}); status.Code(err) != codes.Unauthenticated {
			t.Errorf("health: %v", err)
		}
		stream, err := client.InvokeStream(invalid, &app.InvokeRequest{})
		if err == nil {
			_, err = stream.Recv()
		}
		if status.Code(err) != codes.Unauthenticated {
			t.Errorf("stream: %v", err)
		}
	}
	auth := metadata.AppendToOutgoingContext(ctx, "x-inner-api-key", "secret")
	if _, err := client.Warmup(auth, &app.WarmupRequest{}); status.Code(err) != codes.Unimplemented {
		t.Errorf("warmup: %v", err)
	}
	req := &app.InvokeRequest{AppId: "demo", RunId: "run", RevisionId: "rev", InlineDsl: []byte("graph")}
	if _, err := client.Invoke(auth, req); status.Code(err) != codes.InvalidArgument {
		t.Errorf("ambiguous source: %v", err)
	}
	req.InlineDsl = nil
	if _, err := client.Invoke(auth, req); status.Code(err) != codes.Unimplemented {
		t.Errorf("revision: %v", err)
	}
	req.RevisionId = ""
	req.InlineDsl = make([]byte, 4<<20)
	if _, err := client.Invoke(auth, req); status.Code(err) != codes.InvalidArgument {
		t.Errorf("oversized request: %v", err)
	}
}

func TestStopChecksEpochAndIsIdempotent(t *testing.T) {
	ctx := t.Context()
	r := newSession("app", "run")
	s := &service{runnerEpoch: 42, sessions: map[string]*RunSession{"run": r}}
	stop := &app.StopRequest{AppId: "app", RunId: "run", ExpectedRunnerEpoch: 43}
	if _, err := s.Stop(ctx, stop); status.Code(err) != codes.FailedPrecondition {
		t.Fatal(err)
	}
	query := &app.GetRunStatusRequest{AppId: "app", RunId: "run"}
	if state, err := s.GetRunStatus(ctx, query); err != nil || state.Status != "RUNNING" {
		t.Fatal(state, err)
	}
	stop.ExpectedRunnerEpoch = s.runnerEpoch
	for range 2 {
		if response, err := s.Stop(ctx, stop); err != nil || !response.Accepted {
			t.Fatal(response, err)
		}
	}
	if state, err := s.GetRunStatus(ctx, query); err != nil || state.Status != "STOPPING" {
		t.Fatal(state, err)
	}
	finished := &app.WorkflowFinished{OutputsJson: []byte(`{"file":"private"}`), FilesJson: []byte(`["private"]`)}
	r.finish(&app.InvokeResponse{State: app.RunState_RUN_STATE_SUCCEEDED, Status: "SUCCEEDED", OutputsJson: finished.OutputsJson},
		&app.ApplicationEvent{Event: &app.ApplicationEvent_WorkflowFinished{WorkflowFinished: finished}})
	if len(finished.OutputsJson) != 0 || string(finished.FilesJson) != "[]" {
		t.Fatal("stopped run retained outputs or files", finished)
	}
	if finished.GetStatus() != "stopped" || finished.GetError() == "" || finished.GetError() != r.result.Error {
		t.Fatal(finished, r.result)
	}
	if response, err := s.Stop(ctx, stop); err != nil || !response.Accepted {
		t.Fatal(response, err)
	}
}

func TestDrainRejectsStart(t *testing.T) {
	server, err := New(nil, 1, "secret", "", nil)
	if err != nil {
		t.Fatal(err)
	}
	server.Drain(t.Context())
	if health, err := server.service.HealthCheck(t.Context(), &app.HealthCheckRequest{}); err != nil || health.Serving {
		t.Fatal(health, err)
	}
	req := &app.InvokeRequest{AppId: "app", RunId: "run", InlineDsl: []byte("graph")}
	if _, err := server.service.Start(t.Context(), req); status.Code(err) != codes.Unavailable {
		t.Fatal(err)
	}
}
