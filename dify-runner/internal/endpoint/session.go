package endpoint

import (
	"context"
	"encoding/json"
	"slices"
	"strings"
	"sync"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/encoding/protojson"
	"google.golang.org/protobuf/proto"
)

// Events are immutable. A reader waits on changed without holding the lock
// during network writes, so slow or disconnected observers cannot block a run.
type session struct {
	tenantID          string
	appID             string
	revisionID        string
	runToken          string
	identity          *rt.RunIdentity
	hostClaimed       bool
	admitted          chan struct{}
	published         chan struct{}
	publishOnce       sync.Once
	writer            replayWriter
	hostSettled       bool
	finishReq         *rt.FinishRunRequest
	resume            []byte
	resumed           bool
	pauseID           string
	formID            string
	formNode          string
	formIDs           []string
	formNodes         []string
	partialSucceeded  bool
	exceptionsCount   int64
	totalTokens       int64
	totalSteps        int64
	countedSteps      int64
	hasReportedSteps  bool
	startedAt         time.Time
	createdAt         int64
	finishedAt        int64
	elapsedTime       float64
	metadataJSON      []byte
	cancel            context.CancelFunc
	mu                sync.Mutex
	state             *app.RunStatusResponse
	answer, reasoning strings.Builder
	events            []*app.ApplicationEvent
	replayBytes       int
	changed           chan struct{}
	done              chan struct{}
	sealed            bool
	termination       error
}

var payloadMarshaler = protojson.MarshalOptions{UseProtoNames: true}

func innerEventMessage(ev *app.ApplicationEvent) proto.Message {
	ref := ev.ProtoReflect()
	oneof := ref.Descriptor().Oneofs().ByName("event")
	if oneof == nil {
		return nil
	}
	fd := ref.WhichOneof(oneof)
	if fd == nil {
		return nil
	}
	return ref.Get(fd).Message().Interface()
}

func appendChunk(buf *strings.Builder, previous, text string) string {
	if buf.Len() == 0 {
		buf.WriteString(previous)
	}
	buf.WriteString(text)
	return buf.String()
}

func (r *session) appendLocked(kind string, payload []byte) {
	if kind == "app_event" {
		var envelope struct {
			PB []byte `json:"pb"`
		}
		if json.Unmarshal(payload, &envelope) != nil || len(envelope.PB) == 0 {
			return
		}
		var decoded app.ApplicationEvent
		if proto.Unmarshal(envelope.PB, &decoded) != nil || decoded.Event == nil {
			return
		}
		r.state.LastSeq++
		decoded.RunId = r.state.RunId
		decoded.Seq = r.state.LastSeq
		decoded.TimestampMs = time.Now().UnixMilli()
		decoded.TaskId = r.state.TaskId
		decoded.ConversationId = r.state.ConversationId
		decoded.MessageId = r.state.MessageId
		switch body := decoded.Event.(type) {
		case *app.ApplicationEvent_NodeStarted:
			r.countedSteps++
			r.state.ActiveNodeIds = append(r.state.ActiveNodeIds, body.NodeStarted.GetNodeId())
		case *app.ApplicationEvent_NodeFinished:
			if i := slices.Index(r.state.ActiveNodeIds, body.NodeFinished.GetNodeId()); i >= 0 {
				r.state.ActiveNodeIds = slices.Delete(r.state.ActiveNodeIds, i, i+1)
			}
		case *app.ApplicationEvent_TextChunk:
			r.state.AccumulatedAnswer = appendChunk(&r.answer, r.state.AccumulatedAnswer, body.TextChunk.GetText())
		case *app.ApplicationEvent_Message:
			r.state.AccumulatedAnswer = appendChunk(&r.answer, r.state.AccumulatedAnswer, body.Message.GetAnswer())
			if decoded.CreatedAt == nil {
				if r.createdAt == 0 {
					r.createdAt = decoded.TimestampMs / 1000
				}
				decoded.CreatedAt = proto.Int64(r.createdAt)
			}
		case *app.ApplicationEvent_MessageReplace:
			r.answer.Reset()
			r.state.AccumulatedAnswer = body.MessageReplace.GetAnswer()
			if decoded.CreatedAt == nil {
				if r.createdAt == 0 {
					r.createdAt = decoded.TimestampMs / 1000
				}
				decoded.CreatedAt = proto.Int64(r.createdAt)
			}
		case *app.ApplicationEvent_MessageEnd, *app.ApplicationEvent_MessageFile:
			if decoded.CreatedAt == nil {
				if r.createdAt == 0 {
					r.createdAt = decoded.TimestampMs / 1000
				}
				decoded.CreatedAt = proto.Int64(r.createdAt)
			}
		case *app.ApplicationEvent_ReasoningChunk:
			r.state.AccumulatedReasoning = appendChunk(&r.reasoning, r.state.AccumulatedReasoning, body.ReasoningChunk.GetReasoning())
		}
		decoded.PayloadJson = nil
		r.recordLocked(&decoded)
		return
	}
	r.state.LastSeq++
	event := &app.ApplicationEvent{
		RunId: r.state.RunId, Seq: r.state.LastSeq, EventType: kind,
		PayloadJson: payload, TimestampMs: time.Now().UnixMilli(),
		TaskId: r.state.TaskId, ConversationId: r.state.ConversationId, MessageId: r.state.MessageId,
	}
	switch kind {
	case "workflow_paused":
		rawReasons := make([]json.RawMessage, 0, len(r.state.PauseReasons))
		for _, pr := range r.state.PauseReasons {
			rawReasons = append(rawReasons, pr.PayloadJson)
		}
		reasons, _ := json.Marshal(rawReasons)
		steps := r.countedSteps
		if r.hasReportedSteps {
			steps = r.totalSteps
		}
		paused := &app.WorkflowPaused{
			WorkflowRunId: &event.RunId,
			Status:        proto.String("paused"),
			PauseId:       proto.String(r.pauseID),
			ReasonsJson:   reasons,
			CreatedAt:     proto.Int64(r.createdAt),
			ElapsedTime:   proto.Float64(r.elapsedTime),
			TotalTokens:   proto.Int64(r.totalTokens),
			TotalSteps:    proto.Int64(steps),
		}
		if r.formID != "" {
			paused.FormId = proto.String(r.formID)
			if len(r.formNodes) > 0 {
				paused.PausedNodes = slices.Clone(r.formNodes)
			} else if r.formNode != "" {
				paused.PausedNodes = []string{r.formNode}
			}
		}
		event.Event = &app.ApplicationEvent_WorkflowPaused{WorkflowPaused: paused}
	case "workflow_started":
		created := event.TimestampMs / 1000
		if r.createdAt > 0 {
			created = r.createdAt
		}
		start := &app.WorkflowStarted{Id: &event.RunId, Reason: proto.String("initial"), CreatedAt: proto.Int64(created)}
		if r.resumed {
			start.Reason = proto.String("resumption")
		}
		if r.revisionID != "" {
			start.WorkflowId = proto.String(r.revisionID)
		}
		event.Event = &app.ApplicationEvent_WorkflowStarted{WorkflowStarted: start}
	case "workflow_finished", "workflow_failed", "workflow_stopped":
		endStatus := strings.ReplaceAll(strings.ToLower(r.state.Status), "_", "-")
		steps := r.countedSteps
		if r.hasReportedSteps {
			steps = r.totalSteps
		}
		end := &app.WorkflowFinished{
			Id:              &event.RunId,
			Status:          proto.String(endStatus),
			OutputsJson:     r.state.OutputsJson,
			CreatedAt:       proto.Int64(r.createdAt),
			FinishedAt:      proto.Int64(r.finishedAt),
			ElapsedTime:     proto.Float64(r.elapsedTime),
			TotalTokens:     proto.Int64(r.totalTokens),
			TotalSteps:      proto.Int64(steps),
			ExceptionsCount: proto.Int64(r.exceptionsCount),
		}
		if r.revisionID != "" {
			end.WorkflowId = proto.String(r.revisionID)
		}
		if r.state.Error != "" {
			end.Error = proto.String(r.state.Error)
		}
		if len(r.state.OutputsJson) == 0 {
			event.NullFields = append(event.NullFields, "outputs")
		}
		event.Event = &app.ApplicationEvent_WorkflowFinished{WorkflowFinished: end}
	case "node_started", "node_finished", "node_failed":
		node := new(app.NodeEvent)
		if json.Unmarshal(payload, node) == nil {
			if kind == "node_started" {
				r.countedSteps++
				r.state.ActiveNodeIds = append(r.state.ActiveNodeIds, node.GetNodeId())
				event.Event = &app.ApplicationEvent_NodeStarted{NodeStarted: node}
			} else {
				if i := slices.Index(r.state.ActiveNodeIds, node.GetNodeId()); i >= 0 {
					r.state.ActiveNodeIds = slices.Delete(r.state.ActiveNodeIds, i, i+1)
				}
				node.Status = proto.String("succeeded")
				if kind == "node_failed" {
					node.Status = proto.String("failed")
				}
				event.Event = &app.ApplicationEvent_NodeFinished{NodeFinished: node}
			}
		}
	case "text_chunk":
		text := new(app.TextEvent)
		if json.Unmarshal(payload, text) == nil {
			r.state.AccumulatedAnswer = appendChunk(&r.answer, r.state.AccumulatedAnswer, text.GetText())
			event.Event = &app.ApplicationEvent_TextChunk{TextChunk: text}
		}
	}
	r.recordLocked(event)
}

func (r *session) recordLocked(event *app.ApplicationEvent) {
	r.events = append(r.events, event)
	r.replayBytes += proto.Size(event)
	for len(r.events) > 512 || r.replayBytes > 4<<20 && len(r.events) > 1 {
		r.replayBytes -= proto.Size(r.events[0])
		r.events[0] = nil
		r.events = r.events[1:]
	}
	close(r.changed)
	r.changed = make(chan struct{})
}

func (r *session) emit(kind string, payload []byte) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if kind == "worker_settled" {
		r.hostSettled = true
		var outcome struct {
			Stopped bool `json:"stopped"`
		}
		if json.Unmarshal(payload, &outcome) == nil && outcome.Stopped {
			r.termination = context.Canceled
		}
		return
	}
	if kind == "finish_request" {
		var envelope struct {
			PB []byte `json:"pb"`
		}
		if json.Unmarshal(payload, &envelope) == nil && len(envelope.PB) > 0 {
			req := new(rt.FinishRunRequest)
			if proto.Unmarshal(envelope.PB, req) == nil {
				r.finishReq = req
			}
		}
		return
	}
	if kind == "workflow_paused" {
		var pause struct {
			ID    string   `json:"pause_id"`
			Form  string   `json:"form_id"`
			Node  string   `json:"node_id"`
			Forms []string `json:"form_ids"`
			Nodes []string `json:"paused_nodes"`
		}
		if json.Unmarshal(payload, &pause) == nil {
			r.pauseID = pause.ID
			r.formID, r.formNode = pause.Form, pause.Node
			r.formIDs, r.formNodes = pause.Forms, pause.Nodes
		}
		return
	}
	if kind == "run_usage" {
		var usage struct {
			TotalTokens int64           `json:"total_tokens"`
			TotalSteps  *int64          `json:"total_steps"`
			Metadata    json.RawMessage `json:"metadata"`
		}
		if json.Unmarshal(payload, &usage) == nil {
			if usage.TotalTokens > 0 {
				r.totalTokens = usage.TotalTokens
			}
			if usage.TotalSteps != nil && *usage.TotalSteps >= 0 {
				r.totalSteps = *usage.TotalSteps
				r.hasReportedSteps = true
			}
			if len(usage.Metadata) > 0 {
				r.metadataJSON = append([]byte(nil), usage.Metadata...)
			}
		}
		return
	}
	if kind == "partial_succeeded" {
		var partial struct {
			ExceptionsCount int64 `json:"exceptions_count"`
		}
		if json.Unmarshal(payload, &partial) == nil {
			r.partialSucceeded = true
			r.exceptionsCount = partial.ExceptionsCount
		}
		return
	}
	if kind == "run_context" {
		var ids struct {
			TaskID         string `json:"task_id"`
			ConversationID string `json:"conversation_id"`
			MessageID      string `json:"message_id"`
			Claimed        bool   `json:"claimed"`
		}
		if json.Unmarshal(payload, &ids) == nil {
			if !r.hostClaimed && (ids.Claimed || ids.TaskID != "") {
				r.hostClaimed = true
				if r.admitted != nil {
					close(r.admitted)
				}
			}
			if ids.TaskID != "" {
				r.state.TaskId = ids.TaskID
			}
			if ids.ConversationID != "" {
				r.state.ConversationId = ids.ConversationID
			}
			if ids.MessageID != "" {
				r.state.MessageId = ids.MessageID
			}
			if ids.MessageID != "" && r.createdAt == 0 {
				r.createdAt = time.Now().Unix()
			}
		}
		return
	}
	if r.state.Status == "RUNNING" {
		r.appendLocked(kind, payload)
	}
}

// Order Stop and the execution deadline against the worker's FinishRun.
// Once sealed, a later cancellation cannot change the host's decision.
func (r *session) seal(ctx context.Context) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	if !r.sealed {
		r.sealed = true
		r.termination = ctx.Err()
		if r.state.Status == "STOPPING" {
			r.termination = context.Canceled
		}
	}
	return r.termination
}

// unsettledOutcome checks whether a host-claimed run failed or stopped before Python settled it.
func (r *session) takeFinishRequest() *rt.FinishRunRequest {
	r.mu.Lock()
	defer r.mu.Unlock()
	req := r.finishReq
	r.finishReq = nil
	return req
}

func (r *session) markHostSettled() {
	r.mu.Lock()
	r.hostSettled = true
	r.mu.Unlock()
}

func (r *session) unsettledOutcome(err error) (string, string, bool) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if !r.hostClaimed || r.hostSettled || r.pauseID != "" {
		return "", "", false
	}
	switch {
	case r.termination == context.Canceled:
		errMsg := ""
		if err != nil && err != context.Canceled {
			errMsg = err.Error()
		}
		return "STOPPED", errMsg, true
	case r.termination == context.DeadlineExceeded:
		errMsg := "execution deadline exceeded"
		if err != nil && err != context.DeadlineExceeded && err.Error() != errMsg {
			errMsg += ": " + err.Error()
		}
		return "FAILED", errMsg, true
	case err != nil:
		return "FAILED", err.Error(), true
	default:
		return "", "", false
	}
}

func (r *session) finish(outputs []byte, err error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	now := time.Now()
	if r.createdAt == 0 {
		r.createdAt = now.Unix()
	}
	r.finishedAt = max(now.Unix(), r.createdAt)
	if !r.startedAt.IsZero() {
		r.elapsedTime = max(0, now.Sub(r.startedAt).Seconds())
	}
	if !r.hasReportedSteps {
		r.totalSteps = r.countedSteps
	}
	kind := "workflow_finished"
	switch {
	case r.termination == context.Canceled:
		r.state.Status, kind = "STOPPED", "workflow_stopped"
		if err != nil && err != context.Canceled {
			r.state.Error = err.Error()
		}
	case r.termination == context.DeadlineExceeded:
		r.state.Status, kind, r.state.Error = "FAILED", "workflow_failed", "execution deadline exceeded"
		if err != nil && err != context.DeadlineExceeded && err.Error() != r.state.Error {
			r.state.Error += ": " + err.Error()
		}
	case err != nil:
		r.state.Status, kind, r.state.Error = "FAILED", "workflow_failed", err.Error()
	case r.pauseID != "":
		r.state.Status, kind = "PAUSED", "workflow_paused"
		r.finishedAt = 0
		if len(r.formIDs) > 1 && len(r.formIDs) == len(r.formNodes) {
			r.state.PauseReasons = make([]*app.PauseReason, 0, len(r.formIDs))
			for idx, fid := range r.formIDs {
				nid := r.formNodes[idx]
				fields := map[string]string{
					"pause_id": r.pauseID, "type": "hitl_required",
					"form_id": fid, "node_id": nid, "form_version": "2",
				}
				reason, _ := json.Marshal(fields)
				r.state.PauseReasons = append(r.state.PauseReasons, &app.PauseReason{
					PauseType: "hitl_required", NodeId: nid, PayloadJson: reason,
				})
			}
			r.state.PausedNodes = slices.Clone(r.formNodes)
		} else {
			fields := map[string]string{"pause_id": r.pauseID, "type": "scheduled_pause"}
			if r.formID != "" {
				fields["type"], fields["form_id"], fields["node_id"], fields["form_version"] = "hitl_required", r.formID, r.formNode, "2"
			}
			reason, _ := json.Marshal(fields)
			r.state.PauseReasons = []*app.PauseReason{{PauseType: fields["type"], NodeId: r.formNode, PayloadJson: reason}}
			if len(r.formNodes) > 0 {
				r.state.PausedNodes = slices.Clone(r.formNodes)
			} else if r.formNode != "" {
				r.state.PausedNodes = []string{r.formNode}
			}
		}
	default:
		if r.partialSucceeded {
			r.state.Status = "PARTIAL_SUCCEEDED"
		} else {
			r.state.Status = "SUCCEEDED"
		}
		r.state.OutputsJson = outputs
	}
	r.state.ActiveNodeIds = nil
	r.state.State = app.RunState(app.RunState_value["RUN_STATE_"+r.state.Status])
	payload, _ := json.Marshal(struct {
		Status  string          `json:"status"`
		Outputs json.RawMessage `json:"outputs,omitempty"`
		Error   string          `json:"error,omitempty"`
		PauseID string          `json:"pause_id,omitempty"`
		FormID  string          `json:"form_id,omitempty"`
	}{r.state.Status, r.state.OutputsJson, r.state.Error, r.pauseID, r.formID})
	r.appendLocked(kind, payload)
	if r.state.MessageId != "" && (r.state.Status == "SUCCEEDED" || r.state.Status == "PARTIAL_SUCCEEDED" || r.state.Status == "STOPPED") {
		metaBytes := r.metadataJSON
		if len(metaBytes) == 0 {
			metaBytes = []byte(`{}`)
		}
		msgEnd := &app.ApplicationEvent{
			EventType: "message_end",
			CreatedAt: proto.Int64(r.createdAt),
			Event: &app.ApplicationEvent_MessageEnd{
				MessageEnd: &app.MessageEvent{
					Id:           proto.String(r.state.MessageId),
					MetadataJson: metaBytes,
				},
			},
		}
		if raw, merr := proto.Marshal(msgEnd); merr == nil {
			wrapped, _ := json.Marshal(map[string][]byte{"pb": raw})
			r.appendLocked("app_event", wrapped)
		}
	}
	if r.published == nil {
		close(r.done)
	}
}

func (r *session) invokeResponse() *app.InvokeResponse {
	r.mu.Lock()
	defer r.mu.Unlock()
	st := proto.Clone(r.state).(*app.RunStatusResponse)
	steps := r.countedSteps
	if r.hasReportedSteps {
		steps = r.totalSteps
	}
	resp := &app.InvokeResponse{
		RunId:          st.RunId,
		TaskId:         st.TaskId,
		WorkflowId:     st.WorkflowId,
		State:          st.State,
		Status:         st.Status,
		OutputsJson:    st.OutputsJson,
		Error:          st.Error,
		PauseReasons:   st.PauseReasons,
		PausedNodes:    st.PausedNodes,
		ConversationId: st.ConversationId,
		MessageId:      st.MessageId,
		Answer:         st.AccumulatedAnswer,
		MetadataJson:   append([]byte(nil), r.metadataJSON...),
		ElapsedTime:    proto.Float64(r.elapsedTime),
		TotalTokens:    proto.Int64(r.totalTokens),
		TotalSteps:     proto.Int64(steps),
		CreatedAt:      proto.Int64(r.createdAt),
	}
	if st.Status != "PAUSED" && r.finishedAt > 0 {
		resp.FinishedAt = proto.Int64(r.finishedAt)
	}
	return resp
}

func (r *session) snapshot() *app.RunStatusResponse {
	r.mu.Lock()
	defer r.mu.Unlock()
	return proto.Clone(r.state).(*app.RunStatusResponse)
}

type eventStream interface {
	Context() context.Context
	Send(*app.ApplicationEvent) error
}

func sendEvent(event *app.ApplicationEvent, stream eventStream) error {
	formats := metadata.ValueFromIncomingContext(stream.Context(), "x-dify-event-format")
	typed := len(formats) == 1 && formats[0] == "typed"
	if typed && len(event.PayloadJson) != 0 {
		event = proto.Clone(event).(*app.ApplicationEvent)
		event.PayloadJson = nil
	} else if !typed {
		if event.PayloadJson == nil && event.Event != nil {
			event = proto.Clone(event).(*app.ApplicationEvent)
			event.PayloadJson, _ = payloadMarshaler.Marshal(innerEventMessage(event))
		}
		if proto.Size(event) > 4<<20 {
			event = proto.Clone(event).(*app.ApplicationEvent)
			event.Event = nil
		}
	}
	return stream.Send(event)
}

func (r *session) stream(after uint64, stream eventStream) error {
	for {
		r.mu.Lock()
		last := r.state.LastSeq
		base := last - uint64(len(r.events))
		changed := r.changed
		if after < base || after > last {
			r.mu.Unlock()
			return status.Error(codes.OutOfRange, "cursor outside replay window; refresh run status")
		}
		if after < last {
			event := r.events[after-base]
			r.mu.Unlock()
			if err := sendEvent(event, stream); err != nil {
				return err
			}
			after++
		} else {
			r.mu.Unlock()
			select {
			case <-changed:
			case <-r.done:
				// The final event and done may become visible together.
				if after == r.snapshot().LastSeq {
					return nil
				}
			case <-stream.Context().Done():
				return stream.Context().Err()
			}
		}
	}
}
