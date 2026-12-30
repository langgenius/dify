package endpoint

import (
	"context"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/protobuf/proto"
)

type replayRecorder struct {
	rt.ExecutionStateServiceClient
	updates chan *rt.ReplayUpdate
}

func (c replayRecorder) PublishReplay(_ context.Context, update *rt.ReplayUpdate, _ ...grpc.CallOption) (*rt.Empty, error) {
	c.updates <- update
	return &rt.Empty{}, nil
}

func TestReplayBatchAdmissionIdleAndTerminal(t *testing.T) {
	rec := replayRecorder{updates: make(chan *rt.ReplayUpdate, 100)}
	s := Server{shared: true, execState: rec}
	r := &session{identity: &rt.RunIdentity{}, changed: make(chan struct{}), published: make(chan struct{}),
		state: &app.RunStatusResponse{RunId: "run", Status: "RUNNING"}}
	s.emit(r, "run_context", []byte(`{"task_id":"task"}`))
	if initial := <-rec.updates; len(initial.Events) != 0 || initial.Key.TaskId != "task" {
		t.Fatal("missing admission snapshot")
	}
	for range 33 {
		s.emit(r, "text_chunk", []byte(`{"text":"a"}`))
	}
	var cursor uint64
	var writes int
	for cursor < 33 {
		select {
		case update := <-rec.updates:
			writes++
			if update.AfterSeq != cursor || update.Terminal || len(update.Events) > replayBatchSize {
				t.Fatal("invalid batch boundary")
			}
			for _, raw := range update.Events {
				cursor++
				event := &app.ApplicationEvent{}
				if proto.Unmarshal(raw, event) != nil || event.Seq != cursor {
					t.Fatal("missing or reordered event")
				}
			}
		case <-time.After(time.Second):
			t.Fatal("idle tail was not flushed")
		}
	}
	if writes >= 33 {
		t.Fatal("events were not coalesced")
	}
	r.writer.mu.Lock()
	r.writer.mu.Unlock()
	r.finish([]byte(`{}`), nil)
	s.publish(r, true)
	if last := <-rec.updates; !last.Terminal || last.AfterSeq != 33 || len(last.Events) != 1 {
		t.Fatal("invalid terminal commit")
	}
}
