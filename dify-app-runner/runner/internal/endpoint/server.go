package endpoint

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"errors"
	"log/slog"
	"os"
	"sync"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/revision"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/worker"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

const (
	runTimeout      = 60 * time.Second
	maxRetainedRuns = 32
	retention       = 5 * time.Minute
)

type Server struct {
	*grpc.Server
	service *service
}

type service struct {
	app.UnimplementedApplicationServiceServer
	pool            *worker.Pool
	runtimeEndpoint string
	revisions       *revision.Store
	runnerID        string
	runnerEpoch     int64
	capacity        int
	mu              sync.Mutex
	active          int
	sessions        map[string]*RunSession
	completed       []string
	draining        bool
	inflight        sync.WaitGroup
}

func New(pool *worker.Pool, capacity int, key, runtimeEndpoint string, revisions *revision.Store) (*Server, error) {
	if key == "" {
		return nil, errors.New("INNER_API_KEY is required")
	}
	expected := sha256.Sum256([]byte(key))
	authenticate := func(ctx context.Context) error {
		values := metadata.ValueFromIncomingContext(ctx, "x-inner-api-key")
		if len(values) == 1 {
			actual := sha256.Sum256([]byte(values[0]))
			if subtle.ConstantTimeCompare(actual[:], expected[:]) == 1 {
				return nil
			}
		}
		return status.Error(codes.Unauthenticated, "invalid inner API key")
	}
	server := grpc.NewServer(
		// Let the application report frames over 4 MiB as InvalidArgument.
		grpc.MaxRecvMsgSize(8<<20),
		grpc.UnaryInterceptor(func(ctx context.Context, req any, _ *grpc.UnaryServerInfo, next grpc.UnaryHandler) (any, error) {
			if err := authenticate(ctx); err != nil {
				return nil, err
			}
			return next(ctx, req)
		}),
		grpc.StreamInterceptor(func(srv any, stream grpc.ServerStream, _ *grpc.StreamServerInfo, next grpc.StreamHandler) error {
			if err := authenticate(stream.Context()); err != nil {
				return err
			}
			return next(srv, stream)
		}),
	)
	runnerID, _ := os.Hostname()
	if runnerID == "" {
		runnerID = "runner"
	}
	s := &service{
		pool:            pool,
		runtimeEndpoint: runtimeEndpoint,
		revisions:       revisions,
		capacity:        capacity,
		runnerID:        runnerID,
		runnerEpoch:     time.Now().UnixNano(),
		sessions:        make(map[string]*RunSession),
	}
	app.RegisterApplicationServiceServer(server, s)
	return &Server{Server: server, service: s}, nil
}

func (s *Server) Drain(ctx context.Context) {
	s.service.mu.Lock()
	s.service.draining = true
	s.service.mu.Unlock()
	done := make(chan struct{})
	go func() {
		s.GracefulStop()
		s.service.inflight.Wait()
		close(done)
	}()
	select {
	case <-done:
	case <-ctx.Done():
		s.Stop()
	}
}

func (s *service) HealthCheck(context.Context, *app.HealthCheckRequest) (*app.HealthCheckResponse, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return &app.HealthCheckResponse{Serving: !s.draining, RunnerId: s.runnerID, RunnerEpoch: s.runnerEpoch}, nil
}

func (s *service) Start(ctx context.Context, req *app.InvokeRequest) (*app.StartResponse, error) {
	r, err := s.start(ctx, req)
	if err != nil {
		return nil, err
	}
	return &app.StartResponse{RunId: r.runID, Accepted: true, RunnerEpoch: s.runnerEpoch}, nil
}

func (s *service) Invoke(ctx context.Context, req *app.InvokeRequest) (*app.InvokeResponse, error) {
	r, err := s.start(ctx, req)
	if err != nil {
		return nil, err
	}
	select {
	case <-r.done:
		return r.result, nil
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

func (s *service) InvokeStream(req *app.InvokeRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) error {
	r, err := s.start(stream.Context(), req)
	if err != nil {
		return err
	}
	return r.stream(stream.Context(), 0, stream.Send)
}

func (s *service) start(ctx context.Context, req *app.InvokeRequest) (*RunSession, error) {
	hasRevision := req.RevisionId != ""
	hasInline := len(req.InlineDsl) > 0
	if req.AppId == "" || req.RunId == "" || hasRevision == hasInline {
		return nil, status.Error(codes.InvalidArgument, "expected app_id, run_id and exactly one workflow source")
	}
	if req.RuntimeEndpoint != "" && req.RuntimeEndpoint != s.runtimeEndpoint {
		return nil, status.Error(codes.PermissionDenied, "runtime endpoint mismatch")
	}
	if req.PauseBeforeStart || (hasInline && len(req.Files) > 0) || req.TargetNodeId != "" {
		return nil, status.Error(codes.Unimplemented, "unsupported workflow options")
	}
	frame, err := worker.MarshalRequest(req)
	if err != nil {
		return nil, status.Error(codes.InvalidArgument, err.Error())
	}
	var bundle string
	if hasRevision {
		if s.revisions == nil {
			return nil, status.Error(codes.Unimplemented, "runtime not configured")
		}
		if req.Actor.GetUserId() == "" {
			return nil, status.Error(codes.InvalidArgument, "missing actor user_id")
		}
		bundle, err = s.revisions.Get(ctx, revision.Key{
			Tenant:      req.Actor.TenantId,
			Environment: req.Actor.EnvironmentId,
			App:         req.AppId,
			Revision:    req.RevisionId,
			Generation:  req.Generation,
		})
		if err != nil {
			return nil, err
		}
	}
	r, err := s.reserve(req)
	if err != nil {
		return nil, err
	}
	go s.execute(r, frame, bundle)
	if hasRevision {
		select {
		case err := <-r.admission:
			if err != nil {
				return nil, err
			}
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	return r, nil
}

func (s *service) reserve(req *app.InvokeRequest) (*RunSession, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.draining {
		return nil, status.Error(codes.Unavailable, "runner draining")
	}
	s.evict(time.Now())
	if s.sessions[req.RunId] != nil {
		return nil, status.Error(codes.AlreadyExists, "run already exists")
	}
	if s.active >= s.capacity {
		return nil, status.Error(codes.ResourceExhausted, "workers busy")
	}
	r := newSession(req.AppId, req.RunId)
	if req.RevisionId != "" {
		r.admission = make(chan error, 1)
	}
	s.sessions[r.runID] = r
	s.active++
	s.inflight.Add(1)
	return r, nil
}

func (s *service) execute(r *RunSession, frame []byte, bundle string) {
	defer s.inflight.Done()
	timer := time.AfterFunc(runTimeout, func() { r.stop(context.DeadlineExceeded, "Execution timed out") })
	defer timer.Stop()
	var terminal *app.ApplicationEvent
	job := worker.Job{RunID: r.runID, Frame: frame, Bundle: bundle, Accept: r.accept, Commit: r.commit}
	job.Emit = func(event *app.ApplicationEvent) {
		if event.GetWorkflowFinished() != nil {
			terminal = event
			return
		}
		r.publish(event)
	}
	result, err := s.pool.Invoke(r.ctx, job)
	s.mu.Lock()
	defer s.mu.Unlock()
	s.active--
	if !r.admitted() {
		delete(s.sessions, r.runID)
		r.cancel(nil)
		if _, ok := status.FromError(err); !ok || err == nil {
			err = status.Error(codes.Unavailable, "worker failed before admission")
		}
		r.admission <- err
		return
	}
	if err == context.Canceled || err == context.DeadlineExceeded {
		// Cancellation before dispatch has no worker to report a terminal event.
		result = &app.InvokeResponse{RunId: r.runID, WorkflowId: r.appID, State: app.RunState_RUN_STATE_STOPPED, Status: "STOPPED"}
	} else if err != nil {
		slog.Error("worker invocation failed", "error", err)
	}
	r.finish(result, terminal)
	s.completed = append(s.completed, r.runID)
	s.evict(time.Now())
}

// Completed runs are ordered by finish time. Evict on admission, lookup and completion.
func (s *service) evict(now time.Time) {
	for len(s.completed) > 0 {
		id := s.completed[0]
		if len(s.completed) <= maxRetainedRuns && now.Sub(s.sessions[id].finishedAt) < retention {
			break
		}
		delete(s.sessions, id)
		s.completed[0] = ""
		s.completed = s.completed[1:]
	}
}

func (s *service) lookup(appID, runID string) (*RunSession, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.evict(time.Now())
	r := s.sessions[runID]
	if r == nil || r.appID != appID || !r.admitted() {
		return nil, status.Error(codes.NotFound, "run not found")
	}
	return r, nil
}

func (s *service) GetRunStatus(_ context.Context, req *app.GetRunStatusRequest) (*app.RunStatusResponse, error) {
	r, err := s.lookup(req.AppId, req.RunId)
	if err != nil {
		return nil, err
	}
	return r.status(), nil
}

func (s *service) AttachEventStream(req *app.AttachStreamRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) error {
	if req.IncludeStateSnapshot || req.ContinueOnPause {
		return status.Error(codes.Unimplemented, "snapshots and pause continuation are unsupported")
	}
	r, err := s.lookup(req.AppId, req.RunId)
	if err != nil {
		return err
	}
	return r.stream(stream.Context(), req.AfterSeq, stream.Send)
}

func (s *service) Stop(_ context.Context, req *app.StopRequest) (*app.StopResponse, error) {
	if req.ExpectedRunnerEpoch != 0 && req.ExpectedRunnerEpoch != s.runnerEpoch {
		return nil, status.Error(codes.FailedPrecondition, "runner epoch mismatch")
	}
	r, err := s.lookup(req.AppId, req.RunId)
	if err != nil {
		return nil, err
	}
	return &app.StopResponse{Accepted: r.stop(context.Canceled, req.Reason)}, nil
}
