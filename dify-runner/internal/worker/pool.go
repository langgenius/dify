package worker

import (
	"bufio"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"sync/atomic"
	"syscall"
	"time"
)

type Pool struct {
	socket   string
	hosted   bool
	target   string
	runnerID string
	endpoint string
	epoch    int64
	cmd      *exec.Cmd
	control  io.WriteCloser
	done     chan struct{}
	waitErr  error
	lastPID  atomic.Int64
}

func (p *Pool) Hosted() bool            { return p.hosted }
func (p *Pool) RuntimeEndpoint() string { return p.target }
func (p *Pool) Healthy() bool {
	select {
	case <-p.done:
		return false
	default:
		return true
	}
}
func (p *Pool) SetOwner(id, endpoint string, epoch int64) {
	p.runnerID, p.endpoint, p.epoch = id, endpoint, epoch
}

func (p *Pool) Done() <-chan struct{} { return p.done }

// DefaultMaxRuns is the default number of clean executions a worker serves
// before retiring to bound memory growth. Setting maxRuns=1 enforces strict single-use.
const DefaultMaxRuns = 200

// Start waits until the supervisor has preloaded Graphon and filled all slots.
// Runtime callbacks are restricted to a configured loopback port.
func Start(python string, size, runtimePort int) (*Pool, error) {
	return StartWithMaxRuns(python, size, runtimePort, DefaultMaxRuns)
}

// StartWithMaxRuns starts a worker pool where each child serves up to maxRuns
// clean executions (retiring immediately on any dirty/stopped/failed run).
func StartWithMaxRuns(python string, size, runtimePort, maxRuns int) (*Pool, error) {
	if size < 1 || runtimePort < 0 || runtimePort > 65535 || maxRuns < 1 {
		return nil, errors.New("invalid pool configuration")
	}
	dir, err := os.MkdirTemp("", "dify-")
	if err != nil {
		return nil, err
	}
	p := &Pool{socket: filepath.Join(dir, "pool.sock"), hosted: runtimePort != 0, done: make(chan struct{})}
	cmd := exec.Command(python, "-I", "-m", "dify_runner_worker", p.socket, strconv.Itoa(size), strconv.Itoa(runtimePort), strconv.Itoa(maxRuns))
	p.cmd = cmd
	cmd.Env = []string{"LANG=en_US.UTF-8", "PATH=/usr/bin:/bin", "OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS=1"}
	if p.hosted {
		p.target = "127.0.0.1:" + strconv.Itoa(runtimePort)
		cmd.Env = append(cmd.Env, "INNER_API_KEY="+os.Getenv("INNER_API_KEY"))
	}
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Stderr = os.Stderr
	defer func() {
		if cmd.Process == nil {
			os.RemoveAll(dir)
		}
	}()
	p.control, err = cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	out, writer, err := os.Pipe()
	if err != nil {
		p.control.Close()
		return nil, err
	}
	cmd.Stdout = writer
	defer writer.Close()
	if err = cmd.Start(); err != nil {
		out.Close()
		return nil, err
	}
	ready := make(chan bool, 1)
	go func() {
		defer out.Close()
		reader := bufio.NewReader(out)
		line, _ := reader.ReadString('\n')
		ready <- line == "READY\n"
		// Keep draining stdout until the supervisor exits so FD 1 never hits SIGPIPE/BrokenPipeError.
		_, _ = io.Copy(io.Discard, reader)
	}()
	go func() {
		p.waitErr = cmd.Wait()
		close(p.done)
	}()
	select {
	case <-p.done:
	case ok := <-ready:
		if ok {
			return p, nil
		}
	case <-time.After(30 * time.Second):
	}
	p.Close()
	return nil, errors.New("worker pool failed to start")
}

// Close after all admitted runs settle. EOF also shuts down the supervisor
// when the Go process exits unexpectedly.
func (p *Pool) Close() error {
	defer os.RemoveAll(filepath.Dir(p.socket))
	p.control.Close()
	select {
	case <-p.done:
		return p.waitErr
	case <-time.After(5 * time.Second):
		syscall.Kill(-p.cmd.Process.Pid, syscall.SIGKILL)
		<-p.done
		return p.waitErr
	}
}
