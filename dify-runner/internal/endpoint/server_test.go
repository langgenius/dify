package endpoint

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

type blocked struct{ release chan struct{} }

func (b blocked) Hosted() bool            { return false }
func (b blocked) RuntimeEndpoint() string { return "" }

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
	if response, err := s.Stop(ctx, stop); err != nil || !response.Accepted {
		t.Fatal(response, err)
	}
	s.Wait()
	st, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{RunId: "one", AppId: "app"})
	if err != nil || st.Status != "STOPPED" {
		t.Fatal(st, err)
	}
	replay := &observer{ctx: ctx}
	if err := s.runs["one"].stream(0, replay); err != nil || len(replay.events) == 0 || replay.events[len(replay.events)-1].GetWorkflowFinished().GetStatus() != "stopped" {
		t.Fatal(replay.events, err)
	}
	if _, err := s.GetRunStatus(ctx, &app.GetRunStatusRequest{RunId: "one", AppId: "other"}); status.Code(err) != codes.NotFound {
		t.Fatal(err)
	}
}

type observer struct {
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
	if len(obs.events) != 5 {
		t.Fatalf("expected 5 events, got %d", len(obs.events))
	}
	iterEv := obs.events[2]
	if iterEv.Seq != 3 || iterEv.RunId != "proto-pass" || iterEv.EventType != "iteration_started" {
		t.Fatalf("unexpected stamped header: %+v", iterEv)
	}
	if iterEv.GetIterationStarted().GetNodeId() != "iter-1" {
		t.Fatalf("iteration_started payload lost: %+v", iterEv)
	}
	if len(r.snapshot().ActiveNodeIds) != 0 {
		t.Fatalf("expected active nodes cleared, got %v", r.snapshot().ActiveNodeIds)
	}
}
