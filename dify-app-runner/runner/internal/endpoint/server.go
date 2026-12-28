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
	"github.com/langgenius/dify/dify-app-runner/runner/internal/worker"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type service struct {
	app.UnimplementedApplicationServiceServer
	pool        *worker.Pool
	runnerID    string
	runnerEpoch int64
	capacity    int
	mu          sync.Mutex
	active      map[string]struct{}
}

func New(pool *worker.Pool, capacity int, key string) *grpc.Server {
	expected := sha256.Sum256([]byte(key))
	authenticate := func(ctx context.Context) error {
		values := metadata.ValueFromIncomingContext(ctx, "x-inner-api-key")
		if key != "" && len(values) == 1 {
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
	app.RegisterApplicationServiceServer(server, &service{
		pool:        pool,
		capacity:    capacity,
		runnerID:    runnerID,
		runnerEpoch: time.Now().UnixNano(),
		active:      make(map[string]struct{}),
	})
	return server
}

func (s *service) HealthCheck(context.Context, *app.HealthCheckRequest) (*app.HealthCheckResponse, error) {
	return &app.HealthCheckResponse{Serving: true, RunnerId: s.runnerID, RunnerEpoch: s.runnerEpoch}, nil
}

func (s *service) Invoke(_ context.Context, req *app.InvokeRequest) (*app.InvokeResponse, error) {
	return s.run(req, nil)
}

func (s *service) InvokeStream(req *app.InvokeRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) error {
	_, err := s.run(req, stream.Send)
	return err
}

func (s *service) admit(req *app.InvokeRequest) error {
	hasRevision := req.RevisionId != ""
	hasInline := len(req.InlineDsl) > 0
	if req.AppId == "" || req.RunId == "" || hasRevision == hasInline {
		return status.Error(codes.InvalidArgument, "expected app_id, run_id and exactly one workflow source")
	}
	if hasRevision || req.PauseBeforeStart || req.RuntimeEndpoint != "" || len(req.Files) > 0 || req.TargetNodeId != "" {
		return status.Error(codes.Unimplemented, "only local inline workflows are supported")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, exists := s.active[req.RunId]; exists {
		return status.Error(codes.AlreadyExists, "run already active")
	}
	if len(s.active) >= s.capacity {
		return status.Error(codes.ResourceExhausted, "workers busy")
	}
	s.active[req.RunId] = struct{}{}
	return nil
}

func (s *service) run(req *app.InvokeRequest, send func(*app.ApplicationEvent) error) (*app.InvokeResponse, error) {
	if err := s.admit(req); err != nil {
		return nil, err
	}
	defer func() {
		s.mu.Lock()
		delete(s.active, req.RunId)
		s.mu.Unlock()
	}()
	var seq uint64
	var sendErr error
	response, err := s.pool.Invoke(req, func(event *app.ApplicationEvent) {
		seq++
		event.Seq = seq
		// A disconnected observer must not cancel the run or release its slot early.
		if send != nil && sendErr == nil {
			sendErr = send(event)
		}
	})
	if errors.Is(err, worker.ErrRequestTooLarge) {
		return nil, status.Error(codes.InvalidArgument, err.Error())
	}
	if err != nil {
		slog.Error("worker invocation failed", "error", err)
		return nil, status.Error(codes.Unavailable, "worker invocation failed")
	}
	return response, sendErr
}
