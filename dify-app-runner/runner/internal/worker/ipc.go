package worker

import (
	"encoding/binary"
	"errors"
	"io"
	"net"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"google.golang.org/protobuf/proto"
)

const (
	ipcVersion    = 1
	frameInvoke   = 0x01
	frameEvent    = 0x11
	frameResult   = 0x13
	maxFrameBytes = 4 << 20
	// Allow five seconds beyond the Python worker's 60-second alarm for IPC.
	invokeTimeout = 65 * time.Second
)

var ErrRequestTooLarge = errors.New("invoke request exceeds 4 MiB")

func marshalRequest(req *app.InvokeRequest) ([]byte, error) {
	// An inline request is a single frame, so the frame limit also bounds the entire request.
	size := proto.Size(req)
	if size > maxFrameBytes {
		return nil, ErrRequestTooLarge
	}
	header := make([]byte, 6, 6+size)
	header[0], header[1] = ipcVersion, frameInvoke
	binary.BigEndian.PutUint32(header[2:], uint32(size))
	return proto.MarshalOptions{}.MarshalAppend(header, req)
}

func readFrame(r io.Reader) (byte, []byte, error) {
	var header [6]byte
	if _, err := io.ReadFull(r, header[:]); err != nil {
		return 0, nil, err
	}
	kind := header[1]
	size := binary.BigEndian.Uint32(header[2:])
	if header[0] != ipcVersion || (kind != frameEvent && kind != frameResult) || size > maxFrameBytes {
		return 0, nil, errors.New("invalid worker frame")
	}
	data := make([]byte, size)
	_, err := io.ReadFull(r, data)
	return kind, data, err
}

func (p *Pool) Invoke(req *app.InvokeRequest, emit func(*app.ApplicationEvent)) (*app.InvokeResponse, error) {
	frame, err := marshalRequest(req)
	if err != nil {
		return nil, err
	}
	conn, err := net.DialTimeout("unix", p.socket, time.Second)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	if err := conn.SetDeadline(time.Now().Add(invokeTimeout)); err != nil {
		return nil, err
	}
	if _, err := conn.Write(frame); err != nil {
		return nil, err
	}
	for {
		kind, data, err := readFrame(conn)
		if err != nil {
			return nil, err
		}
		if kind == frameResult {
			var response app.InvokeResponse
			if err := proto.Unmarshal(data, &response); err != nil {
				return nil, err
			}
			if response.RunId != req.RunId || (response.State != app.RunState_RUN_STATE_SUCCEEDED && response.State != app.RunState_RUN_STATE_FAILED) {
				return nil, errors.New("invalid worker result")
			}
			return &response, nil
		}
		var msg app.ApplicationEvent
		if err := proto.Unmarshal(data, &msg); err != nil {
			return nil, err
		}
		if msg.RunId != req.RunId || msg.Event == nil {
			return nil, errors.New("invalid worker event")
		}
		emit(&msg)
	}
}
