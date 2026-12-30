// Package endpoint owns the runner's inbound gRPC boundary.
package endpoint

import (
	"context"
	"encoding/json"
	"sync"
	"sync/atomic"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"github.com/langgenius/dify/dify-runner/internal/revision"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type Executor interface {
	Run(context.Context, *app.InvokeRequest, []byte, func(string, []byte), func() error) ([]byte, error)
	Hosted() bool
	RuntimeEndpoint() string
	Healthy() bool
}

type Server struct {
	app.UnimplementedApplicationServiceServer
	RunnerID  string
	Endpoint  string
	Epoch     int64
	executor  Executor
	timeout   time.Duration
	limit     int
	maxQueue  int
	queueWait time.Duration
	draining  atomic.Bool
	mu        sync.Mutex
	active    int
	waiting   int
	slotFreed chan struct{}
	runs      map[string]*session
	completed []string
	inflight  sync.WaitGroup
	revisions *revision.Store
	warmups   chan struct{}
	pauses    rt.PauseServiceClient
	execState rt.ExecutionStateServiceClient
	innerKey  string
	claiming  map[string]bool
}

// Drain stops new admissions and marks HealthCheck as not serving while in-flight runs finish.
func (s *Server) Drain() {
	s.draining.Store(true)
	s.mu.Lock()
	s.notifySlotFreedLocked()
	s.mu.Unlock()
}

// Wait drains detached runs after admission stops.
func (s *Server) Wait() { s.inflight.Wait() }

func New(id string, epoch int64, executor Executor, limit int, timeout time.Duration) *Server {
	return &Server{
		RunnerID:  id,
		Epoch:     epoch,
		executor:  executor,
		limit:     limit,
		timeout:   timeout,
		slotFreed: make(chan struct{}),
		runs:      make(map[string]*session),
	}
}

// WithQueue configures bounded admission waiting when all workers are busy.
func (s *Server) WithQueue(maxQueue int, wait time.Duration) *Server {
	if maxQueue > 0 && wait > 0 {
		s.maxQueue = maxQueue
		s.queueWait = wait
	}
	return s
}

// WithExecutionState binds fallback host settlement for orphaned claimed attempts.
func (s *Server) WithExecutionState(client rt.ExecutionStateServiceClient, key string) *Server {
	s.execState = client
	if key != "" {
		s.innerKey = key
	}
	return s
}

func (s *Server) settleHostRun(runID string, identity *rt.RunIdentity, triggerDeliveryID, termStatus, errMsg string) {
	if s.execState == nil || identity == nil || runID == "" {
		return
	}
	settleCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if s.innerKey != "" {
		settleCtx = metadata.AppendToOutgoingContext(settleCtx, "x-inner-api-key", s.innerKey)
	}
	_, _ = s.execState.FinishRun(settleCtx, &rt.FinishRunRequest{
		RunId:             runID,
		Identity:          identity,
		TriggerDeliveryId: triggerDeliveryID,
		Status:            termStatus,
		Error:             errMsg,
	})
}

func (s *Server) notifySlotFreedLocked() {
	if s.slotFreed != nil {
		close(s.slotFreed)
		s.slotFreed = make(chan struct{})
	}
}

// WithRevisions is configured before registering the endpoint with gRPC.
func (s *Server) WithRevisions(store *revision.Store) *Server {
	if !s.executor.Hosted() {
		panic("published execution requires a host")
	}
	s.revisions = store
	s.warmups = make(chan struct{}, s.limit)
	return s
}

func (s *Server) Warmup(ctx context.Context, req *app.WarmupRequest) (*app.WarmupResponse, error) {
	if s.draining.Load() {
		return nil, status.Error(codes.Unavailable, "runner is draining")
	}
	if s.revisions == nil {
		return nil, status.Error(codes.Unimplemented, "warmup requires a configured runtime")
	}
	k := revision.Key{Tenant: req.TenantId, Environment: req.EnvironmentId, App: req.AppId, Revision: req.RevisionId, Generation: req.Generation}
	if !k.Valid() {
		return nil, status.Error(codes.InvalidArgument, "invalid revision selectors")
	}
	select {
	case s.warmups <- struct{}{}:
		defer func() { <-s.warmups }()
	default:
		return nil, status.Error(codes.ResourceExhausted, "warmup capacity exhausted")
	}
	if err := s.revisions.Warmup(ctx, k); err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, status.Error(codes.Unavailable, "revision warmup failed")
	}
	return &app.WarmupResponse{Ready: true}, nil
}

func (s *Server) HealthCheck(context.Context, *app.HealthCheckRequest) (*app.HealthCheckResponse, error) {
	return &app.HealthCheckResponse{
		RunnerId:    s.RunnerID,
		RunnerEpoch: s.Epoch,
		Serving:     !s.draining.Load() && s.executor != nil && s.executor.Healthy(),
	}, nil
}

func (s *Server) Describe(_ context.Context, req *app.DescribeRequest) (*app.ApplicationDescriptor, error) {
	descriptor := &app.ApplicationDescriptor{
		ProtocolVersion: "dify.application.v1", AppId: req.AppId, RevisionId: req.RevisionId, AppMode: "workflow",
		Capabilities:    []string{"inline_dsl", "start", "invoke", "invoke_stream", "attach_event_stream", "get_run_status", "stop", "typed_events"},
		SupportedEvents: []string{"workflow_started", "node_started", "node_finished", "node_failed", "workflow_finished", "workflow_failed", "workflow_stopped"},
	}
	if s.executor.Hosted() {
		descriptor.Capabilities = append(descriptor.Capabilities, "execution_state")
	}
	if s.pauses != nil {
		descriptor.Capabilities = append(descriptor.Capabilities, "scheduled_pause", "resume_run")
		descriptor.SupportedEvents = append(descriptor.SupportedEvents, "workflow_paused")
	}
	if s.revisions != nil {
		descriptor.Capabilities = append(descriptor.Capabilities, "revision_id", "warmup")
		descriptor.SupportedEvents = append(descriptor.SupportedEvents, "text_chunk")
	}
	return descriptor, nil
}

func revisionKey(req *app.InvokeRequest) revision.Key {
	key := revision.Key{Tenant: req.Actor.GetTenantId(), Environment: req.Actor.GetEnvironmentId(),
		App: req.AppId, Revision: req.RevisionId, Generation: req.Generation}
	if req.EvaluationTaskId != "" {
		key.EvaluationAccount = req.Actor.GetUserId()
	}
	if source := req.Actor.GetInvokeFrom(); source == "plugin" || source == "workflow-tool" || source == "pipeline" || source == "preview" || source == "free-node" {
		key.InternalSource = source
	}
	return key
}

func (s *Server) admit(req *app.InvokeRequest) (*session, error) {
	return s.admitContext(context.Background(), req)
}

func (s *Server) admitContext(waitCtx context.Context, req *app.InvokeRequest) (*session, error) {
	if s.draining.Load() {
		return nil, status.Error(codes.Unavailable, "runner is draining")
	}
	if req.PauseBeforeStart && (!req.AllowPause || s.pauses == nil || req.RevisionId == "") {
		return nil, status.Error(codes.InvalidArgument, "scheduling handoff requires a published pausable workflow")
	}
	if req.AppId == "" || req.RunId == "" || (req.RevisionId == "") == (len(req.InlineDsl) == 0) {
		return nil, status.Error(codes.InvalidArgument, "require app_id, run_id and exactly one of inline_dsl or revision_id")
	}
	if req.RevisionId != "" {
		if s.revisions == nil {
			return nil, status.Error(codes.Unimplemented, "revision service unavailable")
		}
		if !revisionKey(req).Valid() {
			return nil, status.Error(codes.InvalidArgument, "published or draft execution requires valid revision selectors")
		}
	}
	if len(req.RunId) > 256 || len(req.AppId) > 256 {
		return nil, status.Error(codes.InvalidArgument, "identifiers exceed 256 bytes")
	}
	if req.EvaluationTaskId != "" || req.CaptureAgentEvaluationTrace {
		if !s.executor.Hosted() || req.RevisionId == "" || req.ExecutionMode != "normal" ||
			req.Actor.GetInvokeFrom() != "service-api" || req.Actor.GetUserFrom() != "account" ||
			len(req.EvaluationTaskId) != 36 || req.TriggerDeliveryId != "" || req.AllowPause || req.PauseBeforeStart {
			return nil, status.Error(codes.InvalidArgument, "invalid evaluation scope")
		}
	}
	preview := req.Actor.GetInvokeFrom() == "preview" || req.Actor.GetInvokeFrom() == "free-node"
	if preview && (req.ExecutionMode != "single_step" || req.AllowPause || req.CallDepth != 0 || req.Actor.GetUserFrom() != "account") {
		return nil, status.Error(codes.InvalidArgument, "invalid isolated node invocation")
	}
	switch req.ExecutionMode {
	case "", "normal", "draft", "single_iteration", "single_loop":
	case "single_step":
		if !s.executor.Hosted() || req.RevisionId == "" || (!preview && req.Actor.GetInvokeFrom() != "debugger" && req.Actor.GetInvokeFrom() != "pipeline") ||
			req.TargetNodeId == "" || len(req.TargetNodeId) > 256 || req.RootNodeId != "" ||
			req.TriggerDeliveryId != "" || req.PauseBeforeStart {
			return nil, status.Error(codes.InvalidArgument, "single_step requires a hosted debugger revision and one target")
		}
	default:
		return nil, status.Error(codes.Unimplemented, "unsupported execution mode")
	}
	if req.RunToken != "" {
		return nil, status.Error(codes.InvalidArgument, "run_token is not supported")
	}
	if req.RuntimeEndpoint != "" && req.RuntimeEndpoint != s.executor.RuntimeEndpoint() {
		return nil, status.Error(codes.PermissionDenied, "unconfigured runtime endpoint")
	}
	internal := revisionKey(req).InternalSource
	if internal == "pipeline" && (req.AllowPause || req.CallDepth != 0 || req.ExecutionMode == "" || req.Actor.GetUserFrom() != "account") {
		return nil, status.Error(codes.InvalidArgument, "invalid pipeline invocation")
	}
	if internal != "" && (!s.executor.Hosted() || req.RevisionId == "" || (!preview && internal != "pipeline" && req.ExecutionMode != "normal") ||
		req.TriggerDeliveryId != "" || req.PauseBeforeStart || req.CallDepth < 0 || req.CallDepth > 32 ||
		(internal == "workflow-tool" && (req.AllowPause || req.CallDepth == 0))) {
		return nil, status.Error(codes.InvalidArgument, "invalid internal workflow invocation")
	}
	if (req.CallDepth != 0 && internal == "") || (req.TargetNodeId != "" && req.ExecutionMode != "single_step") ||
		(!s.executor.Hosted() && (len(req.Files) > 0 || len(req.FilesJson) > 0 || len(req.ConnectionContextJson) > 0 || req.TriggerDeliveryId != "" || req.ConversationId != "" || req.ParentMessageId != "" || req.Query != "")) {
		return nil, status.Error(codes.Unimplemented, "unsupported workflow execution options")
	}
	var inputs map[string]json.RawMessage
	if len(req.InputsJson) > 0 && (json.Unmarshal(req.InputsJson, &inputs) != nil || inputs == nil) {
		return nil, status.Error(codes.InvalidArgument, "inputs_json must be an object")
	}
	var deadline <-chan time.Time
	var timer *time.Timer
	defer func() {
		if timer != nil {
			timer.Stop()
		}
	}()
	s.mu.Lock()
	for {
		if s.draining.Load() {
			s.mu.Unlock()
			return nil, status.Error(codes.Unavailable, "runner is draining")
		}
		if s.runs[req.RunId] != nil || s.claiming[req.RunId] {
			s.mu.Unlock()
			return nil, status.Error(codes.AlreadyExists, "run already admitted")
		}
		if s.active < s.limit {
			break
		}
		if s.maxQueue <= 0 || s.waiting >= s.maxQueue {
			s.mu.Unlock()
			return nil, status.Error(codes.ResourceExhausted, "worker capacity exhausted")
		}
		if timer == nil {
			timer = time.NewTimer(s.queueWait)
			deadline = timer.C
		}
		s.waiting++
		ch := s.slotFreed
		s.mu.Unlock()
		var waitErr error
		select {
		case <-ch:
		case <-waitCtx.Done():
			waitErr = status.FromContextError(waitCtx.Err()).Err()
		case <-deadline:
			waitErr = status.Error(codes.ResourceExhausted, "worker capacity exhausted")
		}
		s.mu.Lock()
		s.waiting--
		if waitErr != nil {
			s.mu.Unlock()
			return nil, waitErr
		}
	}
	// Admission transfers ownership to the runner, independent of the RPC.
	ctx, cancel := context.WithTimeout(context.Background(), s.timeout)
	now := time.Now()
	var identity *rt.RunIdentity
	if s.executor.Hosted() && req.Actor != nil {
		identity = &rt.RunIdentity{
			Scope: &rt.RuntimeScope{
				TenantId:      req.Actor.GetTenantId(),
				EnvironmentId: req.Actor.GetEnvironmentId(),
				AppId:         req.AppId,
				RevisionId:    req.RevisionId,
				Generation:    req.Generation,
			},
			EndUserId:                   req.Actor.GetUserId(),
			EvaluationTaskId:            req.EvaluationTaskId,
			CaptureAgentEvaluationTrace: req.CaptureAgentEvaluationTrace,
		}
		if internal != "" {
			identity.InternalSource = internal
			identity.InternalActorRole = req.Actor.GetUserFrom()
		}
	}
	r := &session{
		tenantID: req.Actor.GetTenantId(), appID: req.AppId, revisionID: req.RevisionId,
		identity: identity, startedAt: now, createdAt: now.Unix(),
		cancel: cancel, changed: make(chan struct{}), done: make(chan struct{}),
		state: &app.RunStatusResponse{RunId: req.RunId, TaskId: req.RunId, WorkflowId: req.RevisionId, Status: "RUNNING", State: app.RunState_RUN_STATE_RUNNING},
	}
	if s.executor.Hosted() {
		r.state.TaskId = req.EvaluationTaskId
	}
	s.runs[req.RunId] = r
	s.active++
	s.inflight.Add(1)
	s.mu.Unlock()
	go s.execute(ctx, r, req)
	return r, nil
}

func (s *Server) execute(ctx context.Context, r *session, req *app.InvokeRequest) {
	defer s.inflight.Done()
	defer r.cancel()
	outputs, err := s.run(ctx, r, req)
	r.seal(ctx)
	if termStatus, errMsg, needSettle := r.unsettledOutcome(err); needSettle {
		s.settleHostRun(req.RunId, r.identity, req.TriggerDeliveryId, termStatus, errMsg)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	r.finish(outputs, err)
	s.active--
	s.notifySlotFreedLocked()
	s.completed = append(s.completed, req.RunId)
	if len(s.completed) > 32 {
		delete(s.runs, s.completed[0])
		s.completed = s.completed[1:]
	}
}

func (s *Server) run(ctx context.Context, r *session, req *app.InvokeRequest) ([]byte, error) {
	var bundle []byte
	if r.resume != nil {
		bundle = r.resume
		r.resume = nil
	} else if req.RevisionId != "" {
		var err error
		switch req.ExecutionMode {
		case "draft", "single_iteration", "single_loop", "single_step":
			bundle, err = s.revisions.DraftBundle(ctx, revisionKey(req))
		default:
			bundle, err = s.revisions.Bundle(ctx, revisionKey(req))
		}
		if err != nil {
			return nil, err
		}
	}
	return s.executor.Run(ctx, req, bundle, r.emit, func() error { return r.seal(ctx) })
}

func (s *Server) lookup(id, appID, tenantID string) (*session, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	r := s.runs[id]
	if r == nil || r.appID != appID || r.tenantID != tenantID {
		return nil, status.Error(codes.NotFound, "unknown run")
	}
	return r, nil
}

func (s *Server) Start(ctx context.Context, req *app.InvokeRequest) (*app.StartResponse, error) {
	if _, err := s.admitContext(ctx, req); err != nil {
		return nil, err
	}
	return &app.StartResponse{RunId: req.RunId, Accepted: true, RunnerEpoch: s.Epoch}, nil
}

func (s *Server) Invoke(ctx context.Context, req *app.InvokeRequest) (*app.InvokeResponse, error) {
	r, err := s.admitContext(ctx, req)
	if err != nil {
		return nil, err
	}
	select {
	case <-ctx.Done():
		return nil, ctx.Err()
	case <-r.done:
		return r.invokeResponse(), nil
	}
}

func (s *Server) InvokeStream(req *app.InvokeRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) error {
	r, err := s.admitContext(stream.Context(), req)
	if err != nil {
		return err
	}
	return r.stream(0, stream)
}

func (s *Server) AttachEventStream(req *app.AttachStreamRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) error {
	if s.executor.Hosted() && req.AppId == "" {
		return status.Error(codes.InvalidArgument, "app_id is required")
	}
	s.mu.Lock()
	r := s.runs[req.RunId]
	s.mu.Unlock()
	if r == nil || (req.AppId != "" && r.appID != req.AppId) || r.tenantID != req.TenantId {
		return status.Error(codes.NotFound, "unknown run")
	}
	if req.IncludeStateSnapshot || req.ContinueOnPause {
		return status.Error(codes.Unimplemented, "only cursor replay is supported")
	}
	return r.stream(req.AfterSeq, stream)
}

func (s *Server) GetRunStatus(_ context.Context, req *app.GetRunStatusRequest) (*app.RunStatusResponse, error) {
	r, err := s.lookup(req.RunId, req.AppId, req.TenantId)
	if err != nil {
		return nil, err
	}
	return r.snapshot(), nil
}

func (s *Server) Stop(ctx context.Context, req *app.StopRequest) (*app.StopResponse, error) {
	if req.ExpectedRunnerEpoch != s.Epoch {
		return nil, status.Error(codes.FailedPrecondition, "runner epoch mismatch")
	}
	r, err := s.lookup(req.RunId, req.AppId, req.TenantId)
	if err != nil {
		return nil, err
	}
	r.mu.Lock()
	if r.state.Status == "PAUSED" {
		pauseID, identity := r.pauseID, r.identity
		r.mu.Unlock()
		// Never hold the event-stream mutex across host I/O. The host fences
		// cancellation by both pause and attempt, including concurrent resumes.
		if s.pauses != nil && identity != nil && pauseID != "" {
			call, cancel := context.WithTimeout(ctx, 5*time.Second)
			defer cancel()
			_, err := s.pauses.CancelPause(metadata.AppendToOutgoingContext(call, "x-inner-api-key", s.innerKey),
				&rt.CancelPauseRequest{RunId: req.RunId, PauseId: pauseID, Identity: identity})
			if err != nil {
				return nil, err
			}
		}
		r.mu.Lock()
		defer r.mu.Unlock()
		if r.state.Status != "PAUSED" || r.pauseID != pauseID {
			return &app.StopResponse{}, nil
		}
		r.state.Status = "STOPPED"
		r.state.State = app.RunState_RUN_STATE_STOPPED
		r.state.PauseReasons = nil
		r.state.PausedNodes = nil
		return &app.StopResponse{Accepted: true}, nil
	}
	defer r.mu.Unlock()
	if r.state.Status != "RUNNING" || r.sealed {
		return &app.StopResponse{}, nil
	}
	r.state.Status = "STOPPING"
	r.state.State = app.RunState_RUN_STATE_STOPPING
	r.cancel()
	return &app.StopResponse{Accepted: true}, nil
}
