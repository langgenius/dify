package endpoint

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"strconv"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

type blocked struct{ release chan struct{} }

func (b blocked) Hosted() bool            { return false }
func (b blocked) RuntimeEndpoint() string { return "" }
func (b blocked) Healthy() bool           { return true }

func (b blocked) Run(ctx context.Context, _ *app.InvokeRequest, _ []byte, emit func(string, []byte), _ func() error) ([]byte, error) {
	emit("workflow_started", []byte("{}"))
	select {
	case <-ctx.Done():
		return nil, ctx.Err()
	case <-b.release:
		return []byte(`{"result":1}`), nil
	}
}

func request(id string) *app.InvokeRequest {
	return &app.InvokeRequest{RunId: id, AppId: "app", InlineDsl: []byte("test")}
}

func TestAdmissionAndStop(t *testing.T) {
	ctx := context.Background()
	s := New("local", 42, blocked{}, 1, time.Second)
	if response, err := s.Start(ctx, request("one")); err != nil || !response.Accepted {
		t.Fatal(response, err)
	}
	if _, err := s.Start(ctx, request("one")); status.Code(err) != codes.AlreadyExists {
		t.Fatal(err)
	}
	if _, err := s.Start(ctx, request("two")); status.Code(err) != codes.ResourceExhausted {
		t.Fatal(err)
	}
	stop := &app.StopRequest{AppId: "app", RunId: "one", ExpectedRunnerEpoch: 41}
	if _, err := s.Stop(ctx, stop); status.Code(err) != codes.FailedPrecondition {
		t.Fatal(err)
	}
	stop.ExpectedRunnerEpoch = 42
	stop.ExpectedTaskId = "earlier-attempt"
	if _, err := s.Stop(ctx, stop); status.Code(err) != codes.FailedPrecondition {
		t.Fatal(err)
	}
	stop.ExpectedTaskId = "one"
	if response, err := s.Stop(ctx, stop); err != nil || !response.Accepted {
		t.Fatal(response, err)
	}
	s.Wait()
	st, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{RunId: "one", AppId: "app"})
	if err != nil || st.Status != "STOPPED" {
		t.Fatal(st, err)
	}
	replay := &observer{ctx: ctx}
	if err := s.runs[s.sessionKey("", "app", "one")].stream(0, replay); err != nil || len(replay.events) == 0 || replay.events[len(replay.events)-1].GetWorkflowFinished().GetStatus() != "stopped" {
		t.Fatal(replay.events, err)
	}
	if _, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{RunId: "one", AppId: "other"}); status.Code(err) != codes.NotFound {
		t.Fatal(err)
	}
}

type observer struct {
	grpc.ServerStream
	ctx    context.Context
	events []*app.ApplicationEvent
	cancel context.CancelFunc
}

func (o *observer) Context() context.Context { return o.ctx }
func (o *observer) Send(e *app.ApplicationEvent) error {
	o.events = append(o.events, e)
	if o.cancel != nil {
		o.cancel()
	}
	return nil
}

func TestDisconnectAndReplay(t *testing.T) {
	b := blocked{make(chan struct{})}
	s := New("local", 42, b, 1, time.Second)
	r, err := s.admit(request("one"))
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	if err := r.stream(0, &observer{ctx: ctx, cancel: cancel}); err != context.Canceled {
		t.Fatal(err)
	}
	close(b.release)
	s.Wait()
	replay := &observer{ctx: context.Background()}
	if err := r.stream(1, replay); err != nil || len(replay.events) != 1 || replay.events[0].EventType != "workflow_finished" {
		t.Fatal(replay.events, err)
	}
	if err := r.stream(3, replay); status.Code(err) != codes.OutOfRange {
		t.Fatal(err)
	}
}

func TestDeadlineAndCapacityRecovery(t *testing.T) {
	s := New("local", 42, blocked{}, 1, time.Millisecond)
	for _, id := range []string{"one", "two"} {
		response, err := s.Invoke(context.Background(), request(id))
		if err != nil || response.Status != "FAILED" || response.Error != "execution deadline exceeded" {
			t.Fatal(response, err)
		}
	}
}

type protoEventExecutor struct {
	events []*app.ApplicationEvent
}

func (protoEventExecutor) Hosted() bool            { return false }
func (protoEventExecutor) RuntimeEndpoint() string { return "" }
func (protoEventExecutor) Healthy() bool           { return true }

func (p protoEventExecutor) Run(_ context.Context, _ *app.InvokeRequest, _ []byte, emit func(string, []byte), seal func() error) ([]byte, error) {
	emit("workflow_started", []byte(`{}`))
	for _, ev := range p.events {
		raw, err := proto.Marshal(ev)
		if err != nil {
			return nil, err
		}
		payload, _ := json.Marshal(map[string]string{"pb": base64.StdEncoding.EncodeToString(raw)})
		emit("app_event", payload)
	}
	seal()
	return []byte(`{"ok":true}`), nil
}

func TestAppEventProtobufPassthrough(t *testing.T) {
	// IterationStarted is not in Go's legacy event switch; verify it passes through
	// intact via "app_event" alongside NodeStarted/NodeFinished active-node tracking.
	exec := protoEventExecutor{
		events: []*app.ApplicationEvent{
			{
				EventType: "node_started",
				Event: &app.ApplicationEvent_NodeStarted{
					NodeStarted: &app.NodeEvent{Id: proto.String("e1"), NodeId: proto.String("iter-1"), NodeType: proto.String("iteration")},
				},
			},
			{
				EventType: "iteration_started",
				Event: &app.ApplicationEvent_IterationStarted{
					IterationStarted: &app.NodeEvent{Id: proto.String("e1"), NodeId: proto.String("iter-1"), NodeType: proto.String("iteration")},
				},
			},
			{
				EventType: "text_chunk",
				Event: &app.ApplicationEvent_TextChunk{
					TextChunk: &app.TextEvent{NodeId: proto.String("llm-1"), Text: proto.String("hello")},
				},
			},
			{
				EventType: "reasoning_chunk",
				Event: &app.ApplicationEvent_ReasoningChunk{
					ReasoningChunk: &app.ReasoningChunk{NodeId: proto.String("llm-1"), Reasoning: proto.String("think")},
				},
			},
			{
				EventType: "node_finished",
				Event: &app.ApplicationEvent_NodeFinished{
					NodeFinished: &app.NodeEvent{Id: proto.String("e1"), NodeId: proto.String("iter-1"), NodeType: proto.String("iteration"), Status: proto.String("succeeded")},
				},
			},
		},
	}
	s := New("local", 42, exec, 1, time.Second)
	r, err := s.admit(request("proto-pass"))
	if err != nil {
		t.Fatal(err)
	}
	s.Wait()
	typedCtx := metadata.NewIncomingContext(context.Background(), metadata.Pairs("x-dify-event-format", "typed"))
	obs := &observer{ctx: typedCtx}
	if err := r.stream(0, obs); err != nil {
		t.Fatal(err)
	}
	if len(obs.events) != 7 {
		t.Fatalf("expected 7 events, got %d", len(obs.events))
	}
	iterEv := obs.events[2]
	if iterEv.Seq != 3 || iterEv.RunId != "proto-pass" || iterEv.EventType != "iteration_started" {
		t.Fatalf("unexpected stamped header: %+v", iterEv)
	}
	if iterEv.GetIterationStarted().GetNodeId() != "iter-1" {
		t.Fatalf("iteration_started payload lost: %+v", iterEv)
	}
	// Verify untyped stream receives inner protojson with snake_case field names.
	untyped := &observer{ctx: context.Background()}
	if err := r.stream(0, untyped); err != nil {
		t.Fatal(err)
	}
	var payload map[string]any
	if len(r.events[2].PayloadJson) != 0 || len(iterEv.PayloadJson) != 0 {
		t.Fatal("legacy JSON leaked into the typed replay buffer")
	}
	if err := json.Unmarshal(untyped.events[2].PayloadJson, &payload); err != nil {
		t.Fatal(err)
	}
	if payload["node_id"] != "iter-1" || payload["node_type"] != "iteration" {
		t.Fatalf("expected inner snake_case payload_json, got %s", untyped.events[2].PayloadJson)
	}
	snap := r.snapshot()
	if snap.AccumulatedAnswer != "hello" || snap.AccumulatedReasoning != "think" {
		t.Fatalf("unexpected accumulated state: answer=%q reasoning=%q", snap.AccumulatedAnswer, snap.AccumulatedReasoning)
	}
	if len(snap.ActiveNodeIds) != 0 {
		t.Fatalf("expected active nodes cleared, got %v", snap.ActiveNodeIds)
	}
}

type hostedMockExecutor struct {
	healthy bool
	paused  bool
}

func (h hostedMockExecutor) Hosted() bool            { return true }
func (h hostedMockExecutor) RuntimeEndpoint() string { return "127.0.0.1:50052" }
func (h hostedMockExecutor) Healthy() bool           { return h.healthy }
func (h hostedMockExecutor) Run(_ context.Context, _ *app.InvokeRequest, _ []byte, emit func(string, []byte), seal func() error) ([]byte, error) {
	emit("workflow_started", []byte(`{}`))
	if h.paused {
		emit("workflow_paused", []byte(`{"pause_id":"p1","form_id":"f1","node_id":"hitl-1"}`))
		seal()
		return nil, nil
	}
	seal()
	return []byte(`{"ok":1}`), nil
}

func TestPausedReplaySurvivesUnrelatedCompletions(t *testing.T) {
	ctx := context.Background()
	s := New("local", 1, hostedMockExecutor{healthy: true, paused: true}, 1, time.Second)
	req := request("0")
	req.Actor = &app.ActorContext{TenantId: "tenant-a"}
	if _, err := s.Invoke(ctx, req); err != nil {
		t.Fatal(err)
	}
	s.Wait()
	s.executor = hostedMockExecutor{healthy: true}
	for i := 0; i < 33; i++ {
		other := request(strconv.Itoa(i))
		other.Actor = &app.ActorContext{TenantId: "tenant-b"}
		if _, err := s.Invoke(ctx, other); err != nil {
			t.Fatal(err)
		}
		s.Wait()
	}
	st, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{RunId: "0", AppId: "app", TenantId: "tenant-a"})
	if err != nil || st.Status != "PAUSED" {
		t.Fatal(st, err)
	}
}

func TestHealthCheckTenantScopeAndPausedNodes(t *testing.T) {
	unhealthy := New("local", 1, hostedMockExecutor{healthy: false}, 1, time.Second)
	hc, err := unhealthy.HealthCheck(context.Background(), &app.HealthCheckRequest{})
	if err != nil || hc.Serving {
		t.Fatalf("expected unhealthy runner to report Serving=false, got %+v err=%v", hc, err)
	}

	s := New("local", 1, hostedMockExecutor{healthy: true, paused: true}, 1, time.Second)
	req := request("pause-1")
	req.Actor = &app.ActorContext{TenantId: "tenant-a"}
	resp, err := s.Invoke(context.Background(), req)
	if err != nil || resp.Status != "PAUSED" || len(resp.PausedNodes) != 1 || resp.PausedNodes[0] != "hitl-1" {
		t.Fatalf("expected PausedNodes=[hitl-1], got %+v err=%v", resp, err)
	}

	// Hosted mode requires non-empty app_id and matching tenant_id on AttachEventStream.
	obs := &observer{ctx: context.Background()}
	if err := s.AttachEventStream(&app.AttachStreamRequest{RunId: "pause-1"}, obs); status.Code(err) != codes.InvalidArgument {
		t.Fatalf("expected InvalidArgument for empty app_id, got %v", err)
	}
	if err := s.AttachEventStream(&app.AttachStreamRequest{RunId: "pause-1", AppId: "app"}, obs); status.Code(err) != codes.NotFound {
		t.Fatalf("expected NotFound for missing tenant_id, got %v", err)
	}
	if err := s.AttachEventStream(&app.AttachStreamRequest{RunId: "pause-1", AppId: "app", TenantId: "tenant-b"}, obs); status.Code(err) != codes.NotFound {
		t.Fatalf("expected NotFound for cross-tenant attach, got %v", err)
	}
	if _, err := s.GetRunStatus(context.Background(), &app.GetRunStatusRequest{RunId: "pause-1", AppId: "app"}); status.Code(err) != codes.NotFound {
		t.Fatalf("expected NotFound for missing tenant_id on GetRunStatus, got %v", err)
	}
	if err := s.AttachEventStream(&app.AttachStreamRequest{RunId: "pause-1", AppId: "app", TenantId: "tenant-a"}, obs); err != nil {
		t.Fatalf("expected matching tenant attach to succeed, got %v", err)
	}
}

func TestBoundedAdmissionQueue(t *testing.T) {
	b := blocked{make(chan struct{})}
	s := New("local", 42, b, 1, time.Second).WithQueue(1, 500*time.Millisecond)
	ctx := context.Background()

	// Slot 1 occupies the single worker.
	if resp, err := s.Start(ctx, request("q-1")); err != nil || !resp.Accepted {
		t.Fatalf("expected first request admitted, got %+v err=%v", resp, err)
	}

	// Slot 2 waits in the queue until Slot 1 finishes.
	q2Done := make(chan error, 1)
	go func() {
		_, err := s.Start(ctx, request("q-2"))
		q2Done <- err
	}()
	// Give q-2 a moment to enter the wait queue.
	deadline := time.Now().Add(200 * time.Millisecond)
	for time.Now().Before(deadline) {
		s.mu.Lock()
		w := s.waiting
		s.mu.Unlock()
		if w == 1 {
			break
		}
		time.Sleep(2 * time.Millisecond)
	}

	// Slot 3 exceeds maxQueue=1 and is rejected immediately.
	if _, err := s.Start(ctx, request("q-3")); status.Code(err) != codes.ResourceExhausted {
		t.Fatalf("expected ResourceExhausted when queue is full, got %v", err)
	}

	// Releasing q-1 unblocks q-2 cleanly.
	close(b.release)
	if err := <-q2Done; err != nil {
		t.Fatalf("expected queued request q-2 to be admitted after release, got %v", err)
	}
	s.Wait()
}

func TestDrainAllowsStoppingInFlightRun(t *testing.T) {
	b := blocked{make(chan struct{})}
	s := New("local", 99, b, 1, 5*time.Second)
	ctx := context.Background()

	if _, err := s.Start(ctx, request("inflight-1")); err != nil {
		t.Fatal(err)
	}
	s.Drain()

	stop := &app.StopRequest{RunId: "inflight-1", AppId: "app", ExpectedRunnerEpoch: s.Epoch}
	if resp, err := s.Stop(ctx, stop); err != nil || !resp.Accepted {
		t.Fatalf("stop during drain: %+v, %v", resp, err)
	}
	s.Wait()
	st, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{RunId: "inflight-1", AppId: "app"})
	if err != nil || st.Status != "STOPPED" {
		t.Fatalf("expected STOPPED after drain wait, got %+v err=%v", st, err)
	}
}

func TestDrainRejectsNewAdmissionsWhileInFlightCompletes(t *testing.T) {
	b := blocked{make(chan struct{})}
	s := New("local", 42, b, 1, time.Second)
	ctx := context.Background()
	if resp, err := s.Start(ctx, request("in-flight")); err != nil || !resp.Accepted {
		t.Fatal(resp, err)
	}
	s.Drain()
	hc, err := s.HealthCheck(ctx, &app.HealthCheckRequest{})
	if err != nil || hc.Serving {
		t.Fatalf("expected draining runner HealthCheck Serving=false, got %+v err=%v", hc, err)
	}
	if _, err := s.Start(ctx, request("rejected")); status.Code(err) != codes.Unavailable {
		t.Fatalf("expected Unavailable during drain, got %v", err)
	}
	if st, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{AppId: "app", RunId: "in-flight"}); err != nil || st.Status != "RUNNING" {
		t.Fatalf("expected in-flight GetRunStatus to keep serving during drain, got %+v err=%v", st, err)
	}
	close(b.release)
	s.Wait()
	if st, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{AppId: "app", RunId: "in-flight"}); err != nil || st.Status != "SUCCEEDED" {
		t.Fatalf("expected in-flight run to settle SUCCEEDED after drain, got %+v err=%v", st, err)
	}
}
