package main

import (
	"context"
	"errors"
	"flag"
	"log/slog"
	"net"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/langgenius/dify/dify-app-runner/runner/internal/endpoint"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/worker"
)

func main() {
	if err := run(); err != nil {
		slog.Error("runner stopped", "error", err)
		os.Exit(1)
	}
}

func run() error {
	address := flag.String("listen", "127.0.0.1:50051", "gRPC address")
	python := flag.String("python", "python3", "worker interpreter")
	size := flag.Int("workers", 2, "number of one-shot workers")
	flag.Parse()
	key := os.Getenv("INNER_API_KEY")
	if key == "" || *size < 1 {
		return errors.New("INNER_API_KEY and positive worker count required")
	}
	os.Unsetenv("INNER_API_KEY")
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	listener, err := net.Listen("tcp", *address)
	if err != nil {
		return err
	}
	defer listener.Close()
	pool, err := worker.Start(*python, *size)
	if err != nil {
		return err
	}
	defer pool.Close()
	server := endpoint.New(pool, *size, key)
	served := make(chan error, 1)
	go func() { served <- server.Serve(listener) }()
	slog.Info("runner ready", "address", listener.Addr())
	select {
	case err := <-served:
		return err
	case <-pool.Done():
		server.Stop()
		return errors.New("forkserver exited")
	case <-ctx.Done():
		drained := make(chan struct{})
		go func() {
			server.GracefulStop()
			close(drained)
		}()
		select {
		case <-drained:
		case <-time.After(10 * time.Second):
			server.Stop()
		}
		return nil
	}
}
