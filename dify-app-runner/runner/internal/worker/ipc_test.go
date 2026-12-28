package worker

import (
	"bytes"
	"encoding/binary"
	"io"
	"net"
	"path/filepath"
	"testing"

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
	if _, err := marshalRequest(&app.InvokeRequest{InlineDsl: make([]byte, maxFrameBytes)}); err != ErrRequestTooLarge {
		t.Fatal("request limit must include protobuf overhead")
	}
}

func TestInvoke(t *testing.T) {
	pool := Pool{socket: filepath.Join(t.TempDir(), "worker.sock")}
	listener, err := net.Listen("unix", pool.socket)
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	req := &app.InvokeRequest{RunId: "x", InlineDsl: bytes.Repeat([]byte("a"), 256)}
	done := make(chan struct{})
	go func() {
		defer close(done)
		conn, err := listener.Accept()
		if err != nil {
			t.Error(err)
			return
		}
		defer conn.Close()
		frame := make([]byte, 6+proto.Size(req))
		if _, err := io.ReadFull(conn, frame); err != nil {
			t.Error(err)
			return
		}
		var decoded app.InvokeRequest
		if !bytes.Equal(frame[:6], []byte{1, 1, 0, 0, 1, 7}) || proto.Unmarshal(frame[6:], &decoded) != nil || !proto.Equal(req, &decoded) {
			t.Errorf("bad invoke frame %x", frame)
			return
		}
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
			if _, err := conn.Write(append(header, data...)); err != nil {
				t.Error(err)
				return
			}
		}
	}()
	var started bool
	response, err := pool.Invoke(req, func(event *app.ApplicationEvent) { started = event.GetWorkflowStarted() != nil })
	if err != nil {
		t.Fatal(err)
	}
	<-done
	if !started || response.State != app.RunState_RUN_STATE_SUCCEEDED {
		t.Fatalf("missing event or result: %v", response)
	}
}
