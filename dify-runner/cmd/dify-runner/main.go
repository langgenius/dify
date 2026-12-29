// Local development endpoint. No network exposure until admission is authenticated.
package main

import (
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
	"github.com/langgenius/dify/dify-runner/internal/endpoint"
	"github.com/langgenius/dify/dify-runner/internal/revision"
	"github.com/langgenius/dify/dify-runner/internal/worker"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/credentials/local"
)

func main() {
	listen := flag.String("listen", "127.0.0.1", "bind host for the Application gRPC listener")
	port := flag.Int("port", 50051, "gRPC port")
	tlsCert := flag.String("tls-cert", "", "optional TLS certificate file for non-loopback listeners")
	tlsKey := flag.String("tls-key", "", "optional TLS private key file for non-loopback listeners")
	runnerID := flag.String("runner-id", "local", "stable identifier for this runner instance")
	advertise := flag.String("advertise", "", "advertised host:port for persisted run ownership (defaults to listen address)")
	limit := flag.Int("workers", 2, "maximum simultaneous Graphon processes")
	workerMaxRuns := flag.Int("worker-max-runs", worker.DefaultMaxRuns, "maximum clean runs per worker before retirement (1 for single-use)")
	maxQueue := flag.Int("max-queue", -1, "maximum queued admissions when workers are busy (-1 defaults to max(workers*4, 32))")
	queueWait := flag.Duration("queue-wait", 15*time.Second, "maximum wait time for an admission slot when queued")
	timeout := flag.Duration("timeout", 2*time.Minute, "deadline per execution")
	python := flag.String("python", "worker/.venv/bin/python", "worker Python interpreter")
	runtimePort := flag.Int("runtime-port", 0, "local RuntimeInterface gRPC port (0 for standalone)")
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
	if *limit < 1 || *workerMaxRuns < 1 || *timeout <= 0 {
		log.Fatal("workers, worker-max-runs, and timeout must be positive")
	}
	listener, err := net.Listen("tcp", net.JoinHostPort(*listen, strconv.Itoa(*port)))
	if err != nil {
		log.Fatal(err)
	}
	var revisions *revision.Store
	var pauses rt.PauseServiceClient
	if *runtimePort != 0 {
		conn, err := grpc.NewClient(
			"passthrough:///127.0.0.1:"+strconv.Itoa(*runtimePort),
			grpc.WithTransportCredentials(local.NewCredentials()),
			grpc.WithDefaultCallOptions(grpc.MaxCallRecvMsgSize(8<<20)),
		)
		if err != nil {
			log.Fatal(err)
		}
		defer conn.Close()
		revisions = revision.New(rt.NewRevisionServiceClient(conn), key)
		pauses = rt.NewPauseServiceClient(conn)
	}
	pool, err := worker.StartWithMaxRuns(*python, *limit, *runtimePort, *workerMaxRuns)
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
	pool.SetOwner(runner.RunnerID, runner.Endpoint, runner.Epoch)
	if revisions != nil {
		runner.WithRevisions(revisions)
		runner.WithPauses(pauses, key)
	}
	app.RegisterApplicationServiceServer(server, runner)
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	go func() {
		select {
		case <-stop:
		case <-pool.Done():
			log.Print("worker supervisor exited; stopping admission")
		}
		server.GracefulStop()
	}()
	log.Printf("epoch=%d local runner listening on %s", runner.Epoch, listener.Addr())
	if err := server.Serve(listener); err != nil {
		log.Print(err)
	}
	runner.Wait()
}
