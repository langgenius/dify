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
	server := New(&worker.Pool{}, 1, key)
	go server.Serve(listener)
	t.Cleanup(server.Stop)
	conn, err := grpc.NewClient(listener.Addr().String(), grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { conn.Close() })
	return app.NewApplicationServiceClient(conn)
}

func TestEmptyKeyDenied(t *testing.T) {
	client := testClient(t, "")
	ctx := metadata.AppendToOutgoingContext(t.Context(), "x-inner-api-key", "")
	if _, err := client.HealthCheck(ctx, &app.HealthCheckRequest{}); status.Code(err) != codes.Unauthenticated {
		t.Errorf("empty key: %v", err)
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
	if _, err := client.Stop(auth, &app.StopRequest{}); status.Code(err) != codes.Unimplemented {
		t.Errorf("stop: %v", err)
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
