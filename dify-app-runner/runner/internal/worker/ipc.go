package worker

import (
	"context"
	"encoding/binary"
	"errors"
	"io"
	"net"
	"os"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"golang.org/x/sys/unix"
	"google.golang.org/protobuf/proto"
)

const (
	ipcVersion    = 1
	frameInvoke   = 0x01
	frameEvent    = 0x11
	frameResult   = 0x13
	frameStop     = 0x21
	frameTimeout  = 0x22
	maxFrameBytes = 4 << 20
	workerWait    = 2 * time.Second
	stopGrace     = 2 * time.Second
)

var ErrRequestTooLarge = errors.New("invoke request exceeds 4 MiB")

func MarshalRequest(req *app.InvokeRequest) ([]byte, error) {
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

// Pin the peer before sending any work. A numeric PID could be recycled during cancellation.
func peerPIDFD(conn *net.UnixConn, forkserver int) (int, error) {
	raw, err := conn.SyscallConn()
	if err != nil {
		return -1, err
	}
	var cred *unix.Ucred
	var socketErr error
	if err := raw.Control(func(fd uintptr) {
		cred, socketErr = unix.GetsockoptUcred(int(fd), unix.SOL_SOCKET, unix.SO_PEERCRED)
	}); err != nil {
		return -1, err
	}
	if socketErr != nil {
		return -1, socketErr
	}
	pid := int(cred.Pid)
	group, err := unix.Getpgid(pid)
	if err != nil || pid == forkserver || group != forkserver {
		return -1, errors.New("unexpected worker peer")
	}
	return unix.PidfdOpen(pid, 0)
}

func (p *Pool) Invoke(ctx context.Context, runID string, frame []byte, emit func(*app.ApplicationEvent)) (*app.InvokeResponse, error) {
	var conn *net.UnixConn
	select {
	case <-ctx.Done():
		return nil, context.Cause(ctx)
	case conn = <-p.workers:
		if conn == nil {
			return nil, net.ErrClosed
		}
	case <-time.After(workerWait):
		return nil, errors.New("no worker connected")
	}
	defer conn.Close()
	pidfd, err := peerPIDFD(conn, p.process.Pid)
	if err != nil {
		return nil, err
	}
	defer unix.Close(pidfd)
	written := make(chan error, 1)
	stopped := make(chan struct{})
	stop := context.AfterFunc(ctx, func() {
		defer close(stopped)
		deadline := time.Now().Add(stopGrace)
		conn.SetDeadline(deadline)
		// A stale idle socket can outlive its original PID. Only signal a peer
		// that was still connected after pidfd_open, or stalled during the write.
		if err := <-written; err != nil && !errors.Is(err, os.ErrDeadlineExceeded) {
			return
		}
		kind := byte(frameStop)
		if errors.Is(context.Cause(ctx), context.DeadlineExceeded) {
			kind = frameTimeout
		}
		conn.Write([]byte{ipcVersion, kind, 0, 0, 0, 0})
		waitForExit(conn, pidfd, deadline)
	})
	defer func() {
		if !stop() {
			<-stopped
		}
	}()
	_, err = conn.Write(frame)
	written <- err
	if err != nil {
		return nil, err
	}
	return readResponse(conn, runID, emit)
}

func waitForExit(conn *net.UnixConn, pidfd int, deadline time.Time) {
	for {
		remaining := max(0, time.Until(deadline).Milliseconds())
		n, err := unix.Poll([]unix.PollFd{{Fd: int32(pidfd), Events: unix.POLLIN}}, int(remaining))
		if err == unix.EINTR {
			continue
		}
		if n == 0 {
			conn.Close()
			unix.PidfdSendSignal(pidfd, unix.SIGKILL, nil, 0)
		}
		return
	}
}

func readResponse(conn io.Reader, runID string, emit func(*app.ApplicationEvent)) (*app.InvokeResponse, error) {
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
			if response.RunId != runID {
				return nil, errors.New("invalid worker result")
			}
			switch response.State {
			case app.RunState_RUN_STATE_SUCCEEDED, app.RunState_RUN_STATE_FAILED, app.RunState_RUN_STATE_STOPPED:
				return &response, nil
			default:
				return nil, errors.New("invalid terminal state")
			}
		}
		var msg app.ApplicationEvent
		if err := proto.Unmarshal(data, &msg); err != nil {
			return nil, err
		}
		if msg.RunId != runID || msg.Event == nil {
			return nil, errors.New("invalid worker event")
		}
		emit(&msg)
	}
}
