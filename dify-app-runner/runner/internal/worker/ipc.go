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
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

const (
	ipcVersion    = 1
	frameInvoke   = 0x01
	frameBundle   = 0x02
	frameAccepted = 0x10
	frameEvent    = 0x11
	framePrepare  = 0x12
	frameResult   = 0x13
	frameReject   = 0x14
	frameCommit   = 0x20
	frameStop     = 0x21
	frameTimeout  = 0x22
	maxFrameBytes = 4 << 20
	workerWait    = 2 * time.Second
	stopGrace     = 2 * time.Second
	// Allow two seconds beyond the Python FinishRun timeout (5s) for the final IPC frames.
	commitGrace = 7 * time.Second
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
	if header[0] != ipcVersion || kind < frameAccepted || kind > frameReject || size > maxFrameBytes || (kind == framePrepare && size != 0) {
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

type Job struct {
	RunID  string
	Frame  []byte
	Bundle string
	Accept func(*app.RunStatusResponse)
	Emit   func(*app.ApplicationEvent)
	Commit func() bool
}

func (p *Pool) Invoke(ctx context.Context, job Job) (*app.InvokeResponse, error) {
	// Exactly one INVOKE and at most one BUNDLE bound the payload to 8 MiB.
	if len(job.Bundle) > maxFrameBytes {
		return nil, errors.New("bundle exceeds 4 MiB")
	}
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
	_, err = conn.Write(job.Frame)
	if err == nil && job.Bundle != "" {
		header := binary.BigEndian.AppendUint32([]byte{ipcVersion, frameBundle}, uint32(len(job.Bundle)))
		if _, err = conn.Write(header); err == nil {
			_, err = io.WriteString(conn, job.Bundle)
		}
	}
	written <- err
	if err != nil {
		return nil, err
	}
	if job.Bundle != "" {
		if err := readAdmission(conn, job); err != nil {
			return nil, err
		}
	}
	result, err := readResponse(conn, job)
	if errors.Is(err, os.ErrDeadlineExceeded) {
		unix.PidfdSendSignal(pidfd, unix.SIGKILL, nil, 0)
	}
	return result, err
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

func readAdmission(conn io.Reader, job Job) error {
	kind, data, err := readFrame(conn)
	if err != nil {
		return err
	}
	if kind == frameReject {
		var rejection app.StreamError
		if proto.Unmarshal(data, &rejection) != nil || rejection.GetStatus() < 1 || rejection.GetStatus() > int32(codes.Unauthenticated) {
			return errors.New("invalid worker rejection")
		}
		return status.Error(codes.Code(rejection.GetStatus()), rejection.GetMessage())
	}
	var info app.RunStatusResponse
	if kind != frameAccepted || proto.Unmarshal(data, &info) != nil || info.RunId != job.RunID {
		return errors.New("invalid worker admission")
	}
	job.Accept(&info)
	return nil
}

func readResponse(conn net.Conn, job Job) (*app.InvokeResponse, error) {
	prepared := job.Bundle == ""
	for {
		kind, data, err := readFrame(conn)
		if err != nil {
			return nil, err
		}
		if kind == framePrepare && !prepared {
			prepared = true
			// Cancellation already sends STOP/TIMEOUT via AfterFunc. Never send both.
			if job.Commit() {
				conn.SetDeadline(time.Now().Add(commitGrace))
				if _, err := conn.Write([]byte{ipcVersion, frameCommit, 0, 0, 0, 0}); err != nil {
					return nil, err
				}
			}
			continue
		}
		if kind == frameResult && prepared {
			var response app.InvokeResponse
			if err := proto.Unmarshal(data, &response); err != nil {
				return nil, err
			}
			if response.RunId != job.RunID {
				return nil, errors.New("invalid worker result")
			}
			switch response.State {
			case app.RunState_RUN_STATE_SUCCEEDED, app.RunState_RUN_STATE_PARTIAL_SUCCEEDED,
				app.RunState_RUN_STATE_FAILED, app.RunState_RUN_STATE_STOPPED:
				return &response, nil
			default:
				return nil, errors.New("invalid terminal state")
			}
		}
		var msg app.ApplicationEvent
		if err := proto.Unmarshal(data, &msg); err != nil {
			return nil, err
		}
		if kind != frameEvent || msg.RunId != job.RunID || msg.Event == nil || (!prepared && msg.GetWorkflowFinished() != nil) {
			return nil, errors.New("invalid worker event")
		}
		job.Emit(&msg)
	}
}
