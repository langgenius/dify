// Package endpoint owns the runner's inbound gRPC boundary.
package endpoint

import (
	"context"
	"encoding/json"
	"log"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"github.com/langgenius/dify/dify-runner/internal/audit"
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

type runKey struct{ tenantID, appID, runID string }

func (s *Server) sessionKey(tenantID, appID, runID string) runKey {
	// Local inline clients can replay by run ID alone.
	if !s.executor.Hosted() {
		appID = ""
	}
	return runKey{tenantID, appID, runID}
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
	runs      map[runKey]*session
	completed []runKey
	paused    []runKey
	inflight  sync.WaitGroup
	revisions *revision.Store
	warmups   chan struct{}
	pauses      rt.PauseServiceClient
	execState   rt.ExecutionStateServiceClient
	shared      bool
	asyncFinish bool
	settleSlots chan struct{}
	innerKey    string
	claiming    map[runKey]bool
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
		runs:      make(map[runKey]*session),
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

func (s *Server) WithSharedState() {
	s.shared = true
	// The SQL admission/claim transaction is the only run registry.
	s.runs, s.claiming = nil, nil
}

// WithAsyncFinish decouples FinishRun (and terminal replay publication) from
// the worker slot and client response. Pending settlements are bounded and
// drained by Wait().
func (s *Server) WithAsyncFinish(enabled bool) *Server {
	s.asyncFinish = enabled
	if enabled && s.settleSlots == nil {
		s.settleSlots = make(chan struct{}, max(s.limit*4, 32))
	}
	return s
}

func validRunToken(token string) bool {
	if len(token) > 8192 {
		return false
	}
	return strings.IndexFunc(token, func(r rune) bool { return r < 33 || r > 126 }) < 0
}

func (s *Server) hostRunContext(ctx context.Context, runToken string) context.Context {
	pairs := make([]string, 0, 4)
	if s.innerKey != "" {
		pairs = append(pairs, "x-inner-api-key", s.innerKey)
	}
	if runToken != "" {
		pairs = append(pairs, "authorization", "Bearer "+runToken)
	}
	if len(pairs) == 0 {
		return ctx
	}
	return metadata.AppendToOutgoingContext(ctx, pairs...)
}

func (s *Server) settleHostRun(runID string, identity *rt.RunIdentity, runToken, triggerDeliveryID, termStatus, errMsg string) {
	if s.execState == nil || identity == nil || runID == "" {
		return
	}
	s.finishHostRun(&rt.FinishRunRequest{
		RunId:             runID,
		Identity:          identity,
		TriggerDeliveryId: triggerDeliveryID,
		Status:            termStatus,
		Error:             errMsg,
	}, runToken)
}

func (s *Server) finishHostRun(req *rt.FinishRunRequest, runToken string) {
	if s.execState == nil || req == nil {
		return
	}
	backoffs := [...]time.Duration{100 * time.Millisecond, 500 * time.Millisecond}
	var err error
	for attempt := range len(backoffs) + 1 {
		settleCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		settleCtx = s.hostRunContext(settleCtx, runToken)
		_, err = s.execState.FinishRun(settleCtx, req)
		cancel()
		if err == nil {
			return
		}
		switch status.Code(err) {
		case codes.InvalidArgument, codes.PermissionDenied, codes.Unauthenticated, codes.FailedPrecondition, codes.AlreadyExists, codes.NotFound:
			log.Printf("async FinishRun rejected run=%s code=%v", req.GetRunId(), status.Code(err))
			return
		}
		if attempt < len(backoffs) {
			time.Sleep(backoffs[attempt])
		}
	}
	log.Printf("async FinishRun failed run=%s code=%v", req.GetRunId(), status.Code(err))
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

func (s *Server) admitContext(waitCtx context.Context, req *app.InvokeRequest) (_ *session, err error) {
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
	if req.RunToken != "" && !validRunToken(req.RunToken) {
		return nil, status.Error(codes.InvalidArgument, "invalid run_token")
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
	key := s.sessionKey(req.Actor.GetTenantId(), req.AppId, req.RunId)
	queue := audit.Begin(waitCtx, "runner", "admission_queue", req.RunId, nil)
	if queue != nil {
		queue.Queue = new(float64)
	}
	defer func() { queue.End(err) }()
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
		if !s.shared && (s.runs[key] != nil || s.claiming[key]) {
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
		started := time.Now()
		select {
		case <-ch:
		case <-waitCtx.Done():
			waitErr = status.FromContextError(waitCtx.Err()).Err()
		case <-deadline:
			waitErr = status.Error(codes.ResourceExhausted, "worker capacity exhausted")
		}
		if queue != nil {
			*queue.Queue += audit.MS(time.Since(started))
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
		runToken: req.RunToken,
		identity: identity, startedAt: now, createdAt: now.Unix(),
		cancel: cancel, changed: make(chan struct{}), done: make(chan struct{}),
		state: &app.RunStatusResponse{RunId: req.RunId, TaskId: req.RunId, WorkflowId: req.RevisionId, Status: "RUNNING", State: app.RunState_RUN_STATE_RUNNING},
	}
	if s.executor.Hosted() {
		r.state.TaskId = req.EvaluationTaskId
		r.admitted = make(chan struct{})
	}
	if s.shared {
		r.published = make(chan struct{})
	} else {
		s.runs[key] = r
	}
	s.active++
	s.inflight.Add(1)
	s.mu.Unlock()
	go s.execute(ctx, r, req)
	return r, nil
}

func (s *Server) execute(ctx context.Context, r *session, req *app.InvokeRequest) {
	defer s.inflight.Done()
	defer r.cancel()
	if s.execState != nil && r.identity != nil {
		go s.watchStop(ctx, r, req.RunId)
	}
	outputs, err := s.run(ctx, r, req)
	r.seal(ctx)
	finishReq := r.takeFinishRequest()
	if s.asyncFinish && s.execState != nil && finishReq != nil {
		r.markHostSettled()
		r.finish(outputs, err)
		if s.shared {
			close(r.done)
		}
		s.inflight.Add(1)
		go func() {
			defer s.inflight.Done()
			if s.settleSlots != nil {
				s.settleSlots <- struct{}{}
				defer func() { <-s.settleSlots }()
			}
			s.finishHostRun(finishReq, r.runToken)
			if s.shared {
				r.writer.mu.Lock()
				s.publish(r, true)
				r.writer.mu.Unlock()
			}
		}()
	} else {
		if termStatus, errMsg, needSettle := r.unsettledOutcome(err); needSettle {
			s.settleHostRun(req.RunId, r.identity, r.runToken, req.TriggerDeliveryId, termStatus, errMsg)
		}
		r.finish(outputs, err)
		if s.shared {
			s.publish(r, true)
			close(r.done)
		}
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.active--
	s.notifySlotFreedLocked()
	if s.shared {
		return
	}
	// Paused attempts have a separate bounded replay window: bursts of
	// ordinary completions must not evict sessions still awaiting approval.
	queue := &s.completed
	r.mu.Lock()
	if r.state.Status == "PAUSED" {
		queue = &s.paused
	}
	r.mu.Unlock()
	key := s.sessionKey(r.tenantID, r.appID, req.RunId)
	*queue = append(*queue, key)
	if len(*queue) > 32 {
		delete(s.runs, (*queue)[0])
		*queue = (*queue)[1:]
	}
}

// A service address may send Stop to a different replica. The executing
// attempt also checks its own intent through the authenticated host channel.
func (s *Server) watchStop(ctx context.Context, r *session, runID string) {
	if r.admitted != nil {
		select {
		case <-ctx.Done():
			return
		case <-r.admitted:
		}
	}
	ticker := time.NewTicker(3 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			call, cancel := context.WithTimeout(ctx, 2*time.Second)
			resp, err := s.execState.CheckStop(s.hostRunContext(call, r.runToken),
				&rt.CheckStopRequest{RunId: runID, Identity: r.identity})
			cancel()
			if status.Code(err) == codes.Unimplemented {
				return
			}
			if err == nil && resp.GetRequested() {
				r.mu.Lock()
				r.stopLocked()
				r.mu.Unlock()
				return
			}
		}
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
	if s.shared {
		defer func() {
			r.writer.mu.Lock()
			defer r.writer.mu.Unlock()
			if r.writer.timer != nil {
				s.flush(r)
			}
		}()
	}
	return s.executor.Run(ctx, req, bundle, func(kind string, data []byte) {
		s.emit(r, kind, data)
	}, func() error { return r.seal(ctx) })
}

func (s *Server) lookup(id, appID, tenantID string) (*session, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	r := s.runs[s.sessionKey(tenantID, appID, id)]
	if r == nil || r.appID != appID || r.tenantID != tenantID {
		return nil, status.Error(codes.NotFound, "unknown run")
	}
	return r, nil
}

func (s *Server) Start(ctx context.Context, req *app.InvokeRequest) (resp *app.StartResponse, err error) {
	call := audit.Begin(ctx, "runner_server", "Start", req.RunId, req)
	defer func() {
		if resp != nil {
			call.Response(resp)
		}
		call.End(err)
	}()
	r, err := s.admitContext(ctx, req)
	if err != nil {
		return nil, err
	}
	if r.admitted != nil {
		select {
		case <-ctx.Done():
			return nil, status.FromContextError(ctx.Err()).Err()
		case <-r.admitted:
		case <-r.done:
			r.mu.Lock()
			claimed := r.hostClaimed
			r.mu.Unlock()
			if !claimed {
				return nil, status.Error(codes.FailedPrecondition, "host did not confirm admission")
			}
		}
	}
	if r.published != nil {
		select {
		case <-ctx.Done():
			return nil, status.FromContextError(ctx.Err()).Err()
		case <-r.published:
		case <-r.done:
			if !r.writer.initialized {
				return nil, status.Error(codes.Unavailable, "replay unavailable")
			}
		}
	}
	return &app.StartResponse{RunId: req.RunId, Accepted: true, RunnerEpoch: s.Epoch}, nil
}

func (s *Server) Invoke(ctx context.Context, req *app.InvokeRequest) (resp *app.InvokeResponse, err error) {
	call := audit.Begin(ctx, "runner_server", "Invoke", req.RunId, req)
	defer func() {
		if resp != nil {
			call.Response(resp)
		}
		call.End(err)
	}()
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

type measuredStream struct {
	eventStream
	call *audit.Call
}

func (m measuredStream) Send(event *app.ApplicationEvent) error {
	err := m.eventStream.Send(event)
	if err == nil {
		m.call.Response(event)
	}
	return err
}

func (s *Server) InvokeStream(req *app.InvokeRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) (err error) {
	call := audit.Begin(stream.Context(), "runner_server", "InvokeStream", req.RunId, req)
	defer func() { call.End(err) }()
	r, err := s.admitContext(stream.Context(), req)
	if err != nil {
		return err
	}
	return r.stream(0, measuredStream{stream, call})
}

func (s *Server) AttachEventStream(req *app.AttachStreamRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) (err error) {
	call := audit.Begin(stream.Context(), "runner_server", "AttachEventStream", req.RunId, req)
	defer func() { call.End(err) }()
	measured := measuredStream{stream, call}
	if req.IncludeStateSnapshot || req.ContinueOnPause {
		return status.Error(codes.Unimplemented, "only cursor replay is supported")
	}
	if s.shared {
		return s.sharedStream(req, measured)
	}
	if s.executor.Hosted() && req.AppId == "" {
		return status.Error(codes.InvalidArgument, "app_id is required")
	}
	s.mu.Lock()
	r := s.runs[s.sessionKey(req.TenantId, req.AppId, req.RunId)]
	s.mu.Unlock()
	if r == nil || (req.AppId != "" && r.appID != req.AppId) || r.tenantID != req.TenantId {
		return status.Error(codes.NotFound, "unknown run")
	}
	if req.ExpectedTaskId != "" && r.snapshot().TaskId != req.ExpectedTaskId {
		return status.Error(codes.FailedPrecondition, "runner attempt mismatch")
	}
	return r.stream(req.AfterSeq, measured)
}

func (s *Server) GetRunStatus(ctx context.Context, req *app.GetRunStatusRequest) (*app.RunStatusResponse, error) {
	if s.shared {
		return s.sharedStatus(ctx, req)
	}
	r, err := s.lookup(req.RunId, req.AppId, req.TenantId)
	if err != nil {
		return nil, err
	}
	return r.snapshot(), nil
}

func (s *Server) Stop(ctx context.Context, req *app.StopRequest) (*app.StopResponse, error) {
	if s.shared {
		result, err := s.execState.RequestStop(s.hostContext(ctx), &rt.ReplayStop{
			Key:                 &rt.ReplayKey{TenantId: req.TenantId, AppId: req.AppId, RunId: req.RunId, TaskId: req.ExpectedTaskId},
			ExpectedRunnerEpoch: req.ExpectedRunnerEpoch,
		})
		if err != nil {
			return nil, err
		}
		return &app.StopResponse{Accepted: result.Requested}, nil
	}
	if req.ExpectedRunnerEpoch != s.Epoch {
		return nil, status.Error(codes.FailedPrecondition, "runner epoch mismatch")
	}
	r, err := s.lookup(req.RunId, req.AppId, req.TenantId)
	if err != nil {
		return nil, err
	}
	r.mu.Lock()
	if req.ExpectedTaskId != "" && req.ExpectedTaskId != r.state.TaskId {
		r.mu.Unlock()
		return nil, status.Error(codes.FailedPrecondition, "runner attempt mismatch")
	}
	if r.state.Status == "PAUSED" {
		pauseID, identity, runToken := r.pauseID, r.identity, r.runToken
		r.mu.Unlock()
		// Never hold the event-stream mutex across host I/O. The host fences
		// cancellation by both pause and attempt, including concurrent resumes.
		if s.pauses != nil && identity != nil && pauseID != "" {
			call, cancel := context.WithTimeout(ctx, 5*time.Second)
			defer cancel()
			_, err := s.pauses.CancelPause(s.hostRunContext(call, runToken),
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
	return &app.StopResponse{Accepted: r.stopLocked()}, nil
}

func (r *session) stopLocked() bool {
	if r.state.Status != "RUNNING" || r.sealed {
		return false
	}
	r.state.Status = "STOPPING"
	r.state.State = app.RunState_RUN_STATE_STOPPING
	r.cancel()
	return true
}
