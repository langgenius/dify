package endpoint

import (
	"context"
	"strings"
	"sync"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

const (
	maxReplayEvents = 512
	maxReplayBytes  = 4 << 20
)

// RunSession owns one execution. Observers never hold its lock while sending.
type RunSession struct {
	appID     string
	runID     string
	ctx       context.Context
	cancel    context.CancelCauseFunc
	done      chan struct{}
	admission chan error

	mu          sync.Mutex
	accepted    *app.RunStatusResponse
	committed   bool
	state       app.RunState
	stopReason  string
	result      *app.InvokeResponse
	finishedAt  time.Time
	lastSeq     uint64
	events      []*app.ApplicationEvent
	replayBytes int
	changed     chan struct{}
}

func newSession(appID, runID string) *RunSession {
	ctx, cancel := context.WithCancelCause(context.Background())
	return &RunSession{
		appID:   appID,
		runID:   runID,
		ctx:     ctx,
		cancel:  cancel,
		state:   app.RunState_RUN_STATE_RUNNING,
		done:    make(chan struct{}),
		changed: make(chan struct{}),
	}
}

func (r *RunSession) accept(info *app.RunStatusResponse) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.accepted = info
	r.lastSeq = info.LastSeq
	r.admission <- nil
}

func (r *RunSession) admitted() bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.admission == nil || r.accepted != nil
}

// Once the worker owns settlement, a later Stop cannot change the host result.
func (r *RunSession) commit() (uint64, bool) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.state != app.RunState_RUN_STATE_RUNNING || r.committed {
		return 0, false
	}
	r.committed = true
	return r.lastSeq + 1, true
}

func (r *RunSession) stop(cause error, reason string) bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.committed {
		return false
	}
	switch r.state {
	case app.RunState_RUN_STATE_RUNNING:
		r.state = app.RunState_RUN_STATE_STOPPING
		r.stopReason = reason
		r.cancel(cause)
		return true
	case app.RunState_RUN_STATE_STOPPING, app.RunState_RUN_STATE_STOPPED:
		return true
	default:
		return false
	}
}

func (r *RunSession) initialSeq() uint64 {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.accepted.GetLastSeq()
}

func (r *RunSession) status() *app.RunStatusResponse {
	r.mu.Lock()
	defer r.mu.Unlock()
	workflowID := r.appID
	if r.accepted != nil {
		workflowID = r.accepted.WorkflowId
	}
	return &app.RunStatusResponse{
		RunId:          r.runID,
		WorkflowId:     workflowID,
		TaskId:         r.accepted.GetTaskId(),
		ConversationId: r.accepted.GetConversationId(),
		MessageId:      r.accepted.GetMessageId(),
		LastSeq:        r.lastSeq,
		State:          r.state,
		Status:         strings.TrimPrefix(r.state.String(), "RUN_STATE_"),
		OutputsJson:    r.result.GetOutputsJson(),
		PauseReasons:   r.result.GetPauseReasons(),
		ActiveNodeIds:  r.result.GetPausedNodes(),
		Error:          r.result.GetError(),
	}
}

func (r *RunSession) publish(event *app.ApplicationEvent) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.appendLocked(event)
}

func (r *RunSession) appendLocked(event *app.ApplicationEvent) {
	if r.accepted != nil {
		event.TaskId = r.accepted.TaskId
		event.ConversationId = r.accepted.ConversationId
		event.MessageId = r.accepted.MessageId
	}
	r.lastSeq++
	event.Seq = r.lastSeq
	r.events = append(r.events, event)
	r.replayBytes += proto.Size(event)
	// Assigning Seq can put a full worker frame just over the byte budget.
	for len(r.events) > maxReplayEvents || (len(r.events) > 1 && r.replayBytes > maxReplayBytes) {
		r.replayBytes -= proto.Size(r.events[0])
		r.events[0] = nil
		r.events = r.events[1:]
	}
	close(r.changed)
	r.changed = make(chan struct{})
}

// Publish the terminal event and result atomically. A stop accepted before this
// point wins a race with success; a lost worker is still an execution failure.
func (r *RunSession) finish(result *app.InvokeResponse, terminal *app.ApplicationEvent) {
	r.mu.Lock()
	defer r.mu.Unlock()
	paused := terminal.GetWorkflowPaused() != nil
	if result == nil || (terminal == nil && result.State != app.RunState_RUN_STATE_STOPPED) || paused != (result.State == app.RunState_RUN_STATE_PAUSED) {
		result = &app.InvokeResponse{
			RunId:      r.runID,
			WorkflowId: r.appID,
			State:      app.RunState_RUN_STATE_FAILED,
			Status:     "FAILED",
			Error:      "Worker invocation failed",
		}
		terminal = nil
	} else if r.state == app.RunState_RUN_STATE_STOPPING {
		result.State, result.Status = app.RunState_RUN_STATE_STOPPED, "STOPPED"
		result.OutputsJson = nil
		if paused {
			terminal = nil
			result.PauseReasons, result.PausedNodes = nil, nil
		}
		if r.stopReason != "" {
			result.Error = r.stopReason
		} else if result.Error == "" {
			result.Error = "Stopped"
		}
	}
	if r.accepted != nil {
		result.TaskId = r.accepted.TaskId
		result.WorkflowId = r.accepted.WorkflowId
	}
	if result.State != app.RunState_RUN_STATE_PAUSED {
		terminal = r.finishedEvent(result, terminal)
	}
	r.state, r.result = result.State, result
	r.finishedAt = time.Now()
	r.appendLocked(terminal)
	close(r.done)
	r.cancel(nil)
}

func (r *RunSession) finishedEvent(result *app.InvokeResponse, terminal *app.ApplicationEvent) *app.ApplicationEvent {
	if terminal == nil {
		finished := &app.WorkflowFinished{Id: proto.String(r.runID), WorkflowId: proto.String(result.WorkflowId)}
		terminal = &app.ApplicationEvent{
			RunId:       r.runID,
			EventType:   "workflow_finished",
			TimestampMs: time.Now().UnixMilli(),
			Event:       &app.ApplicationEvent_WorkflowFinished{WorkflowFinished: finished},
		}
	}
	finished := terminal.GetWorkflowFinished()
	finished.Status = proto.String(strings.ReplaceAll(strings.ToLower(result.Status), "_", "-"))
	finished.OutputsJson = result.OutputsJson
	// An inline stop can replace success after the worker projected its terminal event.
	terminal.NullFields = nil
	if len(result.OutputsJson) == 0 {
		finished.FilesJson = []byte("[]")
		terminal.NullFields = append(terminal.NullFields, "outputs")
	}
	if result.Error != "" {
		finished.Error = proto.String(result.Error)
	} else {
		finished.Error = nil
		terminal.NullFields = append(terminal.NullFields, "error")
	}
	return terminal
}

func (r *RunSession) stream(ctx context.Context, after uint64, send func(*app.ApplicationEvent) error) error {
	for {
		r.mu.Lock()
		base := r.lastSeq - uint64(len(r.events))
		if after < base || after > r.lastSeq {
			r.mu.Unlock()
			return status.Error(codes.OutOfRange, "cursor outside replay window")
		}
		if after < r.lastSeq {
			event := r.events[after-base]
			r.mu.Unlock()
			if err := send(event); err != nil {
				return err
			}
			after = event.Seq
			continue
		}
		finished, changed := r.result != nil, r.changed
		r.mu.Unlock()
		if finished {
			return nil
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-changed:
		}
	}
}
