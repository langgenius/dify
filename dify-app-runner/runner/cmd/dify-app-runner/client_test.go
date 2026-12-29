package main

import (
	"context"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/worker"
	"github.com/spf13/cobra"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	ref "google.golang.org/grpc/reflection/grpc_reflection_v1"
	"google.golang.org/grpc/status"
)

func listen(t *testing.T, server *grpc.Server) string {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(server.Stop)
	go func() { _ = server.Serve(listener) }()
	return listener.Addr().String()
}

func TestReflection(t *testing.T) {
	if enabled, err := serveCommand().Flags().GetBool("reflection"); err != nil || enabled {
		t.Fatalf("reflection must be off by default: %v, %v", enabled, err)
	}
	for _, tc := range []struct {
		enabled bool
		key     string
		want    codes.Code
	}{
		{false, "secret", codes.Unimplemented},
		{true, "wrong", codes.Unauthenticated},
		{true, "secret", codes.OK},
	} {
		cfg := serveConfig{reflection: tc.enabled}
		server, err := cfg.newServer(&worker.Pool{}, "secret", nil)
		if err != nil {
			t.Fatal(err)
		}
		conn, err := grpc.NewClient(listen(t, server.Server), grpc.WithTransportCredentials(insecure.NewCredentials()))
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = conn.Close() })
		ctx, cancel := context.WithTimeout(t.Context(), 3*time.Second)
		ctx = metadata.AppendToOutgoingContext(ctx, "x-inner-api-key", tc.key)
		stream, err := ref.NewServerReflectionClient(conn).ServerReflectionInfo(ctx)
		if err != nil {
			cancel()
			t.Fatal(err)
		}
		err = stream.Send(&ref.ServerReflectionRequest{MessageRequest: &ref.ServerReflectionRequest_ListServices{}})
		if err != nil && err != io.EOF {
			cancel()
			t.Fatal(err)
		}
		response, err := stream.Recv()
		cancel()
		if status.Code(err) != tc.want || (err == nil && response.GetListServicesResponse() == nil) {
			t.Fatalf("reflection enabled=%v: want %v, got %v, %v", tc.enabled, tc.want, response, err)
		}
	}
}

type testService struct {
	app.UnimplementedApplicationServiceServer
	serving bool
}

func (s testService) HealthCheck(context.Context, *app.HealthCheckRequest) (*app.HealthCheckResponse, error) {
	return &app.HealthCheckResponse{Serving: s.serving}, nil
}

func (testService) Invoke(context.Context, *app.InvokeRequest) (*app.InvokeResponse, error) {
	return &app.InvokeResponse{Status: "FAILED"}, nil
}

func (testService) InvokeStream(req *app.InvokeRequest, stream grpc.ServerStreamingServer[app.ApplicationEvent]) error {
	if req.DetailView {
		return nil // Clean EOF without a terminal event.
	}
	status := "stopped"
	return stream.Send(&app.ApplicationEvent{
		EventType: "workflow_finished",
		Event:     &app.ApplicationEvent_WorkflowFinished{WorkflowFinished: &app.WorkflowFinished{Status: &status}},
	})
}

func runCommand(cmd *cobra.Command, args ...string) error {
	cmd.SetArgs(args)
	cmd.SetOut(io.Discard)
	cmd.SetErr(io.Discard)
	return cmd.Execute()
}

func TestHealth(t *testing.T) {
	t.Setenv("INNER_API_KEY", "secret")
	for _, addr := range []string{"localhost:50051", "192.0.2.1:50051", "[::]:50051"} {
		if err := runCommand(healthCommand(), "--addr", addr); err == nil || !strings.Contains(err.Error(), "loopback") {
			t.Fatalf("%s: %v", addr, err)
		}
	}
	for _, serving := range []bool{true, false} {
		server := grpc.NewServer()
		app.RegisterApplicationServiceServer(server, testService{serving: serving})
		err := runCommand(healthCommand(), "--addr", listen(t, server))
		if (err == nil) != serving {
			t.Fatalf("serving=%v: %v", serving, err)
		}
	}
	t.Setenv("INNER_API_KEY", "")
	if err := runCommand(healthCommand(), "--addr", "[::1]:50051"); err == nil || !strings.Contains(err.Error(), "INNER_API_KEY") {
		t.Fatal(err)
	}
}

func TestInvokeFailures(t *testing.T) {
	t.Setenv("INNER_API_KEY", "secret")
	server := grpc.NewServer()
	app.RegisterApplicationServiceServer(server, testService{})
	addr := listen(t, server)
	file := filepath.Join(t.TempDir(), "input.json")
	if err := os.WriteFile(file, []byte(`[]`), 0600); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		args []string
		want string
	}{
		{[]string{"--inputs", "null"}, "JSON object"},
		{[]string{"--inputs", "@" + file}, "JSON object"},
		{nil, "FAILED"},
		{[]string{"--stream"}, "stopped"},
		{[]string{"--stream", "--detail"}, "without workflow_finished"},
	} {
		args := append([]string{"--addr", addr, "--dsl", file}, tc.args...)
		if err := runCommand(invokeCommand(), args...); err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Fatalf("%v: want %q, got %v", args, tc.want, err)
		}
	}
}
