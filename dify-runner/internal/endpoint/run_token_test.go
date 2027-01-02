package endpoint

import (
	"context"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type captureExecState struct {
	rt.ExecutionStateServiceClient
	finishAuth string
}

func (c *captureExecState) FinishRun(ctx context.Context, _ *rt.FinishRunRequest, _ ...grpc.CallOption) (*rt.FinishRunResponse, error) {
	if md, ok := metadata.FromOutgoingContext(ctx); ok {
		if vals := md.Get("authorization"); len(vals) == 1 {
			c.finishAuth = vals[0]
		}
	}
	return &rt.FinishRunResponse{}, nil
}

func TestValidRunToken(t *testing.T) {
	if !validRunToken("eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJydW46MSJ9.sig") {
		t.Fatal("expected valid JWT-like token to pass")
	}
	if validRunToken("bad token with space") {
		t.Fatal("expected whitespace token to be rejected")
	}
	if validRunToken("bad\ntoken") {
		t.Fatal("expected control-char token to be rejected")
	}
}

func TestHostRunContextForwardsBearerRunToken(t *testing.T) {
	capClient := &captureExecState{}
	srv := &Server{
		innerKey:  "inner-key",
		execState: capClient,
		timeout:   time.Second,
	}
	srv.settleHostRun("run-1", &rt.RunIdentity{}, "jwt.run.token", "", "FAILED", "err")
	if capClient.finishAuth != "Bearer jwt.run.token" {
		t.Fatalf("expected FinishRun authorization header 'Bearer jwt.run.token', got %q", capClient.finishAuth)
	}
}

func TestRejectMalformedRunTokenOnInvoke(t *testing.T) {
	srv := New("runner-1", 1, stubExecutor{}, 1, time.Second)
	_, err := srv.Invoke(context.Background(), &app.InvokeRequest{
		AppId:     "app-1",
		RunId:     "run-1",
		InlineDsl: []byte("workflow: {}"),
		RunToken:  "invalid token with space",
	})
	if status.Code(err) != codes.InvalidArgument {
		t.Fatalf("expected InvalidArgument for malformed run_token, got %v", err)
	}
}

type stubExecutor struct{}

func (stubExecutor) Run(context.Context, *app.InvokeRequest, []byte, func(string, []byte), func() error) ([]byte, error) {
	return []byte(`{}`), nil
}
func (stubExecutor) Hosted() bool            { return false }
func (stubExecutor) RuntimeEndpoint() string { return "" }
func (stubExecutor) Healthy() bool           { return true }
