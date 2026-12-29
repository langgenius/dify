package main

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/netip"
	"os"
	"strings"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"github.com/spf13/cobra"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	"google.golang.org/protobuf/encoding/protojson"
)

type clientConfig struct {
	addr    string
	timeout time.Duration
}

func (cfg *clientConfig) flags(cmd *cobra.Command, timeout time.Duration) {
	cmd.Flags().StringVar(&cfg.addr, "addr", "127.0.0.1:50051", "Runner loopback IP:port")
	cmd.Flags().DurationVar(&cfg.timeout, "timeout", timeout, "RPC deadline")
}

func (cfg clientConfig) call(ctx context.Context, run func(context.Context, app.ApplicationServiceClient) error) error {
	addr, err := netip.ParseAddrPort(cfg.addr)
	if err != nil || !addr.Addr().IsLoopback() || addr.Addr().Zone() != "" || addr.Port() == 0 {
		return errors.New("--addr must be a literal loopback IP and port")
	}
	if cfg.timeout <= 0 {
		return errors.New("--timeout must be positive")
	}
	key := os.Getenv("INNER_API_KEY")
	if key == "" {
		return errors.New("INNER_API_KEY is required")
	}
	conn, err := grpc.NewClient("passthrough:///"+addr.String(),
		grpc.WithNoProxy(), grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		return err
	}
	defer conn.Close()
	ctx, cancel := context.WithTimeout(ctx, cfg.timeout)
	defer cancel()
	ctx = metadata.AppendToOutgoingContext(ctx, "x-inner-api-key", key)
	return run(ctx, app.NewApplicationServiceClient(conn))
}

func healthCommand() *cobra.Command {
	var cfg clientConfig
	cmd := &cobra.Command{
		Use:   "health",
		Short: "Check whether the local runner is serving",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			return cfg.call(cmd.Context(), func(ctx context.Context, client app.ApplicationServiceClient) error {
				response, err := client.HealthCheck(ctx, &app.HealthCheckRequest{})
				if err != nil {
					return err
				}
				if !response.Serving {
					return errors.New("runner is not serving")
				}
				data, err := protojson.MarshalOptions{UseProtoNames: true}.Marshal(response)
				if err != nil {
					return err
				}
				_, err = fmt.Fprintln(cmd.OutOrStdout(), string(data))
				return err
			})
		},
	}
	cfg.flags(cmd, 2*time.Second)
	return cmd
}

func invokeCommand() *cobra.Command {
	var cfg clientConfig
	var dslPath, inputs string
	var stream, detail bool
	cmd := &cobra.Command{
		Use:   "invoke",
		Short: "Execute an inline workflow on the local runner",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			dsl, err := os.ReadFile(dslPath)
			if err != nil {
				return err
			}
			data := []byte(inputs)
			if path, ok := strings.CutPrefix(inputs, "@"); ok {
				data, err = os.ReadFile(path)
				if err != nil {
					return err
				}
			}
			var object map[string]json.RawMessage
			if json.Unmarshal(data, &object) != nil || object == nil {
				return errors.New("--inputs must be a JSON object or @file containing one")
			}
			req := &app.InvokeRequest{
				AppId:      "inline",
				RunId:      rand.Text(),
				InlineDsl:  dsl,
				InputsJson: data,
				DetailView: detail,
			}
			return cfg.call(cmd.Context(), func(ctx context.Context, client app.ApplicationServiceClient) error {
				cmd.PrintErrln("run_id:", req.RunId)
				if stream {
					return invokeStream(ctx, client, req, cmd.OutOrStdout())
				}
				result, err := client.Invoke(ctx, req)
				if err != nil {
					return err
				}
				if result.Status != "SUCCEEDED" {
					return fmt.Errorf("workflow %s: %s", result.Status, result.Error)
				}
				_, err = fmt.Fprintln(cmd.OutOrStdout(), string(result.OutputsJson))
				return err
			})
		},
	}
	cfg.flags(cmd, 70*time.Second)
	cmd.Flags().StringVar(&dslPath, "dsl", "", "Workflow DSL file")
	cmd.Flags().StringVar(&inputs, "inputs", "{}", "JSON object or @file")
	cmd.Flags().BoolVar(&stream, "stream", false, "Print one JSON line per event")
	cmd.Flags().BoolVar(&detail, "detail", false, "Request detailed workflow events")
	_ = cmd.MarkFlagRequired("dsl")
	return cmd
}

func invokeStream(ctx context.Context, client app.ApplicationServiceClient, req *app.InvokeRequest, out io.Writer) error {
	stream, err := client.InvokeStream(ctx, req)
	if err != nil {
		return err
	}
	encoder := json.NewEncoder(out)
	var finished *app.WorkflowFinished
	for {
		event, err := stream.Recv()
		if err == io.EOF {
			break
		}
		if err != nil {
			return err
		}
		line := map[string]any{"seq": event.Seq, "event_type": event.EventType}
		if chunk := event.GetTextChunk(); chunk != nil {
			line["text"] = chunk.GetText()
		}
		if node := event.GetNodeFinished(); req.DetailView && node != nil {
			line["node_id"], line["status"] = node.GetNodeId(), node.GetStatus()
		}
		if terminal := event.GetWorkflowFinished(); terminal != nil {
			finished = terminal
			line["status"] = terminal.GetStatus()
			if len(terminal.OutputsJson) > 0 {
				line["outputs"] = json.RawMessage(terminal.OutputsJson)
			}
		}
		if err := encoder.Encode(line); err != nil {
			return err
		}
	}
	if finished == nil {
		return errors.New("stream ended without workflow_finished")
	}
	if finished.GetStatus() != "succeeded" {
		return fmt.Errorf("workflow %s: %s", finished.GetStatus(), finished.GetError())
	}
	return nil
}
