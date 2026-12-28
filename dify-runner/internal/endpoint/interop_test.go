//go:build interop

package endpoint

import (
	"context"
	"io"
	"net"
	"os/exec"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"github.com/langgenius/dify/dify-runner/internal/worker"
	"google.golang.org/grpc"
	"google.golang.org/grpc/metadata"
)

// Loopback fixture only: echo the synthetic identity to verify channel isolation.
type host struct {
	rt.UnimplementedToolAndComputeServiceServer
}

func (host) ReadFileStream(req *rt.ReadFileRequest, stream grpc.ServerStreamingServer[rt.FileChunk]) error {
	for _, value := range metadata.ValueFromIncomingContext(stream.Context(), "x-inner-api-key") {
		if err := stream.Send(&rt.FileChunk{Data: []byte(value)}); err != nil {
			return err
		}
	}
	return stream.Send(&rt.FileChunk{Data: []byte(req.FileId)})
}

func (host) WriteToolFileStream(stream grpc.ClientStreamingServer[rt.WriteToolFileChunk, rt.StoredFile]) error {
	first, err := stream.Recv()
	if err != nil {
		return err
	}
	file := &rt.StoredFile{Name: first.GetHeader().GetName()}
	for {
		chunk, err := stream.Recv()
		if err == io.EOF {
			return stream.SendAndClose(file)
		}
		if err != nil {
			return err
		}
		file.SizeBytes += uint64(len(chunk.GetData()))
	}
}

func TestPythonClients(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	server := grpc.NewServer()
	pool, err := worker.Start("python", 2, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	app.RegisterApplicationServiceServer(server, New("test", 42, pool, 2, 20*time.Second))
	rt.RegisterToolAndComputeServiceServer(server, host{})
	go server.Serve(listener)
	defer server.Stop()

	ctx, cancel := context.WithTimeout(context.Background(), 75*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "python", "testdata/interop.py", listener.Addr().String())
	if output, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, output)
	}
}
