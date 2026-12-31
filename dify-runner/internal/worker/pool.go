package worker

import (
	"bufio"
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"sync/atomic"
	"syscall"
	"time"
)

type Options struct {
	RuntimeEndpoint      string
	RuntimeTLSCA         string
	RuntimeAllowInsecure bool
	MaxRuns              int
}

func IsLoopbackHost(host string) bool {
	if host == "localhost" {
		return true
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}

func ValidateRuntimeTarget(target, tlsCA string, allowInsecure bool) error {
	if tlsCA != "" && allowInsecure {
		return errors.New("runtime TLS CA and insecure transport are mutually exclusive")
	}
	if target == "" {
		return nil
	}
	host, portStr, err := net.SplitHostPort(target)
	if err != nil || host == "" {
		return errors.New("invalid runtime endpoint")
	}
	portNum, err := strconv.Atoi(portStr)
	if err != nil || portNum <= 0 || portNum > 65535 {
		return errors.New("invalid runtime endpoint port")
	}
	return nil
}

type Pool struct {
	socket      string
	hosted      bool
	target      string
	runnerID    string
	endpoint    string
	epoch       int64
	asyncFinish bool
	cmd         *exec.Cmd
	control     io.WriteCloser
	done        chan struct{}
	waitErr     error
	lastPID     atomic.Int64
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

func (p *Pool) SetAsyncFinish(enabled bool) {
	p.asyncFinish = enabled
}

func (p *Pool) Done() <-chan struct{} { return p.done }

// DefaultMaxRuns is the default number of clean executions a worker serves
// before retiring to bound memory growth. Setting maxRuns=1 enforces strict single-use.
const DefaultMaxRuns = 1

// Start waits until the supervisor has preloaded Graphon and filled all slots.
// Runtime callbacks are restricted to a configured loopback port.
func Start(python string, size, runtimePort int) (*Pool, error) {
	return StartWithMaxRuns(python, size, runtimePort, DefaultMaxRuns)
}

// StartWithMaxRuns starts a worker pool where each child serves up to maxRuns
// clean executions (retiring immediately on any dirty/stopped/failed run).
func StartWithMaxRuns(python string, size, runtimePort, maxRuns int) (*Pool, error) {
	if runtimePort < 0 || runtimePort > 65535 {
		return nil, errors.New("invalid pool configuration")
	}
	target := ""
	if runtimePort != 0 {
		target = net.JoinHostPort("127.0.0.1", strconv.Itoa(runtimePort))
	}
	return StartWithOptions(python, size, Options{
		RuntimeEndpoint: target,
		MaxRuns:         maxRuns,
	})
}

// StartWithOptions starts a worker pool configured with an explicit RuntimeInterface endpoint.
func StartWithOptions(python string, size int, opts Options) (*Pool, error) {
	maxRuns := opts.MaxRuns
	if maxRuns == 0 {
		maxRuns = DefaultMaxRuns
	}
	if size < 1 || maxRuns < 1 {
		return nil, errors.New("invalid pool configuration")
	}
	if err := ValidateRuntimeTarget(opts.RuntimeEndpoint, opts.RuntimeTLSCA, opts.RuntimeAllowInsecure); err != nil {
		return nil, err
	}
	runtimeArg := opts.RuntimeEndpoint
	if runtimeArg == "" {
		runtimeArg = "0"
	}
	dir, err := os.MkdirTemp("", "dify-")
	if err != nil {
		return nil, err
	}
	p := &Pool{
		socket: filepath.Join(dir, "pool.sock"),
		hosted: opts.RuntimeEndpoint != "",
		done:   make(chan struct{}),
	}
	cmd := exec.Command(python, "-I", "-m", "dify_runner_worker", p.socket, strconv.Itoa(size), runtimeArg, strconv.Itoa(maxRuns))
	p.cmd = cmd
	cmd.Env = []string{"LANG=en_US.UTF-8", "PATH=/usr/bin:/bin", "OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS=1"}
	if n, err := strconv.Atoi(os.Getenv("APP_RUNNER_AUDIT_PERCENT")); err == nil && n > 0 && n <= 100 {
		cmd.Env = append(cmd.Env, "DIFY_WORKER_TIMINGS=1")
	}
	if p.hosted {
		p.target = opts.RuntimeEndpoint
		cmd.Env = append(cmd.Env, "INNER_API_KEY="+os.Getenv("INNER_API_KEY"))
		if opts.RuntimeTLSCA != "" {
			cmd.Env = append(cmd.Env, "DIFY_RUNTIME_TLS_CA="+opts.RuntimeTLSCA)
		}
		if opts.RuntimeAllowInsecure {
			cmd.Env = append(cmd.Env, "DIFY_RUNTIME_ALLOW_INSECURE=1")
		}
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
