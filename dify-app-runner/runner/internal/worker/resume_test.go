package worker

import (
	"bytes"
	"encoding/binary"
	"net"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

type frameConn struct {
	net.Conn
	in, out bytes.Buffer
}

func (c *frameConn) Read(p []byte) (int, error)  { return c.in.Read(p) }
func (c *frameConn) Write(p []byte) (int, error) { return c.out.Write(p) }
func (c *frameConn) SetDeadline(time.Time) error { return nil }

func (c *frameConn) send(t *testing.T, kind byte, msg proto.Message) {
	t.Helper()
	data, err := proto.Marshal(msg)
	if err != nil {
		t.Fatal(err)
	}
	c.in.Write(binary.BigEndian.AppendUint32([]byte{1, kind}, uint32(len(data))))
	c.in.Write(data)
}

func TestResumeFrameAndAdmission(t *testing.T) {
	req := &app.ResumeRunRequest{RunId: "run", AttemptId: "attempt", PauseId: "pause"}
	frame, err := MarshalResume(req)
	var decoded app.ResumeRunRequest
	if err != nil || !bytes.Equal(frame[:2], []byte{1, 3}) || int(binary.BigEndian.Uint32(frame[2:])) != len(frame)-6 ||
		proto.Unmarshal(frame[6:], &decoded) != nil || !proto.Equal(req, &decoded) {
		t.Fatal(frame, err)
	}
	if _, err := MarshalResume(&app.ResumeRunRequest{ResumePayloadJson: make([]byte, maxFrameBytes)}); err != ErrRequestTooLarge {
		t.Fatal(err)
	}
	var conn frameConn
	var accepted *app.RunStatusResponse
	job := Job{RunID: "run", Frame: frame, Accept: func(info *app.RunStatusResponse) { accepted = info }}
	conn.send(t, frameReject, &app.StreamError{Status: proto.Int32(int32(codes.Aborted))})
	if err := readAdmission(&conn, &job); status.Code(err) != codes.Aborted || accepted != nil {
		t.Fatal(err, accepted)
	}
	for _, seq := range []uint64{0, 1 << 63} {
		conn.send(t, frameAccepted, &app.RunStatusResponse{RunId: "run", LastSeq: seq})
		if err := readAdmission(&conn, &job); err == nil || accepted != nil {
			t.Fatal("invalid cursor accepted", seq)
		}
	}
	conn.send(t, frameAccepted, &app.RunStatusResponse{RunId: "run", LastSeq: 42})
	if err := readAdmission(&conn, &job); err != nil || accepted.GetLastSeq() != 42 {
		t.Fatal(err, accepted)
	}
}

func TestHostedCommitAndPause(t *testing.T) {
	resume, err := MarshalResume(&app.ResumeRunRequest{RunId: "run"})
	if err != nil {
		t.Fatal(err)
	}
	paused := &app.ApplicationEvent{RunId: "run", Event: &app.ApplicationEvent_WorkflowPaused{WorkflowPaused: &app.WorkflowPaused{}}}
	for _, job := range []Job{{RunID: "run", Frame: resume}, {RunID: "run", Bundle: "bundle"}} {
		var conn frameConn
		var emitted *app.ApplicationEvent
		job.Emit = func(e *app.ApplicationEvent) { emitted = e }
		conn.send(t, frameEvent, paused)
		if _, err := readResponse(&conn, job); err == nil || emitted != nil {
			t.Fatal("published pause before prepare")
		}
		job.Commit = func() (uint64, bool) { return 0x0102030405060708, true }
		conn.send(t, framePrepare, nil)
		conn.send(t, frameEvent, paused)
		conn.send(t, frameResult, &app.InvokeResponse{RunId: "run", State: app.RunState_RUN_STATE_PAUSED})
		result, err := readResponse(&conn, job)
		if err != nil || result.State != app.RunState_RUN_STATE_PAUSED || !proto.Equal(paused, emitted) ||
			!bytes.Equal(conn.out.Bytes(), []byte{1, 0x20, 0, 0, 0, 8, 1, 2, 3, 4, 5, 6, 7, 8}) {
			t.Fatal(result, err, emitted, conn.out.Bytes())
		}
		conn.out.Reset()
		job.Commit = func() (uint64, bool) { return 0, false }
		conn.send(t, framePrepare, nil)
		conn.send(t, frameResult, &app.InvokeResponse{RunId: "run", State: app.RunState_RUN_STATE_STOPPED})
		if _, err := readResponse(&conn, job); err != nil || conn.out.Len() != 0 {
			t.Fatal(err, conn.out.Bytes())
		}
	}
}
