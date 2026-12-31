//go:build interop

package endpoint

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net"
	"sync/atomic"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"github.com/langgenius/dify/dify-runner/internal/revision"
	"github.com/langgenius/dify/dify-runner/internal/worker"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/local"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

type stateHost struct {
	rt.UnimplementedExecutionStateServiceServer
	rt.UnimplementedRevisionServiceServer
	fetches     atomic.Int32
	started     chan string
	finished    chan *rt.FinishRunRequest
	release     chan struct{}
	finishGate  chan struct{}
}

func toolBundle() []byte {
	graph := func(provider string) []byte {
		tool, edges, out := "", `[{"source":"s","target":"e"}]`, "s"
		if provider != "" {
			tool = fmt.Sprintf(`{"id":"t","data":{"type":"tool","title":"Tool","provider_type":"workflow","provider_id":"%s","provider_name":"wf","tool_name":"nested","tool_label":"Nested","tool_configurations":{},"tool_parameters":{"result":{"type":"variable","value":["s","result"]}}}},`, provider)
			edges, out = `[{"source":"s","target":"t"},{"source":"t","target":"e"}]`, "t"
		}
		return []byte(fmt.Sprintf(`{"kind":"graph","graph":{"nodes":[
			{"id":"s","data":{"type":"start","title":"Start","variables":[{"type":"text-input","variable":"result","label":"Value","required":true}]}},
			%s{"id":"e","data":{"type":"end","title":"End","outputs":[{"variable":"result","value_selector":["%s","result"]}]}}],"edges":%s}}`, tool, out, edges))
	}
	data, err := (proto.MarshalOptions{Deterministic: true}).Marshal(&rt.RevisionBundle{
		RevisionId: "tools", Dsl: graph("b"), WorkflowTools: map[string]*rt.WorkflowTemplate{
			"b": {AppId: "app-b", WorkflowId: "workflow-b", Version: "1", Dsl: graph("c")},
			"c": {AppId: "app-c", WorkflowId: "workflow-c", Version: "1", Dsl: graph("")},
		}})
	if err != nil {
		panic(err)
	}
	return data
}

func (h *stateHost) FetchRevisionBundle(req *rt.FetchRevisionBundleRequest, stream grpc.ServerStreamingServer[rt.BundleChunk]) error {
	h.fetches.Add(1)
	if !authenticated(stream.Context()) || req.TenantId != "tenant" || req.EnvironmentId != "default" || req.AppId != "app" || req.Generation != 2 {
		return status.Error(codes.PermissionDenied, "unauthorized bundle")
	}
	data, err := proto.Marshal(&rt.RevisionBundle{RevisionId: req.RevisionId, Dsl: hostedRequest("fixture").InlineDsl})
	if req.RevisionId == "tools" {
		data = toolBundle()
	}
	if err != nil {
		return err
	}
	for _, part := range [][]byte{data[:3], data[3:]} {
		if err := stream.Send(&rt.BundleChunk{Data: part}); err != nil {
			return err
		}
	}
	return nil
}

func authenticated(ctx context.Context) bool {
	values := metadata.ValueFromIncomingContext(ctx, "x-inner-api-key")
	return len(values) == 1 && values[0] == "test-inner-key"
}

func (h *stateHost) StartRun(ctx context.Context, req *rt.StartRunRequest) (*rt.StartRunContext, error) {
	if !authenticated(ctx) || req.TriggerDeliveryId != "delivery" || req.RunId == "denied" {
		return nil, status.Error(codes.Unauthenticated, "private host error")
	}
	h.started <- req.RunId
	if req.RunId == "stop" || req.RunId == "timeout" {
		select {
		case <-h.release:
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	result := &rt.StartRunContext{ConversationId: "conversation", MessageId: "message",
		EnvironmentVariablesJson: []byte(`{"label":"` + req.RunId + `"}`)}
	rev := map[string]string{"cold": "published", "hit": "published", "mismatch": "published", "warmed": "warm"}[req.RunId]
	switch req.RunId {
	case "nested", "stale", "shallow":
		rev = "tools"
		digest := sha256.Sum256(toolBundle())
		result.BundleSha256 = digest[:]
		result.WorkflowCallMaxDepth = 2
		if req.RunId == "stale" {
			result.BundleSha256[0] ^= 1
		}
		if req.RunId == "shallow" {
			result.WorkflowCallMaxDepth = 1
		}
	}
	if rev != "" {
		result.AuthorizedScope = &rt.RuntimeScope{TenantId: "tenant", EnvironmentId: "default", AppId: "app", RevisionId: rev, Generation: 2}
		if req.RunId == "mismatch" {
			result.AuthorizedScope.TenantId = "another"
		}
	}
	return result, nil
}

func TestPublishedWorkflow(t *testing.T) {
	t.Setenv("INNER_API_KEY", "test-inner-key")
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	h := &stateHost{started: make(chan string, 12), finished: make(chan *rt.FinishRunRequest, 12)}
	host := grpc.NewServer()
	rt.RegisterExecutionStateServiceServer(host, h)
	rt.RegisterRevisionServiceServer(host, h)
	go host.Serve(listener)
	defer host.Stop()
	pool, err := worker.Start("python", 2, listener.Addr().(*net.TCPAddr).Port)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	conn, err := grpc.NewClient("passthrough:///"+listener.Addr().String(), grpc.WithTransportCredentials(local.NewCredentials()))
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	s := New("local", 42, pool, 2, 10*time.Second).WithRevisions(revision.New(rt.NewRevisionServiceClient(conn), "test-inner-key"))
	ctx := context.Background()
	invoke := func(id, rev, want string) {
		t.Helper()
		req := hostedRequest(id)
		req.RevisionId, req.Generation = rev, 2
		req.Actor = &app.ActorContext{TenantId: "tenant", EnvironmentId: "default"}
		if _, err := s.Start(ctx, req); status.Code(err) != codes.InvalidArgument {
			t.Fatal("ambiguous DSL source accepted", err)
		}
		req.InlineDsl = nil
		if rev == "tools" {
			req.InputsJson = []byte(`{"result":"` + id + `"}`)
		}
		resp, err := s.Invoke(ctx, req)
		if err != nil || resp.Status != want {
			t.Fatal(resp, err)
		}
		if f := receive(t, h.finished); f.Status != want || f.RunId != id {
			t.Fatal(f)
		}
		if want == "SUCCEEDED" {
			var out map[string]string
			if json.Unmarshal(resp.OutputsJson, &out) != nil || out["result"] != id {
				t.Fatal(resp)
			}
		} else if (id != "shallow" && resp.Error != "revision scope mismatch") || len(resp.OutputsJson) != 0 {
			t.Fatal(resp)
		}
	}
	invoke("cold", "published", "SUCCEEDED")
	invoke("hit", "published", "SUCCEEDED")
	invoke("mismatch", "published", "FAILED")
	invoke("missing-scope", "published", "FAILED")
	for _, id := range []string{"warm", "rotated"} {
		resp, err := s.Warmup(ctx, &app.WarmupRequest{TenantId: "tenant", EnvironmentId: "default", AppId: "app", RevisionId: id, Generation: 2})
		if err != nil || !resp.Ready {
			t.Fatal(resp, err)
		}
	}
	invoke("warmed", "warm", "SUCCEEDED")
	invoke("nested", "tools", "SUCCEEDED")
	invoke("stale", "tools", "FAILED")
	invoke("shallow", "tools", "FAILED")
	if n := h.fetches.Load(); n != 4 {
		t.Fatalf("expected only four revision downloads, got %d", n)
	}
}

func (h *stateHost) FinishRun(ctx context.Context, req *rt.FinishRunRequest) (*rt.FinishRunResponse, error) {
	if !authenticated(ctx) || req.TriggerDeliveryId != "delivery" {
		return nil, status.Error(codes.Unauthenticated, "invalid scope")
	}
	if h.finishGate != nil {
		select {
		case <-h.finishGate:
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	h.finished <- req
	if req.RunId == "finish-error" {
		return nil, status.Error(codes.Unavailable, "private host error")
	}
	return &rt.FinishRunResponse{}, nil
}

func hostedRequest(id string) *app.InvokeRequest {
	req := request(id)
	req.TriggerDeliveryId = "delivery"
	req.InlineDsl = []byte(`kind: graph
graph:
  nodes:
    - id: s
      data: {type: start, title: Start, variables: []}
    - id: e
      data:
        type: end
        title: End
        outputs: [{variable: result, value_selector: [env, label]}]
  edges: [{source: s, target: e}]
`)
	return req
}

func receive[T any](t *testing.T, ch <-chan T) T {
	t.Helper()
	select {
	case v := <-ch:
		return v
	case <-time.After(8 * time.Second):
		t.Fatal("missing callback")
	}
	panic("unreachable")
}

func TestHostedPool(t *testing.T) {
	t.Setenv("INNER_API_KEY", "test-inner-key")
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	h := &stateHost{started: make(chan string, 12), finished: make(chan *rt.FinishRunRequest, 12), release: make(chan struct{})}
	server := grpc.NewServer()
	rt.RegisterExecutionStateServiceServer(server, h)
	go server.Serve(listener)
	defer server.Stop()
	pool, err := worker.Start("python", 2, listener.Addr().(*net.TCPAddr).Port)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		if err := pool.Close(); err != nil {
			t.Error(err)
		}
	}()
	s := New("test", 42, pool, 2, 10*time.Second)
	ctx := context.Background()
	for _, id := range []string{"first", "second"} {
		if _, err := s.Start(ctx, hostedRequest(id)); err != nil {
			t.Fatal(err)
		}
	}
	s.Wait()
	seen := map[string]bool{}
	for range 2 {
		receive(t, h.started)
		f := receive(t, h.finished)
		var outputs map[string]string
		if seen[f.RunId] || f.Status != "SUCCEEDED" || json.Unmarshal(f.OutputsJson, &outputs) != nil || outputs["result"] != f.RunId {
			t.Fatal(f)
		}
		seen[f.RunId] = true
		st, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{AppId: "app", RunId: f.RunId})
		if err != nil || st.Status != "SUCCEEDED" || st.MessageId != "message" || st.ConversationId != "conversation" {
			t.Fatal(st, err)
		}
	}
	for _, id := range []string{"invalid", "finish-error"} {
		req := hostedRequest(id)
		if id == "invalid" {
			req.InlineDsl = []byte("invalid")
		}
		result, err := s.Invoke(ctx, req)
		if err != nil || result.Status != "FAILED" {
			t.Fatal(result, err)
		}
		receive(t, h.started)
		f := receive(t, h.finished)
		if id == "invalid" && f.Status != "FAILED" || id == "finish-error" && result.Error != "FinishRun failed" {
			t.Fatal(result, f)
		}
	}
	bad := hostedRequest("denied")
	if result, err := s.Invoke(ctx, bad); err != nil || result.Error != "StartRun failed" {
		t.Fatal(result, err)
	}
	wrong := request("wrong-endpoint")
	wrong.RuntimeEndpoint = "127.0.0.1:9999"
	if _, err := s.Start(ctx, wrong); status.Code(err) != codes.PermissionDenied {
		t.Fatal(err)
	}
	for _, id := range []string{"stop", "timeout"} {
		timeout := 10 * time.Second
		if id == "timeout" {
			timeout = time.Second
		}
		runner := New("test", 42, pool, 1, timeout)
		r, err := runner.admit(hostedRequest(id))
		if err != nil {
			t.Fatal(err)
		}
		if started := receive(t, h.started); started != id {
			t.Fatal(started)
		}
		expected := "FAILED"
		if id == "stop" {
			expected = "STOPPED"
			if result, err := runner.Stop(ctx, &app.StopRequest{RunId: id, AppId: "app", ExpectedRunnerEpoch: 42}); err != nil || !result.Accepted {
				t.Fatal(result, err)
			}
		} else {
			// Hold StartRun across the deadline, then let the worker settle it.
			time.Sleep(timeout)
		}
		h.release <- struct{}{}
		runner.Wait()
		f := receive(t, h.finished)
		if f.RunId != id || f.Status != expected || r.snapshot().Status != expected {
			t.Fatal(f, r.snapshot())
		}
	}
}

func TestAsyncFinishInterop(t *testing.T) {
	t.Setenv("INNER_API_KEY", "test-inner-key")
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	gate := make(chan struct{})
	h := &stateHost{
		started:    make(chan string, 4),
		finished:   make(chan *rt.FinishRunRequest, 4),
		finishGate: gate,
	}
	host := grpc.NewServer()
	rt.RegisterExecutionStateServiceServer(host, h)
	go host.Serve(listener)
	defer host.Stop()

	pool, err := worker.Start("python", 1, listener.Addr().(*net.TCPAddr).Port)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	pool.SetAsyncFinish(true)

	conn, err := grpc.NewClient("passthrough:///"+listener.Addr().String(), grpc.WithTransportCredentials(local.NewCredentials()))
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()

	s := New("async-test", 42, pool, 1, 10*time.Second).
		WithExecutionState(rt.NewExecutionStateServiceClient(conn), "test-inner-key").
		WithAsyncFinish(true)

	ctx := context.Background()
	resp, err := s.Invoke(ctx, hostedRequest("async-1"))
	if err != nil || resp.Status != "SUCCEEDED" {
		t.Fatalf("Invoke failed while FinishRun gated: resp=%v err=%v", resp, err)
	}
	var out map[string]string
	if json.Unmarshal(resp.OutputsJson, &out) != nil || out["result"] != "async-1" {
		t.Fatalf("unexpected outputs: %s", resp.OutputsJson)
	}
	// Second run on the 1-worker pool must succeed while async-1's FinishRun is still gated.
	resp2, err := s.Invoke(ctx, hostedRequest("async-2"))
	if err != nil || resp2.Status != "SUCCEEDED" {
		t.Fatalf("second Invoke blocked by gated FinishRun: resp=%v err=%v", resp2, err)
	}
	close(gate)
	s.Wait()
	seen := map[string]bool{}
	for range 2 {
		f := receive(t, h.finished)
		if f.Status != "SUCCEEDED" {
			t.Fatalf("unexpected FinishRun: %v", f)
		}
		seen[f.RunId] = true
	}
	if !seen["async-1"] || !seen["async-2"] {
		t.Fatalf("expected both runs settled asynchronously, got %v", seen)
	}
}
