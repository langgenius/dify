// Package audit emits only UUIDs, fixed labels and measurements. Never serialize
// a request, metadata, event, or error into a record.
package audit

import (
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"os"
	"regexp"
	"strconv"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

var percent, _ = strconv.Atoi(os.Getenv("APP_RUNNER_AUDIT_PERCENT"))
var replica, _ = os.Hostname()
var uuid = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)

func Sampled(id string) bool {
	if percent <= 0 || percent > 100 || !uuid.MatchString(id) {
		return false
	}
	sum := sha256.Sum256([]byte(id))
	return int(binary.BigEndian.Uint32(sum[:4])%100) < percent
}

type Call struct {
	start         time.Time
	Audit         string   `json:"audit"`
	Role          string   `json:"role"`
	Replica       string   `json:"replica"`
	Run           string   `json:"run_id"`
	Attempt       string   `json:"attempt,omitempty"`
	Method        string   `json:"method"`
	Status        string   `json:"status"`
	Duration      float64  `json:"duration_ms"`
	Deadline      *float64 `json:"deadline_ms,omitempty"`
	First         *float64 `json:"first_ms,omitempty"`
	Terminal      *float64 `json:"terminal_ms,omitempty"`
	RequestBytes  int      `json:"request_bytes"`
	ResponseBytes int      `json:"response_bytes"`
	Count         int      `json:"count"`
	Batch         int      `json:"batch_size,omitempty"`
	Reads         int      `json:"reads,omitempty"`
	Empty         int      `json:"empty_pages,omitempty"`
	Wait          float64  `json:"poll_wait_ms,omitempty"`
	Queue         *float64 `json:"queue_wait_ms,omitempty"`
	PID           int64    `json:"pid,omitempty"`
}

func MS(d time.Duration) float64 { return float64(d) / float64(time.Millisecond) }

func Begin(ctx context.Context, role, method, id string, req proto.Message) *Call {
	if !Sampled(id) {
		return nil
	}
	c := &Call{start: time.Now(), Audit: "runner_rpc", Role: role, Replica: replica, Method: method, Run: id, RequestBytes: proto.Size(req)}
	if deadline, ok := ctx.Deadline(); ok {
		ms := MS(time.Until(deadline))
		c.Deadline = &ms
	}
	return c
}

func (c *Call) End(err error) {
	if c == nil {
		return
	}
	c.Duration = MS(time.Since(c.start))
	c.Status = status.Code(err).String()
	if err == context.Canceled || err == context.DeadlineExceeded {
		c.Status = status.FromContextError(err).Code().String()
	}
	c.Write()
}

func (c *Call) Write() {
	if !uuid.MatchString(c.Attempt) {
		c.Attempt = ""
	}
	if data, err := json.Marshal(c); err == nil {
		fmt.Fprintln(os.Stderr, string(data))
	}
}

func (c *Call) Response(m proto.Message) {
	if c == nil {
		return
	}
	c.Count++
	c.ResponseBytes += proto.Size(m)
	if resp, ok := m.(*app.InvokeResponse); ok {
		c.Attempt = resp.TaskId
	}
	if e, ok := m.(*app.ApplicationEvent); ok {
		ms := MS(time.Since(c.start))
		if c.First == nil {
			c.First = &ms
			c.Attempt = e.TaskId
		}
		if e.GetWorkflowFinished() != nil || e.GetWorkflowPaused() != nil {
			c.Terminal = &ms
		}
		switch e.EventType {
		case "workflow_failed", "workflow_stopped", "workflow_finished", "workflow_paused":
			c.Terminal = &ms
		}
	}
}

// Client measures each replay attempt independently, including retries.
func Client(ctx context.Context, method string, req, reply any, cc *grpc.ClientConn, invoke grpc.UnaryInvoker, opts ...grpc.CallOption) error {
	var c *Call
	switch r := req.(type) {
	case *rt.ReplayUpdate:
		c = Begin(ctx, "runner_client", "PublishReplay", r.Key.GetRunId(), r)
		if c != nil {
			c.Batch = len(r.Events)
			c.Attempt = r.Key.GetTaskId()
		}
	case *rt.ReplayQuery:
		c = Begin(ctx, "runner_client", "ReadReplay", r.Key.GetRunId(), r)
		if c != nil {
			c.Attempt = r.Key.GetTaskId()
		}
	case *rt.FinishRunRequest:
		c = Begin(ctx, "runner_client", "FinishRun", r.RunId, r)
		if c != nil {
			c.Attempt = r.Identity.GetAttemptId()
		}
	}
	err := invoke(ctx, method, req, reply, cc, opts...)
	if c != nil && err == nil {
		c.Response(reply.(proto.Message))
		if page, ok := reply.(*rt.ReplayPage); ok {
			c.Batch = len(page.Events)
			c.Attempt = page.TaskId
		}
	}
	c.End(err)
	return err
}
