package endpoint

import (
	"context"
	"log"
	"sync"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

// Redis is reached through the runtime host. Workers never receive database
// credentials and the application client never discovers a physical replica.
func (s *Server) hostContext(ctx context.Context) context.Context {
	return metadata.AppendToOutgoingContext(ctx, "x-inner-api-key", s.innerKey)
}

// One producer per execution, fenced by SQL admission. Never hold a session
// or server mutex during host I/O. Send only new text and immutable events.
type replayWriter struct {
	mu                sync.Mutex // serialize timer flushes with the producer, never taken by readers
	timer             *time.Timer
	bytes             int
	seq               uint64
	answer, reasoning int
	initialized       bool
	failed            bool
}

const (
	replayBatchSize  = 32
	replayBatchBytes = 256 << 10
	replayDelay      = 10 * time.Millisecond
)

// The admission snapshot must be readable before Start returns. Subsequent
// deltas can share a cursor commit, even when the producer goes idle.
func (s *Server) emit(r *session, kind string, payload []byte) {
	if !s.shared {
		r.emit(kind, payload)
		return
	}
	w := &r.writer
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.timer != nil && w.bytes+len(payload) >= replayBatchBytes {
		s.flush(r)
	}
	r.emit(kind, payload)
	if w.failed {
		return
	}
	if !w.initialized {
		s.publish(r, false)
		return
	}
	r.mu.Lock()
	n := r.state.LastSeq - w.seq
	r.mu.Unlock()
	if n == 0 {
		return
	}
	w.bytes += len(payload)
	if n >= replayBatchSize || w.bytes >= replayBatchBytes {
		s.flush(r)
	} else if w.timer == nil {
		w.timer = time.AfterFunc(replayDelay, func() {
			w.mu.Lock()
			defer w.mu.Unlock()
			if w.timer != nil {
				s.flush(r)
			}
		})
	}
}

// Called with writer.mu held. Drain before finish can evict pending events
// from the bounded ring or expose terminal state to a nonterminal flush.
func (s *Server) flush(r *session) {
	w := &r.writer
	if w.timer != nil {
		w.timer.Stop()
		w.timer = nil
	}
	w.bytes = 0
	s.publish(r, false)
}

func (s *Server) publish(r *session, terminal bool) {
	if !s.shared || r.writer.failed || !r.hostClaimed || r.identity == nil || r.identity.InternalSource == "preview" || r.identity.InternalSource == "free-node" {
		return
	}
	w := &r.writer
	r.mu.Lock()
	st := proto.Clone(r.state).(*app.RunStatusResponse)
	if !w.initialized {
		w.seq = st.LastSeq - uint64(len(r.events))
	}
	if w.initialized && st.LastSeq == w.seq {
		r.mu.Unlock()
		return
	}
	n := int(st.LastSeq - w.seq)
	if n > len(r.events) {
		r.mu.Unlock()
		return
	}
	events := r.events[len(r.events)-n:]
	r.mu.Unlock()
	update := &rt.ReplayUpdate{
		Key:      &rt.ReplayKey{TenantId: r.tenantID, AppId: r.appID, RunId: st.RunId, TaskId: st.TaskId},
		AfterSeq: w.seq, Terminal: terminal, TtlSeconds: uint32(s.timeout/time.Second) + 120,
	}
	for _, event := range events {
		raw, err := proto.Marshal(event)
		if err != nil {
			return
		}
		update.Events = append(update.Events, raw)
		if event.GetMessageReplace() != nil {
			update.ResetAnswer = true
		}
	}
	a, b := len(st.AccumulatedAnswer), len(st.AccumulatedReasoning)
	if update.ResetAnswer || a < w.answer {
		update.Answer, update.ResetAnswer = st.AccumulatedAnswer, true
	} else {
		update.Answer = st.AccumulatedAnswer[w.answer:]
	}
	update.Reasoning = st.AccumulatedReasoning[w.reasoning:]
	st.AccumulatedAnswer, st.AccumulatedReasoning = "", ""
	update.Status, _ = proto.Marshal(st)
	var err error
	for range 2 {
		ctx, cancel := context.WithTimeout(context.Background(), time.Second)
		_, err = s.execState.PublishReplay(s.hostContext(ctx), update)
		cancel()
		if err == nil || status.Code(err) == codes.AlreadyExists {
			break
		}
	}
	if err != nil {
		// Never silently splice together disjoint cursors, or block every
		// subsequent token on a Redis outage. SQL settlement remains available.
		w.failed = true
		log.Printf("replay unavailable run=%s code=%v", st.RunId, status.Code(err))
		if !w.initialized {
			r.cancel()
		}
		return
	}
	w.seq, w.answer, w.reasoning, w.initialized = st.LastSeq, a, b, true
	if r.published != nil {
		r.publishOnce.Do(func() { close(r.published) })
	}
}

func (s *Server) sharedStatus(ctx context.Context, req *app.GetRunStatusRequest) (*app.RunStatusResponse, error) {
	page, err := s.execState.ReadReplay(s.hostContext(ctx), &rt.ReplayQuery{
		Key: &rt.ReplayKey{TenantId: req.TenantId, AppId: req.AppId, RunId: req.RunId}, StatusOnly: true,
	})
	if err != nil {
		return nil, err
	}
	st := new(app.RunStatusResponse)
	if proto.Unmarshal(page.Status, st) != nil || st.TaskId != page.TaskId || st.RunId != req.RunId {
		return nil, status.Error(codes.DataLoss, "invalid replay status")
	}
	st.AccumulatedAnswer, st.AccumulatedReasoning = page.Answer, page.Reasoning
	return st, nil
}

func (s *Server) sharedStream(req *app.AttachStreamRequest, stream measuredStream) error {
	call := stream.call
	query := &rt.ReplayQuery{Key: &rt.ReplayKey{TenantId: req.TenantId, AppId: req.AppId, RunId: req.RunId}, AfterSeq: req.AfterSeq}
	ctx := s.hostContext(stream.Context())
	recheck := time.Now().Add(3 * time.Second)
	for {
		page, err := s.execState.ReadReplay(ctx, query)
		if call != nil {
			call.Reads++
		}
		if err != nil {
			return err
		}
		if req.ExpectedTaskId != "" && req.ExpectedTaskId != page.TaskId {
			return status.Error(codes.FailedPrecondition, "runner attempt mismatch")
		}
		if page.Expired {
			return status.Error(codes.OutOfRange, "cursor outside replay window; refresh run status")
		}
		query.Key.TaskId = page.TaskId
		for _, raw := range page.Events {
			ev := new(app.ApplicationEvent)
			if proto.Unmarshal(raw, ev) != nil || ev.TaskId != page.TaskId || ev.RunId != req.RunId || ev.Seq != query.AfterSeq+1 {
				return status.Error(codes.DataLoss, "invalid replay event")
			}
			if err := sendEvent(ev, stream); err != nil {
				return err
			}
			query.AfterSeq++
		}
		if page.Terminal {
			return nil
		}
		if len(page.Events) == 0 {
			if call != nil {
				call.Empty++
			}
			// A dead executor cannot publish a terminal event. Recheck the
			// durable attempt periodically so an idle stream cannot hang forever.
			if time.Now().After(recheck) {
				st, err := s.sharedStatus(ctx, &app.GetRunStatusRequest{TenantId: req.TenantId, AppId: req.AppId, RunId: req.RunId})
				if err != nil {
					return err
				}
				if st.TaskId != page.TaskId || (st.Status != "RUNNING" && st.Status != "STOPPING") {
					return status.Error(codes.OutOfRange, "execution changed; refresh run status")
				}
				recheck = time.Now().Add(3 * time.Second)
			}
			start := time.Now()
			select {
			case <-ctx.Done():
				if call != nil {
					call.Wait += float64(time.Since(start)) / float64(time.Millisecond)
				}
				return ctx.Err()
			case <-time.After(100 * time.Millisecond):
			}
			if call != nil {
				call.Wait += float64(time.Since(start)) / float64(time.Millisecond)
			}
		}
	}
}
