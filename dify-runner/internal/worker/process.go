// Package worker owns private IPC with one-shot Graphon processes.
package worker

import (
	"bufio"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"net"
	"strconv"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"github.com/langgenius/dify/dify-runner/internal/audit"
	"google.golang.org/grpc/codes"
	"google.golang.org/protobuf/proto"
)

type frame struct {
	Type    string          `json:"type"`
	Payload json.RawMessage `json:"payload"`
}

func (p *Pool) Run(ctx context.Context, req *app.InvokeRequest, bundle []byte, emit func(string, []byte), seal func() error) ([]byte, error) {
	job := &app.InvokeRequest{
		AppId: req.AppId, RevisionId: req.RevisionId, InlineDsl: req.InlineDsl,
		RootNodeId: req.RootNodeId, InputsJson: req.InputsJson, RunId: req.RunId,
		DetailView: req.DetailView,
	}
	if p.Hosted() {
		job.RunToken = req.RunToken
		job.TargetNodeId = req.TargetNodeId
		job.CallDepth = req.CallDepth
		job.EvaluationTaskId = req.EvaluationTaskId
		job.CaptureAgentEvaluationTrace = req.CaptureAgentEvaluationTrace
		job.ExecutionMode, job.TriggerDeliveryId = req.ExecutionMode, req.TriggerDeliveryId
		job.ConversationId, job.ParentMessageId, job.Query = req.ConversationId, req.ParentMessageId, req.Query
		job.FilesJson = req.FilesJson
		job.ConnectionContextJson = req.ConnectionContextJson
		job.ExtrasJson = req.ExtrasJson
		if req.RevisionId != "" {
			job.Actor = &app.ActorContext{
				TenantId:      req.Actor.GetTenantId(),
				EnvironmentId: req.Actor.GetEnvironmentId(),
				UserId:        req.Actor.GetUserId(),
				UserFrom:      req.Actor.GetUserFrom(),
				InvokeFrom:    req.Actor.GetInvokeFrom(),
			}
			job.Generation = req.Generation
			job.AllowPause, job.PauseBeforeStart = req.AllowPause, req.PauseBeforeStart
		}
		if p.runnerID != "" || p.endpoint != "" || p.epoch != 0 {
			job.Metadata = map[string]string{
				"runner_id":       p.runnerID,
				"runner_endpoint": p.endpoint,
				"runner_epoch":    strconv.FormatInt(p.epoch, 10),
			}
			if deadline, ok := ctx.Deadline(); ok {
				job.Metadata["runner_timeout_seconds"] = strconv.FormatInt(max(1, int64(time.Until(deadline)/time.Second)+1), 10)
			}
		}
	}
	if audit.Sampled(req.RunId) {
		if job.Metadata == nil {
			job.Metadata = make(map[string]string)
		}
		job.Metadata["audit"] = "1"
	}
	if p.asyncFinish {
		if job.Metadata == nil {
			job.Metadata = make(map[string]string)
		}
		job.Metadata["async_finish"] = "1"
	}
	input, err := proto.Marshal(job)
	if err != nil {
		return nil, err
	}
	if len(input)+len(bundle) > 8<<20 {
		return nil, errors.New("resolved worker request too large")
	}
	acquire := audit.Begin(ctx, "runner", "worker_acquire", req.RunId, nil)
	conn, err := (&net.Dialer{}).DialContext(ctx, "unix", p.socket)
	if err != nil {
		acquire.End(err)
		return nil, errors.New("worker pool unavailable")
	}
	defer conn.Close()
	if deadline, ok := ctx.Deadline(); ok {
		conn.SetDeadline(deadline)
	}
	// Separate private host data from caller-controlled InvokeRequest fields.
	header := binary.BigEndian.AppendUint32(nil, uint32(len(input)))
	header = binary.BigEndian.AppendUint32(header, uint32(len(bundle)))
	buffers := net.Buffers{header, input, bundle}
	if _, err := buffers.WriteTo(conn); err != nil {
		acquire.End(err)
		return nil, errors.New("worker request failed")
	}
	// Exactly one decision crosses the socket, whether cancellation or
	// normal completion wins. Leave time for bounded host settlement, and
	// forcefully kill any stuck child PID if settlement stalls past the deadline.
	conn.SetDeadline(time.Time{})
	var childPID atomic.Int64
	var finished atomic.Bool
	killStuck := func() {
		if finished.Load() {
			return
		}
		if pid := int(childPID.Load()); pid > 0 {
			_ = syscall.Kill(pid, syscall.SIGKILL)
		}
		conn.Close()
	}
	var killTimer *time.Timer
	var timerMu sync.Mutex
	defer func() {
		finished.Store(true)
		timerMu.Lock()
		if killTimer != nil {
			killTimer.Stop()
		}
		timerMu.Unlock()
	}()
	decide := sync.OnceFunc(func() {
		action := byte('C')
		switch seal() {
		case context.Canceled:
			action = 'S'
		case context.DeadlineExceeded:
			action = 'T'
		}
		conn.SetDeadline(time.Now().Add(12 * time.Second))
		timerMu.Lock()
		killTimer = time.AfterFunc(12*time.Second, killStuck)
		timerMu.Unlock()
		if _, err := conn.Write([]byte{action}); err != nil {
			killStuck()
		}
	})
	stop := context.AfterFunc(ctx, decide)
	defer stop()
	scanner := bufio.NewScanner(conn)
	// Allow a 4 MiB protobuf event plus base64 and JSON framing.
	scanner.Buffer(nil, 6<<20)
	outputs, runErr := readEvents(scanner, emit, decide, &childPID, acquire)
	if acquire != nil && acquire.PID == 0 {
		acquire.End(runErr)
	}
	if pid := childPID.Load(); pid > 0 {
		p.lastPID.Store(pid)
	}
	return outputs, runErr
}

func readEvents(scanner *bufio.Scanner, emit func(string, []byte), decide func(), childPID *atomic.Int64, acquire *audit.Call) ([]byte, error) {
	var result struct {
		Outputs json.RawMessage `json:"outputs"`
		Error   string          `json:"error"`
	}
	for scanner.Scan() {
		var f frame
		if result.Outputs != nil || json.Unmarshal(scanner.Bytes(), &f) != nil || f.Payload == nil {
			return nil, errors.New("invalid worker frame")
		}
		switch f.Type {
		case "pid":
			var info struct {
				PID int64 `json:"pid"`
			}
			if json.Unmarshal(f.Payload, &info) == nil && info.PID > 0 {
				childPID.Store(info.PID)
				if acquire != nil {
					acquire.PID = info.PID
					acquire.End(nil)
				}
			}
		case "rpc_timing":
			if acquire != nil {
				workerTiming(acquire, f.Payload)
			}
		case "prepare":
			decide()
		case "workflow_stopped":
			return nil, context.Canceled
		case "workflow_paused":
			var pause struct {
				ID string `json:"pause_id"`
			}
			if json.Unmarshal(f.Payload, &pause) != nil || pause.ID == "" {
				return nil, errors.New("invalid pause response")
			}
			emit(f.Type, f.Payload)
			return nil, nil
		case "app_event", "partial_succeeded", "run_context", "worker_settled", "finish_request", "run_usage", "workflow_started", "node_started", "node_finished", "node_failed", "text_chunk":
			emit(f.Type, f.Payload)
		case "workflow_finished", "workflow_failed":
			if json.Unmarshal(f.Payload, &result) != nil {
				return nil, errors.New("invalid worker result")
			}
			if f.Type == "workflow_failed" {
				return nil, errors.New(result.Error)
			}
		default:
			return nil, errors.New("unknown worker event")
		}
	}
	if scanner.Err() != nil || result.Outputs == nil {
		return nil, errors.New("missing or oversized worker result")
	}
	return result.Outputs, nil
}

// Decode only numeric measurements and known RPC names from private IPC.
// Never forward a worker-supplied log message or trust its run identity.
func workerTiming(acquire *audit.Call, raw []byte) {
	var sample struct {
		Method                   string
		Code                     int
		Duration                 float64
		Request, Response, Batch int
		Attempt                  string
		Deadline                 float64
	}
	if json.Unmarshal(raw, &sample) != nil || sample.Code < 0 || sample.Code > 16 {
		return
	}
	switch sample.Method {
	case "StartRun", "BatchSaveNodeExecutions", "FinishRun":
		c := audit.Call{Audit: acquire.Audit, Role: "worker_client", Replica: acquire.Replica, Run: acquire.Run, PID: acquire.PID,
			Method: sample.Method, Duration: sample.Duration, Deadline: &sample.Deadline, RequestBytes: sample.Request,
			ResponseBytes: sample.Response, Batch: sample.Batch, Attempt: sample.Attempt, Status: codes.Code(sample.Code).String()}
		if sample.Code == 0 {
			c.Count = 1
		}
		c.Write()
	}
}
