package endpoint

import (
	"context"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type invalidClaim struct {
	rt.PauseServiceClient
	calls int
	last  *rt.LoadResumeRequest
}

func (c *invalidClaim) LoadResumeContext(_ context.Context, req *rt.LoadResumeRequest, _ ...grpc.CallOption) (*rt.ResumeContext, error) {
	c.calls++
	c.last = req
	return &rt.ResumeContext{
		PauseId: "unrelated",
		Identity: &rt.RunIdentity{
			Scope:     req.GetIdentity().GetScope(),
			EndUserId: req.GetIdentity().GetEndUserId(),
			AttemptId: "claimed-attempt-1",
		},
	}, nil
}

type failingResumeExecutor struct{}

func (failingResumeExecutor) Hosted() bool            { return true }
func (failingResumeExecutor) RuntimeEndpoint() string { return "127.0.0.1:50052" }
func (failingResumeExecutor) Healthy() bool           { return true }
func (failingResumeExecutor) Run(_ context.Context, _ *app.InvokeRequest, _ []byte, _ func(string, []byte), _ func() error) ([]byte, error) {
	return nil, status.Error(codes.Unavailable, "worker pool unavailable")
}

type validClaim struct {
	rt.PauseServiceClient
}

func (validClaim) LoadResumeContext(_ context.Context, req *rt.LoadResumeRequest, _ ...grpc.CallOption) (*rt.ResumeContext, error) {
	return &rt.ResumeContext{
		PauseId:        req.PauseId,
		RevisionId:     req.Identity.Scope.RevisionId,
		Generation:     req.Identity.Scope.Generation,
		LastSeq:        5,
		Checkpoint:     []byte(`{"v":1}`),
		RevisionBundle: []byte("bundle"),
		Identity: &rt.RunIdentity{
			Scope:     req.Identity.Scope,
			EndUserId: req.Identity.EndUserId,
			AttemptId: "claimed-attempt-2",
		},
		Context: &rt.StartRunContext{
			TaskId:          "task-1",
			AuthorizedScope: req.Identity.Scope,
		},
		Form: &rt.FormOutcome{NodeId: "hitl-1", ExecutionId: "exec-1"},
	}, nil
}

type recordingExecState struct {
	rt.ExecutionStateServiceClient
	finished []*rt.FinishRunRequest
}

func (r *recordingExecState) FinishRun(_ context.Context, req *rt.FinishRunRequest, _ ...grpc.CallOption) (*rt.FinishRunResponse, error) {
	r.finished = append(r.finished, req)
	return &rt.FinishRunResponse{}, nil
}

func TestResumeReservesBeforeClaim(t *testing.T) {
	b := blocked{make(chan struct{})}
	s := New("replica-2", 42, b, 1, time.Second)
	s.Endpoint = "127.0.0.1:50052"
	client := &invalidClaim{}
	execState := &recordingExecState{}
	s.WithPauses(client, "key")
	s.WithExecutionState(execState, "key")
	req := &app.ResumeRunRequest{RunId: "paused", AppId: "app", RevisionId: "rev", PauseId: "pause", PauseType: "hitl_required",
		Actor: &app.ActorContext{TenantId: "tenant", EnvironmentId: "default", UserId: "user"}}
	if _, err := s.admit(request("busy")); err != nil {
		t.Fatal(err)
	}
	if err := s.ResumeRun(req, nil); status.Code(err) != codes.ResourceExhausted || client.calls != 0 {
		t.Fatal(err, client.calls)
	}
	close(b.release)
	s.Wait()
	req.ResumePayloadJson = []byte(`{"action":"approve"}`)
	if err := s.ResumeRun(req, nil); status.Code(err) != codes.InvalidArgument || client.calls != 0 {
		t.Fatal(err, client.calls)
	}
	req.ResumePayloadJson = nil
	if err := s.ResumeRun(req, nil); status.Code(err) != codes.FailedPrecondition || client.calls != 1 {
		t.Fatal(err, client.calls)
	}
	if client.last.GetRunner().GetRunnerId() != "replica-2" || client.last.GetRunner().GetEndpoint() != "127.0.0.1:50052" || client.last.GetRunner().GetRunnerEpoch() != 42 {
		t.Fatal("missing runner ownership on LoadResumeContext:", client.last.GetRunner())
	}
	if len(execState.finished) != 1 || execState.finished[0].GetStatus() != "FAILED" || execState.finished[0].GetIdentity().GetAttemptId() != "claimed-attempt-1" {
		t.Fatalf("expected post-claim validation error to settle claimed attempt FAILED, got %+v", execState.finished)
	}
	s.Wait()
	if s.active != 0 || len(s.claiming) != 0 || s.runs[s.sessionKey(req.Actor.GetTenantId(), req.AppId, req.RunId)] != nil {
		t.Fatal("invalid claim retained admission")
	}
}

type fakeExecState struct {
	rt.ExecutionStateServiceClient
	finished []*rt.FinishRunRequest
}

func (f *fakeExecState) FinishRun(_ context.Context, req *rt.FinishRunRequest, _ ...grpc.CallOption) (*rt.FinishRunResponse, error) {
	f.finished = append(f.finished, req)
	return &rt.FinishRunResponse{}, nil
}

type claimedThenInvalid struct {
	rt.PauseServiceClient
	valid bool
}

func (c *claimedThenInvalid) LoadResumeContext(_ context.Context, req *rt.LoadResumeRequest, _ ...grpc.CallOption) (*rt.ResumeContext, error) {
	ident := &rt.RunIdentity{
		Scope:     req.GetIdentity().GetScope(),
		EndUserId: req.GetIdentity().GetEndUserId(),
		AttemptId: "attempt-2",
	}
	if !c.valid {
		return &rt.ResumeContext{
			PauseId:  "wrong-pause",
			Identity: ident,
		}, nil
	}
	return &rt.ResumeContext{
		PauseId:        req.GetPauseId(),
		RevisionId:     req.GetIdentity().GetScope().GetRevisionId(),
		Generation:     req.GetIdentity().GetScope().GetGeneration(),
		LastSeq:        5,
		Checkpoint:     []byte("{}"),
		RevisionBundle: []byte("bundle"),
		Identity:       ident,
		Context: &rt.StartRunContext{
			TaskId:          "attempt-2",
			AuthorizedScope: req.GetIdentity().GetScope(),
		},
	}, nil
}

type failingExecutor struct{}

func (failingExecutor) Hosted() bool            { return true }
func (failingExecutor) RuntimeEndpoint() string { return "127.0.0.1:50052" }
func (failingExecutor) Healthy() bool           { return true }
func (failingExecutor) Run(context.Context, *app.InvokeRequest, []byte, func(string, []byte), func() error) ([]byte, error) {
	return nil, status.Error(codes.Unavailable, "worker pool unavailable")
}

func TestResumePostClaimFailureSettlesHostRun(t *testing.T) {
	stateClient := &fakeExecState{}
	s := New("replica-1", 7, failingExecutor{}, 1, time.Second)
	pauses := &claimedThenInvalid{valid: false}
	s.WithPauses(pauses, "key")
	s.WithExecutionState(stateClient, "key")

	req := &app.ResumeRunRequest{
		RunId: "run-1", AppId: "app", RevisionId: "rev", Generation: 1,
		PauseId: "pause-1", PauseType: "scheduled_pause", AttemptId: "attempt-1",
		Actor: &app.ActorContext{TenantId: "tenant", EnvironmentId: "default", UserId: "user"},
	}
	// 1. Post-claim validation error immediately settles the claimed attempt on the host.
	if err := s.ResumeRun(req, nil); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("expected FailedPrecondition, got %v", err)
	}
	if len(stateClient.finished) != 1 || stateClient.finished[0].GetStatus() != "FAILED" || stateClient.finished[0].GetIdentity().GetAttemptId() != "attempt-2" {
		t.Fatalf("expected fenced FinishRun(FAILED) after validation error, got %+v", stateClient.finished)
	}

	// 2. Worker execution failure (e.g. socket dial failure) after valid claim also settles on the host.
	pauses.valid = true
	obs := &observer{ctx: context.Background()}
	if err := s.ResumeRun(req, obs); err != nil {
		t.Fatalf("expected ResumeRun stream to deliver failure event cleanly, got %v", err)
	}
	s.Wait()
	if len(stateClient.finished) != 2 || stateClient.finished[1].GetStatus() != "FAILED" || stateClient.finished[1].GetIdentity().GetAttemptId() != "attempt-2" {
		t.Fatalf("expected fenced FinishRun(FAILED) after worker dial error, got %+v", stateClient.finished)
	}
}

func TestResumePostClaimWorkerFailureSettlesRun(t *testing.T) {
	s := New("replica-1", 7, failingResumeExecutor{}, 1, time.Second)
	execState := &recordingExecState{}
	s.WithPauses(validClaim{}, "key")
	s.WithExecutionState(execState, "key")
	req := &app.ResumeRunRequest{
		RunId: "paused-2", AppId: "app", RevisionId: "rev", Generation: 1,
		PauseId: "pause-2", PauseType: "hitl_required",
		Actor: &app.ActorContext{TenantId: "tenant", EnvironmentId: "default", UserId: "user"},
	}
	obs := &observer{ctx: context.Background()}
	if err := s.ResumeRun(req, obs); err != nil {
		t.Fatal(err)
	}
	s.Wait()
	if len(execState.finished) != 1 || execState.finished[0].GetRunId() != "paused-2" ||
		execState.finished[0].GetStatus() != "FAILED" ||
		execState.finished[0].GetIdentity().GetAttemptId() != "claimed-attempt-2" {
		t.Fatalf("expected worker dial failure after LoadResumeContext to settle FAILED, got %+v", execState.finished)
	}
}
