//go:build linux && (amd64 || arm64)

package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
	"unsafe"

	"golang.org/x/sys/unix"

	"github.com/langgenius/dify/dify-agent-runtime/internal/server"
)

const (
	seccompHelperEnv    = "SHELLCTL_SECCOMP_HELPER"
	seccompNotifySockFD = 3
)

var errSeccompUnsupported = errors.New("seccomp user notifications unavailable on this host")

// Linux UAPI structs from <linux/seccomp.h>.
type seccompData struct {
	Nr                 int32
	Arch               uint32
	InstructionPointer uint64
	Args               [6]uint64
}

type seccompNotif struct {
	ID    uint64
	PID   uint32
	Flags uint32
	Data  seccompData
}

type seccompNotifResp struct {
	ID    uint64
	Val   int64
	Error int32
	Flags uint32
}

type seccompBrokerStats struct {
	bindAllowed   int
	bindDenied    int
	listenAllowed int
	listenDenied  int
	sawUnixBind   bool
	sawInetBind   bool
	firstReadErr  error
}

type seccompBroker struct {
	listenerFD int
	stop       atomic.Bool
	done       chan struct{}

	mu    sync.Mutex
	stats seccompBrokerStats
}

func startSeccompBroker(listenerFD int) *seccompBroker {
	b := &seccompBroker{
		listenerFD: listenerFD,
		done:       make(chan struct{}),
	}
	go b.run()
	return b
}

func (b *seccompBroker) run() {
	defer close(b.done)
	defer func() { _ = unix.Close(b.listenerFD) }()

	pfds := []unix.PollFd{{Fd: int32(b.listenerFD), Events: unix.POLLIN}}
	for {
		n, err := unix.Poll(pfds, 50)
		if err != nil {
			if errors.Is(err, unix.EINTR) {
				continue
			}
			return
		}
		if n == 0 {
			if b.stop.Load() {
				return
			}
			continue
		}
		if pfds[0].Revents&unix.POLLIN != 0 {
			var req seccompNotif
			_, _, errno := unix.Syscall(
				unix.SYS_IOCTL,
				uintptr(b.listenerFD),
				uintptr(unix.SECCOMP_IOCTL_NOTIF_RECV),
				uintptr(unsafe.Pointer(&req)),
			)
			if errno != 0 {
				if errno == unix.EINTR || errno == unix.ENOENT {
					continue
				}
				return
			}
			resp := b.handleNotification(&req)
			for {
				_, _, sendErrno := unix.Syscall(
					unix.SYS_IOCTL,
					uintptr(b.listenerFD),
					uintptr(unix.SECCOMP_IOCTL_NOTIF_SEND),
					uintptr(unsafe.Pointer(&resp)),
				)
				if sendErrno == unix.EINTR {
					continue
				}
				if sendErrno != 0 && sendErrno != unix.ENOENT {
					return
				}
				break
			}
			continue
		}
		if pfds[0].Revents&(unix.POLLHUP|unix.POLLERR|unix.POLLNVAL) != 0 {
			return
		}
	}
}

func (b *seccompBroker) handleNotification(req *seccompNotif) seccompNotifResp {
	switch req.Data.Nr {
	case unix.SYS_BIND:
		addr := uintptr(req.Data.Args[1])
		addrLen := req.Data.Args[2]
		if addr == 0 || addrLen < 2 {
			b.recordBind(false, 0, unix.EINVAL)
			return seccompNotifResp{ID: req.ID, Error: -int32(unix.EACCES)}
		}
		var familyBuf [2]byte
		local := []unix.Iovec{{Base: &familyBuf[0], Len: uint64(len(familyBuf))}}
		remote := []unix.RemoteIovec{{Base: addr, Len: len(familyBuf)}}
		n, err := unix.ProcessVMReadv(int(req.PID), local, remote, 0)
		if err != nil || n != len(familyBuf) {
			b.recordBind(false, 0, err)
			return seccompNotifResp{ID: req.ID, Error: -int32(unix.EACCES)}
		}
		family := binary.NativeEndian.Uint16(familyBuf[:])
		b.recordBind(true, family, nil)
		return seccompNotifResp{ID: req.ID, Flags: unix.SECCOMP_USER_NOTIF_FLAG_CONTINUE}

	case unix.SYS_LISTEN:
		fd := int(req.Data.Args[0])
		if _, err := os.Readlink(fmt.Sprintf("/proc/%d/fd/%d", req.PID, fd)); err != nil {
			b.recordListen(false)
			return seccompNotifResp{ID: req.ID, Error: -int32(unix.EACCES)}
		}
		b.recordListen(true)
		return seccompNotifResp{ID: req.ID, Flags: unix.SECCOMP_USER_NOTIF_FLAG_CONTINUE}

	default:
		return seccompNotifResp{ID: req.ID, Flags: unix.SECCOMP_USER_NOTIF_FLAG_CONTINUE}
	}
}

func (b *seccompBroker) recordBind(allowed bool, family uint16, readErr error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if allowed {
		b.stats.bindAllowed++
		switch family {
		case unix.AF_UNIX:
			b.stats.sawUnixBind = true
		case unix.AF_INET, unix.AF_INET6:
			b.stats.sawInetBind = true
		}
		return
	}
	b.stats.bindDenied++
	if b.stats.firstReadErr == nil && readErr != nil {
		b.stats.firstReadErr = readErr
	}
}

func (b *seccompBroker) recordListen(allowed bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if allowed {
		b.stats.listenAllowed++
		return
	}
	b.stats.listenDenied++
}

func (b *seccompBroker) snapshot() seccompBrokerStats {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.stats
}

func (b *seccompBroker) close() {
	b.stop.Store(true)
	<-b.done
}

type brokeredChild struct {
	cmd     *exec.Cmd
	broker  *seccompBroker
	done    chan struct{}
	waitErr error
	addrCh  chan string

	logMu      sync.Mutex
	logBuf     bytes.Buffer
	lineOffset int
	addrSent   bool
}

func (c *brokeredChild) Write(p []byte) (int, error) {
	c.logMu.Lock()
	defer c.logMu.Unlock()

	c.logBuf.Write(p)
	if !c.addrSent {
		data := c.logBuf.Bytes()[c.lineOffset:]
		for {
			nl := bytes.IndexByte(data, '\n')
			if nl < 0 {
				break
			}
			line := string(data[:nl])
			c.lineOffset += nl + 1
			data = data[nl+1:]
			if _, after, ok := strings.Cut(line, "shellctl serving on "); ok {
				c.addrCh <- strings.TrimSpace(after)
				c.addrSent = true
				break
			}
		}
	}
	return len(p), nil
}

func (c *brokeredChild) logs() string {
	c.logMu.Lock()
	defer c.logMu.Unlock()
	return c.logBuf.String()
}

func startBrokeredChild(
	t *testing.T,
	ctx context.Context,
	extraEnv []string,
	mode string,
	args ...string,
) (*brokeredChild, error) {
	t.Helper()

	fds, err := unix.Socketpair(unix.AF_UNIX, unix.SOCK_SEQPACKET|unix.SOCK_CLOEXEC, 0)
	if err != nil {
		return nil, fmt.Errorf("socketpair: %w", err)
	}
	parentFD := fds[0]
	childFile := os.NewFile(uintptr(fds[1]), "seccomp-notify-sock")
	defer func() { _ = unix.Close(parentFD) }()

	cmdArgs := append([]string{"-test.run=^TestShellctlSeccompHelperProcess$", "--", mode}, args...)
	cmd := exec.CommandContext(ctx, os.Args[0], cmdArgs...)
	cmd.ExtraFiles = []*os.File{childFile}
	cmd.Env = append(append(os.Environ(), seccompHelperEnv+"=1"), extraEnv...)

	child := &brokeredChild{
		cmd:    cmd,
		done:   make(chan struct{}),
		addrCh: make(chan string, 1),
	}
	cmd.Stdout = child
	cmd.Stderr = child

	if err := cmd.Start(); err != nil {
		_ = childFile.Close()
		return nil, fmt.Errorf("start helper: %w", err)
	}
	_ = childFile.Close()

	go func() {
		child.waitErr = cmd.Wait()
		close(child.done)
	}()

	cleanupProcess := func() {
		select {
		case <-child.done:
		default:
			if cmd.Process != nil {
				_ = cmd.Process.Kill()
			}
			<-child.done
		}
		if child.broker != nil {
			child.broker.close()
		}
	}

	deadline := time.Now().Add(10 * time.Second)
	pfds := []unix.PollFd{{Fd: int32(parentFD), Events: unix.POLLIN}}
	for {
		remaining := time.Until(deadline)
		if remaining <= 0 {
			cleanupProcess()
			return nil, fmt.Errorf("timed out waiting for seccomp listener fd\nlogs:\n%s", child.logs())
		}
		timeoutMs := int(remaining.Milliseconds())
		if timeoutMs == 0 {
			timeoutMs = 1
		}
		nReady, pollErr := unix.Poll(pfds, timeoutMs)
		if pollErr != nil {
			if errors.Is(pollErr, unix.EINTR) {
				continue
			}
			cleanupProcess()
			return nil, fmt.Errorf("poll seccomp listener fd: %w\nlogs:\n%s", pollErr, child.logs())
		}
		if nReady == 0 {
			continue
		}
		break
	}

	buf := make([]byte, 256)
	oob := make([]byte, unix.CmsgSpace(4))
	var (
		n, oobn int
		recvErr error
	)
	for {
		n, oobn, _, _, recvErr = unix.Recvmsg(parentFD, buf, oob, unix.MSG_CMSG_CLOEXEC)
		if errors.Is(recvErr, unix.EINTR) {
			continue
		}
		break
	}
	if recvErr != nil {
		cleanupProcess()
		return nil, fmt.Errorf("recv seccomp listener fd: %w\nlogs:\n%s", recvErr, child.logs())
	}
	if n == 0 {
		cleanupProcess()
		return nil, fmt.Errorf("helper exited before sending seccomp listener fd\nlogs:\n%s", child.logs())
	}

	msg := string(buf[:n])
	if strings.HasPrefix(msg, "ERR:") {
		cleanupProcess()
		parts := strings.SplitN(msg, ":", 3)
		if len(parts) == 3 {
			if code, parseErr := strconv.Atoi(parts[1]); parseErr == nil {
				errno := unix.Errno(code)
				if errno == unix.ENOSYS || errno == unix.EPERM || errno == unix.EINVAL {
					return nil, fmt.Errorf("%w: %s: %v", errSeccompUnsupported, parts[2], errno)
				}
			}
		}
		return nil, fmt.Errorf("helper seccomp setup failed: %s\nlogs:\n%s", msg, child.logs())
	}
	if msg != "OK" {
		cleanupProcess()
		return nil, fmt.Errorf("unexpected helper handshake %q\nlogs:\n%s", msg, child.logs())
	}

	cmsgs, err := unix.ParseSocketControlMessage(oob[:oobn])
	if err != nil || len(cmsgs) == 0 {
		cleanupProcess()
		return nil, fmt.Errorf("parse seccomp listener control message: %v\nlogs:\n%s", err, child.logs())
	}
	receivedFDs, err := unix.ParseUnixRights(&cmsgs[0])
	if err != nil || len(receivedFDs) != 1 {
		cleanupProcess()
		return nil, fmt.Errorf("parse seccomp listener fd: fds=%v err=%v", receivedFDs, err)
	}

	child.broker = startSeccompBroker(receivedFDs[0])
	for {
		_, writeErr := unix.Write(parentFD, []byte{1})
		if errors.Is(writeErr, unix.EINTR) {
			continue
		}
		if writeErr != nil {
			cleanupProcess()
			return nil, fmt.Errorf("ack seccomp listener: %w", writeErr)
		}
		break
	}

	t.Cleanup(cleanupProcess)
	return child, nil
}

func hasEffectiveCapSysPtrace() bool {
	hdr := unix.CapUserHeader{Version: unix.LINUX_CAPABILITY_VERSION_3}
	var data [2]unix.CapUserData
	if err := unix.Capget(&hdr, &data[0]); err != nil {
		return false
	}
	return data[0].Effective&(1<<unix.CAP_SYS_PTRACE) != 0
}

func requireSeccompBrokerSupport(t *testing.T) {
	t.Helper()

	if hasEffectiveCapSysPtrace() {
		t.Skip("process has CAP_SYS_PTRACE, which bypasses PR_SET_DUMPABLE=0 ptrace/procfs restrictions")
	}

	sockDir := shortTempDir(t, "sc-probe-")
	sockPath := filepath.Join(sockDir, "p.sock")

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()

	child, err := startBrokeredChild(t, ctx, nil, "probe", sockPath)
	if err != nil {
		if errors.Is(err, errSeccompUnsupported) {
			t.Skipf("%v", err)
		}
		t.Fatalf("start seccomp probe helper: %v", err)
	}

	<-child.done
	child.broker.close()
	stats := child.broker.snapshot()

	if child.waitErr != nil {
		if errors.Is(stats.firstReadErr, unix.EPERM) || errors.Is(stats.firstReadErr, unix.ENOSYS) {
			t.Skipf("parent-to-child process_vm_readv unavailable for dumpable child (e.g. Yama ptrace_scope >= 2): %v", stats.firstReadErr)
		}
		t.Fatalf("dumpable seccomp probe failed: err=%v stats=%+v\nlogs:\n%s", child.waitErr, stats, child.logs())
	}
	if stats.bindAllowed < 1 || stats.bindDenied != 0 {
		t.Fatalf("unexpected probe broker stats: %+v", stats)
	}
}

func TestShellctlSeccompUserNotifHardening(t *testing.T) {
	if unsafe.Sizeof(seccompNotif{}) != 80 || unsafe.Sizeof(seccompNotifResp{}) != 24 {
		t.Fatalf("unexpected seccomp UAPI struct sizes: notif=%d resp=%d",
			unsafe.Sizeof(seccompNotif{}), unsafe.Sizeof(seccompNotifResp{}))
	}

	requireSeccompBrokerSupport(t)

	t.Run("negative_control_harden_before_bind_denied_eacces", func(t *testing.T) {
		sockDir := shortTempDir(t, "sc-neg-")
		sockPath := filepath.Join(sockDir, "neg.sock")

		ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()

		child, err := startBrokeredChild(t, ctx, nil, "negative", sockPath)
		if err != nil {
			t.Fatalf("start negative control helper: %v", err)
		}

		<-child.done
		child.broker.close()
		stats := child.broker.snapshot()
		if child.waitErr != nil {
			t.Fatalf("negative control helper failed: %v\nstats=%+v\nlogs:\n%s", child.waitErr, stats, child.logs())
		}
		if stats.bindDenied < 1 || stats.bindAllowed != 0 {
			t.Fatalf("expected broker to deny post-hardening bind with EACCES, got stats=%+v", stats)
		}
		if !errors.Is(stats.firstReadErr, unix.EPERM) {
			t.Fatalf("expected ProcessVMReadv on hardened child to fail with EPERM, got %v", stats.firstReadErr)
		}
	})

	t.Run("serve_hardens_after_startup_listeners", func(t *testing.T) {
		shellctlBin := filepath.Join(t.TempDir(), "shellctl")
		build := exec.Command("go", "build", "-o", shellctlBin, ".")
		if output, err := build.CombinedOutput(); err != nil {
			t.Fatalf("build shellctl: %v\n%s", err, output)
		}

		fakeBinDir := t.TempDir()
		fakeTmux := filepath.Join(fakeBinDir, "tmux")
		if err := os.WriteFile(fakeTmux, []byte("#!/bin/sh\nexit 0\n"), 0700); err != nil {
			t.Fatalf("write fake tmux: %v", err)
		}

		stateDir := shortTempDir(t, "sc-state-")
		proxySock := filepath.Join(stateDir, "runtime", "proxy.sock")
		const authToken = "seccomp-test-auth-token"

		ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
		defer cancel()

		child, err := startBrokeredChild(t, ctx, []string{
			"PATH=" + fakeBinDir + ":" + os.Getenv("PATH"),
			"SHELLCTL_AUTH_TOKEN=" + authToken,
			"SHELLCTL_SNAPSHOT_TIMEOUT=",
		}, "exec", shellctlBin, "serve",
			"--listen", "127.0.0.1:0",
			"--state-dir", stateDir,
			"--require-auth-token",
		)
		if err != nil {
			t.Fatalf("start brokered shellctl: %v", err)
		}

		var listenAddr string
		select {
		case listenAddr = <-child.addrCh:
		case <-child.done:
			t.Fatalf("shellctl exited before serving: err=%v stats=%+v\nlogs:\n%s",
				child.waitErr, child.broker.snapshot(), child.logs())
		case <-time.After(10 * time.Second):
			t.Fatalf("timed out waiting for shellctl listen address\nstats=%+v\nlogs:\n%s",
				child.broker.snapshot(), child.logs())
		}

		if _, err := os.Stat(proxySock); err != nil {
			t.Fatalf("proxy.sock not bound at %s: %v", proxySock, err)
		}

		httpClient := &http.Client{Timeout: 5 * time.Second}
		defer httpClient.CloseIdleConnections()

		// 1. Wait for /healthz to return 200 OK with tunnel_v1 capability.
		baseURL := "http://" + listenAddr
		var health server.HealthResponse
		healthDeadline := time.Now().Add(5 * time.Second)
		for {
			resp, reqErr := httpClient.Get(baseURL + "/healthz")
			if reqErr == nil {
				body, _ := io.ReadAll(resp.Body)
				_ = resp.Body.Close()
				if resp.StatusCode == http.StatusOK {
					if decErr := json.Unmarshal(body, &health); decErr != nil {
						t.Fatalf("decode /healthz: %v (body=%s)", decErr, string(body))
					}
					break
				}
				t.Fatalf("GET /healthz status = %d body=%s, want 200", resp.StatusCode, string(body))
			}
			if time.Now().After(healthDeadline) {
				t.Fatalf("GET /healthz failed: %v\nlogs:\n%s", reqErr, child.logs())
			}
			select {
			case <-child.done:
				t.Fatalf("shellctl exited during health check: %v\nlogs:\n%s", child.waitErr, child.logs())
			case <-time.After(25 * time.Millisecond):
			}
		}
		if health.Status != server.HealthStatus || !slices.Contains(health.Capabilities, "tunnel_v1") {
			t.Fatalf("unexpected /healthz payload: %+v", health)
		}

		stats := child.broker.snapshot()
		if !stats.sawUnixBind || !stats.sawInetBind || stats.listenAllowed < 2 || stats.bindDenied != 0 || stats.listenDenied != 0 {
			t.Fatalf("unexpected startup broker stats: %+v", stats)
		}

		// 2. Verify PR_SET_DUMPABLE=0 is active on the running shellctl PID.
		pid := child.cmd.Process.Pid
		var probeByte [1]byte
		_, vmErr := unix.ProcessVMReadv(
			pid,
			[]unix.Iovec{{Base: &probeByte[0], Len: 1}},
			[]unix.RemoteIovec{{Base: 0x1000, Len: 1}},
			0,
		)
		if !errors.Is(vmErr, unix.EPERM) {
			t.Fatalf("ProcessVMReadv on running shellctl pid=%d err=%v, want EPERM (PR_SET_DUMPABLE=0)", pid, vmErr)
		}
		memFile, memErr := os.Open(fmt.Sprintf("/proc/%d/mem", pid))
		if memErr == nil {
			_ = memFile.Close()
			t.Fatalf("expected /proc/%d/mem open to fail, succeeded", pid)
		}
		allowedMemErr := errors.Is(memErr, unix.EACCES) || (os.Geteuid() == 0 && errors.Is(memErr, unix.EPERM))
		if !allowedMemErr {
			t.Fatalf("open /proc/%d/mem err=%v, want EACCES (or EPERM for root without CAP_SYS_PTRACE)", pid, memErr)
		}

		// 3. Verify proxy.sock UDS proxy serves requests after hardening.
		udsClient := &http.Client{
			Transport: &http.Transport{
				DialContext: func(dialCtx context.Context, _, _ string) (net.Conn, error) {
					var d net.Dialer
					return d.DialContext(dialCtx, "unix", proxySock)
				},
			},
			Timeout: 5 * time.Second,
		}
		defer udsClient.CloseIdleConnections()

		udsResp, err := udsClient.Get("http://agent-stub.local/v1/health")
		if err != nil {
			t.Fatalf("GET over proxy.sock: %v", err)
		}
		udsBody, _ := io.ReadAll(udsResp.Body)
		_ = udsResp.Body.Close()
		if udsResp.StatusCode != http.StatusUnauthorized || !strings.Contains(string(udsBody), "tunnel_unauthorized") {
			t.Fatalf("proxy.sock response = %d %s, want 401 tunnel_unauthorized", udsResp.StatusCode, string(udsBody))
		}

		// 4. Verify POST /v1/tunnels and DELETE /v1/tunnels/{id} succeed after hardening.
		createReq, err := http.NewRequestWithContext(ctx, http.MethodPost, baseURL+"/v1/tunnels", nil)
		if err != nil {
			t.Fatalf("new POST /v1/tunnels request: %v", err)
		}
		createReq.Header.Set("Authorization", "Bearer "+authToken)
		createResp, err := httpClient.Do(createReq)
		if err != nil {
			t.Fatalf("POST /v1/tunnels: %v", err)
		}
		createBody, _ := io.ReadAll(createResp.Body)
		_ = createResp.Body.Close()
		if createResp.StatusCode != http.StatusCreated {
			t.Fatalf("POST /v1/tunnels status = %d body=%s, want 201", createResp.StatusCode, string(createBody))
		}
		var created server.CreateTunnelResponse
		if err := json.Unmarshal(createBody, &created); err != nil || created.TunnelID == "" {
			t.Fatalf("decode POST /v1/tunnels response: err=%v body=%s", err, string(createBody))
		}

		delReq, err := http.NewRequestWithContext(ctx, http.MethodDelete, baseURL+"/v1/tunnels/"+created.TunnelID, nil)
		if err != nil {
			t.Fatalf("new DELETE /v1/tunnels request: %v", err)
		}
		delReq.Header.Set("Authorization", "Bearer "+authToken)
		delResp, err := httpClient.Do(delReq)
		if err != nil {
			t.Fatalf("DELETE /v1/tunnels/%s: %v", created.TunnelID, err)
		}
		_ = delResp.Body.Close()
		if delResp.StatusCode != http.StatusNoContent {
			t.Fatalf("DELETE /v1/tunnels/%s status = %d, want 204", created.TunnelID, delResp.StatusCode)
		}

		httpClient.CloseIdleConnections()
		udsClient.CloseIdleConnections()

		// 5. Verify SIGTERM triggers a clean exit with status 0.
		if err := child.cmd.Process.Signal(unix.SIGTERM); err != nil {
			t.Fatalf("send SIGTERM to shellctl: %v", err)
		}
		select {
		case <-child.done:
			if child.waitErr != nil {
				t.Fatalf("shellctl exit after SIGTERM = %v, want nil (exit 0)\nlogs:\n%s", child.waitErr, child.logs())
			}
		case <-time.After(10 * time.Second):
			t.Fatalf("timed out waiting for shellctl graceful shutdown\nlogs:\n%s", child.logs())
		}

		child.broker.close()
		finalStats := child.broker.snapshot()
		if finalStats.bindDenied != 0 || finalStats.listenDenied != 0 {
			t.Fatalf("unexpected denied startup/runtime syscalls: %+v", finalStats)
		}
	})
}

func TestShellctlSeccompHelperProcess(t *testing.T) {
	if os.Getenv(seccompHelperEnv) != "1" {
		return
	}

	sepIdx := slices.Index(os.Args, "--")
	if sepIdx < 0 || sepIdx+2 > len(os.Args) {
		fmt.Fprintf(os.Stderr, "helper: unexpected args %q\n", os.Args)
		os.Exit(2)
	}
	mode := os.Args[sepIdx+1]
	args := os.Args[sepIdx+2:]

	// Seccomp without TSYNC is thread-local. Lock this goroutine to one OS thread
	// so installing the filter and running bind/execve happen on that same thread.
	runtime.LockOSThread()

	sendHelperErr := func(op string, errno unix.Errno) {
		payload := []byte(fmt.Sprintf("ERR:%d:%s", int(errno), op))
		for {
			_, writeErr := unix.Write(seccompNotifySockFD, payload)
			if !errors.Is(writeErr, unix.EINTR) {
				break
			}
		}
		_ = unix.Close(seccompNotifySockFD)
		os.Exit(1)
	}

	if err := unix.Prctl(unix.PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0); err != nil {
		var errno unix.Errno
		if errors.As(err, &errno) {
			sendHelperErr("prctl(PR_SET_NO_NEW_PRIVS)", errno)
		}
		fmt.Fprintf(os.Stderr, "helper: prctl(PR_SET_NO_NEW_PRIVS): %v\n", err)
		os.Exit(2)
	}

	filters := []unix.SockFilter{
		{Code: unix.BPF_LD | unix.BPF_W | unix.BPF_ABS, K: 0}, // seccomp_data.nr
		{Code: unix.BPF_JMP | unix.BPF_JEQ | unix.BPF_K, K: uint32(unix.SYS_BIND), Jt: 1, Jf: 0},
		{Code: unix.BPF_JMP | unix.BPF_JEQ | unix.BPF_K, K: uint32(unix.SYS_LISTEN), Jt: 0, Jf: 1},
		{Code: unix.BPF_RET | unix.BPF_K, K: unix.SECCOMP_RET_USER_NOTIF},
		{Code: unix.BPF_RET | unix.BPF_K, K: unix.SECCOMP_RET_ALLOW},
	}
	prog := unix.SockFprog{Len: uint16(len(filters)), Filter: &filters[0]}

	r1, _, errno := unix.Syscall(
		unix.SYS_SECCOMP,
		uintptr(unix.SECCOMP_SET_MODE_FILTER),
		uintptr(unix.SECCOMP_FILTER_FLAG_NEW_LISTENER),
		uintptr(unsafe.Pointer(&prog)),
	)
	runtime.KeepAlive(filters)
	if errno != 0 {
		sendHelperErr("seccomp(SECCOMP_FILTER_FLAG_NEW_LISTENER)", errno)
	}
	listenerFD := int(r1)

	rights := unix.UnixRights(listenerFD)
	for {
		err := unix.Sendmsg(seccompNotifySockFD, []byte("OK"), rights, nil, 0)
		if errors.Is(err, unix.EINTR) {
			continue
		}
		if err != nil {
			_ = unix.Close(listenerFD)
			_ = unix.Close(seccompNotifySockFD)
			fmt.Fprintf(os.Stderr, "helper: sendmsg listener fd: %v\n", err)
			os.Exit(2)
		}
		break
	}
	_ = unix.Close(listenerFD)

	var ack [1]byte
	for {
		n, err := unix.Read(seccompNotifySockFD, ack[:])
		if errors.Is(err, unix.EINTR) {
			continue
		}
		if err != nil || n != 1 {
			_ = unix.Close(seccompNotifySockFD)
			fmt.Fprintf(os.Stderr, "helper: read parent ack: n=%d err=%v\n", n, err)
			os.Exit(2)
		}
		break
	}
	_ = unix.Close(seccompNotifySockFD)

	switch mode {
	case "probe":
		if len(args) != 1 {
			fmt.Fprintf(os.Stderr, "helper probe: expected socket path, got %q\n", args)
			os.Exit(2)
		}
		if err := bindUnixSocket(args[0]); err != nil {
			fmt.Fprintf(os.Stderr, "helper probe: bind(%s): %v\n", args[0], err)
			os.Exit(1)
		}
		os.Exit(0)

	case "negative":
		if len(args) != 1 {
			fmt.Fprintf(os.Stderr, "helper negative: expected socket path, got %q\n", args)
			os.Exit(2)
		}
		if err := server.HardenProcess(); err != nil {
			fmt.Fprintf(os.Stderr, "helper negative: HardenProcess: %v\n", err)
			os.Exit(2)
		}
		err := bindUnixSocket(args[0])
		if !errors.Is(err, unix.EACCES) {
			fmt.Fprintf(os.Stderr, "helper negative: bind(%s) err=%v, want EACCES\n", args[0], err)
			os.Exit(1)
		}
		os.Exit(0)

	case "exec":
		if len(args) < 1 {
			fmt.Fprintf(os.Stderr, "helper exec: missing binary path\n")
			os.Exit(2)
		}
		if err := unix.Exec(args[0], args, os.Environ()); err != nil {
			fmt.Fprintf(os.Stderr, "helper exec %s: %v\n", args[0], err)
			os.Exit(2)
		}

	default:
		fmt.Fprintf(os.Stderr, "helper: unknown mode %q\n", mode)
		os.Exit(2)
	}
}

func bindUnixSocket(sockPath string) error {
	fd, err := unix.Socket(unix.AF_UNIX, unix.SOCK_STREAM|unix.SOCK_CLOEXEC, 0)
	if err != nil {
		return err
	}
	defer func() { _ = unix.Close(fd) }()
	return unix.Bind(fd, &unix.SockaddrUnix{Name: sockPath})
}

func shortTempDir(t *testing.T, prefix string) string {
	t.Helper()
	dir, err := os.MkdirTemp("", prefix)
	if err != nil {
		t.Fatalf("mkdirtemp %s: %v", prefix, err)
	}
	// Keep Unix domain socket paths safely below Linux's 108-byte sun_path limit.
	if len(filepath.Join(dir, "runtime", "proxy.sock")) >= 100 {
		_ = os.RemoveAll(dir)
		dir, err = os.MkdirTemp("/tmp", prefix)
		if err != nil {
			t.Fatalf("mkdirtemp /tmp/%s: %v", prefix, err)
		}
	}
	t.Cleanup(func() { _ = os.RemoveAll(dir) })
	return dir
}
