// Standalone Application gRPC endpoint for Graphon workflow execution.
package main

import (
	"crypto/tls"
	"flag"
	"log"
	"net"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"github.com/langgenius/dify/dify-runner/internal/audit"
	"github.com/langgenius/dify/dify-runner/internal/endpoint"
	"github.com/langgenius/dify/dify-runner/internal/revision"
	"github.com/langgenius/dify/dify-runner/internal/worker"
	"google.golang.org/grpc"
	_ "google.golang.org/grpc/balancer/roundrobin"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/credentials/local"
)

func buildRuntimeTransportCredentials(target, tlsCA string, allowInsecure bool) (credentials.TransportCredentials, error) {
	if tlsCA != "" {
		return credentials.NewClientTLSFromFile(tlsCA, "")
	}
	host, _, err := net.SplitHostPort(target)
	if err != nil {
		return nil, err
	}
	if worker.IsLoopbackHost(host) {
		return local.NewCredentials(), nil
	}
	if allowInsecure {
		return insecure.NewCredentials(), nil
	}
	return credentials.NewTLS(&tls.Config{MinVersion: tls.VersionTLS12, ServerName: host}), nil
}

func main() {
	listen := flag.String("listen", "127.0.0.1", "bind host for the Application gRPC listener")
	port := flag.Int("port", 50051, "gRPC port")
	tlsCert := flag.String("tls-cert", "", "optional TLS certificate file for non-loopback listeners")
	tlsKey := flag.String("tls-key", "", "optional TLS private key file for non-loopback listeners")
	runnerID := flag.String("runner-id", "local", "stable identifier for this runner instance")
	shared := flag.Bool("shared-state", true, "use host-backed Redis replay and cancellation for hosted runs")
	asyncFinish := flag.Bool("async-finish", true, "run FinishRun and terminal replay publication asynchronously after returning the terminal result")
	advertise := flag.String("advertise", "", "advertised host:port for persisted run ownership (defaults to listen address)")
	limit := flag.Int("workers", 2, "maximum simultaneous Graphon processes")
	workerMaxRuns := flag.Int("worker-max-runs", worker.DefaultMaxRuns, "maximum clean runs per worker before retirement (1 for single-use)")
	maxQueue := flag.Int("max-queue", -1, "maximum queued admissions when workers are busy (-1 defaults to max(workers*4, 32))")
	queueWait := flag.Duration("queue-wait", 15*time.Second, "maximum wait time for an admission slot when queued")
	timeout := flag.Duration("timeout", 2*time.Minute, "deadline per execution")
	python := flag.String("python", "worker/.venv/bin/python", "worker Python interpreter")
	runtimePort := flag.Int("runtime-port", 0, "local RuntimeInterface gRPC port (0 for standalone; alias for -runtime-endpoint 127.0.0.1:<port>)")
	runtimeEndpoint := flag.String("runtime-endpoint", "", "RuntimeInterface gRPC host:port (overrides -runtime-port)")
	runtimeTLSCA := flag.String("runtime-tls-ca", "", "optional PEM CA bundle for TLS verification of -runtime-endpoint")
	runtimeAllowInsecure := flag.Bool("runtime-allow-insecure", false, "allow plaintext gRPC to a non-loopback -runtime-endpoint on an isolated internal network")
	flag.Parse()

	key := os.Getenv("INNER_API_KEY")
	var serverOpts []grpc.ServerOption
	if *tlsCert != "" || *tlsKey != "" {
		if *tlsCert == "" || *tlsKey == "" {
			log.Fatal("both -tls-cert and -tls-key must be set together")
		}
		creds, err := credentials.NewServerTLSFromFile(*tlsCert, *tlsKey)
		if err != nil {
			log.Fatal(err)
		}
		serverOpts = append(serverOpts, grpc.Creds(creds))
	}
	server, err := endpoint.NewGRPCServer(key, serverOpts...)
	if err != nil {
		log.Fatal(err)
	}
	if *limit < 1 || *workerMaxRuns < 1 || *timeout <= 0 || *timeout/time.Second > 1<<32-121 {
		log.Fatal("workers, worker-max-runs, and timeout must be positive")
	}
	if *runtimePort < 0 || *runtimePort > 65535 {
		log.Fatal("runtime-port must be between 0 and 65535")
	}

	target := *runtimeEndpoint
	if target == "" && *runtimePort != 0 {
		target = net.JoinHostPort("127.0.0.1", strconv.Itoa(*runtimePort))
	}
	if err := worker.ValidateRuntimeTarget(target, *runtimeTLSCA, *runtimeAllowInsecure); err != nil {
		log.Fatal(err)
	}

	listener, err := net.Listen("tcp", net.JoinHostPort(*listen, strconv.Itoa(*port)))
	if err != nil {
		log.Fatal(err)
	}
	var revisions *revision.Store
	var pauses rt.PauseServiceClient
	var execState rt.ExecutionStateServiceClient
	if target != "" {
		transportCreds, err := buildRuntimeTransportCredentials(target, *runtimeTLSCA, *runtimeAllowInsecure)
		if err != nil {
			log.Fatal(err)
		}
		conn, err := grpc.NewClient(
			"runtime-dns:///"+target,
			grpc.WithResolvers(runtimeDNS{}),
			grpc.WithUnaryInterceptor(audit.Client),
			grpc.WithDefaultServiceConfig(`{"loadBalancingConfig":[{"round_robin":{}}]}`),
			grpc.WithTransportCredentials(transportCreds),
			grpc.WithDefaultCallOptions(grpc.MaxCallRecvMsgSize(8<<20)),
		)
		if err != nil {
			log.Fatal(err)
		}
		defer conn.Close()
		revisions = revision.New(rt.NewRevisionServiceClient(conn), key)
		pauses = rt.NewPauseServiceClient(conn)
		execState = rt.NewExecutionStateServiceClient(conn)
	}
	pool, err := worker.StartWithOptions(*python, *limit, worker.Options{
		RuntimeEndpoint:      target,
		RuntimeTLSCA:         *runtimeTLSCA,
		RuntimeAllowInsecure: *runtimeAllowInsecure,
		MaxRuns:              *workerMaxRuns,
	})
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	runner := endpoint.New(*runnerID, time.Now().UnixNano(), pool, *limit, *timeout)
	effectiveQueue := *maxQueue
	if effectiveQueue < 0 {
		effectiveQueue = max(*limit*4, 32)
	}
	runner.WithQueue(effectiveQueue, *queueWait)
	runner.Endpoint = listener.Addr().String()
	if *advertise != "" {
		runner.Endpoint = *advertise
	}
	if target != "" && *shared {
		runner.WithSharedState()
		runner.RunnerID = "shared"
	}
	pool.SetOwner(runner.RunnerID, runner.Endpoint, runner.Epoch)
	if revisions != nil {
		runner.WithRevisions(revisions)
		runner.WithPauses(pauses, key)
		runner.WithExecutionState(execState, key)
		if *asyncFinish {
			pool.SetAsyncFinish(true)
			runner.WithAsyncFinish(true)
		}
	}
	app.RegisterApplicationServiceServer(server, runner)
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	go func() {
		select {
		case <-stop:
			log.Print("shutdown signal received; draining active runs before closing gRPC listener")
		case <-pool.Done():
			log.Print("worker supervisor exited; draining active runs before closing gRPC listener")
		}
		runner.Drain()
		drained := make(chan struct{})
		go func() {
			runner.Wait()
			close(drained)
		}()
		select {
		case <-drained:
			server.GracefulStop()
		case <-time.After(*timeout + 15*time.Second):
			server.Stop()
		}
	}()
	log.Printf("epoch=%d local runner listening on %s", runner.Epoch, listener.Addr())
	if err := server.Serve(listener); err != nil {
		log.Print(err)
	}
	runner.Wait()
}
