package endpoint

import (
	"context"
	"encoding/json"
	"sync/atomic"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

type asyncFinishExecutor struct{}

func (asyncFinishExecutor) Hosted() bool            { return true }
func (asyncFinishExecutor) RuntimeEndpoint() string { return "127.0.0.1:50052" }
func (asyncFinishExecutor) Healthy() bool           { return true }
func (asyncFinishExecutor) Run(_ context.Context, req *app.InvokeRequest, _ []byte, emit func(string, []byte), _ func() error) ([]byte, error) {
	emit("run_context", []byte(`{"task_id":"task-1","claimed":true}`))
	finishReq := &rt.FinishRunRequest{
		RunId:             req.RunId,
		TriggerDeliveryId: req.TriggerDeliveryId,
		Status:            "SUCCEEDED",
		OutputsJson:       []byte(`{"ok":true}`),
	}
	raw, err := proto.Marshal(finishReq)
	if err != nil {
		return nil, err
	}
	wrapped, _ := json.Marshal(map[string][]byte{"pb": raw})
	emit("finish_request", wrapped)
	return []byte(`{"ok":true}`), nil
}

type blockingFinishClient struct {
	rt.ExecutionStateServiceClient
	gate        chan struct{}
	entered     chan string
	completed   chan *rt.FinishRunRequest
	failOnce    atomic.Bool
	finishCalls atomic.Int32
}

func (c *blockingFinishClient) FinishRun(_ context.Context, req *rt.FinishRunRequest, _ ...grpc.CallOption) (*rt.FinishRunResponse, error) {
	c.finishCalls.Add(1)
	if c.entered != nil {
		select {
		case c.entered <- req.RunId:
		default:
		}
	}
	if c.gate != nil {
		<-c.gate
	}
	if c.failOnce.CompareAndSwap(true, false) {
		return nil, status.Error(codes.Unavailable, "transient host error")
	}
	if c.completed != nil {
		c.completed <- req
	}
	return &rt.FinishRunResponse{}, nil
}

func (c *blockingFinishClient) PublishReplay(_ context.Context, _ *rt.ReplayUpdate, _ ...grpc.CallOption) (*rt.Empty, error) {
	return &rt.Empty{}, nil
}

func TestAsyncFinishUnblocksInvokeAndSlot(t *testing.T) {
	gate := make(chan struct{})
	client := &blockingFinishClient{
		gate:      gate,
		entered:   make(chan string, 4),
		completed: make(chan *rt.FinishRunRequest, 4),
	}
	client.failOnce.Store(true)

	// Limit = 1 slot: second Invoke can only proceed if the first Invoke freed the slot
	// without waiting for FinishRun.
	s := New("runner-1", 1, asyncFinishExecutor{}, 1, 5*time.Second).
		WithExecutionState(client, "key").
		WithAsyncFinish(true)

	ctx := context.Background()
	resp1, err := s.Invoke(ctx, request("run-1"))
	if err != nil || resp1.Status != "SUCCEEDED" {
		t.Fatalf("first invoke failed: resp=%v err=%v", resp1, err)
	}
	// Wait until the background goroutine has entered FinishRun (and is blocked on gate).
	select {
	case id := <-client.entered:
		if id != "run-1" {
			t.Fatalf("unexpected run in FinishRun: %s", id)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("async FinishRun did not start")
	}

	// Second run on the single-slot runner must succeed while run-1's FinishRun is still blocked.
	resp2, err := s.Invoke(ctx, request("run-2"))
	if err != nil || resp2.Status != "SUCCEEDED" {
		t.Fatalf("second invoke blocked by first FinishRun: resp=%v err=%v", resp2, err)
	}

	// Wait() must block until async FinishRun goroutines drain.
	waited := make(chan struct{})
	go func() {
		s.Wait()
		close(waited)
	}()
	select {
	case <-waited:
		t.Fatal("Wait() returned before pending async FinishRun completed")
	case <-time.After(50 * time.Millisecond):
	}

	// Release FinishRun; run-1 fails once transiently and retries, both must complete.
	close(gate)
	select {
	case <-waited:
	case <-time.After(3 * time.Second):
		t.Fatal("Wait() did not complete after releasing FinishRun")
	}

	seen := map[string]bool{}
	for range 2 {
		select {
		case req := <-client.completed:
			seen[req.RunId] = true
			if req.Status != "SUCCEEDED" {
				t.Fatalf("unexpected status: %v", req)
			}
		case <-time.After(time.Second):
			t.Fatal("missing completed FinishRun")
		}
	}
	if !seen["run-1"] || !seen["run-2"] {
		t.Fatalf("expected both runs settled, got %v", seen)
	}
	if got := client.finishCalls.Load(); got != 3 {
		t.Fatalf("expected 3 FinishRun attempts (1 transient failure + 2 successes), got %d", got)
	}
}
