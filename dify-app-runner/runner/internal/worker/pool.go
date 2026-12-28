package worker

import (
	"bufio"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"sync"
	"syscall"
	"time"
)

type Pool struct {
	socket    string
	process   *os.Process
	done      chan struct{}
	closeOnce sync.Once
}

func Start(python string, size int) (*Pool, error) {
	dir, err := os.MkdirTemp("", "dify-app-runner-")
	if err != nil {
		return nil, err
	}
	pool := &Pool{socket: filepath.Join(dir, "worker.sock"), done: make(chan struct{})}
	cmd := exec.Command(python, "-m", "dify_app_runner", pool.socket, "--workers", strconv.Itoa(size))
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Stderr = os.Stderr
	stdout, writer, err := os.Pipe()
	if err != nil {
		os.RemoveAll(dir)
		return nil, err
	}
	cmd.Stdout = writer
	err = cmd.Start()
	writer.Close()
	if err != nil {
		stdout.Close()
		os.RemoveAll(dir)
		return nil, err
	}
	pool.process = cmd.Process
	ready := make(chan bool, 1)
	go func() {
		defer stdout.Close()
		reader := bufio.NewReader(stdout)
		line, err := reader.ReadString('\n')
		ready <- err == nil && line == "ready\n"
		io.Copy(io.Discard, reader)
	}()
	go func() {
		if err := cmd.Wait(); err != nil {
			// Terminate orphaned workers if the forkserver died unexpectedly.
			syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		}
		close(pool.done)
	}()
	select {
	case ok := <-ready:
		if ok {
			return pool, nil
		}
	case <-pool.done:
	case <-time.After(30 * time.Second):
	}
	pool.Close()
	return nil, errors.New("forkserver failed to start")
}

func (p *Pool) Done() <-chan struct{} { return p.done }

func (p *Pool) Close() {
	p.closeOnce.Do(func() {
		p.process.Signal(syscall.SIGTERM)
		select {
		case <-p.done:
		case <-time.After(3 * time.Second):
			syscall.Kill(-p.process.Pid, syscall.SIGKILL)
			<-p.done
		}
		os.RemoveAll(filepath.Dir(p.socket))
	})
}
