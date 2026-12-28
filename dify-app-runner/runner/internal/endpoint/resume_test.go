package endpoint

import (
	"context"
	"slices"
	"strings"
	"testing"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/worker"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

type eventStream struct {
	grpc.ServerStream
	ctx    context.Context
	events []*app.ApplicationEvent
}

func (s *eventStream) Context() context.Context { return s.ctx }
func (s *eventStream) Send(e *app.ApplicationEvent) error {
	s.events = append(s.events, e)
	return nil
}

func resumeRequest() *app.ResumeRunRequest {
	return &app.ResumeRunRequest{
		AppId: "app", RunId: "run", RevisionId: "rev", PauseId: "pause", PauseType: "hitl_required",
		Actor: &app.ActorContext{TenantId: "tenant", EnvironmentId: "env", UserId: "user"},
	}
}

func TestResumeAdmissionAndReplay(t *testing.T) {
	server, err := New(nil, 1, "key", "runtime", nil)
	if err != nil {
		t.Fatal(err)
	}
	defer server.Stop()
	s := server.service
	req := resumeRequest()
	stream := &eventStream{ctx: t.Context()}
	previous := newSession("app", "run")
	previous.finish(&app.InvokeResponse{State: app.RunState_RUN_STATE_PAUSED, Status: "PAUSED"},
		&app.ApplicationEvent{Event: &app.ApplicationEvent_WorkflowPaused{WorkflowPaused: &app.WorkflowPaused{}}})
	s.sessions["run"] = previous
	s.completed = []string{"run"}
	other := resumeRequest()
	other.AppId = "other"
	if err := s.ResumeRun(other, stream); status.Code(err) != codes.AlreadyExists {
		t.Fatal(err)
	}
	s.invokeWorker = func(_ context.Context, job worker.Job) (*app.InvokeResponse, error) {
		var decoded app.ResumeRunRequest
		if job.Bundle != "" || job.Frame[1] != 3 || proto.Unmarshal(job.Frame[6:], &decoded) != nil || !proto.Equal(&decoded, req) {
			t.Error("wrong resume dispatch")
		}
		if r, err := s.lookup("app", "run"); err != nil || r != previous {
			t.Error("paused record hidden before admission", err)
		}
		if err := s.ResumeRun(req, stream); status.Code(err) != codes.AlreadyExists {
			t.Error("duplicate claim", err)
		}
		other.RunId = "other"
		if err := s.ResumeRun(other, stream); status.Code(err) != codes.ResourceExhausted {
			t.Error("claim did not reserve capacity", err)
		}
		return nil, status.Error(codes.FailedPrecondition, "claim rejected")
	}
	if err := s.ResumeRun(req, stream); status.Code(err) != codes.FailedPrecondition {
		t.Fatal(err)
	}
	s.inflight.Wait()
	if s.active != 0 || len(s.pending) != 0 || s.sessions["run"] != previous || !slices.Equal(s.completed, []string{"run"}) {
		t.Fatal("rejection corrupted retained run or leaked reservation")
	}
	s.invokeWorker = func(_ context.Context, job worker.Job) (*app.InvokeResponse, error) {
		job.Accept(&app.RunStatusResponse{RunId: "run", TaskId: "task", LastSeq: 41})
		if err := s.ResumeRun(req, stream); status.Code(err) != codes.AlreadyExists {
			t.Error("active run accepted", err)
		}
		job.Emit(&app.ApplicationEvent{EventType: "human_input_form_filled"})
		if next, ok := job.Commit(); !ok || next != 43 {
			t.Error(next, ok)
		}
		job.Emit(&app.ApplicationEvent{EventType: "workflow_paused", Event: &app.ApplicationEvent_WorkflowPaused{
			WorkflowPaused: &app.WorkflowPaused{PauseId: proto.String("new"), PausedNodes: []string{"node"}},
		}})
		r, err := s.lookup("app", "run")
		if err != nil || r == previous || r.status().LastSeq != 42 || r.stop(context.Canceled, "late") {
			t.Error("premature terminal publication or late stop", err)
		}
		return &app.InvokeResponse{State: app.RunState_RUN_STATE_PAUSED, Status: "PAUSED", PausedNodes: []string{"node"},
			PauseReasons: []*app.PauseReason{{PauseType: "hitl_required"}}}, nil
	}
	if err := s.ResumeRun(req, stream); err != nil {
		t.Fatal(err)
	}
	s.inflight.Wait()
	if len(stream.events) != 2 || stream.events[0].Seq != 42 || stream.events[1].Seq != 43 ||
		stream.events[1].TaskId != "task" || stream.events[1].GetWorkflowPaused().GetPauseId() != "new" {
		t.Fatal(stream.events)
	}
	state := s.sessions["run"].status()
	if state.Status != "PAUSED" || state.LastSeq != 43 || len(state.PauseReasons) != 1 || state.PauseReasons[0].PauseType != "hitl_required" ||
		!slices.Equal(state.ActiveNodeIds, []string{"node"}) || !slices.Equal(s.completed, []string{"run"}) || s.active != 0 {
		t.Fatal(state, s.completed, s.active)
	}
}

func TestResumeValidation(t *testing.T) {
	s := &service{runtimeEndpoint: "runtime"}
	stream := &eventStream{ctx: t.Context()}
	for _, invalid := range []func(*app.ResumeRunRequest){
		func(r *app.ResumeRunRequest) { r.AppId = "" },
		func(r *app.ResumeRunRequest) { r.RunId = strings.Repeat("x", 257) },
		func(r *app.ResumeRunRequest) { r.RevisionId = " " },
		func(r *app.ResumeRunRequest) { r.PauseId = "" },
		func(r *app.ResumeRunRequest) { r.Actor = nil },
		func(r *app.ResumeRunRequest) { r.Actor.UserId = "" },
		func(r *app.ResumeRunRequest) { r.Actor.TenantId = "" },
		func(r *app.ResumeRunRequest) { r.Actor.EnvironmentId = "" },
		func(r *app.ResumeRunRequest) { r.Generation = -1 },
		func(r *app.ResumeRunRequest) { r.RunToken = "token" },
		func(r *app.ResumeRunRequest) { r.ResumePayloadJson = []byte("{}") },
		func(r *app.ResumeRunRequest) { r.Metadata = map[string]string{"k": "v"} },
	} {
		req := resumeRequest()
		invalid(req)
		if err := s.ResumeRun(req, stream); status.Code(err) != codes.InvalidArgument {
			t.Error(req, err)
		}
	}
	req := resumeRequest()
	req.PauseType = "scheduled_pause"
	req.RuntimeEndpoint = "other"
	if err := s.ResumeRun(req, stream); status.Code(err) != codes.PermissionDenied {
		t.Fatal(err)
	}
	req.RuntimeEndpoint, req.PauseType = "runtime", "unknown"
	if err := s.ResumeRun(req, stream); status.Code(err) != codes.Unimplemented {
		t.Fatal(err)
	}
}

func TestStopAndTimeoutPreventCommit(t *testing.T) {
	for _, cause := range []error{context.Canceled, context.DeadlineExceeded} {
		r := newSession("app", "run")
		if !r.stop(cause, "stop") {
			t.Fatal(cause)
		}
		if next, ok := r.commit(); ok || next != 0 || context.Cause(r.ctx) != cause {
			t.Fatal(next, ok, cause)
		}
	}
}
