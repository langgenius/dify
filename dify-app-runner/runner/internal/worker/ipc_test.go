package worker

import (
	"bytes"
	"context"
	"encoding/binary"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"google.golang.org/protobuf/proto"
)

func TestFrameLimits(t *testing.T) {
	for _, frame := range [][]byte{
		{1, 0x11, 0},
		{2, 0x11, 0, 0, 0, 0},
		{1, 0x01, 0, 0, 0, 0},
		{1, 0x13, 0, 0, 0, 2, 3},
		{1, 0x11, 0, 64, 0, 1},
	} {
		if _, _, err := readFrame(bytes.NewReader(frame)); err == nil {
			t.Errorf("accepted invalid frame %x", frame)
		}
	}
	if _, err := MarshalRequest(&app.InvokeRequest{InlineDsl: make([]byte, maxFrameBytes)}); err != ErrRequestTooLarge {
		t.Fatal("request limit must include protobuf overhead")
	}
}

func TestInvoke(t *testing.T) {
	req := &app.InvokeRequest{RunId: "x", InlineDsl: bytes.Repeat([]byte("a"), 256)}
	frame, err := MarshalRequest(req)
	if err != nil {
		t.Fatal(err)
	}
	var decoded app.InvokeRequest
	if !bytes.Equal(frame[:6], []byte{1, 1, 0, 0, 1, 7}) || proto.Unmarshal(frame[6:], &decoded) != nil || !proto.Equal(req, &decoded) {
		t.Fatalf("bad invoke frame %x", frame)
	}
	var frames bytes.Buffer
	for _, msg := range []proto.Message{
		&app.ApplicationEvent{RunId: "x", Event: &app.ApplicationEvent_WorkflowStarted{WorkflowStarted: &app.WorkflowStarted{}}},
		&app.InvokeResponse{RunId: "x", State: app.RunState_RUN_STATE_SUCCEEDED},
	} {
		kind := byte(0x11)
		if _, ok := msg.(*app.InvokeResponse); ok {
			kind = 0x13
		}
		data, err := proto.Marshal(msg)
		if err != nil {
			t.Error(err)
			return
		}
		header := binary.BigEndian.AppendUint32([]byte{1, kind}, uint32(len(data)))
		frames.Write(append(header, data...))
	}
	var started bool
	reader, writer := net.Pipe()
	defer reader.Close()
	go func() {
		defer writer.Close()
		if _, err := frames.WriteTo(writer); err != nil {
			t.Errorf("write frames: %v", err)
		}
	}()
	response, err := readResponse(reader, Job{RunID: req.RunId, Emit: func(event *app.ApplicationEvent) { started = event.GetWorkflowStarted() != nil }})
	if err != nil {
		t.Fatal(err)
	}
	if !started || response.State != app.RunState_RUN_STATE_SUCCEEDED {
		t.Fatalf("missing event or result: %v", response)
	}
}

func TestRejectUnboundChatEvents(t *testing.T) {
	job := Job{RunID: "run", messageID: "chat", Emit: func(*app.ApplicationEvent) { t.Fatal("unbound event published") }}
	message := &app.ApplicationEvent_Message{Message: &app.MessageEvent{}}
	for _, event := range []*app.ApplicationEvent{
		{MessageId: "other", CreatedAt: proto.Int64(1), Event: message},
		{MessageId: "chat", CreatedAt: proto.Int64(1), RunId: "other", Event: message},
		{MessageId: "chat", CreatedAt: proto.Int64(1), Event: &app.ApplicationEvent_NodeStarted{NodeStarted: &app.NodeEvent{}}},
	} {
		var conn frameConn
		conn.send(t, frameEvent, event)
		if _, err := readResponse(&conn, job); err == nil {
			t.Fatal("accepted unbound event", event)
		}
	}
}

func TestCancelWhileWaitingForWorker(t *testing.T) {
	var pool Pool
	for _, cause := range []error{context.Canceled, context.DeadlineExceeded} {
		ctx, cancel := context.WithCancelCause(t.Context())
		cancel(cause)
		if _, err := pool.Invoke(ctx, Job{RunID: "run"}); err != cause {
			t.Fatalf("expected %v, got %v", cause, err)
		}
	}
}

func TestStalledWorker(t *testing.T) {
	if path := os.Getenv("TEST_WORKER_SOCKET"); path != "" {
		conn, err := net.Dial("unix", path)
		if err != nil {
			t.Fatal(err)
		}
		defer conn.Close()
		var data [12]byte
		if _, err := io.ReadFull(conn, data[:]); err != nil {
			t.Fatal(err)
		}
		if data != [12]byte{1, 1, 0, 0, 0, 0, 1, 0x22, 0, 0, 0, 0} {
			t.Fatalf("unexpected frames: %x", data)
		}
		time.Sleep(30 * time.Second)
		return
	}
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: filepath.Join(t.TempDir(), "worker.sock"), Net: "unix"})
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	if err := listener.SetDeadline(time.Now().Add(5 * time.Second)); err != nil {
		t.Fatal(err)
	}
	start := func(cmd *exec.Cmd, group int) {
		t.Helper()
		cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true, Pgid: group}
		if err := cmd.Start(); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() {
			_ = cmd.Process.Kill()
			_ = cmd.Wait()
		})
	}
	parent := exec.Command("sleep", "30")
	start(parent, 0)
	sibling := exec.Command("sleep", "30")
	start(sibling, parent.Process.Pid)
	child := exec.Command(os.Args[0], "-test.run=^TestStalledWorker$")
	child.Env = append(os.Environ(), "TEST_WORKER_SOCKET="+listener.Addr().String())
	start(child, parent.Process.Pid)
	conn, err := listener.AcceptUnix()
	if err != nil {
		t.Fatal(err)
	}
	pool := Pool{process: parent.Process, workers: make(chan *net.UnixConn)}
	ctx, cancel := context.WithCancelCause(t.Context())
	go func() {
		pool.workers <- conn
		cancel(context.DeadlineExceeded)
	}()
	if _, err := pool.Invoke(ctx, Job{RunID: "run", Frame: []byte{1, 1, 0, 0, 0, 0}}); err == nil {
		t.Fatal("stalled worker succeeded")
	}
	if err := child.Wait(); err == nil || child.ProcessState.Sys().(syscall.WaitStatus).Signal() != syscall.SIGKILL {
		t.Fatalf("worker exit: %v", err)
	}
	for _, cmd := range []*exec.Cmd{parent, sibling} {
		// Signal 0 would also succeed for a killed but unreaped sibling.
		if pid, err := syscall.Wait4(cmd.Process.Pid, nil, syscall.WNOHANG, nil); err != nil || pid != 0 {
			t.Fatalf("unrelated process exited: pid=%d err=%v", pid, err)
		}
	}
}
