//go:build interop

package worker

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net"
	"sync"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/local"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

const minimalEchoDSL = `version: "0.1.5"
kind: app
app:
  mode: workflow
  name: echo
workflow:
  graph:
    nodes:
      - id: start
        data:
          type: start
          title: Start
          variables:
            - variable: x
              label: X
              type: text-input
              required: true
      - id: end
        data:
          type: end
          title: End
          outputs:
            - variable: out
              value_selector: ["start", "x"]
    edges:
      - id: e1
        source: start
        target: end
`

func runEcho(t *testing.T, pool *Pool, id string, val string, dsl []byte) (map[string]any, int64, error) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	req := &app.InvokeRequest{
		RunId:      id,
		AppId:      "app-reuse-test",
		InlineDsl:  dsl,
		InputsJson: []byte(fmt.Sprintf(`{"x":%q}`, val)),
	}
	raw, err := pool.Run(ctx, req, nil, func(string, []byte) {}, func() error { return nil })
	pid := pool.lastPID.Load()
	if err != nil {
		return nil, pid, err
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatalf("invalid json output %q: %v", raw, err)
	}
	return out, pid, nil
}

func TestWorkerPoolReuseMaxRunsAndDirtyRetirement(t *testing.T) {
	// 1. Clean runs reuse the same PID up to maxRuns=3, then retire on the 4th run.
	pool, err := StartWithMaxRuns("python", 1, 0, 3)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()

	var pids []int64
	for i := 1; i <= 4; i++ {
		val := fmt.Sprintf("val-%d", i)
		out, pid, err := runEcho(t, pool, fmt.Sprintf("clean-%d", i), val, []byte(minimalEchoDSL))
		if err != nil {
			t.Fatalf("run %d failed: %v", i, err)
		}
		if out["out"] != val {
			t.Fatalf("run %d output mismatch: got %v, want %q", i, out, val)
		}
		pids = append(pids, pid)
	}
	if pids[0] != pids[1] || pids[1] != pids[2] {
		t.Fatalf("expected clean runs 1..3 to reuse one worker PID, got %v", pids)
	}
	if pids[3] == pids[2] {
		t.Fatalf("expected worker to retire after maxRuns=3, got same PID %d", pids[3])
	}

	// 2. Dirty/failed run retires the worker immediately even before maxRuns.
	dirtyPool, err := StartWithMaxRuns("python", 1, 0, 10)
	if err != nil {
		t.Fatal(err)
	}
	defer dirtyPool.Close()

	_, pidBefore, err := runEcho(t, dirtyPool, "before-fail", "ok", []byte(minimalEchoDSL))
	if err != nil {
		t.Fatal(err)
	}
	_, pidFail, err := runEcho(t, dirtyPool, "bad-dsl", "bad", []byte("not: [valid"))
	if err == nil {
		t.Fatal("expected invalid DSL run to fail")
	}
	if pidFail != pidBefore {
		t.Fatalf("expected failing run to hit reused worker %d, got %d", pidBefore, pidFail)
	}
	outAfter, pidAfter, err := runEcho(t, dirtyPool, "after-fail", "recovered", []byte(minimalEchoDSL))
	if err != nil {
		t.Fatalf("run after failure failed: %v", err)
	}
	if outAfter["out"] != "recovered" {
		t.Fatalf("unexpected output after recovery: %v", outAfter)
	}
	if pidAfter == pidBefore {
		t.Fatalf("expected failed worker PID %d to retire immediately, but it was reused", pidBefore)
	}

	// 3. maxRuns=1 preserves strict single-use behavior.
	singlePool, err := StartWithMaxRuns("python", 1, 0, 1)
	if err != nil {
		t.Fatal(err)
	}
	defer singlePool.Close()

	_, s1, err := runEcho(t, singlePool, "11111111-1111-1111-1111-111111111111", "a", []byte(minimalEchoDSL))
	if err != nil {
		t.Fatal(err)
	}
	_, s2, err := runEcho(t, singlePool, "single-2", "b", []byte(minimalEchoDSL))
	if err != nil {
		t.Fatal(err)
	}
	if s1 == s2 {
		t.Fatalf("expected maxRuns=1 to retire after each run, got same PID %d", s1)
	}
}

type hostedStateStub struct {
	rt.UnimplementedExecutionStateServiceServer
	bundleHash     []byte
	conversationID string
	messageID      string
	mu             sync.Mutex
	savedAnswer    string
	finishedStatus string
}

func (h *hostedStateStub) StartRun(_ context.Context, req *rt.StartRunRequest) (*rt.StartRunContext, error) {
	return &rt.StartRunContext{
		AuthorizedScope: req.Identity.Scope,
		BundleSha256:    h.bundleHash,
		ConversationId:  h.conversationID,
		MessageId:       h.messageID,
	}, nil
}

func (h *hostedStateStub) SaveChatMessage(_ context.Context, req *rt.SaveChatMessageRequest) (*rt.Empty, error) {
	h.mu.Lock()
	h.savedAnswer = req.GetMessage().GetAnswer()
	h.mu.Unlock()
	return &rt.Empty{}, nil
}

func (h *hostedStateStub) FinishRun(_ context.Context, req *rt.FinishRunRequest) (*rt.FinishRunResponse, error) {
	h.mu.Lock()
	h.finishedStatus = req.GetStatus()
	h.mu.Unlock()
	return &rt.FinishRunResponse{}, nil
}

func TestHostedWorkerPoolReusesPIDAcrossGRPC(t *testing.T) {
	t.Setenv("INNER_API_KEY", "test-reuse-key")
	bundle, err := proto.Marshal(&rt.RevisionBundle{
		RevisionId: "rev-1",
		Dsl:        []byte(minimalEchoDSL),
	})
	if err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(bundle)

	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	srv := grpc.NewServer(grpc.Creds(local.NewCredentials()))
	rt.RegisterExecutionStateServiceServer(srv, &hostedStateStub{bundleHash: digest[:]})
	go srv.Serve(lis)
	defer srv.Stop()

	port := lis.Addr().(*net.TCPAddr).Port
	pool, err := StartWithMaxRuns("python", 1, port, 5)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()

	var pids []int64
	for i := 1; i <= 3; i++ {
		ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		req := &app.InvokeRequest{
			RunId:      fmt.Sprintf("11111111-1111-1111-1111-%012d", i),
			AppId:      "app-hosted-reuse",
			RevisionId: "rev-1",
			Generation: 1,
			InputsJson: []byte(fmt.Sprintf(`{"x":"h-%d"}`, i)),
			Actor: &app.ActorContext{
				TenantId:      "t1",
				EnvironmentId: "default",
				UserId:        "u1",
				UserFrom:      "end-user",
				InvokeFrom:    "service-api",
			},
		}
		raw, err := pool.Run(ctx, req, bundle, func(string, []byte) {}, func() error { return nil })
		cancel()
		if err != nil {
			t.Fatalf("hosted run %d failed: %v", i, err)
		}
		var out map[string]any
		if err := json.Unmarshal(raw, &out); err != nil || out["out"] != fmt.Sprintf("h-%d", i) {
			t.Fatalf("hosted run %d unexpected output: %s err=%v", i, raw, err)
		}
		pids = append(pids, pool.lastPID.Load())
	}
	if pids[0] != pids[1] || pids[1] != pids[2] {
		t.Fatalf("expected hosted runs to reuse same worker PID across gRPC RPCs, got %v", pids)
	}
}

type pluginModelStub struct {
	rt.UnimplementedModelServiceServer
	seenProvider string
	seenModel    string
}

func (m *pluginModelStub) InvokeModelStream(req *rt.InvokeModelRequest, stream grpc.ServerStreamingServer[rt.ModelChunk]) error {
	m.seenProvider = req.GetModel().GetProvider()
	m.seenModel = req.GetModel().GetModel()
	return stream.Send(&rt.ModelChunk{DeltaJson: []byte(`{"text":"hello from plugin model"}`)})
}

func TestHostedPluginProviderIDPreservedAcrossDSLInspect(t *testing.T) {
	t.Setenv("INNER_API_KEY", "test-plugin-provider-key")
	graphJSON := `{"kind":"graph","graph":{"nodes":[{"id":"start","data":{"type":"start","title":"Start","variables":[]}},{"id":"llm","data":{"type":"llm","title":"LLM","model":{"provider":"langgenius/deepseek/deepseek","name":"deepseek-flash","mode":"chat","completion_params":{}},"prompt_template":[{"role":"user","text":"hi"}],"context":{"enabled":false,"variable_selector":[]},"vision":{"enabled":false}}},{"id":"end","data":{"type":"end","title":"End","outputs":[{"variable":"out","value_selector":["llm","text"]}]}}],"edges":[{"id":"e1","source":"start","target":"llm"},{"id":"e2","source":"llm","target":"end"}]}}`
	bundle, err := proto.Marshal(&rt.RevisionBundle{
		RevisionId: "rev-plugin",
		Dsl:        []byte(graphJSON),
	})
	if err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(bundle)

	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	modelStub := &pluginModelStub{}
	srv := grpc.NewServer(grpc.Creds(local.NewCredentials()))
	rt.RegisterExecutionStateServiceServer(srv, &hostedStateStub{bundleHash: digest[:]})
	rt.RegisterModelServiceServer(srv, modelStub)
	go srv.Serve(lis)
	defer srv.Stop()

	port := lis.Addr().(*net.TCPAddr).Port
	pool, err := StartWithMaxRuns("python", 1, port, 5)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	req := &app.InvokeRequest{
		RunId:      "plugin-provider-run",
		AppId:      "app-plugin-provider",
		RevisionId: "rev-plugin",
		Generation: 1,
		InputsJson: []byte(`{}`),
		Actor: &app.ActorContext{
			TenantId:      "t1",
			EnvironmentId: "default",
			UserId:        "u1",
			UserFrom:      "end-user",
			InvokeFrom:    "service-api",
		},
	}
	raw, err := pool.Run(ctx, req, bundle, func(string, []byte) {}, func() error { return nil })
	if err != nil {
		t.Fatalf("plugin provider run failed: %v", err)
	}
	if modelStub.seenProvider != "langgenius/deepseek/deepseek" || modelStub.seenModel != "deepseek-flash" {
		t.Fatalf("expected full plugin provider ID preserved, got provider=%q model=%q", modelStub.seenProvider, modelStub.seenModel)
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil || out["out"] != "hello from plugin model" {
		t.Fatalf("unexpected output: %s err=%v", raw, err)
	}
}

type slowStreamModelStub struct {
	rt.UnimplementedModelServiceServer
	firstSent chan struct{}
	release   chan struct{}
}

func (m *slowStreamModelStub) InvokeModelStream(_ *rt.InvokeModelRequest, stream grpc.ServerStreamingServer[rt.ModelChunk]) error {
	if err := stream.Send(&rt.ModelChunk{DeltaJson: []byte(`{"text":"partial-hello "}`)}); err != nil {
		return err
	}
	close(m.firstSent)
	<-m.release
	return nil
}

func TestChatflowStopPersistsPartialAnswer(t *testing.T) {
	t.Setenv("INNER_API_KEY", "test-chatflow-stop-key")
	chatflowJSON := `{"kind":"graph","graph":{"nodes":[{"id":"start","data":{"type":"start","title":"Start","variables":[]}},{"id":"llm","data":{"type":"llm","title":"LLM","model":{"provider":"langgenius/deepseek/deepseek","name":"deepseek-flash","mode":"chat","completion_params":{}},"prompt_template":[{"role":"user","text":"hi"}],"context":{"enabled":false,"variable_selector":[]},"vision":{"enabled":false}}},{"id":"answer","data":{"type":"answer","title":"Answer","answer":"{{#llm.text#}}"}}],"edges":[{"id":"e1","source":"start","target":"llm"},{"id":"e2","source":"llm","target":"answer"}]}}`
	bundle, err := proto.Marshal(&rt.RevisionBundle{
		RevisionId: "rev-chat-stop",
		Dsl:        []byte(chatflowJSON),
	})
	if err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(bundle)

	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	stateStub := &hostedStateStub{
		bundleHash:     digest[:],
		conversationID: "conv-1",
		messageID:      "msg-1",
	}
	modelStub := &slowStreamModelStub{
		firstSent: make(chan struct{}),
		release:   make(chan struct{}),
	}
	defer close(modelStub.release)
	srv := grpc.NewServer(grpc.Creds(local.NewCredentials()))
	rt.RegisterExecutionStateServiceServer(srv, stateStub)
	rt.RegisterModelServiceServer(srv, modelStub)
	go srv.Serve(lis)
	defer srv.Stop()

	port := lis.Addr().(*net.TCPAddr).Port
	pool, err := StartWithMaxRuns("python", 1, port, 5)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	req := &app.InvokeRequest{
		RunId:      "chat-stop-run",
		AppId:      "app-chat-stop",
		RevisionId: "rev-chat-stop",
		Generation: 1,
		Query:      "tell a story",
		InputsJson: []byte(`{}`),
		Actor: &app.ActorContext{
			TenantId:      "t1",
			EnvironmentId: "default",
			UserId:        "u1",
			UserFrom:      "end-user",
			InvokeFrom:    "web-app",
		},
	}
	gotChunk := make(chan struct{}, 1)
	var stopOnce sync.Once
	_, err = pool.Run(ctx, req, bundle, func(kind string, payload []byte) {
		if kind == "app_event" && len(payload) > 0 {
			// Cancel once the worker has streamed the partial message event.
			select {
			case <-modelStub.firstSent:
				stopOnce.Do(func() {
					gotChunk <- struct{}{}
					cancel()
				})
			default:
			}
		}
	}, func() error { return ctx.Err() })
	if err != context.Canceled {
		t.Fatalf("expected context.Canceled on stop, got %v", err)
	}
	stateStub.mu.Lock()
	saved := stateStub.savedAnswer
	finished := stateStub.finishedStatus
	stateStub.mu.Unlock()
	if saved != "partial-hello " || finished != "STOPPED" {
		t.Fatalf("expected partial answer saved before STOPPED, got saved=%q status=%q", saved, finished)
	}
}

type authCheckingInsecureHost struct {
	rt.UnimplementedExecutionStateServiceServer
	bundleHash []byte
	wantKey    string
}

func (a *authCheckingInsecureHost) StartRun(ctx context.Context, req *rt.StartRunRequest) (*rt.StartRunContext, error) {
	vals := metadata.ValueFromIncomingContext(ctx, "x-inner-api-key")
	if len(vals) != 1 || vals[0] != a.wantKey {
		return nil, status.Error(codes.Unauthenticated, "missing x-inner-api-key")
	}
	return &rt.StartRunContext{
		AuthorizedScope: req.Identity.Scope,
		BundleSha256:    a.bundleHash,
	}, nil
}

func (a *authCheckingInsecureHost) FinishRun(ctx context.Context, _ *rt.FinishRunRequest) (*rt.FinishRunResponse, error) {
	vals := metadata.ValueFromIncomingContext(ctx, "x-inner-api-key")
	if len(vals) != 1 || vals[0] != a.wantKey {
		return nil, status.Error(codes.Unauthenticated, "missing x-inner-api-key")
	}
	return &rt.FinishRunResponse{}, nil
}

func TestDecoupledInsecureRuntimeEndpoint(t *testing.T) {
	t.Setenv("INNER_API_KEY", "isolated-net-key")
	bundle, err := proto.Marshal(&rt.RevisionBundle{
		RevisionId: "rev-decoupled",
		Dsl:        []byte(minimalEchoDSL),
	})
	if err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(bundle)

	lis, err := net.Listen("tcp", "0.0.0.0:0")
	if err != nil {
		t.Fatal(err)
	}
	// Plaintext server (no local.NewCredentials()), modeling app_runtime on isolated Docker network.
	srv := grpc.NewServer()
	rt.RegisterExecutionStateServiceServer(srv, &authCheckingInsecureHost{
		bundleHash: digest[:],
		wantKey:    "isolated-net-key",
	})
	go srv.Serve(lis)
	defer srv.Stop()

	port := lis.Addr().(*net.TCPAddr).Port
	if err := ValidateRuntimeTarget(fmt.Sprintf("app_runtime:%d", port), "", false); err != nil {
		t.Fatalf("system roots should be available without an explicit CA: %v", err)
	}
	if err := ValidateRuntimeTarget(fmt.Sprintf("app_runtime:%d", port), "", true); err != nil {
		t.Fatalf("expected non-loopback endpoint with allow-insecure to pass validation: %v", err)
	}

	// Verify Python worker connects cleanly over plaintext with x-inner-api-key interceptor.
	// Use 127.0.0.1.nip.io-free local IP check by passing DIFY_RUNTIME_ALLOW_INSECURE via Options on non-127 IP if available, or localhost.
	target := fmt.Sprintf("127.0.0.1:%d", port)
	if addrs, aerr := net.InterfaceAddrs(); aerr == nil {
		for _, addr := range addrs {
			if ipnet, ok := addr.(*net.IPNet); ok && !ipnet.IP.IsLoopback() && ipnet.IP.To4() != nil {
				target = fmt.Sprintf("%s:%d", ipnet.IP.String(), port)
				break
			}
		}
	}
	pool, err := StartWithOptions("python", 1, Options{
		RuntimeEndpoint:      target,
		RuntimeAllowInsecure: true,
		MaxRuns:              2,
	})
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	req := &app.InvokeRequest{
		RunId:      "decoupled-run-1",
		AppId:      "app-decoupled",
		RevisionId: "rev-decoupled",
		Generation: 1,
		InputsJson: []byte(`{"x":"across-network"}`),
		Actor: &app.ActorContext{
			TenantId:      "t1",
			EnvironmentId: "default",
			UserId:        "u1",
			UserFrom:      "end-user",
			InvokeFrom:    "service-api",
		},
	}
	raw, err := pool.Run(ctx, req, bundle, func(string, []byte) {}, func() error { return nil })
	if err != nil {
		t.Fatalf("decoupled runtime run failed: %v", err)
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil || out["out"] != "across-network" {
		t.Fatalf("unexpected output %s err=%v", raw, err)
	}
}
