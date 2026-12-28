package worker

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"sync"
	"syscall"
	"time"
)

type Pool struct {
	listener  *net.UnixListener
	workers   chan *net.UnixConn
	process   *os.Process
	done      chan struct{}
	closeOnce sync.Once
}

type RuntimeConfig struct {
	Endpoint string `json:"endpoint"`
	Key      string `json:"key"`
	CA       string `json:"ca"`
}

func Start(python string, size int, config *RuntimeConfig) (*Pool, error) {
	data, err := json.Marshal(config)
	if err != nil {
		return nil, err
	}
	dir, err := os.MkdirTemp("", "dify-app-runner-")
	if err != nil {
		return nil, err
	}
	// Each child connects after fork so SO_PEERCRED identifies it, not the parent.
	addr := &net.UnixAddr{Name: filepath.Join(dir, "worker.sock"), Net: "unix"}
	listener, err := net.ListenUnix("unix", addr)
	if err != nil {
		_ = os.RemoveAll(dir)
		return nil, err
	}
	pool := &Pool{listener: listener, workers: make(chan *net.UnixConn), done: make(chan struct{})}
	cmd := exec.Command(python, "-m", "dify_app_runner", addr.Name, "--workers", strconv.Itoa(size))
	cmd.Stdin = bytes.NewReader(data)
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Stderr = os.Stderr
	stdout, writer, err := os.Pipe()
	if err != nil {
		listener.Close()
		_ = os.RemoveAll(dir)
		return nil, err
	}
	cmd.Stdout = writer
	err = cmd.Start()
	writer.Close()
	if err != nil {
		stdout.Close()
		listener.Close()
		_ = os.RemoveAll(dir)
		return nil, err
	}
	pool.process = cmd.Process
	ready := make(chan bool, 1)
	go func() {
		defer stdout.Close()
		reader := bufio.NewReader(stdout)
		line, err := reader.ReadString('\n')
		ready <- err == nil && line == "ready\n"
		_, _ = io.Copy(io.Discard, reader)
	}()
	go func() {
		if err := cmd.Wait(); err != nil {
			// Terminate orphaned workers if the forkserver died unexpectedly.
			_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		}
		close(pool.done)
	}()
	select {
	case ok := <-ready:
		if ok {
			go pool.accept()
			return pool, nil
		}
	case <-pool.done:
	case <-time.After(30 * time.Second):
	}
	pool.Close()
	return nil, errors.New("forkserver failed to start")
}

func (p *Pool) accept() {
	defer close(p.workers)
	for {
		conn, err := p.listener.AcceptUnix()
		if err != nil {
			return
		}
		select {
		case p.workers <- conn:
		case <-p.done:
			conn.Close()
			return
		}
	}
}

func (p *Pool) Done() <-chan struct{} { return p.done }

func (p *Pool) Close() {
	p.closeOnce.Do(func() {
		_ = p.process.Signal(syscall.SIGTERM)
		select {
		case <-p.done:
		case <-time.After(3 * time.Second):
			_ = syscall.Kill(-p.process.Pid, syscall.SIGKILL)
			<-p.done
		}
		p.listener.Close()
		_ = os.RemoveAll(filepath.Dir(p.listener.Addr().String()))
	})
}
