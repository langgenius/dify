package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"os"
	"os/signal"
	"syscall"
	"time"

	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/endpoint"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/revision"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/worker"
	"github.com/spf13/cobra"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/reflection"
)

type serveConfig struct {
	listen          string
	python          string
	workers         int
	runtimeEndpoint string
	runtimeCA       string
	reflection      bool
}

func main() {
	root := &cobra.Command{
		Use:          "dify-app-runner",
		Short:        "Run Dify application workflows",
		Version:      "0.1.0",
		SilenceUsage: true,
	}
	root.CompletionOptions.DisableDefaultCmd = true
	root.AddCommand(serveCommand(), healthCommand(), invokeCommand(), &cobra.Command{
		Use:   "version",
		Short: "Print the runner version",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			_, err := fmt.Fprintln(cmd.OutOrStdout(), root.Name(), root.Version)
			return err
		},
	})
	if err := root.Execute(); err != nil {
		os.Exit(1)
	}
}

func serveCommand() *cobra.Command {
	var cfg serveConfig
	cmd := &cobra.Command{
		Use:   "serve",
		Short: "Start the application gRPC server and Python workers",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			if cfg.workers < 1 {
				return errors.New("--workers must be positive")
			}
			if cfg.python == "" {
				return errors.New("--python must not be empty")
			}
			if _, _, err := net.SplitHostPort(cfg.listen); err != nil {
				return err
			}
			if cfg.runtimeEndpoint != "" {
				if _, _, err := net.SplitHostPort(cfg.runtimeEndpoint); err != nil {
					return err
				}
			} else if cfg.runtimeCA != "" {
				return errors.New("--runtime-ca requires --runtime-endpoint")
			}
			key := os.Getenv("INNER_API_KEY")
			if key == "" {
				return errors.New("INNER_API_KEY is required")
			}
			if err := os.Unsetenv("INNER_API_KEY"); err != nil {
				return err
			}
			return serve(cmd.Context(), cfg, key)
		},
	}
	flags := cmd.Flags()
	flags.StringVar(&cfg.listen, "listen", "127.0.0.1:50051", "gRPC listen address")
	flags.StringVar(&cfg.python, "python", "python3", "Python worker interpreter")
	flags.IntVar(&cfg.workers, "workers", 2, "Number of one-shot workers")
	flags.StringVar(&cfg.runtimeEndpoint, "runtime-endpoint", "", "TLS host:port for published workflows")
	flags.StringVar(&cfg.runtimeCA, "runtime-ca", "", "PEM root certificate (default: system roots)")
	flags.BoolVar(&cfg.reflection, "reflection", false, "Enable authenticated gRPC reflection for trusted development environments")
	return cmd
}

func (cfg serveConfig) newServer(pool *worker.Pool, key string, store *revision.Store) (*endpoint.Server, error) {
	server, err := endpoint.New(pool, cfg.workers, key, cfg.runtimeEndpoint, store)
	if err != nil {
		return nil, err
	}
	if cfg.reflection {
		reflection.Register(server.Server)
	}
	return server, nil
}

func serve(parent context.Context, cfg serveConfig, key string) error {
	ctx, stop := signal.NotifyContext(parent, os.Interrupt, syscall.SIGTERM)
	defer stop()
	listener, err := net.Listen("tcp", cfg.listen)
	if err != nil {
		return err
	}
	defer listener.Close()
	var store *revision.Store
	var config *worker.RuntimeConfig
	if cfg.runtimeEndpoint != "" {
		config = &worker.RuntimeConfig{Endpoint: cfg.runtimeEndpoint, Key: key}
		var roots *x509.CertPool
		if cfg.runtimeCA != "" {
			pem, err := os.ReadFile(cfg.runtimeCA)
			if err != nil {
				return err
			}
			roots = x509.NewCertPool()
			if !roots.AppendCertsFromPEM(pem) {
				return errors.New("invalid runtime CA")
			}
			config.CA = string(pem)
		}
		creds := credentials.NewTLS(&tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12})
		conn, err := grpc.NewClient(cfg.runtimeEndpoint, grpc.WithTransportCredentials(creds))
		if err != nil {
			return err
		}
		defer conn.Close()
		store = revision.New(rt.NewRevisionServiceClient(conn), key)
	}
	pool, err := worker.Start(cfg.python, cfg.workers, config)
	if err != nil {
		return err
	}
	defer pool.Close()
	server, err := cfg.newServer(pool, key, store)
	if err != nil {
		return err
	}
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
		drain, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		server.Drain(drain)
		return nil
	}
}
