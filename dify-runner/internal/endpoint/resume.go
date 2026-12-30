package endpoint

import (
	"context"
	"slices"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

// WithPauses binds only the configured Runtime host, never a caller-selected endpoint.
func (s *Server) WithPauses(client rt.PauseServiceClient, key string) {
	s.pauses, s.innerKey, s.claiming = client, key, make(map[string]bool)
}

// ResumeRun reserves capacity before consuming the pause. Once claimed, execution
// belongs to the runner even if the observer has already disconnected.
func (s *Server) ResumeRun(req *app.ResumeRunRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) error {
	if s.draining.Load() {
		return status.Error(codes.Unavailable, "runner is draining")
	}
	if s.pauses == nil || (req.PauseType != "scheduled_pause" && req.PauseType != "hitl_required") {
		return status.Error(codes.Unimplemented, "unsupported pause type")
	}
	invoke := &app.InvokeRequest{RunId: req.RunId, AppId: req.AppId, RevisionId: req.RevisionId, Generation: req.Generation, Actor: req.Actor, ExecutionMode: "resume", AllowPause: true}
	if !revisionKey(invoke).Valid() || req.RunId == "" || len(req.RunId) > 256 || req.Actor.GetUserId() == "" || req.PauseId == "" ||
		req.RunToken != "" || len(req.ResumePayloadJson) != 0 || len(req.Metadata) != 0 || (req.RuntimeEndpoint != "" && req.RuntimeEndpoint != s.executor.RuntimeEndpoint()) {
		return status.Error(codes.InvalidArgument, "invalid scheduling resume")
	}
	s.mu.Lock()
	if s.draining.Load() {
		s.mu.Unlock()
		return status.Error(codes.Unavailable, "runner is draining")
	}
	previous := s.runs[req.RunId]
	if s.claiming[req.RunId] || (previous != nil && (previous.appID != req.AppId || (previous.tenantID != "" && previous.tenantID != req.Actor.GetTenantId()) || previous.snapshot().Status != "PAUSED")) {
		s.mu.Unlock()
		return status.Error(codes.AlreadyExists, "run already admitted")
	}
	if s.active >= s.limit {
		s.mu.Unlock()
		return status.Error(codes.ResourceExhausted, "worker capacity exhausted")
	}
	s.claiming[req.RunId] = true
	s.active++
	s.inflight.Add(1)
	s.mu.Unlock()

	ctx, cancel := context.WithTimeout(context.Background(), s.timeout)
	claim := &rt.LoadResumeRequest{RunId: req.RunId, PauseId: req.PauseId, PauseType: req.PauseType, Identity: &rt.RunIdentity{
		Scope:     &rt.RuntimeScope{TenantId: req.Actor.TenantId, EnvironmentId: req.Actor.EnvironmentId, AppId: req.AppId, RevisionId: req.RevisionId, Generation: req.Generation},
		EndUserId: req.Actor.UserId, AttemptId: req.AttemptId,
	}}
	if s.RunnerID != "" || s.Endpoint != "" || s.Epoch != 0 {
		claim.Runner = &rt.RunnerOwner{RunnerId: s.RunnerID, Endpoint: s.Endpoint, RunnerEpoch: s.Epoch}
	}
	result, err := s.pauses.LoadResumeContext(metadata.AppendToOutgoingContext(ctx, "x-inner-api-key", s.innerKey), claim)
	claimedOnHost := err == nil && result.GetIdentity().GetAttemptId() != ""
	var data []byte
	if err == nil && (result.GetPauseId() != req.PauseId || result.GetRevisionId() != req.RevisionId ||
		result.GetGeneration() != req.Generation || result.GetLastSeq() == 0 || result.GetLastSeq() >= 1<<63 ||
		!proto.Equal(result.GetIdentity().GetScope(), claim.Identity.Scope) ||
		!proto.Equal(result.GetContext().GetAuthorizedScope(), claim.Identity.Scope) ||
		result.GetIdentity().GetEndUserId() != claim.Identity.EndUserId || result.GetIdentity().GetAttemptId() == "" ||
		result.GetIdentity().GetAttemptId() == req.AttemptId || result.GetContext().GetTaskId() == "" ||
		len(result.GetCheckpoint()) == 0 || len(result.GetRevisionBundle()) == 0 ||
		(result.GetForm() != nil) != (req.PauseType == "hitl_required")) {
		err = status.Error(codes.FailedPrecondition, "invalid resume context")
	}
	if err == nil {
		data, err = proto.Marshal(result)
	}
	if err != nil && claimedOnHost {
		s.settleHostRun(req.RunId, result.GetIdentity(), "", "FAILED", "invalid resume context")
	}
	s.mu.Lock()
	delete(s.claiming, req.RunId)
	if err != nil {
		s.active--
		s.notifySlotFreedLocked()
		s.inflight.Done()
		s.mu.Unlock()
		cancel()
		return status.Error(status.Code(err), "resume claim failed")
	}
	now := time.Now()
	r := &session{
		tenantID: req.Actor.GetTenantId(), appID: req.AppId, revisionID: req.RevisionId,
		identity: result.GetIdentity(), hostClaimed: true,
		startedAt: now, createdAt: now.Unix(),
		cancel: cancel, resume: data, resumed: true,
		changed: make(chan struct{}), done: make(chan struct{}),
		state: &app.RunStatusResponse{
			RunId: req.RunId, WorkflowId: req.RevisionId, TaskId: result.GetContext().GetTaskId(),
			ConversationId: result.Context.ConversationId, MessageId: result.Context.MessageId,
			AccumulatedAnswer: result.PreviousAnswer,
			LastSeq:           result.LastSeq, Status: "RUNNING", State: app.RunState_RUN_STATE_RUNNING,
		},
	}
	if i := slices.Index(s.completed, req.RunId); i >= 0 {
		s.completed = slices.Delete(s.completed, i, i+1)
	}
	s.runs[req.RunId] = r
	s.mu.Unlock()
	go s.execute(ctx, r, invoke)
	return r.stream(result.LastSeq, stream)
}
